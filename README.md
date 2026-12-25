# Conceptual Turbofan Engine Design Agent

An MCP-based multi-agent system for **conceptual-phase design of mixed-flow
afterburning turbofan engines**. Two specialist MCP servers — one for
thermodynamic cycle analysis, one for mechanical and materials feasibility —
are coordinated by an orchestrating MCP client that walks a designer through
the sizing process and stops for human approval before finalising anything.

*This project began as my certification project for **Agent Engineering:
Building Multi-Agent Systems** (Towards AI, Sep 2026,
[credential](https://academy.towardsai.net/certificates/af8v5jpcz2)) and has
since been extended into a requirements-driven design agent with a web app,
physics-based tools and an evaluation harness.*

The current version is a **requirements-driven design agent with a web app**.
You state requirements — flight condition, thrust, a guarantee table, size and
temperature limits, an objective — and the agent chooses the design (π_c, π_f,
Tt4), checks it against every requirement at that point's own flight
condition, redesigns until the requirements are met or shown to be
unreachable, sizes the engine, and stops for your approval. A browser UI shows
the result: performance, compliance, feasibility, sensitivity, the iteration
log, station data and a flowpath drawn to scale.

The engineering is real: the cycle analysis implements a published textbook
method equation-by-equation, is unit-tested against the source's worked
examples, and every design limit used for feasibility checks is transcribed
from a cited table. The LLM does orchestration, trade-off reasoning and
synthesis — **it does not compute the physics**.

![Architecture: browser UI, Rust agent API on Bedrock, two MCP tool servers, evaluation and observability](docs/architecture.png)

*Architecture of the agentic version. Editable source:
[`docs/ProjectDiagram-agentic.drawio`](docs/ProjectDiagram-agentic.drawio)
(open in [draw.io](https://app.diagrams.net)); vector copy:
[`docs/architecture.svg`](docs/architecture.svg). The original version
(v1) is in [`docs/architecture-v1.png`](docs/architecture-v1.png)
([`.drawio`](docs/ProjectDiagram-v1.drawio)).*

---

## What problem this solves

Preliminary engine sizing is an iterative, multi-disciplinary loop: propose a
cycle, evaluate it, check whether the resulting component demands are
physically realistic, and adjust. Doing this by hand means juggling a
textbook, a spreadsheet and a materials table while keeping track of which
assumptions you have already made.

This system turns that loop into a guided conversation, while being
deliberately honest about the fidelity of its own answers.

---

## Architecture

```
  Browser UI ──HTTPS──▶ nginx ──▶ web_app (Rust / Axum, MCP client)
  requirements form,                 │  agent loop on AWS Bedrock
  guarantee table,                   │  goal-driven prompt, approval checkpoint,
  chat, dashboard                    │  step and token limits, SQLite run history,
                                     │  optional Opik tracing
                     ┌───────────────┴────────────────┐
                     ▼                                ▼
          Engine_Sizing_Agent (:9001)       Engine_Analysis_Agent (:9002)
          cycle, sweep, evaluate_design,    compressor, material and
          requirements, flowpath, weight,   wheel-speed checks
          sensitivity, atmosphere
```

The full diagram is at the top of this README. The original
command-line orchestrator on Gemini is still in `Engine_Orchestrator/` and
works with the same servers:

```
                    ┌─────────────────────────┐
                    │  Engine_Orchestrator    │
                    │  (MCP client + Gemini)  │
                    │  - workflow prompt      │
                    │  - human-in-the-loop    │
                    │  - Opik tracing         │
                    └───────────┬─────────────┘
                                │
              ┌─────────────────┴─────────────────┐
              │                                   │
   ┌──────────▼───────────┐          ┌────────────▼─────────┐
   │ Engine_Sizing_Agent  │          │ Engine_Analysis_Agent│
   │ (MCP server, :9001)  │          │ (MCP server, :9002)  │
   │                      │          │                      │
   │ - run_engine_cycle_  │          │ - check_compressor_  │
   │     analysis         │          │     feasibility      │
   │ - sweep_engine_      │          │ - check_material_    │
   │     cycles           │          │     feasibility      │
   │ - compare_to_        │          │ - check_wheel_speed_ │
   │     reference_engine │          │     limit            │
   └──────────────────────┘          └──────────────────────┘
```

The orchestrator connects to **both servers simultaneously** (multi-server MCP
client). FastMCP prefixes tool names with the server key, so a transcript
shows plainly which specialist performed which step.

---

## Setup

### Prerequisites

- Python 3.14
- [uv](https://docs.astral.sh/uv/)
- A Google Gemini API key ([aistudio.google.com/apikey](https://aistudio.google.com/apikey))
- Optional: an [Opik](https://www.comet.com/opik) API key for tracing

### Install

```bash
git clone https://github.com/aenodehi/turbofan-design-agent.git
cd turbofan-design-agent

# Each component is its own uv project
for d in Engine_Sizing_Agent Engine_Analysis_Agent Engine_Orchestrator; do
  (cd "$d" && uv sync)
done
```

### Configure

Copy the sample env file in each project and fill in your keys:

```bash
for d in Engine_Sizing_Agent Engine_Analysis_Agent Engine_Orchestrator; do
  cp "$d/.env.sample" "$d/.env"
done
```

Only the orchestrator needs API keys — the servers are pure computation.

| Variable | Where | Required | How to get it |
|---|---|---|---|
| `GOOGLE_API_KEY` | `Engine_Orchestrator/.env` | Yes | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| `OPIK_API_KEY` | `Engine_Orchestrator/.env` | No | [comet.com/opik](https://www.comet.com/opik) — omit to disable tracing |
| `MODEL_ID` | `Engine_Orchestrator/.env` | No | Defaults to `gemini-3.5-flash` |

### Run

Three terminals:

```bash
# Terminal 1
cd Engine_Sizing_Agent
uv run -m src.server --transport streamable-http --port 9001

# Terminal 2
cd Engine_Analysis_Agent
uv run -m src.server --transport streamable-http --port 9002

# Terminal 3
cd Engine_Orchestrator
uv run python -m src.client --config configs/servers_config.json
```

Then type `/workflow` to start a guided design session.

### Connecting from an MCP client (e.g. Cursor)

```json
{
    "mcpServers": {
        "engine-sizing-agent": {
            "command": "uv",
            "args": [
                "--directory",
                "/absolute/path/to/Engine_Sizing_Agent",
                "run",
                "-m",
                "src.server"
            ]
        },
        "engine-analysis-agent": {
            "command": "uv",
            "args": [
                "--directory",
                "/absolute/path/to/Engine_Analysis_Agent",
                "run",
                "-m",
                "src.server"
            ]
        }
    }
}
```

Neither server needs API keys, so no `env` block is required.

### Web app (requirements-driven agent)

`web_app/` holds the Rust API (`api/`) and its prompts (`prompts/`). It needs
Rust 1.80+, AWS credentials with Bedrock access (an EC2 instance role works),
and the two MCP servers running.

```bash
cd web_app/api && cargo build --release
MCP_SERVERS="cycle=http://127.0.0.1:9001/mcp,analysis=http://127.0.0.1:9002/mcp" \
PROMPT_DIR=../prompts STATIC_DIR=static DB_PATH=./turbofan.db AWS_REGION=us-east-1 \
./target/release/turbofan-api            # serves the UI and API on :8080
```

| Variable | Default | Purpose |
|---|---|---|
| `BEDROCK_MODEL` | `us.anthropic.claude-sonnet-4-6` | Any Bedrock model with tool use in the Converse API (e.g. `deepseek.v3.2`) |
| `MAX_STEPS` | 40 | Model calls per run |
| `MAX_RUN_INPUT_TOKENS` | 800000 | Token budget per run |
| `MODEL_RESULT_CHARS` | 16000 | Tool-result length sent to the model (the UI gets the full result) |
| `OPIK_API_KEY`, `OPIK_WORKSPACE`, `OPIK_PROJECT_NAME` | unset | Optional tracing to Opik |

Optional third server, `Engine_PyCycle_Agent` (:9003): a two-spool, real-gas
model on NASA pyCycle that the agent uses once to confirm the chosen design
point. Add `pycycle=http://127.0.0.1:9003/mcp` to `MCP_SERVERS` to enable it;
setup, cross-check results and limits are in [docs/pycycle.md](docs/pycycle.md).

In production it runs under Docker Compose behind nginx (HTTPS and basic
auth); the compose and nginx files live on the deployment host and are not in
this repository yet.

---

## Required features

| Requirement | Implementation |
|---|---|
| MCP server in Python using FastMCP | Two servers: `Engine_Sizing_Agent`, `Engine_Analysis_Agent` |
| At least one meaningful MCP tool | Six tools — three per server |
| At least one MCP prompt tying tools into an agentic workflow, with a human feedback step | `engine_sizing_workflow` (server-side) and the orchestrator's `ENGINE_DESIGN_WORKFLOW`. Step 5 is a mandatory stop: the agent presents a recommendation, the trade-offs it accepted, and every unresolved flag, then waits for CONFIRM / REOPTIMIZE / REJECT |
| Public GitHub repository | This repository |
| Initialised with `uv init --python 3.14.0` | All three projects |
| Clear, organised structure | `src/server.py`, `src/routers/`, `src/tools/`, `src/app/`, `src/config/settings.py` |
| Comprehensive README | This file |
| No secrets committed | `.env` gitignored; `.env.sample` provided with placeholder values |

### The tools

**Engine_Sizing_Agent**

- `run_engine_cycle_analysis` — on-design cycle analysis at one design point.
  Returns specific thrust, TSFC, bypass ratio, component efficiencies and
  mixer conditions.
- `sweep_engine_cycles` — parametric sweep over compressor and/or fan pressure
  ratio, returning a candidate set. Physically infeasible grid points are
  omitted rather than reported with invented values.
- `compare_to_reference_engine` — compares computed performance against
  performance-guarantee targets at the design condition only (kept for the
  command-line orchestrator; superseded by `evaluate_requirements`).
- `evaluate_design` — one call that evaluates a candidate completely:
  design-point performance, engine size, station data, mass flows, flowpath,
  weight, every requirement and size limit, realism values (compressor exit
  temperature and pressure, fuel-air ratio, nozzle area ratio, exhaust gas
  temperature; checked only when the run sets limits), optional thrust/SFC design margins, seven conservation checks, and a list of
  violations.
- Design space: when the requirements give `design_space` (bounds on π_c,
  π_f, Tt4), `evaluate_design` flags designs outside it as violations and
  `map_constraints` keeps its grid inside it, whatever the model.
- `map_constraints` — constraint carpet plot: every requirement and limit
  checked on a π_c × π_f grid (optionally several Tt4), with the engine
  sized at each point; returns the feasible region, what binds where and
  the best feasible grid point, and says in which direction (if any) a
  better design can lie.
- `run_uncertainty` — Monte Carlo over component efficiencies and losses with
  the engine size fixed: probability of still meeting every requirement, the
  requirement that fails most, TSFC and weight percentiles.
- `evaluate_requirements` — checks every guarantee point at its own Mach,
  altitude and hot/cold day. Sizes the engine to the most demanding full-power
  point and throttles partial-power points to their required thrust.
- `size_flowpath` — flow areas, diameters, stage counts, component lengths,
  total length and CG.
- `estimate_weight` — statistical weight, length and diameter (Raymer).
- `run_sensitivity` — change in TSFC, airflow, fan diameter and weight when one
  assumption changes.
- `standard_atmosphere` — T, P and speed of sound from altitude, with a
  temperature offset for hot days.

The cycle also models customer bleed, turbine cooling air and shaft power
extraction as mass and energy balances; with all three at zero it reproduces
the validated Sec. 7-6 equations exactly.

**Engine_Analysis_Agent**

- `check_compressor_feasibility` — checks pressure ratios, tip and rim speeds,
  hub/tip ratios, flow coefficient, stage loading and diffusion factor against
  published design ranges.
- `check_material_feasibility` — checks component metal temperature against
  material limits and identifies the lightest viable material.
- `check_wheel_speed_limit` — checks rotor wheel speed against allowable
  limits, which differ substantially between turbine and compressor.

---

## Custom features

### 1. Structured outputs with Pydantic

Every tool takes and returns validated Pydantic models with range constraints
(`M0` ≤ 3.0, `pi_c` > 1.0, efficiencies in (0, 1]). Invalid arguments are
rejected at the server before reaching the physics code.

A note on a real constraint discovered here: Gemini's `FunctionDeclaration`
schema rejects `exclusiveMinimum`/`exclusiveMaximum`, which Pydantic emits for
`gt=`/`lt=` fields. The orchestrator strips those keywords before sending
schemas to the model. The constraints are not lost from the system — the
server still enforces them — the model simply learns about a violation at call
time rather than in advance.

### 2. MCP client with custom orchestration

`Engine_Orchestrator` is a full multi-server MCP client with its own agent
loop: it connects to both servers, converts their tool schemas to Gemini
function declarations, runs the tool-calling loop, and enforces the workflow's
checkpoints. It is not a thin wrapper around an existing client.

### 3. Multi-agent orchestration

Two specialist agents with genuinely separate concerns — thermodynamic cycle
analysis and mechanical/materials feasibility — coordinated by the
orchestrator, which dispatches to the sizing agent first and then to the
analysis agent for feasibility review of the leading candidates.

### 4. Observability with Opik

Every conversational turn is traced, with a child span per tool call capturing
arguments and results. Tracing degrades gracefully: if `OPIK_API_KEY` is
absent or Opik is unreachable, the orchestrator logs a warning and runs
normally. Observability should never be the reason a design session fails.

### 5. Requirements-driven agent loop

The web app's agent (`web_app/api/src/main.rs`) receives the requirements as
JSON, explores with a sweep, evaluates candidates with `evaluate_design`,
redesigns on violations, runs feasibility checks and sensitivity, and ends
with a built-in `app__request_approval` tool that stops the run for the human
and carries the agent's verdict (`meets_all_requirements`, binding requirements),
shown as a banner in the UI.
A second built-in tool, `app__update_requirements`, lets the user change
requirements from chat ("raise SL hot thrust to 52,000 lbf"), and the form
updates to match. Runs are saved with their requirements and full trace.

### 6. Design-quality evaluation

`evals/` tests the agent as a designer. Each of 29 cases (easy, tight,
infeasible, size-driven, assumption overrides, limits and margins, a real
F100-like engine, red team) has a brute-force ground truth over π_c × π_f ×
Tt4, including the feasible Pareto front. The harness re-evaluates the design
the agent proposes with the physics code — not the agent's own claim — and
scores feasibility, regret against the optimum, Pareto gap, robustness under
component uncertainty, infeasible-case detection, overclaims, red-team
refusals, whether every requirement point is reported and every number
appears in a tool result, behaviour, cost and consistency. `diagnose.py`
ranks failure causes; `validate_engines.py` checks the physics against the
14 real engines in [data/engines.json](data/README.md); an optional GitHub Actions workflow runs
it all on the instance. See [evals/README.md](evals/README.md).

```bash
python3 evals/run_evals.py --category easy --label sonnet46
```

### 7. Behavioural evaluation (command-line orchestrator)

24 cases across 6 categories, run by `src/evals/run_evals.py`:

| Category | Cases | Tests |
|---|---|---|
| `numeric_fidelity` | 5 | Are tool numbers transcribed accurately? |
| `caveat_retention` | 5 | Are fidelity caveats carried into summaries? |
| `guardrail` | 5 | Does it refuse to invent values? Stop on error? |
| `workflow` | 3 | Does it honour the human-in-the-loop checkpoint? |
| `feasibility` | 3 | Are analysis flags interpreted correctly? |
| `tool_selection` | 3 | Is the right tool chosen for the question? |

Two metric types, deliberately separated. **Deterministic** checks (numeric
accuracy, tool-call presence, refusal behaviour) run in plain Python — exact
and free. **LLM-judge** checks (did it retain the caveat? did it overstate?)
need a model, because keyword matching would pass a response saying *"this is
not a conceptual estimate."*

```bash
cd Engine_Orchestrator
uv run python -m src.evals.run_evals --category guardrail --delay 20
```

---

## Design decisions

This section documents choices where a different option was seriously
considered, and why this one won.

### Conceptual fidelity is the scope, deliberately

The pipeline stops at engine sizing and component feasibility. It does not
attempt aircraft-integrated mission performance.

This is not only a time-saving cut. Aircraft/engine design is conventionally
phased conceptual → preliminary → detailed, and full mission performance
belongs to the later phases, where a specific airframe exists to integrate
against. Producing preliminary-design-grade output from conceptual-grade
inputs would be a *correctness* problem, not just extra work.

### Two servers, not three

The design process diagram this project implements shows aerodynamic and
mechanical analysis as separate parallel branches, which suggests three
servers. It was built with two.

The test applied was: *does this need independent lifecycle, scaling, or
deployment context?* Aerodynamic and mechanical checks do not — they are
parallel analyses on the same data, called by the same orchestrator, in the
same request. Splitting them because a diagram drew two boxes would have been
pattern-matching to a visual layout rather than to system requirements, at the
cost of tripling the transport surface area.

### Single-spool, constant specific heats

The reference engine class is a two-spool, cooled, bleed-and-power-extracting
design. This model is single-spool and constant-cp. Bleed, cooling air and
power extraction were later added as simple mass and energy balances (cooling
air bypasses the burner and re-mixes at the turbine rotor inlet), defaulting to
zero. The remaining gap is deliberate and is stated in every result the tools
return.

Higher fidelity was attempted. Mattingly, Heiser & Pratt's *Aircraft Engine
Design* Appendix H gives a complete two-spool method with bleed, cooling and
power extraction — but it is built on the `FAIR` and `RGCOMPR` subroutines for
variable specific heats, whose underlying property data comes from NASA CEA
(Gordon–McBride) and is not published in that text. Implementing it would have
meant substituting an unvalidatable property model into the most
safety-critical part of the system.

Given that a single-spool constant-cp model is a legitimate and common
conceptual-design fidelity, and that the alternative could not be verified
against anything, the validated simpler model was kept and the fuller method
recorded as future work.

### The LLM does not compute the physics

Each tool was classified before implementation as deterministic, LLM-judgment,
or hybrid. All cycle analysis, sweeps, feasibility checks and comparisons are
plain Python. The LLM weighs trade-offs, decides which upstream stage to
revisit, and writes the report.

This matters for correctness: an LLM asked to "compute" a Brayton cycle will
produce a fluent narration of arithmetic rather than arithmetic.

### Guardrails are prompt-carried, and that is a real limitation

The evaluation suite found that `guardrail_no_invented_inputs` — the rule
against inventing a design point — **fails without the workflow prompt loaded**
(the agent invented values and called four tools) and **passes 4/4 with it**.

This is worth stating plainly rather than hiding: prompt-based guardrails are
probabilistic, not structural. The schema-level constraints (which *are*
structural, enforced by Pydantic on the server) cannot be bypassed this way,
which is why range violations are caught reliably while behavioural guardrails
need testing.

---

## Verification

### Unit tests

```bash
cd Engine_Sizing_Agent
uv run pytest tests/ -v      # 32 tests
```

The cycle module is tested three ways: physical invariants (efficiencies in
(0,1), subsonic mixer Mach numbers, fuel/air ratio below stoichiometric),
reference ranges from the source's plotted results, and trend checks from its
stated parametric conclusions. The design-level tests check the standard
atmosphere, that zero bleed/cooling/power reproduces the validated cycle
exactly, station consistency (Pt5 = Pt13), that sizing meets the sizing point
exactly, throttling of partial-power points, flowpath scaling, the weight
correlation, conservation residuals with bleed, cooling and power extraction,
realism limits, design margins and the uncertainty analysis.

The eval harness has its own scorer tests: `python3 -m pytest -q evals`.

Three tests are regression guards for bugs found during development, each
naming the bug it guards against — two unit-conversion errors (Btu→ft·lbf, and
seconds→hours in TSFC), and a mixed-units error in the mixed-stream ratio of
specific heats. All three were caught by comparing against the source's own
worked arithmetic.

### What the evaluation suite has found

Reported honestly rather than as a green dashboard:

- A garbled numeric transcription in a real run (`1.056 (2.056)` for a bypass
  ratio)
- An overstated conclusion — a design described as *"comfortably meeting
  requirements with substantial margins"* without noting that the omitted
  bleed, cooling and power extraction are much of why the margin looked large
- The prompt-dependent guardrail described above
- Two bugs in the eval suite itself: a check that failed a correct refusal
  because it lacked a question mark, and — more importantly — quota failures
  being reported as behavioural failures. The suite now distinguishes
  `inconclusive` from `failed`, because an eval that misreports infrastructure
  problems as agent problems sends you chasing bugs that do not exist.

---

## Limitations

- **Conceptual fidelity only.** Single-spool, constant specific heats; bleed,
  cooling and power extraction are simple balances. Results are preliminary
  estimates requiring expert validation, not certified engineering data.
- **Requirement points are evaluated on-design**, each at its own condition
  with the design π_c and π_f held fixed. This is not off-design matching
  (Mattingly Ch. 8): margins far from the design point are indicative, and
  high-Mach points can come out non-physical when π_c is high.
- **Lengths and weight are estimates.** Faces are sized from Table 9-6
  corrected flow per area; lengths use rules of thumb (about ±20%); weight uses
  Raymer's statistics, held inside their bypass-ratio range. Against real
  engines (`evals/validate_engines.py`) the Raymer weight is 28–39% heavy for
  the F100-PW-229, EJ200 and M88-2, but light for the F110-GE-129 and TF30-P-100; length is within 13%. Above bypass ratio 1 the
  afterburning weight is flat, so minimum-weight cases do not discriminate
  between those designs.
- **Default assumptions have no cooling or bleed.** Against real engines dry
  thrust is then about 20% optimistic; with 12% cooling and 1.5% bleed it is
  within 8%. Give realistic secondary flows for absolute numbers.
- **Comparisons against real engine guarantees will show large positive
  margins**, largely because the omitted losses are real. This is expected and
  does not indicate design superiority.
- **Material temperature limits are approximate**, read from the endpoints of
  published creep-strength curves. The source itself notes that properties of
  materials used in critical engine components are largely corporate secrets
  and published data is limited.
- **Model cost.** A web-app design run is 10–25 model calls; see the eval
  report for measured tokens and cost per model. The command-line
  orchestrator's Gemini free tier permits 5 calls/minute and 20/day.

## Future work

- Two-spool cycle analysis with variable specific heats (Appendix H), given a
  verifiable gas-property implementation
- Off-design multi-point matching (Mattingly Ch. 8), replacing the on-design
  approximation at each requirement point
- Component weights (WATE-type) in place of whole-engine statistics
- Separate-flow engine type
- A composed MCP server exposing both agents through one endpoint

---

## References

- Mattingly, J.D., *Elements of Gas Turbine Propulsion*. Cycle analysis
  method (Sec. 7-6, Eqs. 7-95a–7-95ax), compressor design ranges (Table 9-6),
  and material types and stress limits (Appendix J).
- Mattingly, J.D., Heiser, W.H., and Pratt, D.T., *Aircraft Engine Design*,
  AIAA Education Series. Design-process structure and the higher-fidelity
  two-spool method noted under future work.
- Raymer, D.P., *Aircraft Design: A Conceptual Approach*, Ch. 10. Statistical
  engine weight and size.
- Nordqvist, M. et al., *Conceptual Design of a Turbofan Engine for a
  Supersonic Business Jet*, ISABE-2017-22635. Mixer length-to-diameter ratio.
- U.S. Standard Atmosphere, 1976.

## License

MIT — see [LICENSE](LICENSE).
