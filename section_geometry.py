"""Read visible model-space section linework in the drawing's WCS XY coordinates."""

from base64 import b64encode
from collections import Counter
from functools import lru_cache
from io import BytesIO, TextIOWrapper
from itertools import islice
import math
from pathlib import Path
from struct import Struct
import tempfile

import ezdxf
from ezdxf.filemanagement import dxf_stream_info
from ezdxf.lldxf.tagger import ascii_tags_loader
from ezdxf.math import Matrix44
from ezdxf.path import make_path
from ezdxf.xclip import XClip

from dwg_input import MAX_DXF_BYTES


_GEOMETRY = {"LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"}
_MAX_VISITS = 60_000
_MAX_ENTITIES = 20_000
_POINTS_PER_ENTITY = 10_000
_MAX_POINTS = 250_000
# Keep the little-endian Float64 coordinate payload below Streamlit's message limit.
_OVERVIEW_MAX_POINTS = 3_500_000
_OVERVIEW_MAX_ENTITIES = 400_000
_OVERVIEW_MAX_VISITS = 800_000
_PICK_OUTLINE_LIMIT = 2_000
_XY = Struct("<dd")
_PATH = Struct("<II")


class SectionSizeLimit(ValueError):
    """The section viewer's geometry budget was reached."""


def _outline(entity, transform, *, overview=False):
    kind = entity.dxftype()
    if kind == "LINE":
        return [transform.transform(entity.dxf.start), transform.transform(entity.dxf.end)], False
    point_limit = 200_000 if overview else _POINTS_PER_ENTITY
    if ((kind == "LWPOLYLINE" and len(entity) > point_limit)
            or (kind == "POLYLINE" and len(entity.vertices) > point_limit)
            or (kind == "SPLINE" and max(len(entity.control_points), len(entity.fit_points)) > point_limit)):
        raise SectionSizeLimit(f"단일 도형의 점이 {point_limit:,}개를 초과합니다.")
    path = make_path(entity).transform(transform)
    if not len(path):
        return [], False
    # A relative sagitta works both for a drawing in metres and one in millimetres.
    # Transform first: a non-uniform block scale can turn a circular arc into an ellipse.
    size = path.bbox().size
    span = max(size.x, size.y, size.z)
    if not math.isfinite(span):
        raise ValueError("도면에 유한하지 않은 곡선 좌표가 있습니다.")
    tolerance = max(1e-12, span * (0.01 if overview else 1e-4))
    points = list(islice(path.flattening(tolerance), point_limit + 1))
    if len(points) > point_limit:
        raise SectionSizeLimit(f"단일 곡선의 표시점이 {point_limit:,}개를 초과합니다.")
    closed = bool(getattr(entity, "closed", False)) or kind == "CIRCLE"
    if points:
        # Compare in displacement coordinates, independent of the drawing's origin.
        closed = closed or points[0].distance(points[-1]) <= max(1e-12, span * 1e-12)
    return points, closed


def _read_drawing(data):
    if len(data) > MAX_DXF_BYTES:
        raise ValueError("DXF 도면은 128 MiB 이하로 읽을 수 있습니다.")
    try:
        with tempfile.TemporaryDirectory(prefix="geonx_section_") as work:
            file = Path(work) / "drawing.dxf"
            file.write_bytes(data)
            return ezdxf.readfile(file)
    except (OSError, UnicodeError, ezdxf.DXFError) as error:
        raise ValueError("DXF 도면을 읽을 수 없습니다.") from error


def list_section_layers(data: bytes) -> list[str]:
    """Read the declared layer table without decoding large ASCII geometry sections."""
    if len(data) > MAX_DXF_BYTES:
        raise ValueError("DXF 도면은 128 MiB 이하로 읽을 수 있습니다.")
    if data.startswith(b"AutoCAD Binary DXF"):
        return sorted((layer.dxf.name for layer in _read_drawing(data).layers), key=str.casefold)
    try:
        with TextIOWrapper(BytesIO(data), encoding="utf-8", errors="ignore") as stream:
            encoding = dxf_stream_info(stream).encoding
        names = set()
        in_layers, record = False, ""
        with TextIOWrapper(BytesIO(data), encoding=encoding, errors="replace") as stream:
            for code, value in ascii_tags_loader(stream):
                if code == 0:
                    if in_layers and value in ("ENDTAB", "ENDSEC"):
                        break
                    record = value
                elif code == 2:
                    if record == "TABLE":
                        in_layers = value == "LAYER"
                    elif in_layers and record == "LAYER":
                        names.add(value)
                    elif record == "SECTION" and value in ("BLOCKS", "ENTITIES"):
                        break
        return sorted(names, key=str.casefold)
    except (UnicodeError, ezdxf.DXFError) as error:
        raise ValueError("DXF의 레이어 목록을 읽을 수 없습니다.") from error


