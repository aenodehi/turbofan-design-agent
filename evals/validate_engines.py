"""Validate the physics model against published data for real engines.

For each engine the model is run at sea-level static with the published
overall pressure ratio and airflow. The fan pressure ratio is solved so the
model's bypass ratio equals the published one (in this single-spool,
mixed-flow model the bypass ratio is an output). Thrust, SFC, weight and
envelope are then compared with the published values.

This checks the tools, not the agent. The model is a constant-cp,
single-spool conceptual model, so the tolerances are deliberately loose;
the point is to catch gross errors (a factor of 2 in thrust, wrong units).

    python3 evals/validate_engines.py            # report, exit 0
    python3 evals/validate_engines.py --strict   # exit 1 if any check fails
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Engine_Sizing_Agent"))
from src.app import design as D  # noqa: E402

# Published data. Every value has a source; values not published are None
# and are not checked. Tt4 is either published (noted) or a stated estimate.
ENGINES = {
    "F100-PW-229": {
        "opr": 32.0, "bpr": 0.36, "airflow": 248.0,
        "Tt4_R": 2920.0, "Tt4_note": "published turbine inlet 1,350 C",
        "thrust_ab": 29100.0, "thrust_dry": 17800.0, "sfc_dry": 0.76,
        "weight_lb": 3740.0, "length_in": 191.0, "max_diameter_in": 46.5, "inlet_diameter_in": 34.8,
        "max_mach": 2.5,
        "sources": ["Pratt & Whitney F100-PW-229 fact sheet (FIU ALLSTAR mirror)",
                    "Wikipedia F100 (airflow 248 lb/s, SFC 0.76)"],
    },
    "F110-GE-129": {
        "opr": 30.4, "bpr": 0.76, "airflow": 270.0,
        "Tt4_R": 3000.0, "Tt4_note": "estimate (not published)",
        "thrust_ab": 29000.0, "thrust_dry": None, "sfc_dry": None,
        "weight_lb": None, "length_in": 182.3, "max_diameter_in": 46.5, "inlet_diameter_in": None,
        "max_mach": 2.5,
        "sources": ["GE Aerospace F110 datasheet (thrust class, length, airflow, diameter, BPR)",
                    "OPR 30.4 is the F110-GE-100 value (Wikipedia)"],
    },
    "EJ200": {
        "opr": 26.0, "bpr": 0.4, "airflow": 170.0,
        "Tt4_R": 3240.0, "Tt4_note": "published turbine inlet 1,800 K",
        "thrust_ab": 20250.0, "thrust_dry": 13500.0, "sfc_dry": 0.775,
        "weight_lb": 2180.0, "length_in": 157.0, "max_diameter_in": 29.0, "inlet_diameter_in": None,
        "max_mach": 2.0,
        "sources": ["Rolls-Royce / Eurojet data via Wikipedia (thrust, OPR, BPR, airflow 75-77 kg/s, SFC 0.74-0.81)",
                    "Purdue AAE engine table (length, diameter, weight)",
                    "fan pressure ratio 4.2 published (used as a cross-check)"],
        "fan_pr": 4.2,
    },
}

# Loose tolerances (fraction of published value).
TOL = {"thrust_dry": 0.15, "thrust_ab": 0.15, "sfc_dry": 0.15, "weight_lb": 0.30,
       "length_in": 0.35, "max_diameter_in": 0.35, "fan_pr": 0.25}
TT7_R = 3600.0  # typical afterburner exit temperature for these engines
# Fighter engines spend roughly 10-15% of core air on turbine cooling and
# 1-2% on customer bleed. With the tool defaults (no cooling, no bleed) the
# model is about 20% optimistic on dry thrust; --ideal shows that.
REALISTIC = {"cooling_fraction": 0.12, "bleed_fraction": 0.015}


def solve_fan_pr(cond, Tt4, opr, bpr, a):
    """Bisection on pi_f so the cycle's bypass ratio equals bpr."""
    def alpha(pf):
        try:
            return D.cycle(cond, Tt4, TT7_R, opr, pf, False, a).alpha
        except ValueError:
            return None
    # alpha falls as pi_f rises; bracket on a grid, then bisect
    grid = [1.5 + 0.1 * i for i in range(int((min(opr - 0.5, 8.0) - 1.5) / 0.1) + 1)]
    lo = hi = None
    for x0, x1 in zip(grid, grid[1:]):
        a0, a1 = alpha(x0), alpha(x1)
        if a0 is not None and a1 is not None and a1 <= bpr <= a0:
            lo, hi = x0, x1
            break
    if lo is None:
        return None
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        am = alpha(mid)
        if am is None:
            hi = mid
            continue
        lo, hi = (mid, hi) if am > bpr else (lo, mid)
    return 0.5 * (lo + hi)


