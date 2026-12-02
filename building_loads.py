"""Building outlines in drawing coordinates and projected gravity loads on a 2D FEM mesh."""
from collections import Counter, defaultdict
from hashlib import sha256
import math
import re
import unicodedata

from shapely import STRtree, union_all
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import polygonize


_BUILDING = re.compile(r"건축물|건물|건축.{0,3}(?:외곽|윤곽|외벽)|건옥|가옥|주택|주거동|상가동|아파트|빌딩|(?:^|[^a-z])(?:buildings?|bldgs?|blds?|apartments?|houses?)(?=$|[^a-z])", re.I)
_SURFACE = re.compile(r"지표면|지표선|지표고|(?:^|[^a-z])(?:ground[ _-]*(?:surface|level)|surface|G\.?L\.?)(?=$|[^a-z])", re.I)
_OTHER = re.compile(r"치수|문자|텍스트|설명|주석|기호|심볼|해치|중심선|인출|지시선|도로|창호|창문|계단|난간|보조선|"
                    r"(?:^|[^a-z])(?:anno\w*|dims?|dimensions?|texts?|symbols?|hatch\w*|roads?|windows?|doors?|stairs?|leaders?|center\w*)(?=$|[^a-z])", re.I)
_OUTLINE_TYPES = {"LINE", "POLYLINE", "LWPOLYLINE"}


def _layer_name(name):
    return unicodedata.normalize("NFKC", str(name)).strip()


def _edge(a, b):
    return (a, b) if a < b else (b, a)


def _outline(points):
    if len(set(points)) < 3:
        return None
    polygon = Polygon(points)
    if polygon.is_valid and polygon.area > 0:
        return polygon
    return None


def _connected_edges(edges):
    adjacent = defaultdict(set)
    for a, b in edges:
        adjacent[a].add(b)
        adjacent[b].add(a)
    unseen = set(adjacent)
    while unseen:
        pending = [unseen.pop()]
        component = set()
        while pending:
            node = pending.pop()
            for neighbor in adjacent[node]:
                component.add(_edge(node, neighbor))
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    pending.append(neighbor)
        yield component


def _open_facade(edges):
    """Keep a roof and two distinct, connected façades; a road marker is one line."""
    points = {point for segment in edges for point in segment}
    if len(points) < 4:
        return False
    left, right = min(p[0] for p in points), max(p[0] for p in points)
    bottom, top = min(p[1] for p in points), max(p[1] for p in points)
    width, height = right - left, top - bottom
    if width <= 0 or height <= 0:
        return False
    legs = []
    roof_intervals = []
    for (x1, y1), (x2, y2) in edges:
        dx, dy = abs(x2-x1), abs(y2-y1)
        if dy > 2*dx:
            legs.append((x1+x2)/2)
        elif dx >= dy and min(y1, y2) >= bottom + height*0.4:
            roof_intervals.append((min(x1,x2), max(x1,x2)))
    if not legs or max(legs) - min(legs) < width*0.5:
        return False
    # One roof may be composed of several adjacent line entities.
    end, covered = left, 0.
    for a, b in sorted(roof_intervals):
        covered += max(0., b-max(a,end))
        end = max(b,end)
    return covered >= width*0.5


def _points(entity):
    points = []
    try:
        for vertex in entity.get("points", []):
            p = tuple(round(float(value), 8) for value in vertex[:2])
            if len(p) != 2 or not all(math.isfinite(v) for v in p):
                return []
            if not points or p != points[-1]:
                points.append(p)
    except (ValueError, TypeError, OverflowError):
        return []
    return points


