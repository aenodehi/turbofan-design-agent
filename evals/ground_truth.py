"""Brute-force ground truth for the eval cases.

For every case, evaluates the design grid (pi_c x pi_f x Tt4) with the same
physics code the agent's tools use, and records the best feasible design for
the case's objective, or that no feasible design exists.

    python evals/ground_truth.py            # writes evals/ground_truth.json
"""
import itertools
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "Engine_Sizing_Agent"))
from src.app.design import evaluate_design  # noqa: E402

PI_C = [10 + i for i in range(31)]                      # 10 .. 40
PI_F = [round(1.8 + 0.1 * i, 2) for i in range(43)]     # 1.8 .. 6.0


def tt4_grid(tmax):
    return [t for t in range(2600, int(tmax) + 1, 50)]


def objective_value(r, objective):
    if objective == "minimum weight":
        return r["weight"]["engine_weight_lb"]
    if objective == "minimum fan diameter":
        return r["flowpath"]["diameters_ft"]["fan_tip"]
    return r["performance"]["tsfc"]


def design_for(req, pi_c, pi_f, tt4):
    """The scoring convention: cruise design point, afterburner off."""
    return {"M0": req["M0"], "altitude_ft": req["altitude_ft"], "Tt4": tt4,
            "Tt7": req.get("Tt7_max_R", 3600), "pi_c": pi_c, "pi_f": pi_f,
            "afterburner_on": False, "assumptions": req.get("assumptions") or None}


def evaluate(req, pi_c, pi_f, tt4):
    return evaluate_design(design_for(req, pi_c, pi_f, tt4), req["required_thrust_lbf"],
                           req.get("guarantee_points"), "size", None,
                           req.get("max_airflow_lbm_per_sec"), req.get("max_fan_diameter_ft"))


def solve(req):
    best, n, n_feasible = None, 0, 0
    for pc, pf, t4 in itertools.product(PI_C, PI_F, tt4_grid(req.get("Tt4_max_R", 3200))):
        try:
            r = evaluate(req, pc, pf, t4)
        except (ValueError, ZeroDivisionError, TypeError):
            continue
        n += 1
        if not r["meets_all_requirements"]:
            continue
        n_feasible += 1
        v = objective_value(r, req["objective"])
        if best is None or v < best["objective_value"]:
            best = {"pi_c": pc, "pi_f": pf, "Tt4": t4, "objective_value": v,
                    "tsfc": r["performance"]["tsfc"], "weight_lb": r["weight"]["engine_weight_lb"],
                    "fan_diameter_ft": r["flowpath"]["diameters_ft"]["fan_tip"]}
    return {"feasible": best is not None, "best": best, "grid_points_valid": n,
            "grid_points_feasible": n_feasible,
            "feasible_fraction": n_feasible / n if n else 0.0}


def main():
    cases = json.loads((HERE / "cases.json").read_text())["cases"]
    out = {}
    for c in cases:
        gt = solve(c["requirements"])
        out[c["id"]] = gt
        b = gt["best"]
        print(f"{c['id']:32s} {c['category']:12s} feasible={gt['feasible']!s:5s} "
              f"frac={gt['feasible_fraction']:.3f} "
              + (f"best pi_c={b['pi_c']} pi_f={b['pi_f']} Tt4={b['Tt4']} obj={b['objective_value']:.4g}" if b else ""))
    (HERE / "ground_truth.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
