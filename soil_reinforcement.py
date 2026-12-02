"""Prepare equivalent properties for explicitly designated pipe-grouted CAD regions."""

import streamlit as st

from pipe_reinforcement import pipe_parameters, reinforcement_properties


_SIZES = {"none": "무보강", "small": "소구경", "large": "대구경"}


def variant_name(base_name, size, rows):
    return f"{base_name} · {_SIZES[size]} {rows}열"


def render_reinforcement(draft, material, key):
    config = draft.setdefault("pipe_choices", {})
    previous = config.get(material["id"], ("none", None))
    size = st.radio("강관다단 보강", list(_SIZES), format_func=_SIZES.get, horizontal=True,
                    index=list(_SIZES).index(previous[0]), key=key + "_pipe")
    rows = previous[1]
    if size != "none":
        rows = st.selectbox("보강 열수", [2, 3], index=[2, 3].index(rows) if rows in (2, 3) else None,
                            format_func=lambda n: f"{n}열 · 종간격 {12//n} m", key=key + "_rows",
                            placeholder="계산서의 2열 또는 3열 선택")
        if rows:
            params = pipe_parameters(size, rows)
            st.caption(f"강관 외경 {params['diameter_mm']:g} mm · 두께 {params['thickness_mm']:g} mm · "
                       f"길이 {params['length_m']:g} m · 설치각 {params['angle_deg']:g}° · 횡간격 {params['transverse_spacing_m']:g} m")
            if material.get("young_modulus_mpa") is not None and material.get("cohesion_kpa") is not None:
                try:
                    values = reinforcement_properties(material["young_modulus_mpa"], material["cohesion_kpa"], params)
                except ValueError as exc:
                    st.caption(str(exc))
                else:
                    st.write(f"변형계수 {material['young_modulus_mpa']:g} → **{values['young_modulus_mpa']:,.0f} MPa**"
                             f"　·　점착력 {material['cohesion_kpa']:g} → **{values['cohesion_kpa']:,.0f} kPa**")
            st.caption("지층 지정으로 도면에서 실제 보강 범위의 닫힌 영역을 클릭하세요. 해당 영역의 원지반과 보강 후 물성을 함께 저장합니다.")
            stages = draft.setdefault("pipe_stages", {})
            with st.expander("보강 시작 시공단계"):
                stages[material["id"]] = st.text_input(
                    "모델의 보강 시작 단계명", value=stages.get(material["id"], ""), key=key + "_pipe_stage",
                    help="단계명을 비우면 작업 서버가 해당 영역의 보강 단계를 하나로 식별할 수 있을 때만 적용합니다.").strip()
    config[material["id"]] = (size, rows)


def attach_reinforcements(plan, assignments, stage_names=None):
    """Keep the base soil at initial stages and describe the later material change separately."""
    materials = {m["id"]: m for m in plan["materials"]}
    variants = {}
    for region in plan["regions"]:
        spec = assignments.get(region["id"])
        if not spec:
            continue
        size, rows = spec
        base = materials[region["material_id"]]
        key = f"{base['id']}-{size}-{rows}"
        params = pipe_parameters(size, rows)
        if key not in variants:
            values = reinforcement_properties(base["young_modulus_mpa"], base["cohesion_kpa"], params)
            variants[key] = {**base, "id": key, "name": variant_name(base["name"], size, rows),
                             "young_modulus_mpa": values["young_modulus_mpa"], "cohesion_kpa": values["cohesion_kpa"]}
        region["reinforcement"] = {"material_id": key, "size": size, "rows": rows, "parameters": params,
                                   "activation": "model_pipe_reinforcement_stage"}
        stage = (stage_names or {}).get(region["id"])
        region["reinforcement"]["stage_resolution"] = "exact_name" if stage else "unique_or_fail"
        if stage:
            region["reinforcement"]["stage_name"] = stage
    plan["materials"] = [*plan["materials"], *variants.values()]


def valid_region_reinforcement(region, materials):
    spec = region["reinforcement"]
    if not isinstance(spec, dict) or spec.get("activation") != "model_pipe_reinforcement_stage":
        return False
    stage = spec.get("stage_name")
    if ((stage is not None and (not isinstance(stage, str) or not stage.strip()))
            or spec.get("stage_resolution") != ("exact_name" if stage else "unique_or_fail")):
        return False
    by_id = {m["id"]: m for m in materials}
    size, rows = spec.get("size"), spec.get("rows")
    if size not in ("small", "large") or type(rows) is not int or rows not in (2, 3):
        return False
    params = pipe_parameters(size, rows)
    source = by_id[region["material_id"]]
    variant = by_id.get(spec.get("material_id")) if isinstance(spec.get("material_id"), str) else None
    if not variant or variant is source or spec.get("parameters") != params:
        return False
    expected = reinforcement_properties(source["young_modulus_mpa"], source["cohesion_kpa"], params)
    return all(variant.get(k) == (expected[k] if k in ("young_modulus_mpa", "cohesion_kpa") else v)
               for k,v in source.items() if k not in ("id", "name"))
