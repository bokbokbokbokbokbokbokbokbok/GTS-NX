"""Select building and traffic loads on a CAD cross section."""

import hashlib
import json
import math
from pathlib import Path

import streamlit as st

from cad_picker_widget import cad_picker
from pick_geometry import build_pick_targets
from dwg_input import convert_dwg_to_dxf, validate_dwg
from section_geometry import inspect_section_dxf, resolve_road_selection


_UNITS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "ft": 0.3048, "in": 0.0254}
_CAD_UNITS = {0: "미지정", 1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}


def _drawing_changed():
    for key in ("section_drawing", "section_geometry", "section_supports_road_lines", "section_error", "section_loads",
                "native_job", "native_job_files", "native_job_status",
                "building_selection", "pick_target_cache", "water_draft", "section_groundwater",
                "section_water_result", "soil_draft", "soil_regions_cache", "section_soils"):
        st.session_state.pop(key, None)
    st.session_state.pop("native_job_input", None)


def _canonical_digest(value):
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _add_building(selection, target):
    number = selection["next_number"]
    item = {key: target[key] for key in ("id", "x_min", "x_max", "y_min", "y_max") if key in target}
    item.update(number=number, pressure_kpa=None)
    selection["items"].append(item)
    selection["next_number"] = number + 1
    selection["active_id"] = item["id"]
    selection["active_road_id"] = None
    return item


def _same_footprint(a, b):
    if any(key not in item for item in (a, b) for key in ("y_min", "y_max")):
        return False
    # Snapping and a transformed CAD path can round the same endpoint differently.
    tolerance = min(a["x_max"] - a["x_min"], b["x_max"] - b["x_min"]) * 1e-7
    return (abs(a["x_min"] - b["x_min"]) <= tolerance
            and abs(a["x_max"] - b["x_max"]) <= tolerance
            and a["y_min"] <= b["y_max"] + tolerance and b["y_min"] <= a["y_max"] + tolerance)


def _accept_road_pick(selection, event, inspection):
    roads = selection["roads"]
    updated = False
    if event["kind"] == "road_line":
        target = resolve_road_selection(inspection, event.get("segments"))
        if target is None:
            return False
        ids = {line["id"] for line in target["segments"]}
        item = next((r for r in roads if ids == {line["id"] for line in r.get("segments", [])}), None)
        if item is None:
            # A road selected with the previous two-point tool may already carry a pressure.
            item = next((r for r in roads if not r.get("segments") and _same_footprint(r, target)), None)
            if item is not None:
                item.update(target)
                updated = True
        if item is None:
            number = selection["next_road_number"]
            item = {**target, "id": f"road-{number}", "number": number,
                    "pressure_kpa": selection.get("new_road_pressure", 13.0)}
            roads.append(item)
            selection["next_road_number"] += 1
    else:
        item = next((r for r in roads if r["id"] == event.get("id")), None)
        if item is None:
            return False
    changed = selection.get("active_road_id") != item["id"]
    selection["active_road_id"] = item["id"]
    return changed or updated


def _accept_picks(selection, message, view_id, targets, inspection):
    """Apply each distinct UI click once, including clicks buffered during a rerun."""
    if not isinstance(message, dict) or message.get("view_id") != view_id:
        return False
    events = message.get("events", [message])
    if not isinstance(events, list):
        return False
    by_id = {target["id"]: target for target in targets}
    selected = {item["id"] for item in selection["items"]}
    seen = selection["seen"].setdefault(view_id, [])
    changed = False
    for event in events[-32:]:
        if not isinstance(event, dict) or event.get("view_id") != view_id:
            continue
        nonce, ident = event.get("nonce"), event.get("id")
        if not isinstance(nonce, str) or not nonce or len(nonce) > 128 or nonce in seen:
            continue
        seen.append(nonce)
        if event.get("kind") in ("load_pressure", "load_remove"):
            group, active = (("roads", "active_road_id") if event.get("object_type") == "road"
                             else ("items", "active_id"))
            item = next((item for item in selection[group] if item["id"] == ident), None)
            if item is None:
                continue
            if event["kind"] == "load_remove":
                selection[group].remove(item)
                if group == "items":
                    selected.discard(ident)
                if selection.get(active) == ident:
                    selection[active] = selection[group][-1]["id"] if selection[group] else None
                changed = True
            else:
                pressure = event.get("pressure_kpa")
                if type(pressure) in (int, float) and 0 <= pressure < math.inf:
                    changed |= item["pressure_kpa"] != pressure
                    item["pressure_kpa"] = pressure
            continue
        if event.get("kind") in ("road_line", "road_focus"):
            changed |= _accept_road_pick(selection, event, inspection)
            continue
        if event.get("kind") is not None or not isinstance(ident, str):
            continue
        if ident in selected:
            changed |= selection["active_id"] != ident or selection.get("active_road_id") is not None
            selection["active_id"] = ident
            selection["active_road_id"] = None
        elif ident in by_id:
            _add_building(selection, by_id[ident])
            selected.add(ident)
            changed = True
    del seen[:-64]
    return changed


