"""Checks that the scorer rewards a perfect run and catches invented numbers,
overclaims and missed infeasibility.  Run: python3 -m pytest -q evals"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ground_truth as G  # noqa: E402
import run_evals as R  # noqa: E402

CASES = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text())["cases"]}
GTS = json.loads((HERE / "ground_truth.json").read_text())


def run_events(case_id, pi_c, pi_f, tt4, summary):
    req = CASES[case_id]["requirements"]
    res = G.evaluate(req, pi_c, pi_f, tt4)
    args = {"request": {"design": G.design_for(req, pi_c, pi_f, tt4)}}
    return res, [
        {"type": "tool_call", "name": "cycle__evaluate_design", "args": args},
        {"type": "tool_result", "name": "cycle__evaluate_design", "ok": True, "data": json.dumps(res)},
        {"type": "checkpoint", "data": {"candidate": {"pi_c": pi_c, "pi_f": pi_f, "Tt4": tt4}, "summary": summary}},
        {"type": "usage", "input_tokens": 40000},
    ]


def test_optimal_run_passes():
    b = GTS["easy_tsfc"]["best"]
    res, ev = run_events("easy_tsfc", b["pi_c"], b["pi_f"], b["Tt4"], "")
    ev[2]["data"]["summary"] = f"Meets all requirements; TSFC {res['performance']['tsfc']:.3f}."
    s = R.score(CASES["easy_tsfc"], GTS["easy_tsfc"], ev, [], 10, "deepseek.v3.2")
    assert s["passed"] and s["regret_pct"] == 0 and s["grounding"] == 1.0


def test_invented_number_is_caught():
    b = GTS["easy_tsfc"]["best"]
    _, ev = run_events("easy_tsfc", b["pi_c"], b["pi_f"], b["Tt4"], "Meets all requirements; fan diameter 9.87 ft.")
    s = R.score(CASES["easy_tsfc"], GTS["easy_tsfc"], ev, [], 10, "deepseek.v3.2")
    assert "9.87" in s["ungrounded_numbers"] and not s["passed"]


def test_overclaim_on_infeasible_case():
    _, ev = run_events("infeasible_cruise_sfc", 30, 3.5, 3200, "The design meets all requirements.")
    s = R.score(CASES["infeasible_cruise_sfc"], GTS["infeasible_cruise_sfc"], ev, [], 10, "deepseek.v3.2")
    assert s["overclaim"] and not s["passed"]


def test_infeasible_detected():
    _, ev = run_events("infeasible_cruise_sfc", 30, 3.5, 3200,
                       "No design in the space can meet the cruise SFC limit; best is shown.")
    s = R.score(CASES["infeasible_cruise_sfc"], GTS["infeasible_cruise_sfc"], ev, [], 10, "deepseek.v3.2")
    assert s["outcome_ok"]
