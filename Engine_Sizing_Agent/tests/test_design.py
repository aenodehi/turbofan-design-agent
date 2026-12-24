"""Tests for the design-level tools: atmosphere, secondary flows, station
data, requirement checks with engine sizing, flowpath, weight, sensitivity."""

import json
from pathlib import Path

import pytest

import src.app.design as D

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


IDEAL = {"bypass_duct_loss": 0.0, "core_duct_loss": 0.0, "nozzle_cfg": 1.0}


def test_zero_secondary_flows_reproduce_validated_cycle():
    # Dec 4 production run, pi_c 25, pi_f 4.5, AB on, T0 390 R
    # (textbook cycle: no duct losses, ideal nozzle coefficient)
    a = assumptions_with(IDEAL)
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
    # mixer pressure match after the ducts: Pt6 = Pt16
    assert st["6"]["Pt_psia"] == pytest.approx(st["16"]["Pt_psia"])
    assert st["16"]["Pt_psia"] == pytest.approx(st["13"]["Pt_psia"] * (1 - 0.0107))
    # SAE AS755 numbers; corrected flow is actual flow referred to sea-level static
    assert list(st) == ["0", "2", "13", "16", "3", "4", "41", "5", "6", "64", "7", "8", "9"]
    s2 = st["2"]
    assert s2["corrected_flow_lbm_per_sec"] == pytest.approx(
        100.0 * (s2["Tt_R"] / 518.67) ** 0.5 / (s2["Pt_psia"] / 14.696))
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


# --- realism, conservation, margins, uncertainty -------------------------

_GP = [{"point_id": "cruise", "mach": 0.85, "altitude_ft": 36150, "power_setting": "Max dry",
        "min_net_thrust_lbf": 5000, "max_sfc": 1.1},
       {"point_id": "takeoff", "mach": 0, "altitude_ft": 0, "power_setting": "Max AB",
        "min_net_thrust_lbf": 25000}]
_D = {"M0": 0.85, "altitude_ft": 36150, "Tt4": 3200, "Tt7": 3600, "pi_c": 24, "pi_f": 3.8,
      "afterburner_on": False}


def test_conservation_closes_with_bleed_cooling_power():
    d = dict(_D, assumptions={"bleed_fraction": 0.01, "cooling_fraction": 0.05, "power_extraction_hp": 200})
    r = D.evaluate_design(d, 5000, _GP)
    assert r["conservation"]["all_ok"]
    assert max(c["residual"] for c in r["conservation"]["checks"]) < 1e-10
    assert len(r["conservation"]["checks"]) == 7


def test_realism_limits_off_by_default_and_flag_when_set():
    off = D.evaluate_design(dict(_D, pi_c=40, pi_f=5), 5000, _GP)
    assert not any("Tt3" in v or "Pt3" in v for v in off["violations"])
    assert off["realism"]["sea_level_static_max"]["Tt3_R"] > 1600  # still reported
    r = D.evaluate_design(dict(_D, pi_c=40, pi_f=5), 5000, _GP, limits={"Tt3_max_R": 1600})
    assert not r["meets_all_requirements"]
    assert any("Tt3" in v for v in r["violations"])
    with pytest.raises(ValueError):
        D.limits_with({"bogus": 1})


def test_nozzle_area_ratio_is_isentropic():
    assert D._area_ratio(1.0, 1.4) == 1.0
    assert abs(D._area_ratio(2.0, 1.4) - 1.6875) < 1e-3


def test_design_margin_grows_engine_and_can_fail_sfc():
    base = D.evaluate_design(_D, 5000, _GP)
    m = D.evaluate_design(_D, 5000, _GP, margins={"thrust_pct": 5})
    assert m["engine_size"]["corrected_airflow_lbm_per_sec"] > base["engine_size"]["corrected_airflow_lbm_per_sec"]
    tight = [dict(_GP[0], max_sfc=base["requirements"]["points"][0]["tsfc"] * 1.01), _GP[1]]
    assert D.evaluate_design(_D, 5000, tight)["meets_all_requirements"]
    assert not D.evaluate_design(_D, 5000, tight, margins={"sfc_pct": 3})["meets_all_requirements"]


def test_uncertainty_is_reproducible_and_bounded():
    u1 = D.uncertainty(_D, 5000, _GP, n_samples=60, seed=3)
    u2 = D.uncertainty(_D, 5000, _GP, n_samples=60, seed=3)
    assert u1 == u2
    assert 0 <= u1["probability_meets_all"] <= 1
    lo, mid, hi = u1["tsfc_p5_p50_p95"]
    assert lo <= mid <= hi


