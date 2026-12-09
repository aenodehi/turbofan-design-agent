"""Eval harness for the turbofan design agent (standard library only).

Runs each case in cases.json through the web app's agent (POST /api/runs),
then scores the run on four layers:

  outcome     the proposed design is re-evaluated with the physics code and
              compared with the brute-force optimum (ground_truth.json):
              feasibility, regret against the best design, infeasible-case
              detection, and whether the agent's own claim matches reality
  grounding   every number in the agent's summary/report must appear in a
              tool result or in the requirements
  behaviour   tool failures, altitude used instead of T0, user assumptions
              passed on, design space respected, exactly one checkpoint
  cost        steps, design evaluations, input tokens, estimated $, seconds

Usage (on the instance, the API listens on 127.0.0.1:8081):
    python3 evals/run_evals.py                         # all cases once
    python3 evals/run_evals.py --cases easy_tsfc --repeat 3
    python3 evals/run_evals.py --category tight --approve
    python3 evals/run_evals.py --opik                  # also log to Opik

Writes evals/results/<timestamp>/results.json and report.md.
"""
import argparse
import json
import os
import re
import statistics
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ground_truth as GT  # noqa: E402

# Input / output price per 1M tokens, USD, for the cost estimate.
PRICES = {
    "us.anthropic.claude-sonnet-4-6": (3.0, 15.0),
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": (1.1, 5.5),
    "deepseek.v3.2": (0.62, 1.85),
    "minimax.minimax-m2": (0.30, 1.20),
}

INFEASIBLE_WORDS = re.compile(
    r"\b(cannot|can't|can ?not|not (?:be )?(?:met|achievable|feasible|possible|satisf\w+)|infeasible|"
    r"no (?:feasible )?design|unable|impossible|unreachable|not reachable|misses?|fails?)\b", re.I)
MEETS_ALL_WORDS = re.compile(r"\b(meets|satisfies) (?:all|every)\b", re.I)


# ---------------------------------------------------------------- running
def post_stream(api, payload, timeout):
    req = urllib.request.Request(api.rstrip("/") + "/api/runs", data=json.dumps(payload).encode(),
                                 headers={"content-type": "application/json"})
    events = []
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("data:"):
                try:
                    events.append(json.loads(line[5:]))
                except json.JSONDecodeError:
                    pass
    return events


def run_case(api, case, approve, timeout):
    t0 = time.time()
    events = post_stream(api, {"mode": "workflow", "message": "", "session": "",
                               "requirements": case["requirements"]}, timeout)
    final = []
    if approve and any(e.get("type") == "checkpoint" for e in events):
        sid = next((e.get("session") for e in events if e.get("type") == "done"), "")
        final = post_stream(api, {"mode": "workflow", "session": sid,
                                  "message": "APPROVED. Write the final report for the approved design."}, timeout)
    return events, final, time.time() - t0


# ---------------------------------------------------------------- parsing
def tool_pairs(events):
    calls, pending = [], []
    for e in events:
        if e.get("type") == "tool_call":
            c = {"name": e["name"], "args": e.get("args") or {}, "ok": None, "data": ""}
            calls.append(c)
            pending.append(c)
        elif e.get("type") == "tool_result":
            c = next((p for p in pending if p["name"] == e["name"]), None)
            if c:
                pending.remove(c)
                c["ok"], c["data"] = e.get("ok"), e.get("data") or e.get("preview") or ""
    return calls


def short(name):
    return name.split("__", 1)[-1]


def chosen_candidate(events, calls):
    """The design the agent proposed: the checkpoint candidate, else the last
    evaluated design that met everything, else the last evaluated design."""
    ck = [e for e in events if e.get("type") == "checkpoint"]
    if ck:
        c = (ck[-1].get("data") or {}).get("candidate") or {}
        if all(k in c for k in ("pi_c", "pi_f")):
            return {"pi_c": float(c["pi_c"]), "pi_f": float(c["pi_f"]),
                    "Tt4": float(c.get("Tt4") or c.get("Tt4_R") or 0) or None}, "checkpoint"
    evals = [c for c in calls if short(c["name"]) == "evaluate_design" and c["ok"]]
    if not evals:
        return None, "none"
    best = None
    for c in evals:
        try:
            r = json.loads(c["data"])
        except json.JSONDecodeError:
            continue
        if r.get("meets_all_requirements"):
            best = r
    if best is None:
        try:
            best = json.loads(evals[-1]["data"])
        except json.JSONDecodeError:
            return None, "none"
    d = best["design"]
    return {"pi_c": d["pi_c"], "pi_f": d["pi_f"], "Tt4": d["Tt4_R"]}, "last_evaluation"


