"""Read native models, solver inputs, solver output and verified results from an archive."""

from collections import defaultdict
from hashlib import sha256
import os
from pathlib import Path, PureWindowsPath
import re
import stat

from nfxp_artifacts import validate_gts, validate_mec, validate_nfxp, validate_out


_GTS_HEADER = "_FXABULKDATAFILE_".encode("utf-16-le")
_FINISHED = b"YOUR JOB IS SUCCESSFULLY COMPLETED"
_MAX_DOWNLOAD = 256 * 1024 * 1024
_MAX_LOG = 8 * 1024 * 1024
_FAILED = re.compile(rb"^[ \t]*(?:\*+[ \t]*)?(?:FATAL ERROR[ \t]*(?:\[\d+\]|:)|ERROR[ \t]+\[\d+\]|"
                     rb"(?:ANALYSIS|JOB)(?:[ \t]+(?:IS|WAS))?[ \t]+(?:FAILED\b|ABORTED\b|"
                     rb"TERMINATED[ \t]+(?:ABNORMALLY\b|DUE TO\b)))", re.M | re.I)
_TEXT_VALIDATORS = {"mec": validate_mec, "out": validate_out}


def _linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _root():
    configured = os.environ.get("GEO_NX_TRAINING_DIR")
    folder = Path(configured).expanduser() if configured else Path(__file__).resolve().parents[1] / "@학습자료"
    if not folder.is_absolute() or not folder.is_dir() or _linked(folder):
        return None
    return folder.resolve()


def _folders(root):
    """Scan the configured archive only; ignore links, limit the work per request."""
    todo = [(root, 0)]
    visited = entries = 0
    while todo:
        folder, depth = todo.pop()
        if _linked(folder):
            continue
        visited += 1
        if visited > 4000:
            raise ValueError("결과 보관 폴더의 하위 폴더 수가 조회 범위를 초과했습니다.")
        files = {}
        for item in folder.iterdir():
            entries += 1
            if entries > 100000:
                raise ValueError("결과 보관 폴더의 항목 수가 조회 범위를 초과했습니다.")
            if _linked(item):
                continue
            if item.is_dir():
                if depth < 6:
                    todo.append((item, depth + 1))
            elif item.suffix.casefold() in {".gts", ".mec", ".out", ".log", ".nfxp"} and item.is_file():
                files[item.name.casefold()] = item
        if files:
            yield folder, files


def _text(raw):
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp949")


def _control(head):
    # In GTS NX MEC files the title and all stage labels precede BEGIN BULK.
    head, marker, _ = head.partition(b"BEGIN BULK")
    if not marker or b"midas GTS NX Data File" not in head:
        return None, []
    text = _text(head)
    titles = re.findall(r"^TITLE[ \t]*=[ \t]*([^\r\n]+)", text, re.M)
    stages = re.findall(r"^[ \t]*LABEL[ \t]*=[ \t]*([^\r\n]+)", text, re.M)
    return titles[0].strip() if len(titles) == 1 else None, [s.strip() for s in stages]


def _head(path, length):
    with path.open("rb") as stream:
        return stream.read(length)


def _footer(path):
    with path.open("rb") as stream:
        size = stream.seek(0, os.SEEK_END)
        stream.seek(max(0, size - 8192), os.SEEK_SET)
        return stream.read(8192)


def _id(relative):
    return sha256(relative.as_posix().encode("utf-8")).hexdigest()


def _description(relative):
    station = re.search(r"(?<!\d)\d{1,3}km\d{3}(?!\d)", relative.parts[0], re.I)
    return dict(station=station[0] if station else None, case_label=relative.parent.as_posix(),
                archived=any(s.lower().strip("@ ") == "old" for s in relative.parts[:-1]))


def _valid(path, validate):
    if path is None or not 0 < path.stat().st_size <= _MAX_DOWNLOAD:
        return False
    try:
        validate(_head(path, 256))
    except ValueError:
        return False
    return True


def _native_models(root, wanted=None):
    for _, files in _folders(root):
        for model in files.values():
            if model.suffix.casefold() != ".gts":
                continue
            relative = model.relative_to(root)
            identifier = _id(relative)
            if wanted is not None and identifier != wanted:
                continue
            size = model.stat().st_size
            if not _valid(model, validate_gts):
                continue
            yield dict(id=identifier, model=model.name, filename=model.name,
                       size_bytes=size, **_description(relative)), model


