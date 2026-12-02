"""Write vertical, static nodal forces to the GTS NX 2026 load-table format."""

from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
import math
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from shapely.geometry import LinearRing, Polygon

from building_loads import numbered_load_identity, vertical_edge_forces
from nfxp_artifacts import validate_mec


_SAMPLE = Path("C:/Program Files/MIDAS/GTS NX/Sample/LoadTable Sample.xlsx")
_SAMPLE_SHA = "ade5706ebf60aaf02a55e78a7b38194ec1555a1c9bc730e5b2ce1be19b215e82"
_CLEAN_TEMPLATE = Path(__file__).with_name("templates") / "gts_load_table.xlsx"
_XMLNS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_IGNORED_CARDS = {"CBAR", "CBEAM", "CROD", "CREROD", "CORD2R", "CORD2C", "CORD2S"}


def _number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("유한한 좌표와 하중값을 입력해야 합니다.")
    return value


def _mesh(mec):
    if not isinstance(mec, bytes) or not 0 < len(mec) <= 32 * 1024 * 1024:
        raise ValueError("32 MiB 이하의 MEC 해석 입력을 선택하세요.")
    validate_mec(mec)
    try:
        text = mec.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = mec.decode("cp949")
    parts = re.split(r"(?m)^BEGIN BULK[ \t]*\r?$", text)
    if len(parts) != 2 or not re.search(r"(?m)^ENDDATA\s*\Z", parts[1]):
        raise ValueError("BEGIN BULK와 ENDDATA가 있는 완전한 GTS NX MEC가 필요합니다.")
    coords, elements, types, thickness, units = {}, {}, {}, {}, []
    prop = None
    pressures = Counter()
    for line in parts[1].splitlines():
        if line.startswith("$$ Name of Property"):
            match = re.search(r"\[ID:(\d+)\]", line)
            prop = int(match[1]) if match else None
        elif line.startswith("$$ Type of Property") and prop is not None:
            types[prop] = line.partition("<")[2].partition(">")[0].strip()
        if not line or line[0] in " $,":
            continue
        f = [word.strip() for word in line.split(",")]
        key = f[0].upper()
        if key == "PARAM" and f[1].upper() == "UNITS":
            units.append(f[2].upper())
        elif key == "GRID":
            node = int(f[1])
            if node in coords or node <= 0:
                raise ValueError("중복되거나 잘못된 절점 번호가 있습니다.")
            if f[2] not in ("", "0") or len(f) > 6 and f[6] not in ("", "0"):
                raise ValueError("기본 전역좌표계에 정의된 GRID만 지원합니다.")
            coords[node] = tuple(_number(v) for v in f[3:6])
        elif key in ("CTRIA3", "CQUAD4"):
            eid, pid = int(f[1]), int(f[2])
            count = 3 if key == "CTRIA3" else 4
            nodes = tuple(int(v) for v in f[3:3+count])
            if eid in elements or len(set(nodes)) != count:
                raise ValueError("요소 번호 또는 요소 절점 연결이 올바르지 않습니다.")
            elements[eid] = (pid, nodes)
        elif key == "PSHELL":
            thickness[int(f[1])] = _number(f[3])
        elif key == "GRAV":
            direction = tuple(_number(v) for v in f[4:7])
            if f[2] not in ("", "0") or direction[0] or direction[1] >= 0 or direction[2] or _number(f[3]) <= 0:
                raise ValueError("중력이 전역 -Y 방향인 XY 단면만 지원합니다.")
        elif key in ("PLOADE1", "FORCE", "PLOAD", "PLOAD1", "PLOAD2", "PLOAD4"):
            pressures[key] += 1
        elif key.startswith("C") and key not in _IGNORED_CARDS:
            raise ValueError(f"지원하지 않는 좌표계 또는 요소 카드가 있습니다 ({key}).")
    if units != ["M-N-J-SEC"]:
        raise ValueError("MEC의 PARAM, UNITS에서 M-N-J-SEC 단위를 확인해야 합니다.")
    if not elements or len(elements) > 180000:
        raise ValueError("선형 삼각형 또는 사각형 평면변형률 요소 18만 개 이하를 지원합니다.")
    used = {p for p, _ in elements.values()}
    if any(types.get(p) != "Plane Strain" or not math.isclose(thickness.get(p, 0), 1.0)
           for p in used):
        raise ValueError("면 요소 속성이 두께 1 m인 Plane Strain인지 확인해야 합니다.")
    if any(len(point) != 3 or abs(point[2]) > 1e-8 for point in coords.values()):
        raise ValueError("전역 XY 평면(Z=0)의 절점 좌표만 지원합니다.")
    return coords, elements, dict(pressures)


def _signed_area(points):
    x0,y0 = points[0][:2]
    return math.fsum((a[0]-x0)*(b[1]-y0)-(a[1]-y0)*(b[0]-x0)
                     for a,b in zip(points, points[1:]+points[:1])) / 2