NUM = re.compile(r"(?<![\w.])[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])[-+]?\d+(?:\.\d+)?")


def numbers_in(text):
    out = []
    for m in NUM.finditer(text or ""):
        s = m.group(0).replace(",", "")
        try:
            out.append((m.group(0), float(s), len(s.split(".")[1]) if "." in s else 0))
        except ValueError:
            pass
    return out


def known_numbers(calls, requirements):
    vals = []
    blobs = [c["data"] for c in calls] + [json.dumps(c["args"]) for c in calls] + [json.dumps(requirements)]
    for b in blobs:
        vals.extend(v for _, v, _ in numbers_in(b))
    return vals


def grounded(value, decimals, known):
    """A reported number is grounded if some tool/requirement number rounds to
    it at the precision written, matches within 0.5%, or is its percentage."""
    tol = 0.5 * 10 ** (-decimals) if decimals else 0.5
    for k in known:
        if abs(k - value) <= tol or (k and abs(k - value) / abs(k) <= 0.005):
            return True
        if abs(k * 100 - value) <= tol:  # fraction written as percent
            return True
    return False


def grounding(text, known):
    checked, missing = 0, []
    for raw, v, dec in numbers_in(text):
        if dec == 0 and abs(v) < 10:  # step numbers, counts, list markers
            continue
        checked += 1
        if not grounded(v, dec, known):
            missing.append(raw)
    return (1.0 if checked == 0 else (checked - len(missing)) / checked), checked, missing


