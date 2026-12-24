"""Design-level calculations built on the on-design cycle.

Everything a conceptual design needs beyond specific thrust and TSFC:
absolute station data, mass flows, flow areas, a flowpath with
dimensions, a weight estimate, requirement checks at each guarantee
point, and sensitivity to the main assumptions.

Every assumption carries its source. Values marked "rule of thumb" are
engineering conventions, not results from a cited table, and are meant to
be overridden when better data exists.
"""

import re
from dataclasses import replace
from math import ceil, exp, log, pi, sqrt

from .atmosphere import standard_atmosphere
from .on_design_cycle import CycleInputs, _mfp, _R_from_gamma_cp, run_on_design_cycle

# ---------------------------------------------------------------------
# Default assumptions: Mattingly, Elements of Gas Turbine Propulsion,
# Example 7-10 (the values the validated cycle module is tested with).
# ---------------------------------------------------------------------
DEFAULT_ASSUMPTIONS = {
    "gamma_c": 1.4, "cp_c": 0.240, "gamma_t": 1.3, "cp_t": 0.295,
    "gamma_AB": 1.3, "cp_AB": 0.295, "h_PR": 18400.0,
    "pi_d_max": 0.98, "pi_b": 0.96, "pi_AB": 0.94, "pi_M_max": 0.98, "pi_n": 0.98,
    "e_c": 0.90, "e_f": 0.89, "e_t": 0.91,
    "eta_b": 0.99, "eta_AB": 0.95, "eta_m": 0.99,
    "P0_over_P9": 1.0, "M6": 0.4,
    "bleed_fraction": 0.0, "cooling_fraction": 0.0, "power_extraction_hp": 0.0,
    # Same values as Engine_PyCycle_Agent (model.CAL): NASA's pyCycle mixed-flow
    # turbofan example. pyCycle's fourth loss, cooling work fraction = 1, is
    # what this model already assumes (cooling air mixes in ahead of the rotor).
    "bypass_duct_loss": 0.0107, "core_duct_loss": 0.0107, "nozzle_cfg": 0.9933,
}
ASSUMPTION_SOURCE = (
    "Mattingly, Elements of Gas Turbine Propulsion, Example 7-10 defaults; "
    "duct losses and nozzle thrust coefficient from NASA's pyCycle mixed-flow turbofan example; "
    "bleed, cooling and power extraction default to zero unless set."
)

# Sizing assumptions. Corrected-flow-per-area values are Table 9-6 mid-range;
# the rest are rules of thumb.
DEFAULT_SIZING = {
    "fan_corrected_flow_per_area": 41.0,  # lbm/s/ft2, Table 9-6 range 40-42
    "hpc_corrected_flow_per_area": 37.0,  # lbm/s/ft2, Table 9-6 range 36-38
    "fan_hub_tip": 0.35,  # rule of thumb for military fans
    "hpc_hub_tip_inlet": 0.65,  # Table 9-6 range 0.60-0.75
    "hpc_hub_tip_exit": 0.91,  # Table 9-6 range 0.90-0.92
    "hpc_tip_speed_ft_per_sec": 1300.0,  # Table 9-6 exit rim speed range 1300-1500
    "hpc_stage_loading": 0.325,  # Table 9-6 range 0.30-0.35
    "turbine_mean_speed_ft_per_sec": 1200.0,  # rule of thumb
    "turbine_stage_loading": 2.0,  # rule of thumb, delta-h / U^2
    "turbine_hub_tip": 0.80,  # rule of thumb
    "M3": 0.30, "M9_throat": 1.0,  # rule of thumb / choked throat
    "fan_aspect_ratio": 2.5, "hpc_aspect_ratio": 2.0, "turbine_aspect_ratio": 3.0,
    "stage_length_per_chord": 2.5,  # rotor + stator chords plus gaps, rule of thumb
    "combustor_length_per_diameter": 1.0,  # rule of thumb
    "mixer_length_per_diameter": 1.07,  # Nordqvist et al., ISABE-2017-22635, Table 14
    "afterburner_length_per_diameter": 2.0,  # rule of thumb
    "nozzle_length_per_diameter": 1.0,  # rule of thumb
    "cg_fraction_of_length": 0.45,  # rule of thumb, from fan face
}
SIZING_SOURCE = (
    "Corrected flow per area, hub/tip ratios, HPC tip speed and stage loading: "
    "Mattingly Table 9-6 mid-range. Fan stage count: Table 9-6 pressure ratio per "
    "stage. Mixer L/D: Nordqvist et al. ISABE-2017-22635 Table 14. Other lengths, "
    "turbine loading and CG position are rules of thumb (about +/-20%)."
)

_BTU = 778.16
_GC = 32.174

# Engineering realism limits. A design can meet every thrust and SFC target
# and still be unbuildable; these catch that. Off by default (None): the
# values are always reported, but only a limit a run sets is checked.
# TYPICAL_LIMITS are suggested values for current technology.
DEFAULT_LIMITS = {"Tt3_max_R": None, "Pt3_max_psia": None, "f_overall_max": None, "nozzle_area_ratio_max": None,
                  "EGT_max_R": None}
TYPICAL_LIMITS = {
    "Tt3_max_R": 1700.0,  # compressor exit temperature (disk and casing materials)
    "Pt3_max_psia": 600.0,  # compressor exit pressure (casing and disk loads)
    "f_overall_max": 0.067,  # stoichiometric fuel-air ratio for hydrocarbon fuel
    "nozzle_area_ratio_max": 3.0,  # exit-to-throat area ratio of a fighter C-D nozzle
}
LIMITS_SOURCE = (
    "Checked only when the run sets them. Typical values for current technology: compressor exit "
    "temperature about 1,600-1,800 R, compressor exit pressure casing limit, "
    "stoichiometric fuel-air ratio 0.067, nozzle exit/throat area ratio up to about 3. "
    "EGT is the low-pressure turbine exit total temperature (station 5); it has no typical "
    "value here because it is an engine rating, so set it only if the specification gives one. "
    "Fan tip speed is not checked because the cycle does not set shaft speed."
)

# Conceptual-design uncertainty in component assumptions: (low, high) offsets.
# Skewed low because conceptual estimates tend to be optimistic.
DEFAULT_UNCERTAINTY = {
    "e_c": (-0.02, 0.01), "e_f": (-0.02, 0.01), "e_t": (-0.02, 0.01),
    "eta_b": (-0.01, 0.0), "eta_AB": (-0.03, 0.01), "pi_b": (-0.02, 0.01),
    "pi_d_max": (-0.02, 0.0), "pi_n": (-0.02, 0.0),
}


def assumptions_with(overrides: dict | None) -> dict:
    a = dict(DEFAULT_ASSUMPTIONS)
    for k, v in (overrides or {}).items():
        if k not in a:
            raise ValueError(f"unknown assumption '{k}'. Valid: {sorted(a)}")
        a[k] = v
    return a


_SPACE_KEYS = {"pi_c": "pi_c", "pi_f": "pi_f", "Tt4_R": "Tt4", "Tt4": "Tt4"}


def design_space_violations(design: dict, space: dict | None) -> list[str]:
    """Bounds the user set for the design variables, e.g.
    {"pi_c": [10, 40], "pi_f": [1.8, 6.0], "Tt4_R": [2600, null]}. A null
    bound is open. Checked only when given."""
    out = []
    for key, var in _SPACE_KEYS.items():
        b = (space or {}).get(key)
        if not b or design.get(var) is None:
            continue
        lo, hi = (list(b) + [None, None])[:2]
        x = float(design[var])
        if (lo is not None and x < float(lo) - 1e-9) or (hi is not None and x > float(hi) + 1e-9):
            out.append(f"{var} {x:g} outside design space {lo if lo is not None else '-'}-{hi if hi is not None else '-'}")
    return out


