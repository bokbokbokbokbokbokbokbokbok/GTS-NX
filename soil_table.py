"""Read the design-property table copied from a soil investigation or design report."""
import math
import re
import unicodedata

from soil_materials import material_issues


_FIELDS = ("unit_weight_kn_m3", "cohesion_kpa", "friction_angle_deg", "young_modulus_mpa",
           "poisson_ratio", "kx_m_s")
_HEADINGS = (
    (r"습윤단위중량|단위체적중량|단위중량|γ[ₜt]?", ("kn/m3", "kn/m^3")),
    (r"점착력|점착강도|c", ("kpa", "kn/m2", "kn/m^2")),
    (r"내부마찰각|마찰각|[φϕ]", ("°", "도", "deg")),
    (r"변형계수|탄성계수|e", ("mpa", "mn/m2", "mn/m^2", "n/mm2", "n/mm^2")),
    (r"포아송비|포아손비|포아슨비|포와송비|프와송비|[νμ]", ("-", "무차원")),
    (r"투수계수|k", ("cm/sec", "cm/s", "m/sec", "m/s")),
)
_NAME = re.compile(r"구분|분류|지층(?:명|구분)?|지반(?:명|구분|분류)?|대분류|중분류|소분류|"
                   r"종류|세분류|세부구분|암종|암반(?:등급|분류)|풍화도|토질명|토층명|n값|등급")
_GROUP = {"강도정수", "변형정수", "수리정수", "역학정수", "역학적특성", "수리적특성",
          "물성값", "지반물성", "설계정수", "지반정수", "설계지반정수"}
_TITLE = re.compile(r"설계지반정수|지반설계정수|지반정수|설계정수|지반물성|토질정수|물성치")
_SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
_DECIMAL = r"[+-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]*)?|\.[0-9]+)"
_NUMBER = re.compile(rf"({_DECIMAL})(?:\s*[eE]\s*([+-]?[0-9]+)|\s*[×xX*·]\s*10\s*\^?\s*([+-]?[0-9]+))?")
_STANDALONE_POWER = re.compile(r"10\s*\^\s*([+-]?[0-9]+)")


def _flat(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split()).replace("−", "-")


def _number(text):
    text = re.sub(r"[⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹]+", lambda m: "^" + m[0].translate(_SUPER), text)
    text = unicodedata.normalize("NFKC", text).strip().replace("−", "-")
    text = re.sub(r"\^\s*\{\s*([+-]?\d+)\s*\}", r"^\1", text)
    power = _STANDALONE_POWER.fullmatch(text)
    match = _NUMBER.fullmatch(text)
    if power:
        value = float("1e" + power[1])
    elif match:
        value = float(match[1].replace(",", "") + "e" + (match[2] or match[3] or "0"))
    else:
        raise ValueError
    if not math.isfinite(value):
        raise ValueError
    return value


def _header_cell(cell):
    """Recognize a property and retain its unit for independent validation."""
    text = _flat(cell)
    if _unit_only(text):
        return None
    for index, (aliases, _) in enumerate(_HEADINGS):
        first = re.match(aliases, text)
        if not first:
            continue
        if first[0] in {"c", "e", "k"} and re.match(r"[a-z]", text[first.end():]):
            continue
        rest = text[first.end():].strip("()[]:")
        # Labels frequently contain both a Korean name and its physical symbol.
        symbol = ("γ", "c", "φ", "e", "ν", "k")[index]
        if first[0] != symbol and rest.startswith(symbol):
            rest = rest[len(symbol):].strip("()[]:")
        return index, rest
    return None


def _unit_only(cell):
    unit = _flat(cell).strip("()[]")
    return not unit or any(unit in allowed for _, allowed in _HEADINGS)


def _is_heading(row):
    cells = [cell for cell in row if cell]
    # A category can itself be "암반등급", "구분", or English text starting with
    # a property symbol. Actual data in the value columns takes precedence.
    if any(re.match(r"^[+−-]?(?:\d|\.\d)", cell) for cell in row[-6:]):
        return False
    return bool(cells) and (
        any(_NAME.fullmatch(_flat(cell)) for cell in cells)
        or any(_header_cell(cell) for cell in cells)
        or all(_unit_only(cell) or _flat(cell) in _GROUP for cell in cells)
    )


def _columns(rows, width, fallback_unit):
    if not 7 <= width <= 9:
        raise ValueError("분류명 1~3열과 지반정수 6열이 필요합니다.")
    n_names = width - 6
    if not rows:
        return n_names, list(range(6)), fallback_unit
    indices = []
    for col in range(width):
        cells = list(dict.fromkeys(row[col] for row in rows if col < len(row) and row[col]))
        if col < n_names:
            if any(_header_cell(c) or (_flat(c) not in _GROUP and not _NAME.fullmatch(_flat(c))) for c in cells):
                raise ValueError(f"{col + 1}열의 분류명 머리글을 확인하세요.")
            continue
        found, units = set(), set()
        for cell in cells:
            if _flat(cell) in _GROUP:
                continue
            field = _header_cell(cell)
            if field:
                found.add(field[0])
                unit = field[1]
            else:
                unit = _flat(cell).strip("()[]")
            if unit:
                units.add(unit)
        if len(found) != 1:
            raise ValueError(f"{col + 1}열의 지반정수 머리글을 확인하세요.")
        index, = found
        if not units.issubset(_HEADINGS[index][1]):
            raise ValueError(f"{col + 1}열의 단위를 확인하세요: {', '.join(sorted(units))}")
        if index == 5 and units:
            metric = {unit.split("/")[0] + "/s" for unit in units}
            if len(metric) != 1:
                raise ValueError("투수계수 열의 단위가 서로 다릅니다.")
            fallback_unit, = metric
        indices.append(index)
    if len(set(indices)) != len(_FIELDS):
        raise ValueError("중복되거나 누락된 지반정수 열이 있습니다.")
    return n_names, indices, fallback_unit


