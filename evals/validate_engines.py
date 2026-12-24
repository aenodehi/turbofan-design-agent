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
# Every value carries where it comes from. Status:
#   published  - manufacturer (or manufacturer-licensed) data
#   secondary  - reference work quoting the manufacturer (e.g. Wikipedia, citing a fact sheet)
#   range      - published as a range; the value used is noted
#   estimate   - not published; a typical value for the engine's class
SOURCES = {
    "pw_229": ("Pratt & Whitney, F100-PW-229 engine characteristics (P&W material, FIU ALLSTAR mirror, used with P&W permission)",
               "https://web.eng.fiu.edu/allstar/P&WEngines03.html"),
    "wiki_f100": ("Wikipedia, Pratt & Whitney F100 (-229: airflow 248 lb/s, SFC, turbine inlet 1,350 C)",
                  "https://en.wikipedia.org/wiki/Pratt_%26_Whitney_F100"),
    "ge_f110": ("GE Aerospace, F110-GE-129 datasheet (sea level, standard day)",
                "https://www.geaerospace.com/sites/default/files/datasheet-F110-GE-129.pdf"),
    "mtu_f110": ("MTU Aero Engines, F110 technical data (pressure ratio at max power, dry weight)",
                 "https://www.mtu.de/engines/military-aircraft-engines/fighter-aircraft/f110/"),
    "mtu_ej200": ("MTU Aero Engines, EJ200 brochure, technical data",
                  "https://www.mtu.de/fileadmin/EN/7_News_Media/2_Media/Brochures/Engines/EJ200.pdf"),
    "wiki_ej200": ("Wikipedia, Eurojet EJ200, specifications citing the Rolls-Royce EJ200 fact sheet",
                   "https://en.wikipedia.org/wiki/Eurojet_EJ200"),
    "pilotfriend_ej200": ("Pilotfriend, Eurojet EJ200 (fan pressure ratio 4.2, airflow 77 kg/s)",
                          "https://pilotfriend.com/aero_engines/engine_specs/Eurojet/history.htm"),
    "kurzke_ej200": ("Kurzke and Halliwell, Propulsion and Power (Springer, 2018), Table 1.6-1, p. 550, citing an MTU leaflet",
                     "https://doi.org/10.1007/978-3-319-75979-1"),
    "kurzke_f107": ("Kurzke and Halliwell, Propulsion and Power (Springer, 2018), section 4.3, Tables 4.3-1 and 4.3-3, Fig. 4.3-5",
                    "https://doi.org/10.1007/978-3-319-75979-1"),
}


LBM_PER_KG, LBF_PER_KN = 2.2046226, 224.8089
SFC_SI = 28.3255                        # g/(kN s) per lbm/(lbf h)


def _v(value, status, source, note=""):
    return {"value": value, "status": status, "source": source, "note": note}