def _clamp_range(r: list[float], space: dict | None, key: str) -> list[float]:
    b = (space or {}).get(key) or (space or {}).get("Tt4" if key == "Tt4_R" else key)
    if not b:
        return list(r)
    lo, hi = (list(b) + [None, None])[:2]
    a, c = r[0], r[1]
    if lo is not None:
        a, c = max(a, float(lo)), max(c, float(lo))
    if hi is not None:
        a, c = min(a, float(hi)), min(c, float(hi))
    return [a, c]


def limits_with(overrides: dict | None) -> dict:
    lim = dict(DEFAULT_LIMITS)
    for k, v in (overrides or {}).items():
        if k not in lim:
            raise ValueError(f"unknown limit '{k}'. Valid: {sorted(lim)}")
        if v is not None:
            lim[k] = float(v)
    return lim


def _area_ratio(M: float, g: float) -> float:
    """Isentropic A/A* (exit area over choked throat area)."""
    if M <= 1.0:
        return 1.0
    return (1 / M) * ((2 / (g + 1)) * (1 + (g - 1) / 2 * M * M)) ** ((g + 1) / (2 * (g - 1)))


def realism(out, cond: dict, limits: dict) -> dict:
    """Engineering realism at one operating condition."""
    T0, P0 = cond["T0_R"], cond["P0_psia"]
    Tt3 = out.stations["3"][0] * T0
    Pt3 = out.stations["3"][1] * P0 if P0 else None
    ar = _area_ratio(out.M9, out.gamma9) if out.gamma9 else None
    vals = {"Tt3_R": Tt3, "Pt3_psia": Pt3, "f_overall": out.f_O, "nozzle_area_ratio": ar,
            "turbine_rotor_inlet_R": out.Tt4_1, "EGT_R": out.stations["5"][0] * T0}
    v = []
    L = {k: limits.get(k) for k in DEFAULT_LIMITS}
    if L["Tt3_max_R"] is not None and Tt3 > L["Tt3_max_R"]:
        v.append(f"Tt3 {Tt3:.0f} R > {L['Tt3_max_R']:.0f} R")
    if L["Pt3_max_psia"] is not None and Pt3 is not None and Pt3 > L["Pt3_max_psia"]:
        v.append(f"Pt3 {Pt3:.0f} psia > {L['Pt3_max_psia']:.0f} psia")
    if L["f_overall_max"] is not None and out.f_O > L["f_overall_max"]:
        v.append(f"fuel-air {out.f_O:.4f} > {L['f_overall_max']}")
    if L["nozzle_area_ratio_max"] is not None and ar is not None and ar > L["nozzle_area_ratio_max"]:
        v.append(f"nozzle A9/A8 {ar:.2f} > {L['nozzle_area_ratio_max']:.2f}")
    if L["EGT_max_R"] is not None and vals["EGT_R"] > L["EGT_max_R"]:
        v.append(f"EGT {vals['EGT_R']:.0f} R > {L['EGT_max_R']:.0f} R")
    return {"values": vals, "violations": v}


def conservation(out, cond: dict, assumptions: dict, airflow: float | None = None,
                 tol: float = 1e-6) -> dict:
    """Independent checks that the solved cycle conserves mass and energy,
    matches mixer pressures and expands the nozzle consistently. Each
    residual is relative; all should be ~1e-12 for a correct solution."""
    a = assumptions
    T0 = cond["T0_R"]
    st, fl = out.stations, out.flows
    core = fl["core"]
    beta, eps = a["bleed_fraction"], a["cooling_fraction"]
    alpha = fl["bypass"] / core
    f_core = fl["fuel_main"] / core
    m41 = 1 - beta + f_core
    Tt2, Tt13, Tt3 = st["2"][0] * T0, st["13"][0] * T0, st["3"][0] * T0
    Tt4, Tt41, Tt5, Tt6A = st["4"][0] * T0, st["41"][0] * T0, st["5"][0] * T0, st["64"][0] * T0
    cp_c, cp_t = a["cp_c"], a["cp_t"]
    checks = []

    def add(name, lhs, rhs):
        r = abs(lhs - rhs) / max(abs(lhs), abs(rhs), 1e-12)
        checks.append({"check": name, "residual": r, "ok": r < tol})

    # burner energy (per unit core air)
    add("burner energy", (1 - beta - eps) * cp_c * Tt3 + f_core * a["eta_b"] * a["h_PR"],
        (1 - beta - eps + f_core) * cp_t * Tt4)
    # cooling air mixing at turbine inlet
    add("cooling mix energy", (1 - beta - eps + f_core) * cp_t * Tt4 + eps * cp_c * Tt3, m41 * cp_t * Tt41)
    # spool power balance
    p = 0.0
    if a.get("power_extraction_hp"):
        if not airflow:
            p = None
        else:
            p = a["power_extraction_hp"] * 550.0 / _BTU / (airflow * core)
    if p is not None:
        add("spool power balance", a["eta_m"] * m41 * cp_t * (Tt41 - Tt5),
            cp_c * (Tt3 - Tt2) + alpha * cp_c * (Tt13 - Tt2) + p)
    # mixer energy and pressure match
    add("mixer energy", out.cp6A * Tt6A * (m41 + alpha), cp_t * Tt5 * m41 + cp_c * Tt13 * alpha)
    add("mixer pressure match (Pt6 = Pt16)", st["6"][1], st["16"][1])
    # mass balance through the engine (per unit inlet air)
    add("mass balance", fl["exit"], 1 + fl["fuel_main"] + fl["fuel_afterburner"] - fl["bleed"])
    # nozzle: jet velocity from the energy equation
    Tt9 = st["9"][0] * T0
    T9 = Tt9 / (1 + (out.gamma9 - 1) / 2 * out.M9 ** 2)
    add("nozzle energy (jet velocity)", out.V9_over_a0 * out.a0, sqrt(2 * _GC * out.cp9 * _BTU * (Tt9 - T9)))
    return {"checks": checks, "all_ok": all(c["ok"] for c in checks)}


def resolve_condition(M0: float, altitude_ft: float | None, T0: float | None,
                      delta_T_F: float = 0.0, P0: float | None = None) -> dict:
    """Flight condition from altitude (standard atmosphere) or from T0."""
    if altitude_ft is not None:
        atm = standard_atmosphere(altitude_ft, delta_T_F)
        T0_used = T0 if T0 is not None else atm["T0_R"]
        P0_used = P0 if P0 is not None else atm["P0_psia"]
        src = "standard atmosphere" if T0 is None else "user T0, standard-atmosphere P0"
    elif T0 is not None:
        T0_used, P0_used, src = T0, P0, "user T0 (no altitude: absolute pressures unavailable)"
    else:
        raise ValueError("give altitude_ft or T0")
    return {"M0": M0, "altitude_ft": altitude_ft, "delta_T_F": delta_T_F,
            "T0_R": T0_used, "P0_psia": P0_used, "source": src}


