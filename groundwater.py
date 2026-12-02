"""Groundwater input and phreatic-line comparisons in section X/Y coordinates."""

from bisect import bisect_left
import csv
from io import StringIO
import math

from section_geometry import _decoded_slice, _PATH, _road_segment, _XY


def _number(value):
    if isinstance(value, bool):
        raise ValueError("좌표와 수위는 유한한 숫자로 입력하세요.")
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("좌표와 수위는 유한한 숫자로 입력하세요.") from exc
    if not math.isfinite(number):
        raise ValueError("좌표와 수위는 유한한 숫자로 입력하세요.")
    return number


def _point(pair):
    if not isinstance(pair, (tuple, list)) or len(pair) != 2:
        raise ValueError("X와 Y 좌표가 한 쌍으로 필요합니다.")
    return [_number(pair[0]), _number(pair[1])]


def _profile(vertices):
    if not isinstance(vertices, (tuple, list)) or len(vertices) < 2:
        raise ValueError("수위선에는 서로 다른 X 좌표가 두 개 이상 필요합니다.")
    points = [_point(p) for p in vertices]
    if points[0][0] > points[-1][0]:
        points.reverse()
    if any(a[0] >= b[0] for a, b in zip(points, points[1:])):
        raise ValueError("수위선은 X 방향으로 이어져야 합니다. 수직·역행·중복 꼭짓점을 확인하세요.")
    return points


def _head(points, x):
    """Linear head only on the closed interval actually covered by the profile."""
    index = bisect_left(points, x, key=lambda p: p[0])
    if index < len(points) and points[index][0] == x:
        return points[index][1]
    if index == 0 or index == len(points):
        return None
    a, b = points[index-1], points[index]
    fraction = (x - a[0]) / (b[0] - a[0])
    return _number((1 - fraction) * a[1] + fraction * b[1])


def resolve_cad_point(inspection, segment_id, fraction):
    """Return a model-space point on the selected original, visible CAD segment."""
    edge = _road_segment(inspection, segment_id) if inspection else None
    t = _number(fraction)
    if edge is None or not 0 <= t <= 1:
        raise ValueError("도면에서 실제 선분 위의 기준점을 선택하세요.")
    return [_number((1 - t)*edge[a] + t*edge[b]) for a, b in (("x1", "x2"), ("y1", "y2"))]