def _shapes(polygons, edges):
    faces = polygonize([LineString(e) for e in sorted(edges)])
    closed = [Polygon(poly.exterior) for poly in (*polygons, *faces)]
    # Repeated rings can occur as a polyline plus separate line entities.
    rings = list({p.normalize().wkb:p for p in closed}.values())
    tree = STRtree(rings)
    for index, polygon in enumerate(rings):
        if not any(i != index and rings[i].area > polygon.area for i in tree.query(polygon, predicate="within")):
            yield polygon, "closed_outline"
    used = {_edge(a,b) for p in closed for a,b in zip(p.exterior.coords, list(p.exterior.coords)[1:])}
    for component in _connected_edges(edges - used):
        if _open_facade(component):
            linework = MultiLineString(sorted(component))
            if not len(tree.query(linework, predicate="covered_by")):
                yield linework, "connected_facade"


def _rests_on_grade(polygon, grade_tree):
    if polygon.geom_type != "Polygon":
        return False
    bounds = polygon.envelope
    if bounds.area - polygon.area > bounds.area * 1.e-8:
        return False
    xmin, ymin, xmax, ymax = polygon.bounds
    tolerance = max(1.e-8, min(xmax-xmin,ymax-ymin)*1.e-7)
    base = LineString([(xmin,ymin),(xmax,ymin)])
    adjacent = grade_tree.query(base.buffer(tolerance))
    if not len(adjacent):
        return False
    # A single intersection or separated grade marks do not support a full footing.
    return union_all(grade_tree.geometries[adjacent]).buffer(tolerance).covers(base)


def detect_buildings(inspection, building_layers=None, *, include_geometry=False):
    """Return outlines in raw DXF XY. Explicit layer selection replaces name-based detection."""
    entities = inspection.get("geometry", [])
    selected = {_layer_name(name).casefold() for name in (building_layers or [])}
    grade = []
    if not selected:
        for entity in entities:
            layer = _layer_name(entity.get("layer", ""))
            if (_SURFACE.search(layer) and not _OTHER.search(layer) and
                    entity.get("type") in _OUTLINE_TYPES and not entity.get("closed")):
                points = _points(entity)
                if len(points) >= 2:
                    grade.append(LineString(points))
    grade_tree = STRtree(grade)
    polygons, segments, layers = defaultdict(list), defaultdict(set), defaultdict(set)
    block_names = {}
    for entity in entities:
        layer = _layer_name(entity.get("layer", ""))
        if entity.get("type") not in _OUTLINE_TYPES or _OTHER.search(layer):
            continue
        if selected and layer.casefold() not in selected:
            continue
        names = list(map(_layer_name, entity.get("block_path") or []))
        if any(_OTHER.search(name) for name in names):
            continue
        instances = entity.get("insert_path") or []
        named = [i for i,name in enumerate(names) if i < len(instances) and _BUILDING.search(name)]
        if named:
            index = named[-1]
            key = ("block", *map(str, instances[:index+1]))
            block_names[key] = names[index]
        elif selected or _BUILDING.search(layer):
            key = ("layer", layer)
        elif grade and layer == "0":
            key = ("grade_rectangle", layer)
        else:
            continue
        points = _points(entity)
        if len(points) < 2:
            continue
        layers[key].add(layer)
        if entity.get("closed") or points[0] == points[-1]:
            poly = _outline(points)
            if poly is not None:
                polygons[key].append(poly)
        else:
            segments[key].update(_edge(a,b) for a,b in zip(points, points[1:]))

    objects = []
    for key, group_layers in layers.items():
        shapes = list(_shapes(polygons[key],segments[key]))
        layer = ", ".join(sorted(group_layers))
        if key in block_names:
            if shapes:
                geometry = union_all([shape for shape,_ in shapes])
                objects.append((geometry,layer,"named_block",f"건물 블록 {block_names[key]}의 삽입 형상"))
            continue
        for shape,source in shapes:
            if key[0] == "grade_rectangle":
                if _rests_on_grade(shape, grade_tree):
                    objects.append((shape,layer,"surface_rectangle","이름이 확인된 지표선 위에 놓인 사각형 · 용도 확인 필요"))
            else:
                reason = "건물 레이어의 폐합 외곽선" if source == "closed_outline" else "건물 레이어에서 연결된 양측 외벽과 지붕선"
                objects.append((shape,layer,source,reason))

    candidates, seen = [], set()
    for geom, layer, source, reason in sorted(objects,key=lambda obj:(obj[0].bounds,obj[1],obj[2])):
        key = geom.normalize().wkb
        if key in seen:
            continue
        seen.add(key)
        xmin, ymin, xmax, ymax = geom.bounds
        candidates.append({"id":sha256(key).hexdigest()[:16], "label":f"건물 {len(candidates)+1}",
                           "x_min":xmin,"x_max":xmax,"y_min":ymin,"y_max":ymax,"layer":layer,"source":source,"reason":reason,
                           "confidence":"높음" if source in {"closed_outline","named_block"} else "확인 필요"})
        if include_geometry:
            candidates[-1]["_geometry"] = geom
    return candidates


