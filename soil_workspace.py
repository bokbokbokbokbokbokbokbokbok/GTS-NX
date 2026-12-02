"""Edit geotechnical design values and assign materials to faces of the uploaded DWG."""

import json
import math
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


def render_material_editor(drawing, table_panel=None):
    draft = st.session_state.setdefault("soil_draft", {"materials": [_new_material(1)], "next_number": 2,
                                                       "assignments": {}, "isotropic": {}, "selected": "soil-1"})
    from soil_table_import import render_table_import
    with table_panel if table_panel is not None else st.container():
        st.subheader("설계지반정수")
        render_table_import(draft, drawing["sha256"])
    return draft


def _cad_soil_options(draft, rows):
    from soil_materials import material_issues
    from pipe_reinforcement import pipe_parameters, reinforcement_properties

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
        modulus, cohesion = row["young_modulus_mpa"], row["cohesion_kpa"]
        variants = {}
        for size in ("small", "large"):
            for count in (2, 3):
                try:
                    result = reinforcement_properties(modulus, cohesion, pipe_parameters(size, count))
                except (ValueError, OverflowError):
                    continue
                variants[f"{size}-{count}"] = {field: result[field] for field in ("young_modulus_mpa", "cohesion_kpa")}
        options.append({"id": ident, "category": category, "name": name, "color": _color(ident),
                        "young_modulus_mpa": modulus, "cohesion_kpa": cohesion, "variants": variants,
                        "saturated_weight": row.get("saturated_unit_weight_kn_m3"), "ky": row.get("ky_m_s"),
                        "isotropic": draft["isotropic"].get(ident, True)})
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
    active = draft.get("selected", rows[0]["id"])
    active_name = "배정 해제" if active == _CLEAR else names[active]
    size, count = draft.get("pipe_choices", {}).get(active, ("none", None))
    if active != _CLEAR and size != "none":
        active_name = variant_name(active_name, size, count) if count and active_name else None
    has_input = bool(draft["assignments"]) or any(m["name"] or any(m[k] is not None for k in FIELDS) for m in rows)
    state = st.session_state
    state["section_soils"] = {"active": has_input, "valid": False}
    if not has_input:
        st.caption("표에서 지반정수를 적용하면 CAD 선택 목록에 표시됩니다.")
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
    context = (drawing["sha256"], active, active_name, size, count, draft.get("pipe_stages", {}).get(active), coupled)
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
            "active_id": active, "options": _cad_soil_options(draft, rows), "coupled": coupled,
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
        if "material_id" in event and target_id != _CLEAR:
            option = options[target_id]
            variant = event.get("pipe", "")
            stage = event.get("stage", "")
            if (not isinstance(variant, str) or (variant and variant not in option["variants"])
                    or not isinstance(stage, str) or len(stage) > 120):
                continue
            if soil.get("coupled") and "hydraulic" in event:
                hydraulic = event["hydraulic"]
                if not isinstance(hydraulic, dict):
                    continue
                weight, ky = hydraulic.get("saturated_weight"), hydraulic.get("ky")
                if any(value is not None and (type(value) not in (int, float)
                       or not 0 < value < math.inf) for value in (weight, ky)):
                    continue
                row = next(row for row in draft["materials"] if row["id"] == target_id)
                changed |= (row.get("saturated_unit_weight_kn_m3") != weight
                            or draft["isotropic"].get(target_id, True) != (ky is None)
                            or (ky is not None and row.get("ky_m_s") != ky))
                row["saturated_unit_weight_kn_m3"] = weight
                draft["isotropic"][target_id] = ky is None
                row["ky_m_s"] = row.get("kx_m_s") if ky is None else ky
        draft["seen"].append(nonce)
        reinforced = draft.setdefault("reinforced_regions", {})
        stages = draft.setdefault("region_stages", {})
        if target_id == _CLEAR:
            changed |= draft["assignments"].pop(rid, None) is not None
            reinforced.pop(rid, None)
            stages.pop(rid, None)
        else:
            if "material_id" in event:
                target = (variant.split("-")[0], int(variant[-1])) if variant else None
                stage = (stage.strip() or None) if target else None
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