def cycle(cond: dict, Tt4: float, Tt7: float, pi_c: float, pi_f: float,
          afterburner_on: bool, assumptions: dict, airflow: float | None = None):
    a = dict(assumptions)
    try:
        out = run_on_design_cycle(CycleInputs(
            M0=cond["M0"], T0=cond["T0_R"], Tt4=Tt4, Tt7=Tt7, pi_c=pi_c, pi_f=pi_f,
            afterburner_on=afterburner_on, airflow_lbm_per_sec=airflow, **a))
    except TypeError as e:  # complex intermediate: no physical solution
        raise ValueError(f"no physical cycle solution at this condition ({e})") from None
    if out.alpha <= 0 or (cond["M0"] > 0 and not (0 < out.eta_O < 1)):
        raise ValueError(
            f"non-physical cycle at this condition (bypass ratio {out.alpha:.3f}); "
            "the turbine cannot drive the fan and compressor with these choices")
    return out


def cycle_for_thrust(cond: dict, Tt4: float, Tt7: float, pi_c: float, pi_f: float,
                     afterburner_on: bool, assumptions: dict, thrust_lbf: float):
    """Cycle at a given net thrust. Power extraction is a fixed horsepower, so
    its effect per pound of air depends on the airflow, which depends on the
    specific thrust: iterate a few times."""
    if not assumptions.get("power_extraction_hp"):
        return cycle(cond, Tt4, Tt7, pi_c, pi_f, afterburner_on, assumptions)
    out = cycle(cond, Tt4, Tt7, pi_c, pi_f, afterburner_on, dict(assumptions, power_extraction_hp=0.0))
    for _ in range(4):
        out = cycle(cond, Tt4, Tt7, pi_c, pi_f, afterburner_on, assumptions, thrust_lbf / out.F_over_m0)
    return out


def airflow_for(required_thrust_lbf: float | None, airflow: float | None,
                specific_thrust: float) -> tuple[float | None, str]:
    if airflow:
        return airflow, "given"
    if required_thrust_lbf:
        if specific_thrust <= 0:
            raise ValueError("non-positive specific thrust: no airflow can meet the thrust")
        return required_thrust_lbf / specific_thrust, "required thrust / specific thrust"
    return None, "not set (give required_thrust_lbf or airflow_lbm_per_sec)"


def station_table(out, cond: dict, airflow: float | None, assumptions: dict,
                  afterburner_on: bool) -> list[dict]:
    """Absolute Tt, Pt, mass flow, corrected flow, Mach and area at each
    station. Station numbers follow SAE AS755."""
    T0, P0 = cond["T0_R"], cond["P0_psia"]
    R_c = _R_from_gamma_cp(assumptions["gamma_c"], assumptions["cp_c"])
    R_t = _R_from_gamma_cp(assumptions["gamma_t"], assumptions["cp_t"])
    R_AB = _R_from_gamma_cp(assumptions["gamma_AB"], assumptions["cp_AB"])
    fl = out.flows
    core = fl["core"]
    m41 = core * (1 - assumptions["bleed_fraction"]) + fl["fuel_main"]
    gas = {"cold": (assumptions["gamma_c"], R_c), "hot": (assumptions["gamma_t"], R_t),
           "ab": (assumptions["gamma_AB"], R_AB)}
    rows = [
        ("0", "Free stream", 1.0, None, "cold"),
        ("2", "Fan face", 1.0, None, "cold"),
        ("13", "Fan exit, bypass", fl["bypass"], None, "cold"),
        ("16", "Bypass at mixer", fl["bypass"], out.M16, "cold"),
        ("3", "Compressor exit", core, DEFAULT_SIZING["M3"], "cold"),
        ("4", "Burner exit", core * (1 - assumptions["bleed_fraction"] - assumptions["cooling_fraction"]) + fl["fuel_main"], None, "hot"),
        ("41", "Turbine rotor inlet", m41, 1.0, "hot"),
        ("5", "Turbine exit (EGT)", m41, None, "hot"),
        ("6", "Core at mixer", m41, assumptions["M6"], "hot"),
        ("64", "Mixer exit", m41 + fl["bypass"], out.M6A, "hot"),
        ("7", "Afterburner exit", fl["exit"], None, "ab" if afterburner_on else "hot"),
        ("8", "Nozzle throat", fl["exit"], min(1.0, out.M9), "ab" if afterburner_on else "hot"),
        ("9", "Nozzle exit", fl["exit"], out.M9, "ab" if afterburner_on else "hot"),
    ]
    table = []
    for sid, name, frac, mach, g in rows:
        tt, pt = out.stations[sid]
        Tt, Pt = tt * T0, (pt * P0 if P0 else None)
        mdot = frac * airflow if airflow else None
        area = None
        if mdot and Pt and mach:
            gamma, R = gas[g]
            area = mdot * sqrt(Tt) / (Pt * 144.0 * _mfp(mach, gamma, R, _GC))
        corr = mdot * sqrt(Tt / 518.67) / (Pt / 14.696) if mdot and Pt else None
        table.append({"station": sid, "name": name, "Tt_R": Tt, "Pt_psia": Pt,
                      "mass_flow_lbm_per_sec": mdot, "corrected_flow_lbm_per_sec": corr,
                      "mach": mach, "area_ft2": area})
    return table


