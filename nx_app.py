"""Streamlit entry point for the synthetic survey demo."""
from collections import deque
from hashlib import sha256
from hmac import compare_digest
from os import environ
from pathlib import Path
from threading import Lock
from time import monotonic

import streamlit as st


@st.cache_resource
def throttle():
    return Lock(), deque()


def allow_attempt():
    lock, attempts = throttle()
    with lock:
        now = monotonic()
        while attempts and now - attempts[0] >= 60:
            attempts.popleft()
        if len(attempts) >= 12:
            return False
        attempts.append(now)
        return True


def configured_password():
    password = environ.get("SURVEY_DEMO_PASSWORD")
    if not password:
        try:
            password = st.secrets.get("SURVEY_DEMO_PASSWORD")
        except FileNotFoundError:
            return None
    return password if isinstance(password, str) and len(password) >= 6 else None


def verify_password(expected):
    candidate = st.session_state.pop("survey_password_input", "")
    st.session_state.pop("survey_until", None)
    if not allow_attempt():
        st.session_state["survey_error"] = "시도가 많습니다. 잠시 후 다시 시도해 주세요."
        return
    if compare_digest(sha256(candidate.encode()).digest(), sha256(expected.encode()).digest()):
        st.session_state["survey_until"] = monotonic() + 7200
        st.session_state.pop("survey_error", None)
    else:
        st.session_state["survey_error"] = "비밀번호가 맞지 않습니다."



# The selected drawing stays inside the browser. Only the pinned converter is fetched.
DWG_BROWSER = r'''
// LibreDWG via MLightCAD libredwg-web (GPL-3.0): https://github.com/mlightcad/libredwg-web
let activeDwgWorker;
async function convertDwgInBrowser(file) {
  const buffer = await file.arrayBuffer();
  if (!/^AC10\d{2}$/.test(new TextDecoder().decode(buffer.slice(0,6)))) throw Error('지원되는 DWG 도면인지 확인해 주세요.');
  if (activeDwgWorker) activeDwgWorker();
  return new Promise((resolve,reject) => {
    const url = URL.createObjectURL(new Blob(["\nconst base = '@mlightcad/libredwg-web@0.9.12/';\nasync function asset(path, sha) {\n  for (const host of ['https://cdn.jsdelivr.net/npm/', 'https://unpkg.com/']) {\n    try {\n      const response = await fetch(host + base + path, {\n        credentials:'omit', referrerPolicy:'no-referrer', signal:AbortSignal.timeout(14000)\n      });\n      if (!response.ok) continue;\n      const bytes = await response.arrayBuffer();\n      const actual = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2,'0')).join('');\n      if (actual === sha) return bytes;\n    } catch (_) {}\n  }\n  throw Error('변환 모듈에 연결하지 못했습니다. 인터넷 연결을 확인하거나 ASCII DXF로 저장해 주세요.');\n}\nself.onmessage = async ({data:buffer}) => {\n  let url;\n  try {\n    const [script, wasmBinary] = await Promise.all([\n      asset('dist/libredwg-web.js', 'adbc7e2dae9b9da8848adf4cc88c2f334260bc9d6f91c252e6c54cfb7ecb2ed9'),\n      asset('wasm/libredwg-web.wasm', '39a35d440dd44fb0ab0e8fa7c59dd6d551adaf42d6672bbf18bb1dacb9298cf0')\n    ]);\n    url = URL.createObjectURL(new Blob([script], {type:'text/javascript'}));\n    const {createModule, LibreDwg} = await import(url);\n    const instance = await createModule({wasmBinary:new Uint8Array(wasmBinary),print:()=>{},printErr:()=>{}});\n    const bytes = LibreDwg.createByWasmInstance(instance).dwg_write_dxf(buffer);\n    if (!bytes || bytes.byteLength > 64*1024*1024) throw Error('도면을 변환할 수 없거나 변환 결과가 너무 큽니다. ASCII DXF로 저장해 주세요.');\n    const header = new TextDecoder().decode(bytes.slice(0,16384));\n    const version = Number(header.match(/\\$ACADVER\\s+1\\s+AC(\\d{4})/)?.[1]);\n    const cp = header.match(/\\$DWGCODEPAGE\\s+3\\s+ANSI_(\\d+)/i)?.[1];\n    const legacy = ({949:'euc-kr',932:'shift_jis',936:'gbk',950:'big5',1252:'windows-1252'})[cp];\n    let contents;\n    try { contents = new TextDecoder('utf-8',{fatal:true}).decode(bytes); }\n    catch (_) { contents = new TextDecoder(version < 1021 && legacy ? legacy : 'utf-8').decode(bytes); }\n    if (!/\\r?\\n\\s*EOF\\s*$/i.test(contents)) throw Error('변환 결과가 완전하지 않습니다. ASCII DXF로 저장해 주세요.');\n    self.postMessage({contents});\n  } catch (error) {\n    self.postMessage({error:error?.message || 'DWG 변환에 실패했습니다.'});\n  } finally { if (url) URL.revokeObjectURL(url); }\n};\n"], {type:'text/javascript'}));
    let worker;
    try { worker = new Worker(url, {type:'module'}); }
    catch (_) { URL.revokeObjectURL(url); reject(Error('이 브라우저에서 DWG를 열 수 없습니다. ASCII DXF를 사용해 주세요.')); return; }
    const end = error => {
      clearTimeout(timer); worker.terminate(); URL.revokeObjectURL(url);
      if (activeDwgWorker === cancel) activeDwgWorker = null;
      if (error) reject(Error(error));
    };
    const cancel = () => end('다른 도면이 선택됐습니다.');
    const timer = setTimeout(() => end('DWG 변환 시간이 초과됐습니다. 작은 도면이나 ASCII DXF로 다시 시도해 주세요.'),55000);
    activeDwgWorker = cancel;
    worker.onerror = () => end('DWG 변환을 실행하지 못했습니다. ASCII DXF로 저장해 주세요.');
    worker.onmessage = ({data}) => { end(data.error); if (!data.error) resolve(data.contents); };
    worker.postMessage(buffer,[buffer]);
  });
}
const canConvertDwg = Boolean(window.Worker && window.crypto?.subtle);
'''


