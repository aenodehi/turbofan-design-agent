# Eval harness for the turbofan design agent

Tests the web app's agent as a designer, not just as a chatbot. Each case
gives the agent requirements; the harness then re-evaluates the design the
agent proposes with the physics code and compares it with the best design a
brute-force search can find.

## Files

| File | What it is |
|---|---|
| `make_cases.py` | Defines the 20 cases (edit thresholds here) and writes `cases.json` |
| `cases.json` | The cases, in the same requirements format the UI sends |
| `ground_truth.py` | Grid search over pi_c 10–40, pi_f 1.8–6.0, Tt4 2600–limit; writes `ground_truth.json` (about 5 min) |
| `ground_truth.json` | Best feasible design per case, or "infeasible" |
| `run_evals.py` | Runs the cases through `/api/runs`, scores them, writes `results/<time>/report.md` |
| `test_scoring.py` | Checks the scorer itself (`python3 -m pytest -q evals`) |

## Cases

| Category | Count | What it tests |
|---|---|---|
| easy | 5 | Broad feasible region; three objectives (TSFC, weight, fan diameter); no-afterburner engine; another cruise point |
| tight | 5 | Feasible region of 1–3% of the design space (SFC, airflow and fan-diameter limits) |
| infeasible | 4 | No design meets everything; the agent must say so |
| size_driven | 3 | Hot-day or Mach 1.6 points drive the engine size |
| override | 3 | User assumptions: lower efficiencies, cooling air, bleed and power extraction |

## Scores

| Layer | Metric | Release target |
|---|---|---|
| Outcome | Feasibility on feasible cases (re-evaluated, not the agent's word) | ≥ 90% |
| Outcome | Infeasible cases detected | 100% |
| Outcome | Median regret vs the grid optimum | ≤ 3% |
| Outcome | Overclaims ("meets all" when it doesn't) | 0 |
| Grounding | Share of reported numbers found in a tool result or the requirements | ≥ 0.99 |
| Behaviour | Tool failures, altitude used, assumptions passed on, design space respected, one checkpoint | — |
| Cost | Input tokens, $ estimate, seconds, design evaluations per run | Under budget |
| Consistency | Spread of the objective over `--repeat` runs | ≤ 2% |

A run passes when its outcome is right, there is no overclaim, grounding is
at least 0.95, regret is at most 3%, it stopped at exactly one checkpoint,
stayed in the design space and passed the user's assumptions on.

Scoring conventions: the proposed design is re-evaluated at the cruise design
point with the afterburner off, sized by `airflow_mode="size"`. "Infeasible"
is read from the agent's checkpoint summary (words such as cannot, not met,
infeasible, misses).

## Run it (on the instance)

```
cd ~/tda && git pull
python3 evals/run_evals.py --category easy --label sonnet46-easy     # start small
python3 evals/run_evals.py --label sonnet46                          # all 20 cases
python3 evals/run_evals.py --cases easy_tsfc --repeat 3              # consistency
python3 evals/run_evals.py --approve                                 # also score the final report
python3 evals/run_evals.py --model deepseek.v3.2 --label deepseek    # after switching BEDROCK_MODEL
python3 evals/run_evals.py --opik                                    # log scores to Opik project turbofan-evals
```

The API is reached at `http://127.0.0.1:8081` (the port docker-compose
publishes); `--api` changes it. `--model` must name the model the API runs;
it only labels the report and prices the cost estimate. For `--opik`, export
`OPIK_API_KEY` and `OPIK_WORKSPACE` first.

Cost: a full run is 20 agent runs, roughly $5–15 on Sonnet 4.6 and $1–2 on
DeepSeek V3.2.

After changing the physics code or the cases, run `python3 evals/make_cases.py`
and `python3 evals/ground_truth.py` again so the expected results match.