def _surface_intervals(model, surface_edges):
    if not surface_edges:
        raise ValueError("지표면 요소변의 절점 쌍이 지정되지 않았습니다.")
    incidence, thickness = Counter(), {}
    for elem in model.elements:
        if elem.kind == "triangle":
            a,b,c = elem.nodes
            for pair in ((a,b),(b,c),(c,a)):
                key = _edge(*pair)
                incidence[key] += 1
                thickness[key] = float(elem.thickness)
    intervals = []
    for pair in surface_edges:
        if not isinstance(pair, (tuple,list)) or len(pair) != 2:
            raise ValueError("지표 요소변에는 두 절점 번호가 필요합니다.")
        a,b = pair
        if not all(type(n) is int for n in pair) or incidence.get(_edge(a,b)) != 1:
            raise ValueError("지표 절점 쌍이 삼각형 망의 외곽 요소변과 일치하지 않습니다.")
        if not math.isclose(thickness[_edge(a,b)], 1., rel_tol=1.e-12):
            raise ValueError("지표하중은 면외 단위폭 1 m인 지표 요소에 적용할 수 있습니다.")
        xa, xb = float(model.nodes[a][0]), float(model.nodes[b][0])
        if xa == xb:
            raise ValueError("지표 요소변의 수평 투영 폭이 0입니다.")
        intervals.append((xa,xb,a,b) if xa < xb else (xb,xa,b,a))
    intervals.sort()
    for first, second in zip(intervals, intervals[1:]):
        if second[0] < first[1]:
            raise ValueError("지표 요소변의 수평 범위가 중복됩니다.")
        if second[0] == first[1] and second[2] != first[3]:
            raise ValueError("인접한 지표 요소변의 끝 절점이 연결되지 않았습니다.")
    return intervals


def vertical_edge_forces(xa, xb, loaded_start, loaded_end, pressure_kpa):
    """Signed (FY_left,FY_right) in kN from a clipped interval on the ascending-x edge."""
    fraction_right = ((loaded_start-xa) + (loaded_end-xa)) / (2*(xb-xa))
    downward = pressure_kpa*(loaded_end-loaded_start)
    return -downward*(1-fraction_right), -downward*fraction_right


def numbered_load_identity(row):
    """A building and a road have independent positive-integer numbering."""
    fields = [key for key in ("building_number", "road_number") if isinstance(row, dict) and key in row]
    if len(fields) != 1 or type(row[fields[0]]) is not int or row[fields[0]] < 1:
        raise ValueError("하중마다 양의 정수로 된 건물 번호 또는 도로 번호 한 가지가 필요합니다.")
    field = fields[0]
    return field, row[field]


