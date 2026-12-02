"""CAD outlines that a user can designate as one building in a section view."""

from collections import Counter, defaultdict
from hashlib import sha256
import re

from shapely import STRtree, line_merge
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import polygonize, unary_union

from building_loads import (
    _OUTLINE_TYPES, _SURFACE, _connected_edges, _edge, _layer_name,
    _open_facade, _outline, _points, detect_buildings,
)


_GROUND_OR_TUNNEL = re.compile(
    r"터널|라이닝|굴착|록볼트|보강|지층|지질|지반|지하수|암반|도곽|도면틀|단면틀|"
    r"(?:^|[^a-z])(?:cs|rb|exc(?:v|avation)?|tunnels?|lining|mesh|soil|rock|strat\w*|"
    r"geol\w*|borders?|frames?|title\w*)(?=$|[^a-z])", re.I)


def _facade_area(line):
    """Close the footing for picking only when both real open ends lie at the base."""
    if not line.is_simple or line.is_closed:
        return None
    coordinates = list(line.coords)
    if not _open_facade(list(zip(coordinates, coordinates[1:]))):
        return None
    left, low, right, high = line.bounds
    a, b = coordinates[0], coordinates[-1]
    if max(a[1], b[1]) > low + 0.2 * (high-low) or abs(a[0]-b[0]) < 0.5 * (right-left):
        return None
    return _outline(coordinates)


def _coordinates(line):
    return [[x, y] for x, y in line.coords]


def _paths(geometry):
    """Separate the actual CAD strokes from the area on which a user may click."""
    paths, polygons, strokes = [], [], []

    def append(shape):
        if shape.geom_type == "Polygon":
            rings = [_coordinates(shape.exterior), *(_coordinates(h) for h in shape.interiors)]
            paths.extend(rings)
            polygons.append(rings)
        elif shape.geom_type == "LineString":
            points = _coordinates(shape)
            paths.append(points)
            strokes.append(points)
            area = _facade_area(shape)
            if area is not None:
                polygons.append([_coordinates(area.exterior)])
        elif shape.geom_type == "MultiLineString":
            merged = line_merge(shape)
            for line in merged.geoms if merged.geom_type == "MultiLineString" else (merged,):
                append(line)
        elif shape.geom_type in ("MultiPolygon", "GeometryCollection"):
            for part in shape.geoms:
                append(part)

    append(geometry)
    return {"paths": paths, "polygons": polygons, "strokes": strokes}


def _possible_outline(shape):
    """Check an unclassified object for two walls and a roof before making it pickable."""
    line = shape.exterior if shape.geom_type == "Polygon" else shape
    left, low, right, high = line.bounds
    span, height = right-left, high-low
    if span <= 0 or height <= 0:
        return False
    simplified = line.simplify(min(span, height) * 1e-7)
    points = list(simplified.coords)
    segments = list(zip(points, points[1:]))
    if not _open_facade(segments):
        return False
    # A flattened circle or tunnel arch can have two locally steep tangents.
    # Look for substantial straight wall segments on both sides of the object.
    walls = [(a[0]+b[0])/2 for a,b in segments
             if abs(a[1]-b[1]) >= height*0.25 and abs(a[0]-b[0]) <= 0.35*abs(a[1]-b[1])]
    return len(walls) >= 2 and max(walls)-min(walls) >= span*0.5


def _connected_shapes(edges):
    """Extract contours from a connected set of CAD edges in a single insert."""
    for component in _connected_edges(edges):
        if len(component) < 3:
            continue
        degree = Counter(point for segment in component for point in segment)
        if max(degree.values()) <= 2:
            line = line_merge(MultiLineString(sorted(component)))
            if line.geom_type == "LineString" and line.is_simple:
                shape = _outline(list(line.coords)) if line.is_closed else line
                if shape is not None and _possible_outline(shape):
                    yield shape
            continue
        # A branch can simply be a grade line touching the base or a floor joining
        # two walls. Do not join the outside envelope of an entire geological mesh.
        if len(component) > 2048:
            continue
        faces = polygonize([LineString(e) for e in sorted(component)])
        columns = defaultdict(list)
        for face in faces:
            if _possible_outline(face):
                left, _, right, _ = face.bounds
                columns[(left,right)].append(face)
        for floors in columns.values():
            combined = unary_union(floors) if len(floors) > 1 else floors[0]
            yield from (combined.geoms if combined.geom_type == "MultiPolygon" else (combined,))


