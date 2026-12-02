"""Streamlit views for native GTS models and results, keyed to their source."""

import hashlib
from pathlib import Path
import re

import requests
import streamlit as st

from native_handoff import groundwater_plan_for_drawing, soil_plan_for_drawing, solver_water_stages
from nfxp_artifacts import list_native_artifacts, read_native_artifact, validate_gts
from nfxp_library import list_models, prepare_analysis_download, prepare_download, prepare_model_download


_FILE_LABELS = {
    "gts": ("모델 파일 준비", "작업 모델"),
    "mec": ("입력 파일 준비", "해석 입력"),
    "out": ("출력 파일 준비", "해석 출력"),
    "nfxp": ("결과 파일 준비", "해석 결과"),
}

_ANALYSIS_LABELS = {"construction_stage": "시공단계해석", "seepage_stress": "침투-응력 연계해석"}


def render_analysis_choice():
    mode = st.radio("해석 유형", list(_ANALYSIS_LABELS), format_func=_ANALYSIS_LABELS.get,
                    horizontal=True, key="analysis_type")
    if mode == "seepage_stress":
        st.caption("침투에 따른 간극수압을 시공단계의 지반 응력과 변위 검토에 반영합니다.")
    else:
        st.caption("굴착과 지보재 설치 단계별로 지반 응력과 변위를 검토합니다.")
    return mode


def _download(label, name, data, key):
    st.download_button(label, data, file_name=name, mime="application/octet-stream",
                       key=key, on_click="ignore")


def _catalog_download(item, kind):
    key = "catalog_" + kind
    prepare_label, label = _FILE_LABELS[kind]
    stored = st.session_state.get(key)
    if stored and stored["id"] != item["id"]:
        st.session_state.pop(key)
        stored = None
    st.write(item["filename"])
    st.caption(f'{item["size_bytes"]:,} 바이트')
    if st.button(prepare_label, key=key + "_prepare"):
        if kind == "gts":
            stored = prepare_model_download(item["id"])
        elif kind == "nfxp":
            stored = prepare_download(item["id"])
        else:
            stored = prepare_analysis_download(item["id"], kind)
        st.session_state[key] = stored
    if stored:
        if kind == "nfxp":
            st.caption(f'해석 로그 확인 · {stored["stage_count"]}단계 완료 · 경고 {stored["warnings"]}건')
        _download(f"{label} 다운로드 (.{kind})",
                  stored["filename"], stored["data"], key + "_download")


