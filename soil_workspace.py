"""Edit geotechnical design values and assign materials to faces of the uploaded DWG."""

import json
import hashlib
from pathlib import Path
from uuid import uuid4

import streamlit as st

from soil_materials import FIELDS, soil_plan
from soil_regions import build_soil_regions


_COLORS = ("#a66737", "#4d8872", "#6676a6", "#ad665e", "#8b7543", "#846496", "#387e94")
_CLEAR = "unassign"
_SOIL_CATEGORIES = ("매립층", "퇴적층", "풍화토", "풍화암", "암질", "암반등급", "단층파쇄대")


def _new_material(number):
    return {"id": f"soil-{number}", "name": "", **dict.fromkeys(FIELDS)}


def _color(ident):
    return _COLORS[(int(ident.split("-")[1])-1) % len(_COLORS)]


def _add_material(draft):
    number = draft["next_number"]
    draft["materials"].append(_new_material(number))
    draft["next_number"] += 1
    draft["selected"] = f"soil-{number}"


def _remove_material(draft, ident):
    draft["materials"] = [m for m in draft["materials"] if m["id"] != ident]
    draft["assignments"] = {rid: mid for rid, mid in draft["assignments"].items() if mid != ident}
    draft.get("table_metadata", {}).get("values_by_material_id", {}).pop(ident, None)
    if "reinforced_regions" in draft:
        draft["reinforced_regions"] = {rid: spec for rid, spec in draft["reinforced_regions"].items()
                                        if rid in draft["assignments"]}
    if "region_stages" in draft:
        draft["region_stages"] = {rid: stage for rid, stage in draft["region_stages"].items() if rid in draft["assignments"]}
    if draft["materials"]:
        draft["selected"] = draft["materials"][0]["id"]
    else:
        _add_material(draft)


def _rename_material(row, key):
    row["name"] = st.session_state[key].strip()


def _select_material(draft, key):
    draft["selected"] = st.session_state[key]


def _edit_soil_field(row, field, widget_key):
    row[field] = st.session_state[widget_key]


def render_material_editor(drawing, coupled, table_panel=None):
    state = st.session_state
    draft = state.setdefault("soil_draft", {"materials": [_new_material(1)], "next_number": 2,
                                            "assignments": {}, "isotropic": {}})
    prefix = "soil_" + drawing["sha256"]
    from soil_table_import import render_table_import
    with table_panel if table_panel is not None else st.container():
        st.subheader("설계지반정수")
        render_table_import(draft, drawing["sha256"])
    rows = draft["materials"]
    names = {m["id"]: m["name"] or "새 지반 " + m["id"].split("-")[1] for m in rows}
    if draft["assignments"]:
        names[_CLEAR] = "배정 해제"
    selected = draft.get("selected")
    if selected not in names:
        selected = rows[0]["id"]
    choices = hashlib.sha256(json.dumps(names, ensure_ascii=False).encode()).hexdigest()[:16]
    picker_key = f"{prefix}_active_{choices}_{draft.get('revision', 0)}"
    pick, add = st.columns([3, 1], vertical_alignment="bottom")
    ident = pick.selectbox("배정할 지반", options=list(names), index=list(names).index(selected),
                           format_func=names.get, key=picker_key, on_change=_select_material, args=(draft, picker_key))
    add.button("지반 추가", on_click=_add_material, args=(draft,), key=prefix + "_add")
    draft["selected"] = ident
    if ident == _CLEAR:
        st.caption("지층 지정 도구로 배정을 해제할 영역을 클릭하세요.")
        return draft
    row = next(m for m in rows if m["id"] == ident)
    record_key = f"{prefix}_{ident}_{draft.get('revision', 0)}"
    name_key = record_key + "_name"
    row["name"] = st.text_input("지반명", value=row["name"], key=name_key,
                                placeholder="예: 매립층, 풍화토, 풍화암", on_change=_rename_material,
                                args=(row, name_key)).strip()
    hints = {"young_modulus_mpa": "1 MPa = 1,000 kPa",
             "poisson_ratio": "−1보다 크고 0.5보다 작은 값을 입력하세요.",
             "saturated_unit_weight_kn_m3": "침투-응력 연계해석에 필요합니다."}
    for group in (list(FIELDS)[:3], list(FIELDS)[3:6]):
        for column, field in zip(st.columns(3), group):
            row[field] = column.number_input(FIELDS[field], value=row[field], key=record_key + field,
                                             format="%.9g", placeholder="값 입력", help=hints.get(field),
                                             on_change=_edit_soil_field, args=(row, field, record_key + field))
    if coupled:
        same = st.checkbox("수평·수직 투수계수 동일 (ky = kx)", value=draft["isotropic"].get(ident, True),
                           key=record_key + "_isotropic")
        draft["isotropic"][ident] = same
        left, right = st.columns(2)
        field = "kx_m_s"
        row[field] = left.number_input(FIELDS[field], value=row[field], key=record_key + field,
                                       format="%.8g", placeholder="예: 1e-7", on_change=_edit_soil_field,
                                       args=(row, field, record_key + field))
        if not same:
            field = "ky_m_s"
            row[field] = right.number_input(FIELDS[field], value=row[field], key=record_key + field,
                                            format="%.8g", placeholder="값 입력")
    from soil_reinforcement import render_reinforcement
    render_reinforcement(draft, row, record_key)
    if len(rows) > 1 or row["name"]:
        st.button("선택한 지반 삭제", key=record_key + "_delete", on_click=_remove_material,
                  args=(draft, ident), help="이 지반과 연결한 영역 배정도 해제됩니다.")
    return draft