ENGINE_DATA = {
    "F100-PW-229": {
        "opr": _v(32.0, "published", "pw_229"),
        "bpr": _v(0.36, "published", "pw_229"),
        "airflow": _v(248.0, "secondary", "wiki_f100"),
        "Tt4_R": _v(2920.0, "secondary", "wiki_f100", "turbine inlet 1,350 C; may be rotor inlet, not burner exit"),
        "thrust_ab": _v(29100.0, "published", "pw_229"),
        "thrust_dry": _v(17800.0, "published", "pw_229", "intermediate (maximum non-augmented)"),
        "sfc_dry": _v(0.76, "secondary", "wiki_f100"),
        "weight_lb": _v(3740.0, "published", "pw_229", "specification maximum"),
        "length_in": _v(191.0, "published", "pw_229"),
        "max_diameter_in": _v(46.5, "published", "pw_229"),
        "inlet_diameter_in": _v(34.8, "published", "pw_229"),
        "max_mach": _v(2.5, "estimate", "", "F-15/F-16 class"),
    },
    "F110-GE-129": {
        "opr": _v(30.7, "published", "mtu_f110", "at max power"),
        "bpr": _v(0.76, "published", "ge_f110"),
        "airflow": _v(270.0, "published", "ge_f110"),
        "Tt4_R": _v(3000.0, "estimate", "", "not published"),
        "thrust_ab": _v(29000.0, "published", "ge_f110", "thrust class"),
        "thrust_dry": None, "sfc_dry": None,
        "weight_lb": _v(3980.0, "published", "mtu_f110", "dry weight"),
        "length_in": _v(182.3, "published", "ge_f110"),
        "max_diameter_in": _v(46.5, "published", "ge_f110"),
        "inlet_diameter_in": None,
        "max_mach": _v(2.5, "estimate", "", "F-15/F-16 class"),
    },
    "EJ200": {
        "opr": _v(26.0, "published", "mtu_ej200"),
        "bpr": _v(0.4, "published", "mtu_ej200"),
        "airflow": _v(170.0, "range", "kurzke_ej200", "75-77 kg/s published; 77 kg/s used"),
        "Tt4_R": _v(3240.0, "secondary", "wiki_ej200", "turbine inlet 1,800 K; may be rotor inlet, not burner exit"),
        "thrust_ab": _v(20250.0, "range", "wiki_ej200", "90 kN (Rolls-Royce); MTU gives the 20,000 lbf class"),
        "thrust_dry": _v(13500.0, "published", "mtu_ej200"),
        "sfc_dry": _v(0.775, "range", "kurzke_ej200", "0.74-0.81 published; midpoint used"),
        "sfc_ab": _v(1.695, "range", "kurzke_ej200", "1.66-1.73 published; midpoint used; the afterburner temperature is our assumption"),
        "weight_lb": _v(2204.0, "published", "mtu_ej200", "approximately"),
        "length_in": _v(157.0, "published", "mtu_ej200", "approximately"),
        "max_diameter_in": _v(29.0, "published", "mtu_ej200"),
        "inlet_diameter_in": None,
        "max_mach": _v(2.0, "estimate", "", "Typhoon class"),
        "fan_pr": _v(4.2, "secondary", "kurzke_ej200"),
    },
    # Small cruise-missile engine: dry, uncooled turbine, and the only engine here
    # with a known turbine temperature and flight data (see F107_REF below).
    "F107-WR-400": {
        "opr": _v(13.8, "published", "kurzke_f107"),
        "bpr": _v(1.0, "published", "kurzke_f107"),
        "airflow": _v(6.17 * LBM_PER_KG, "published", "kurzke_f107", "6.17 kg/s"),
        "Tt4_R": _v(1283.0 * 1.8, "published", "kurzke_f107", "1,283 K"),
        "thrust_ab": None,
        "thrust_dry": _v(2.846 * LBF_PER_KN, "published", "kurzke_f107", "2.846 kN, maximum continuous"),
        "sfc_dry": _v(19.35 / SFC_SI, "published", "kurzke_f107",
                      "19.35 g/(kN s), a guaranteed maximum; the average new engine burns about 3% less"),
        "EGT_R": _v(883.0 * 1.8, "published", "kurzke_f107", "883 K, guaranteed maximum"),
        "weight_lb": None, "length_in": None, "max_diameter_in": None, "inlet_diameter_in": None,
        "max_mach": _v(0.9, "estimate", "", "subsonic cruise missile"),
    },
}


def _flat(d: dict) -> dict:
    """The plain numbers the checks use, plus provenance and source list."""
    out = {k: (v["value"] if isinstance(v, dict) else v) for k, v in d.items()}
    out["provenance"] = {k: v for k, v in d.items() if isinstance(v, dict)}
    used = sorted({v["source"] for v in d.values() if isinstance(v, dict) and v["source"]})
    out["sources"] = [{"key": k, "title": SOURCES[k][0], "url": SOURCES[k][1]} for k in used]
    t = d["Tt4_R"]
    out["Tt4_note"] = f'{t["status"]}: {t["note"]}' if t["note"] else t["status"]
    return out


ENGINES = {name: _flat(d) for name, d in ENGINE_DATA.items()}