def _catalog(models=None):
    st.caption("보관 폴더에서 단면과 계산 조건을 선택하세요. 이 화면은 기존 GTS NX 원본을 제공합니다.")
    if models is None:
        models = list_models()
    if not models:
        st.info("이 서버에서 보관 모델을 찾지 못했습니다. 로컬 실행 시 GEO_NX_TRAINING_DIR로 모델 폴더를 지정할 수 있습니다.")
        return
    stations = sorted({m["station"] or "기타" for m in models})
    drawing = st.session_state.get("section_drawing")
    preferred_station = "8km620"
    if drawing:
        codes = set(re.findall(r"(?<!\d)\d{1,3}km\d{3}(?!\d)", drawing["name"].lower()))
        preferred_station = next(iter(codes)) if len(codes) == 1 else None
        st.caption(f'업로드 도면 {drawing["name"]} · 보관된 원본의 단면과 K₀를 확인하세요.')
    default_station = stations.index(preferred_station) if preferred_station in stations else (None if drawing else 0)
    station = st.selectbox("단면", stations, index=default_station, placeholder="대상 보관 단면 선택",
                           key="archive_station_" + (drawing["sha256"] if drawing else "default"))
    if station is None:
        return
    choices = [m for m in models if (m["station"] or "기타") == station]
    default = next((i for i, m in enumerate(choices)
                    if not m["archived"] and m["case_label"].casefold().endswith("/k=1.0")), 0)
    if drawing:
        stem = Path(drawing["name"]).stem.casefold()
        exact = [i for i, m in enumerate(choices) if not m["archived"] and Path(m["model"]).stem.casefold() == stem]
        if exact and default not in exact:
            default = exact[0]
    idx = st.selectbox("해석 조건 및 모델", range(len(choices)), index=default,
                       format_func=lambda i: choices[i]["case_label"] + " / " + choices[i]["model"],
                       key="archive_choice_" + station + ("_" + drawing["sha256"][:12] if drawing else ""))
    model = choices[idx]
    cases = model["analyses"]
    analysis = None
    if cases:
        case_idx = 0
        if len(cases) > 1:
            case_idx = st.selectbox("해석 케이스", range(len(cases)),
                                    format_func=lambda i: cases[i]["analysis"], key=model["id"])
        analysis = cases[case_idx]
        status = {"completed": "완료 확인", "failed": "실패", "unconfirmed": "완료 미확인"}
        st.caption(f'{analysis["analysis"]} · {status.get(analysis["run_status"], "완료 미확인")}')
    left, right = st.columns(2)
    with left:
        st.subheader("GTS 작업 모델")
        _catalog_download(model, "gts")
    with right:
        st.subheader("완료된 해석 결과")
        result = next((r for r in model["results"] if analysis and r["id"] == analysis["id"]), None)
        if not result:
            st.info("이 모델에 연결된 완료 결과가 없습니다. 작업 모델을 GTS NX에서 열어 해석할 수 있습니다.")
        else:
            _catalog_download(result, "nfxp")
    if analysis:
        for column, kind in zip(st.columns(2), ("mec", "out")):
            if kind in analysis["artifacts"]:
                with column:
                    st.subheader(_FILE_LABELS[kind][1])
                    _catalog_download({**analysis["artifacts"][kind], "id": analysis["id"]}, kind)


def _response(value):
    if not isinstance(value, dict):
        raise ValueError("작업 서버의 응답 형식을 확인할 수 없습니다.")
    return value


def _applied_inputs(job, status):
    loads = job.get("loads_hash")
    water = job.get("water_hash")
    soil = job.get("soil_hash")
    return ((not (loads or water or soil) or status.get("input_sha256") == job["hash"])
            and (not loads or status.get("applied_" + job.get("load_field", "building_loads") + "_sha256") == loads)
            and (not water or status.get("applied_groundwater_sha256") == water)
            and (not soil or status.get("applied_soil_materials_sha256") == soil))


def _clear_water_result():
    st.session_state.pop("section_water_result", None)


def current_water_result(state):
    """Return a solver overlay only for the current drawing and analysis inputs."""
    result = state.get("section_water_result")
    job = state.get("native_job")
    status = state.get("native_job_status")
    drawing = state.get("section_drawing")
    water = state.get("section_groundwater")
    loads = state.get("section_loads")
    soils = state.get("section_soils") or {}
    if (not result or not job or not status or not drawing or not water or not loads
            or state.get("analysis_type") != "seepage_stress"
            or state.get("native_job_input", "업로드한 단면 DWG") != "업로드한 단면 DWG"
            or status.get("status") not in ("finished", "succeeded", "completed")
            or status.get("analysis_type") != "seepage_stress" or status.get("id") != job["id"]
            or not water.get("valid") or not loads.get("valid")
            or soils.get("active") and (not soils.get("valid") or not soils.get("sha256"))):
        return None
    loads_hash = loads["sha256"] if loads["payload"]["loads"] else None
    soil_hash = soils["sha256"] if soils.get("active") else None
    if (job["id"] == result["job_id"] and result["input_sha256"] == drawing["sha256"] == job["hash"]
            and result["groundwater_sha256"] == water["sha256"] == job.get("water_hash")
            and result["loads_sha256"] == loads_hash == job.get("loads_hash")
            and result.get("soil_materials_sha256") == soil_hash == job.get("soil_hash") and _applied_inputs(job, status)):
        return result
    return None