def _cad_soil_options(draft, rows):
    from soil_materials import material_issues
    from soil_reinforcement import variant_name

    extra = draft.get("table_metadata", {}).get("values_by_material_id", {})
    options = []
    for row in rows:
        ident, name = row["id"], row["name"]
        if material_issues([row], coupled=False):
            continue
        category = next((value.strip() for key, value in extra.get(ident, {}).items()
                         if key.strip() in ("분류", "카테고리", "대분류") and value.strip()), None)
        if category is None:
            category = next((group for group in _SOIL_CATEGORIES
                             if name == group or name.startswith(group + " ")), "기타 지반")
        size, count = draft.get("pipe_choices", {}).get(ident, (None, None))
        label = variant_name(name, size, count) if size in ("small", "large") and count in (2, 3) else name
        options.append({"id": ident, "category": category, "name": label, "color": _color(ident)})
    if draft["assignments"]:
        options.append({"id": _CLEAR, "category": "배정 관리", "name": "배정 해제", "color": "#687580"})
    return options


def prepare_soil_picker(draft, drawing, inspection, unit, scale, coupled, digest):
    from soil_reinforcement import attach_reinforcements, variant_name
    rows = [m.copy() for m in draft["materials"]]
    for row in rows:
        if not coupled:
            row["kx_m_s"] = row["ky_m_s"] = None
        elif draft["isotropic"].get(row["id"], True):
            row["ky_m_s"] = row["kx_m_s"]
    names = {m["id"]: m["name"] for m in rows}
    active = draft["selected"]
    active_name = "배정 해제" if active == _CLEAR else names[active]
    size, count = draft.get("pipe_choices", {}).get(active, ("none", None))
    if active != _CLEAR and size != "none":
        active_name = variant_name(active_name, size, count) if count and active_name else None
    has_input = bool(draft["assignments"]) or any(m["name"] or any(m[k] is not None for k in FIELDS) for m in rows)
    state = st.session_state
    state["section_soils"] = {"active": has_input, "valid": False}
    if not has_input:
        st.caption("지반명을 입력한 뒤 미리보기의 ‘지층 지정’으로 같은 지반을 여러 영역에 배정할 수 있습니다.")
        return None
    cached = state.get("soil_regions_cache")
    if not cached or cached["drawing"] != drawing["sha256"]:
        try:
            regions = build_soil_regions(inspection)
            error = None
        except ValueError as exc:
            regions, error = [], str(exc)
        cached = {"drawing": drawing["sha256"], "regions": regions, "error": error}
        state["soil_regions_cache"] = cached
    regions = cached["regions"]
    assigned = draft["assignments"]
    reinforced = draft.setdefault("reinforced_regions", {})
    if cached["error"]:
        st.warning(cached["error"])
    elif not regions:
        st.caption("닫힌 지층 영역을 찾지 못했습니다. 단면에서 지층 경계가 외곽선과 연결되어 있는지 확인하세요.")
    else:
        st.caption(f"도면에 배정한 지층 {len(assigned)}곳 · CAD에서 지반을 고르고 영역 안쪽을 클릭하세요.")
    context = (drawing["sha256"], active, active_name, size, count, draft.get("pipe_stages", {}).get(active))
    if draft.get("context") != context:
        draft.update(context=context, scope=uuid4().hex, seen=[])
    settings, problems = soil_plan(drawing["sha256"], unit, scale, rows, assigned, regions, coupled)
    if settings is not None:
        from soil_grid import assigned_metadata
        extra = assigned_metadata(draft, {m["id"] for m in settings["materials"]})
        if extra:
            settings["table_metadata"] = extra
        attach_reinforcements(settings, reinforced, draft.get("region_stages"))
        state["section_soils"] = {"active": True, "valid": True, "payload": settings, "sha256": digest(settings)}
        st.download_button("지반정수·지층 배정 저장 (.json)", json.dumps(settings, ensure_ascii=False, indent=2),
                           file_name=Path(drawing["name"]).stem + "_soils.json", mime="application/json", on_click="ignore")
    elif problems:
        st.caption("  \n".join(problems))
    def label(rid, mid):
        return variant_name(names[mid], *reinforced[rid]) if rid in reinforced else names[mid]
    return {"scope_id": draft["scope"], "regions": regions, "active_name": active_name or None,
            "active_id": active, "options": _cad_soil_options(draft, rows),
            "active_color": "#687580" if active == _CLEAR else _color(active),
            "assignments": {rid: {"name": label(rid, mid), "color": _color(mid)} for rid, mid in assigned.items() if mid in names}}


