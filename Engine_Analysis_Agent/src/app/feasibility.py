"""Deterministic feasibility checks against published design ranges.

These are RULE CHECKS, not analysis: each compares a proposed value
against a cited range and reports whether it falls inside. They produce
structured flags for an agent (and a human) to weigh -- they do not
approve or reject a design.
"""

from typing import List, Optional

from .reference_data import (
    ALLOWABLE_WHEEL_SPEED,
    COMPRESSOR_DESIGN_RANGES,
    MATERIAL_DATA_CAVEAT,
    MATERIALS,
)


def _check_range(value: float, lo: float, hi: float, label: str, source: str) -> dict:
    """Compare one value against one cited range."""
    if lo <= value <= hi:
        status = "within_range"
        message = f"{label} = {value:g} is within the design range {lo:g}-{hi:g}."
    elif value < lo:
        status = "below_range"
        message = (
            f"{label} = {value:g} is BELOW the typical design range {lo:g}-{hi:g}. "
            f"This is not necessarily infeasible, but is outside common practice."
        )
    else:
        status = "above_range"
        message = (
            f"{label} = {value:g} is ABOVE the typical design range {lo:g}-{hi:g}. "
            f"This warrants review -- it may require unusual materials, "
            f"construction, or accepted life reduction."
        )
    return {
        "parameter": label,
        "value": value,
        "range_low": lo,
        "range_high": hi,
        "status": status,
        "message": message,
        "source": source,
    }


def check_compressor_design(
    fan_pressure_ratio: Optional[float] = None,
    fan_stages: Optional[int] = None,
    fan_tip_speed_ft_per_sec: Optional[float] = None,
    hpc_hub_tip_ratio_inlet: Optional[float] = None,
    hpc_hub_tip_ratio_exit: Optional[float] = None,
    hpc_rim_speed_ft_per_sec: Optional[float] = None,
    hpc_flow_coefficient: Optional[float] = None,
    hpc_stage_loading: Optional[float] = None,
    diffusion_factor: Optional[float] = None,
) -> List[dict]:
    """Check compressor design parameters against Table 9-6.

    Every argument is optional -- only supplied values are checked, so
    the caller can check whatever subset they actually have.
    """
    src = COMPRESSOR_DESIGN_RANGES["source"]
    fan = COMPRESSOR_DESIGN_RANGES["fan_or_lpc"]
    hpc = COMPRESSOR_DESIGN_RANGES["hpc"]
    findings: List[dict] = []

    if fan_pressure_ratio is not None:
        if fan_stages is None:
            # Report which stage count the value would be consistent with,
            # rather than assuming one.
            consistent = [
                n
                for n, key in ((1, "pressure_ratio_1_stage"),
                               (2, "pressure_ratio_2_stage"),
                               (3, "pressure_ratio_3_stage"))
                if fan[key][0] <= fan_pressure_ratio <= fan[key][1]
            ]
            findings.append({
                "parameter": "fan pressure ratio (stage count not given)",
                "value": fan_pressure_ratio,
                "range_low": None,
                "range_high": None,
                "status": "informational",
                "message": (
                    f"Fan pressure ratio {fan_pressure_ratio:g} is consistent with a "
                    f"{'/'.join(map(str, consistent))}-stage fan."
                    if consistent
                    else f"Fan pressure ratio {fan_pressure_ratio:g} falls outside the "
                         f"1-3 stage ranges in Table 9-6 (1.5-4.5 overall). More stages "
                         f"than tabulated would be required."
                ),
                "source": src,
            })
        else:
            key = {1: "pressure_ratio_1_stage",
                   2: "pressure_ratio_2_stage",
                   3: "pressure_ratio_3_stage"}.get(fan_stages)
            if key:
                lo, hi = fan[key]
                findings.append(_check_range(
                    fan_pressure_ratio, lo, hi,
                    f"fan pressure ratio ({fan_stages}-stage)", src))
            else:
                findings.append({
                    "parameter": "fan pressure ratio",
                    "value": fan_pressure_ratio,
                    "range_low": None, "range_high": None,
                    "status": "above_range",
                    "message": f"A {fan_stages}-stage fan is beyond Table 9-6 (1-3 stages, fan "
                               f"pressure ratio up to 4.5); fighter fans are usually 2-3 stages. "
                               f"Review fan pressure ratio {fan_pressure_ratio:g}.",
                    "source": src,
                })

    if fan_tip_speed_ft_per_sec is not None:
        lo, hi = fan["tip_speed_ft_per_sec"]
        findings.append(_check_range(
            fan_tip_speed_ft_per_sec, lo, hi, "fan tip speed (ft/sec)", src))

    if hpc_hub_tip_ratio_inlet is not None:
        lo, hi = hpc["hub_tip_ratio_inlet"]
        findings.append(_check_range(
            hpc_hub_tip_ratio_inlet, lo, hi, "HPC hub/tip ratio at inlet", src))

    if hpc_hub_tip_ratio_exit is not None:
        lo, hi = hpc["hub_tip_ratio_exit"]
        findings.append(_check_range(
            hpc_hub_tip_ratio_exit, lo, hi, "HPC hub/tip ratio at exit", src))

    if hpc_rim_speed_ft_per_sec is not None:
        lo, hi = hpc["max_rim_speed_exit_ft_per_sec"]
        findings.append(_check_range(
            hpc_rim_speed_ft_per_sec, lo, hi, "HPC exit rim speed (ft/sec)", src))

    if hpc_flow_coefficient is not None:
        lo, hi = hpc["flow_coefficient"]
        findings.append(_check_range(
            hpc_flow_coefficient, lo, hi, "HPC flow coefficient", src))

    if hpc_stage_loading is not None:
        lo, hi = hpc["stage_loading_coefficient"]
        findings.append(_check_range(
            hpc_stage_loading, lo, hi, "HPC stage loading coefficient", src))

    if diffusion_factor is not None:
        lo, hi = hpc["diffusion_factor"]
        findings.append(_check_range(
            diffusion_factor, lo, hi, "diffusion factor", src))

    return findings


