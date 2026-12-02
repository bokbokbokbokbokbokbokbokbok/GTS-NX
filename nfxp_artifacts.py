"""Read native GTS files from an agent ZIP without writing archive paths.

The observed signatures were checked against 137 nonempty models and 138 results.
They identify the observed formats, not numerical validity or provenance.
MEC input decks and OUT solver logs have distinct ASCII banners, also present
in Korean files. An OUT banner identifies the log even if the solver stopped.
Listing reads headers. Downloading reads the selected member through its ZIP CRC.
"""

from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
import re
import stat
import struct
import unicodedata
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib


MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_RESULT_BYTES = 256 * 1024 * 1024
MAX_MEMBERS = 4096
MAX_DIRECTORY_BYTES = 4 * 1024 * 1024
_PROBE_BYTES = 256
_SIGNATURE = bytes.fromhex("960000004e45000064000000000000004d6563536f6c76657200000000000000")
_SIGNATURES = {"nfxp": _SIGNATURE, "gts": "_FXABULKDATAFILE_".encode("utf-16-le")}
_TEXT_HEADERS = {
    "mec": re.compile(rb"\$\$-+\$\$[ \t]*\r?\n\$\$[ \t]+midas GTS NX Data File[ \t]*(?:\r?\n|$)", re.I),
    "out": re.compile(rb"\*{10,}[ \t]*\r?\n\*\*[ \t]+MEC V\d+(?:\.\d+)+[ \t]+-[ \t]+"
                      rb"Modeling, Integrated Design & Analysis Software\b", re.I),
}
_KINDS = ("nfxp", "gts", "mec", "out")
_END = struct.Struct("<4s4H2IH")


def _check_header(data, kind):
    if kind in _TEXT_HEADERS:
        valid = b"\0" not in data and _TEXT_HEADERS[kind].match(data.removeprefix(b"\xef\xbb\xbf"))
    else:
        valid = len(data) >= _PROBE_BYTES and data.startswith(_SIGNATURES[kind])
    if not valid:
        raise ValueError(f"이 파일에서 지원하는 GTS NX {kind.upper()} 헤더를 확인할 수 없습니다.")


def _validate(data, kind):
    if len(data) > MAX_RESULT_BYTES:
        raise ValueError(f"{kind.upper()} 파일이 256 MiB 다운로드 한도를 초과합니다.")
    _check_header(data[:_PROBE_BYTES], kind)


def validate_nfxp(data: bytes) -> None:
    """Check the header of a standalone already-downloaded result."""
    _validate(data, "nfxp")


def validate_gts(data: bytes) -> None:
    """Check the header of a standalone native model."""
    _validate(data, "gts")


def validate_mec(data: bytes) -> None:
    """Check the input-deck banner, which fits in the first 256 bytes."""
    _validate(data, "mec")


def validate_out(data: bytes) -> None:
    """Check the solver-log banner, independently of the job outcome."""
    _validate(data, "out")


def _check_directory_size(data):
    if len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError("결과 ZIP이 256 MiB 다운로드 한도를 초과합니다.")
    # ZipFile creates ZipInfo objects before callers can count them. Bound both the
    # central directory and its entry count before asking zipfile to build its index.
    pos = data.rfind(b"PK\x05\x06", max(0, len(data) - 65535 - _END.size))
    if pos < 0 or len(data) - pos < _END.size:
        raise ValueError("해석 서버의 결과 묶음이 정상적인 ZIP 파일이 아닙니다.")
    _, disk, first_disk, disk_count, count, size, _, comment = _END.unpack_from(data, pos)
    if disk or first_disk or disk_count != count or pos + _END.size + comment != len(data):
        raise ValueError("분할되었거나 손상된 결과 ZIP입니다.")
    if count > MAX_MEMBERS or size > MAX_DIRECTORY_BYTES:
        raise ValueError("결과 ZIP의 파일 목록이 웹 다운로드 한도를 초과합니다.")
    # ZIP64's extra end record can supersede the values inspected above. Actual
    # files admitted by this reader fit conventional ZIP size and entry fields.
    if pos >= 20 and data[pos-20:pos-16] == b"PK\x06\x07":
        raise ValueError("이 다운로드 도구는 일반 ZIP 결과 묶음을 지원합니다.")


def _canonical_name(info):
    raw = info.orig_filename.replace("\\", "/")
    path = raw[:-1] if raw.endswith("/") else raw
    parts = path.split("/")
    if (any(p in ("", ".", "..") or p[-1] in " ." for p in parts) or
            any(ord(c) < 32 or c in '<>:"|?*' for c in path)):
        raise ValueError("결과 ZIP에 안전하게 식별할 수 없는 파일 경로가 있습니다.")
    return unicodedata.normalize("NFC", path)