def _job_files(client, job, status):
    finished = status.get("status") in ("finished", "succeeded", "completed")
    model_only = not finished or job["operation"] == "save_gts"
    confirmed = _applied_inputs(job, status)
    kinds = (("gts", "mec", "out") if model_only else tuple(_FILE_LABELS)) if confirmed else ("mec", "out")
    if st.button("작업 파일 가져오기"):
        st.session_state.pop("native_job_files", None)
        archive = client.artifacts(job["id"])
        entries, problems = [], []
        for kind in kinds:
            try:
                entries.extend(list_native_artifacts(archive, kind))
            except ValueError as exc:
                problems.append(str(exc))
        st.session_state["native_job_files"] = (job["id"], job["hash"], kinds, archive, entries, problems)
    stored = st.session_state.get("native_job_files")
    if not stored or stored[:3] != (job["id"], job["hash"], kinds):
        return
    archive, available, problems = stored[3:]
    for problem in dict.fromkeys(problems):
        st.warning(problem)
    if confirmed and finished and not model_only and not problems:
        st.download_button("전체 작업 파일 ZIP", archive, file_name="gts_job_files.zip",
                           mime="application/zip", on_click="ignore")
    if not available:
        st.info("이 작업에서 받을 수 있는 GTS 파일이 없습니다.")
        return
    for kind, (_, label) in _FILE_LABELS.items():
        choices = [entry for entry in available if entry["kind"] == kind]
        if not choices:
            continue
        index = 0
        if len(choices) > 1:
            index = st.selectbox(label + " 선택", range(len(choices)),
                                 format_func=lambda i: choices[i]["member"], key="file_" + kind + job["id"])
        entry = choices[index]
        try:
            data = read_native_artifact(archive, entry["member"])
        except ValueError as exc:
            st.warning(str(exc))
            continue
        _download(label + f" 다운로드 (.{kind})", entry["filename"], data, "job_download_" + kind)
    if all(e["kind"] == "gts" for e in available):
        st.caption("작업 모델을 GTS NX에서 열어 시공단계 해석을 실행할 수 있습니다.")