def resolve_cad_path(inspection, path_id, segment_id=None):
    """Resolve one complete open LINE/POLYLINE in either preview representation."""
    if type(path_id) is not int or not inspection or not 0 <= path_id < inspection.get("display_count", len(inspection.get("geometry", []))):
        raise ValueError("이 도면의 수위선 객체를 다시 선택하세요.")
    if segment_id is not None and (
        not isinstance(segment_id, str) or not segment_id.startswith(f"{path_id}:")
        or _road_segment(inspection, segment_id) is None
    ):
        raise ValueError("수위선 객체와 선택한 CAD 선분이 일치하지 않습니다.")
    overview = inspection.get("overview")
    if overview:
        block, within = divmod(path_id, 256)
        headers = _decoded_slice(overview["paths"], block*256*_PATH.size, (within+1)*_PATH.size)
        records = list(_PATH.iter_unpack(headers))
        count_flags = records[-1][1]
        count = count_flags & 0x7fffffff
        closed = bool(count_flags >> 31)
        first = inspection["path_checkpoints"][block] + sum(flags & 0x7fffffff for _, flags in records[:-1])
        if "road_legs" not in overview or count < 2:
            raise ValueError("좌표를 읽을 수 있는 CAD 직선이나 폴리선을 선택하세요.")
        flag_start = first // 8
        flags = _decoded_slice(overview["road_legs"], flag_start, (first + count + 7)//8 - flag_start)
        straight = all(flags[i//8 - flag_start] & (1 << (i%8)) for i in range(first, first+count-1))
        if closed or not straight:
            raise ValueError("수위선은 열린 직선 또는 직선 구간으로 이어진 폴리선이어야 합니다.")
        xy = _decoded_slice(overview["xy"], first*_XY.size, count*_XY.size)
        return _profile(list(_XY.iter_unpack(xy)))
    entity = inspection["geometry"][path_id]
    points = entity["points"]
    if entity.get("closed") or list(entity.get("road_legs", ())) != list(range(len(points)-1)):
        raise ValueError("수위선은 열린 직선 또는 직선 구간으로 이어진 폴리선이어야 합니다.")
    return _profile(points)


def initial_water_profile(mode, *, scale, x_range, reference=None, depth_m=None,
                          elevation_m=None, datum_el_m=None, path=None):
    """Define initial head in model metres. x_range, reference and path use CAD units."""
    scale = _number(scale)
    raw_left, raw_right = _point(x_range)
    left, right = _number(raw_left*scale), _number(raw_right*scale)
    if scale <= 0 or left >= right:
        raise ValueError("실제 도면 단위와 해석 영역의 좌우 X 범위를 확인하세요.")
    if mode == "cad":
        raw = _profile(path)
        source = _profile([[x*scale, y*scale] for x, y in raw])
        # A CAD endpoint and the coincident model boundary can be serialized a few
        # floating-point units apart. Never extend across a physical gap.
        width = min(right-left, source[-1][0]-source[0][0])
        for p, boundary, gap in ((source[0], left, source[0][0]-left),
                                 (source[-1], right, right-source[-1][0])):
            epsilon = min(width * 1e-10, 32 * math.ulp(max(abs(p[0]), abs(boundary), width)))
            if 0 < gap <= epsilon:
                p[0] = boundary
        start, end = max(left, source[0][0]), min(right, source[-1][0])
        if start >= end:
            raise ValueError("수위선과 해석 영역이 겹치는 X 구간이 없습니다.")
        points = [[start, _head(source, start)],
                  *(p for p in source if start < p[0] < end),
                  [end, _head(source, end)]]
    elif mode in ("depth", "elevation"):
        if mode == "depth":
            x, y = _point(reference)
            depth = _number(depth_m)
            if not raw_left <= x <= raw_right or depth < 0:
                raise ValueError("해석 범위 안의 기준점과 0 이상의 지하수 깊이(m)가 필요합니다.")
            level = _number(y*scale - depth)
        else:
            level = _number(_number(elevation_m) - _number(datum_el_m))
        points = [[left, level], [right, level]]
    else:
        raise ValueError("지하수위 입력 방식을 확인하세요.")
    left_head = _head(points, left)
    right_head = _head(points, right)
    return {"mode": mode, "points_m": points, "left_head_m": left_head, "right_head_m": right_head,
            "complete": left_head is not None and right_head is not None}


def pumping_condition(profile, *, x_m, target_head_m, start_stage):
    """A prescribed local target and activation stage, separate from calculated drawdown."""
    x, target = _number(x_m), _number(target_head_m)
    if not isinstance(start_stage, str) or not start_stage.strip():
        raise ValueError("양수를 시작할 시공단계를 입력하세요.")
    initial = _head(_profile(profile["points_m"]), x)
    if initial is None:
        raise ValueError("양수 위치는 초기 수위선이 정의된 X 범위 안에 있어야 합니다.")
    if target > initial:
        raise ValueError("양수 목표수두는 해당 위치의 초기수두 이하여야 합니다.")
    return {"x_m": x, "target_head_m": target, "start_stage": start_stage.strip(),
            "initial_head_m": initial, "target_drawdown_m": _number(initial-target)}


def read_stage_profiles(data: bytes):
    """Read stage,x_m,y_m phreatic-line vertices in the supplied order and model datum."""
    if not isinstance(data, bytes) or not 0 < len(data) <= 8 * 1024 * 1024:
        raise ValueError("해석 수위선 CSV는 8 MiB 이하의 파일을 선택하세요.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp949")
        except UnicodeDecodeError as exc:
            raise ValueError("CSV 문자 인코딩은 UTF-8 또는 CP949를 사용하세요.") from exc
    profiles = {}
    count = 0
    rows = csv.reader(StringIO(text, newline=""), strict=True)
    try:
        if next(rows, None) != ["stage", "x_m", "y_m"]:
            raise ValueError("CSV 첫 행은 stage,x_m,y_m 이어야 합니다.")
        for row in rows:
            if not row:
                continue
            if len(row) != 3 or not row[0].strip() or not row[1].strip() or not row[2].strip():
                raise ValueError(f"CSV {rows.line_num}행에 단계 이름과 X·Y 좌표가 필요합니다.")
            stage = row[0].strip()
            if len(stage) > 256 or any(ord(c) < 32 for c in stage):
                raise ValueError(f"CSV {rows.line_num}행의 단계 이름을 확인하세요.")
            try:
                point = _point(row[1:])
            except ValueError as exc:
                raise ValueError(f"CSV {rows.line_num}행의 좌표는 유한한 숫자(m)여야 합니다.") from exc
            profiles.setdefault(stage, []).append(point)
            count += 1
            if count > 100_000 or len(profiles) > 256:
                raise ValueError("CSV에는 최대 256개 시공단계와 총 100,000개 꼭짓점을 입력할 수 있습니다.")
    except csv.Error as exc:
        raise ValueError(f"CSV {rows.line_num}행의 쉼표나 따옴표 구분을 확인하세요.") from exc
    if not profiles:
        raise ValueError("CSV에 시공단계별 해석 수위선 좌표가 없습니다.")
    for stage, points in profiles.items():
        try:
            profiles[stage] = _profile(points)
        except ValueError as exc:
            raise ValueError(f"{stage} 단계의 형상을 확인하세요. {exc}") from exc
    return profiles


def compare_water_profiles(reference_points_m, stages, observation_x_m=None):
    """Compare supplied GTS phreatic profiles at common X. A positive difference is a fall."""
    initial = _profile(reference_points_m)
    if not isinstance(stages, dict) or not stages:
        raise ValueError("시공단계 이름과 해당 단계의 해석 수위선이 필요합니다.")
    observation_x = None if observation_x_m is None else _number(observation_x_m)
    output = []
    for stage, vertices in stages.items():
        if not isinstance(stage, str) or not stage.strip():
            raise ValueError("수위선 결과의 시공단계 이름을 확인하세요.")
        solved = _profile(vertices)
        left = max(initial[0][0], solved[0][0])
        right = min(initial[-1][0], solved[-1][0])
        if left >= right:
            raise ValueError(f"{stage} 단계의 해석 수위선과 초기 수위선이 겹치는 X 구간이 없습니다.")
        # On each interval between breakpoints both heads and their difference are linear.
        xs = {p[0] for profile in (initial, solved) for p in profile if left <= p[0] <= right}
        if observation_x is not None and left <= observation_x <= right:
            xs.add(observation_x)
        points = []
        observation = None
        for x in sorted(xs):
            h0, ht = _head(initial, x), _head(solved, x)
            row = {"x_m": x, "initial_head_m": h0, "result_head_m": ht, "drawdown_m": _number(h0-ht)}
            points.append(row)
            if observation_x == x:
                observation = row
        peak = max(points, key=lambda row: row["drawdown_m"])
        output.append({"stage": stage, "points": points, "max_drawdown_m": peak["drawdown_m"],
                       "x_at_max_drawdown_m": peak["x_m"], "min_drawdown_m": min(p["drawdown_m"] for p in points),
                       "observation": observation})
    return output