def apply_building_loads(model, loads, surface_edges=None):
    """Add uniform vertical footprint pressure (kPa) to a fresh Model and report signed nodal increments.

    The force acts per horizontal projected metre of the section and metre out of plane.
    Linear edge shape functions are integrated over each clipped footprint exactly.
    Existing nodal loads and overlapping surcharges add; engineering values are supplied by the caller.
    """
    if model.units != "m-kN-kPa" or model.analysis != "linear-elastic-plane-strain":
        raise ValueError("m·kN·kPa 단위를 사용하는 평면변형률 모델이 필요합니다.")
    if model.metadata.get("strip_width_m", 1.) != 1.:
        raise ValueError("지표하중을 적용할 모델의 면외 폭은 1 m여야 합니다.")
    if not isinstance(model.metadata.get("building_surcharges", []), list):
        raise ValueError("모델에 저장된 기존 건물 하중 목록을 확인하세요.")
    rows, forces, identities = [], defaultdict(float), set()
    intervals = []
    if loads:
        intervals = _surface_intervals(model, surface_edges if surface_edges is not None else model.metadata.get("surface_edges"))
    for row in loads:
        try:
            start,end,p = (float(row[key]) for key in ("x_min","x_max","pressure_kpa"))
        except (KeyError,ValueError,TypeError,OverflowError) as exc:
            raise ValueError("각 하중의 시작·끝 X(m)와 압력(kPa)을 숫자로 입력하세요.") from exc
        if not all(math.isfinite(v) for v in (start,end,p)) or p <= 0 or end <= start:
            raise ValueError("범위의 폭과 지표하중은 양수여야 합니다.")
        number_field = {}
        label = "건물"
        if "building_number" in row or "road_number" in row:
            field, number = numbered_load_identity(row)
            if (field, number) in identities:
                raise ValueError("같은 종류의 하중 번호가 중복되었습니다.")
            identities.add((field, number))
            number_field[field] = number
            label = f"도로 교통하중 R{number}" if field == "road_number" else f"{number}번 건물"
        cursor = start
        for xa,xb,a,b in intervals:
            lo,hi = max(start,xa),min(end,xb)
            if lo >= hi:
                continue
            if lo != cursor:
                raise ValueError("하중 범위 중 지표 요소변으로 연결되지 않은 구간이 있습니다.")
            left, right = vertical_edge_forces(xa, xb, lo, hi, p)
            forces[a] += left
            forces[b] += right
            cursor = hi
        if cursor != end:
            raise ValueError("하중 범위가 지표면 밖에 있거나 중간 구간이 비어 있습니다.")
        rows.append({**number_field, "label":str(row.get("label",label)), "x_min":start, "x_max":end,
                     "pressure_kpa":p,"downward_kn":p*(end-start)})
    total = math.fsum(r["downward_kn"] for r in rows)
    if not math.isfinite(total) or not math.isclose(-math.fsum(forces.values()),total,rel_tol=1.e-12):
        raise ValueError("지표하중 합계가 유효한 등가절점하중과 일치하지 않습니다.")
    reference_x = intervals[0][0] if intervals else 0.
    nodal_moment = math.fsum(fy * (model.nodes[n][0]-reference_x) for n,fy in forces.items())
    applied_moment = math.fsum(-r["downward_kn"] * ((r["x_min"]-reference_x)+(r["x_max"]-reference_x))/2
                               for r in rows)
    if not math.isfinite(applied_moment) or not math.isclose(nodal_moment,applied_moment, rel_tol=1.e-12, abs_tol=1.e-9):
        raise ValueError("등가절점하중의 모멘트가 분포하중의 모멘트와 일치하지 않습니다.")
    result = model.model_copy(deep=True)
    for node, increment in forces.items():
        fx,fy = result.nodal_loads.get(node,(0.,0.))
        if not math.isfinite(fy+increment):
            raise ValueError(f"절점 {node}의 수직하중 합이 유한 범위를 초과했습니다.")
        result.nodal_loads[node] = (fx,fy+increment)
    for row in rows:
        key = "road_surcharges" if "road_number" in row else "building_surcharges"
        existing = result.metadata.setdefault(key, [])
        if not isinstance(existing, list):
            raise ValueError("모델에 저장된 기존 지표하중 목록을 확인하세요.")
        existing.append(row)
    return result, {"reference_width_m":1., "total_downward_kn":total, "loads":rows,
                    "node_fy_kn":dict(forces), "moment_reference_x_m":reference_x,
                    "moment_kn_m":nodal_moment}
