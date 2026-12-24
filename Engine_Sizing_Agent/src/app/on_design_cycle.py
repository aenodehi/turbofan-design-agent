"""
On-design parametric cycle analysis for a mixed-flow afterburning turbofan.

Implements Eqs. (7-95a) through (7-95ax) from:
  Mattingly, J.D., "Elements of Gas Turbine Propulsion", Section 7-6,
  "Summary of Equations - Mixed-Flow Afterburning Turbofan Engine".

NOTE: this is on-design (single flight condition, single design point)
cycle analysis only. Off-design / multi-point matching (Ch. 8) is a
SEPARATE module - it requires an iterative solution and takes an
on-design result like this one as its reference condition.
"""

from dataclasses import dataclass
from math import sqrt


@dataclass
class CycleInputs:
    """Inputs to the on-design cycle, per the book's own 'Summary of
    Equations - Mixed-Flow Afterburning Turbofan Engine' input list."""

    M0: float
    T0: float  # Rankine
    gamma_c: float
    cp_c: float  # Btu/(lbm*R)
    gamma_t: float
    cp_t: float
    h_PR: float  # Btu/lbm
    gamma_AB: float
    cp_AB: float
    pi_d_max: float
    pi_b: float
    pi_AB: float
    pi_M_max: float
    pi_n: float
    e_c: float
    e_f: float
    e_t: float
    eta_b: float
    eta_AB: float
    eta_m: float
    P0_over_P9: float
    Tt4: float  # Rankine
    Tt7: float  # Rankine, afterburner exit
    pi_c: float
    pi_f: float
    M6: float  # core Mach number at mixer entrance -- a DESIGN CHOICE,
    # confirmed as a required input by Example 7-10 (M6 = 0.4 given there),
    # not something derived. Missed in the first draft of this module.
    afterburner_on: bool = False
    g_c: float = 32.174
    # --- Secondary flows (all default to zero, which reproduces the
    # validated Sec. 7-6 equations exactly) ---
    bleed_fraction: float = 0.0  # customer bleed, fraction of core air, taken at station 3
    cooling_fraction: float = 0.0  # turbine cooling air, fraction of core air,
    # taken at station 3, bypasses the burner and re-mixes at turbine inlet (4.1)
    power_extraction_hp: float = 0.0  # shaft power taken from the spool
    airflow_lbm_per_sec: float | None = None  # needed only when power_extraction_hp > 0
    # --- Duct and nozzle losses the book's cycle treats as ideal (the defaults
    # here reproduce Sec. 7-6; design.DEFAULT_ASSUMPTIONS sets the cited values) ---
    bypass_duct_loss: float = 0.0  # dPt/Pt, station 13 to 16
    core_duct_loss: float = 0.0  # dPt/Pt, station 5 to 6
    nozzle_cfg: float = 1.0  # gross thrust coefficient


@dataclass
class CycleOutputs:
    F_over_m0: float  # specific thrust, lbf/(lbm/sec)
    f: float
    f_AB: float
    f_O: float
    S: float  # TSFC, (lbm/hr)/lbf
    alpha: float  # bypass ratio (derived, not input, for this cycle type)
    eta_T: float
    eta_P: float
    eta_O: float
    eta_c: float
    eta_t: float
    tau_c: float
    tau_f: float
    tau_t: float
    M16: float
    M6A: float
    # --- Extended outputs (station data, flows) ---
    Tt4_1: float = 0.0  # turbine rotor inlet temperature after cooling air mixes in, deg R
    pi_t: float = 0.0
    tau_M: float = 0.0
    pi_M: float = 0.0
    M9: float = 0.0
    V9_over_a0: float = 0.0
    a0: float = 0.0  # ft/s
    stations: dict = None  # {station: (Tt/T0, Pt/P0)}
    flows: dict = None  # per unit total inlet airflow
    exit_mass_ratio: float = 1.0
    gamma9: float = 0.0
    cp9: float = 0.0  # Btu/(lbm R)
    cp6A: float = 0.0
    Pt9_over_P9: float = 0.0