def add_browser_dwg(html):
    marker = "const canConvertDwg = false;"
    start = "        const response = await fetch('/api/dwg',"
    end = "        contents = await response.text();"
    if html.count(marker) != 1 or html.count(start) != 1:
        return html
    prefix, rest = html.split(start, 1)
    discarded, found, suffix = rest.partition(end)
    if not found or len(discarded) > 1200:
        return html
    html = prefix + "        contents = await convertDwgInBrowser(file);" + suffix
    html = html.replace("DWG를 변환하려면 로컬 서버에서 웹앱을 열어주세요.", "이 브라우저에서 DWG 변환을 할 수 없습니다. ASCII DXF로 저장해 주세요.", 1)
    return html.replace(marker, DWG_BROWSER, 1)



def survey_hub_key():
    key = st.session_state.get("survey_hub_session_key") or environ.get("BUILDING_HUB_SERVICE_KEY")
    if not key:
        try:
            key = st.secrets.get("BUILDING_HUB_SERVICE_KEY")
        except FileNotFoundError:
            pass
    return key.strip() if isinstance(key,str) and key.strip() else None

def survey_spatial_config():
    def setting(name):
        value=environ.get(name)
        if not value:
            try:
                value=st.secrets.get(name)
            except FileNotFoundError:
                pass
        return value.strip() if isinstance(value,str) and value.strip() else None
    domain=st.session_state.get("survey_spatial_domain") or setting("SPATIAL_API_DOMAIN") or "gts-nx-egpcczduxskal8k73xctb7.streamlit.app"
    return st.session_state.get("survey_spatial_key") or setting("SPATIAL_API_KEY"),domain

def set_spatial_key():
    key=(st.session_state.pop("survey_spatial_input","") or "").strip()
    if not 12<=len(key)<=160 or not all(c.isascii() and (c.isalnum() or c in "_-") for c in key):
        st.session_state["survey_spatial_error"]="공식 공간정보 API 키를 확인하세요."
        return
    domain=(st.session_state.get("survey_spatial_domain_input") or "").strip()
    if len(domain)>180 or any(c.isspace() or c in "<>&?@" for c in domain):
        st.session_state["survey_spatial_error"]="발급할 때 등록한 서비스 도메인을 확인하세요."
        return
    from official_spatial import fetch_layer
    try:
        fetch_layer([126.975,37.560,126.977,37.562],key,domain or survey_spatial_config()[1])
    except (ValueError,RuntimeError) as exc:
        st.session_state["survey_spatial_error"]=str(exc)
        return
    st.session_state["survey_spatial_key"]=key
    st.session_state["survey_spatial_domain"]=domain or survey_spatial_config()[1]
    st.session_state.pop("survey_spatial_error",None)