def flowpath(out, cond: dict, airflow: float, assumptions: dict, afterburner_on: bool,
             pi_f: float, sizing: dict | None = None,
             has_afterburner: bool | None = None) -> dict:
    """Areas, diameters, stage counts and lengths of the engine."""
    s = dict(DEFAULT_SIZING)
    s.update(sizing or {})
    if not cond["P0_psia"]:
        raise ValueError("flowpath sizing needs absolute pressure: give altitude_ft")
    st = {r["station"]: r for r in station_table(out, cond, airflow, assumptions, afterburner_on)}

    def tip_d(area, hub_tip):
        return sqrt(4 * area / (pi * (1 - hub_tip**2)))

    # Fan face from corrected flow per unit area (Table 9-6).
    theta2, delta2 = st["2"]["Tt_R"] / 518.67, st["2"]["Pt_psia"] / 14.696
    m_corr2 = airflow * sqrt(theta2) / delta2
    A2 = m_corr2 / s["fan_corrected_flow_per_area"]
    D_fan = tip_d(A2, s["fan_hub_tip"])
    # Core compressor inlet from its corrected flow.
    m_core = st["3"]["mass_flow_lbm_per_sec"]
    theta25, delta25 = st["13"]["Tt_R"] / 518.67, st["13"]["Pt_psia"] / 14.696
    A25 = m_core * sqrt(theta25) / delta25 / s["hpc_corrected_flow_per_area"]
    D_hpc_in = tip_d(A25, s["hpc_hub_tip_inlet"])
    A3 = st["3"]["area_ft2"]
    D_hpc_out = tip_d(A3, s["hpc_hub_tip_exit"])
    A41 = st["41"]["area_ft2"]
    A5 = st["6"]["area_ft2"]  # sized at the mixer core inlet Mach number, M6
    D_turb = tip_d(A5, s["turbine_hub_tip"])
    A16 = st["16"]["area_ft2"]
    A6A = st["64"]["area_ft2"]
    D_mix = sqrt(4 * A6A / pi)
    A9 = st["9"]["area_ft2"]
    D9 = sqrt(4 * A9 / pi)
    # Nozzle throat (choked).
    gamma9 = assumptions["gamma_AB"] if afterburner_on else assumptions["gamma_t"]
    cp9 = assumptions["cp_AB"] if afterburner_on else assumptions["cp_t"]
    R9 = _R_from_gamma_cp(gamma9, cp9)
    A8 = st["9"]["mass_flow_lbm_per_sec"] * sqrt(st["9"]["Tt_R"]) / (
        st["9"]["Pt_psia"] * 144.0 * _mfp(1.0, gamma9, R9, _GC))

    # Stage counts.
    if pi_f <= 2.0:
        n_fan = 1
    elif pi_f <= 3.5:
        n_fan = 2
    elif pi_f <= 4.5:
        n_fan = 3
    else:
        n_fan = ceil(log(pi_f) / log(1.65))
    cp_c, cp_t = assumptions["cp_c"], assumptions["cp_t"]
    dh_hpc = cp_c * (st["3"]["Tt_R"] - st["13"]["Tt_R"]) * _BTU * _GC
    n_hpc = max(1, ceil(dh_hpc / (s["hpc_stage_loading"] * s["hpc_tip_speed_ft_per_sec"] ** 2)))
    dh_t = cp_t * (st["41"]["Tt_R"] - st["5"]["Tt_R"]) * _BTU * _GC
    n_turb = max(1, ceil(dh_t / (s["turbine_stage_loading"] * s["turbine_mean_speed_ft_per_sec"] ** 2)))

    # Lengths from blade height / aspect ratio (chord) per stage.
    def stage_len(D_tip, hub_tip, ar):
        h = D_tip * (1 - hub_tip) / 2
        return s["stage_length_per_chord"] * h / ar

    L_fan = n_fan * stage_len(D_fan, s["fan_hub_tip"], s["fan_aspect_ratio"])
    hpc_ht_mean = (s["hpc_hub_tip_inlet"] + s["hpc_hub_tip_exit"]) / 2
    L_hpc = n_hpc * stage_len((D_hpc_in + D_hpc_out) / 2, hpc_ht_mean, s["hpc_aspect_ratio"])
    L_comb = s["combustor_length_per_diameter"] * D_hpc_out
    L_turb = n_turb * stage_len(D_turb, s["turbine_hub_tip"], s["turbine_aspect_ratio"])
    L_mix = s["mixer_length_per_diameter"] * D_mix
    ab_section = afterburner_on if has_afterburner is None else has_afterburner
    L_ab = s["afterburner_length_per_diameter"] * D_mix if ab_section else 0.0
    L_noz = s["nozzle_length_per_diameter"] * max(D9, D_mix)
    sections = [
        ("Fan", L_fan, D_fan), ("Compressor", L_hpc, D_hpc_in), ("Combustor", L_comb, D_hpc_out),
        ("Turbine", L_turb, D_turb), ("Mixer", L_mix, D_mix), ("Afterburner", L_ab, D_mix),
        ("Nozzle", L_noz, D9),
    ]
    x, layout = 0.0, []
    for name, length, dia in sections:
        if length <= 0:
            continue
        layout.append({"component": name, "x_start_ft": x, "length_ft": length,
                       "outer_diameter_ft": dia})
        x += length
    return {
        "airflow_lbm_per_sec": airflow,
        "corrected_airflow_lbm_per_sec": m_corr2,
        "areas_ft2": {"fan_face": A2, "compressor_inlet": A25, "compressor_exit": A3,
                      "turbine_inlet_throat": A41, "turbine_exit": A5, "bypass_duct": A16,
                      "mixer_exit": A6A, "nozzle_throat": A8, "nozzle_exit": A9},
        "diameters_ft": {"fan_tip": D_fan, "compressor_inlet_tip": D_hpc_in,
                         "compressor_exit_tip": D_hpc_out, "turbine_tip": D_turb,
                         "mixer": D_mix, "nozzle_exit": D9},
        "stages": {"fan": n_fan, "compressor": n_hpc, "turbine": n_turb},
        "layout": layout,
        "length_ft": x,
        "max_diameter_ft": max(d for _, l, d in sections if l > 0),
        "cg_from_fan_face_ft": s["cg_fraction_of_length"] * x,
        "assumptions": s,
        "method_note": SIZING_SOURCE,
    }


AB_BPR_MAX = 1.0  # upper end of bypass ratio for low-bypass afterburning fighter engines


def raymer_weight(max_thrust_lbf: float, max_mach: float, bypass_ratio: float,
                  afterburning: bool) -> dict:
    """Statistical rubber-engine weight and size (Raymer, Aircraft Design:
    A Conceptual Approach, Ch. 10). T = max sea-level static thrust, lbf."""
    T, M, B = max_thrust_lbf, max(max_mach, 0.0), bypass_ratio
    warning = None
    if afterburning and B > AB_BPR_MAX:
        # The afterburning fit comes from low-bypass fighter engines; its
        # exp(-0.81 BPR) term collapses outside that range, so hold BPR at
        # the edge of the range rather than extrapolate.
        warning = (f"Bypass ratio {B:.2f} is outside the range of the afterburning "
                   f"statistics (up to about {AB_BPR_MAX}); evaluated at {AB_BPR_MAX}, so weight is uncertain.")
        B = AB_BPR_MAX
    if afterburning:
        W = 0.063 * T**1.1 * M**0.25 * exp(-0.81 * B)
        L = 0.255 * T**0.4 * M**0.2
        D = 0.024 * T**0.5 * exp(0.04 * B)
    else:
        W = 0.084 * T**1.1 * exp(-0.045 * B)
        L = 0.185 * T**0.4 * M**0.2
        D = 0.033 * T**0.5 * exp(0.04 * B)
    return {"weight_lb": W, "length_ft": L, "diameter_ft": D, "warning": warning,
            "method_note": "Raymer, Aircraft Design: A Conceptual Approach, Ch. 10 "
                           "statistical equations for current-technology turbofans; "
                           "about +/-15% for engines like those in its database."}


# ---------------------------------------------------------------------
# Requirement checks at each guarantee point's own condition
# ---------------------------------------------------------------------
_DT = re.compile(r"std\s*\+\s*(\d+(?:\.\d+)?)\s*([fc])", re.I)


def parse_power_setting(text: str) -> dict:
    t = text.lower()
    ab = "augmented" in t and "nonaugmented" not in t and "non-augmented" not in t
    throttle = "partial" in t or "minimum" in t
    dT = 0.0
    m = _DT.search(t)
    if m:
        dT = float(m.group(1)) * (1.8 if m.group(2).lower() == "c" else 1.0)
    return {"afterburner_on": ab, "throttle_to_thrust": throttle, "delta_T_F": dT}


def _solve_throttle(fn, lo, hi, target, n=24):
    """Find x in [lo, hi] with fn(x) = target. fn rises with x. Returns
    (x, status): status is 'solved', 'above' (even lo gives more than the
    target), or 'below' (even hi falls short)."""
    xs = [lo + (hi - lo) * i / (n - 1) for i in range(n)]
    vals = []
    for x in xs:
        try:
            vals.append((x, fn(x)))
        except (ValueError, ZeroDivisionError, TypeError):
            continue
    if not vals:
        return None, "below"
    if vals[0][1] >= target:
        return vals[0][0], "above"
    if vals[-1][1] < target:
        return vals[-1][0], "below"
    for (x0, f0), (x1, f1) in zip(vals, vals[1:]):
        if f0 < target <= f1:
            for _ in range(40):
                xm = (x0 + x1) / 2
                if fn(xm) < target:
                    x0 = xm
                else:
                    x1 = xm
            return (x0 + x1) / 2, "solved"
    return vals[-1][0], "below"


def _fan_face_factor(cond: dict, pi_d_max: float) -> float:
    """delta2/sqrt(theta2): converts corrected airflow to actual airflow."""
    M = cond["M0"]
    pt2 = cond["P0_psia"] * (1 + 0.2 * M**2) ** 3.5 * pi_d_max
    tt2 = cond["T0_R"] * (1 + 0.2 * M**2)
    return (pt2 / 14.696) / sqrt(tt2 / 518.67)