def _manual_shapes(inspection, selected):
    polygons, segments, anchors = [], defaultdict(dict), []
    left, right = float("inf"), -float("inf")
    for entity in inspection.get("geometry", []):
        layer = _layer_name(entity.get("layer", ""))
        points = _points(entity)
        if len(points) < 2:
            continue
        left = min(left, min(p[0] for p in points))
        right = max(right, max(p[0] for p in points))
        names = [layer, *(_layer_name(n) for n in entity.get("block_path", []))]
        if any(_GROUND_OR_TUNNEL.search(n) or _SURFACE.search(n) for n in names):
            # Context for detecting a drawing-wide ground/frame envelope below.
            # A layer name never disqualifies a building drawn on that layer.
            anchors.append(Point(points[len(points)//2]))
        if entity.get("type") not in _OUTLINE_TYPES or (selected and layer.casefold() not in selected):
            continue
        if entity.get("closed") or points[0] == points[-1]:
            polygon = _outline(points)
            if polygon is not None and _possible_outline(polygon):
                polygons.append((polygon, layer))
        else:
            # Walls, roofs and grade edges may be drawn on different CAD layers.
            # Joining identical endpoints in world coordinates preserves their
            # actual contour. Separate placed blocks still have separate topology.
            group = segments[tuple(entity.get("insert_path") or [])]
            for a,b in zip(points, points[1:]):
                edge = _edge(a,b)
                if edge not in group or layer < group[edge]:
                    group[edge] = layer

    shapes = polygons
    for edges in segments.values():
        for geom in _connected_shapes(edges):
            line = geom.exterior if geom.geom_type == "Polygon" else geom
            coords = list(line.coords)
            layers = sorted({edges[key] for a,b in zip(coords,coords[1:]) if (key := _edge(a,b)) in edges})
            shapes.append((geom, ", ".join(layers)))
    anchors = STRtree(anchors)
    footprints = [geom for geom, _ in shapes if geom.geom_type == "Polygon"]
    footprint_tree = STRtree(footprints)
    for geom, layer in shapes:
        region = geom if geom.geom_type == "Polygon" else _facade_area(geom)
        if region is not None:
            xmin, _, xmax, _ = region.bounds
            if xmax - xmin >= 0.9 * (right-left):
                if len(anchors.query(region, predicate="contains")):
                    continue
                # A drawing-wide frame may have no semantic metadata at all.
                # Two well-separated smaller facades within it must remain
                # available to the user instead of being swallowed by the frame.
                enclosed = [footprints[i].bounds for i in footprint_tree.query(region, predicate="contains")
                            if footprints[i].area < region.area * 0.20]
                if len(enclosed) > 1:
                    gap = max(b[0] for b in enclosed) - min(b[2] for b in enclosed)
                    if gap > 0.30 * (xmax - xmin):
                        continue
        yield geom, layer, region


def build_pick_targets(inspection, building_layers=None):
    """Return stable object IDs and accurate hit paths in raw section XY coordinates.

    Automatic candidates retain their recognition IDs. Manual-only candidates provide
    a selectable outline on otherwise unclassified layers; they are not buildings
    until the user clicks them. Each polygons entry is [exterior, *holes].
    """
    results, known, known_regions = [], set(), []
    for candidate in detect_buildings(inspection, building_layers, include_geometry=True):
        geom = candidate.pop("_geometry")
        paths = _paths(geom)
        results.append({**candidate, **paths, "automatic": True})
        known.add(candidate["id"])
        if paths["polygons"]:
            known_regions.extend(Polygon(r[0], r[1:]) for r in paths["polygons"])
        else:
            known_regions.append(geom)

    selected = {_layer_name(name).casefold() for name in (building_layers or [])}
    recognized = STRtree(known_regions)
    manual = []
    for geom, layer, region in _manual_shapes(inspection, selected):
        outline = region if region is not None else geom
        key = sha256(outline.simplify(0).normalize().wkb).hexdigest()[:16]
        if (key in known or len(recognized.query(geom, predicate="covered_by"))
                or len(recognized.query(outline, predicate="covers"))):
            continue
        known.add(key)
        manual.append((geom, layer, region, key))
    regions = [region for _, _, region, _ in manual if region is not None]
    tree = STRtree(regions)
    for geom, layer, region, key in sorted(manual, key=lambda item: (item[0].bounds, item[3])):
        # A separate window outline inside a wall contour denotes the same building.
        area = region.area if region is not None else 0.
        if any(regions[i].area > area for i in tree.query(geom, predicate="covered_by")):
            continue
        xmin, ymin, xmax, ymax = geom.bounds
        results.append({"id": key, "label": "미지정 외곽선", "layer": layer,
                        "x_min": xmin, "x_max": xmax, "y_min": ymin, "y_max": ymax,
                        "automatic": False, "source": "manual_outline", "confidence": "확인 필요",
                        "reason": "클릭하여 건물로 지정할 수 있는 외곽선", **_paths(geom)})
    return results
