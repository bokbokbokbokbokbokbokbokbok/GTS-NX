"""User-entered design soil parameters and their assignments to CAD faces."""

import math


FIELDS = {
    "unit_weight_kn_m3": "단위중량 γ (kN/m³)",
    "young_modulus_mpa": "변형계수 E (MPa)",
    "poisson_ratio": "포아송비 ν",
    "cohesion_kpa": "점착력 c (kPa)",
    "friction_angle_deg": "내부마찰각 φ (°)",
    "saturated_unit_weight_kn_m3": "포화단위중량 γsat (kN/m³)",
    "kx_m_s": "수평 투수계수 kx (m/s)",
    "ky_m_s": "수직 투수계수 ky (m/s)",
}


def material_issues(materials, coupled):
    if not isinstance(materials, list) or not materials:
        return ["지반명을 입력하세요."]
    errors, names, ids = [], set(), set()
    for index, material in enumerate(materials, start=1):
        if not isinstance(material, dict):
            return ["지반정수 입력 형식을 확인하세요."]
        ident, name = material.get("id"), material.get("name")
        if not isinstance(ident, str) or not ident or ident in ids:
            return ["지반의 식별자가 누락되거나 중복되었습니다."]
        ids.add(ident)
        if not isinstance(name, str) or not name.strip():
            errors.append(f"{index}번째 지반명을 입력하세요.")
            name = f"{index}번째 지반"
        elif name.strip().casefold() in names:
            errors.append(f"지반명 ‘{name}’이 중복되었습니다.")
        names.add(name.strip().casefold())
        missing = []
        for key, label in FIELDS.items():
            value = material.get(key)
            if value is None:
                if coupled or key not in ("kx_m_s", "ky_m_s", "saturated_unit_weight_kn_m3"):
                    missing.append(label.split(" (")[0])
                continue
            valid = type(value) in (int, float) and math.isfinite(value)
            if valid:
                if key == "poisson_ratio":
                    valid = -1 < value < 0.5
                elif key == "friction_angle_deg":
                    valid = 0 <= value < 90
                elif key == "cohesion_kpa":
                    valid = value >= 0
                else:
                    valid = value > 0
            if not valid:
                errors.append(f"{name} · {label}의 값 범위를 확인하세요.")
        if missing:
            errors.append(f"{name} · {', '.join(missing)} 값을 입력하세요.")
    return errors


def soil_plan(drawing_id, unit, scale, materials, assignments, regions, coupled):
    """Keep incomplete edits out of solver submissions while preserving them in the editor."""
    used = {r["id"]: r for r in regions}
    rows = [m for m in materials if m["name"].strip() or any(m.get(k) is not None for k in FIELDS)]
    if not rows and not assignments:
        return None, []
    used_ids = set(assignments.values())
    applied_rows = [m for m in rows if m["id"] in used_ids]
    errors = material_issues(applied_rows, coupled) if assignments else []
    names = [r["name"].strip().casefold() for r in rows if r["name"].strip()]
    if len(set(names)) != len(names):
        errors.append("서로 다른 지반은 구분되는 이름을 입력하세요.")
    if scale is None:
        errors.append("실제 도면 좌표 단위를 선택하세요.")
    if not assignments:
        errors.append("미리보기에서 지반을 적용할 지층 내부를 클릭하세요.")
    material_ids = {m["id"] for m in rows}
    if any(rid not in used or mid not in material_ids for rid, mid in assignments.items()):
        errors.append("현재 도면의 지층과 지반 배정을 확인하세요.")
    if errors:
        return None, errors
    assigned = []
    for rid, mid in sorted(assignments.items()):
        rings = [[[x*scale, y*scale] for x, y in ring] for ring in used[rid]["rings"]]
        if any(not math.isfinite(v) for ring in rings for point in ring for v in point):
            return None, ["도면 좌표의 단위와 범위를 확인하세요."]
        assigned.append({"id": rid, "material_id": mid, "rings_m": rings})
    return {"schema": "gts-soils-v1", "drawing_sha256": drawing_id, "drawing_unit": unit,
            "coordinate_system": "section XY", "unassigned_regions": "require_model_material",
            "materials": applied_rows, "regions": assigned}, []
