"""Cross-check the basic engine model against the pyCycle model.

Part A runs the same design points through both models with the same
assumptions and reports the differences. Part B repeats the real-engine
check of validate_engines.py with pyCycle, so both models are compared with
published F100, F110, EJ200 and F107 data on the same footing. Part C uses the
one engine with detailed public data, the F107: station by station at the
design point, then thrust and SFC at four flight conditions (off-design).

    python3 evals/compare_pycycle.py
        # prints tables; writes docs/pycycle_crosscheck.md, docs/model_validation.json
        # and web_app/api/static/model_validation.json (the app's Validation tab)

Needs pyCycle installed (see Engine_PyCycle_Agent/requirements.txt).
Takes about 8 minutes: each pyCycle design point takes a few seconds.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "Engine_Sizing_Agent"))
sys.path.insert(0, str(ROOT / "evals"))
from src.app import design as D  # noqa: E402
from validate_engines import (ENGINES, F107_REF, LBF_PER_KN, LBM_PER_KG, REALISTIC, SFC_SI,  # noqa: E402
                              SOURCES, TT7_R, secondary_flows, solve_fan_pr)

# pyCycle's package, loaded by path (both servers name their package "src")
sys.path.insert(0, str(ROOT / "Engine_PyCycle_Agent" / "src"))
from app import model as PYC, offdesign as PYC_OD  # noqa: E402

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
            "thrust": o.F_over_m0 * airflow, "EGT_R": o.stations["5"][0] * cond["T0_R"]}


def pycycle(M0, alt, Tt4, pi_c, pi_f, ab, extra, airflow):
    inp = dict(DEFAULTS, M0=M0, altitude_ft=alt, Tt4=Tt4, Tt7=TT7_R, pi_c=pi_c, pi_f=pi_f,
               afterburner_on=ab, required_thrust_lbf=None, airflow_lbm_per_sec=airflow)
    inp.update(extra)
    r = PYC.run_design_point(inp)
    return {"Fs": r["specific_thrust"], "tsfc": r["tsfc"], "bpr": r["bypass_ratio"],
            "f": r["fuel_air_ratio"], "thrust": r["net_thrust_lbf"],
            "EGT_R": r["EGT_R"], "raw": r}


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
        flows, lit = secondary_flows(name), bool(e.get("thrust_ab"))
        cond = D.resolve_condition(0.0, 0.0, None, 0.0)
        pf_m = solve_fan_pr(cond, e["Tt4_R"], e["opr"], e["bpr"], D.assumptions_with(flows))
        pf_p = solve_pyc_fan_pr(e["Tt4_R"], e["opr"], e["bpr"], e["airflow"], flows, pf_m)

        def run(model, pf):
            args = (0.0, 0, e["Tt4_R"], e["opr"], pf)
            dry = model(*args, False, flows, e["airflow"])
            res = {"thrust_dry": dry["thrust"], "sfc_dry": dry["tsfc"], "EGT_R": dry["EGT_R"]}
            if lit:
                ab = model(*args, True, flows, e["airflow"])
                res.update(thrust_ab=ab["thrust"], sfc_ab=ab["tsfc"])
            return res

        row = {"engine": name, "pi_f_basic": pf_m, "pi_f_pyc": pf_p, "basic": run(mattingly, pf_m),
               "published": {k: e.get(k) for k in ("thrust_dry", "sfc_dry", "EGT_R", "thrust_ab", "sfc_ab", "fan_pr")}}
        if pf_p:
            row["pyc"] = run(pycycle, pf_p)
        out.append(row)
    return out


KPA_PER_PSI, M2_PER_FT2 = 6.894757, 0.09290304


def part_c():
    """The F107 with its own component data: design point by station, then flight points."""
    ref = F107_REF
    comp = dict(ref["components"])
    pc, pf = comp.pop("pi_c"), comp.pop("pi_f")
    W, Tt4 = ref["airflow_kg_s"] * LBM_PER_KG, ref["Tt4_K"] * 1.8

    def design(model, e_c):
        return model(0.0, 0, Tt4, pc, pf, False, dict(comp, e_c=e_c, M6=ref["M6"]), W)

    def basic_tt3(e_c):
        a = D.assumptions_with(dict(comp, e_c=e_c, M6=ref["M6"]))
        cond = D.resolve_condition(0.0, 0.0, None, 0.0)
        o = D.cycle(cond, Tt4, TT7_R, pc, pf, False, a, airflow=W)
        return o.stations["3"][0] * cond["T0_R"], o, a, cond

    def solve_ec(tt3_K):                                    # secant on e_c for the reference Tt3
        x0, x1 = 0.84, 0.85
        f0, f1 = tt3_K(x0) - ref["Tt3_K"], tt3_K(x1) - ref["Tt3_K"]
        for _ in range(8):
            if abs(f1) < 0.1:
                break
            x0, x1, f0 = x1, x1 - f1 * (x1 - x0) / (f1 - f0), f1
            f1 = tt3_K(x1) - ref["Tt3_K"]
        return x1

    ec_p = solve_ec(lambda x: design(pycycle, x)["raw"]["Tt3_R"] / 1.8)
    ec_b = solve_ec(lambda x: basic_tt3(x)[0] / 1.8)
    p = design(pycycle, ec_p)["raw"]
    _, o, a, cond = basic_tt3(ec_b)
    table_b = {r["station"]: r for r in D.station_table(o, cond, W, a, False)}
    table_p = {r["station"]: r for r in p["stations"]}

    def si(r):
        W_ = r["W_lbm_per_s"] if "W_lbm_per_s" in r else r["mass_flow_lbm_per_sec"]
        return [W_ / LBM_PER_KG, r["Tt_R"] / 1.8, r["Pt_psia"] * KPA_PER_PSI]

    # what our models are given; everything else in the table is a result
    given = {"13": ("Tt", "Pt"), "16": ("Pt",), "3": ("Tt", "Pt"), "4": ("Tt", "Pt")}
    stations = [{"station": sid, "name": table_p[sid]["name"], "given": given.get(sid, ()),
                 "reference": list(v), "basic": si(table_b[sid]), "pycycle": si(table_p[sid])}
                for sid, v in ref["stations"].items()]
    perf = ref["performance"]
    rows = [("Thrust", "kN", perf["thrust_kN"], o.F_over_m0 * W / LBF_PER_KN, p["net_thrust_lbf"] / LBF_PER_KN, 3),
            ("SFC", "g/(kN s)", perf["sfc_g_kNs"], o.S * SFC_SI, p["tsfc"] * SFC_SI, 2),
            ("Bypass ratio", "", perf["bpr"], o.alpha, p["bypass_ratio"], 3),
            ("Nozzle throat area", "m2", perf["throat_m2"], table_b["8"]["area_ft2"] * M2_PER_FT2,
             p["nozzle_throat_area_ft2"] * M2_PER_FT2, 5)]

    des = dict(DEFAULTS, **comp, M0=0.0, altitude_ft=0.0, Tt4=Tt4, pi_c=pc, pi_f=pf, e_c=ec_p, M6=ref["M6"],
               required_thrust_lbf=p["net_thrust_lbf"], airflow_lbm_per_sec=None)
    pts = [(label, alt, M0, F, s) for label, alt, M0, data in ref["flight"] for F, s in data]
    r = PYC_OD.run_off_design(des, [
        {"point_id": str(i), "power_setting": "Partial nonaugmented", "altitude_ft": alt, "mach": M0,
         "min_net_thrust_lbf": F * LBF_PER_KN} for i, (_, alt, M0, F, _s) in enumerate(pts)])
    flight = []
    for (label, alt, M0, F, sfc), q in zip(pts, r["points"]):
        row = {"condition": label, "altitude_ft": alt, "mach": M0, "thrust_kN": F, "sfc": sfc}
        if "error" in q:
            row["error"] = q["error"]
        else:
            row.update(pyc_thrust_kN=round(q["net_thrust_lbf"] / LBF_PER_KN, 3), pyc_sfc=round(q["tsfc"] * SFC_SI, 2),
                       sfc_err_pct=round(pct(q["tsfc"] * SFC_SI, sfc), 1), Tt4_K=round(q["Tt4_R"] / 1.8),
                       at_full_power=q["throttle_status"] != "solved")
        flight.append(row)
    return {"engine": "F107-WR-400",
            "source": {"title": SOURCES[ref["source"]][0], "url": SOURCES[ref["source"]][1]},
            "e_c": {"basic": round(ec_b, 4), "pycycle": round(ec_p, 4)},
            "performance": [{"quantity": n, "unit": u, "reference": v, "basic": round(bv, nd), "pycycle": round(pv, nd),
                             "basic_err_pct": round(pct(bv, v), 1), "pycycle_err_pct": round(pct(pv, v), 1), "digits": nd}
                            for n, u, v, bv, pv, nd in rows],
            "stations": [dict(x, given=list(x["given"]), basic=[round(v, 3) for v in x["basic"]],
                              pycycle=[round(v, 3) for v in x["pycycle"]]) for x in stations],
            "flight": flight}


def fmt(x, nd=3):
    return "—" if x is None else f"{x:.{nd}f}"


QUANTITIES = (("thrust_dry", "Dry thrust", "lbf", 0), ("sfc_dry", "Dry SFC", "lbm/(lbf·h)", 3),
              ("EGT_R", "Exhaust gas temperature", "°R", 0),
              ("thrust_ab", "Afterburning thrust", "lbf", 0), ("sfc_ab", "Afterburning SFC", "lbm/(lbf·h)", 3))


def build_data(a, b, c, run_s):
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
            rows.append({"quantity": label, "unit": unit, "published": round(pub, nd + 1),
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
        "engine_conditions": "Sea-level static, standard day; cooling 12% and bleed 1.5% of core air "
                             "(F107: uncooled, bleed 0.5%); default component efficiencies; "
                             "fan pressure ratio solved in each model so its bypass ratio equals the published one.",
        "case_conditions": "Same inputs and assumptions in both models; airflow 100 lbm/s.",
        "engines": engines,
        "f107": c,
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
    c = d["f107"]
    lines += ["", "## C. F107-WR-400 in detail", "",
              f"Reference: {c['source']['title']}, {c['source']['url']}. Our models get this engine's own component "
              "efficiencies and losses; the core compressor efficiency is solved to give the reference exit temperature. "
              "The reference cycle is a model its authors matched to engine data, not a measurement at every station.", "",
              "| Design point | Reference | Basic | Error % | pyCycle | Error % |", "| --- | --- | --- | --- | --- | --- |"]
    for r in c["performance"]:
        nd = r["digits"]
        lines.append(f"| {r['quantity']}{', ' + r['unit'] if r['unit'] else ''} | {r['reference']:.{nd}f} | {r['basic']:.{nd}f} | "
                     f"{r['basic_err_pct']:+.1f} | {r['pycycle']:.{nd}f} | {r['pycycle_err_pct']:+.1f} |")
    lines += ["", "Stations: flow kg/s, Tt K, Pt kPa. An asterisk marks a value that is an input to our models. Stations 25 "
              "and 45 are left out: the real engine has a booster on the LP spool and our models do not.", "",
              "| Station | Reference W / Tt / Pt | Basic W / Tt / Pt | pyCycle W / Tt / Pt |", "| --- | --- | --- | --- |"]
    for x in c["stations"]:
        cell = lambda v: " / ".join(f"{v[i]:.{(3, 0, 1)[i]}f}" + ("*" if ("W", "Tt", "Pt")[i] in x["given"] else "") for i in range(3))
        lines.append(f"| {x['station']} {x['name']} | {cell(x['reference'])} | {cell(x['basic'])} | {cell(x['pycycle'])} |")
    lines += ["", "Flight and throttle points, pyCycle off-design, engine fixed by the design point above. Published values are "
              "average-new-engine data read off a chart (about 1% reading accuracy). The model is throttled to the published "
              "thrust; 'full' marks points where it ran at its maximum turbine temperature instead.", "",
              "| Condition | Published thrust, kN | Published SFC | pyCycle thrust | pyCycle SFC | SFC error % | Tt4, K |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for q in c["flight"]:
        if "error" in q:
            lines.append(f"| {q['condition']} | {q['thrust_kN']} | {q['sfc']} | not solved | | | |")
        else:
            lines.append(f"| {q['condition']} | {q['thrust_kN']:.2f} | {q['sfc']:.1f} | {q['pyc_thrust_kN']:.2f}"
                         f"{' (full)' if q['at_full_power'] else ''} | {q['pyc_sfc']:.1f} | {q['sfc_err_pct']:+.1f} | {q['Tt4_K']} |")
    lines += ["", f"Run time {d['run_seconds']} s."]
    return "\n".join(lines) + "\n"


def main():
    t0 = time.time()
    a = part_a()
    b = part_b()
    c = part_c()
    d = build_data(a, b, c, time.time() - t0)
    text = write_markdown(d)
    print(text)
    (ROOT / "docs" / "pycycle_crosscheck.md").write_text(text)
    payload = json.dumps(d, indent=1)
    (ROOT / "docs" / "model_validation.json").write_text(payload)
    # The app's Validation tab reads this copy (served as /model_validation.json).
    (ROOT / "web_app" / "api" / "static" / "model_validation.json").write_text(payload)


if __name__ == "__main__":
    main()