def spatial_settings():
    key,domain=survey_spatial_config()
    if key:
        st.caption("공식 공간정보 연결됨 · 도면 중심선 기준으로 지도 자동 조회")
        return
    with st.expander("공식 공간정보 API 연결"):
        st.caption("공공데이터포털에 등록된 국토교통부 공간정보의 제공 서버는 브이월드입니다. 건축HUB 키와 다릅니다.")
        st.markdown("[공식 공간정보 키 신청](https://www.vworld.kr/v4po_apiappl_s001.do) · [데이터 출처](https://www.data.go.kr/data/15123970/openapi.do)")
        with st.form("survey_spatial_cfg",clear_on_submit=True):
            st.text_input("공식 공간정보 일반 인증키",type="password",key="survey_spatial_input",max_chars=160)
            st.text_input("등록 서비스 도메인", value=domain,key="survey_spatial_domain_input",max_chars=180)
            st.form_submit_button("공식 공간정보 연결", on_click=set_spatial_key)
        if st.session_state.get("survey_spatial_error"): st.warning(st.session_state["survey_spatial_error"])

@st.cache_resource
def live_survey_component():
    return st.components.v2.component(
        "survey_official_layers_v3", html='<div class="survey-live-host"></div>',
        js=Path(__file__).with_name("survey_hub_bridge.mjs").read_text(encoding="utf-8"),
    )

def render_live_survey(html):
    from building_hub_live import fetch_batch
    key = survey_hub_key()
    map_key, domain = survey_spatial_config()
    component = live_survey_component()
    result = component(
        key="survey_live_view", data=dict(html=html,version=sha256(html.encode()).hexdigest(),enabled=bool(key),mapEnabled=bool(map_key),reply=st.session_state.get("survey_live_reply")),
        on_query_change=lambda: None)
    msg = result.get("query")
    if not isinstance(msg, dict):
        return
    kind=msg.get("kind")
    if kind not in ("map","hub") or (kind=="map" and not map_key) or (kind=="hub" and not key):
        return
    rid = msg.get("id")
    if not isinstance(rid,str) or not 1 <= len(rid) <= 80 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in rid):
        return
    if (st.session_state.get("survey_live_reply") or {}).get("id") == rid:
        return
    reply = dict(type="survey-map-reply" if kind=="map" else "survey-live-reply",id=rid)
    now = monotonic()
    throttle_key="survey_next_"+kind
    try:
        if now < st.session_state.get(throttle_key,0):
            raise ValueError("연속 조회 요청입니다. 잠시 뒤 다시 조회하세요.")
        st.session_state[throttle_key]=now+(0.8 if kind=="map" else 0.6)
        if kind=="map":
            from official_spatial import fetch_map
            reply["layers"]=fetch_map(msg.get("box"),map_key,domain)
        else:
            reply["parcels"]=fetch_batch(msg.get("pnus"),key)
    except (RuntimeError, ValueError) as exc:
        reply["error"]=str(exc)
    st.session_state["survey_live_reply"]=reply
    st.rerun()