def evaluate_point(gp: dict, Tt4: float, Tt7: float, pi_c: float, pi_f: float,
                   assumptions: dict, corrected_airflow: float | None,
                   use_table_airflow: bool = True, limits: dict | None = None,
                   margins: dict | None = None) -> dict:
    limits = limits or DEFAULT_LIMITS
    m_thrust = float((margins or {}).get("thrust_pct") or 0.0)
    m_sfc = float((margins or {}).get("sfc_pct") or 0.0)
    ps = parse_power_setting(gp.get("power_setting", ""))
    dT = gp.get("delta_T_F") if gp.get("delta_T_F") is not None else ps["delta_T_F"]
    cond = resolve_condition(gp["mach"], gp["altitude_ft"], None, dT)
    notes = []
    airflow = gp.get("airflow_lbm_per_sec") if use_table_airflow else None
    if airflow:
        notes.append("Airflow from the guarantee table.")
    elif corrected_airflow:
        airflow = corrected_airflow * _fan_face_factor(cond, assumptions["pi_d_max"])
        notes.append("Airflow from the sized engine at constant corrected flow.")
    ab = ps["afterburner_on"]

    def run(t4, t7):
        return cycle(cond, t4, t7, pi_c, pi_f, ab, assumptions, airflow)

    out = run(Tt4, Tt7)
    setting = {"Tt4_R": Tt4, "Tt7_R": Tt7 if ab else None}
    req_F = gp.get("min_net_thrust_lbf")
    target_F = req_F * (1 + m_thrust / 100) if req_F else None
    if ps["throttle_to_thrust"] and req_F and airflow:
        if ab:
            lo = out.stations["64"][0] * cond["T0_R"] + 5.0  # afterburner just lit
            x, status = _solve_throttle(lambda t7: run(Tt4, t7).F_over_m0 * airflow, lo, Tt7, target_F)
            if x is not None:
                out, setting = run(Tt4, x), {"Tt4_R": Tt4, "Tt7_R": x}
            label = f"afterburner Tt7 = {x:.0f} R"
        else:
            x, status = _solve_throttle(lambda t4: run(t4, Tt7).F_over_m0 * airflow, 0.6 * Tt4, Tt4, target_F)
            if x is not None:
                out, setting = run(x, Tt7), {"Tt4_R": x, "Tt7_R": None}
            label = f"Tt4 = {x:.0f} R" if x else "full throttle"
        notes.append({
            "solved": f"Throttled to {label} to give the required thrust" + (f" plus the {m_thrust:g}% margin." if m_thrust else "."),
            "above": f"Even at the lowest setting ({label}) thrust exceeds the requirement; SFC shown there.",
            "below": "Required thrust not reached even at full throttle.",
        }[status])
    F = out.F_over_m0 * airflow if airflow else None
    thrust_margin = (F - req_F) / req_F * 100 if (F and req_F) else None
    sfc_max = gp.get("max_sfc")
    sfc_margin = (sfc_max - out.S) / sfc_max * 100 if sfc_max else None
    if not airflow and req_F:
        notes.append("Thrust not compared: no airflow for this point.")
    rl = realism(out, cond, limits)
    return {
        "point_id": gp.get("point_id", "?"),
        "power_setting": gp.get("power_setting", ""),
        "condition": {"mach": gp["mach"], "altitude_ft": gp["altitude_ft"], "delta_T_F": dT,
                      "T0_R": cond["T0_R"], "P0_psia": cond["P0_psia"],
                      "afterburner_on": ab, **setting},
        "airflow_lbm_per_sec": airflow,
        "specific_thrust": out.F_over_m0,
        "net_thrust_lbf": F,
        "tsfc": out.S,
        "required_min_thrust_lbf": req_F,
        "required_max_sfc": sfc_max,
        "thrust_margin_pct": thrust_margin,
        "sfc_margin_pct": sfc_margin,
        "required_margins_pct": {"thrust": m_thrust, "sfc": m_sfc},
        "meets_thrust": None if thrust_margin is None else thrust_margin >= m_thrust - 1e-6,
        "meets_sfc": None if sfc_margin is None else sfc_margin >= m_sfc - 1e-9,
        "realism": rl["values"],
        "realism_violations": rl["violations"],
        "notes": " ".join(notes),
    }


def evaluate_requirements(points: list[dict], Tt4: float, Tt7: float, pi_c: float,
                          pi_f: float, assumptions: dict, airflow_mode: str = "size",
                          corrected_airflow: float | None = None, limits: dict | None = None,
                          margins: dict | None = None) -> dict:
    """Check every guarantee point.

    airflow_mode:
      'size'  -- size the engine: pick the smallest corrected airflow that meets
                 every full-power thrust requirement, then hold it constant.
      'table' -- use each point's own airflow from the table (reference engine).
      'given' -- use the supplied corrected_airflow at every point.
    """
    sizing_point = None
    if airflow_mode == "size":
        need = []
        for gp in points:
            ps = parse_power_setting(gp.get("power_setting", ""))
            if ps["throttle_to_thrust"] or not gp.get("min_net_thrust_lbf"):
                continue
            dT = gp.get("delta_T_F") if gp.get("delta_T_F") is not None else ps["delta_T_F"]
            cond = resolve_condition(gp["mach"], gp["altitude_ft"], None, dT)
            try:
                out = cycle_for_thrust(cond, Tt4, Tt7, pi_c, pi_f, ps["afterburner_on"],
                                       assumptions, gp["min_net_thrust_lbf"])
            except ValueError:
                continue
            k = _fan_face_factor(cond, assumptions["pi_d_max"])
            target = gp["min_net_thrust_lbf"] * (1 + float((margins or {}).get("thrust_pct") or 0) / 100)
            need.append((target / (out.F_over_m0 * k), gp.get("point_id")))
        if not need:
            raise ValueError("no full-power thrust requirement to size the engine on")
        corrected_airflow, sizing_point = max(need)
    elif airflow_mode == "given" and not corrected_airflow:
        raise ValueError("airflow_mode 'given' needs corrected_airflow_lbm_per_sec")
    rows = []
    for gp in points:
        try:
            rows.append(evaluate_point(gp, Tt4, Tt7, pi_c, pi_f, assumptions, corrected_airflow,
                                       use_table_airflow=(airflow_mode == "table"),
                                       limits=limits, margins=margins))
        except ValueError as e:
            rows.append({"point_id": gp.get("point_id", "?"), "power_setting": gp.get("power_setting", ""),
                         "error": str(e), "meets_thrust": None, "meets_sfc": None})
    checks = [r[k] for r in rows for k in ("meets_thrust", "meets_sfc") if r[k] is not None]
    return {
        "airflow_mode": airflow_mode,
        "corrected_airflow_lbm_per_sec": corrected_airflow,
        "sizing_point": sizing_point,
        "points": rows,
        "n_points": len(rows),
        "n_points_meeting_all": sum(1 for r in rows if "error" not in r and r["meets_thrust"] is not False
                                    and r["meets_sfc"] is not False and not r.get("realism_violations")),
        "n_points_failed_to_evaluate": sum(1 for r in rows if "error" in r),
        "n_checks_met": sum(1 for c in checks if c),
        "n_checks": len(checks),
    }


REQUIREMENTS_NOTE = (
    "Each point is evaluated at its own Mach, altitude and temperature with the "
    "standard atmosphere, holding the design pi_c and pi_f fixed. This is an "
    "on-design approximation, not off-design matching (Mattingly Ch. 8), so "
    "margins at points far from the design condition are indicative. Partial-power "
    "points are throttled (Tt7, or Tt4 without afterburner) to the required thrust "
    "before SFC is compared. Targets are soft: misses are for engineering judgement."
)


