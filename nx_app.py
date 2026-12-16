"""Streamlit entry point for the existing survey preview."""

from base64 import b64encode
from gzip import compress
from pathlib import Path

import streamlit as st


@st.cache_data(show_spinner=False)
def survey_html(template: str, map_data: bytes) -> str:
    encoded_map = b64encode(compress(map_data, compresslevel=5)).decode("ascii")
    map_script = f"""
const surveyMap = (() => {{
  let data;
  return () => data ??= fetch('data:application/octet-stream;base64,{encoded_map}')
    .then(response => new Response(
      response.body.pipeThrough(new DecompressionStream('gzip'))
    ).json());
}})();
"""
    substitutions = {
        '<script type="module">': '<script type="module">\n' + map_script,
        "  if (location.protocol!=='http:') return;\n": "",
        """    projectMapsRequest ??= fetch('/project-map.json').then(async response=>{
      if (!response.ok) throw Error('현황도를 불러오지 못했습니다.');
      const map=await response.json();
      return map;
    });""": "    projectMapsRequest ??= surveyMap();",
        "const canConvertDwg = location.protocol === 'http:';": "const canConvertDwg = false;",
        "$('gims-water-form').hidden=location.protocol==='file:' || !/^\\d+$/.test(national?.station_id ?? '');":
            "$('gims-water-form').hidden=true;",
    }
    for old, new in substitutions.items():
        if template.count(old) != 1:
            raise ValueError("기존 조사 화면의 버전을 확인하세요.")
        template = template.replace(old, new, 1)
    cloud_css = """
<style>
  #export, details:has(#hub-key-form), #gims-water-form { display: none; }
</style>
"""
    return template.replace("</head>", cloud_css + "</head>", 1)


def main() -> None:
    st.set_page_config(page_title="연도변 조사", layout="wide")
    root = Path(__file__).resolve().parent
    try:
        template = (root / "survey-local.html").read_text(encoding="utf-8")
        map_data = (root / "project-map.json").read_bytes()
        preview = survey_html(template, map_data)
    except (OSError, ValueError) as error:
        st.error(f"조사 화면을 열 수 없습니다. 배포 파일을 확인하세요. ({error})")
        return
    st.info("DXF 미리보기와 수위 CSV 집계를 지원합니다. DWG 변환, 온라인 API 조회, 양식 엑셀 출력은 로컬 앱에서 사용할 수 있습니다.")
    st.iframe(preview, height=1200, alt="연도변 조사 미리보기")


if __name__ == "__main__":
    main()