_BTU_TO_FTLBF = 778.16  # verified against Example 7-6's own worked arithmetic:
# Rc = (gc-1)/gc * (cpc * 778.16) = 53.36 ft*lbf/(lbm*R), matching the book exactly.
_SEC_TO_HR = 3600  # verified against Example 7-6's S formula, which explicitly
# multiplies by 3600 to convert (lbm/sec)/lbf to the conventional (lbm/hr)/lbf.


def _R_from_gamma_cp(gamma: float, cp: float) -> float:
    """Eq. (7-95a)/(7-95b)/(7-95c): R = (gamma-1)/gamma * cp.

    cp is given in Btu/(lbm*R); R must come out in ft*lbf/(lbm*R) for the
    rest of the equations (a0, thrust, etc.) to be dimensionally correct.
    The original version of this function OMITTED the Btu->ft*lbf
    conversion entirely, producing an R ~11000x too small and a nonsense
    speed of sound (34.7 ft/sec instead of the correct ~968 ft/sec) --
    caught by comparing against Example 7-6's own worked numbers.
    """
    return (gamma - 1) / gamma * cp * _BTU_TO_FTLBF


def _mfp(M: float, gamma: float, R: float, gc: float) -> float:
    """Mass flow parameter, Eq. (3-13)."""
    return (M * sqrt(gamma * gc / R)) / (
        (1 + (gamma - 1) / 2 * M**2) ** ((gamma + 1) / (2 * (gamma - 1)))
    )


