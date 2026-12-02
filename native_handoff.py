"""Export the current GeoNX model as editable design data for preparing a GTS NX model."""

import csv
import io
import json
from zipfile import ZIP_DEFLATED, ZipFile

import ezdxf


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