def main():
    st.set_page_config(page_title="연도변조사 가상 데모", layout="wide")
    st.title("연도변조사 가상 데모")
    password = configured_password()
    if not password:
        st.info("비밀번호 설정 후 데모를 사용할 수 있습니다.")
        st.stop()
    if monotonic() >= st.session_state.get("survey_until", 0):
        with st.form("survey_access"):
            st.text_input("비밀번호", type="password", key="survey_password_input")
            st.form_submit_button("데모 열기", on_click=verify_password, args=(password,))
        if st.session_state.get("survey_error"):
            st.error(st.session_state["survey_error"])
        st.stop()

    st.caption("국토교통부 공식 공간정보의 건물·계획도로·계획 공원/녹지와 건축HUB 표제부를 사용합니다. 씨:리얼은 확인용 링크입니다. DWG 파일은 브라우저 밖으로 보내지 않습니다.")
    try:
        html = Path(__file__).with_name("demo.html").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        st.error("데모 화면 파일을 읽을 수 없습니다.")
        st.stop()
    # Hide actions that depend on the original local server.
    css = "<style>#gims-water-form, #hub-key-form, #gis-key-form {display:none!important}</style>"
    html = add_browser_dwg(html)
    st.caption("DWG는 브라우저에서 변환합니다. 외부참조나 블록 안의 중심선은 미리보기에 표시되지 않을 수 있습니다.")
    st.markdown("DWG 변환: [MLightCAD LibreDWG-Web](https://github.com/mlightcad/libredwg-web) (GPL-3.0)")
    hook = Path(__file__).with_name("survey_hub_hook.js").read_text(encoding="utf-8")
    base = Path(__file__).parent
    hook += "\n" + (base / "survey_spatial_hook.js").read_text(encoding="utf-8")
    hook += "\n" + (base / "survey_workbook.js").read_text(encoding="utf-8")
    vendor = (base / "survey_fflate.js").read_text(encoding="utf-8")
    css += "<script>" + vendor + "</script>"
    marker = "new ResizeObserver(() => draw()).observe(canvas);"
    if html.count(marker) != 1:
        st.error("시연 화면 버전을 확인하세요.")
        st.stop()
    html = html.replace(marker, marker + "\n" + hook, 1)
    html = html.replace("씨:리얼 건물 외곽과 CAD 중심선을 같은 좌표계로 겹쳤습니다.", "건물 외곽과 CAD 중심선을 같은 좌표계로 겹쳤습니다.")
    if not survey_hub_key():
        def set_session_hub_key():
            candidate=(st.session_state.pop("survey_hub_input","") or "").strip()
            if 12 <= len(candidate) <= 512 and not any(c.isspace() for c in candidate):
                from building_hub_live import fetch_batch
                demo_pnu="1168010300100120000"
                checked=fetch_batch([demo_pnu],candidate)
                if "records" in checked.get(demo_pnu,{}):
                    st.session_state["survey_hub_session_key"]=candidate
                    st.session_state.pop("survey_hub_key_error",None)
                    st.session_state["survey_hub_key_verified"]=True
                else:
                    st.session_state["survey_hub_key_error"]="공공데이터포털 표제부 API가 키를 승인하지 않았거나 응답하지 않았습니다. 일반 인증키와 활용 승인 상태를 확인하세요."
            else:
                st.session_state["survey_hub_key_error"]="공공데이터포털 일반 인증키(Decoding)를 입력하세요."
        with st.expander("건축HUB 인증키 설정"):
            st.caption("공공데이터포털 일반 인증키(Decoding)는 이 세션의 서버 메모리에만 둡니다. 비밀번호나 GitHub에는 저장하지 않습니다.")
            with st.form("survey_hub_cfg", clear_on_submit=True):
                st.text_input("공공데이터포털 일반 인증키(Decoding)",type="password",max_chars=512,key="survey_hub_input")
                st.form_submit_button("건축HUB 연결",on_click=set_session_hub_key)
        if st.session_state.get("survey_hub_key_error"):
            st.warning(st.session_state["survey_hub_key_error"])
        else:
            st.info("건축HUB 키를 연결하면 실제 대장을 조회할 수 있습니다.")
    elif st.session_state.get("survey_hub_key_verified"):
        st.success("건축HUB 표제부 API 인증 확인 완료")
    else:
        st.caption("건축HUB 키 설정됨 · 대장 조회 시 접속을 확인합니다.")
    html=html.replace("void loadLocalMap();","",1)
    html=html.replace("씨:리얼 건물 도형 미연결","공식 건물 도형 미연결").replace("씨:리얼 또는 건축HUB에서 제공되는 공식 건물 도형이 연결되면","국토교통부 공식 건물 도형을 조회하면")
    spatial_settings()
    st.caption("공간정보 출처: 국토교통부 · 공공데이터포털 15123970, 15057108, 15057482. 계획시설 도형은 준공 현황과 다를 수 있습니다.")
    render_live_survey(html.replace("</head>", css + "</head>", 1))


if __name__ == "__main__":
    main()
