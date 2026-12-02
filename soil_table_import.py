"""Preview pasted soil parameters before merging them into this drawing."""

import csv
from hashlib import sha256
from io import StringIO
import json

import streamlit as st

from soil_materials import FIELDS
from soil_paste_widget import soil_table_paste
from soil_grid import GRID_FIELDS, component_snapshot, extra_columns, grid_snapshot, sync_material_grid
from soil_table import parse_soil_table, parse_soil_tsv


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


def merge_materials(draft, imported, extras=None):
    existing = {}
    for row in draft["materials"]:
        if row["name"]:
            name = row["name"].strip().casefold()
            if name in existing:
                raise ValueError("기존 지반명이 중복되었습니다. 이름을 구분한 뒤 다시 적용하세요.")
            existing[name] = row
    spare = [r for r in draft["materials"] if not r["name"] and all(r.get(k) is None for k in FIELDS)
             and r["id"] not in draft["assignments"].values()]
    extras = extras or {}
    metadata = draft.get("table_metadata", {"columns": [], "values_by_material_id": {}})
    combined = list(dict.fromkeys([*metadata["columns"], *extras]))
    if len(combined) > 16:
        raise ValueError("이 도면에 저장할 수 있는 추가 열은 16개입니다.")
    if len(set("".join(c.casefold().split()) for c in combined)) != len(combined):
        raise ValueError("추가 열 이름을 도면에 이미 사용한 표기와 일치시켜 주세요.")
    new_count = sum(v["name"].strip().casefold() not in existing for v in imported)
    if len(draft["materials"]) + max(0, new_count - len(spare)) > 249:
        raise ValueError("도면에 저장할 수 있는 지층은 249개입니다.")
    first = None
    for i, values in enumerate(imported):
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
        if extras:
            saved = metadata["values_by_material_id"].setdefault(row["id"], {})
            saved.update({name: cells[i] for name, cells in extras.items()})
        if first is None:
            first = row["id"]
    if extras:
        metadata["columns"] = combined
        draft["table_metadata"] = metadata
    draft["revision"] = draft.get("revision", 0) + 1
    return first


def _file_preview(file, unit):
    if file.size > 500_000:
        raise ValueError("지반정수 표만 담은 500 kB 이하의 파일을 선택하세요.")
    data = file.getvalue()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp949")
        except UnicodeDecodeError:
            raise ValueError("UTF-8 또는 CP949로 저장한 TSV 파일을 선택하세요.") from None
    rows = clipboard_rows({"text": text})
    materials, extras = parse_soil_tsv(rows, permeability_unit=unit)
    return materials, extra_columns(extras, len(materials))


def _grid_preview(draft, message, drawing_id):
    if not isinstance(message, dict) or message.get("drawing_id") != drawing_id:
        return draft.get("grid_preview")
    nonce = message.get("nonce")
    if nonce is None:  # Older components return rows or text without an event identifier.
        nonce = sha256(json.dumps(message, ensure_ascii=False).encode()).hexdigest()
    if not isinstance(nonce, str) or not 0 < len(nonce) <= 128:
        raise ValueError("입력표의 편집 정보를 다시 보내 주세요.")
    seen = draft.setdefault("grid_events", [])
    if nonce in seen:
        if draft.get("grid_error"):
            raise ValueError(draft["grid_error"])
        return draft.get("grid_preview")
    seen.append(nonce)
    del seen[:-64]
    draft.update(grid_preview=None, grid_error=None)
    try:
        if "grid_draft" in message:
            draft["grid_draft"] = grid_snapshot(message["grid_draft"], nonce)
        if message.get("action") == "draft":
            return None
        if message.get("action", "preview") != "preview":
            raise ValueError("입력표의 미리보기를 다시 요청하세요.")
        unit = draft.get("grid_draft", {}).get("permeability_unit", "cm/s")
        rows = clipboard_rows(message)
        if "grid_draft" in message:
            grid = draft["grid_draft"]
            baseline = grid["baseline_names"]
            filled = [r for i, r in enumerate(grid["rows"])
                      if any(cell.strip() for cell in r[1:])
                      or r[0].strip() and r[0] != (baseline[i] if i < len(baseline) else "")]
            expected_extras = [{"name": name, "values": [r[j] for r in filled]}
                               for j, name in enumerate(grid["headers"][7:], 7)]
            if rows != [grid["headers"][:7], *(r[:7] for r in filled)] or message.get("extras", []) != expected_extras:
                raise ValueError("편집표의 셀과 미리보기 값이 다릅니다. 미리보기를 다시 누르세요.")
        materials = parse_soil_table(rows, permeability_unit=unit)
        extras = extra_columns(message.get("extras", []), len(materials))
    except ValueError as exc:
        draft["grid_error"] = str(exc)
        raise
    draft["grid_preview"] = materials, extras
    return draft["grid_preview"]


def render_table_import(draft, drawing_id):
    sync_material_grid(draft)
    source = st.radio("표 입력 방식", ["붙여넣기", "TSV 파일"], horizontal=True, key="soil_paste_source_" + drawing_id)
    try:
        if source == "붙여넣기":
            message = soil_table_paste(drawing_id, key="soil_clipboard_" + drawing_id, grid_draft=component_snapshot(draft))
            preview = _grid_preview(draft, message, drawing_id)
        else:
            file = st.file_uploader("설계지반정수 TSV 파일", type=["tsv", "txt"], key="soil_tsv_" + drawing_id)
            unit = st.selectbox("단위 표기가 없는 투수계수", ["cm/s", "m/s"], key="paste_unit_" + drawing_id)
            preview = _file_preview(file, unit) if file is not None else None
    except ValueError as exc:
        st.warning(str(exc))
        return
    if not preview:
        return
    imported, extras = preview
    labels = {"name": "지반명", **FIELDS}
    display = [{labels[k]: row[k] if k != "kx_m_s" else f'{row[k]:.8g}' for k in GRID_FIELDS} for row in imported]
    for name, values in extras.items():
        for record, value in zip(display, values):
            record[name] = value
    st.dataframe(display, hide_index=True)
    names = {r["name"].casefold() for r in draft["materials"]}
    matched = sum(row["name"].casefold() in names for row in imported)
    st.caption(f"새 지반 {len(imported) - matched}개 · 같은 이름 {matched}개 갱신 · 투수계수는 m/s로 저장합니다.")
    st.caption("투수계수는 수평·수직에 동일하게 적용하고 포화단위중량은 기존 값을 유지합니다.")
    if extras:
        st.caption("추가 열은 지반별 참고 항목으로 저장합니다.")
    if st.button(f"지반 {len(imported)}개 적용", key="apply_soil_table_" + drawing_id):
        try:
            draft["selected"] = merge_materials(draft, imported, extras)
        except ValueError as exc:
            st.warning(str(exc))
            return
        sync_material_grid(draft)
        st.success(f"지반정수 {len(imported)}개를 적용했습니다.")