def accept_soil_picks(draft, message, drawing_id, soil):
    if not isinstance(message, dict) or message.get("view_id") != drawing_id:
        return False
    events = message.get("events", [message])
    if not isinstance(events, list):
        return False
    by_id = {r["id"] for r in soil["regions"]}
    options = {option["id"]: option for option in soil.get("options", [])}
    changed = False
    for event in events[-32:]:
        if (not isinstance(event, dict) or event.get("kind") != "soil_region" or event.get("view_id") != drawing_id
                or event.get("soil_scope_id") != soil["scope_id"]):
            continue
        target_id = event.get("material_id", draft["selected"])
        if not isinstance(target_id, str):
            continue
        if "material_id" in event:
            if target_id not in options or options[target_id]["name"] != event.get("material_name"):
                continue
        elif not soil["active_name"] or event.get("material_name") != soil["active_name"]:
            continue
        rid, nonce = event.get("id"), event.get("nonce")
        if (not isinstance(rid, str) or rid not in by_id or not isinstance(nonce, str)
                or not 0 < len(nonce) <= 128 or nonce in draft["seen"]):
            continue
        draft["seen"].append(nonce)
        reinforced = draft.setdefault("reinforced_regions", {})
        stages = draft.setdefault("region_stages", {})
        if target_id == _CLEAR:
            changed |= draft["assignments"].pop(rid, None) is not None
            reinforced.pop(rid, None)
            stages.pop(rid, None)
        else:
            size, count = draft.get("pipe_choices", {}).get(target_id, ("none", None))
            target = (size, count) if size != "none" and count in (2, 3) else None
            stage = (draft.get("pipe_stages", {}).get(target_id) or None) if target else None
            changed |= (draft["assignments"].get(rid) != target_id or reinforced.get(rid) != target
                        or stages.get(rid) != stage)
            draft["assignments"][rid] = target_id
            if target:
                reinforced[rid] = target
            else:
                reinforced.pop(rid, None)
            if stage:
                stages[rid] = stage
            else:
                stages.pop(rid, None)
    del draft["seen"][:-64]
    return changed