@contextmanager
def _index(archive, kinds):
    _check_directory_size(archive)
    try:
        with ZipFile(BytesIO(archive)) as z:
            if len(z.infolist()) > MAX_MEMBERS:
                raise ValueError("결과 ZIP 안에 파일이 너무 많습니다.")
            members, seen = {}, set()
            for info in z.infolist():
                key = _canonical_name(info)
                if key.casefold() in seen:
                    raise ValueError("결과 ZIP 안에 중복된 파일 경로가 있습니다.")
                seen.add(key.casefold())
                kind = PurePosixPath(key).suffix.lower().lstrip(".")
                if info.orig_filename.endswith(("/", "\\")) or kind not in kinds:
                    continue
                mode = stat.S_IFMT(info.external_attr >> 16)
                if mode not in (0, stat.S_IFREG) or info.flag_bits & 1:
                    raise ValueError(f"{kind.upper()}는 암호화되지 않은 일반 파일이어야 합니다.")
                if info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                    raise ValueError(f"이 {kind.upper()}의 ZIP 압축 방식을 지원하지 않습니다.")
                if not 0 < info.file_size <= MAX_RESULT_BYTES:
                    raise ValueError(f"{kind.upper()}가 비어 있거나 크기가 다운로드 범위를 벗어났습니다.")
                members[key] = (kind, info)
            yield z, members
    except (BadZipFile, EOFError, zlib.error, UnicodeDecodeError) as error:
        raise ValueError("결과 ZIP 또는 그 안의 해석 파일이 손상되었습니다.") from error


def _download_name(member, duplicates, used):
    path = PurePosixPath(member)
    name, suffix, stem = path.name, path.suffix.lower(), path.stem
    if re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", stem, re.I):
        stem = "_" + stem
    stem = stem[:100]
    filename = stem + suffix
    if duplicates[name.casefold()] > 1 or filename.casefold() in used:
        prefix = PurePosixPath(member).parent.name[:40]
        digest = sha256(member.encode("utf-8")).hexdigest()[:12]
        base = f"{prefix + '_' if prefix else ''}{stem}_{digest}"
        filename = base + suffix
        serial = 2
        while filename.casefold() in used:
            filename = f"{base}_{serial}{suffix}"
            serial += 1
    used.add(filename.casefold())
    return filename


def _list(archive, kinds):
    """Return each result's unique member ID, suggested download filename and size."""
    with _index(archive, kinds) as (z, members):
        names = Counter(PurePosixPath(m).name.casefold() for m in members)
        results, used_names = [], set()
        for member, (kind, info) in members.items():
            with z.open(info) as src:
                _check_header(src.read(_PROBE_BYTES), kind)
            results.append({"member": member, "filename": _download_name(member, names, used_names),
                            "size": info.file_size, "kind": kind})
        return results


def _read(archive, member, kinds):
    """Read exactly one listed member. The client never supplies a filesystem path."""
    with _index(archive, kinds) as (z, members):
        if member not in members:
            raise ValueError("선택한 해석 파일이 이 결과 ZIP 안에 없습니다.")
        kind, info = members[member]
        with z.open(info) as src, BytesIO() as output:
            header = src.read(_PROBE_BYTES)
            _check_header(header, kind)
            output.write(header)
            while chunk := src.read(1024 * 1024):
                if output.tell() + len(chunk) > info.file_size:
                    raise ValueError(f"{kind.upper()}의 실제 크기와 ZIP의 파일 목록이 다릅니다.")
                output.write(chunk)
            if output.tell() != info.file_size:
                raise ValueError(f"{kind.upper()} 다운로드가 완료되지 않았습니다.")
            return output.getvalue()


def list_nfxp(archive: bytes) -> list[dict]:
    return [{k:v for k,v in record.items() if k != "kind"} for record in _list(archive, ("nfxp",))]


def read_nfxp(archive: bytes, member: str) -> bytes:
    return _read(archive, member, ("nfxp",))


def list_native_artifacts(archive: bytes, kind=None) -> list[dict]:
    """List observed native file types; an OUT log may describe an incomplete run."""
    if kind is not None and kind not in _KINDS:
        raise ValueError("지원하지 않는 GTS 작업 파일 종류입니다.")
    records = _list(archive, (kind,) if kind else _KINDS)
    return sorted(records, key=lambda r: _KINDS.index(r["kind"]))


def read_native_artifact(archive: bytes, member: str) -> bytes:
    kind = PurePosixPath(member).suffix.lower().lstrip(".")
    if kind not in _KINDS:
        raise ValueError("지원하지 않는 GTS 작업 파일 종류입니다.")
    return _read(archive, member, (kind,))
