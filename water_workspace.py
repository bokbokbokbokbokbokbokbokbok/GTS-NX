"""Set hydraulic boundaries on the section and compare stage water levels."""

import json
import math
from pathlib import Path
from uuid import uuid4

import streamlit as st

from groundwater import (compare_water_profiles, initial_water_profile, pumping_condition,
                         resolve_cad_path, resolve_cad_point)


_METHODS = {"depth": "지표 아래 깊이", "cad": "도면 수위선", "elevation": "설계 표고 (EL)"}


def _xlines(inspection, extent):
    lines = []
    for i, (x, y, dx, dy) in enumerate(inspection.get("water_xlines", [])):
        points = [[end, y + (end - x) * (dy / dx)] for end in extent]
        if all(math.isfinite(value) for _, value in points):
            lines.append({"id": f"xline:{i}", "points": points})
    return lines


def _bounded_point(event, bounds, inspection):
    if event.get("segment_id") is not None:
        return resolve_cad_point(inspection, event["segment_id"], event.get("t"))
    x, y = event.get("x"), event.get("y")
    if (type(x) not in (float, int) or type(y) not in (float, int)
            or not bounds[0] <= x <= bounds[2] or not bounds[1] <= y <= bounds[3]):
        raise ValueError("단면 범위 안에서 위치를 선택하세요.")
    return [x, y]


def accept_water_picks(draft, message, drawing_id, water, inspection):
    if not isinstance(message, dict) or message.get("view_id") != drawing_id:
        return False
    events = message.get("events", [message])
    if not isinstance(events, list):
        return False
    changed = False
    for event in events[-32:]:
        if (not isinstance(event, dict) or event.get("view_id") != drawing_id
                or event.get("water_scope_id") != water["scope_id"]):
            continue
        nonce = event.get("nonce")
        if not isinstance(nonce, str) or not 0 < len(nonce) <= 128 or nonce in draft["seen"]:
            continue
        draft["seen"].append(nonce)
        kind = event.get("kind")
        try:
            if kind == "water_reference" and water["pick_kind"] == kind:
                draft[draft["method"] + "_reference"] = resolve_cad_point(inspection, event.get("segment_id"), event.get("t"))
            elif kind == "water_profile" and water["pick_kind"] == kind:
                ident = event.get("segment_id")
                if isinstance(ident, str) and any(line["id"] == ident for line in water["xlines"]):
                    draft["path"] = ident
                else:
                    draft["path"] = resolve_cad_path(inspection, event.get("path_index"), ident)
            elif kind == "water_pump" and water["allow_pump"]:
                draft["pump"] = _bounded_point(event, inspection["bounds"], inspection)
            elif kind in ("water_boundary_left", "water_boundary_right") and water["bounds_pick"]:
                draft[kind] = _bounded_point(event, inspection["bounds"], inspection)[0]
            else:
                continue
            draft.pop("pick_error", None)
        except ValueError as exc:
            draft["pick_error"] = str(exc)
        changed = True
    del draft["seen"][:-64]
    return changed


