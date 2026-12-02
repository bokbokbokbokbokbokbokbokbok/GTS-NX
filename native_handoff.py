"""Export the current GeoNX model as editable design data for preparing a GTS NX model."""

import csv
import hashlib
import io
import json
import math
from zipfile import ZIP_DEFLATED, ZipFile

import ezdxf
from shapely.geometry import Polygon

from groundwater import _profile


def _signed_payload_for_drawing(plan, schema, drawing_sha256):
    if not isinstance(plan, dict) or plan.get("valid") is not True:
        return None
    payload = plan.get("payload")
    if (not isinstance(payload, dict) or payload.get("schema") != schema or not drawing_sha256
            or payload.get("drawing_sha256") != drawing_sha256 or payload.get("coordinate_system") != "section XY"
            or payload.get("drawing_unit") not in ("m", "mm", "cm", "ft", "in")):
        return None
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, OverflowError):
        return None
    return payload if hashlib.sha256(encoded).hexdigest() == plan.get("sha256") else None


def groundwater_plan_for_drawing(plan, drawing_sha256):
    """Use only a complete plan signed for this DWG and its current water inputs."""
    payload = _signed_payload_for_drawing(plan, "gts-groundwater-v1", drawing_sha256)
    if payload is None:
        return None
    initial = payload.get("initial")
    if (not isinstance(initial, dict) or initial.get("complete") is not True
            or initial.get("mode") not in ("cad", "depth", "elevation")):
        return None
    try:
        interval = payload.get("x_range_m")
        heads = [initial.get("left_head_m"), initial.get("right_head_m")]
        if (not isinstance(interval, list) or len(interval) != 2
                or not all(type(v) in (int, float) and math.isfinite(v) for v in [*interval, *heads])
                or not 0 < interval[1] - interval[0] < math.inf):
            return None
        points = _profile(initial.get("points_m"))
        if [points[0][0], points[-1][0]] != interval or [points[0][1], points[-1][1]] != heads:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    return plan


def soil_plan_for_drawing(plan, drawing_sha256, coupled):
    """Check assigned CAD material regions before requesting a native model change."""
    from soil_materials import material_issues

    payload = _signed_payload_for_drawing(plan, "gts-soils-v1", drawing_sha256)
    if payload is None or plan.get("active") is not True or payload.get("unassigned_regions") != "require_model_material":
        return None
    materials, regions = payload.get("materials"), payload.get("regions")
    if (not isinstance(materials, list) or not materials or not all(isinstance(m, dict) for m in materials)
            or not isinstance(regions, list) or not regions or material_issues(materials, coupled)):
        return None
    material_ids = {m["id"] for m in materials}
    region_ids = set()
    for region in regions:
        if not isinstance(region, dict):
            return None
        region_id, material_id, rings = region.get("id"), region.get("material_id"), region.get("rings_m")
        if (not isinstance(region_id, str) or not region_id.strip() or region_id in region_ids
                or not isinstance(material_id, str) or material_id not in material_ids
                or not isinstance(rings, list) or not rings):
            return None
        for ring in rings:
            if (not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]
                    or not all(isinstance(p, list) and len(p) == 2 and
                               all(type(v) in (float, int) and -1e308 < v < 1e308 for v in p) for p in ring)):
                return None
        polygon = Polygon(rings[0], rings[1:])
        if not polygon.is_valid or not 0 < polygon.area < math.inf:
            return None
        if "reinforcement" in region:
            from soil_reinforcement import valid_region_reinforcement
            if not valid_region_reinforcement(region, materials):
                return None
        region_ids.add(region_id)
    return plan


def solver_water_stages(result):
    """Read native phreatic lines in the drawing section's metre coordinate system."""
    if (not isinstance(result, dict) or result.get("schema") != "gts-groundwater-result-v1"
            or result.get("source") != "GTS NX" or result.get("unit") != "m"
            or result.get("coordinate_system") != "section XY"):
        raise ValueError("작업 서버의 GTS NX 단계별 수위선 형식과 좌표계를 확인하세요.")
    stages = result.get("stages")
    if not isinstance(stages, dict) or not stages:
        raise ValueError("작업 서버가 단계별 GTS NX 수위선을 제공하지 않았습니다.")
    profiles = {}
    for name, points in stages.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("결과 수위선에 단계명과 두 개 이상의 좌표가 필요합니다.")
        profiles[name] = _profile(points)
    return profiles


def _csv(header, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False)


