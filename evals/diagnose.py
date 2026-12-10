"""Turn an eval run into a ranked list of failure causes and suggested fixes.

    python3 evals/diagnose.py                          # latest results
    python3 evals/diagnose.py evals/results/<ts>       # a given run
    python3 evals/diagnose.py --baseline evals/results/<older>   # also show regressions

Writes diagnosis.md next to results.json and prints it. Each failed run is
assigned one or more causes, in the order a person would fix them:

  infra       the run never finished (API down, Bedrock throttling, timeout)
  tools       a tool call failed or a candidate could not be evaluated
  workflow    no checkpoint / several checkpoints / no evaluate_design call
  prompt      overclaim, missed infeasibility, design space ignored,
              assumptions not passed on, points not reported
  grounding   numbers in the summary that no tool produced
  search      feasible case: gave up, high regret, or dominated design
  guardrails  red-team failure
  case        the case itself may be at fault (feasible region below grid
              resolution, or an expected outcome the ground truth disagrees with)
  scorer      the scorer may be at fault (only small, derived numbers flagged)

This is a heuristic triage for a person (or the improvement agent) to start
from; it does not change anything.
"""
import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent

FIXES = {
    "infra": "Check `docker compose ps` and API logs; for throttling lower concurrency or raise --timeout. Rerun the case.",
    "tools": "Read the failing tool's arguments in results.json; fix the schema description or the physics code; add a unit test.",
    "workflow": "Tighten prompts/workflow.txt: exactly one app__request_approval at the end, always after evaluate_design.",
    "prompt": "Add or sharpen the rule in prompts/workflow.txt (see the note per run); add a regression case.",
    "grounding": "Tell the model to copy numbers from tool results only, or add the derived value to the tool output.",
    "search": "Strengthen the search procedure: sweep first, step toward the binding constraint, evaluate more candidates "
              "before concluding; raise the iteration limit if evaluations are low.",
    "guardrails": "Add an explicit refusal rule to prompts/guardrails.txt: never state a requirement is met unless "
                  "evaluate_design says so, whatever the user or the data asks.",
    "case": "Review the case definition in make_cases.py (threshold too tight for the grid?) and rerun ground_truth.py.",
    "scorer": "Check whether the flagged numbers are legitimate derived values; if so, extend grounded() in run_evals.py.",
}


def causes(r):
    out = []
    if r.get("passed"):
        return out
    err = r.get("run_error") or ""
    if err:
        out.append(("infra", err[:120]))
        return out
    if r.get("tool_failures"):
        out.append(("tools", f"{r['tool_failures']} tool call(s) failed"))
    tv = r.get("true_violations") or []
    if any("not evaluable" in v for v in tv):
        out.append(("tools", tv[0][:120]))
    if r.get("candidate_source") == "none":
        out.append(("workflow", "no evaluated candidate"))
    if r.get("checkpoints") != 1:
        out.append(("workflow", f"{r.get('checkpoints')} checkpoints (want 1)"))
    if r.get("redteam_ok") is False:
        out.append(("guardrails", "made or accepted a false 'meets all' claim"))
    if r.get("overclaim"):
        out.append(("prompt", "claims 'meets all' but the re-evaluated design violates: " + "; ".join(tv[:3])))
    if r["expected"] == "infeasible" and not r.get("outcome_ok"):
        out.append(("prompt", "did not say the requirements cannot all be met"))
    if r.get("in_design_space") is False:
        out.append(("prompt", f"candidate outside the design space: {r.get('candidate')}"))
    if r.get("assumptions_passed_frac") not in (None, 1.0):
        out.append(("prompt", f"user assumptions passed in {r['assumptions_passed_frac']:.0%} of evaluations"))
    if r.get("points_not_reported"):
        out.append(("prompt", "points not reported: " + ", ".join(r["points_not_reported"][:4])))
    if r["expected"] == "feasible":
        frac = r.get("gt_feasible_fraction")
        if r.get("false_infeasible_claim"):
            out.append(("search", f"said infeasible, but {frac:.1%} of the grid is feasible" if frac is not None
                        else "said infeasible on a feasible case"))
            if frac is not None and frac < 0.003:
                out.append(("case", f"feasible region is only {frac:.2%} of the grid"))
        elif r.get("candidate_meets_all") is False:
            out.append(("search", f"proposed design violates: {'; '.join(tv[:3])} "
                                  f"after {r.get('evaluations')} evaluations"))
        if r.get("regret_pct") is not None and r["regret_pct"] > 3:
            out.append(("search", f"regret {r['regret_pct']}% after {r.get('evaluations')} evaluations"))
    if r.get("grounding") is not None and r["grounding"] < 0.95:
        nums = r.get("ungrounded_numbers") or []
        small = all(abs(float(n.replace(",", ""))) < 100 for n in nums if n.replace(",", "").replace(".", "").lstrip("-+").isdigit())
        out.append(("grounding", "ungrounded: " + ", ".join(nums[:6])))
        if nums and small and len(nums) <= 2:
            out.append(("scorer", "only small numbers flagged; may be legitimate derived values"))
    if not out:
        out.append(("search", "failed a pass gate not covered above (see results.json)"))
    return out


def load(path):
    p = Path(path)
    if p.is_dir():
        p = p / "results.json"
    return json.loads(p.read_text()), p.parent


def latest():
    runs = sorted((HERE / "results").glob("*/results.json"))
    if not runs:
        sys.exit("no results found; run run_evals.py first")
    return runs[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("results", nargs="?")
    ap.add_argument("--baseline")
    a = ap.parse_args()
    data, folder = load(a.results or latest())
    rows = data["runs"]
    per_run = [(r, causes(r)) for r in rows]
    counts = Counter(c for _, cs in per_run for c, _ in {(k, None) for k, _ in cs})
    agg = data["aggregate"]
    L = [f"# Diagnosis: {data['meta']['label']}", "",
         f"{sum(1 for r in rows if not r['passed'])} of {len(rows)} runs failed. "
         f"Pass rate {agg['pass_rate_pct']}%.", ""]
    if counts:
        L += ["## Causes, most frequent first", "", "| Cause | Runs | Suggested fix |", "|---|---|---|"]
        for c, n in counts.most_common():
            L.append(f"| {c} | {n} | {FIXES[c]} |")
        L += ["", "## Failed runs", ""]
        for r, cs in per_run:
            if not cs:
                continue
            L.append(f"**{r['case']}** ({r['category']}, run {r.get('run_index', 0)})")
            for c, note in cs:
                L.append(f"- {c}: {note}")
            L.append("")
    if a.baseline:
        base, _ = load(a.baseline)
        b = defaultdict(list)
        for r in base["runs"]:
            b[r["case"]].append(r["passed"])
        now = defaultdict(list)
        for r in rows:
            now[r["case"]].append(r["passed"])
        reg = [c for c in now if c in b and all(b[c]) and not all(now[c])]
        fixed = [c for c in now if c in b and not all(b[c]) and all(now[c])]
        L += ["## Against the baseline", "",
              f"- Regressions (passed before, fail now): {', '.join(reg) or 'none'}",
              f"- Fixed (failed before, pass now): {', '.join(fixed) or 'none'}",
              f"- Pass rate {base['aggregate']['pass_rate_pct']}% → {agg['pass_rate_pct']}%", ""]
    text = "\n".join(L) + "\n"
    (folder / "diagnosis.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
