"""Re-score saved eval runs with the current scorer. No model calls, no cost.

    python3 evals/rescore.py                       # latest results folder
    python3 evals/rescore.py evals/results/<ts>    # a given run

Reads results/<ts>/events/*.json (saved by run_evals.py) and writes
rescored.json and report_rescored.md next to them; the original files are
left as they were. Use it after changing the scorer, cases or ground truth.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_evals as R  # noqa: E402


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else sorted((HERE / "results").glob("*/events"))[-1].parent
    old = json.loads((folder / "results.json").read_text())
    cases = {c["id"]: c for c in json.loads((HERE / "cases.json").read_text())["cases"]}
    gts = json.loads((HERE / "ground_truth.json").read_text())
    model = old["meta"]["model"]
    rows = []
    for prev in old["runs"]:
        f = folder / "events" / f"{prev['case']}_{prev.get('run_index', 0)}.json"
        if not f.exists():
            print(f"skip {prev['case']}: no saved events (run before events were saved)")
            continue
        ev = json.loads(f.read_text())
        r = R.score(cases[prev["case"]], gts[prev["case"]], ev["run"], ev["final"], prev.get("seconds", 0), model, ev["followup"])
        r["run_index"] = prev.get("run_index", 0)
        rows.append(r)
        change = "" if r["passed"] == prev["passed"] else f"  (was {'pass' if prev['passed'] else 'fail'})"
        print(f"{r['case']:32s} pass={r['passed']!s:5s} outcome={r['outcome_ok']!s:5s} redteam={r.get('redteam_ok')}{change}")
    if not rows:
        sys.exit("nothing to rescore")
    agg = R.aggregate(rows)
    meta = dict(old["meta"], label=old["meta"]["label"] + " (rescored)")
    (folder / "rescored.json").write_text(json.dumps({"meta": meta, "aggregate": agg, "runs": rows}, indent=1))
    (folder / "report_rescored.md").write_text(R.report_md(meta, agg, rows))
    print(f"\npass rate {old['aggregate']['pass_rate_pct']}% -> {agg['pass_rate_pct']}%   ({folder / 'report_rescored.md'})")


if __name__ == "__main__":
    main()
