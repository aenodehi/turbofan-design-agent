"""Tests for the pyCycle design-point model (about 1 minute)."""

import importlib.util
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from src.app.model import REFERENCE, run_design_point  # noqa: E402
from src.schemas import PyCycleDesignRequest  # noqa: E402

BASE = dict(REFERENCE, afterburner_on=False, airflow_lbm_per_sec=None)


@pytest.fixture(scope="module")
def ref():
    return run_design_point(dict(BASE))


def _sizing_design():
    """Import Engine_Sizing_Agent's design module under another package name."""
    root = HERE.parent / "Engine_Sizing_Agent" / "src"
    if not root.exists():
        pytest.skip("Engine_Sizing_Agent not present")
    spec = importlib.util.spec_from_file_location(
        "sizing_src", root / "__init__.py", submodule_search_locations=[str(root)])
    mod = importlib.util.module_from_spec(spec)
    sys.modules["sizing_src"] = mod
    spec.loader.exec_module(mod)
    return importlib.import_module("sizing_src.app.design")


def test_balances_hold(ref):
    assert ref["net_thrust_lbf"] == pytest.approx(5000.0, rel=1e-3)
    assert ref["Tt4_R"] == pytest.approx(3200.0, abs=1.0)
    assert ref["polytropic_efficiencies"] == pytest.approx(
        {"fan": 0.89, "hpc": 0.90, "hpt": 0.91, "lpt": 0.91}, abs=5e-4)
    assert ref["overall_pressure_ratio"] == pytest.approx(24.0, rel=1e-3)          # Pt3/Pt2 = pi_c


def test_mass_balance(ref):
    m = ref["mass_flows_lbm_per_sec"]
    assert m["core"] + m["bypass"] == pytest.approx(ref["airflow_lbm_per_sec"], rel=1e-4)
    fuel_ideal = ref["fuel_flow_lbm_per_sec"] * 0.99            # exit flow carries the burned fuel
    assert m["exit"] == pytest.approx(ref["airflow_lbm_per_sec"] - m["bleed"] + fuel_ideal, rel=1e-3)


def test_regression_reference(ref):
    # Pinned results for the reference case (NASA-example losses); a change means the model changed.
    assert ref["airflow_lbm_per_sec"] == pytest.approx(108.675, rel=2e-3)
    assert ref["bypass_ratio"] == pytest.approx(2.4209, rel=2e-3)
    assert ref["tsfc"] == pytest.approx(0.7394, rel=2e-3)


def test_airflow_mode_scales(ref):
    r = run_design_point(dict(BASE, required_thrust_lbf=None, airflow_lbm_per_sec=100.0))
    assert r["specific_thrust"] == pytest.approx(ref["specific_thrust"], rel=1e-3)
    assert r["net_thrust_lbf"] == pytest.approx(100.0 * ref["specific_thrust"], rel=1e-3)


def test_afterburner_raises_thrust_and_sfc(ref):
    r = run_design_point(dict(BASE, afterburner_on=True))
    assert r["specific_thrust"] > 2.0 * ref["specific_thrust"]
    assert r["tsfc"] > 2.0 * ref["tsfc"]
    assert r["Tt7_R"] == pytest.approx(3600.0, abs=1.0)


def test_secondary_flows():
    r = run_design_point(dict(BASE, cooling_fraction=0.12, bleed_fraction=0.015, power_extraction_hp=200.0))
    m = r["mass_flows_lbm_per_sec"]
    assert m["cooling"] == pytest.approx(0.12 * m["core"], rel=1e-3)
    assert m["bleed"] == pytest.approx(0.015 * m["core"], rel=1e-3)


def test_static_and_supersonic_converge():
    for case in (dict(M0=0.0, altitude_ft=0.0, required_thrust_lbf=25000.0, afterburner_on=True),
                 dict(M0=1.6, altitude_ft=40000.0, required_thrust_lbf=12000.0, afterburner_on=True)):
        r = run_design_point(dict(BASE, **case))
        assert r["net_thrust_lbf"] == pytest.approx(case["required_thrust_lbf"], rel=1e-3)


def test_non_physical_is_reported():
    with pytest.raises(ValueError, match="non-physical"):
        run_design_point(dict(BASE, pi_c=8.0, pi_f=6.0, Tt4=2400.0))


def test_schema_needs_exactly_one_size():
    with pytest.raises(ValueError):
        PyCycleDesignRequest(M0=0.9, altitude_ft=36000, Tt4=3200, pi_c=24, pi_f=3.5)
    with pytest.raises(ValueError):
        PyCycleDesignRequest(M0=0.9, altitude_ft=36000, Tt4=3200, pi_c=24, pi_f=3.5,
                             required_thrust_lbf=5000, airflow_lbm_per_sec=100)


def test_cross_check_with_basic_model(ref):
    """Same design in both models: thrust and BPR close, TSFC lower with real gas."""
    D = _sizing_design()
    cond = D.resolve_condition(0.9, 36000, None, 0.0)
    o = D.cycle(cond, 3200.0, 3600.0, 24.0, 3.5, False, D.assumptions_with(None))
    assert ref["specific_thrust"] == pytest.approx(o.F_over_m0, rel=0.05)
    assert ref["bypass_ratio"] == pytest.approx(o.alpha, rel=0.10)
    assert 0.80 * o.S < ref["tsfc"] < 0.95 * o.S


def test_reference_starts_from_saved_state_even_with_bad_guesses(monkeypatch):
    """The instance's CPU once made the guess-based start fail; the shipped
    converged states (tools/make_ref_states.py) must not depend on guesses."""
    from src.app import model as M
    orig = M._guesses

    def bad(p, inp, scale, ab_on, by_thrust):
        orig(p, inp, scale, ab_on, by_thrust)
        p["mixer.balance.P_tot"] = 400.0
        p["balance.hpt_PR"] = 11.0

    monkeypatch.setattr(M, "_guesses", bad)
    monkeypatch.setattr(M, "_slots", {})
    for key in [(True, False, "CEA"), (False, True, "CEA"), (False, False, "TABULAR")]:
        assert M._slot(*key).state is not None
