"""Cross-check the basic engine model against the pyCycle model.

Part A runs the same design points through both models with the same
assumptions and reports the differences. Part B repeats the real-engine
check of validate_engines.py with pyCycle, so both models are compared with
published F100, F110 and EJ200 data on the same footing.

    python3 evals/compare_pycycle.py
        # prints tables; writes docs/pycycle_crosscheck.md, docs/model_validation.json
        # and web_app/api/static/model_validation.json (the app's Validation tab)

Needs pyCycle installed (see Engine_PyCycle_Agent/requirements.txt).
Takes several minutes: each pyCycle design point takes a few seconds.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Engine_Sizing_Agent"))
sys.path.insert(0, str(ROOT / "evals"))
from src.app import design as D  # noqa: E402
from validate_engines import ENGINES, REALISTIC, TT7_R, solve_fan_pr  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "pyc_model", ROOT / "Engine_PyCycle_Agent" / "src" / "app" / "model.py")
PYC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(PYC)

DEFAULTS = dict(PYC.REFERENCE)          # same defaults as the Mattingly model

# M0, altitude ft, Tt4, pi_c, pi_f, afterburner, extra assumptions
CASES = [
    ("Cruise M0.9 36k dry",        0.9, 36000, 3200, 24, 3.5, False, {}),
    ("Cruise M0.9 36k AB",         0.9, 36000, 3200, 24, 3.5, True,  {}),
    ("Cruise M0.9 high OPR",       0.9, 36000, 3200, 35, 5.0, False, {}),
    ("Cruise M0.9 low OPR",        0.9, 36000, 3000, 16, 2.5, False, {}),
    ("Sea-level static dry",       0.0, 0,     3200, 24, 3.5, False, {}),
    ("Sea-level static AB",        0.0, 0,     3200, 24, 3.5, True,  {}),
    ("SLS hot day (+40 F) dry",    0.0, 0,     3200, 24, 3.5, False, {"delta_T_F": 40.0}),
    ("Supersonic M1.6 40k AB",     1.6, 40000, 3200, 24, 3.5, True,  {}),
    ("Supersonic M1.6 40k dry",    1.6, 40000, 3400, 20, 3.0, False, {}),
    ("M0.9 with cooling + bleed",  0.9, 36000, 3200, 24, 3.5, False, REALISTIC),
    ("M0.9 with power extraction", 0.9, 36000, 3200, 24, 3.5, False, {"power_extraction_hp": 300.0}),
    ("Low Tt4 2800 R",             0.9, 36000, 2800, 20, 3.0, False, {}),
]


def mattingly(M0, alt, Tt4, pi_c, pi_f, ab, extra, airflow):
    cond = D.resolve_condition(M0, alt, None, extra.get("delta_T_F", 0.0))
    a = D.assumptions_with({k: v for k, v in extra.items() if k != "delta_T_F"})
    o = D.cycle(cond, Tt4, TT7_R, pi_c, pi_f, ab, a, airflow=airflow)
    return {"Fs": o.F_over_m0, "tsfc": o.S, "bpr": o.alpha, "f": o.f,
            "thrust": o.F_over_m0 * airflow}


def pycycle(M0, alt, Tt4, pi_c, pi_f, ab, extra, airflow):
    inp = dict(DEFAULTS, M0=M0, altitude_ft=alt, Tt4=Tt4, Tt7=TT7_R, pi_c=pi_c, pi_f=pi_f,
               afterburner_on=ab, required_thrust_lbf=None, airflow_lbm_per_sec=airflow)
    inp.update(extra)
    r = PYC.run_design_point(inp)
    return {"Fs": r["specific_thrust"], "tsfc": r["tsfc"], "bpr": r["bypass_ratio"],
            "f": r["fuel_air_ratio"], "thrust": r["net_thrust_lbf"], "raw": r}


def pct(new, old):
    return 100.0 * (new - old) / old


def part_a():
    rows = []
    for name, M0, alt, Tt4, pc, pf, ab, extra in CASES:
        t = time.time()
        m = mattingly(M0, alt, Tt4, pc, pf, ab, extra, 100.0)
        try:
            p = pycycle(M0, alt, Tt4, pc, pf, ab, extra, 100.0)
        except ValueError as e:
            rows.append((name, m, None, str(e)[:80]))
            continue
        rows.append((name, m, p, f"{time.time() - t:.1f} s"))
    return rows


def solve_pyc_fan_pr(Tt4, opr, bpr, airflow, extra, pf0):
    """Secant on pi_f so the pyCycle bypass ratio equals the published one."""
    def f(pf):
        return pycycle(0.0, 0, Tt4, opr, pf, False, extra, airflow)["bpr"] - bpr
    x0, x1 = pf0, pf0 * 1.08
    f0, f1 = f(x0), f(x1)
    for _ in range(8):
        if abs(f1) < 2e-3:
            return x1
        x0, x1, f0 = x1, x1 - f1 * (x1 - x0) / (f1 - f0), f1
        x1 = min(max(x1, 1.3), opr - 0.5)
        f1 = f(x1)
    return x1 if abs(f1) < 2e-2 else None


def part_b():
    out = []
    for name, e in ENGINES.items():
        cond = D.resolve_condition(0.0, 0.0, None, 0.0)
        a = D.assumptions_with(REALISTIC)
        pf_m = solve_fan_pr(cond, e["Tt4_R"], e["opr"], e["bpr"], a)
        m_dry = D.cycle(cond, e["Tt4_R"], TT7_R, e["opr"], pf_m, False, a, airflow=e["airflow"])
        m_ab = D.cycle(cond, e["Tt4_R"], TT7_R, e["opr"], pf_m, True, a, airflow=e["airflow"])
        pf_p = solve_pyc_fan_pr(e["Tt4_R"], e["opr"], e["bpr"], e["airflow"], REALISTIC, pf_m)
        row = {"engine": name, "pi_f_basic": pf_m, "pi_f_pyc": pf_p,
               "basic": {"thrust_dry": m_dry.F_over_m0 * e["airflow"], "sfc_dry": m_dry.S,
                         "thrust_ab": m_ab.F_over_m0 * e["airflow"]},
               "published": {k: e.get(k) for k in ("thrust_dry", "sfc_dry", "thrust_ab", "fan_pr")}}
        if pf_p:
            p_dry = pycycle(0.0, 0, e["Tt4_R"], e["opr"], pf_p, False, REALISTIC, e["airflow"])
            p_ab = pycycle(0.0, 0, e["Tt4_R"], e["opr"], pf_p, True, REALISTIC, e["airflow"])
            row["pyc"] = {"thrust_dry": p_dry["thrust"], "sfc_dry": p_dry["tsfc"],
                          "thrust_ab": p_ab["thrust"]}
        out.append(row)
    return out


def fmt(x, nd=3):
    return "—" if x is None else f"{x:.{nd}f}"


QUANTITIES = (("thrust_dry", "Dry thrust", "lbf", 0), ("sfc_dry", "Dry SFC", "lbm/(lbf·h)", 3),
              ("thrust_ab", "Afterburning thrust", "lbf", 0))


def build_data(a, b, run_s):
    """Everything the app's Validation tab shows, as plain JSON."""
    cases = []
    for name, m, p, _ in a:
        row = {"case": name, "basic": {k: round(m[k], 4) for k in ("Fs", "tsfc", "bpr", "f")}, "pycycle": None}
        if p is not None:
            row["pycycle"] = {k: round(p[k], 4) for k in ("Fs", "tsfc", "bpr", "f")}
            row["diff_pct"] = {k: round(pct(p[k], m[k]), 1) for k in ("Fs", "tsfc", "bpr")}
        cases.append(row)
    engines = []
    for r in b:
        e = ENGINES[r["engine"]]
        rows = []
        for q, label, unit, nd in QUANTITIES:
            pub = r["published"].get(q)
            if pub is None:
                continue
            bv, pv = r["basic"][q], r.get("pyc", {}).get(q)
            pv_ = e["provenance"].get(q, {})
            rows.append({"quantity": label, "unit": unit, "published": pub,
                         "status": pv_.get("status"), "note": pv_.get("note", ""),
                         "basic": round(bv, nd), "basic_err_pct": round(pct(bv, pub), 1),
                         "pycycle": None if pv is None else round(pv, nd),
                         "pycycle_err_pct": None if pv is None else round(pct(pv, pub), 1)})
        engines.append({"engine": r["engine"], "rows": rows,
                        "inputs": {"opr": e["opr"], "bpr": e["bpr"], "airflow_lbm_per_sec": e["airflow"],
                                   "Tt4_R": e["Tt4_R"], "Tt4_note": e["Tt4_note"]},
                        "input_status": {k: {"status": e["provenance"][k]["status"], "note": e["provenance"][k]["note"]}
                                         for k in ("opr", "bpr", "airflow", "Tt4_R") if k in e["provenance"]},
                        "fan_pr_solved": {"basic": round(r["pi_f_basic"], 2),
                                          "pycycle": None if r["pi_f_pyc"] is None else round(r["pi_f_pyc"], 2),
                                          "published": e.get("fan_pr")},
                        "sources": e["sources"]})
    return {
        "generated": time.strftime("%Y-%m-%d"),
        "script": "evals/compare_pycycle.py",
        "run_seconds": round(run_s),
        "models": {"basic": "Mattingly single-spool, constant cp (Engine_Sizing_Agent)",
                   "pycycle": "NASA pyCycle two-spool, real gas (Engine_PyCycle_Agent)"},
        "status_legend": {"published": "manufacturer data", "secondary": "reference work quoting the manufacturer",
                          "range": "published as a range", "estimate": "not published"},
        "engine_conditions": "Sea-level static, standard day; cooling 12% and bleed 1.5% of core air; "
                             "fan pressure ratio solved in each model so its bypass ratio equals the published one.",
        "case_conditions": "Same inputs and assumptions in both models; airflow 100 lbm/s.",
        "engines": engines,
        "cases": cases,
    }


