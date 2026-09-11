"""Bundled reference data for feasibility checks.

Every value here is transcribed from a named, cited source. Nothing is
estimated or invented. Where a value was read off a chart rather than a
table, that is flagged explicitly in the entry itself.

Sources:
  [9-6] Mattingly, "Elements of Gas Turbine Propulsion", Table 9-6,
        "Range of axial-flow compressor design parameters"
  [J-3] Mattingly, Appendix J, Table J-3, "Material types"
  [J-4] Mattingly, Appendix J, Sec. J-4 text and Examples J-1 to J-3
"""

# ---------------------------------------------------------------------
# Table 9-6: Range of axial-flow compressor design parameters
# Exact tabulated values, no interpretation.
# ---------------------------------------------------------------------

COMPRESSOR_DESIGN_RANGES = {
    "source": "Mattingly, Elements of Gas Turbine Propulsion, Table 9-6",
    "fan_or_lpc": {
        "pressure_ratio_1_stage": (1.5, 2.0),
        "pressure_ratio_2_stage": (2.0, 3.5),
        "pressure_ratio_3_stage": (3.5, 4.5),
        "inlet_corrected_mass_flow_lbm_per_sec_ft2": (40.0, 42.0),
        "tip_speed_ft_per_sec": (1400.0, 1500.0),
        "diffusion_factor": (0.50, 0.55),
    },
    "hpc": {
        "inlet_corrected_mass_flow_lbm_per_sec_ft2": (36.0, 38.0),
        "hub_tip_ratio_inlet": (0.60, 0.75),
        "hub_tip_ratio_exit": (0.90, 0.92),
        "max_rim_speed_exit_ft_per_sec": (1300.0, 1500.0),
        "flow_coefficient": (0.45, 0.55),
        "stage_loading_coefficient": (0.30, 0.35),
        "diffusion_factor": (0.50, 0.55),
    },
}


# ---------------------------------------------------------------------
# Table J-3: Material types (exact tabulated densities)
#
# Temperature limits are NOT from Table J-3 -- they are read from the
# ENDPOINTS of the curves in Fig. J-7/J-8 (strength at 1% creep for
# 1000 hr) and are therefore APPROXIMATE. They are labelled as such and
# should be treated as order-of-magnitude guidance only.
#
# The 900 F titanium figure is the one exception: it is stated
# explicitly in the Sec. J-4 text, not read off a chart.
# ---------------------------------------------------------------------

MATERIALS = {
    1: {
        "name": "Aluminium alloy",
        "density_slug_per_ft3": 5.3,
        "density_kg_per_m3": 2716,
        "approx_temp_limit_F": 600,
        "temp_limit_basis": "chart endpoint, Fig. J-7 (approximate)",
        "typical_use": "Not used for critical rotating parts: poor fatigue "
                       "characteristics (run-out stress ~12 ksi at room temp).",
    },
    2: {
        "name": "Titanium alloy",
        "density_slug_per_ft3": 9.1,
        "density_kg_per_m3": 4663,
        "approx_temp_limit_F": 900,
        "temp_limit_basis": "stated explicitly in Appendix J, Sec. J-4 text: "
                            "'strength/weight ratio is severely reduced above 900 F'",
        "typical_use": "Fan and low-pressure compressor blades and disks. "
                       "Run-out stress ~140 ksi at room temperature.",
    },
    3: {
        "name": "Wrought nickel alloy",
        "density_slug_per_ft3": 16.0,
        "density_kg_per_m3": 8200,
        "approx_temp_limit_F": 1800,
        "temp_limit_basis": "chart endpoint, Fig. J-7 (approximate)",
        "typical_use": "High-pressure compressor critical components.",
    },
    4: {
        "name": "High-strength nickel alloy",
        "density_slug_per_ft3": 17.0,
        "density_kg_per_m3": 8710,
        "approx_temp_limit_F": 1850,
        "temp_limit_basis": "chart endpoint, Fig. J-7 (approximate)",
        "typical_use": "Turbine blades and disks.",
    },
    5: {
        "name": "Single-crystal superalloy",
        "density_slug_per_ft3": 17.0,
        "density_kg_per_m3": 8710,
        "approx_temp_limit_F": 2000,
        "temp_limit_basis": "chart endpoint, Fig. J-7 (approximate)",
        "typical_use": "Highest-temperature turbine blades.",
    },
}


# ---------------------------------------------------------------------
# Appendix J worked-example wheel speed limits (Example J-3)
# These are the book's own illustrative values for "typical" materials.
# ---------------------------------------------------------------------

ALLOWABLE_WHEEL_SPEED = {
    "source": "Mattingly, Appendix J, Example J-3, via Eq. (J-12)",
    "compressor": {
        "sigma_ksi": 30.0,
        "density_slug_per_ft3": 9.0,
        "allowable_wheel_speed_ft_per_sec": 1400.0,
    },
    "turbine": {
        "sigma_ksi": 20.0,
        "density_slug_per_ft3": 16.0,
        "allowable_wheel_speed_ft_per_sec": 850.0,
    },
    "design_insight": (
        "Allowable wheel speed is more likely to limit turbine design than "
        "compressor design. On the low-pressure spool (large annulus area), "
        "rotational speed is usually limited by blade centrifugal stress; on "
        "the high-pressure spool (small annulus area), by allowable wheel speed."
    ),
}


# Allowable working stress rule, stated explicitly in Sec. J-4:
# "A reasonable estimate of the allowable working stress is 30 to 50
#  percent of the value obtained from Fig. J-7 for 1000 hr."
ALLOWABLE_WORKING_STRESS_FRACTION = (0.30, 0.50)


# The book's own caveat on its material data -- worth surfacing to users.
MATERIAL_DATA_CAVEAT = (
    "Mattingly, Appendix J, Sec. J-4: 'The properties of many materials used "
    "for critical components in gas turbine engines are corporate secrets, and "
    "published data are limited.' The values here are illustrative guidance for "
    "conceptual design, not definitive material specifications."
)