def validate(name, e, overrides=None):
    a = D.assumptions_with(overrides)
    sls = D.resolve_condition(0.0, 0.0, None)
    k = D._fan_face_factor(sls, a["pi_d_max"])
    pf = solve_fan_pr(sls, e["Tt4_R"], e["opr"], e["bpr"], a)
    if pf is None:
        return {"engine": name, "error": "no fan pressure ratio gives the published bypass ratio"}
    dry = D.cycle(sls, e["Tt4_R"], TT7_R, e["opr"], pf, False, a)
    ab = D.cycle(sls, e["Tt4_R"], TT7_R, e["opr"], pf, True, a)
    m = e["airflow"]
    design = {"M0": 0.0, "altitude_ft": 0.0, "Tt4": e["Tt4_R"], "Tt7": TT7_R, "pi_c": e["opr"],
              "pi_f": pf, "afterburner_on": True, "assumptions": overrides}
    full = D.evaluate_design(design, ab.F_over_m0 * m * k, None, max_mach=e["max_mach"])
    model = {
        "thrust_dry": dry.F_over_m0 * m * k,
        "thrust_ab": ab.F_over_m0 * m * k,
        "sfc_dry": dry.S,
        "weight_lb": full["weight"]["engine_weight_lb"],
        "length_in": full["flowpath"]["length_ft"] * 12,
        "max_diameter_in": full["flowpath"]["max_diameter_ft"] * 12,
        "fan_pr": pf,
    }
    stat = {"length_in": full["weight"]["statistical_length_ft"] * 12,
            "max_diameter_in": full["weight"]["statistical_diameter_ft"] * 12}
    rows = []
    for key, tol in TOL.items():
        pub = e.get(key)
        if pub is None:
            continue
        err = (model[key] - pub) / pub
        row = {"quantity": key, "published": pub, "model": round(model[key], 4),
               "error_pct": round(100 * err, 1), "tolerance_pct": round(100 * tol), "ok": abs(err) <= tol}
        if key in stat:
            row["raymer_statistical"] = round(stat[key], 1)
        rows.append(row)
    return {"engine": name, "fan_pr_solved": round(pf, 3), "Tt4_R": e["Tt4_R"], "Tt4_note": e["Tt4_note"],
            "conservation_ok": full["conservation"]["all_ok"], "checks": rows, "sources": e["sources"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--ideal", action="store_true", help="tool defaults: no cooling, no bleed")
    args = ap.parse_args()
    ov = None if args.ideal else REALISTIC
    results = [validate(n, e, ov) for n, e in ENGINES.items()]
    n_fail = 0
    print(f"Real-engine validation (sea-level static, Tt7 = {TT7_R:.0f} R, constant-cp single-spool model, "
          f"secondary flows: {ov or 'none (ideal)'})\n")
    for r in results:
        if "error" in r:
            print(f"{r['engine']}: ERROR {r['error']}")
            n_fail += 1
            continue
        print(f"{r['engine']}  (fan PR solved {r['fan_pr_solved']}, Tt4 {r['Tt4_R']:.0f} R: {r['Tt4_note']}, "
              f"conservation {'ok' if r['conservation_ok'] else 'FAIL'})")
        print(f"  {'quantity':<16}{'published':>11}{'model':>11}{'error':>9}{'tol':>6}  ")
        for c in r["checks"]:
            n_fail += not c["ok"]
            extra = f"  (Raymer {c['raymer_statistical']})" if "raymer_statistical" in c else ""
            print(f"  {c['quantity']:<16}{c['published']:>11.4g}{c['model']:>11.4g}{c['error_pct']:>8.1f}%"
                  f"{c['tolerance_pct']:>5}%  {'ok' if c['ok'] else 'FAIL'}{extra}")
        print()
    print(f"{n_fail} check(s) outside tolerance.")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2))
    sys.exit(1 if (args.strict and n_fail) else 0)


if __name__ == "__main__":
    main()