def run_on_design_cycle(inp: CycleInputs) -> CycleOutputs:
    """Direct implementation of Eqs. (7-95a)-(7-95ax)."""
    gc = inp.g_c

    R_c = _R_from_gamma_cp(inp.gamma_c, inp.cp_c)
    R_t = _R_from_gamma_cp(inp.gamma_t, inp.cp_t)
    R_AB = _R_from_gamma_cp(inp.gamma_AB, inp.cp_AB)

    a0 = sqrt(inp.gamma_c * R_c * gc * inp.T0)
    V0 = a0 * inp.M0

    tau_r = 1 + (inp.gamma_c - 1) / 2 * inp.M0**2
    pi_r = tau_r ** (inp.gamma_c / (inp.gamma_c - 1))
    eta_r = 1.0 if inp.M0 <= 1 else 1 - 0.075 * (inp.M0 - 1) ** 1.35
    pi_d = inp.pi_d_max * eta_r

    tau_lambda = inp.cp_t * inp.Tt4 / (inp.cp_c * inp.T0)
    tau_lambda_AB = inp.cp_AB * inp.Tt7 / (inp.cp_c * inp.T0)

    tau_c = inp.pi_c ** ((inp.gamma_c - 1) / (inp.gamma_c * inp.e_c))
    eta_c = (inp.pi_c ** ((inp.gamma_c - 1) / inp.gamma_c) - 1) / (tau_c - 1)

    f = (tau_lambda - tau_r * tau_c) / (
        inp.eta_b * inp.h_PR / (inp.cp_c * inp.T0) - tau_lambda
    )

    beta, eps = inp.bleed_fraction, inp.cooling_fraction
    if beta < 0 or eps < 0 or beta + eps >= 1:
        raise ValueError("bleed and cooling fractions must be >= 0 and sum to < 1")
    f_core = (1 - beta - eps) * f  # fuel per unit core air
    m41 = 1 - beta + f_core  # gas through the turbine, per unit core air
    Tt3 = inp.T0 * tau_r * tau_c
    Tt4_1 = (
        (1 - beta - eps + f_core) * inp.cp_t * inp.Tt4 + eps * inp.cp_c * Tt3
    ) / (m41 * inp.cp_t)
    tau_lambda_41 = inp.cp_t * Tt4_1 / (inp.cp_c * inp.T0)
    if inp.power_extraction_hp > 0:
        if not inp.airflow_lbm_per_sec:
            raise ValueError("airflow_lbm_per_sec is required when power_extraction_hp > 0")
        p_hat = (inp.power_extraction_hp * 550.0 / _BTU_TO_FTLBF) / (
            inp.airflow_lbm_per_sec * inp.cp_c * inp.T0
        )
    else:
        p_hat = 0.0

    tau_f = inp.pi_f ** ((inp.gamma_c - 1) / (inp.gamma_c * inp.e_f))
    eta_f = (inp.pi_f ** ((inp.gamma_c - 1) / inp.gamma_c) - 1) / (tau_f - 1)

    # Duct pressure ratios. The mixer match is Pt6 = Pt16, i.e. after the ducts;
    # with no duct losses this is the book's Pt5 = Pt13.
    pi_byp, pi_core = 1 - inp.bypass_duct_loss, 1 - inp.core_duct_loss
    pressure_match_term = 1 - (inp.pi_f * pi_byp / (inp.pi_c * inp.pi_b * pi_core)) ** (
        (inp.gamma_t - 1) * inp.e_t / inp.gamma_t
    )
    # Spool power balance per unit core air (divided by cp_c*T0). With no
    # bleed, cooling or power extraction this is exactly Eq. (7-95r):
    # alpha = [eta_m(1+f)(tau_lambda/tau_r)(1-tau_t) - (tau_c-1)]/(tau_f-1),
    # where 1 - tau_t comes from the station 6/16 pressure match.
    tau_t = 1 - pressure_match_term
    alpha = (
        inp.eta_m * m41 * tau_lambda_41 * pressure_match_term
        - tau_r * (tau_c - 1)
        - p_hat
    ) / (tau_r * (tau_f - 1) + p_hat)
    pi_t = tau_t ** (inp.gamma_t / ((inp.gamma_t - 1) * inp.e_t))
    eta_t = (1 - tau_t) / (1 - tau_t ** (1 / inp.e_t))

    # ---- Mixer (Eqs. 7-95v - 7-95aj) ----
    # BUG FIX: Eq. (7-95v) is Pt16/Pt6 = pi_f/(pi_c*pi_b*pi_t) -- the pi_t
    # term was originally missing here, which caused a math domain error
    # (negative value inside sqrt for M16) during the first smoke test.
    Pt16_over_Pt6 = inp.pi_f * pi_byp / (inp.pi_c * inp.pi_b * pi_t * pi_core)

    M16 = sqrt(
        2
        / (inp.gamma_c - 1)
        * (
            (
                Pt16_over_Pt6
                * (1 + (inp.gamma_t - 1) / 2 * inp.M6**2) ** (inp.gamma_t / (inp.gamma_t - 1))
            )
            ** ((inp.gamma_c - 1) / inp.gamma_c)
            - 1
        )
    )

    alpha_prime = alpha / m41
    cp_6A = (inp.cp_t + alpha_prime * inp.cp_c) / (1 + alpha_prime)
    R_6A = (R_t + alpha_prime * R_c) / (1 + alpha_prime)
    # BUG FIX: gamma_6A = cp/(cp - R) requires cp and R in the SAME units.
    # cp_6A here is in Btu/(lbm*R); R_6A is in ft*lbf/(lbm*R) (since R_t,
    # R_c already went through the 778.16 conversion). Mixing them
    # directly gave gamma_6A = -0.0049 (nonsense) instead of a value
    # between gamma_t and gamma_c. Fix: convert cp_6A to ft*lbf units
    # for this one formula, matching R_6A's units.
    gamma_6A = (cp_6A * _BTU_TO_FTLBF) / (cp_6A * _BTU_TO_FTLBF - R_6A)

    Tt16_over_Tt6 = (inp.T0 * tau_r * tau_f) / (Tt4_1 * tau_t)
    tau_M = (
        (inp.cp_t / cp_6A)
        * (1 + alpha_prime * (inp.cp_c / inp.cp_t) * Tt16_over_Tt6)
        / (1 + alpha_prime)
    )

    phi_M6 = (inp.M6**2 * (1 + (inp.gamma_t - 1) / 2 * inp.M6**2)) / (
        1 + inp.gamma_t * inp.M6**2
    ) ** 2
    phi_M16 = (M16**2 * (1 + (inp.gamma_c - 1) / 2 * M16**2)) / (
        1 + inp.gamma_c * M16**2
    ) ** 2

    inner_term = 1 / sqrt(phi_M6) + alpha_prime * sqrt(
        (R_c * inp.gamma_t) / (R_t * inp.gamma_c) * Tt16_over_Tt6 / phi_M16
    )
    Phi = (
        ((1 + alpha_prime) / inner_term) ** 2
        * (R_6A * inp.gamma_t) / (R_t * gamma_6A)
        * tau_M
    )

    M6A = sqrt(
        (2 * Phi) / (1 - 2 * gamma_6A * Phi + sqrt(1 - 2 * (gamma_6A + 1) * Phi))
    )

    A16_over_A6 = (alpha_prime * sqrt(Tt16_over_Tt6)) / (
        (M16 / inp.M6)
        * sqrt(
            (inp.gamma_c * R_c) / (inp.gamma_t * R_t)
            * (1 + (inp.gamma_c - 1) / 2 * M16**2)
            / (1 + (inp.gamma_t - 1) / 2 * inp.M6**2)
        )
    )

    pi_M_ideal = (
        (1 + alpha_prime) * sqrt(tau_M) / (1 + A16_over_A6)
    ) * (
        _mfp(inp.M6, inp.gamma_t, R_t, gc) / _mfp(M6A, gamma_6A, R_6A, gc)
    )
    pi_M = inp.pi_M_max * pi_M_ideal

    # ---- Nozzle / afterburner (7-95ak - 7-95au) ----
    Pt9_over_P9 = inp.P0_over_P9 * pi_r * pi_d * inp.pi_c * inp.pi_b * pi_t * pi_core * pi_M

    if not inp.afterburner_on:
        Pt9_over_P9 = Pt9_over_P9 * inp.pi_n
        cp9, R9, gamma9 = cp_6A, R_6A, gamma_6A
        f_AB = 0.0
        T9_over_T0 = (Tt4_1 * tau_t * tau_M / inp.T0) / (
            Pt9_over_P9 ** ((gamma9 - 1) / gamma9)
        )
    else:
        Pt9_over_P9 = Pt9_over_P9 * inp.pi_AB * inp.pi_n
        cp9, R9, gamma9 = inp.cp_AB, R_AB, inp.gamma_AB
        f_AB = ((m41 + alpha) / (1 + alpha)) * (
            tau_lambda_AB - (cp_6A / inp.cp_t) * tau_lambda_41 * tau_t * tau_M
        ) / (inp.eta_AB * inp.h_PR / (inp.cp_c * inp.T0) - tau_lambda_AB)
        T9_over_T0 = (inp.Tt7 / inp.T0) / (
            Pt9_over_P9 ** ((gamma9 - 1) / gamma9)
        )

    M9 = sqrt(2 / (gamma9 - 1) * (Pt9_over_P9 ** ((gamma9 - 1) / gamma9) - 1))
    V9_over_a0 = M9 * sqrt((gamma9 * R9 * T9_over_T0) / (inp.gamma_c * R_c))
    f_O = f_core / (1 + alpha) + f_AB
    m_exit = (m41 + alpha) / (1 + alpha) + f_AB  # = 1 - bleed/(1+alpha) + f_O

    # Cfg scales the gross thrust only, not the ram drag.
    F_over_m0 = (a0 / gc) * (
        inp.nozzle_cfg * (
            m_exit * V9_over_a0
            + m_exit * (R9 / R_c) * (T9_over_T0 / V9_over_a0) * (1 - inp.P0_over_P9) / inp.gamma_c
        )
        - inp.M0
    )
    # BUG FIX: S must be in (lbm/hr)/lbf, but f_O/(F/m0) alone gives
    # (lbm/sec)/lbf -- missing the 3600 sec->hr conversion. Confirmed
    # against Example 7-6's own arithmetic: S = 3600*0.02868/(9*18.02).
    S = _SEC_TO_HR * f_O / F_over_m0

    eta_P = (2 * gc * V0 * F_over_m0) / (
        a0**2 * (m_exit * V9_over_a0**2 - inp.M0**2)
    )
    # BUG FIX: h_PR must be converted Btu->ft*lbf here too (same 778.16
    # factor as R), confirmed against Example 7-6's own worked line:
    # "...2*32.174*0.02868*18400*778.16..." -- the *778.16 is explicit
    # in the book and was missing here, which produced eta_T > 1
    # (368.7, an impossible efficiency value) before this fix.
    eta_T = (a0**2 * (m_exit * V9_over_a0**2 - inp.M0**2)) / (
        2 * gc * f_O * inp.h_PR * _BTU_TO_FTLBF
    )
    eta_O = eta_P * eta_T

    # ---- Station total temperatures and pressures, as ratios to T0 and P0 ----
    tt5 = Tt4_1 / inp.T0 * tau_t
    pt3 = pi_r * pi_d * inp.pi_c
    pt5 = pt3 * inp.pi_b * pi_t
    pt6 = pt5 * pi_core
    tt6A = tt5 * tau_M
    pt6A = pt6 * pi_M
    tt7 = inp.Tt7 / inp.T0 if inp.afterburner_on else tt6A
    pt7 = pt6A * inp.pi_AB if inp.afterburner_on else pt6A
    # Station numbers follow SAE AS755. Mattingly's 4.1 is 41 and 6A is 64.
    stations = {
        "0": (tau_r, pi_r),
        "2": (tau_r, pi_r * pi_d),
        "13": (tau_r * tau_f, pi_r * pi_d * inp.pi_f),
        "16": (tau_r * tau_f, pi_r * pi_d * inp.pi_f * pi_byp),
        "3": (tau_r * tau_c, pt3),
        "4": (inp.Tt4 / inp.T0, pt3 * inp.pi_b),
        "41": (Tt4_1 / inp.T0, pt3 * inp.pi_b),
        "5": (tt5, pt5),
        "6": (tt5, pt6),
        "64": (tt6A, pt6A),
        "7": (tt7, pt7),
        "8": (tt7, pt7 * inp.pi_n),
        "9": (tt7, pt7 * inp.pi_n),
    }
    flows = {
        "core": 1 / (1 + alpha),
        "bypass": alpha / (1 + alpha),
        "fuel_main": f_core / (1 + alpha),
        "fuel_afterburner": f_AB,
        "bleed": beta / (1 + alpha),
        "cooling": eps / (1 + alpha),
        "exit": m_exit,
    }

    return CycleOutputs(
        F_over_m0=F_over_m0, f=f, f_AB=f_AB, f_O=f_O, S=S, alpha=alpha,
        eta_T=eta_T, eta_P=eta_P, eta_O=eta_O, eta_c=eta_c, eta_t=eta_t,
        tau_c=tau_c, tau_f=tau_f, tau_t=tau_t, M16=M16, M6A=M6A,
        Tt4_1=Tt4_1, pi_t=pi_t, tau_M=tau_M, pi_M=pi_M, M9=M9,
        V9_over_a0=V9_over_a0, a0=a0, stations=stations, flows=flows,
        exit_mass_ratio=m_exit, gamma9=gamma9, cp9=cp9, cp6A=cp_6A, Pt9_over_P9=Pt9_over_P9,
    )
