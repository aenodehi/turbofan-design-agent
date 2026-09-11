"""
Tests for the on-design mixed-flow afterburning turbofan cycle analysis.

Validation strategy, and its honest limits:

  - There is no worked example in Mattingly's "Elements of Gas Turbine
    Propulsion" that is BOTH (a) mixed-flow, (b) single-spool, and (c)
    reports exact numeric outputs. Example 7-6 is separate-exhaust
    (wrong architecture); Example 8-10 is two-spool (wrong architecture).
  - Example 7-10/7-11 ARE the right architecture but report results as
    plotted figures, so the reference values below are read off charts
    and carry chart-reading uncertainty. They are therefore range checks
    and trend checks, NOT exact-value assertions.
  - Physical-plausibility invariants (efficiencies in (0,1), subsonic
    mixer Mach numbers, positive fuel/air ratio) are asserted exactly,
    since those must hold regardless of the reference source.

This is appropriate rigor for a CONCEPTUAL design tool. Higher-fidelity
validation would require the two-spool, variable-specific-heat method of
Mattingly/Heiser/Pratt "Aircraft Engine Design" Appendix H, which depends
on the FAIR gas-property subroutine (NASA CEA / Gordon-McBride data) not
published in that text. That is noted as future work.
"""

import pytest

from src.app.on_design_cycle import CycleInputs, run_on_design_cycle


def example_7_10_baseline(**overrides) -> CycleInputs:
    """Input set from Mattingly Example 7-10 (mixed-flow afterburning
    turbofan). Used as the baseline for Figs. 7-26 through 7-31."""
    base = dict(
        M0=0.9,
        T0=390.0,
        gamma_c=1.4,
        cp_c=0.240,
        gamma_t=1.3,
        cp_t=0.295,
        h_PR=18400.0,
        gamma_AB=1.3,
        cp_AB=0.295,
        pi_d_max=0.98,
        pi_b=0.96,
        pi_AB=0.94,
        pi_M_max=0.98,
        pi_n=0.98,
        e_c=0.90,
        e_f=0.89,
        e_t=0.91,
        eta_b=0.99,
        eta_AB=0.95,
        eta_m=0.99,
        P0_over_P9=1.0,
        Tt4=3000.0,
        Tt7=3600.0,
        pi_c=24.0,
        pi_f=3.5,
        M6=0.4,
        afterburner_on=False,
    )
    base.update(overrides)
    return CycleInputs(**base)


# --------------------------------------------------------------------
# Physical plausibility invariants - these must hold unconditionally
# --------------------------------------------------------------------


def test_efficiencies_are_physical():
    out = run_on_design_cycle(example_7_10_baseline())
    for name, value in [
        ("eta_c", out.eta_c),
        ("eta_t", out.eta_t),
        ("eta_P", out.eta_P),
        ("eta_T", out.eta_T),
        ("eta_O", out.eta_O),
    ]:
        assert 0.0 < value < 1.0, f"{name}={value} is not a physical efficiency"


def test_mixer_mach_numbers_are_subsonic():
    """The mixer analysis assumes subsonic flow at stations 16 and 6A."""
    out = run_on_design_cycle(example_7_10_baseline())
    assert 0.0 < out.M16 < 1.0, f"M16={out.M16} must be subsonic"
    assert 0.0 < out.M6A < 1.0, f"M6A={out.M6A} must be subsonic"


def test_fuel_air_ratio_is_reasonable():
    """Hydrocarbon fuel/air ratios sit well below stoichiometric (~0.067)."""
    out = run_on_design_cycle(example_7_10_baseline())
    assert 0.01 < out.f < 0.067, f"f={out.f} outside plausible range"


def test_bypass_ratio_is_positive():
    """A negative bypass ratio would mean the power balance failed."""
    out = run_on_design_cycle(example_7_10_baseline())
    assert out.alpha > 0, f"alpha={out.alpha} must be positive"


def test_afterburner_off_gives_zero_ab_fuel():
    out = run_on_design_cycle(example_7_10_baseline(afterburner_on=False))
    assert out.f_AB == 0.0


# --------------------------------------------------------------------
# Reference range checks (chart-read, hence loose tolerances)
# --------------------------------------------------------------------


def test_specific_thrust_in_reference_range():
    """Fig. 7-26 (no afterburner), pi_c=24, pi_f=3.5, M0=0.9.

    Chart-read reference range, NOT an exact book value.
    """
    out = run_on_design_cycle(example_7_10_baseline())
    assert 40.0 < out.F_over_m0 < 75.0, f"F/m0={out.F_over_m0}"


