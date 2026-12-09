"""Tests for the design-level tools: atmosphere, secondary flows, station
data, requirement checks with engine sizing, flowpath, weight, sensitivity."""

import json
from pathlib import Path

import pytest

from src.app.atmosphere import standard_atmosphere
from src.app.design import (
    DEFAULT_SENSITIVITY,
    assumptions_with,
    cycle,
    evaluate_design,
    evaluate_requirements,
    flowpath,
    parse_power_setting,
    raymer_weight,
    resolve_condition,
    sensitivity,
    station_table,
)

POINTS = json.loads(Path(__file__).parents[1].joinpath("data/guarantee_table.json").read_text())
POINTS = POINTS["guarantee_points"] if isinstance(POINTS, dict) else POINTS
DESIGN = {"M0": 0.9, "altitude_ft": 36000, "Tt4": 3200, "Tt7": 3600, "pi_c": 25, "pi_f": 4.5}


def test_atmosphere_sea_level_and_tropopause():
    sl = standard_atmosphere(0)
    assert sl["T0_R"] == pytest.approx(518.67, abs=0.01)
    assert sl["P0_psia"] == pytest.approx(14.696, abs=0.001)
    hi = standard_atmosphere(36000)
    assert hi["T0_R"] == pytest.approx(390.5, abs=0.5)
    assert hi["P0_psia"] == pytest.approx(3.306, abs=0.01)
    strat = standard_atmosphere(65000)
    assert strat["T0_R"] == pytest.approx(389.97, abs=0.5)  # isothermal layer


def test_hot_day_shifts_temperature_only():
    std, hot = standard_atmosphere(0), standard_atmosphere(0, 40)
    assert hot["T0_R"] - std["T0_R"] == pytest.approx(40)
    assert hot["P0_psia"] == pytest.approx(std["P0_psia"])


def test_zero_secondary_flows_reproduce_validated_cycle():
    # Dec 4 production run, pi_c 25, pi_f 4.5, AB on, T0 390 R
    a = assumptions_with(None)
    out = cycle(resolve_condition(0.9, None, 390.0), 3200, 3600, 25, 4.5, True, a)
    assert out.F_over_m0 == pytest.approx(115.5647, rel=1e-5)
    assert out.S == pytest.approx(1.78926, rel=1e-5)


def test_cooling_air_dilutes_turbine_inlet_and_costs_performance():
    cond = resolve_condition(0.9, 36000, None)
    base = cycle(cond, 3200, 3600, 25, 4.5, False, assumptions_with(None))
    cooled = cycle(cond, 3200, 3600, 25, 4.5, False, assumptions_with({"cooling_fraction": 0.1}))
    assert cooled.Tt4_1 < 3200
    assert cooled.alpha < base.alpha


def test_stations_are_consistent():
    a = assumptions_with(None)
    cond = resolve_condition(0.9, 36000, None)
    out = cycle(cond, 3200, 3600, 25, 4.5, True, a)
    st = {r["station"]: r for r in station_table(out, cond, 100.0, a, True)}
    assert st["4"]["Tt_R"] == pytest.approx(3200)
    assert st["7"]["Tt_R"] == pytest.approx(3600)
    # mixer pressure match: Pt5 = Pt13
    assert st["5"]["Pt_psia"] == pytest.approx(st["13"]["Pt_psia"])
    assert st["3"]["Pt_psia"] / st["2"]["Pt_psia"] == pytest.approx(25)
    assert all(r["area_ft2"] is None or r["area_ft2"] > 0 for r in st.values())


def test_power_setting_parsing():
    assert parse_power_setting("Maximum augmented (Std +40 F)") == {
        "afterburner_on": True, "throttle_to_thrust": False, "delta_T_F": 40.0}
    p = parse_power_setting("Partial nonaugmented")
    assert not p["afterburner_on"] and p["throttle_to_thrust"]
    assert parse_power_setting("Maximum augmented (Std +10 C)")["delta_T_F"] == pytest.approx(18)


def test_sizing_meets_the_sizing_point_exactly():
    a = assumptions_with(None)
    r = evaluate_requirements(POINTS, 3200, 3600, 25, 4.5, a, "size")
    sized = next(p for p in r["points"] if p["point_id"] == r["sizing_point"])
    assert sized["thrust_margin_pct"] == pytest.approx(0, abs=1e-6)
    full_power = [p for p in r["points"] if "error" not in p
                  and not parse_power_setting(p["power_setting"])["throttle_to_thrust"]]
    assert all(p["meets_thrust"] for p in full_power)


def test_partial_power_is_throttled_to_required_thrust():
    a = assumptions_with(None)
    r = evaluate_requirements(POINTS, 3200, 3600, 25, 4.5, a, "size")
    p = next(p for p in r["points"] if p["point_id"] == "partial_nonaugmented_36150_M0p85")
    assert p["condition"]["Tt4_R"] <= 3200


def test_flowpath_dimensions_scale_with_airflow():
    a = assumptions_with(None)
    cond = resolve_condition(0.9, 36000, None)
    out = cycle(cond, 3200, 3600, 25, 4.5, True, a)
    small = flowpath(out, cond, 50.0, a, True, 4.5)
    big = flowpath(out, cond, 200.0, a, True, 4.5)
    assert big["diameters_ft"]["fan_tip"] == pytest.approx(2 * small["diameters_ft"]["fan_tip"], rel=1e-6)
    assert small["stages"]["fan"] == 3  # pi_f 4.5 -> 3 stages, Table 9-6
    assert small["length_ft"] > 0


def test_raymer_weight_matches_hand_calculation():
    w = raymer_weight(30000, 2.0, 0.7, True)
    assert w["weight_lb"] == pytest.approx(0.063 * 30000**1.1 * 2**0.25 * 2.718281828**(-0.81 * 0.7), rel=1e-6)


def test_sensitivity_runs_for_default_changes():
    a = assumptions_with(None)
    cond = resolve_condition(0.9, 36000, None)
    rows = sensitivity(cond, 3200, 3600, 25, 4.5, False, a, 10000, 2.0, DEFAULT_SENSITIVITY, 50000)
    assert len(rows) == len(DEFAULT_SENSITIVITY)
    assert all("error" not in r for r in rows)


def test_evaluate_design_reports_violations_and_size():
    r = evaluate_design(DESIGN, 5000, POINTS, max_airflow=660)
    assert r["engine_size"]["corrected_airflow_lbm_per_sec"] > 0
    assert r["weight"]["engine_weight_lb"] > 0
    assert r["meets_all_requirements"] is False
    assert any("SFC" in v for v in r["violations"])


def test_size_limit_violation():
    r = evaluate_design(DESIGN, 5000, POINTS, max_airflow=100)
    assert any("exceeds limit" in v for v in r["violations"])
