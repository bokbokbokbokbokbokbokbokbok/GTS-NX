"""Keep raw editable cells and user-defined columns separate from solver properties."""
from unicodedata import normalize
from uuid import uuid4

from soil_materials import FIELDS


GRID_FIELDS = ("name", "unit_weight_kn_m3", "cohesion_kpa", "friction_angle_deg",
               "young_modulus_mpa", "poisson_ratio", "kx_m_s")
GRID_HEADERS = ["구분", "단위중량 (kN/m³)", "점착력 (kPa)", "내부마찰각 (°)",
                "변형계수 (MPa)", "포아송비", "투수계수 (cm/s)"]


def grid_snapshot(raw, nonce):
    if not isinstance(raw, dict):
        raise ValueError("편집표의 행과 열을 확인하세요.")
    headings, rows = raw.get("headers"), raw.get("rows")
    if (not isinstance(headings, list) or not 7 <= len(headings) <= 23
            or any(not isinstance(h, str) or len(h) > 64 for h in headings)
            or not isinstance(rows, list) or len(rows) > 249
            or any(not isinstance(r, list) or len(r) != len(headings)
                   or any(not isinstance(c, str) or len(c) > 256 for c in r) for r in rows)):
        raise ValueError("편집표는 249개 지층과 추가 16열 이내로 입력하세요.")
    base = raw.get("baseline_names", [])
    unit = raw.get("permeability_unit", "cm/s")
    if (unit not in ("cm/s", "m/s") or not isinstance(base, list) or len(base) > 249
            or any(not isinstance(s, str) or len(s) > 256 for s in base)):
        raise ValueError("편집표의 투수계수 단위와 분류명을 확인하세요.")
    return {"headers": headings.copy(), "rows": [r.copy() for r in rows], "baseline_names": base.copy(),
            "permeability_unit": unit, "nonce": nonce}


def extra_columns(extras, row_count):
    if not isinstance(extras, list) or len(extras) > 16:
        raise ValueError("추가 열은 16개 이내로 입력하세요.")
    def key(name):
        return "".join(normalize("NFKC", name).casefold().split())
    standard = {"구분", "지반명", "지층명", "단위중량", "변형계수", "점착력", "내부마찰각", "투수계수",
                *GRID_FIELDS, *FIELDS, *GRID_HEADERS, *FIELDS.values()}
    seen = {key(name) for name in standard}
    result = {}
    for item in extras:
        name = item.get("name") if isinstance(item, dict) else None
        values = item.get("values") if isinstance(item, dict) else None
        if (not isinstance(name, str) or not name.strip() or len(name) > 64
                or any(c in name for c in "\n\t\r")):
            raise ValueError("추가 열에 64자 이내의 열 이름을 입력하세요.")
        name = name.strip()
        normalized = key(name)
        if normalized in seen:
            raise ValueError(f"추가 열 이름 ‘{name}’이 기존 항목과 중복됩니다.")
        if (not isinstance(values, list) or len(values) != row_count
                or any(not isinstance(v, str) or len(v) > 256 for v in values)):
            raise ValueError(f"추가 열 ‘{name}’의 셀 개수나 길이를 확인하세요.")
        seen.add(normalized)
        result[name] = values
    return result


def assigned_metadata(draft, material_ids):
    metadata = draft.get("table_metadata", {})
    values = {mid: fields.copy() for mid, fields in metadata.get("values_by_material_id", {}).items()
              if mid in material_ids and fields}
    columns = [name for name in metadata.get("columns", ()) if any(name in fields for fields in values.values())]
    return {"columns": columns, "values_by_material_id": values} if columns else None


def sync_material_grid(draft):
    """Refresh changed individual inputs without clearing other unfinished grid cells."""
    current = {m["id"]: tuple(m.get(f) for f in GRID_FIELDS) for m in draft["materials"] if m.get("name")}
    previous = draft.get("grid_materials", {})
    meta = draft.get("table_metadata", {})
    values = meta.get("values_by_material_id", {})
    old_extra = draft.get("grid_extra", {})
    if current == previous and old_extra == values:
        return
    draft["grid_materials"] = current
    draft["grid_extra"] = {mid: v.copy() for mid, v in values.items()}
    grid = draft.setdefault("grid_draft", {"headers": GRID_HEADERS.copy(), "rows": [], "baseline_names": [],
                                          "permeability_unit": "cm/s", "from_catalog": True})
    draft.pop("grid_preview", None)
    draft.pop("grid_error", None)
    headers, rows = grid["headers"], grid["rows"]
    for column in meta.get("columns", ()):
        if column not in headers:
            headers.append(column)
            for row in rows:
                row.append("")
    for mid, old in previous.items():
        if mid not in current:
            for i, row in enumerate(rows):
                if row[0] == old[0]:
                    baseline = grid["baseline_names"]
                    row[:] = [baseline[i] if i < len(baseline) else ""] + [""] * (len(headers) - 1)
                    break
    for mid, fields in current.items():
        before = previous.get(mid)
        if fields == before and values.get(mid) == old_extra.get(mid):
            continue
        names = [name for name in (before[0] if before else None, fields[0]) if name]
        row = next((r for name in names for r in rows if r[0] == name), None)
        restore = row is None
        if row is None:
            row = next((r for r in rows if not any(r)), None)
        if row is None:
            row = [""] * len(headers)
            rows.append(row)
        for j, value in enumerate(fields):
            if not restore and before is not None and before[j] == value:
                continue
            if j == 6 and value is not None and grid["permeability_unit"] == "cm/s":
                value *= 100
            row[j] = "" if value is None else value if isinstance(value, str) else format(value, ".15g")
        for title, value in values.get(mid, {}).items():
            if not restore and value == old_extra.get(mid, {}).get(title):
                continue
            row[headers.index(title)] = value
    grid["nonce"] = uuid4().hex


def component_snapshot(draft):
    grid = draft.get("grid_draft")
    if not grid or not grid.get("from_catalog"):
        return grid
    return {"rows": [grid["headers"][:7], *(row[:7] for row in grid["rows"])],
            "extras": [{"name": name, "values": [row[j] for row in grid["rows"]]}
                       for j, name in enumerate(grid["headers"][7:], start=7)],
            "nonce": grid["nonce"], "permeability_unit": grid["permeability_unit"]}