def test_tsfc_in_reference_range():
    """Fig. 7-27 (no afterburner), same conditions. Chart-read range."""
    out = run_on_design_cycle(example_7_10_baseline())
    assert 0.6 < out.S < 1.0, f"S={out.S}"


# --------------------------------------------------------------------
# Trend checks - Example 7-11 states these directionally/quantitatively
# --------------------------------------------------------------------


def test_higher_Tt4_increases_bypass_ratio():
    """Example 7-11: bypass ratio rises substantially (~1.3 -> ~3.1)
    with Tt4 for the mixed-flow turbofan. This is the PRIMARY effect of
    raising Tt4 in this architecture.

    NOTE: Example 7-11 also quotes a ~42% specific-thrust increase, but
    explicitly AT CONSTANT alpha = 1.5. In this module alpha is an OUTPUT
    (derived from the spool power balance and the station-6/16 pressure
    match), not an input, so that constant-alpha condition cannot be
    reproduced here. With alpha free, the extra core power goes into
    driving more bypass flow instead, and specific thrust stays roughly
    flat or dips slightly. That is consistent physics, not a defect --
    but it means the book's 42% figure is NOT a valid assertion for this
    function, and a test asserting it would be testing the wrong thing.
    """
    low = run_on_design_cycle(example_7_10_baseline(Tt4=3000.0))
    high = run_on_design_cycle(example_7_10_baseline(Tt4=4000.0))
    assert high.alpha > low.alpha
    # sanity: the rise should be substantial, matching the book's ~2.4x
    assert high.alpha > 1.5 * low.alpha


def test_higher_flight_mach_reduces_bypass_ratio():
    """With alpha free to vary, raising flight Mach number REDUCES the
    achievable bypass ratio: higher ram compression raises tau_r, which
    leaves less surplus turbine power (relative to compressor demand)
    available to drive bypass flow.

    NOTE: Fig. 7-14a shows specific thrust vs M0, but each curve there is
    drawn at a FIXED alpha. Since alpha is an output of this function,
    that figure is not a valid direct comparison -- same reasoning as the
    Tt4 test above.
    """
    slow = run_on_design_cycle(example_7_10_baseline(M0=0.6))
    fast = run_on_design_cycle(example_7_10_baseline(M0=1.2))
    assert fast.alpha < slow.alpha


def test_afterburner_increases_thrust_and_fuel_flow():
    """Turning on the afterburner must raise both specific thrust and
    overall fuel/air ratio - the defining tradeoff of augmentation."""
    dry = run_on_design_cycle(example_7_10_baseline(afterburner_on=False))
    wet = run_on_design_cycle(example_7_10_baseline(afterburner_on=True))
    assert wet.F_over_m0 > dry.F_over_m0
    assert wet.f_O > dry.f_O
    assert wet.f_AB > 0.0


def test_higher_flight_mach_increases_tsfc():
    """Thrust specific fuel consumption rises with flight Mach number --
    standard turbofan behavior, matching the trend of Fig. 7-14b.
    """
    slow = run_on_design_cycle(example_7_10_baseline(M0=0.6))
    fast = run_on_design_cycle(example_7_10_baseline(M0=1.2))
    assert fast.S > slow.S


# --------------------------------------------------------------------
# Regression guards for bugs actually found during development
# --------------------------------------------------------------------


def test_speed_of_sound_units_regression():
    """Regression guard: an early version omitted the Btu->ft*lbf
    conversion (778.16) in R, producing a0 ~ 34.7 ft/sec instead of
    ~968 ft/sec. Specific thrust collapsed to ~1.7 as a result.

    Anchored to Example 7-6's own arithmetic: a0 = 968.2 ft/sec at
    T0 = 390 R with gamma_c = 1.4, cp_c = 0.240.
    """
    out = run_on_design_cycle(example_7_10_baseline(T0=390.0))
    # F/m0 collapsing below ~10 is the signature of this bug returning.
    assert out.F_over_m0 > 10.0


def test_gamma_6A_units_regression():
    """Regression guard: gamma_6A = cp/(cp - R) requires cp and R in the
    same units. Mixing Btu and ft*lbf gave gamma_6A = -0.0049, which
    propagated to a negative Phi and a math domain error in M6A.
    If M6A computes at all and is subsonic, the units are consistent.
    """
    out = run_on_design_cycle(example_7_10_baseline())
    assert 0.0 < out.M6A < 1.0


def test_tsfc_hour_conversion_regression():
    """Regression guard: S must be in (lbm/hr)/lbf. Omitting the 3600
    sec->hr factor gave S ~ 0.0002 instead of ~0.86.
    """
    out = run_on_design_cycle(example_7_10_baseline())
    assert out.S > 0.1, f"S={out.S} suggests the 3600 factor is missing"