def _results(plan, water, scale, key):
    from groundwater import read_stage_profiles
    from native_workspace import current_water_result

    if not st.session_state["section_loads"]["valid"]:
        st.caption("선택한 지표하중을 입력하면 굴착 후 수위선을 비교할 수 있습니다.")
        return
    soils = st.session_state.get("section_soils", {})
    if soils.get("active") and not soils.get("valid"):
        st.caption("지반정수와 지층 배정을 완료하면 굴착 후 수위선을 비교할 수 있습니다.")
        return
    result = current_water_result(st.session_state)
    stages = result["stages"] if result else None
    with st.expander("굴착 후 수위 · 저하량", expanded=bool(result)):
        if not stages:
            st.caption("같은 단면에서 GTS NX가 계산한 단계별 수위선을 불러오면 초기수위와 비교합니다.")
            load_hash = st.session_state["section_loads"]["sha256"]
            upload = st.file_uploader("계산 수위선 CSV", type=["csv"],
                                      key=f"{key}_result_{plan['sha256']}_{load_hash}_{soils.get('sha256', '')}",
                                      help="열 이름은 stage,x_m,y_m입니다. 각 행에 시공단계명, 도면 원점 기준 X(m), 계산 수위 Y(m)를 입력합니다.")
            if not upload:
                return
            try:
                stages = read_stage_profiles(upload.getvalue())
            except ValueError as exc:
                st.error(str(exc))
                return
            st.caption("업로드한 수위선 · " + upload.name)
        else:
            st.caption("GTS 작업 서버가 반환한 단계별 수위선")
        stage = st.selectbox("결과 시공단계", list(stages), key=key + "_stage")
        reference = water["reference"]
        observation = st.number_input("저하량 비교 위치 X (모델 m)",
                                      value=float(reference[0]*scale) if reference else None,
                                      key=key + "_observation_" + str(reference), format="%.3f")
        try:
            comparison = compare_water_profiles(plan["payload"]["initial"]["points_m"], {stage: stages[stage]}, observation)[0]
        except ValueError as exc:
            st.warning(str(exc))
            return
        water["result_paths"] = [[[p[0]/scale, p[1]/scale] for p in stages[stage]]]
        row = comparison["observation"]
        if row:
            st.write(f'X {row["x_m"]:.2f} m · 초기 {row["initial_head_m"]:.2f} m → 계산 {row["result_head_m"]:.2f} m')
            difference = row["drawdown_m"]
            st.metric("수위 저하량" if difference >= 0 else "수위 상승량", f"{abs(difference):.2f} m")
        elif observation is not None:
            st.caption("비교 위치가 두 수위선의 공통 범위를 벗어났습니다.")
        peak = comparison["max_drawdown_m"]
        if peak > 0:
            st.caption(f'공통 구간 최대 저하 {peak:.2f} m · X {comparison["x_at_max_drawdown_m"]:.2f} m')
        else:
            st.caption("이 단계의 공통 구간에서 수위 저하는 없습니다.")


