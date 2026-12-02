"""Preview pasted soil parameters before merging them into this drawing."""

import csv
from io import StringIO

import streamlit as st

from soil_materials import FIELDS
from soil_paste_widget import soil_table_paste
from soil_table import parse_soil_table


def clipboard_rows(message):
    rows = message.get("rows")
    if rows is None:
        text = message.get("text", "")
        if not isinstance(text, str) or len(text) > 500_000:
            raise ValueError("표가 너무 큽니다. 설계지반정수 표의 셀만 복사하세요.")
        try:
            rows = list(csv.reader(StringIO(text.lstrip("\ufeff"), newline=""), delimiter="\t", strict=True))
        except csv.Error as exc:
            raise ValueError("탭과 줄바꿈으로 구분한 셀을 다시 복사하세요.") from exc
    if (not isinstance(rows, list) or not 1 <= len(rows) <= 600
            or any(not isinstance(r, list) or len(r) > 64 for r in rows)
            or any(not isinstance(s, str) or len(s) > 4096 for row in rows for s in row)):
        raise ValueError("붙여넣은 표의 행과 열을 확인하세요.")
    return rows


def merge_materials(draft, imported):
    existing = {}
    for row in draft["materials"]:
        if row["name"]:
            name = row["name"].strip().casefold()
            if name in existing:
                raise ValueError("기존 지반명이 중복되었습니다. 이름을 구분한 뒤 다시 적용하세요.")
            existing[name] = row
    spare = [r for r in draft["materials"] if not r["name"] and all(r.get(k) is None for k in FIELDS)
             and r["id"] not in draft["assignments"].values()]
    first = None
    for values in imported:
        row = existing.get(values["name"].strip().casefold())
        if row is None:
            if spare:
                row = spare.pop(0)
            else:
                row = {"id": f"soil-{draft['next_number']}", **dict.fromkeys(FIELDS)}
                draft["next_number"] += 1
                draft["materials"].append(row)
        row.update(values)
        draft["isotropic"][row["id"]] = True
        if first is None:
            first = row["id"]
    draft["revision"] = draft.get("revision", 0) + 1
    return first


def render_table_import(draft, drawing_id):
    with st.expander("지반정수 표 붙여넣기"):
        st.caption("한글·Excel에서 구분, 단위중량, 점착력, 내부마찰각, 변형계수, 포아송비, 투수계수 열을 복사하세요.")
        source = st.radio("표 입력 방식", ["붙여넣기", "TSV 파일"], horizontal=True, key="soil_paste_source_" + drawing_id)
        if source == "붙여넣기":
            pasted = soil_table_paste(drawing_id, key="soil_clipboard_" + drawing_id)
        else:
            file = st.file_uploader("설계지반정수 TSV 파일", type=["tsv", "txt"], key="soil_tsv_" + drawing_id)
            if file is None:
                return
            if file.size > 500_000:
                st.warning("지반정수 표만 담은 500 kB 이하의 파일을 선택하세요.")
                return
            data = file.getvalue()
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                try:
                    text = data.decode("cp949")
                except UnicodeDecodeError:
                    st.warning("UTF-8 또는 CP949로 저장한 TSV 파일을 선택하세요.")
                    return
            pasted = {"drawing_id": drawing_id, "text": text}
        unit = st.selectbox("단위 표기가 없는 투수계수", ["cm/s", "m/s"], key="paste_unit_" + drawing_id)
        if not isinstance(pasted, dict) or pasted.get("drawing_id") != drawing_id:
            return
        try:
            imported = parse_soil_table(clipboard_rows(pasted), permeability_unit=unit)
        except ValueError as exc:
            st.warning(str(exc))
            return
        labels = {"name": "지반명", **FIELDS}
        fields = ("name", "unit_weight_kn_m3", "cohesion_kpa", "friction_angle_deg", "young_modulus_mpa", "poisson_ratio", "kx_m_s")
        st.dataframe([{labels[k]: row[k] if k != "kx_m_s" else f'{row[k]:.8g}' for k in fields} for row in imported],
                     hide_index=True)
        names = {r["name"].casefold() for r in draft["materials"]}
        matched = sum(row["name"].casefold() in names for row in imported)
        st.caption(f"새 지반 {len(imported) - matched}개 · 같은 이름 {matched}개 갱신 · 투수계수는 m/s로 저장합니다.")
        st.caption("표의 투수계수는 수평·수직에 동일하게 적용합니다. 포화단위중량은 기존 입력값을 유지합니다.")
        if st.button(f"지반 {len(imported)}개 적용", key="apply_soil_table_" + drawing_id):
            try:
                selected = merge_materials(draft, imported)
            except ValueError as exc:
                st.warning(str(exc))
                return
            draft["selected"] = selected
            st.success(f"지반정수 {len(imported)}개를 적용했습니다.")
