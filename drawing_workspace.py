"""CAD section preview, building surcharges and GTS NX load-table transfer."""

import hashlib
import json
import math
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import streamlit as st

from cad_picker_widget import cad_picker
from pick_geometry import build_pick_targets
from dwg_input import convert_dwg_to_dxf, validate_dwg
from section_geometry import inspect_section_dxf


_UNITS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "ft": 0.3048, "in": 0.0254}
_CAD_UNITS = {0: "미지정", 1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m"}


def _drawing_changed():
    for key in ("section_drawing", "section_geometry", "section_error", "section_loads",
                "native_job", "native_job_files", "native_job_status", "load_table_result",
                "building_selection", "pick_target_cache"):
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


def _span_target(event, bounds):
    if not bounds:
        return None
    points = [event.get(field) for field in ("x1", "y1", "x2", "y2")]
    if not all(isinstance(v, (float, int)) and not isinstance(v, bool)
               and -1e308 < v < 1e308 for v in points):
        return None
    x1, y1, x2, y2 = points
    left, right = sorted((x1, x2))
    low, high = sorted((y1, y2))
    if not (bounds[0] <= left < right <= bounds[2] and bounds[1] <= low <= high <= bounds[3]):
        return None
    if not math.isfinite(right - left):
        return None
    ident = "span-" + _canonical_digest([float(v) for v in (left, right, low, high)])[:20]
    return {"id": ident, "x_min": left, "x_max": right, "y_min": low, "y_max": high}


def _accept_road_pick(selection, event, bounds):
    roads = selection["roads"]
    if event["kind"] == "road_span":
        target = _span_target(event, bounds)
        if target is None:
            return False
        item = next((r for r in roads if _same_footprint(r, target)), None)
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
    return changed


def _accept_picks(selection, message, view_id, targets, bounds=None):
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
        if event.get("kind") in ("road_span", "road_focus"):
            changed |= _accept_road_pick(selection, event, bounds)
            continue
        if event.get("kind") == "span":
            span = _span_target(event, bounds)
            if span is None:
                continue
            ident = span["id"]
            by_id[ident] = span
        if not isinstance(ident, str):
            continue
        if ident not in selected and ident in by_id:
            target = by_id[ident]
            for item in selection["items"]:
                if (ident.startswith("span-") or item["id"].startswith("span-")) and _same_footprint(item, target):
                    ident = item["id"]
                    break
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


def _edit_ranges(selection, drawing_id):
    items = {item["number"]: item for item in selection["items"]}
    with st.expander("건물 범위 수정·직접 추가"):
        number = st.selectbox("편집 대상", [0, *items], key="range_choice_" + drawing_id,
                              format_func=lambda n: f"{n}번 건물" if n else "새 건물 직접 추가")
        item = items.get(number, {})
        form_key = f"building_range_{drawing_id}_{number or selection['next_number']}_"
        with st.form(form_key + ("edit" if number else "add")):
            a, b = st.columns(2)
            start = a.number_input("시작 X", value=item.get("x_min"), format="%.6f")
            end = b.number_input("끝 X", value=item.get("x_max"), format="%.6f")
            save = st.form_submit_button("건물 범위 저장" if number else "범위로 건물 추가")
        if save:
            if start is None or end is None or not (math.isfinite(start) and math.isfinite(end) and start < end):
                st.warning("시작 X와 더 큰 끝 X를 도면 좌표로 입력하세요.")
            elif number:
                item.update(x_min=start, x_max=end)
                selection["active_id"] = item["id"]
                selection["active_road_id"] = None
                st.rerun()
            else:
                _add_building(selection, {"id": f'manual-{selection["next_number"]}', "x_min": start, "x_max": end})
                st.rerun()


def _edit_road_pressures(selection, drawing_id):
    roads = selection["roads"]
    st.subheader("도로 교통하중")
    if not roads:
        selection["new_road_pressure"] = st.number_input(
            "도로 교통하중 (kPa)", min_value=0.0, value=selection.get("new_road_pressure", 13.0),
            key="new_road_q_" + drawing_id)
        st.caption("미리보기에서 ‘도로 양 끝 찍기’를 누르고 도로의 양 끝을 클릭하세요.")
    for road in roads:
        number = road["number"]
        prefix = "현재 선택 · " if road["id"] == selection.get("active_road_id") else ""
        st.caption(f'{prefix}{number}번 도로 · 도면 X {road["x_min"]:g} ~ {road["x_max"]:g}')
        pressure, remove = st.columns([3, 1], vertical_alignment="bottom")
        key = f'{drawing_id}_{number}'
        road["pressure_kpa"] = pressure.number_input(f"{number}번 도로 교통하중 (kPa)", min_value=0.0,
                                                    value=road["pressure_kpa"], key="road_q_" + key)
        if remove.button("제외", key="remove_road_" + key, help=f"{number}번 도로 제외"):
            roads.remove(road)
            if selection.get("active_road_id") == road["id"]:
                selection["active_road_id"] = roads[-1]["id"] if roads else None
            st.rerun()


def _edit_pressures(selection, drawing, unit):
    items = selection["items"]
    st.subheader(f"선택한 건물 {len(items)}동")
    if items and not selection.get("active_road_id"):
        active = next(item for item in items if item["id"] == selection["active_id"])
        st.caption(f'현재 선택 · {active["number"]}번 건물 · 도면 X {active["x_min"]:g} ~ {active["x_max"]:g}')
    elif not items:
        st.caption("미리보기에서 하중을 적용할 건물을 순서대로 클릭하세요.")
    for item in items:
        number = item["number"]
        pressure, remove = st.columns([3, 1], vertical_alignment="bottom")
        key = f'{drawing["sha256"]}_{number}'
        q = pressure.number_input(f"{number}번 건물 하중 (kPa)", min_value=0.0, value=item["pressure_kpa"],
                                  placeholder="하중 입력", key="pressure_" + key,
                                  help=f'도면 X {item["x_min"]:g} ~ {item["x_max"]:g} · 수직 하향 등분포하중')
        if remove.button("제외", key="remove_" + key, help=f"{number}번 건물 제외"):
            items.remove(item)
            if selection["active_id"] == item["id"]:
                selection["active_id"] = items[-1]["id"] if items else None
            st.rerun()
        item["pressure_kpa"] = q
    _edit_ranges(selection, drawing["sha256"])
    _edit_road_pressures(selection, drawing["sha256"])
    loads, refs, missing = [], [], []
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
                refs.append(ref)
    if missing:
        st.caption(", ".join(missing) + " 값을 입력하세요.")
    if (items or roads) and not unit:
        st.caption("하중 범위를 m로 환산할 실제 도면 좌표 단위를 선택하세요.")
    valid = not missing and (not (items or roads) or unit is not None)
    payload = {"schema": "gts-surface-surcharge-v2" if roads else "gts-building-surcharge-v1",
               "drawing_sha256": drawing["sha256"],
               "drawing_unit": unit, "coordinate_system": "section XY", "direction": "global -Y",
               "reference_width_m": 1.0, "pressure_basis": "horizontal_projection", "loads": loads}
    st.session_state["section_loads"] = {"valid": valid, "payload": payload, "sha256": _canonical_digest(payload),
                                       "load_refs": refs}
    if loads and valid:
        total = math.fsum((row["x_max_m"] - row["x_min_m"]) * row["pressure_kpa"] for row in loads)
        st.caption(f"건물 {len(items)}동 · 도로 {len(roads)}구간 · 단면 종방향 1 m당 하향 합력 {total:,.3f} kN")


def render_drawing():
    left, right = st.columns([1.1, 1.25], gap="large")
    with left:
        upload = st.file_uploader("단면 DWG 업로드", type=["dwg"], key="section_dwg", on_change=_drawing_changed)
    with right:
        st.subheader("CAD 단면 미리보기")
    if upload is None:
        right.caption("DWG를 올리면 도면에서 건물을 선택하고 도로 교통하중의 적용 구간을 지정할 수 있습니다.")
        return
    state = st.session_state
    if "section_drawing" not in state:
        data = upload.getvalue()
        try:
            validate_dwg(data)
        except ValueError as exc:
            left.error(str(exc))
            return
        state["section_drawing"] = {"name": Path(upload.name).name, "sha256": hashlib.sha256(data).hexdigest(), "data": data}
    drawing = state["section_drawing"]
    if state.get("section_error") and left.button("미리보기 다시 읽기"):
        state.pop("section_error")
    if "section_geometry" not in state and "section_error" not in state:
        try:
            with right, st.spinner("DWG의 단면 형상을 읽고 있습니다."):
                state["section_geometry"] = inspect_section_dxf(convert_dwg_to_dxf(drawing["data"]), adaptive=True)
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
        selection = state.setdefault("building_selection", {"items": [], "next_number": 1, "active_id": None, "seen": {}})
        selection.setdefault("roads", [])
        selection.setdefault("next_road_number", 1)
        _edit_pressures(selection, drawing, unit)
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
                               bounds=inspection.get("bounds"), roads=selection["roads"], active_road_id=road_id)
            if _accept_picks(selection, event, view_id, targets, inspection.get("bounds")):
                st.rerun()
        else:
            st.info("모델 공간에서 표시할 2D 형상을 찾지 못했습니다.")
        for notice in inspection.get("notices", []):
            st.caption(notice)