def _publish_pressures(selection, drawing, unit):
    items = selection["items"]
    loads, missing = [], []
    roads = selection["roads"]
    for kind, label, group in [("building", "건물", items), ("road", "도로 교통하중", roads)]:
        for item in group:
            name = f'{item["number"]}번 {label}'
            q = item["pressure_kpa"]
            if q is None or not math.isfinite(q) or q < 0:
                missing.append(name)
            elif unit:
                ref = {kind + "_number": item["number"]}
                loads.append({"name": name, "x_min_m": item["x_min"] * _UNITS[unit],
                              "x_max_m": item["x_max"] * _UNITS[unit], "pressure_kpa": q,
                              **(ref if roads else {})})
    if missing:
        st.caption(", ".join(missing) + " 값을 입력하세요.")
    if (items or roads) and not unit:
        st.caption("하중 범위를 m로 환산할 실제 도면 좌표 단위를 선택하세요.")
    valid = not missing and (not (items or roads) or unit is not None)
    payload = {"schema": "gts-surface-surcharge-v2" if roads else "gts-building-surcharge-v1",
               "drawing_sha256": drawing["sha256"],
               "drawing_unit": unit, "coordinate_system": "section XY", "direction": "global -Y",
               "reference_width_m": 1.0, "pressure_basis": "horizontal_projection", "loads": loads}
    st.session_state["section_loads"] = {"valid": valid, "payload": payload, "sha256": _canonical_digest(payload)}
    if loads and valid:
        total = math.fsum((row["x_max_m"] - row["x_min_m"]) * row["pressure_kpa"] for row in loads)
        st.caption(f"건물 {len(items)}동 · 도로 {len(roads)}구간 · 단면 종방향 1 m당 하향 합력 {total:,.3f} kN")


def render_drawing(analysis_type="construction_stage"):
    coupled = analysis_type == "seepage_stress"
    if not coupled:
        st.session_state.pop("section_groundwater", None)
        st.session_state.pop("section_water_result", None)
        if "water_draft" in st.session_state:
            st.session_state["water_draft"].pop("context", None)
    upload = st.file_uploader("단면 DWG 업로드", type=["dwg"], key="section_dwg", on_change=_drawing_changed)
    if upload is None:
        if coupled:
            st.caption("단면 DWG를 올리면 굴착 전 지하수위를 입력할 수 있습니다.")
        st.caption("DWG를 올리면 설계지반정수 표를 입력하고 도면에서 지층과 건물, 도로를 선택할 수 있습니다.")
        return
    state = st.session_state
    if "section_drawing" not in state:
        data = upload.getvalue()
        try:
            validate_dwg(data)
        except ValueError as exc:
            st.error(str(exc))
            return
        state["section_drawing"] = {"name": Path(upload.name).name, "sha256": hashlib.sha256(data).hexdigest(), "data": data}
    drawing = state["section_drawing"]
    from soil_workspace import accept_soil_picks, prepare_soil_picker, render_material_editor
    table_panel = st.container()
    left, right = st.columns([1, 2.3], gap="large")
    with left:
        draft = render_material_editor(drawing, table_panel=table_panel)
        soil_panel = st.container()
    right.subheader("CAD 단면 미리보기")
    if "section_geometry" in state and (not state.get("section_supports_road_lines")
                                        or (coupled and "water_xlines" not in state["section_geometry"])):
        state.pop("section_geometry")
        state.pop("pick_target_cache", None)
    if state.get("section_error") and left.button("미리보기 다시 읽기"):
        state.pop("section_error")
    if "section_geometry" not in state and "section_error" not in state:
        try:
            with right, st.spinner("DWG의 단면 형상을 읽고 있습니다."):
                state["section_geometry"] = inspect_section_dxf(convert_dwg_to_dxf(drawing["data"]), adaptive=True)
                state["section_supports_road_lines"] = True
        except (ValueError, OSError) as exc:
            state["section_error"] = str(exc)
    if state.get("section_error"):
        right.warning(state["section_error"])
        return
    view_id = drawing["sha256"]
    inspection = state["section_geometry"]
    with left:
        unit = st.selectbox("실제 도면 좌표 단위", list(_UNITS), index=None, placeholder="좌표 단위 선택",
                            key="section_unit_" + drawing["sha256"])
        st.caption(f'CAD에 기록된 단위 {_CAD_UNITS.get(inspection["insunits"], inspection["insunits"])} · '
                   f'표시 형상 {inspection.get("display_count", len(inspection["geometry"])):,}개')
        with soil_panel:
            soil = prepare_soil_picker(draft, drawing, inspection, unit, _UNITS.get(unit), coupled, _canonical_digest)
        selection = state.setdefault("building_selection", {"items": [], "next_number": 1, "active_id": None, "seen": {}})
        selection.setdefault("roads", [])
        selection.setdefault("next_road_number", 1)
        water_panel = st.container() if coupled else None
        _publish_pressures(selection, drawing, unit)
        water = None
        if coupled and inspection.get("bounds"):
            from water_workspace import render_water_settings
            with water_panel:
                water = render_water_settings(drawing, inspection, unit, _UNITS.get(unit), _canonical_digest)
    with right:
        if inspection["geometry"] or inspection.get("overview"):
            cached = state.get("pick_target_cache")
            if not cached or cached[0] != view_id:
                cached = (view_id, build_pick_targets(inspection))
                state["pick_target_cache"] = cached
            targets = cached[1]
            road_id = selection.get("active_road_id")
            event = cad_picker(inspection["geometry"], targets, selection["items"], None if road_id else selection["active_id"],
                               view_id, key="cad_picker_" + view_id, overview=inspection.get("overview"),
                               bounds=inspection.get("bounds"), roads=selection["roads"], active_road_id=road_id,
                               water=water, soil=soil)
            changed = _accept_picks(selection, event, view_id, targets, inspection)
            if soil and event:
                changed |= accept_soil_picks(draft, event, view_id, soil)
            if water and event:
                from water_workspace import accept_water_picks
                changed |= accept_water_picks(state["water_draft"], event, view_id, water, inspection)
            if changed:
                st.rerun()
        else:
            st.info("모델 공간에서 표시할 2D 형상을 찾지 못했습니다.")
        for notice in inspection.get("notices", []):
            st.caption(notice)