# F107 reference, SI units. "components" and "stations" are the book's final
# reference cycle (Table 4.3-3), which its authors matched to the engine data.
# "flight" is the average-new-engine data read off Fig. 4.3-5 (accuracy about 1%).
F107_REF = {
    "source": "kurzke_f107",
    "airflow_kg_s": 6.17, "Tt4_K": 1283.0,
    "components": {  # inputs for our models
        "pi_c": 12.566, "pi_f": 2.008, "e_f": 0.827, "e_t": 0.862, "eta_m": 0.995,
        "pi_d_max": 1.0, "pi_b": 0.95, "eta_b": 0.9995, "bypass_duct_loss": 0.06,
        "core_duct_loss": 0.0249, "pi_M_max": 1.0, "pi_n": 0.99, "nozzle_cfg": 1.0,
        "cooling_fraction": 0.0, "bleed_fraction": 0.005,
    },
    "M6": 0.5,                          # assumed; the design cycle hardly depends on it
    "Tt3_K": 672.54,                    # the core compressor efficiency is solved to give this
    "performance": {"thrust_kN": 2.84, "sfc_g_kNs": 18.7384, "bpr": 0.98, "throat_m2": 0.02155},
    # station: (W kg/s, Tt K, Pt kPa). Left out: 25 and 45, where the real engine's
    # booster (driven by the LP spool) makes the values not comparable.
    "stations": {
        "13": (3.054, 366.41, 203.477), "16": (3.085, 369.58, 191.268), "3": (3.116, 672.54, 1273.300),
        "4": (3.123, 1283.00, 1209.635), "5": (3.123, 883.00, 199.331),
        "64": (6.208, 637.77, 192.966), "8": (6.208, 637.77, 191.036),
    },
    "flight": [  # label, altitude ft, Mach, [(thrust kN, SFC g/(kN s)), ...]
        ("Sea level, static", 0.0, 0.0, [(2.84, 18.7), (2.55, 17.9), (2.18, 17.3)]),
        ("Sea level, Mach 0.7", 0.0, 0.7, [(2.08, 27.7), (1.87, 27.7), (1.56, 28.2)]),
        ("5,000 ft, Mach 0.7", 5000.0, 0.7, [(1.90, 27.0), (1.72, 26.8), (1.43, 27.2)]),
        ("15,000 ft, Mach 0.7", 15000.0, 0.7, [(1.50, 26.3), (1.36, 26.0), (1.14, 25.9)]),
    ],
}

# Loose tolerances (fraction of published value).
TOL = {"thrust_dry": 0.15, "thrust_ab": 0.15, "sfc_dry": 0.15, "sfc_ab": 0.15, "EGT_R": 0.05, "weight_lb": 0.30,
       "length_in": 0.35, "max_diameter_in": 0.35, "fan_pr": 0.25}
TT7_R = 3600.0  # typical afterburner exit temperature for these engines
# Fighter engines spend roughly 10-15% of core air on turbine cooling and
# 1-2% on customer bleed. With the tool defaults (no cooling, no bleed) the
# model is about 20% optimistic on dry thrust; --ideal shows that.
REALISTIC = {"cooling_fraction": 0.12, "bleed_fraction": 0.015}
# The F107 turbine is uncooled and its bleed is 0.5% of core air (published).
SECONDARY_FLOWS = {"F107-WR-400": {"cooling_fraction": 0.0, "bleed_fraction": 0.005}}


def secondary_flows(name):
    return SECONDARY_FLOWS.get(name, REALISTIC)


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
              "pi_f": pf, "afterburner_on": bool(e.get("thrust_ab")), "assumptions": overrides}
    full = D.evaluate_design(design, (ab if e.get("thrust_ab") else dry).F_over_m0 * m * k, None, max_mach=e["max_mach"])
    model = {
        "thrust_dry": dry.F_over_m0 * m * k,
        "thrust_ab": ab.F_over_m0 * m * k,
        "sfc_dry": dry.S,
        "sfc_ab": ab.S,
        "EGT_R": dry.stations["5"][0] * sls["T0_R"],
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
    results = [validate(n, e, None if args.ideal else secondary_flows(n)) for n, e in ENGINES.items()]
    n_fail = 0
    print(f"Real-engine validation (sea-level static, Tt7 = {TT7_R:.0f} R, constant-cp single-spool model, "
          f"secondary flows: {'none (ideal)' if args.ideal else 'cooling 12%, bleed 1.5%; F107 uncooled, bleed 0.5%'})\n")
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