def render_load_transfer():
    plan = st.session_state.get("section_loads")
    if not plan or not plan["valid"] or not any(r["pressure_kpa"] > 0 for r in plan["payload"]["loads"]):
        return
    from native_load_table import inspect_surface, prepare_load_table
    from nfxp_library import prepare_analysis_download
    with st.expander("GTS NX 지표하중표", expanded=True):
        st.write("같은 단면의 MEC에서 지표면 절점 번호를 읽어 GTS NX 하중 테이블을 만듭니다.")
        catalog = st.session_state.get("catalog_load_case")
        source = st.radio("하중을 적용할 요소망", ["MEC 업로드", "선택한 보관 모델"], horizontal=True) if catalog else "MEC 업로드"
        data = name = None
        if source == "MEC 업로드":
            upload = st.file_uploader("동일 단면 GTS 모델의 MEC", type=["mec"],
                                      key="building_mesh_" + plan["payload"]["drawing_sha256"])
            if upload is not None:
                name, data = upload.name, upload.getvalue()
        else:
            name = catalog["filename"]
            st.write(f'{catalog["case_label"]} · {name}')
            try:
                data = prepare_analysis_download(catalog["id"], "mec")["data"]
            except ValueError as exc:
                st.warning(str(exc))
                return
        if not data:
            return
        try:
            surface = inspect_surface(data)
            low, high = surface["model_x_range"]
            st.caption(f"GTS 지표면 X 범위 {low:g} ~ {high:g} m · 좌표계 XY")
            if surface.get("existing_load_cards"):
                st.caption("이 MEC에는 기존 하중이 있습니다. 새 하중표를 적용할 때 같은 위치의 건물·교통하중이 중복되는지 확인하세요.")
            shift = st.number_input("도면에서 모델로의 X 이동량 (m)", value=0.0,
                                    help="모델 X = 도면 X를 m로 환산한 값 + 이동량")
            loads = [{**r, **ref, "x_min_m": r["x_min_m"]+shift, "x_max_m": r["x_max_m"]+shift}
                     for r, ref in zip(plan["payload"]["loads"], plan["load_refs"]) if r["pressure_kpa"] > 0]
            nodes = surface["surface"]
            xs = [n["x_m"] for n in nodes]
            ys = [n["y_m"] for n in nodes]
            fig = go.Figure(go.Scatter(x=xs, y=ys, mode="lines+markers", name="GTS 지표면",
                                       marker=dict(size=4), line=dict(color="#427383"),
                                       text=[f'절점 {n["node"]}' for n in nodes]))
            for load in loads:
                start, end = max(low, load["x_min_m"]), min(high, load["x_max_m"])
                if start < end:
                    span = [start, *(x for x in xs if start < x < end), end]
                    fig.add_scatter(x=span, y=np.interp(span, xs, ys), mode="lines", line=dict(width=6),
                                    name=f'{load["name"]} · {load["pressure_kpa"]:g} kPa')
            fig.update_layout(height=220, margin=dict(l=10, r=10, t=8, b=5), legend=dict(orientation="h"),
                              xaxis_title="GTS X (m)", yaxis_title="GTS Y (m)")
            fig.update_yaxes(scaleanchor="x", scaleratio=1)
            st.plotly_chart(fig, width="stretch", key="load_target_preview", config={"displaylogo": False})
            token = _canonical_digest(["surface-load-sets-v2", hashlib.sha256(data).hexdigest(), plan["sha256"], shift])
            confirm = st.checkbox("선택한 MEC가 같은 단면이며 하중 구간 좌표가 일치합니다.", key="match_" + token)
            if st.button("GTS NX 하중표 생성", disabled=not confirm):
                state = prepare_load_table(data, loads, per_building=True)
                st.session_state["load_table_result"] = (token, state)
            result = st.session_state.get("load_table_result")
            if result and result[0] == token and confirm:
                table = result[1]
                st.download_button("GTS NX 하중표 다운로드 (.xlsx)", table["data"], file_name=table["filename"],
                                   mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                st.caption(f'지표면 절점 {len(table["forces"])}개 · 전체 FY {table["total_fy_kn"]:,.3f} kN')
                st.dataframe([{"하중 구간": (f'{entry["road_number"]}번 도로' if "road_number" in entry
                                            else f'{entry["building_number"]}번 건물'), "GTS 하중 세트": entry["name"],
                               "수직력 FY (kN)": entry["total_fy_kn"]} for entry in table["load_sets"]],
                             hide_index=True, width="stretch")
                st.write("GTS NX에서 하중 테이블을 불러온 뒤, 각 하중 세트를 해당 시공단계에 활성화하세요.")
        except (ValueError, OSError) as exc:
            st.warning(str(exc))
