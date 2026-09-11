"""MCP tool registrations for the Engine Sizing Agent."""

from ..app.on_design_cycle import CycleInputs, run_on_design_cycle
from ..app.sweep import compare_to_guarantees, sweep_cycles
from ..schemas import CycleAnalysisRequest, CycleAnalysisResult
from ..schemas_extra import (
    CycleCandidate,
    PointDeviation,
    ReferenceComparisonRequest,
    ReferenceComparisonResult,
    SweepRequest,
    SweepResult,
)


def register_tools(mcp):
    @mcp.tool()
    async def run_engine_cycle_analysis(
        request: CycleAnalysisRequest,
    ) -> CycleAnalysisResult:
        """Run on-design parametric cycle analysis for a mixed-flow
        afterburning turbofan engine.

        Given a design point (flight condition, temperature limits, and
        compressor/fan pressure ratios), computes specific thrust, TSFC,
        bypass ratio, and component efficiencies.

        Note the bypass ratio is an OUTPUT here, not an input: in a
        mixed-flow architecture it is fixed by the spool power balance
        together with the requirement that total pressures match at the
        mixer entrance (stations 6 and 16).

        This is CONCEPTUAL-DESIGN fidelity: single-spool, constant
        specific heats, no bleed/turbine cooling/power extraction.
        Results are preliminary estimates, not certified data.
        """
        inp = CycleInputs(
            M0=request.M0,
            T0=request.T0,
            gamma_c=request.gamma_c,
            cp_c=request.cp_c,
            gamma_t=request.gamma_t,
            cp_t=request.cp_t,
            h_PR=request.h_PR,
            gamma_AB=request.gamma_AB,
            cp_AB=request.cp_AB,
            pi_d_max=request.pi_d_max,
            pi_b=request.pi_b,
            pi_AB=request.pi_AB,
            pi_M_max=request.pi_M_max,
            pi_n=request.pi_n,
            e_c=request.e_c,
            e_f=request.e_f,
            e_t=request.e_t,
            eta_b=request.eta_b,
            eta_AB=request.eta_AB,
            eta_m=request.eta_m,
            P0_over_P9=request.P0_over_P9,
            Tt4=request.Tt4,
            Tt7=request.Tt7,
            pi_c=request.pi_c,
            pi_f=request.pi_f,
            M6=request.M6,
            afterburner_on=request.afterburner_on,
        )

        out = run_on_design_cycle(inp)

        return CycleAnalysisResult(
            specific_thrust=out.F_over_m0,
            tsfc=out.S,
            bypass_ratio=out.alpha,
            fuel_air_ratio=out.f,
            afterburner_fuel_air_ratio=out.f_AB,
            overall_fuel_air_ratio=out.f_O,
            thermal_efficiency=out.eta_T,
            propulsive_efficiency=out.eta_P,
            overall_efficiency=out.eta_O,
            compressor_efficiency=out.eta_c,
            turbine_efficiency=out.eta_t,
            mixer_bypass_mach=out.M16,
            mixer_exit_mach=out.M6A,
        )


    @mcp.tool()
    async def sweep_engine_cycles(request: SweepRequest) -> SweepResult:
        """Run a parametric sweep over compressor and/or fan pressure ratio,
        returning multiple candidate cycles for comparison.

        Follows the baseline-plus-sweep pattern of Mattingly Examples 7-9
        through 7-11: hold everything at a baseline, vary one or two design
        choices across a range.

        Physically infeasible grid points (negative bypass ratio, complex
        mixer solution) are omitted rather than reported with invented
        values, so you may receive fewer candidates than grid points.

        This tool recommends nothing -- selection requires engineering
        judgment against mission requirements.
        """
        results, swept = sweep_cycles(
            M0=request.M0, T0=request.T0, Tt4=request.Tt4, Tt7=request.Tt7,
            pi_c=request.pi_c, pi_f=request.pi_f, M6=request.M6,
            afterburner_on=request.afterburner_on,
            pi_c_range=request.pi_c_range, pi_f_range=request.pi_f_range,
            n_points=request.n_points,
        )
        return SweepResult(
            candidates=[CycleCandidate(**r) for r in results],
            n_candidates=len(results),
            swept_variables=swept or ["none (single baseline point)"],
        )

    @mcp.tool()
    async def compare_to_reference_engine(
        request: ReferenceComparisonRequest,
    ) -> ReferenceComparisonResult:
        """Compare a computed design point against performance guarantee
        targets, returning deviations only.

        Returns NO pass/fail verdict: guarantee targets are soft, so
        weighing a miss against other advantages is an engineering
        judgment call for you and the user, not for this tool.

        Note thrust margins cannot be computed from cycle analysis alone --
        guarantees specify NET thrust (lbf) while cycle analysis yields
        SPECIFIC thrust (lbf per lbm/sec); converting requires an engine
        mass flow that has not been selected at this stage.
        """
        devs, worst_thrust, worst_sfc = compare_to_guarantees(
            specific_thrust=request.specific_thrust,
            tsfc=request.tsfc,
            mach=request.mach,
            altitude_ft=request.altitude_ft,
            guarantee_points=[gp.model_dump() for gp in request.guarantee_points],
        )
        return ReferenceComparisonResult(
            deviations=[PointDeviation(**d) for d in devs],
            worst_thrust_deficit_pct=worst_thrust,
            worst_sfc_excess_pct=worst_sfc,
        )