def sensitivity(cond: dict, Tt4: float, Tt7: float, pi_c: float, pi_f: float,
                afterburner_on: bool, assumptions: dict, required_thrust_lbf: float,
                max_mach: float, changes: list[dict],
                max_thrust_lbf: float | None = None) -> list[dict]:
    """Change one assumption at a time, holding the required thrust at the
    design point. Weight uses max_thrust_lbf (sea-level max) when given."""
    T_w = max_thrust_lbf or required_thrust_lbf
    base = cycle(cond, Tt4, Tt7, pi_c, pi_f, afterburner_on, assumptions)
    m_base = required_thrust_lbf / base.F_over_m0
    fp_base = flowpath(base, cond, m_base, assumptions, afterburner_on, pi_f)
    w_base = raymer_weight(T_w, max_mach, base.alpha, afterburner_on)["weight_lb"]
    rows = []
    for ch in changes:
        name, delta = ch["parameter"], ch["delta"]
        a = dict(assumptions)
        t4 = Tt4
        if name == "Tt4":
            t4 = Tt4 + delta
        elif name in a:
            a[name] = a[name] + delta
        else:
            raise ValueError(f"unknown parameter '{name}'")
        try:
            o = cycle(cond, t4, Tt7, pi_c, pi_f, afterburner_on, a,
                      m_base if a.get("power_extraction_hp") else None)
            m = required_thrust_lbf / o.F_over_m0
            fp = flowpath(o, cond, m, a, afterburner_on, pi_f)
            w = raymer_weight(T_w, max_mach, o.alpha, afterburner_on)["weight_lb"]
            rows.append({
                "parameter": name, "delta": delta,
                "tsfc_change_pct": (o.S - base.S) / base.S * 100,
                "specific_thrust_change_pct": (o.F_over_m0 - base.F_over_m0) / base.F_over_m0 * 100,
                "airflow_change_pct": (m - m_base) / m_base * 100,
                "fan_diameter_change_pct": (fp["diameters_ft"]["fan_tip"] - fp_base["diameters_ft"]["fan_tip"]) / fp_base["diameters_ft"]["fan_tip"] * 100,
                "weight_change_pct": (w - w_base) / w_base * 100,
            })
        except (ValueError, ZeroDivisionError) as e:
            rows.append({"parameter": name, "delta": delta, "error": str(e)})
    return rows


DEFAULT_SENSITIVITY = [
    {"parameter": "e_c", "delta": -0.01},
    {"parameter": "e_t", "delta": -0.01},
    {"parameter": "Tt4", "delta": -100.0},
    {"parameter": "pi_b", "delta": -0.01},
    {"parameter": "cooling_fraction", "delta": 0.02},
]


