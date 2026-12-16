"""Tests for the pyCycle off-design model (about 2-3 minutes)."""

import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from src.app.model import REFERENCE  # noqa: E402
from src.app.offdesign import parse_power_setting, run_off_design  # noqa: E402

DESIGN = dict(REFERENCE, M0=0.85, altitude_ft=36150.0, pi_c=30.0, pi_f=3.9, Tt4=3200.0, Tt7=3600.0,
              required_thrust_lbf=5000.0, airflow_lbm_per_sec=None, afterburner_on=False)
LIMITS = {"Tt3_max_R": 1700, "Pt3_max_psia": 600, "f_overall_max": 0.067, "nozzle_area_ratio_max": 3.0}
# The web app's default guarantee table (web_app/api/static/index.html, DEFAULT_GT).
TABLE = [
    {"point_id": "max_augmented_SL_std", "power_setting": "Maximum augmented", "altitude_ft": 0, "mach": 0.0, "min_net_thrust_lbf": 56740, "max_sfc": 1.83},
    {"point_id": "min_nonaugmented_SL_std", "power_setting": "Minimum nonaugmented", "altitude_ft": 0, "mach": 0.0, "min_net_thrust_lbf": 35490, "max_sfc": 0.75},
    {"point_id": "max_augmented_SL_hot", "power_setting": "Maximum augmented (Std +40 F)", "altitude_ft": 0, "mach": 0.0, "min_net_thrust_lbf": 49860, "max_sfc": 1.9},
    {"point_id": "max_nonaugmented_SL_hot", "power_setting": "Maximum nonaugmented (Std +40 F)", "altitude_ft": 0, "mach": 0.0, "min_net_thrust_lbf": 31180, "max_sfc": 0.76},
    {"point_id": "max_augmented_45k_M1p2", "power_setting": "Maximum augmented", "altitude_ft": 45000, "mach": 1.2, "min_net_thrust_lbf": 19630, "max_sfc": 1.9},
    {"point_id": "max_augmented_45k_M1p2_hot", "power_setting": "Maximum augmented (Std +10 C)", "altitude_ft": 45000, "mach": 1.2, "min_net_thrust_lbf": 18140, "max_sfc": 1.96},
    {"point_id": "partial_augmented_65k_M2p7", "power_setting": "Partial augmented", "altitude_ft": 65000, "mach": 2.7, "min_net_thrust_lbf": 15900, "max_sfc": 1.54},
    {"point_id": "partial_augmented_65k_M2p61_hot", "power_setting": "Partial augmented (Std +10 C)", "altitude_ft": 65000, "mach": 2.61, "min_net_thrust_lbf": 15000, "max_sfc": 1.63},
    {"point_id": "partial_nonaugmented_36150_M0p85", "power_setting": "Partial nonaugmented", "altitude_ft": 36150, "mach": 0.85, "min_net_thrust_lbf": 5000, "max_sfc": 1.06},
    {"point_id": "partial_nonaugmented_15k_M0p50", "power_setting": "Partial nonaugmented", "altitude_ft": 15000, "mach": 0.5, "min_net_thrust_lbf": 5000, "max_sfc": 1.09},
]


@pytest.fixture(scope="module")
def table_result():
    return run_off_design(dict(DESIGN), TABLE, LIMITS)


def test_power_setting_parsing_matches_basic_model():
    assert parse_power_setting("Maximum augmented (Std +40 F)") == {"afterburner_on": True, "throttle_to_thrust": False, "delta_T_F": 40.0}
    assert parse_power_setting("Partial augmented (Std +10 C)") == {"afterburner_on": True, "throttle_to_thrust": True, "delta_T_F": 18.0}
    assert parse_power_setting("Minimum nonaugmented") == {"afterburner_on": False, "throttle_to_thrust": True, "delta_T_F": 0.0}


def test_design_condition_reproduces_design():
    """Off-design at the design point, full power, sized by the design thrust."""
    pt = [{"point_id": "dp", "power_setting": "Maximum nonaugmented", "altitude_ft": 36150, "mach": 0.85}]
    r = run_off_design(dict(DESIGN), pt)
    row = r["points"][0]
    assert r["engine_scale"]["sizing_point"] == "design point"
    assert row["net_thrust_lbf"] == pytest.approx(5000.0, rel=1e-3)
    assert row["fan_corrected_speed_pct"] == pytest.approx(100.0, abs=0.1)
    assert row["nozzle_throat_vs_design"] == pytest.approx(1.0, abs=1e-3)
    assert row["fan_pressure_ratio"] == pytest.approx(3.9, rel=1e-3)


def test_every_point_has_an_operating_point(table_result):
    assert table_result["n_points_without_operating_point"] == 0


def test_high_mach_points_are_physical_off_design(table_result):
    """The basic model calls these non-physical; the matched engine runs there."""
    rows = {r["point_id"]: r for r in table_result["points"]}
    for pid in ("partial_augmented_65k_M2p7", "partial_augmented_65k_M2p61_hot"):
        r = rows[pid]
        assert r["bypass_ratio"] > 1.0
        assert r["net_thrust_lbf"] == pytest.approx(r["required_min_thrust_lbf"], rel=2e-3)
        assert r["meets_thrust"] is True                  # throttled to the requirement
        assert r["fan_corrected_speed_pct"] < 90          # fan slows down at high inlet temperature


def test_sizing_and_throttling(table_result):
    rows = {r["point_id"]: r for r in table_result["points"]}
    sizing = table_result["engine_scale"]["sizing_point"]
    assert rows[sizing]["thrust_margin_pct"] == pytest.approx(0.0, abs=0.05)
    for r in table_result["points"]:
        if "error" in r:
            continue
        if parse_power_setting(r["power_setting"])["throttle_to_thrust"] and r.get("throttle_status") == "solved":
            assert r["thrust_margin_pct"] == pytest.approx(0.0, abs=0.2)
        else:
            assert r["thrust_margin_pct"] >= -0.05          # full power meets thrust after sizing
        if not r["condition"]["afterburner_on"]:
            assert r["nozzle_throat_vs_design"] == pytest.approx(1.0, abs=2e-3)   # fixed dry throat
        else:
            assert r["nozzle_throat_vs_design"] > 1.0                             # opens when lit


def test_tt3_limit_reduces_tt4():
    pt = [{"point_id": "sls", "power_setting": "Maximum nonaugmented", "altitude_ft": 0, "mach": 0.0, "min_net_thrust_lbf": 20000}]
    r = run_off_design(dict(DESIGN), pt, {"Tt3_max_R": 1250})["points"][0]
    assert r["Tt3_R"] == pytest.approx(1250, abs=1.5)
    assert r["Tt4_R"] < 3200
    assert "Tt3 limit" in r["control"]


def test_result_is_json_serialisable(table_result):
    json.dumps(table_result)


def test_schema_accepts_design_without_thrust():
    from src.schemas import OffDesignRequest
    r = OffDesignRequest(design={"M0": 0.85, "altitude_ft": 36150, "Tt4": 3200, "pi_c": 30, "pi_f": 3.9},
                         guarantee_points=TABLE[:1])
    assert r.design.required_thrust_lbf is None