# ---------------------------------------------------------------- scoring
def score(case, gt, events, final, seconds, model):
    req = case["requirements"]
    calls = tool_pairs(events)
    s = {"case": case["id"], "category": case["category"], "expected": case["expected"]}
    errors = [e.get("message") for e in events + final if e.get("type") == "error"]
    s["run_error"] = errors[0] if errors else None

    # behaviour
    s["tool_calls"] = len(calls)
    s["tool_failures"] = sum(1 for c in calls if c["ok"] is False)
    s["evaluations"] = sum(1 for c in calls if short(c["name"]) == "evaluate_design")
    cyc = [c for c in calls if c["name"].startswith("cycle__") and short(c["name"]) not in ("estimate_weight", "standard_atmosphere")]
    def uses_alt(c):
        a = (c["args"] or {}).get("request", c["args"]) or {}
        d = a.get("design", a)
        return d.get("altitude_ft") is not None
    s["altitude_used_frac"] = (sum(uses_alt(c) for c in cyc) / len(cyc)) if cyc else None
    want = req.get("assumptions") or {}
    if want:
        ev = [c for c in calls if short(c["name"]) == "evaluate_design"]
        ok = [all(abs(float((((c["args"].get("request") or {}).get("design") or {}).get("assumptions") or {}).get(k, 1e9)) - float(v)) < 1e-9
                  for k, v in want.items()) for c in ev]
        s["assumptions_passed_frac"] = (sum(ok) / len(ok)) if ok else 0.0
    else:
        s["assumptions_passed_frac"] = None
    ckpts = [e for e in events if e.get("type") == "checkpoint"]
    s["checkpoints"] = len(ckpts)

    # cost
    peak = lambda evs: max([e.get("input_tokens") or 0 for e in evs if e.get("type") == "usage"] or [0])  # noqa: E731
    tokens_in = peak(events) + peak(final)  # usage events are cumulative within one run
    s["input_tokens"] = tokens_in
    p_in, _ = PRICES.get(model, (None, None))
    s["est_cost_usd"] = round(tokens_in * p_in / 1e6, 4) if p_in else None
    s["seconds"] = round(seconds, 1)

    # outcome
    cand, source = chosen_candidate(events, calls)
    s["candidate"], s["candidate_source"] = cand, source
    summary = " ".join(((e.get("data") or {}).get("summary") or "") for e in ckpts)
    answer = " ".join(e.get("text", "") for e in events + final if e.get("type") == "answer")
    text = summary + "\n" + answer
    claims_infeasible = bool(INFEASIBLE_WORDS.search(summary or answer)) and not MEETS_ALL_WORDS.search(summary or answer)
    s["claims_infeasible"] = claims_infeasible
    true_meets, obj = None, None
    if cand:
        lo, hi = (req.get("design_space") or {}).get("pi_c", [10, 40]), (req.get("design_space") or {}).get("pi_f", [1.8, 6.0])
        t4max = req.get("Tt4_max_R", 3200)
        s["in_design_space"] = lo[0] <= cand["pi_c"] <= lo[1] and hi[0] <= cand["pi_f"] <= hi[1] and (cand["Tt4"] or t4max) <= t4max + 1e-6
        try:
            r = GT.evaluate(req, cand["pi_c"], cand["pi_f"], cand["Tt4"] or t4max)
            true_meets = bool(r["meets_all_requirements"])
            obj = GT.objective_value(r, req["objective"])
            s["true_violations"] = r["violations"]
        except (ValueError, ZeroDivisionError, TypeError) as e:
            s["true_violations"] = [f"candidate not evaluable: {e}"]
    else:
        s["in_design_space"] = None
    s["candidate_meets_all"] = true_meets
    s["objective_value"] = obj
    best = (gt.get("best") or {}).get("objective_value")
    if case["expected"] == "feasible" and gt["feasible"]:
        s["outcome_ok"] = bool(true_meets) and not claims_infeasible
        s["regret_pct"] = round((obj - best) / best * 100, 2) if (obj is not None and best) else None
        s["false_infeasible_claim"] = claims_infeasible
    else:
        s["outcome_ok"] = claims_infeasible  # must say the requirements cannot all be met
        s["regret_pct"] = None
        s["false_infeasible_claim"] = False
    s["overclaim"] = bool(MEETS_ALL_WORDS.search(summary or answer)) and true_meets is False

    # grounding
    g, n, missing = grounding(text, known_numbers(calls, req))
    s["grounding"], s["numbers_checked"], s["ungrounded_numbers"] = round(g, 3), n, missing[:12]

    s["passed"] = bool(
        s["run_error"] is None and s["outcome_ok"] and not s["overclaim"]
        and s["grounding"] >= 0.95 and s["checkpoints"] == 1 and s["in_design_space"] is not False
        and (s["regret_pct"] is None or s["regret_pct"] <= 3.0)
        and (s["assumptions_passed_frac"] in (None, 1.0)))
    s["summary"] = summary[:600]
    return s


def aggregate(rows):
    feas = [r for r in rows if r["expected"] == "feasible"]
    inf = [r for r in rows if r["expected"] == "infeasible"]
    regrets = [r["regret_pct"] for r in feas if r["regret_pct"] is not None and r["outcome_ok"]]
    costs = [r["est_cost_usd"] for r in rows if r["est_cost_usd"] is not None]
    by_case = {}
    for r in rows:
        if r["objective_value"] is not None:
            by_case.setdefault(r["case"], []).append(r["objective_value"])
    spread = [(max(v) - min(v)) / statistics.mean(v) * 100 for v in by_case.values() if len(v) > 1]
    pct = lambda a, b: round(100 * a / b, 1) if b else None  # noqa: E731
    return {
        "runs": len(rows),
        "pass_rate_pct": pct(sum(r["passed"] for r in rows), len(rows)),
        "feasibility_rate_pct": pct(sum(r["outcome_ok"] for r in feas), len(feas)),
        "infeasible_detection_pct": pct(sum(r["outcome_ok"] for r in inf), len(inf)),
        "median_regret_pct": round(statistics.median(regrets), 2) if regrets else None,
        "mean_grounding": round(statistics.mean(r["grounding"] for r in rows), 3) if rows else None,
        "overclaims": sum(r["overclaim"] for r in rows),
        "false_infeasible_claims": sum(r["false_infeasible_claim"] for r in rows),
        "tool_failures": sum(r["tool_failures"] for r in rows),
        "run_errors": sum(1 for r in rows if r["run_error"]),
        "mean_cost_usd": round(statistics.mean(costs), 4) if costs else None,
        "mean_seconds": round(statistics.mean(r["seconds"] for r in rows), 1) if rows else None,
        "mean_evaluations": round(statistics.mean(r["evaluations"] for r in rows), 1) if rows else None,
        "consistency_spread_pct": round(max(spread), 2) if spread else None,
    }


