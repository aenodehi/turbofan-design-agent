"""MCP tool registrations for the pyCycle engine model."""

import anyio

from ..app.model import run_design_point as _run_design_point
from ..schemas import PyCycleDesignRequest


def register_tools(mcp):
    @mcp.tool()
    async def run_design_point(request: PyCycleDesignRequest) -> dict:
        """Higher-fidelity check of a design point with NASA pyCycle.

        Two-spool mixed-flow afterburning turbofan (fan + LPT on one spool,
        HPC + HPT on the other) with chemical-equilibrium gas properties,
        instead of the single-spool constant-cp model of
        cycle__run_engine_cycle_analysis. Same inputs and defaults, so send
        the design you chose there to confirm it here.

        Use it to CONFIRM a chosen design, not to search: each call takes
        about 3-20 s. Expect specific thrust and bypass ratio within a few
        percent of the basic model and a lower TSFC (real gas properties).
        Report both results and the differences.

        Returns thrust, airflow, TSFC (corrected for burner efficiency),
        bypass ratio (an output: mixer pressures match), fuel-air ratios,
        spool pressure ratios, efficiencies and a station table. If the
        inputs give no physical engine, returns non_physical: true.
        """
        try:
            return await anyio.to_thread.run_sync(_run_design_point, request.model_dump())
        except ValueError as e:
            if "non-physical" in str(e):
                return {"non_physical": True, "message": str(e)}
            raise