# ---------------------------------------------------------------------
# One-call evaluation of a candidate design
# ---------------------------------------------------------------------
def rounded(obj, sig: int = 5):
    """Round floats to a few significant figures to keep tool output small."""
    if isinstance(obj, float):
        if obj == 0 or obj != obj:
            return obj
        return float(f"{obj:.{sig}g}")
    if isinstance(obj, dict):
        return {k: rounded(v, sig) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [rounded(v, sig) for v in obj]
    return obj


def evaluate_design(design: dict, required_thrust_lbf: float | None = None,
                    guarantee_points: list[dict] | None = None, airflow_mode: str = "size",
                    max_mach: float | None = None, max_airflow: float | None = None,
                    max_fan_diameter_ft: float | None = None, sizing: dict | None = None,
                    limits: dict | None = None, margins: dict | None = None,
                    corrected_airflow: float | None = None, design_space: dict | None = None) -> dict:
    """Evaluate one candidate completely. With corrected_airflow the engine
    size is fixed (used by the uncertainty analysis) instead of sized."""
    a = assumptions_with(design.get("assumptions"))
    lim = limits_with(limits)
    m_thrust = float((margins or {}).get("thrust_pct") or 0.0)
    cond = resolve_condition(design["M0"], design.get("altitude_ft"), design.get("T0"),
                             design.get("delta_T_F", 0.0))
    Tt4, Tt7, pc, pf = design["Tt4"], design["Tt7"], design["pi_c"], design["pi_f"]
    ab_design = bool(design.get("afterburner_on"))
    if a.get("power_extraction_hp") and required_thrust_lbf:
        out = cycle_for_thrust(cond, Tt4, Tt7, pc, pf, ab_design, a, required_thrust_lbf)
    elif a.get("power_extraction_hp"):
        out = cycle_for_thrust(cond, Tt4, Tt7, pc, pf, ab_design, a, 10000.0)
    else:
        out = cycle(cond, Tt4, Tt7, pc, pf, ab_design, a)
    if not cond["P0_psia"]:
        raise ValueError("give altitude_ft for the design point so the engine can be sized")
    k_design = _fan_face_factor(cond, a["pi_d_max"])

    # 1. Engine size (corrected airflow), from the design thrust and/or the requirements.
    candidates = []
    req = None
    if corrected_airflow:
        candidates.append((corrected_airflow, "fixed engine size"))
    else:
        if required_thrust_lbf:
            candidates.append((required_thrust_lbf * (1 + m_thrust / 100) / out.F_over_m0 / k_design, "design point"))
        if guarantee_points:
            if airflow_mode == "size":
                r0 = evaluate_requirements(guarantee_points, Tt4, Tt7, pc, pf, a, "size", None, lim, margins)
                candidates.append((r0["corrected_airflow_lbm_per_sec"], r0["sizing_point"]))
            elif airflow_mode == "table":
                req = evaluate_requirements(guarantee_points, Tt4, Tt7, pc, pf, a, "table", None, lim, margins)
    if not candidates:
        raise ValueError("give required_thrust_lbf or guarantee_points to size the engine")
    corrected, sizing_point = max(candidates)
    if guarantee_points and req is None:
        req = evaluate_requirements(guarantee_points, Tt4, Tt7, pc, pf, a, "given", corrected, lim, margins)
        req["airflow_mode"] = "fixed" if corrected_airflow else "size"
        req["sizing_point"] = sizing_point
    airflow = corrected * k_design
    if a.get("power_extraction_hp"):  # re-solve at the final engine size
        out = cycle(cond, Tt4, Tt7, pc, pf, ab_design, a, airflow)

    # 2. Design-point performance, stations and flowpath.
    has_ab = ab_design or any(parse_power_setting(g.get("power_setting", ""))["afterburner_on"]
                              for g in (guarantee_points or []))
    stations = station_table(out, cond, airflow, a, ab_design)
    fp = flowpath(out, cond, airflow, a, ab_design, pf, sizing, has_afterburner=has_ab)

    # 3. Sea-level static max thrust and weight.
    sls = resolve_condition(0.0, 0.0, None)
    k_sls = _fan_face_factor(sls, a["pi_d_max"])
    sls_airflow = corrected * k_sls
    sls_out = cycle(sls, Tt4, Tt7, pc, pf, has_ab, a, sls_airflow if a.get("power_extraction_hp") else None)
    sls_thrust = sls_out.F_over_m0 * sls_airflow
    mm = max_mach if max_mach is not None else max(
        [cond["M0"]] + [g["mach"] for g in (guarantee_points or [])])
    weight = raymer_weight(sls_thrust, mm, out.alpha, has_ab)

    # 4. Realism, conservation, size limits and overall verdict.
    design_realism = realism(out, cond, lim)
    sls_realism = realism(sls_out, sls, lim)
    cons = conservation(out, cond, a, airflow)
    violations = []
    if required_thrust_lbf and corrected_airflow:
        F_design = out.F_over_m0 * airflow
        mg = (F_design - required_thrust_lbf) / required_thrust_lbf * 100
        if mg < m_thrust - 1e-6:
            violations.append(f"design point: thrust {mg:.1f}%")
    for v in design_realism["violations"]:
        violations.append(f"design point: {v}")
    for v in sls_realism["violations"]:
        violations.append(f"sea-level static max: {v}")
    if req:
        for p in req["points"]:
            if "error" in p:
                violations.append(f"{p['point_id']}: not evaluated ({p['error']})")
                continue
            if p["meets_thrust"] is False:
                violations.append(f"{p['point_id']}: thrust {p['thrust_margin_pct']:.1f}%")
            if p["meets_sfc"] is False:
                violations.append(f"{p['point_id']}: SFC {p['sfc_margin_pct']:.1f}%")
            for v in p.get("realism_violations") or []:
                violations.append(f"{p['point_id']}: {v}")
    for v in design_space_violations(design, design_space):
        violations.append(f"design point: {v}")
    if not cons["all_ok"]:
        violations.append("conservation check failed: " + ", ".join(c["check"] for c in cons["checks"] if not c["ok"]))
    if max_airflow and sls_airflow > max_airflow:
        violations.append(f"airflow {sls_airflow:.0f} lbm/s exceeds limit {max_airflow:.0f}")
    if max_fan_diameter_ft and fp["diameters_ft"]["fan_tip"] > max_fan_diameter_ft:
        violations.append(f"fan diameter {fp['diameters_ft']['fan_tip']:.2f} ft exceeds limit {max_fan_diameter_ft:.2f}")

    return rounded({
        "design": {"M0": cond["M0"], "altitude_ft": cond["altitude_ft"], "T0_R": cond["T0_R"],
                   "P0_psia": cond["P0_psia"], "Tt4_R": Tt4, "Tt7_R": Tt7, "pi_c": pc,
                   "pi_f": pf, "bypass_ratio": out.alpha, "afterburner_on": ab_design},
        "performance": {"specific_thrust": out.F_over_m0, "tsfc": out.S,
                        "fuel_air_ratio": out.f, "afterburner_fuel_air_ratio": out.f_AB,
                        "overall_fuel_air_ratio": out.f_O, "thermal_efficiency": out.eta_T,
                        "propulsive_efficiency": out.eta_P, "overall_efficiency": out.eta_O,
                        "net_thrust_lbf": out.F_over_m0 * airflow,
                        "turbine_rotor_inlet_temperature_R": out.Tt4_1,
                        "exhaust_gas_temperature_R": out.stations["5"][0] * cond["T0_R"],
                        "jet_velocity_ft_per_sec": out.V9_over_a0 * out.a0,
                        "nozzle_exit_mach": out.M9},
        "engine_size": {"corrected_airflow_lbm_per_sec": corrected, "sized_by": sizing_point,
                        "design_airflow_lbm_per_sec": airflow,
                        "sea_level_static_airflow_lbm_per_sec": sls_airflow,
                        "sea_level_static_max_thrust_lbf": sls_thrust},
        "mass_flows_lbm_per_sec": {k: v * airflow for k, v in out.flows.items()},
        "stations": stations,
        "flowpath": {k: fp[k] for k in ("areas_ft2", "diameters_ft", "stages", "layout",
                                        "length_ft", "max_diameter_ft", "cg_from_fan_face_ft")},
        "weight": {"engine_weight_lb": weight["weight_lb"],
                   "statistical_length_ft": weight["length_ft"],
                   "statistical_diameter_ft": weight["diameter_ft"],
                   "max_mach_used": mm, "afterburning": has_ab, "warning": weight["warning"]},
        "requirements": req,
        "realism": {"limits": lim, "design_point": design_realism["values"],
                    "sea_level_static_max": sls_realism["values"]},
        "conservation": cons,
        "required_margins_pct": {"thrust": m_thrust, "sfc": float((margins or {}).get("sfc_pct") or 0.0)},
        "design_space": design_space,
        "meets_all_requirements": not violations,
        "violations": violations,
        "assumptions_used": a,
        "method_note": ("Cycle: Mattingly Sec. 7-6 with bleed/cooling balances. "
                        + REQUIREMENTS_NOTE + " Limits: " + LIMITS_SOURCE + " Flowpath: " + SIZING_SOURCE
                        + " Weight: " + weight["method_note"]),
    })


def uncertainty(design: dict, required_thrust_lbf: float | None, guarantee_points: list[dict] | None,
                limits: dict | None = None, margins: dict | None = None, max_airflow: float | None = None,
                max_fan_diameter_ft: float | None = None, max_mach: float | None = None,
                n_samples: int = 200, ranges: dict | None = None, seed: int = 1,
                fixed_size: bool = False) -> dict:
    """Monte Carlo on component assumptions: how likely is this cycle
    (pi_c, pi_f, Tt4) to still meet every requirement?

    Default (conceptual design): the engine is re-sized in every sample, so
    thrust is always met by a bigger engine and the question is whether SFC,
    realism and size limits still hold, and how much the engine grows.
    fixed_size=True holds the nominal size (an engine already built): with
    no thrust margin at the sizing point it fails about half the time."""
    import random
    rng = random.Random(seed)
    nominal = evaluate_design(design, required_thrust_lbf, guarantee_points, "size", max_mach,
                              max_airflow, max_fan_diameter_ft, None, limits, margins)
    corrected = nominal["engine_size"]["corrected_airflow_lbm_per_sec"]
    base = assumptions_with(design.get("assumptions"))
    rg = dict(DEFAULT_UNCERTAINTY)
    rg.update({k: tuple(v) for k, v in (ranges or {}).items()})
    n_ok, fails, tsfc, weight, airflow, errors = 0, {}, [], [], [], 0
    for _ in range(n_samples):
        a = dict(base)
        for k, (lo, hi) in rg.items():
            a[k] = min(1.0, base[k] + rng.uniform(lo, hi)) if k in base else a.get(k)
        d = dict(design, assumptions={**(design.get("assumptions") or {}), **{k: a[k] for k in rg if k in base}})
        try:
            r = evaluate_design(d, required_thrust_lbf, guarantee_points, "size", max_mach, max_airflow,
                                max_fan_diameter_ft, None, limits, margins,
                                corrected_airflow=corrected if fixed_size else None)
        except (ValueError, ZeroDivisionError, TypeError):
            errors += 1
            fails["non-physical cycle"] = fails.get("non-physical cycle", 0) + 1
            continue
        tsfc.append(r["performance"]["tsfc"])
        airflow.append(r["engine_size"]["sea_level_static_airflow_lbm_per_sec"])
        weight.append(r["weight"]["engine_weight_lb"])
        if r["meets_all_requirements"]:
            n_ok += 1
        for v in r["violations"]:
            where, _, what = v.partition(":")
            kind = "thrust" if "thrust" in what else "SFC" if "SFC" in what else (what.split() or ["other"])[0]
            key = f"{where}: {kind}"
            fails[key] = fails.get(key, 0) + 1

    def pct(xs, q):
        if not xs:
            return None
        xs = sorted(xs)
        return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))]
    return rounded({
        "n_samples": n_samples,
        "probability_meets_all": n_ok / n_samples,
        "nominal_meets_all": nominal["meets_all_requirements"],
        "failure_probability_by_requirement": {k: v / n_samples for k, v in sorted(fails.items(), key=lambda x: -x[1])},
        "tsfc_p5_p50_p95": [pct(tsfc, 0.05), pct(tsfc, 0.5), pct(tsfc, 0.95)],
        "weight_lb_p5_p50_p95": [pct(weight, 0.05), pct(weight, 0.5), pct(weight, 0.95)],
        "ranges_used": {k: list(v) for k, v in rg.items()},
        "sls_airflow_p5_p50_p95": [pct(airflow, 0.05), pct(airflow, 0.5), pct(airflow, 0.95)],
        "nominal_sls_airflow": nominal["engine_size"]["sea_level_static_airflow_lbm_per_sec"],
        "engine_size": "fixed at nominal" if fixed_size else "re-sized in every sample",
        "method_note": ("Uniform samples of component efficiencies and losses within the listed offsets "
                        "(conceptual-design uncertainty, skewed toward lower performance). "
                        + ("Engine size held at the nominal sizing, so thrust at the sizing point fails "
                           "whenever performance drops unless a thrust margin was designed in."
                           if fixed_size else
                           "Engine re-sized each sample: shows whether SFC, limits and size limits hold and "
                           "how much the engine grows. A design that passes only at nominal values is fragile.")),
    })