def _upper_boundary(coords, elements):
    # CCW ground elements have their material to the left of each directed edge.
    # Opposite interior edges cancel. Hole rings are clockwise, the outer ring CCW.
    directions = {}
    for _, nodes in elements.values():
        pts = [coords[n] for n in nodes]
        area = _signed_area(pts)
        if not math.isfinite(area) or not area or len(pts) == 4 and not Polygon(pts).is_valid:
            raise ValueError("면적이 없거나 교차하는 면 요소가 있습니다.")
        if area < 0:
            nodes = tuple(reversed(nodes))
        for a,b in zip(nodes, nodes[1:]+nodes[:1]):
            key = (min(a,b), max(a,b))
            if key not in directions:
                directions[key] = (a,b)
            elif directions[key] == (b,a):
                directions[key] = None
            else:
                raise ValueError("겹치거나 세 면 이상이 공유하는 요소변이 있습니다.")
    boundary = [v for v in directions.values() if v is not None]
    successor = dict(boundary)
    if len(successor) != len(boundary) or set(successor) != set(successor.values()):
        raise ValueError("외곽 경계가 분기되거나 끊어져 지표면을 확정할 수 없습니다.")
    rings = []
    while successor:
        first = next(iter(successor))
        ring = [first]
        current = successor.pop(first)
        while current != first:
            ring.append(current)
            current = successor.pop(current)
        polyline = LinearRing([coords[n][:2] for n in ring])
        if not polyline.is_simple:
            raise ValueError("외곽 경계가 교차합니다.")
        if polyline.is_ccw:
            rings.append(ring)
    if len(rings) != 1:
        raise ValueError("여러 지반영역이 분리되어 하나의 지표면을 확정할 수 없습니다.")
    ring = list(reversed(rings[0]))
    xmin, xmax = min(coords[n][0] for n in ring), max(coords[n][0] for n in ring)
    tol = max(1e-8, (xmax-xmin)*1e-9)
    def top_index(x):
        return max((i for i,n in enumerate(ring) if abs(coords[n][0]-x)<=tol),
                   key=lambda i: coords[ring[i]][1])
    left, right = top_index(xmin), top_index(xmax)
    chain = ring[left:right+1] if left < right else ring[left:] + ring[:right+1]
    if len(chain) < 2 or any(coords[b][0] - coords[a][0] <= tol for a,b in zip(chain,chain[1:])):
        raise ValueError("수직 단차, 돌출부 또는 중복 경계로 인해 단일 지표선 X 범위를 확정할 수 없습니다.")
    return [{"node": n, "x_m": coords[n][0], "y_m": coords[n][1]} for n in chain]


def inspect_surface(mec_bytes):
    """Return the connected upper exterior XY edge chain in original GTS node numbers."""
    try:
        coords, elements, pressure_cards = _mesh(mec_bytes)
        surface = _upper_boundary(coords, elements)
    except (ArithmeticError, KeyError, IndexError, UnicodeDecodeError) as error:
        raise ValueError("MEC의 요소 연결, 인코딩 또는 좌표 정의를 확인해 주세요.") from error
    return {"surface": surface, "model_x_range": [surface[0]["x_m"], surface[-1]["x_m"]],
            "existing_load_cards": pressure_cards, "mec_sha256": sha256(mec_bytes).hexdigest(),
            "mec_units": "M-N-J-SEC", "force_unit":"kN", "length_unit":"m", "strip_width_m":1}


def _fill_workbook(rows, set_name):
    # Only the installed verified blank template is preferred. Other hosts use
    # a blank reproduction of the 14 installed sheet names and header cells.
    template = _CLEAN_TEMPLATE
    if _SAMPLE.is_file() and _SAMPLE.stat().st_size == 19687 and sha256(_SAMPLE.read_bytes()).hexdigest() == _SAMPLE_SHA:
        template = _SAMPLE
    body = BytesIO()
    with ZipFile(template) as src, ZipFile(body, "w", compression=ZIP_DEFLATED) as target:
        for file in src.namelist():
            value = src.read(file)
            if file == "xl/worksheets/sheet2.xml":
                # Insert into Force only. Do not reserialize vendor XML extensions.
                close = re.search(rb"</((?:[a-zA-Z0-9]+:)?sheetData)>", value)
                if close is None:
                    raise ValueError("Force 시트의 하중 테이블을 확인할 수 없습니다.")
                pieces = []
                for i, load in enumerate(rows, 3):
                    row = ET.Element("row", r=str(i), xmlns=_XMLNS)
                    fields = [load.get("set_name", set_name), load.get("force_name", f"N{load['node']}"),
                              load["node"], None, 0, load["fy_kn"], 0]
                    for letter,v in zip("ABCDEFG", fields):
                        if v is None:
                            continue  # No spatial load function
                        cell = ET.SubElement(row, "c", r=f"{letter}{i}")
                        if isinstance(v, str):
                            cell.set("t","inlineStr")
                            ET.SubElement(ET.SubElement(cell,"is"),"t").text = v
                        else:
                            ET.SubElement(cell, "v").text = format(v, ".16g")
                    pieces.append(ET.tostring(row, encoding="utf-8"))
                value = value[:close.start()] + b"".join(pieces) + value[close.start():]
                value = value.replace(b'ref="A1:G2"', f'ref="A1:G{len(rows)+2}"'.encode(), 1)
            target.writestr(file, value)
    return body.getvalue()


