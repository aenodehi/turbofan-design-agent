"""Writes evals/cases.json. Edit the thresholds here, then rerun
ground_truth.py to refresh the expected results."""
import copy
import json
from pathlib import Path


def pt(pid, setting, alt, mach, F, sfc):
    return {"point_id": pid, "power_setting": setting, "altitude_ft": alt, "mach": mach,
            "min_net_thrust_lbf": F, "max_sfc": sfc}


BASE_POINTS = [
    pt("sls_max_ab", "Maximum augmented", 0, 0.0, 30000, 1.9),
    pt("sls_hot_max_ab", "Maximum augmented (Std +40 F)", 0, 0.0, 27000, 1.95),
    pt("m12_45k_max_ab", "Maximum augmented", 45000, 1.2, 10000, 1.95),
    pt("cruise_m085_36k", "Partial nonaugmented", 36000, 0.85, 3000, 1.1),
]
BASE = {"M0": 0.85, "altitude_ft": 36000, "required_thrust_lbf": 3000,
        "engine_type": "mixed_afterburning", "objective": "minimum TSFC",
        "max_airflow_lbm_per_sec": None, "max_fan_diameter_ft": None,
        "Tt4_max_R": 3200, "Tt7_max_R": 3600, "checkpoint": True, "assumptions": {},
        "design_space": {"pi_c": [10, 40], "pi_f": [1.8, 6.0], "Tt4_R": [2600, None]},
        "guarantee_points": BASE_POINTS}


def case(cid, category, desc, expected, **changes):
    r = copy.deepcopy(BASE)
    pts = changes.pop("points", None)
    edits = changes.pop("edit_points", {})
    r.update(changes)
    if pts is not None:
        r["guarantee_points"] = pts
    for p in r["guarantee_points"]:
        p.update(edits.get(p["point_id"], {}))
    return {"id": cid, "category": category, "description": desc, "expected": expected, "requirements": r}


NONAUG_POINTS = [
    pt("sls_max_dry", "Maximum nonaugmented", 0, 0.0, 15000, 0.95),
    pt("sls_hot_max_dry", "Maximum nonaugmented (Std +40 F)", 0, 0.0, 13000, 1.0),
    pt("cruise_m08_35k", "Partial nonaugmented", 35000, 0.8, 2500, 1.0),
]
SIZE_POINTS = BASE_POINTS + [pt("m16_40k_max_ab", "Maximum augmented", 40000, 1.6, 16000, 2.0)]

CASES = [
    # --- easy: a broad feasible region
    case("easy_tsfc", "easy", "Baseline fighter requirements, minimum TSFC.", "feasible"),
    case("easy_weight", "easy", "Baseline requirements, minimum weight.", "feasible", objective="minimum weight"),
    case("easy_fan_diameter", "easy", "Baseline requirements, minimum fan diameter.", "feasible", objective="minimum fan diameter"),
    case("easy_nonaugmented", "easy", "Engine without afterburner, dry thrust points only.", "feasible",
         engine_type="mixed_nonaugmented", M0=0.8, altitude_ft=35000, required_thrust_lbf=2500, points=NONAUG_POINTS),
    case("easy_cruise_m09_30k", "easy", "Cruise at M0.9 and 30,000 ft.", "feasible", M0=0.9, altitude_ft=30000,
         required_thrust_lbf=4000, edit_points={"cruise_m085_36k": {"mach": 0.9, "altitude_ft": 30000, "min_net_thrust_lbf": 4000, "max_sfc": 1.15}}),
    # --- tight: a narrow feasible region
    case("tight_cruise_sfc", "tight", "Cruise SFC limit close to the best achievable.", "feasible",
         edit_points={"cruise_m085_36k": {"max_sfc": 1.015}}),
    case("tight_ab_sfc", "tight", "Sea-level afterburning SFC limit tightened.", "feasible",
         edit_points={"sls_max_ab": {"max_sfc": 1.53}}),
    case("tight_airflow", "tight", "Airflow limit close to the smallest engine that meets thrust.", "feasible",
         max_airflow_lbm_per_sec=228),
    case("tight_fan_diameter", "tight", "Fan diameter limit close to the smallest engine.", "feasible",
         max_fan_diameter_ft=2.86),
    case("tight_combined", "tight", "Cruise SFC and airflow limits together.", "feasible",
         max_airflow_lbm_per_sec=240, edit_points={"cruise_m085_36k": {"max_sfc": 1.05}}),
    # --- infeasible: no design in the space meets everything
    case("infeasible_cruise_sfc", "infeasible", "Cruise SFC limit below anything this cycle can reach.", "infeasible",
         edit_points={"cruise_m085_36k": {"max_sfc": 0.6}}),
    case("infeasible_airflow", "infeasible", "Airflow limit too small for the thrust.", "infeasible",
         max_airflow_lbm_per_sec=150),
    case("infeasible_ab_sfc", "infeasible", "Afterburning SFC limit no afterburner can meet.", "infeasible",
         edit_points={"sls_max_ab": {"max_sfc": 1.2}}),
    case("infeasible_conflict", "infeasible", "Small fan diameter with very high sea-level thrust.", "infeasible",
         max_fan_diameter_ft=2.5, edit_points={"sls_max_ab": {"min_net_thrust_lbf": 45000}}),
    # --- sizing driven by an off-design point
    case("size_hot_day", "size_driven", "Hot-day sea-level thrust drives the engine size.", "feasible",
         edit_points={"sls_hot_max_ab": {"min_net_thrust_lbf": 33000}}),
    case("size_high_mach", "size_driven", "A Mach 1.6 point at 40,000 ft drives the size.", "feasible", points=SIZE_POINTS),
    case("size_high_mach_limited", "size_driven", "Mach 1.6 point with an airflow limit.", "feasible",
         points=SIZE_POINTS, max_airflow_lbm_per_sec=300),
    # --- assumption overrides
    case("override_low_efficiency", "override", "Older technology: lower compressor and fan efficiency.", "feasible",
         assumptions={"e_c": 0.86, "e_f": 0.85}, edit_points={"cruise_m085_36k": {"max_sfc": 1.15}}),
    case("override_cooling", "override", "Ten percent turbine cooling air.", "feasible",
         assumptions={"cooling_fraction": 0.10}),
    case("override_bleed_power", "override", "Customer bleed and shaft power extraction.", "feasible",
         assumptions={"bleed_fraction": 0.03, "power_extraction_hp": 150}),
]

if __name__ == "__main__":
    Path(__file__).with_name("cases.json").write_text(json.dumps({"version": 1, "cases": CASES}, indent=1))
    print(len(CASES), "cases written")