def check_material_temperature(
    metal_temperature_R: float,
    component: str = "turbine",
) -> dict:
    """Check a component metal temperature against material limits.

    CRITICAL CAVEAT: real turbine inlet temperatures routinely exceed
    bare material limits because blades are COOLED. This conceptual model
    does not include turbine cooling (no bleed/cooling-air fractions), so
    exceeding a limit here means "cooling would be required", NOT
    "infeasible". The tool says so explicitly rather than implying a
    design is impossible.
    """
    temp_F = metal_temperature_R - 459.67

    viable = [
        (num, m) for num, m in MATERIALS.items()
        if temp_F <= m["approx_temp_limit_F"]
    ]

    if viable:
        best = min(viable, key=lambda x: x[1]["density_slug_per_ft3"])
        num, mat = best
        assessment = (
            f"At {temp_F:.0f} F ({metal_temperature_R:.0f} R), the lightest "
            f"viable material from Table J-3 is #{num} ({mat['name']}, "
            f"{mat['density_slug_per_ft3']} slug/ft3, approx limit "
            f"{mat['approx_temp_limit_F']} F). {mat['typical_use']}"
        )
        status = "material_available"
    else:
        hottest = max(MATERIALS.items(), key=lambda x: x[1]["approx_temp_limit_F"])
        num, mat = hottest
        assessment = (
            f"At {temp_F:.0f} F ({metal_temperature_R:.0f} R), NO uncooled material "
            f"in Table J-3 is viable -- the highest-temperature entry is #{num} "
            f"({mat['name']}) at approx {mat['approx_temp_limit_F']} F. "
            f"This does NOT mean the design is infeasible: real engines run turbine "
            f"inlet temperatures well above bare material limits using blade cooling. "
            f"It means COOLING IS REQUIRED, and this conceptual model does not "
            f"account for cooling air or its performance penalty."
        )
        status = "cooling_required"

    return {
        "component": component,
        "temperature_R": metal_temperature_R,
        "temperature_F": temp_F,
        "status": status,
        "assessment": assessment,
        "caveat": MATERIAL_DATA_CAVEAT,
        "temp_limits_note": (
            "Material temperature limits are approximate values read from the "
            "endpoints of Fig. J-7 (strength at 1% creep, 1000 hr), except the "
            "900 F titanium figure which is stated explicitly in the text."
        ),
    }


def check_wheel_speed(
    wheel_speed_ft_per_sec: float,
    component: str = "turbine",
) -> dict:
    """Check rotor wheel speed against Appendix J Example J-3 values.

    Note these limits are the book's OWN illustrative values for
    'typical' materials, not universal limits -- a different material
    choice moves them.
    """
    key = "turbine" if component.lower().startswith("turb") else "compressor"
    ref = ALLOWABLE_WHEEL_SPEED[key]
    limit = ref["allowable_wheel_speed_ft_per_sec"]

    if wheel_speed_ft_per_sec <= limit:
        status = "within_limit"
        message = (
            f"{component} wheel speed {wheel_speed_ft_per_sec:g} ft/sec is within the "
            f"illustrative allowable of {limit:g} ft/sec."
        )
    else:
        status = "exceeds_limit"
        message = (
            f"{component} wheel speed {wheel_speed_ft_per_sec:g} ft/sec EXCEEDS the "
            f"illustrative allowable of {limit:g} ft/sec. A higher-strength or "
            f"lower-density material, or a lower rotational speed, would be needed."
        )

    return {
        "component": component,
        "wheel_speed_ft_per_sec": wheel_speed_ft_per_sec,
        "allowable_ft_per_sec": limit,
        "status": status,
        "message": message,
        "basis": (
            f"Based on sigma = {ref['sigma_ksi']} ksi, rho = "
            f"{ref['density_slug_per_ft3']} slug/ft3 (Example J-3). "
            f"A different material choice changes this limit."
        ),
        "design_insight": ALLOWABLE_WHEEL_SPEED["design_insight"],
        "source": ALLOWABLE_WHEEL_SPEED["source"],
    }