def inspect_section_dxf(data: bytes, include_layers=None, *, adaptive=False) -> dict:
    doc = _read_drawing(data)
    if adaptive:
        if len(doc.modelspace()) <= _MAX_ENTITIES:
            try:
                return _inspect_document(doc, include_layers, compact=False)
            except SectionSizeLimit:
                pass
        return _inspect_document(doc, include_layers, compact=True)
    return _inspect_document(doc, include_layers, compact=False)


def _inspect_document(doc, include_layers, compact):
    selected = None if include_layers is None else {layer.casefold() for layer in include_layers}

    hidden_layers = {layer.dxf.name.casefold() for layer in doc.layers if layer.is_off() or layer.is_frozen()}
    counts, skipped = Counter(), Counter()
    geometry = []
    visited = expanded = total_points = displayed = 0
    max_visits = _OVERVIEW_MAX_VISITS if compact else _MAX_VISITS
    max_entities = _OVERVIEW_MAX_ENTITIES if compact else _MAX_ENTITIES
    max_points = _OVERVIEW_MAX_POINTS if compact else _MAX_POINTS
    xy, paths, layer_ids = bytearray(), bytearray(), {}
    open_edges, closed_outlines = [], []
    candidate_edge_points = candidate_ring_points = 0
    identity = Matrix44()

    @lru_cache(maxsize=4096)
    def block_outline(entity):
        return _outline(entity, identity, overview=True)

    minimum = [math.inf] * 3
    maximum = [-math.inf] * 3

    def visit(entities, transform, parent_layer="0", names=(), instances=()):
        nonlocal visited, expanded, total_points, displayed
        nonlocal open_edges, closed_outlines, candidate_edge_points, candidate_ring_points
        for entity in entities:
            if names:
                expanded += 1
                if expanded > (max_visits if compact else 500_000):
                    raise SectionSizeLimit("블록 인스턴스 전개 한도를 초과합니다. 필요한 단면 범위만 내보내 주세요.")
            kind = entity.dxftype()
            raw_layer = entity.dxf.get("layer", "0")
            layer = parent_layer if raw_layer == "0" else raw_layer
            # A parent INSERT may have an unselected layer and still contain
            # selected explicitly layered children. Resolve layer 0 at every level.
            if selected is not None and kind != "INSERT" and layer.casefold() not in selected:
                continue
            visited += 1
            if visited > max_visits:
                raise SectionSizeLimit(f"블록 전개를 포함해 도면 객체 {max_visits:,}개를 초과합니다. 필요한 단면 범위만 내보내 주세요.")
            counts[(layer, kind)] += 1
            if entity.dxf.get("invisible", 0) or layer.casefold() in hidden_layers:
                skipped["INVISIBLE"] += 1
                continue
            handle = entity.dxf.get("handle", "") or ""
            if kind == "INSERT":
                name = entity.dxf.name
                if len(names) >= 32 or name.casefold() in {n.casefold() for n in names}:
                    raise ValueError("도면에 순환 참조 또는 32단계를 넘는 중첩 블록이 있습니다.")
                block = entity.block()
                if block is None or block.block.is_xref or block.block.is_xref_overlay:
                    skipped["EXTERNAL_OR_MISSING_BLOCK"] += 1
                    continue
                clip = XClip(entity)
                if clip.has_clipping_path and clip.is_clipping_enabled:
                    skipped["CLIPPED_INSERT"] += 1
                    continue
                copies = entity.dxf.get("row_count", 1) * entity.dxf.get("column_count", 1)
                if copies > max_visits:
                    raise SectionSizeLimit(f"배열 블록의 반복 수가 {max_visits:,}개를 초과합니다.")
                array = entity.mcount > 1
                for index, insert in enumerate(entity.multi_insert() if array else (entity,)):
                    if array:
                        visited += 1
                        if visited > max_visits:
                            raise SectionSizeLimit(f"배열 블록 전개가 {max_visits:,}개를 초과합니다.")
                    instance = f"{handle}[{index}]" if array else handle
                    visit(block, insert.matrix44() @ transform, layer, names + (name,), instances + (instance,))
                continue
            if kind not in _GEOMETRY or (kind == "POLYLINE" and (entity.is_poly_face_mesh or entity.is_polygon_mesh)):
                skipped[kind] += 1
                continue
            if compact and names and kind != "LINE":
                # Tessellate repeated CAD symbols once in block space; all copies
                # still get their individual WCS coordinates and visibility.
                local, closed = block_outline(entity)
                vectors = list(transform.transform_vertices(local))
            else:
                vectors, closed = _outline(entity, transform, overview=compact)
            if len(vectors) < 2:
                skipped["EMPTY_GEOMETRY"] += 1
                continue
            total_points += len(vectors)
            if displayed >= max_entities or total_points > max_points:
                raise SectionSizeLimit(f"표시 범위가 도형 {max_entities:,}개 또는 좌표 {max_points:,}개를 초과합니다. 필요한 단면 범위만 내보내 주세요.")
            displayed += 1
            if compact:
                index = layer_ids.setdefault(layer, len(layer_ids))
                paths.extend(_PATH.pack(index, len(vectors) | (0x80000000 if closed else 0)))
            straight = kind in {"LINE", "POLYLINE", "LWPOLYLINE"}
            keep = (not compact or (straight and (closed_outlines is not None if closed else open_edges is not None)))
            points = []
            for v in vectors:
                if not all(math.isfinite(n) for n in v):
                    raise ValueError("도면에 유한하지 않은 좌표가 있습니다.")
                for axis, number in enumerate(v):
                    minimum[axis] = min(minimum[axis], number)
                    maximum[axis] = max(maximum[axis], number)
                if compact:
                    xy.extend(_XY.pack(v.x, v.y))
                if keep:
                    points.append([v.x, v.y])
            if not keep:
                continue
            item = {"layer": layer, "type": kind, "points": points, "closed": closed,
                    "block_path": list(names), "block_name": names[-1] if names else "",
                    "insert_path": list(instances), "handle": "/".join((*instances, handle))}
            if not compact:
                geometry.append(item)
            elif closed:
                closed_outlines.append(item)
                candidate_ring_points += len(points)
                if len(closed_outlines) > _PICK_OUTLINE_LIMIT or candidate_ring_points > 35_000:
                    closed_outlines = None
            else:
                open_edges.append(item)
                candidate_edge_points += len(points)
                if len(open_edges) > 10_000 or candidate_edge_points > 35_000:
                    open_edges = None

    try:
        visit(doc.modelspace(), Matrix44())
    except (TypeError, ArithmeticError, ezdxf.DXFError) as error:
        raise ValueError("DXF 형상 또는 블록 좌표 변환을 읽을 수 없습니다.") from error
    notices = []
    extra = {}
    if compact:
        geometry = (open_edges or []) + (closed_outlines or [])
        extra["overview"] = {"layers": list(layer_ids), "paths": b64encode(paths).decode("ascii"),
                             "xy": b64encode(xy).decode("ascii")}
        notices.append("대형 도면의 곡선은 간략히 표시합니다. 외곽선이 잡히지 않는 건물은 ‘양 끝 찍기’로 하중 범위를 입력하세요.")
    if displayed and maximum[2] - minimum[2] > 1e-9:
        notices.append("도형의 Z좌표가 서로 다릅니다. 이 미리보기는 WCS의 X·Y 좌표를 표시합니다.")
    if skipped["EXTERNAL_OR_MISSING_BLOCK"] or skipped["CLIPPED_INSERT"]:
        notices.append("외부 참조, 정의가 없는 블록, 클리핑된 블록은 제외했습니다.")
    return {"format": "DXF", "insunits": int(doc.header.get("$INSUNITS", 0)),
            "counts": [{"layer": l, "type": t, "count": n} for (l, t), n in sorted(counts.items())],
            "geometry": geometry, "display_count": displayed, "skipped": dict(skipped), "notices": notices,
            "bounds": [minimum[0], minimum[1], maximum[0], maximum[1]] if displayed else None,
            "z_range": [minimum[2], maximum[2]] if displayed else None, **extra}