def _bridge(client, authenticated, analysis_type):
    st.caption("라이선스가 있는 PC의 작업 서버가 모델 저장 또는 해석을 수행합니다.")
    if st.button("연결 상태 확인"):
        st.session_state.pop("native_health", None)
        st.session_state["native_health"] = _response(client.health())
    health = st.session_state.get("native_health", {})
    capabilities = health.get("capabilities", {})
    capabilities = capabilities if isinstance(capabilities, dict) else {}
    connected = bool(health and authenticated and health.get("token_configured"))
    if not health:
        st.info("서버 연결을 확인하면 이 설치에서 지원하는 작업을 선택할 수 있습니다.")
    elif not connected:
        st.warning("서버에서 인증 설정을 확인하세요.")
    with st.expander("서버 연결 설정"):
        st.write("NX_AGENT_URL에 작업 서버 주소를, NX_AGENT_TOKEN에 인증 토큰을 지정합니다. "
                 "클라우드 배포에서는 사용자 PC의 작업 서버에 접근 가능한 인증된 HTTPS 주소가 필요합니다.")
        st.caption("기존 입력 파일은 /jobs로 전송합니다. 새 웹 모델을 보내려면 작업 서버가 "
                   "/health 응답의 capabilities.geonx_model_v1에서 save_gts 또는 analyze 작업을 제공해야 합니다.")

    drawing = st.session_state.get("section_drawing")
    sources = []
    if drawing:
        sources.append("업로드한 단면 DWG")
    if st.session_state.get("native_model_handoff"):
        sources.append("웹앱에서 생성한 모델")
    sources.append("GTS 모델 또는 해석 입력")
    if len(sources) == 1:
        st.session_state.pop("native_job_input", None)
        source = sources[0]
    else:
        source = st.radio("작업 입력", sources, horizontal=True, key="native_job_input")
    data = name = operation = load_plan = water_plan = soil_plan = None
    soil_requested = False
    load_field = "building_loads"
    ready = False
    if source == "업로드한 단면 DWG":
        name, data = drawing["name"], drawing["data"]
        st.write(name)
        extensions = capabilities.get("input_extensions", [])
        supports_dwg = isinstance(extensions, list) and any(
            isinstance(ext, str) and ext.lower().lstrip(".") == "dwg" for ext in extensions)
        ready = connected and health.get("configured") and supports_dwg
        if not ready:
            st.caption("이 도면으로 해석하려면 단면 DWG 입력과 모델 생성을 지원하는 GTS 작업 서버가 필요합니다.")
        plan = st.session_state.get("section_loads")
        if not plan or not plan["valid"]:
            ready = False
            st.caption("도면과 지표하중 입력을 확인한 뒤 제출할 수 있습니다.")
        elif plan["payload"]["loads"]:
            load_plan = plan
            capability = "building_surface_pressures_v1"
            if plan["payload"]["schema"] == "gts-surface-surcharge-v2":
                load_field = "surface_loads"
                capability = "surface_pressures_v2"
            if capabilities.get(capability) is not True:
                ready = False
                st.caption("작업 서버가 선택한 지표하중의 전송을 지원해야 이 도면을 제출할 수 있습니다.")
        soils = st.session_state.get("section_soils") or {}
        soil_requested = bool(soils.get("active"))
        if soil_requested:
            soil_plan = soil_plan_for_drawing(soils, drawing["sha256"], analysis_type == "seepage_stress")
            if soil_plan is None:
                ready = False
                st.caption("도면에 지정할 지반 물성과 영역을 모두 확인하면 작업을 제출할 수 있습니다.")
            elif capabilities.get("soil_materials_v1") is not True:
                ready = False
                st.caption("이 지반 물성을 적용하려면 작업 서버에서 soil_materials_v1을 지원해야 합니다.")
            elif (any("reinforcement" in r for r in soil_plan["payload"]["regions"])
                  and capabilities.get("pipe_reinforcement_v1") is not True):
                ready = False
                st.caption("작업 서버가 강관 보강 단계의 물성 전환을 지원하면 이 도면을 제출할 수 있습니다.")
        if analysis_type == "seepage_stress":
            water_plan = groundwater_plan_for_drawing(st.session_state.get("section_groundwater"), drawing["sha256"])
            if water_plan is None:
                ready = False
                st.caption("도면에 적용할 지하수 조건을 입력하면 연계해석을 제출할 수 있습니다.")
            elif capabilities.get("groundwater_v1") is not True:
                ready = False
                st.caption("이 수위 조건을 적용하려면 작업 서버에서 groundwater_v1을 지원해야 합니다.")
    elif source == "웹앱에서 생성한 모델":
        handoff = st.session_state.get("native_model_handoff")
        if handoff:
            name, data = handoff["filename"], handoff["model_json"].encode("utf-8")
            st.write(f'{handoff["name"]} · K₀ = {handoff["k0"] if handoff["k0"] is not None else "사용자 정의"}')
            options = capabilities.get("geonx_model_v1", [])
            options = options if isinstance(options, list) else []
            if "analyze" in options and "save_gts" in options:
                operation = st.radio("작업 종류", ["analyze", "save_gts"],
                                     format_func=lambda op: "해석 실행" if op == "analyze" else "GTS 모델 저장",
                                     horizontal=True)
            else:
                operation = next((op for op in ("analyze", "save_gts") if op in options), None)
            ready = connected and bool(operation)
            if analysis_type == "seepage_stress":
                ready = False
                st.caption("연계해석에는 지하수 경계조건을 지정한 단면 DWG 또는 수리조건을 포함한 GTS 입력이 필요합니다.")
            elif not ready:
                st.info("현재 새 모델을 .gts로 저장할 GTS 작업 서버가 연결되지 않았습니다. "
                        "서버의 모델 저장 기능을 확인하세요.")
        else:
            st.info("생성한 모델을 찾을 수 없습니다.")
    else:
        types = ["dat", "inp"]
        extra = capabilities.get("input_extensions", [])
        if isinstance(extra, list):
            types += [ext for ext in ("mec", "gts") if ext in extra or "." + ext in extra]
        upload = st.file_uploader("작업에 사용할 파일", type=sorted(set(types + ["gts"])))
        selected = st.session_state.get("native_uploaded_model")
        if upload is not None:
            name, data = upload.name, upload.getvalue()
        elif selected:
            name, data = selected
        if data is not None:
            suffix = name.rsplit(".", 1)[-1].lower()
            if suffix == "gts":
                validate_gts(data)
                _download("입력한 GTS 모델 다운로드", name, data, "original_gts")
            ready = connected and health.get("configured") and suffix in types
            if analysis_type == "seepage_stress":
                st.caption("이 작업에는 선택한 원본 해석 파일에 저장된 수리조건을 사용합니다.")
            if suffix == "gts" and suffix not in types:
                st.caption("이 작업 서버에서 GTS 모델 직접 실행을 확인하지 못했습니다. 입력 모델은 GTS NX에서 열 수 있습니다.")
    digest = hashlib.sha256(data).hexdigest() if data is not None else None
    loads_digest = load_plan["sha256"] if load_plan else None
    water_digest = water_plan["sha256"] if water_plan else None
    soil_digest = soil_plan["sha256"] if soil_plan else None
    run_type = analysis_type if operation != "save_gts" else None
    supported = capabilities.get("analysis_types", [])
    if run_type and not (isinstance(supported, list) and run_type in supported):
        ready = False
        if connected:
            st.caption(f'작업 서버에서 {_ANALYSIS_LABELS[run_type]} 지원을 확인할 수 없습니다.')
    identity = (client.url, source, name, digest, operation, loads_digest, analysis_type, water_digest)
    if soil_requested:
        identity += (soil_digest,)
    if st.button("GTS 작업 제출", type="primary", disabled=not (data and ready), on_click=_clear_water_result):
        options = {"analysis_type": run_type}
        if water_plan:
            options["groundwater_plan"] = water_plan
        if soil_plan:
            options["soil_plan"] = soil_plan
        answer = _response(client.submit(name, data, operation, load_plan, **options))
        job_id = answer.get("id")
        if not isinstance(job_id, str) or not re.fullmatch(r"[\w-][\w.-]{0,159}", job_id):
            raise ValueError("작업 서버에서 유효한 작업 번호를 받지 못했습니다.")
        if answer.get("sha256", None if water_plan or soil_plan else digest) != digest:
            raise ValueError("작업 서버가 확인한 입력이 제출한 파일과 다릅니다.")
        if run_type and answer.get("analysis_type") != run_type:
            raise ValueError("작업 서버가 선택한 해석 유형을 접수했는지 확인할 수 없습니다.")
        if loads_digest and answer.get(load_field + "_sha256") != loads_digest:
            raise ValueError("서버가 접수한 지표하중과 도면 입력값이 일치하는지 확인할 수 없습니다.")
        if water_digest and answer.get("groundwater_sha256") != water_digest:
            raise ValueError("작업 서버가 접수한 지하수 조건이 현재 도면 입력과 일치하는지 확인할 수 없습니다.")
        if soil_digest and answer.get("soil_materials_sha256") != soil_digest:
            raise ValueError("작업 서버가 접수한 지반 물성과 영역이 현재 도면 입력과 일치하는지 확인할 수 없습니다.")
        st.session_state["native_job"] = {"id": job_id, "hash": digest, "source": identity,
                                          "operation": operation, "loads_hash": loads_digest, "load_field": load_field,
                                          "water_hash": water_digest, "soil_hash": soil_digest}
        st.session_state.pop("native_job_status", None)
        st.session_state.pop("native_job_files", None)
        st.success("작업 서버에 제출했습니다.")
    if source == "업로드한 단면 DWG" and (not plan or not plan["valid"] or soil_requested and not soil_plan):
        return
    job = st.session_state.get("native_job")
    if not job or job["source"] != identity:
        return
    st.caption(f'작업 번호 {job["id"]} · 입력 {job["hash"][:12]}')
    if st.button("작업 상태 새로고침", on_click=_clear_water_result):
        st.session_state.pop("native_job_status", None)
        status = _response(client.status(job["id"]))
        requires_input_echo = job.get("water_hash") or job.get("soil_hash")
        if status.get("id") != job["id"] or status.get("input_sha256", None if requires_input_echo else digest) != digest:
            raise ValueError("상태 응답의 작업 번호 또는 입력이 일치하지 않습니다.")
        if run_type and status.get("analysis_type") != run_type:
            raise ValueError("작업 서버의 해석 유형이 현재 선택과 일치하는지 확인할 수 없습니다.")
        st.session_state["native_job_status"] = status
        if (job.get("water_hash") and status.get("status") in ("finished", "succeeded", "completed")
                and _applied_inputs(job, status) and status.get("groundwater_result") is not None):
            try:
                stages = solver_water_stages(status["groundwater_result"])
            except ValueError as exc:
                status["water_profile_error"] = str(exc)
            else:
                st.session_state["section_water_result"] = {
                    "job_id": job["id"], "input_sha256": digest, "groundwater_sha256": water_digest,
                    "loads_sha256": loads_digest, "soil_materials_sha256": soil_digest, "stages": stages}
                st.rerun()
    status = st.session_state.get("native_job_status")
    if status and status.get("id") == job["id"]:
        st.write("작업 상태", status.get("status", ""), status.get("message", ""))
        if status.get("log"):
            with st.expander("작업 로그"):
                st.code(status["log"])
        if job.get("loads_hash"):
            if status.get("applied_" + load_field + "_sha256") != job["loads_hash"] or status.get("input_sha256") != job["hash"]:
                st.warning("GTS 서버의 지표하중 적용 확인을 기다리고 있습니다.")
            else:
                st.success("GTS 작업 서버가 제출한 지표하중의 모델 적용을 확인했습니다.")
        if job.get("water_hash"):
            if status.get("applied_groundwater_sha256") != job["water_hash"]:
                st.warning("작업 서버의 지하수 조건 적용 확인을 기다리고 있습니다.")
            elif status.get("water_profile_error"):
                st.warning(status["water_profile_error"])
            elif status.get("status") in ("finished", "succeeded", "completed") and not status.get("groundwater_result"):
                st.caption("작업 서버에서 단계별 GTS NX 수위선을 제공하지 않았습니다.")
        if job.get("soil_hash"):
            if status.get("applied_soil_materials_sha256") == job["soil_hash"]:
                st.success("GTS 작업 서버가 제출한 지반 물성과 영역의 적용을 확인했습니다.")
            else:
                st.warning("작업 서버의 지반 물성과 영역 적용 확인을 기다리고 있습니다.")
        if status.get("status") in ("finished", "succeeded", "completed", "model_ready", "failed", "cancelled") or status.get("model_ready"):
            _job_files(client, job, status)


def render(client, authenticated, analysis_type, bridge_configured=False):
    try:
        models = list_models()
        if models:
            with st.expander("보관 모델 및 해석 결과"):
                _catalog(models)
        if authenticated or bridge_configured:
            st.subheader("GTS 작업 서버")
            _bridge(client, authenticated, analysis_type)
        elif st.session_state.get("section_drawing"):
            st.caption("이 웹앱에서 GTS NX 해석을 실행하려면 라이선스가 있는 작업 서버를 연결해야 합니다.")
    except requests.RequestException:
        st.error("GTS 작업 서버에 접속할 수 없습니다. 서버 주소와 실행 상태를 확인하세요.")
    except (ValueError, OSError) as exc:
        st.error(str(exc))
