"""Area-weighted equivalent E and c for a pipe-grouted reinforcement zone."""

from decimal import Decimal, ROUND_HALF_UP
import math


def pipe_parameters(size, rows):
    """Preset inputs for the two pipe sizes and two installation spacings in the design sheet."""
    if size not in ("small", "large") or rows not in (2, 3):
        raise ValueError("강관은 소구경 또는 대구경, 보강열은 2열 또는 3열을 선택하세요.")
    diameter, thickness = (60.5, 4.0) if size == "small" else (114.3, 5.6)
    return {"diameter_mm": diameter, "thickness_mm": thickness, "length_m": 12.0, "angle_deg": 10.0,
            "transverse_spacing_m": 0.5, "longitudinal_spacing_m": 12.0 / rows,
            "steel_modulus_mpa": 210000.0, "steel_cohesion_kpa": 80000.0,
            "bulb_modulus_mpa": 2000.0, "bulb_cohesion_kpa": 300.0, "bulb_diameter_ratio": 2.0}


def _number(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name}에 유한한 수를 입력하세요.")
    try:
        value = float(value)
    except OverflowError:
        raise ValueError(f"{name}의 수치 범위를 확인하세요.") from None
    if not math.isfinite(value):
        raise ValueError(f"{name}에 유한한 수를 입력하세요.")
    return value


def _excel_round(value, place):
    """Excel ROUND for non-negative inputs, including midpoint ties."""
    if not math.isfinite(value):
        raise ValueError("강관 계산의 단위와 수치 범위를 확인하세요.")
    # Excel ROUND treats values within its 15 significant decimal digits as equal.
    units = Decimal(format(value, ".15g")) / place
    return int(units.to_integral_value(rounding=ROUND_HALF_UP)) * place


def reinforcement_properties(young_modulus_mpa, cohesion_kpa, parameters):
    """Combine one original soil with pipes and grout; results apply only in the treated zone.

    Diameters and thickness are in mm. Lengths and spacings are in m. E and c use
    MPa and kPa respectively. Modulus and cohesion factors use the rounded
    values, as in the sheet. The cohesion factor is undefined for a cohesionless soil.
    """
    if not isinstance(parameters, dict):
        raise ValueError("강관과 구근의 보강 제원을 입력하세요.")
    reference = pipe_parameters("small", 2)
    p = {name: _number(parameters.get(name), name) for name in reference}
    modulus = _number(young_modulus_mpa, "원지반 변형계수")
    cohesion = _number(cohesion_kpa, "원지반 점착력")
    if min(modulus, p["steel_modulus_mpa"], p["bulb_modulus_mpa"]) <= 0:
        raise ValueError("원지반·강관·구근의 변형계수는 양수여야 합니다.")
    if min(cohesion, p["steel_cohesion_kpa"], p["bulb_cohesion_kpa"]) < 0:
        raise ValueError("원지반·강관·구근의 점착력은 0 이상이어야 합니다.")
    diameter, thickness = p["diameter_mm"], p["thickness_mm"]
    if not 0 < 2 * thickness < diameter or p["bulb_diameter_ratio"] < 1:
        raise ValueError("강관의 내경은 양수이고 구근의 형성직경은 강관 외경 이상이어야 합니다.")
    if (min(p["length_m"], p["transverse_spacing_m"], p["longitudinal_spacing_m"]) <= 0
            or not 0 < p["angle_deg"] <= 90):
        raise ValueError("강관 길이·간격은 양수로, 설치각도는 0° 초과 90° 이하로 입력하세요.")

    rows = _excel_round(p["length_m"] / p["longitudinal_spacing_m"], 1)
    if rows < 1:
        raise ValueError("강관 길이와 종간격으로 계산한 보강열 수가 1 미만입니다.")
    bulb_diameter = diameter * p["bulb_diameter_ratio"]
    # The whole bulb includes grout inside the hollow steel pipe and outside the steel ring.
    total_area = math.pi / 4 * bulb_diameter * bulb_diameter / 1e6
    steel_area = math.pi * thickness * (diameter - thickness) / 1e6
    grout_area = total_area - steel_area
    treated_area = p["transverse_spacing_m"] * p["length_m"] * math.sin(math.radians(p["angle_deg"]))
    bulbs_area = rows * total_area
    soil_area = treated_area - bulbs_area
    if not (0 < steel_area <= total_area and 0 < treated_area < math.inf and soil_area >= 0):
        raise ValueError("강관·구근 면적과 보강영역의 면적 또는 입력 단위를 확인하세요.")

    composite_e = (steel_area * p["steel_modulus_mpa"] + grout_area * p["bulb_modulus_mpa"]) / total_area
    composite_c = (steel_area * p["steel_cohesion_kpa"] + grout_area * p["bulb_cohesion_kpa"]) / total_area
    effective_e = _excel_round((bulbs_area * composite_e + soil_area * modulus) / treated_area, 10)
    effective_c = _excel_round((bulbs_area * composite_c + soil_area * cohesion) / treated_area, 10)
    return {"rows": rows, "bulb_diameter_mm": bulb_diameter, "bulb_area_m2": total_area, "steel_area_m2": steel_area,
            "grout_area_m2": grout_area, "pipe_grout_modulus_mpa": composite_e, "pipe_grout_cohesion_kpa": composite_c,
            "zone_area_m2": treated_area, "combined_bulb_area_m2": bulbs_area, "soil_area_m2": soil_area,
            "young_modulus_mpa": effective_e, "cohesion_kpa": effective_c,
            "modulus_factor": effective_e / modulus, "cohesion_factor": effective_c / cohesion if cohesion else None}