def _geometry_dxf(model, groups):
    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.M
    doc.appids.new("GEONX")
    doc.layers.new("NODES", dxfattribs={"color": 8})
    for (_, _, kind), layer in groups.items():
        doc.layers.new(layer, dxfattribs={"color": {"triangle": 8, "beam": 5, "truss": 2}[kind]})
    space = doc.modelspace()
    for nid, (x, y) in model.nodes.items():
        point = space.add_point((x, y, 0), dxfattribs={"layer": "NODES"})
        point.set_xdata("GEONX", [(1000, str(nid))])
    for e in model.elements:
        coordinates = [(*model.nodes[n], 0) for n in e.nodes]
        attribs = {"layer": groups[e.group, e.material, e.kind]}
        if e.kind == "triangle":
            entity = space.add_3dface(coordinates, dxfattribs=attribs)
        else:
            entity = space.add_line(*coordinates, dxfattribs=attribs)
        entity.set_xdata("GEONX", [(1000, str(e.id))])
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode(doc.output_encoding)


def _wireframe(model):
    """One LINE per unordered pair of endpoint coordinates, including coincident support edges."""
    kinds = {"triangle": 1, "beam": 2, "truss": 4}
    edges = {}
    for element in model.elements:
        points = [model.nodes[n] for n in element.nodes]
        segments = [(points[0], points[1])]
        if element.kind == "triangle":
            segments.extend([(points[1], points[2]), (points[2], points[0])])
        for p, q in segments:
            key = (p, q) if p < q else (q, p)
            edges[key] = edges.get(key, 0) | kinds[element.kind]

    doc = ezdxf.new("R2010")
    doc.units = ezdxf.units.M
    space = doc.modelspace()
    layer_names = {}
    counts = {}
    for (a, b), mask in edges.items():
        if mask not in layer_names:
            name = "_".join(s for bit, s in ((1, "FACE_EDGE"), (2, "BEAM"), (4, "TRUSS")) if bit & mask)
            doc.layers.new(name, dxfattribs={"color": 2 if mask & 4 else 5 if mask & 2 else 8})
            layer_names[mask] = name
            counts[mask] = 0
        space.add_line((*a, 0), (*b, 0), dxfattribs={"layer": layer_names[mask]})
        counts[mask] += 1
    stream = io.StringIO()
    doc.write(stream)
    legend = _csv(["CAD 레이어", "삼각요소 변", "보 요소", "트러스 요소", "선 개수"],
                  ([layer_names[m], bool(m & 1), bool(m & 2), bool(m & 4), counts[m]] for m in sorted(layer_names)))
    return stream.getvalue().encode(doc.output_encoding), legend


def make_handoff_zip(model, serialized):
    """Create a model setup packet. The exact JSON is the request payload for a compatible bridge."""
    groups = {key: f"E{i:04d}_{key[2].upper()}" for i, key in enumerate(
        sorted({(e.group, e.material, e.kind) for e in model.elements}), start=1)}
    stream = io.BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED, compresslevel=5) as z:
        z.writestr("model.json", serialized.encode("utf-8"))
        z.writestr("단면요소망.dxf", _geometry_dxf(model, groups))
        wireframe, legend = _wireframe(model)
        z.writestr("단면선형.dxf", wireframe)
        z.writestr("선형레이어.csv", legend)
        z.writestr("레이어.csv", _csv(["CAD 레이어", "요소망 세트", "재료 키", "요소 유형"],
                                    ([layer, *key] for key, layer in groups.items())))
        z.writestr("절점.csv", _csv(["절점", "X (m)", "Y (m)"], ([n, *p] for n, p in model.nodes.items())))
        z.writestr("요소.csv", _csv(
            ["요소", "유형", "절점1", "절점2", "절점3", "재료 키", "요소망 세트", "두께 (m)", "면적 (m²)",
             "단면2차모멘트 (m⁴)", "매입 연결", "초기응력 XX (kPa)", "초기응력 YY (kPa)", "초기응력 XY (kPa)"],
            ([e.id, e.kind, *e.nodes, *([] if e.kind == "triangle" else [""]), e.material, e.group,
              e.thickness if e.kind == "triangle" else "", e.area if e.kind != "triangle" else "",
              e.inertia if e.kind == "beam" else "", e.embedded, *e.initial_stress] for e in model.elements)))
        z.writestr("재료.csv", _csv(["재료 키", "이름", "탄성계수 (kPa)", "포아송비", "단위중량 (kN/m³)"],
                                  ([key, m.name, m.E, m.nu, m.gamma] for key, m in model.materials.items())))
        z.writestr("경계조건.csv", _csv(["절점", "구속 자유도"], ([n, _json(axes)] for n, axes in model.constraints.items())))
        z.writestr("절점하중.csv", _csv(["절점", "FX (kN)", "FY (kN)"], ([n, *load] for n, load in model.nodal_loads.items())))
        z.writestr("관찰절점.csv", _csv(["이름", "절점"], model.probes.items()))
        z.writestr("시공단계.csv", _csv(
            ["순서", "단계명", "활성 세트", "비활성 세트", "변경 재료", "하중 계수", "변위 초기화"],
            ([i, s.name, _json(s.activate), _json(s.deactivate), _json(s.material_changes), s.load_factor,
              s.reset_displacement] for i, s in enumerate(model.stages, start=1))))
    return stream.getvalue()