def _objective(r: dict, objective: str) -> float:
    o = (objective or "").lower()
    if "weight" in o:
        return r["weight"]["engine_weight_lb"]
    if "diameter" in o:
        return r["flowpath"]["diameters_ft"]["fan_tip"]
    return r["performance"]["tsfc"]


def _grid(lo: float, hi: float, n: int, nd: int) -> list[float]:
    if n <= 1 or hi <= lo:
        return [round(lo, nd)]
    return sorted({round(lo + (hi - lo) * i / (n - 1), nd) for i in range(n)})


def _refinement_advice(rows, best, pcs, pfs, objective) -> str:
    """Where, if anywhere, a better design can lie between grid points.

    Only directions in which the objective improves are worth refining: the
    neighbour there is better but violates something, so the optimum is
    between it and the best feasible point. Where every neighbour is worse,
    the best grid point is already best in that direction (often a bound)."""
    by = {(r[0], r[1], r[2]): r for r in rows}
    t4, pc, pf, obj = best["Tt4"], best["pi_c"], best["pi_f"], best["objective"]
    tips = []
    for name, grid, cur in (("pi_c", pcs, pc), ("pi_f", pfs, pf)):
        i = grid.index(cur)
        for j in (i - 1, i + 1):
            if not 0 <= j < len(grid):
                continue
            key = (t4, grid[j], pf) if name == "pi_c" else (t4, pc, grid[j])
            r = by.get(key)
            if r and r[4] is not None and r[4] < obj and not str(r[3]).startswith("meets all"):
                tips.append(f"{name} between {cur:g} (feasible) and {grid[j]:g} (better {objective.split()[-1]} "
                            f"{r[4]:.4g} but: {r[3]}): bisect there until the violated requirement is just met")
    if not tips:
        return (f"best_feasible_on_grid (pi_c {pc:g}, pi_f {pf:g}) is already the best in every direction on "
                f"this grid: each neighbour has a worse objective. Evaluate it with evaluate_design and propose it; "
                f"do not move away from it. Refine only if you want to check between grid points next to it.")
    return ("Better designs can lie only here: " + "; ".join(tips) + ". Moves in other directions make the "
            "objective worse. Change one variable at a time.")


def constraint_map(design: dict, pi_c_range: list[float], pi_f_range: list[float],
                   n_pi_c: int, n_pi_f: int, required_thrust_lbf: float | None,
                   guarantee_points: list[dict] | None, objective: str = "minimum TSFC",
                   Tt4_values: list[float] | None = None, max_mach: float | None = None,
                   max_airflow: float | None = None, max_fan_diameter_ft: float | None = None,
                   limits: dict | None = None, margins: dict | None = None,
                   design_space: dict | None = None) -> dict:
    """Constraint carpet plot: every requirement checked at every grid point.

    The designer's standard picture: which (pi_c, pi_f, Tt4) combinations
    meet everything, which requirement binds where, and the best feasible
    point for the objective. Grid points are coarse; refine the best one
    with evaluate_design."""
    # keep the map inside the user's design space
    req_ranges = (list(pi_c_range), list(pi_f_range))
    pi_c_range = _clamp_range(pi_c_range, design_space, "pi_c")
    pi_f_range = _clamp_range(pi_f_range, design_space, "pi_f")
    clamped = (pi_c_range, pi_f_range) != req_ranges
    pcs = _grid(pi_c_range[0], pi_c_range[1], n_pi_c, 2)
    pfs = _grid(pi_f_range[0], pi_f_range[1], n_pi_f, 3)
    t4s = Tt4_values or [design["Tt4"]]
    if design_space:
        lo, hi = _clamp_range([min(t4s), max(t4s)], design_space, "Tt4_R")
        t4s = sorted({min(max(t, lo), hi) for t in t4s})
    if len(pcs) * len(pfs) * len(t4s) > 400:
        raise ValueError("at most 400 grid points; reduce n_pi_c, n_pi_f or Tt4_values")
    rows, best = [], None
    for t4 in t4s:
        for pc in pcs:
            for pf in pfs:
                d = dict(design, pi_c=pc, pi_f=pf, Tt4=t4)
                try:
                    r = evaluate_design(d, required_thrust_lbf, guarantee_points, "size", max_mach,
                                        max_airflow, max_fan_diameter_ft, None, limits, margins)
                except (ValueError, ZeroDivisionError, TypeError):
                    rows.append([t4, pc, pf, "non-physical", None, None])
                    continue
                obj = _objective(r, objective)
                if r["meets_all_requirements"]:
                    # tightest requirement: smallest margin among checked points
                    m = []
                    rq = r.get("requirements") or {}
                    for p in rq.get("points", []):
                        for key, lab in (("thrust_margin_pct", "thrust"), ("sfc_margin_pct", "SFC")):
                            # the sizing point's thrust and throttled points' thrust are met by construction
                            if key == "thrust_margin_pct" and (p["point_id"] == rq.get("sizing_point")
                                                               or "Throttled" in (p.get("notes") or "")):
                                continue
                            if p.get(key) is not None:
                                m.append((p[key], f"{p['point_id']} {lab}"))
                    tight = min(m) if m else None
                    status = "meets all" + (f"; tightest {tight[1]} {tight[0]:+.1f}%" if tight else "")
                    if best is None or obj < best["objective"]:
                        best = {"Tt4": t4, "pi_c": pc, "pi_f": pf, "objective": obj,
                                "tightest": tight[1] if tight else None}
                else:
                    status = "; ".join(r["violations"][:2])
                rows.append([t4, pc, pf, status, round(obj, 5), r["design"]["bypass_ratio"]])
    n_ok = sum(1 for x in rows if str(x[3]).startswith("meets all"))
    next_step = _refinement_advice(rows, best, pcs, pfs, objective) if best else (
        "No grid point meets everything: widen the ranges (within the design space), or report which "
        "requirement binds everywhere.")
    return rounded({
        "objective": objective,
        "columns": ["Tt4_R", "pi_c", "pi_f", "result", "objective_value", "bypass_ratio"],
        "rows": rows,
        "n_points": len(rows), "n_feasible": n_ok,
        "ranges_used": {"pi_c": pi_c_range, "pi_f": pi_f_range, "Tt4_R": t4s},
        "clamped_to_design_space": clamped,
        "best_feasible_on_grid": best,
        "next_step": next_step,
    })
