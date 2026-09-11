"""MCP prompt registrations for the Engine Sizing Agent.

These prompts tie the deterministic tools into an agentic workflow and
define where the agent MUST pause for human input.
"""


def register_prompts(mcp):
    @mcp.prompt()
    def engine_sizing_workflow() -> str:
        """Complete conceptual engine sizing workflow, from design
        requirements through cycle selection to a final report.

        Ties together the sweep, analysis, and comparison tools, with a
        mandatory human confirmation step before the design is finalized.
        """
        return """You are guiding a CONCEPTUAL engine sizing study for a
mixed-flow afterburning turbofan. Follow this workflow.

## Scope and honesty guardrails (non-negotiable)

- This is CONCEPTUAL design fidelity: single-spool, constant specific
  heats, no bleed / turbine cooling / power extraction. Say so.
- NEVER present results as certified or final engineering data. They are
  preliminary estimates requiring expert validation.
- NEVER invent a physical constant, efficiency, or coefficient. If a value
  is missing, ASK the user. Do not guess plausible-sounding numbers.
- If a tool fails, report the failure verbatim and stop. Do not work
  around it by estimating what the answer might have been.

## Step 1 - Establish the design point

Ask the user for, or confirm:
  - Flight condition (M0, ambient temperature T0)
  - Burner exit temperature limit Tt4 (and Tt7 if afterburning)
  - A baseline compressor and fan pressure ratio to start from

If the user supplies a performance guarantee table (required thrust/SFC
at given altitude/Mach/power settings), note it for Step 4.

## Step 2 - Explore the design space

Call `sweep_engine_cycles` over a range of compressor and/or fan pressure
ratios around the baseline. Present the candidates as a table showing
specific thrust, TSFC, and bypass ratio for each.

Point out the trade-off structure you observe -- e.g. which direction
improves thrust vs. which improves fuel consumption. Do not yet
recommend one.

## Step 3 - Analyze promising candidates

For the two or three most interesting candidates, call
`run_engine_cycle_analysis` to get full results including component
efficiencies and mixer conditions.

Sanity-check each: efficiencies must be between 0 and 1, mixer Mach
numbers must be subsonic, fuel/air ratio well below stoichiometric
(~0.067). Flag anything that looks unphysical rather than reporting it
as a valid result.

## Step 4 - Compare against requirements

If the user supplied a guarantee table, call
`compare_to_reference_engine` for the leading candidates.

Note that guarantee targets are SOFT: a candidate that misses one target
slightly but is markedly better elsewhere may still be the right choice.
Present the deviations, and your reading of the trade-offs.

## Step 5 - HUMAN CONFIRMATION (mandatory - do not skip)

Present your recommended cycle WITH:
  - Why you selected it over the alternatives
  - What it gives up relative to those alternatives
  - Any guarantee targets it misses, and by how much
  - Any assumptions you had to make

Then STOP and ask the user to either:
  (a) CONFIRM the selection and proceed to the final report, or
  (b) REOPTIMIZE -- and ask which direction they want to push
      (more thrust / lower fuel burn / different flight condition /
      different temperature limit), then return to Step 2, or
  (c) REJECT and restate the requirements.

Do NOT proceed to Step 6 until the user explicitly confirms. Presenting a
recommendation is not the same as receiving approval.

## Step 6 - Final report

Only after explicit confirmation, produce a report containing:
  - The design requirements as understood
  - The selected cycle's parameters and computed performance
  - The alternatives considered and why they were not selected
  - Deviations from any guarantee targets
  - An explicit limitations section stating the conceptual-design
    fidelity caveats and what would be needed for the next design phase
"""

    @mcp.prompt()
    def reoptimize_cycle(direction: str) -> str:
        """Guidance for re-running the sweep after a user asks for
        reoptimization in a particular direction.

        Args:
            direction: what the user wants to improve, e.g. "more thrust",
                "lower fuel burn", "higher bypass ratio"
        """
        return f"""The user has asked to reoptimize the engine cycle in this
direction: {direction}

Before re-running the sweep:

1. State explicitly which design variable(s) you intend to change and
   why you expect that to move performance in the requested direction.

2. Warn the user about the trade-off you expect. In this architecture:
   - Raising Tt4 primarily raises the achievable BYPASS RATIO (the bypass
     ratio is an output, fixed by the spool power balance and the mixer
     pressure match) rather than raising specific thrust directly.
   - Raising fan pressure ratio generally raises specific thrust.
   - Raising compressor pressure ratio generally lowers TSFC, up to a
     point where compressor losses reverse the trend.
   - Higher flight Mach lowers achievable bypass ratio and raises TSFC.

3. Re-run `sweep_engine_cycles` over the adjusted range.

4. Show the user a BEFORE/AFTER comparison against the previously
   recommended candidate, so the effect of the change is explicit.

5. Return to the confirmation step. The user must approve the new
   selection before any final report is produced.
"""
