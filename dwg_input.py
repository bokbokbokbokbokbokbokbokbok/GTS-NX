"""Convert a DWG copy on the application host using an installed CAD decoder."""

from importlib.util import find_spec
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4


MAX_DRAWING_BYTES = 25 * 1024 * 1024
MAX_DXF_BYTES = 128 * 1024 * 1024
TIMEOUT_SECONDS = 90
_DWG_VERSIONS = {b"AC1006", b"AC1009", b"AC1012", b"AC1014", b"AC1015",
                 b"AC1018", b"AC1021", b"AC1024", b"AC1027", b"AC1032"}
# Everything in this script is constant, including the ASCII output basename.
_EXPORT_SCRIPT = b"\r\n".join((
    b"FILEDIA", b"0", b"LEGACYCODESEARCH", b"0", b"SECURELOAD", b"2",
    b"DEMANDLOAD", b"0", b"APPAUTOLOAD", b"0",
    b"_.SAVEAS", b"_DXF", b"16", b"output.dxf", b"",
))


def validate_dwg(data: bytes) -> None:
    """Recognize a supported DWG version header; the converter reads the drawing."""
    if len(data) > MAX_DRAWING_BYTES:
        raise ValueError("DWG 도면은 25 MiB 이하로 올려 주세요.")
    if len(data) < 64 or data[:6] not in _DWG_VERSIONS or data[6] != 0:
        raise ValueError("지원하는 AutoCAD DWG 헤더를 확인할 수 없습니다.")


def _converter():
    if os.name == "nt":
        base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Autodesk"
        for path in sorted(base.glob("AutoCAD 20[0-9][0-9]/accoreconsole.exe"), reverse=True):
            if path.is_file():
                return "AutoCAD Core Console", str(path)
        path = shutil.which("accoreconsole.exe")
        if path:
            return "AutoCAD Core Console", path
    path = shutil.which("dwg2dxf")
    if path:
        return "GNU LibreDWG", path
    if find_spec("dwgtodxf") is not None:
        return "dwgtodxf", sys.executable
    raise ValueError("이 서버에서 DWG 변환기를 찾을 수 없습니다. 앱의 requirements.txt에서 dwgtodxf를 설치해 주세요.")


def _read_dxf(output):
    if not output.is_file() or output.is_symlink():
        raise ValueError("변환기가 DXF 파일을 생성하지 못했습니다.")
    if output.stat().st_size > MAX_DXF_BYTES:
        raise ValueError("변환된 DXF가 128 MiB를 초과합니다. 대상 단면만 내보내 주세요.")
    with output.open("rb") as source:
        data = source.read(MAX_DXF_BYTES + 1)
    if len(data) > MAX_DXF_BYTES:
        raise ValueError("변환된 DXF가 128 MiB를 초과합니다. 대상 단면만 내보내 주세요.")
    if (not re.search(rb"(?m)^ *0 *\r?\nSECTION\r?\n", data[:4096])
            or not re.search(rb"(?:^|\n) *0 *\r?\nEOF\s*\Z", data[-256:])):
        raise ValueError("완전한 텍스트 DXF를 확인할 수 없습니다.")
    return data


def convert_dwg_to_dxf(data: bytes) -> bytes:
    """Return an ASCII DXF container while preserving original drawing text encoding."""
    validate_dwg(data)
    backend, executable = _converter()
    try:
        with tempfile.TemporaryDirectory(prefix="geonx_dwg_") as work:
            directory = Path(work)
            drawing = directory / "drawing.dwg"
            drawing.write_bytes(data)
            if backend == "AutoCAD Core Console":
                profile = directory / "profile"
                profile.mkdir()
                script = directory / "export.scr"
                script.write_bytes(_EXPORT_SCRIPT)
                command = [executable, "/i", str(drawing), "/s", str(script), "/isolate",
                           "geonx_" + uuid4().hex, str(profile), "/product", "ACAD",
                           "/readonly", "/safemode"]
            elif backend == "dwgtodxf":
                if data[:6] in {b"AC1006", b"AC1009"}:
                    raise ValueError("이 서버는 DWG R13부터 지원합니다. 도면을 AutoCAD R13 이상으로 저장해 주세요.")
                # Use this interpreter's installed wheel even if console scripts
                # aren't on PATH. R2018 preserves Korean layer names in UTF-8.
                command = [executable, "-I", "-m", "dwgtodxf.cli", "drawing.dwg",
                           "-o", "output.dxf", "--dxf-version", "R2018"]
            else:
                command = [executable, "-o", "output.dxf", "drawing.dwg"]
            completed = subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       timeout=TIMEOUT_SECONDS,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if completed.returncode:
                raise ValueError(f"{backend}에서 DWG를 변환하지 못했습니다 (종료 코드 {completed.returncode}).")
            return _read_dxf(directory / "output.dxf")
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{backend}가 {TIMEOUT_SECONDS}초 안에 DWG 변환을 마치지 못했습니다.") from error
    except OSError as error:
        raise ValueError(f"{backend}의 실행 또는 임시 도면 파일을 확인할 수 없습니다.") from error