def write_markdown(d):
    lines = ["# pyCycle cross-check", "",
             f"Generated {d['generated']} by `{d['script']}`. Basic = {d['models']['basic']}; "
             f"pyCycle = {d['models']['pycycle']}. {d['case_conditions']}", "",
             "## A. Same design points", "",
             "| Case | Fs basic | Fs pyCycle | ΔFs % | TSFC basic | TSFC pyCycle | ΔTSFC % | BPR basic | BPR pyCycle | ΔBPR % | f basic | f pyCycle |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for c in d["cases"]:
        m, p = c["basic"], c["pycycle"]
        if p is None:
            lines.append(f"| {c['case']} | {fmt(m['Fs'],2)} | not solved | | {fmt(m['tsfc'],4)} | | | {fmt(m['bpr'])} | | | | |")
            continue
        df = c["diff_pct"]
        lines.append(f"| {c['case']} | {fmt(m['Fs'],2)} | {fmt(p['Fs'],2)} | {df['Fs']:+.1f} | "
                     f"{fmt(m['tsfc'],4)} | {fmt(p['tsfc'],4)} | {df['tsfc']:+.1f} | "
                     f"{fmt(m['bpr'])} | {fmt(p['bpr'])} | {df['bpr']:+.1f} | {fmt(m['f'],4)} | {fmt(p['f'],4)} |")
    lines += ["", "## B. Real engines", "", d["engine_conditions"], "",
              "| Engine | Quantity | Published | Basic | Error % | pyCycle | Error % |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for e in d["engines"]:
        for r in e["rows"]:
            pe = "—" if r["pycycle_err_pct"] is None else f"{r['pycycle_err_pct']:+.1f}"
            lines.append(f"| {e['engine']} | {r['quantity']}, {r['unit']} | {r['published']:g} | {r['basic']:g} | "
                         f"{r['basic_err_pct']:+.1f} | {'—' if r['pycycle'] is None else format(r['pycycle'], 'g')} | {pe} |")
        f = e["fan_pr_solved"]
        lines.append(f"| {e['engine']} | Fan PR (solved) | {fmt(f['published'],2) if f['published'] else '—'} | "
                     f"{fmt(f['basic'],2)} | | {fmt(f['pycycle'],2)} | |")
    lines += ["", f"Run time {d['run_seconds']} s."]
    return "\n".join(lines) + "\n"


def main():
    t0 = time.time()
    a = part_a()
    b = part_b()
    d = build_data(a, b, time.time() - t0)
    text = write_markdown(d)
    print(text)
    (ROOT / "docs" / "pycycle_crosscheck.md").write_text(text)
    payload = json.dumps(d, indent=1)
    (ROOT / "docs" / "model_validation.json").write_text(payload)
    # The app's Validation tab reads this copy (served as /model_validation.json).
    (ROOT / "web_app" / "api" / "static" / "model_validation.json").write_text(payload)


if __name__ == "__main__":
    main()