def _run_status(expected_stages, mec_name, out, log):
    tail = _footer(out) if out else b""
    log_bytes = b""
    if log and log.stat().st_size <= _MAX_LOG:
        with log.open("rb") as stream:
            log_bytes = stream.read(_MAX_LOG + 1)
    if len(log_bytes) > _MAX_LOG:
        log_bytes = b""
    try:
        text = _text(log_bytes)
    except UnicodeDecodeError:
        text = ""
    recorded = re.match(r"READING INPUT FILE \[([^\r\n]+)\]", text)
    if recorded and PureWindowsPath(recorded[1]).name.casefold() != mec_name.casefold():
        text, log_bytes = "", b""
    if _FAILED.search(tail) or _FAILED.search(log_bytes):
        return "failed", None
    if not expected_stages or _FINISHED not in tail or not text:
        return "unconfirmed", None
    names = re.findall(r"PERFORMING ANALYSIS TYPE=\[[^\]]+\]\s+LABEL=\[([^\]\r\n]+)\]", text)
    completions = len(re.findall(r"^[ \t]*ANALYSIS COMPLETED[ \t]*\r?$", text, re.M))
    warnings = re.search(r"(?m)^TOTAL WARNINGS\s*:\s*(\d+)", text)
    if names != expected_stages or completions != len(expected_stages) or warnings is None:
        return "unconfirmed", None
    return "completed", int(warnings[1])


def _analyses(root, wanted=None):
    for _, files in _folders(root):
        models = [p for p in files.values() if p.suffix.casefold() == ".gts"]
        groups = defaultdict(dict)
        for path in files.values():
            kind = path.suffix.casefold()[1:]
            if kind in {"mec", "log", "out", "nfxp"}:
                groups[path.stem.casefold()][kind] = path
        for stem, members in groups.items():
            source = members.get("mec") or members.get("out")
            if source is None:
                continue
            mec_path = members.get("mec") or source.with_suffix(".mec")
            relative = mec_path.relative_to(root)
            identifier = _id(relative)
            if wanted is not None and identifier != wanted:
                continue
            matching = [g for g in models if stem.startswith(g.stem.casefold() + "_")]
            if not matching:
                continue
            model = max(matching, key=lambda p: len(p.stem))
            if not _valid(model, validate_gts):
                continue
            title = source.stem[len(model.stem) + 1:]
            paths = {k: members[k] for k, validate in _TEXT_VALIDATORS.items() if _valid(members.get(k), validate)}
            stages = []
            if "mec" in paths:
                try:
                    internal_title, stages = _control(_head(mec_path, 256 * 1024))
                except UnicodeDecodeError:
                    internal_title, stages = None, []
                if internal_title is not None and internal_title.casefold() != title.casefold():
                    continue
                if internal_title is None or not re.search(rb"(?m)^ENDDATA[ \t]*\r?$", _footer(mec_path)):
                    del paths["mec"]
                    stages = []
            if not paths or not title:
                continue
            status, warnings = _run_status(stages, mec_path.name, paths.get("out"), members.get("log"))
            row = dict(id=identifier, model_id=_id(model.relative_to(root)), model=model.name,
                       analysis=title, run_status=status, stage_count=len(stages), warnings=warnings,
                       artifacts={k: dict(filename=p.name, size_bytes=p.stat().st_size) for k,p in paths.items()},
                       **_description(relative))
            result = members.get("nfxp")
            if status != "completed" or not _valid(result, validate_nfxp):
                result = None
            yield row, paths, result


def _result_row(row, result):
    return {**row, "filename": result.name, "size_bytes": result.stat().st_size}


def list_cases():
    """List result files with a successful OUT and matching completed MEC stages in the LOG."""
    try:
        root = _root()
        data = [_result_row(row, result) for row, _, result in _analyses(root) if result] if root else []
    except OSError as exc:
        raise ValueError("서버의 GTS NX 결과 보관 폴더를 읽을 수 없습니다.") from exc
    return sorted(data, key=lambda r:(r["case_label"].casefold(), r["model"].casefold(), r["analysis"].casefold()))