def _force_balance(forces, xmin, ranges):
    try:
        total = _number(math.fsum(p["fy_kn"] for p in forces))
        moment = _number(math.fsum((p["x_m"]-xmin)*p["fy_kn"] for p in forces))
        required_total = _number(math.fsum(-q*(b-a) for a,b,q in ranges))
        expected_moment = _number(math.fsum(-q*(b-a)*((a-xmin)+(b-xmin))/2 for a,b,q in ranges))
    except OverflowError as exc:
        raise ValueError("하중과 좌표가 계산 가능한 수치 범위를 벗어났습니다.") from exc
    if not math.isclose(total, required_total, rel_tol=1e-10, abs_tol=1e-9) or not math.isclose(
            moment, expected_moment, rel_tol=1e-10, abs_tol=1e-9):
        raise ValueError("절점 하중 합계 또는 모멘트가 입력 구간 적분과 일치하지 않습니다.")
    return total, moment


def prepare_load_table(mec_bytes, loads, *, per_building=False):
    """Integrate simultaneous positive-down kPa bands for a 1 m strip.

    per_building exports individual B or R sets for numbered buildings and roads.
    """
    result = inspect_surface(mec_bytes)
    surface = result["surface"]
    xmin, xmax = result["model_x_range"]
    totals = defaultdict(float)
    ranges = []
    if not isinstance(loads,(list,tuple)) or not 1 <= len(loads) <= 100:
        raise ValueError("하중 구간을 1~100개 입력해 주세요.")
    if per_building:
        identities = [numbered_load_identity(load) for load in loads]
        if len(set(identities)) != len(identities):
            raise ValueError("같은 종류의 하중 번호가 중복되었습니다.")
    load_sets, workbook_rows = [], []
    node_by_id = {p["node"]: p for p in surface} if per_building else {}
    for index, load in enumerate(loads):
        try:
            start, end, pressure = (_number(load[k]) for k in ("x_min_m", "x_max_m", "pressure_kpa"))
        except (KeyError, TypeError, OverflowError) as exc:
            raise ValueError("각 하중 구간에 시작 X, 끝 X(m), 압력(kPa)이 필요합니다.") from exc
        if not xmin <= start < end <= xmax or pressure <= 0:
            raise ValueError(f"하중은 양수여야 하며 X 구간은 지표 범위 {xmin:.6f}~{xmax:.6f} m 안에 있어야 합니다.")
        ranges.append((start,end,pressure))
        band_forces = defaultdict(float) if per_building else totals
        for a,b in zip(surface, surface[1:]):
            left = max(start, a["x_m"])
            right = min(end, b["x_m"])
            if right <= left:
                continue
            fy_a, fy_b = vertical_edge_forces(a["x_m"], b["x_m"], left, right, pressure)
            band_forces[a["node"]] += fy_a
            band_forces[b["node"]] += fy_b
        if per_building:
            field, number = identities[index]
            is_road = field == "road_number"
            prefix = f"R{number}" if is_road else f"B{number}"
            if len(workbook_rows) + len(band_forces) > 1_048_574:
                raise ValueError("절점 하중 수가 Excel Force 시트의 최대 행 수를 초과합니다.")
            rows = []
            for node, fy in band_forces.items():
                rows.append({**node_by_id[node], "fy_kn":fy})
                totals[node] += fy
            total, moment = _force_balance(rows, xmin, [(start,end,pressure)])
            signature = (prefix if is_road else number, start, end, pressure)
            stamp = sha256((result["mec_sha256"] + repr(signature)).encode()).hexdigest()[:12]
            name = f"{prefix}_도로 교통하중_{stamp}" if is_road else f"{prefix}_{stamp}"
            load_sets.append({field:number, "name":name, "total_fy_kn":total,
                              "moment_about_xmin_kn_m":moment, "node_count":len(rows)})
            workbook_rows.extend({**p, "set_name":name, "force_name":f"{prefix}_N{p['node']}"} for p in rows)
    forces = [{**p,"fy_kn":totals[p["node"]]} for p in surface if p["node"] in totals]
    total, moment = _force_balance(forces, xmin, ranges)
    identity = sorted(ranges)
    if per_building:
        # Keep the original building-only filename for existing project records.
        identifiers = identities if any(field == "road_number" for field, _ in identities) else [n for _, n in identities]
        identity = sorted(zip(identifiers, ranges))
    stamp = sha256((result["mec_sha256"] + repr(identity)).encode()).hexdigest()[:12]
    set_name = "DWG_SURFACE_" + stamp
    if per_building:
        return {**result, "forces":forces, "total_fy_kn":total, "load_set":None, "load_sets":load_sets,
                "moment_about_xmin_kn_m":moment, "filename":f"{set_name}.xlsx",
                "data":_fill_workbook(workbook_rows, None)}
    return {**result, "forces": forces, "total_fy_kn": total, "load_set": set_name,
            "moment_about_xmin_kn_m": moment, "filename": f"{set_name}.xlsx",
            "data": _fill_workbook(forces, set_name)}
