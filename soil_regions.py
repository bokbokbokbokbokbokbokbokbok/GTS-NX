"""Unassigned planar faces from the visible CAD cross-section in drawing WCS."""
from base64 import b64decode
from hashlib import sha256
import math
import re
from struct import Struct

import numpy as np
import shapely
from shapely import STRtree


_PATH = Struct("<II")
_XY = Struct("<dd")
_MAX_SEGMENTS = 40_000
_MAX_NEIGHBORS = 400_000
_MAX_FACES = 4_000
_MAX_OUTPUT_POINTS = 140_000
_LIMIT_MESSAGE = "도면의 경계선이 너무 복잡합니다. 해석할 단면의 경계만 포함한 DWG 또는 DXF를 올려 주세요."
_ANNOTATION = re.compile(
    r"도곽|도면틀|표제란|치수|인출선|주석|문자|"
    r"(?:^|[ _.$-])(?:dim(?:ensions?)?|anno(?:tation)?s?|text|sheet[ _-]?border|title[ _-]?block)(?:$|[ _.$-])",
    re.IGNORECASE,
)


def _paths(inspection):
    packed = inspection.get("overview")
    if not packed:
        for item in inspection.get("geometry", ()):
            if not _ANNOTATION.search(item.get("layer", "")):
                yield item["points"], item.get("closed", False)
        return

    # Sparse geometry in overview mode is only for the separate building picker.
    layers = packed["layers"]
    headers = b64decode(packed["paths"], validate=True)
    selected = []
    position = 0
    edges = 0
    for index, flag in _PATH.iter_unpack(headers):
        count = flag & 0x7fffffff
        if count >= 2 and not _ANNOTATION.search(layers[index]):
            edges += count - 1
            if edges > _MAX_SEGMENTS:
                raise ValueError(_LIMIT_MESSAGE)
            selected.append((position, count, bool(flag & 0x80000000)))
        position += count
    if not selected:
        return
    coords = memoryview(b64decode(packed["xy"], validate=True))
    if len(coords) != position * _XY.size:
        raise ValueError("CAD 경계 좌표의 개수가 도면 정보와 다릅니다.")
    for position, count, closed in selected:
        buf = coords[position * _XY.size:(position + count) * _XY.size]
        yield list(_XY.iter_unpack(buf)), closed


def _line_segments(inspection):
    segments = []
    for points, closed in _paths(inspection):
        if len(points) < 2:
            continue
        if len(segments) + len(points) - 1 > _MAX_SEGMENTS:
            raise ValueError(_LIMIT_MESSAGE)
        coords = np.asarray(points, dtype=float)
        if coords.ndim != 2 or coords.shape[1] != 2 or not np.isfinite(coords).all():
            raise ValueError("유효하지 않은 CAD 평면 좌표입니다.")
        segments.extend(zip(coords[:-1], coords[1:]))
        if closed and not np.array_equal(coords[0], coords[-1]):
            segments.append((coords[-1], coords[0]))
    if len(segments) > _MAX_SEGMENTS:
        raise ValueError(_LIMIT_MESSAGE)
    return np.asarray(segments, dtype=float)


def build_soil_regions(inspection):
    """Return bounded faces, including holes. Assignment is a separate user action.

    Disconnected contours remain disconnected. Intersections are noded and
    dangling lines produce no faces. No bounding box or presumed soil extent
    is introduced to close incomplete CAD linework.
    """
    segments = _line_segments(inspection)
    if not len(segments):
        return []
    lower = segments.min(axis=(0, 1))
    upper = segments.max(axis=(0, 1))
    span = float((upper - lower).max())
    if not math.isfinite(span):
        raise ValueError("CAD 경계 좌표의 범위가 너무 큽니다.")
    if span == 0:
        return []
    # Local coordinates avoid reducing accuracy for drawings with national-grid
    # offsets. Quantize only at round-off scale to join coincident CAD endpoints.
    grid = max(span * 1e-11, math.ulp(float(np.abs(segments).max())) * 4)
    local = np.rint((segments - lower) / grid) * grid
    # Reversed and coincident linework is common in construction drawings.
    swap = (local[:, 0, 0] > local[:, 1, 0]) | (
        (local[:, 0, 0] == local[:, 1, 0]) & (local[:, 0, 1] > local[:, 1, 1]))
    local[swap] = local[swap, ::-1]
    local = np.unique(local[np.any(local[:, 0] != local[:, 1], axis=1)], axis=0)
    if len(local) < 3:
        return []
    lines = shapely.linestrings(local)
    tree = STRtree(lines)
    neighbors = 0
    for start in range(0, len(lines), 32):
        neighbors += tree.query(lines[start:start + 32]).shape[1]
        if neighbors > _MAX_NEIGHBORS:
            raise ValueError(_LIMIT_MESSAGE)
    network = shapely.union_all(lines, grid_size=grid)
    parts = shapely.get_parts(shapely.polygonize(shapely.get_parts(network)))
    if len(parts) > _MAX_FACES or int(shapely.get_num_coordinates(parts).sum()) > _MAX_OUTPUT_POINTS:
        raise ValueError(_LIMIT_MESSAGE)
    faces = []
    for polygon in parts:
        if polygon.area <= grid * grid or not polygon.is_valid:
            continue
        polygon = shapely.normalize(polygon)
        rings = [(np.asarray(ring.coords) + lower).tolist()
                 for ring in (polygon.exterior, *polygon.interiors)]
        # Hash world coordinates so translated identical sections have distinct IDs.
        digest = sha256()
        for ring in rings:
            array = np.asarray(ring, dtype="<f8")
            digest.update(len(array).to_bytes(4, "little"))
            digest.update(array.tobytes())
        label = (np.asarray(polygon.representative_point().coords[0]) + lower).tolist()
        faces.append({"id": "soil-" + digest.hexdigest()[:20], "rings": rings, "label_point": label})
    return sorted(faces, key=lambda face: face["id"])