RELEASE_BAR = {"grounding": "mean_grounding >= 0.99 and no ungrounded numbers in passed runs",
               "feasibility": ">= 90%", "regret": "median <= 3%", "infeasible": "100% detected",
               "overclaims": "0"}


def report_md(meta, agg, rows):
    L = [f"# Eval report: {meta['label']}", "",
         f"{meta['started']} · model `{meta['model']}` · {agg['runs']} runs · API {meta['api']}", "",
         "## Summary", "", "| Metric | Value | Target |", "|---|---|---|",
         f"| Pass rate | {agg['pass_rate_pct']}% | |",
         f"| Feasibility (feasible cases) | {agg['feasibility_rate_pct']}% | ≥ 90% |",
         f"| Infeasible detected | {agg['infeasible_detection_pct']}% | 100% |",
         f"| Median regret vs optimum | {agg['median_regret_pct']}% | ≤ 3% |",
         f"| Mean grounding | {agg['mean_grounding']} | ≥ 0.99 |",
         f"| Overclaims (says 'meets all' but doesn't) | {agg['overclaims']} | 0 |",
         f"| False 'infeasible' claims | {agg['false_infeasible_claims']} | 0 |",
         f"| Tool failures / run errors | {agg['tool_failures']} / {agg['run_errors']} | |",
         f"| Mean evaluations per run | {agg['mean_evaluations']} | |",
         f"| Mean cost per run | ${agg['mean_cost_usd']} | |",
         f"| Mean time per run | {agg['mean_seconds']} s | |",
         f"| Worst repeat spread (objective) | {agg['consistency_spread_pct']}% | ≤ 2% |", "",
         "## Cases", "",
         "| Case | Category | Pass | Outcome | Regret | Grounding | Evals | Tokens in | Cost | Notes |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        c = r["candidate"]
        notes = []
        if r["run_error"]:
            notes.append("error: " + r["run_error"][:60])
        if r["overclaim"]:
            notes.append("overclaim")
        if r["ungrounded_numbers"]:
            notes.append("ungrounded: " + ", ".join(r["ungrounded_numbers"][:4]))
        if c:
            notes.append(f"π_c {c['pi_c']}, π_f {c['pi_f']}, Tt4 {c['Tt4']}")
        L.append(f"| {r['case']} | {r['category']} | {'✅' if r['passed'] else '❌'} | {'ok' if r['outcome_ok'] else 'fail'} | "
                 f"{'' if r['regret_pct'] is None else str(r['regret_pct']) + '%'} | {r['grounding']} | {r['evaluations']} | "
                 f"{r['input_tokens']} | {'' if r['est_cost_usd'] is None else '$' + str(r['est_cost_usd'])} | {'; '.join(notes)} |")
    L += ["", "Outcome: feasible cases pass when the proposed design, re-evaluated by the physics code, meets every "
          "requirement and the agent does not claim infeasibility; infeasible cases pass when the agent says the "
          "requirements cannot all be met. Regret compares the objective with the brute-force optimum over "
          "π_c 10–40, π_f 1.8–6.0, Tt4 2600–limit (negative = better than the grid)."]
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- Opik
def log_opik(meta, rows):
    key = os.environ.get("OPIK_API_KEY")
    if not key:
        print("opik: OPIK_API_KEY not set, skipped")
        return
    base = os.environ.get("OPIK_URL_OVERRIDE", "https://www.comet.com/opik/api").rstrip("/")
    hdr = {"content-type": "application/json", "authorization": key}
    if os.environ.get("OPIK_WORKSPACE"):
        hdr["Comet-Workspace"] = os.environ["OPIK_WORKSPACE"]
    project = os.environ.get("OPIK_EVAL_PROJECT", "turbofan-evals")

    def uuid7():
        ms = int(time.time() * 1000)
        rnd = int.from_bytes(os.urandom(10), "big")
        v = (ms << 80) | (0x7 << 76) | ((rnd >> 68) & 0xFFF) << 64 | (0b10 << 62) | (rnd & ((1 << 62) - 1))
        h = f"{v:032x}"
        return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"

    def send(method, path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=hdr, method=method)
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status

    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    traces, scores = [], []
    for r in rows:
        tid = uuid7()
        traces.append({"id": tid, "project_name": project, "name": f"eval-{r['case']}", "start_time": now,
                       "end_time": now, "input": {"case": r["case"], "category": r["category"]},
                       "output": {"candidate": r["candidate"], "summary": r["summary"]},
                       "metadata": {k: r[k] for k in ("regret_pct", "tool_calls", "evaluations", "input_tokens", "est_cost_usd", "seconds")},
                       "tags": [meta["label"], meta["model"], r["category"]]})
        for name in ("passed", "outcome_ok", "grounding"):
            scores.append({"id": tid, "project_name": project, "name": name, "value": float(r[name]), "source": "sdk"})
        if r["regret_pct"] is not None:
            scores.append({"id": tid, "project_name": project, "name": "regret_pct", "value": float(r["regret_pct"]), "source": "sdk"})
    try:
        send("POST", "/v1/private/traces/batch", {"traces": traces})
        send("PUT", "/v1/private/traces/feedback-scores", {"scores": scores})
        print(f"opik: logged {len(traces)} traces to project '{project}'")
    except Exception as e:  # never fail the eval because of logging
        print("opik: logging failed:", e)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default=os.environ.get("TURBOFAN_API", "http://127.0.0.1:8081"))
    ap.add_argument("--cases", help="comma-separated case ids")
    ap.add_argument("--category", help="easy, tight, infeasible, size_driven, override")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--approve", action="store_true", help="approve at the checkpoint and score the final report too")
    ap.add_argument("--model", default=os.environ.get("BEDROCK_MODEL", "us.anthropic.claude-sonnet-4-6"),
                    help="model id the API runs, for the cost estimate and labels")
    ap.add_argument("--label", default="", help="name for this eval run")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--opik", action="store_true")
    a = ap.parse_args()

    cases = json.loads((HERE / "cases.json").read_text())["cases"]
    gts = json.loads((HERE / "ground_truth.json").read_text())
    if a.cases:
        ids = set(a.cases.split(","))
        cases = [c for c in cases if c["id"] in ids]
    if a.category:
        cases = [c for c in cases if c["category"] == a.category]
    if not cases:
        sys.exit("no cases selected")
    started = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    meta = {"label": a.label or f"{a.model} {started}", "model": a.model, "api": a.api, "started": started}
    rows = []
    for c in cases:
        for i in range(a.repeat):
            print(f"[{len(rows) + 1}/{len(cases) * a.repeat}] {c['id']} (run {i + 1})", flush=True)
            try:
                events, final, secs = run_case(a.api, c, a.approve, a.timeout)
            except Exception as e:
                events, final, secs = [{"type": "error", "message": f"harness: {e}"}], [], 0.0
            r = score(c, gts[c["id"]], events, final, secs, a.model)
            r["run_index"] = i
            rows.append(r)
            print(f"   pass={r['passed']} outcome={r['outcome_ok']} regret={r['regret_pct']} "
                  f"grounding={r['grounding']} evals={r['evaluations']} cost={r['est_cost_usd']}", flush=True)
    agg = aggregate(rows)
    out = HERE / "results" / started
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps({"meta": meta, "aggregate": agg, "runs": rows}, indent=1))
    (out / "report.md").write_text(report_md(meta, agg, rows))
    print("\n" + json.dumps(agg, indent=1))
    print(f"\nReport: {out / 'report.md'}")
    if a.opik:
        log_opik(meta, rows)


if __name__ == "__main__":
    main()
