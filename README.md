# Conceptual Turbofan Engine Design Agent

An MCP-based multi-agent system for **conceptual-phase design of mixed-flow
afterburning turbofan engines**. Two specialist MCP servers — one for
thermodynamic cycle analysis, one for mechanical and materials feasibility —
are coordinated by an orchestrating MCP client that walks a designer through
the sizing process and stops for human approval before finalising anything.

The engineering is real: the cycle analysis implements a published textbook
method equation-by-equation, is unit-tested against the source's worked
examples, and every design limit used for feasibility checks is transcribed
from a cited table. The LLM does orchestration, trade-off reasoning and
synthesis — **it does not compute the physics**.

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
  performance-guarantee targets. Returns deviations only, never a verdict.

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

### 5. Evaluation layer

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
design. This model is single-spool, uncooled, constant-cp. That gap is
deliberate and is stated in every result the tools return.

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
uv run pytest tests/ -v      # 14 tests
```

The cycle module is tested three ways: physical invariants (efficiencies in
(0,1), subsonic mixer Mach numbers, fuel/air ratio below stoichiometric),
reference ranges from the source's plotted results, and trend checks from its
stated parametric conclusions.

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

- **Conceptual fidelity only.** Single-spool, constant specific heats, no
  bleed, no turbine cooling, no power extraction. Results are preliminary
  estimates requiring expert validation, not certified engineering data.
- **Comparisons against real engine guarantees will show large positive
  margins**, largely because the omitted losses are real. This is expected and
  does not indicate design superiority.
- **Material temperature limits are approximate**, read from the endpoints of
  published creep-strength curves. The source itself notes that properties of
  materials used in critical engine components are largely corporate secrets
  and published data is limited.
- **Thrust comparisons require an airflow input.** Cycle analysis yields
  *specific* thrust; converting to net thrust needs a mass flow, which is a
  sizing decision outside this scope. The tool declines to compute a margin
  rather than assuming one.
- **Free-tier LLM quota is a practical constraint.** A full workflow run is
  10–20 model calls; the free tier permits 5/minute and 20/day.

## Future work

- Two-spool cycle analysis with variable specific heats (Appendix H), given a
  verifiable gas-property implementation
- Engine sizing (`size_engine`) to close the specific-thrust → net-thrust gap
- Off-design multi-point matching, so a single engine can be evaluated against
  every row of a performance guarantee table at once
- A composed MCP server exposing both agents through one endpoint

---

## References

- Mattingly, J.D., *Elements of Gas Turbine Propulsion*. Cycle analysis
  method (Sec. 7-6, Eqs. 7-95a–7-95ax), compressor design ranges (Table 9-6),
  and material types and stress limits (Appendix J).
- Mattingly, J.D., Heiser, W.H., and Pratt, D.T., *Aircraft Engine Design*,
  AIAA Education Series. Design-process structure and the higher-fidelity
  two-spool method noted under future work.

## License

MIT — see [LICENSE](LICENSE).
