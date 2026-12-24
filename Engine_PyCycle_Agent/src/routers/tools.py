"""MCP tool registrations for the pyCycle engine model."""

import anyio

from ..app.model import run_design_point as _run_design_point
from ..app.offdesign import run_off_design as _run_off_design
from ..schemas import OffDesignRequest, PyCycleDesignRequest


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

    @mcp.tool()
    async def run_off_design(request: OffDesignRequest) -> dict:
        """Check the requirements with the designed engine running OFF-DESIGN at
        every guarantee point (NASA pyCycle, two spools, component maps).

        The basic model re-runs the design calculation at each point with the
        same pi_c and pi_f; a real engine instead finds its own operating point
        (fan and compressor pressure ratios, bypass ratio and spool speeds all
        change with flight condition and throttle). Points the basic model calls
        non-physical (often at high Mach) can be perfectly feasible here.

        Use it once to CONFIRM the final design (about 1-4 minutes). The engine
        is designed dry at the design point and sized to just meet every
        full-power thrust requirement. Full power runs at Tt4 max (reduced to
        hold limits.Tt3_max_R if set); partial and minimum power are throttled to
        the required thrust; with the afterburner lit the core runs as when dry.

        Returns, per point: thrust, TSFC, margins, meets_thrust/meets_sfc, the
        operating point (bypass ratio, pressure ratios, Tt3, Tt4, exhaust gas
        temperature EGT, spool speeds as % of design, nozzle throat vs design),
        the control used and realism violations; plus the design-point station
        table, nozzle throat area and meets_all_requirements. A point with "error" has no
        operating point (report it as unresolved, not as impossible physics).
        """
        try:
            r = request.model_dump()
            return await anyio.to_thread.run_sync(
                _run_off_design, r["design"], r["guarantee_points"], r["limits"], r["design_margins"])
        except ValueError as e:
            if "non-physical" in str(e) or "did not reproduce" in str(e):
                return {"non_physical": True, "message": str(e)}
            raise