def _name(cell):
    # Preserve ordinary words while joining spaced CAD/report syllables.
    words = unicodedata.normalize("NFC", cell).split()
    if words and all(re.fullmatch("[가-힣]", word) for word in words):
        return "".join(words)
    return " ".join(words)


def parse_soil_table(rows, *, permeability_unit="cm/s"):
    """Import all rows or raise ValueError. Headerless order is γ, c, φ, E, ν, k.

    Header units override the caller's headerless/unitless k setting. A scalar
    permeability value applies in both directions. Saturated weight has no
    column in this format and must be supplied independently if needed.
    """
    return _parse_with_source_rows(rows, permeability_unit)[0]


def parse_soil_tsv(rows, *, permeability_unit="cm/s"):
    """Split only explicitly titled columns after the six standard properties."""
    for row in rows:
        found = []
        for col, cell in enumerate(row):
            field = _header_cell(cell)
            if field:
                found.append((col, field[0]))
            if len(found) == 6:
                break
        if len(found) != 6 or len({field for _, field in found}) != 6:
            continue
        start = found[-1][0] + 1
        if not any(row[start:]):
            break
        if any(any(r[len(row):]) for r in rows):
            raise ValueError("추가 열에 열 이름을 입력하세요.")
        materials, source = _parse_with_source_rows([r[:start] for r in rows], permeability_unit)
        return materials, [{"name": name, "values": [rows[i][j] if j < len(rows[i]) else "" for i in source]}
                           for j, name in enumerate(row[start:], start=start)]
    return parse_soil_table(rows, permeability_unit=permeability_unit), []


def _parse_with_source_rows(rows, permeability_unit):
    default_unit = _flat(permeability_unit).replace("/sec", "/s") if isinstance(permeability_unit, str) else ""
    if default_unit not in ("m/s", "cm/s"):
        raise ValueError("투수계수 단위는 cm/s 또는 m/s로 선택하세요.")
    if not isinstance(rows, (list, tuple)) or not 1 <= len(rows) <= 250:
        raise ValueError("머리글을 포함해 1~250행의 표를 입력하세요.")
    cleaned = []
    for i, row in enumerate(rows, 1):
        if (not isinstance(row, (list, tuple)) or len(row) > 15
                or any(not isinstance(c, str) or len(c) > 256 for c in row)):
            raise ValueError(f"{i}행의 셀 형식이나 길이를 확인하세요.")
        cells = [c.strip() for c in row]
        if any(cells):
            cleaned.append((i, cells))
    width = max((max(j + 1 for j, c in enumerate(row) if c) for _, row in cleaned), default=0)
    headers, hierarchy, names, materials, source = [], [], set(), [], []
    columns = None
    for position, (line, row) in enumerate(cleaned):
        distinct = {_flat(c) for c in row if c}
        if len(distinct) == 1 and not materials and not headers:
            title = next(iter(distinct))
            if _TITLE.search(title) or (position == 0 and not _is_heading(row)
                                        and len(cleaned) > 1 and _is_heading(cleaned[1][1])):
                continue
        if _is_heading(row):
            headers.append(row)
            continue
        if headers or columns is None:
            columns = _columns(headers, width, default_unit)
            headers = []
        count, indices, unit = columns
        cells = (row + [""] * width)[:width]
        if not hierarchy:
            hierarchy = [""] * count
        for col in range(count):
            value = _name(cells[col])
            if value and value != hierarchy[col]:
                hierarchy[col:] = [value] + [""] * (count - col - 1)
        parts = [part for k, part in enumerate(hierarchy) if part and (k == 0 or part != hierarchy[k - 1])]
        name = " ".join(parts)
        if not name or not any(cells[:count]) or _flat(name) in names:
            raise ValueError(f"{line}행의 지층명이 없거나 중복됩니다. 병합된 분류명을 확인하세요.")
        material = {"name": name}
        for j, index in enumerate(indices, start=count):
            try:
                material[_FIELDS[index]] = _number(cells[j])
            except (ValueError, OverflowError):
                raise ValueError(f"{line}행 {j+1}열의 수치 ‘{cells[j]}’를 확인하세요.") from None
        material["kx_m_s"] *= 0.01 if unit == "cm/s" else 1.0
        material["ky_m_s"] = material["kx_m_s"]
        issues = material_issues([{"id": "row", **material}], coupled=False)
        if issues:
            raise ValueError(f"{line}행 · {issues[0]}")
        names.add(_flat(name))
        materials.append(material)
        source.append(line - 1)
    if not materials or headers:
        raise ValueError("입력할 지층과 수치가 있는 데이터 행을 확인하세요.")
    return materials, source