def list_models():
    """List all recognized GTS models with zero, one, or more matching result options."""
    try:
        root = _root()
        if root is None:
            return []
        analyses, results = defaultdict(list), defaultdict(list)
        for row, _, result in _analyses(root):
            analyses[row["model_id"]].append(row)
            if result:
                results[row["model_id"]].append(_result_row(row, result))
        models = []
        for model, _ in _native_models(root):
            matches = sorted(results[model["id"]], key=lambda r: r["analysis"].casefold())
            inputs = sorted(analyses[model["id"]], key=lambda r: r["analysis"].casefold())
            models.append({**model, "results": matches, "analyses": inputs})
        return sorted(models, key=lambda r:(r["case_label"].casefold(), r["model"].casefold()))
    except OSError as exc:
        raise ValueError("서버의 GTS NX 모델 보관 폴더를 읽을 수 없습니다.") from exc


def _download_bytes(path, size, validate):
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        if before.st_size != size or not (32 <= size <= _MAX_DOWNLOAD):
            raise ValueError("선택한 파일이 변경되었습니다.")
        data = stream.read(size + 1)
        after = os.fstat(stream.fileno())
    if len(data) != size or before.st_mtime_ns != after.st_mtime_ns:
        raise ValueError("선택한 파일이 변경되었거나 형식을 확인할 수 없습니다.")
    validate(data)
    return data


def prepare_model_download(model_id):
    """Read only the selected native model; no analysis or result bundle is required."""
    if not isinstance(model_id, str) or re.fullmatch(r"[0-9a-f]{64}", model_id) is None:
        raise ValueError("목록에서 GTS NX 모델을 선택해 주세요.")
    try:
        root = _root()
        selected = next(_native_models(root, model_id), None) if root else None
        if selected is None:
            raise ValueError("선택한 GTS NX 모델을 보관 폴더에서 확인할 수 없습니다.")
        row, path = selected
        data = _download_bytes(path, row["size_bytes"], validate_gts)
        return {**row, "data": data, "sha256": sha256(data).hexdigest(),
                "header_marker": _GTS_HEADER.decode("utf-16-le")}
    except OSError as exc:
        raise ValueError("선택한 GTS NX 모델을 읽을 수 없습니다.") from exc


def _selected(case_id):
    if not isinstance(case_id, str) or re.fullmatch(r"[0-9a-f]{64}", case_id) is None:
        raise ValueError("목록의 결과를 선택해 주세요.")
    root = _root()
    selected = next(_analyses(root, case_id), None) if root else None
    if selected is None:
        raise ValueError("선택한 해석 자료를 보관 폴더에서 확인할 수 없습니다.")
    return selected


def prepare_analysis_download(case_id, kind):
    """Read one exact native input or text output, preserving its original Korean encoding."""
    if kind not in ("mec", "out"):
        raise ValueError("MEC 또는 OUT 파일을 선택해 주세요.")
    try:
        row, paths, _ = _selected(case_id)
        if kind not in paths:
            raise ValueError("선택한 케이스에서 해당 파일을 확인할 수 없습니다.")
        info = row["artifacts"][kind]
        data = _download_bytes(paths[kind], info["size_bytes"], _TEXT_VALIDATORS[kind])
        if b"\x00" in data:
            raise ValueError("선택한 파일에 텍스트 형식과 일치하지 않는 바이트가 있습니다.")
        _text(data)
        return {**row, **info, "kind": kind, "data": data, "sha256": sha256(data).hexdigest()}
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError("선택한 GTS NX 텍스트 자료를 읽을 수 없습니다.") from exc


def prepare_download(case_id):
    """Load one selected NFXP only after confirming native completion for every MEC stage."""
    try:
        row, _, result = _selected(case_id)
        if result is None:
            raise ValueError("선택한 결과를 보관 폴더에서 확인할 수 없습니다.")
        info = _result_row(row, result)
        data = _download_bytes(result, info["size_bytes"], validate_nfxp)
        return {**info, "data": data, "sha256": sha256(data).hexdigest()}
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError("선택한 GTS NX 자료를 읽을 수 없습니다.") from exc
