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

    st.caption("가상 중심선과 가상 건물로 시연합니다. 실제 공구 자료와 실시간 API 조회는 포함하지 않습니다.")
    try:
        html = Path(__file__).with_name("demo.html").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        st.error("데모 화면 파일을 읽을 수 없습니다.")
        st.stop()
    # Hide actions that depend on the original local server.
    css = "<style>#gims-water-form, details:has(#hub-key-form) {display:none!important}</style>"
    st.iframe(html.replace("</head>", css + "</head>", 1), height=1200, alt="연도변조사 가상 데모")


if __name__ == "__main__":
    main()