def test_constraint_map_finds_feasible_region_and_best_point():
    m = D.constraint_map(_D, [10, 40], [1.8, 6.0], 4, 5, 5000, _GP)
    assert m["n_points"] == 20 and 0 < m["n_feasible"] < 20
    b = m["best_feasible_on_grid"]
    r = D.evaluate_design(dict(_D, pi_c=b["pi_c"], pi_f=b["pi_f"], Tt4=b["Tt4"]), 5000, _GP)
    assert r["meets_all_requirements"]
    assert abs(r["performance"]["tsfc"] - b["objective"]) < 1e-4
    feas = [row for row in m["rows"] if str(row[3]).startswith("meets all")]
    assert all(row[4] >= b["objective"] - 1e-9 for row in feas)
    with pytest.raises(ValueError):
        D.constraint_map(_D, [10, 40], [1.8, 6.0], 25, 25, 5000, _GP, Tt4_values=[3000, 3100])


def test_design_space_is_enforced_when_given():
    space = {"pi_c": [10, 40], "pi_f": [1.8, 6.0], "Tt4_R": [2600, None]}
    out = D.evaluate_design(dict(_D, pi_c=45, pi_f=3.4), 5000, _GP, design_space=space)
    assert not out["meets_all_requirements"]
    assert any("pi_c 45 outside design space 10-40" in v for v in out["violations"])
    ok = D.evaluate_design(dict(_D, pi_c=40, pi_f=3.4), 5000, _GP, design_space=space)
    assert not any("design space" in v for v in ok["violations"])
    free = D.evaluate_design(dict(_D, pi_c=45, pi_f=3.4), 5000, _GP)  # no space given: not checked
    assert not any("design space" in v for v in free["violations"])
    m = D.constraint_map(_D, [10, 50], [1.8, 6.0], 5, 3, 5000, _GP, design_space=space)
    assert m["clamped_to_design_space"] and max(r[1] for r in m["rows"]) == 40


def test_map_advice_points_only_where_the_objective_improves():
    m = D.constraint_map(_D, [10, 40], [1.8, 6.0], 7, 9, 5000, _GP)
    b = m["best_feasible_on_grid"]
    assert "Better designs can lie only here" in m["next_step"] or "already the best" in m["next_step"]
    # every direction named must be one where the neighbour has a better objective
    for row in m["rows"]:
        if row[4] is not None and f"and {row[2]:g} (better" in m["next_step"] and row[1] == b["pi_c"]:
            assert row[4] < b["objective"]


def test_unequal_duct_losses_conserve_and_cost_thrust():
    cond = resolve_condition(0.9, 36000, None)
    ideal = assumptions_with(IDEAL)
    lossy = assumptions_with({"bypass_duct_loss": 0.06, "core_duct_loss": 0.01, "nozzle_cfg": 0.98})
    base = cycle(cond, 3200, 3600, 25, 4.5, False, ideal)
    out = cycle(cond, 3200, 3600, 25, 4.5, False, lossy)
    assert D.conservation(out, cond, lossy)["all_ok"]
    assert out.F_over_m0 < base.F_over_m0
    assert out.eta_O == pytest.approx(
        cond["M0"] * out.a0 * out.F_over_m0 / (out.f_O * lossy["h_PR"] * 778.16), rel=1e-6)


def test_cfg_scales_gross_thrust_only():
    cond = resolve_condition(0.9, 36000, None)
    f = {c: cycle(cond, 3200, 3600, 25, 4.5, False, assumptions_with(dict(IDEAL, nozzle_cfg=c))) for c in (1.0, 0.98)}
    ram = 0.9 * f[1.0].a0 / 32.174
    assert f[0.98].F_over_m0 + ram == pytest.approx(0.98 * (f[1.0].F_over_m0 + ram))


def test_egt_limit_is_optional_and_checked():
    free = D.evaluate_design(dict(_D, pi_c=30, pi_f=4), 5000, _GP)
    egt = free["performance"]["exhaust_gas_temperature_R"]
    assert egt == pytest.approx(next(s["Tt_R"] for s in free["stations"] if s["station"] == "5"))
    assert not any("EGT" in v for v in free["violations"])
    capped = D.evaluate_design(dict(_D, pi_c=30, pi_f=4), 5000, _GP, limits={"EGT_max_R": egt - 50})
    assert any(v.startswith("design point: EGT") for v in capped["violations"])
    assert not capped["meets_all_requirements"]