def render_water_settings(drawing, inspection, unit, scale, digest):
    state = st.session_state
    state["section_groundwater"] = {"valid": False}
    draft = state.setdefault("water_draft", {})
    key = "water_" + drawing["sha256"]
    st.subheader("굴착 전 지하수위")
    mode = st.radio("수위 입력 방식", _METHODS.keys(), format_func=_METHODS.get, horizontal=True, key=key + "_method")
    draft["method"] = mode
    reference = draft.get(mode + "_reference")
    depth = known = design = None
    if mode == "depth":
        st.caption("미리보기에서 지표 기준점을 선택하고 그 지점의 깊이를 입력하세요. 같은 높이의 수평 수위선이 단면 전체에 표시됩니다.")
        depth = st.number_input("지표 아래 깊이 (m)", min_value=0., value=None, key=key + "_depth", format="%.3f")
    elif mode == "elevation":
        st.caption("표고를 아는 점을 도면의 선 위에서 클릭하세요. 두 표고의 차이로 도면상의 수위를 계산합니다.")
        a, b = st.columns(2)
        known = a.number_input("클릭한 점의 표고 (EL m)", value=None, key=key + "_known", format="%.3f")
        design = b.number_input("설계수위 (EL m)", value=None, key=key + "_design", format="%.3f")
    else:
        st.caption("미리보기에서 수위선 선택을 켜고 도면의 직선, 열린 폴리선 또는 무한선을 클릭하세요.")
    if reference and scale:
        st.caption(f"선택한 기준점 · 모델 X {reference[0]*scale:.3f} m, Y {reference[1]*scale:.3f} m")
    bounds = inspection["bounds"]
    whole = [bounds[0], bounds[2]]
    with st.expander("해석 경계 및 양수 계획"):
        extent_mode = st.radio("좌우 외곽 경계", ["도면 양끝", "도면에서 직접 선택"], horizontal=True, key=key + "_range",
                               help="도곽 또는 다른 단면이 포함된 도면은 해석할 단면의 좌우 경계를 직접 선택하세요.")
        custom = extent_mode == "도면에서 직접 선택"
        boundaries = [draft.get("water_boundary_left"), draft.get("water_boundary_right")] if custom else whole
        if custom:
            st.caption("미리보기에서 왼쪽 경계와 오른쪽 경계를 차례로 지정하세요.")
        if scale and None not in boundaries:
            st.caption(f"왼쪽 X {boundaries[0]*scale:.3f} m · 오른쪽 X {boundaries[1]*scale:.3f} m")
        pumping = st.checkbox("별도 양수 계획 적용", key=key + "_pumping")
        if pumping:
            st.caption("미리보기에서 양수 위치를 선택하세요.")
            target = st.number_input("양수 목표수위 (모델 Y, m)", value=None, format="%.3f", key=key + "_target")
            start = st.text_input("양수 시작 시공단계명", key=key + "_start")
    # Replayed iframe clicks from a different operation must not alter this input.
    context = [drawing["sha256"], mode, unit, custom, pumping]
    if context != draft.get("context"):
        draft.update(context=context, scope=uuid4().hex, seen=[])
        draft.pop("pick_error", None)
    extent_ok = None not in boundaries and boundaries[0] < boundaries[1]
    extent = boundaries if extent_ok else whole
    lines = _xlines(inspection, extent)
    water = {"scope_id": draft["scope"], "pick_kind": "water_profile" if mode == "cad" else "water_reference",
             "reference_label": "지표 기준점 선택" if mode == "depth" else "표고 기준점 선택",
             "reference": reference, "pump": draft.get("pump") if pumping else None, "profile": [],
             "result_paths": [], "allow_pump": pumping, "bounds_pick": custom, "xlines": lines if mode == "cad" else [],
             "extent": boundaries if custom and extent_ok else None}
    if draft.get("pick_error"):
        st.warning(draft["pick_error"])
        return water
    if not scale:
        st.caption("실제 도면 좌표 단위를 선택하면 수위를 m로 환산합니다.")
        return water
    if not extent_ok:
        st.caption("왼쪽 X가 오른쪽 X보다 작은 해석 구간을 지정하세요.")
        return water
    path = draft.get("path")
    if isinstance(path, str):
        path = next((line["points"] for line in lines if line["id"] == path), None)
    if ((mode == "depth" and (not reference or depth is None))
            or (mode == "elevation" and (not reference or known is None or design is None))
            or (mode == "cad" and not path)):
        return water
    try:
        datum = known - reference[1]*scale if mode == "elevation" else None
        initial = initial_water_profile(mode, scale=scale, x_range=boundaries, reference=reference, depth_m=depth,
                                        elevation_m=design, datum_el_m=datum, path=path)
        water["profile"] = [[x/scale, y/scale] for x,y in initial["points_m"]]
        water["heads_m"] = [initial["left_head_m"], initial["right_head_m"]]
        if not initial["complete"]:
            st.warning("선택한 수위선이 좌우 외곽까지 닿지 않습니다. 전체 수위선을 선택하거나 해석 경계를 지정하세요.")
            return water
        if mode == "depth":
            initial.update(reference_xy_m=[p*scale for p in reference], depth_m=depth)
        elif mode == "elevation":
            initial.update(reference_xy_m=[p*scale for p in reference], reference_el_m=known,
                           design_el_m=design, datum_el_m=datum)
        left, right = st.columns(2)
        left.metric("좌측 전수두", f'{initial["left_head_m"]:.3f} m')
        right.metric("우측 전수두", f'{initial["right_head_m"]:.3f} m')
        st.caption(f"모델 원점 기준 · 적용 범위 X {boundaries[0]*scale:.3f} ~ {boundaries[1]*scale:.3f} m")
        pump = None
        if pumping:
            if water["pump"] is None or target is None or not start.strip():
                st.caption("양수 위치·목표수위·시작 단계를 모두 지정하면 입력이 완료됩니다.")
                return water
            pump = pumping_condition(initial, x_m=water["pump"][0]*scale, target_head_m=target, start_stage=start)
            pump["y_m"] = water["pump"][1]*scale
    except ValueError as exc:
        st.warning(str(exc))
        return water
    payload = {"schema": "gts-groundwater-v1", "drawing_sha256": drawing["sha256"], "drawing_unit": unit,
               "coordinate_system": "section XY", "x_range_m": [x*scale for x in boundaries],
               "initial": initial, "pumping": pump,
               "excavation_boundary": {"method": "seepage_face_review", "activation": "model_excavation_stages"}}
    plan = {"valid": True, "payload": payload, "sha256": digest(payload)}
    state["section_groundwater"] = plan
    st.download_button("수위 입력 저장 (.json)", json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
                       file_name=Path(drawing["name"]).stem + "_groundwater.json", mime="application/json", on_click="ignore")
    _results(plan, water, scale, key)
    return water
