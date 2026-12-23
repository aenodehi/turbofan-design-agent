"""MCP tool registrations for the Engine Sizing Agent."""

from ..app import design as D
from ..app.atmosphere import standard_atmosphere as _atmosphere
from ..app.on_design_cycle import CycleInputs, run_on_design_cycle
from ..app.sweep import compare_to_guarantees, sweep_cycles
from ..schemas_design import (
    AtmosphereRequest,
    EvaluateDesignRequest, UncertaintyRequest, ConstraintMapRequest,
    FlowpathRequest,
    RequirementsRequest,
    SensitivityRequest,
    WeightRequest,
)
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

        Give altitude_ft (standard atmosphere) or T0. Give required_thrust_lbf
        or airflow_lbm_per_sec to also get net thrust, fuel flow and absolute
        station data (Tt, Pt, mass flow, area).

        This is CONCEPTUAL-DESIGN fidelity: single-spool, constant specific
        heats; bleed, turbine cooling air and power extraction are simple
        mass and energy balances. Results are preliminary estimates.
        """
        cond = D.resolve_condition(request.M0, request.altitude_ft, request.T0, request.delta_T_F)
        inp = CycleInputs(
            M0=request.M0,
            T0=cond["T0_R"],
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
            bypass_duct_loss=request.bypass_duct_loss,
            core_duct_loss=request.core_duct_loss,
            nozzle_cfg=request.nozzle_cfg,
            M6=request.M6,
            afterburner_on=request.afterburner_on,
            bleed_fraction=request.bleed_fraction,
            cooling_fraction=request.cooling_fraction,
            power_extraction_hp=request.power_extraction_hp,
            airflow_lbm_per_sec=request.airflow_lbm_per_sec,
        )

        out = run_on_design_cycle(inp)
        if request.power_extraction_hp and not request.airflow_lbm_per_sec and request.required_thrust_lbf:
            # power extraction needs airflow; iterate once from the first estimate
            inp.airflow_lbm_per_sec = request.required_thrust_lbf / out.F_over_m0
            out = run_on_design_cycle(inp)
        airflow, _ = D.airflow_for(request.required_thrust_lbf, request.airflow_lbm_per_sec, out.F_over_m0)
        a = D.assumptions_with({k: getattr(request, k) for k in D.DEFAULT_ASSUMPTIONS})
        stations = D.rounded(D.station_table(out, cond, airflow, a, request.afterburner_on))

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
            T0_R=cond["T0_R"],
            P0_psia=cond["P0_psia"],
            turbine_rotor_inlet_temperature_R=out.Tt4_1,
            nozzle_exit_mach=out.M9,
            jet_velocity_ft_per_sec=out.V9_over_a0 * out.a0,
            airflow_lbm_per_sec=airflow,
            net_thrust_lbf=out.F_over_m0 * airflow if airflow else None,
            fuel_flow_lbm_per_sec=(out.flows["fuel_main"] + out.flows["fuel_afterburner"]) * airflow if airflow else None,
            mass_flows_lbm_per_sec=D.rounded({k: v * airflow for k, v in out.flows.items()}) if airflow else None,
            stations=stations,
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
            n_points=request.n_points, Tt4_range=request.Tt4_range,
            altitude_ft=request.altitude_ft, delta_T_F=request.delta_T_F,
            assumptions=request.assumptions,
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

    @mcp.tool()
    async def standard_atmosphere(request: AtmosphereRequest) -> dict:
        """Ambient temperature (deg R), pressure (psia) and speed of sound at a
        pressure altitude, from the U.S. Standard Atmosphere 1976. delta_T_F
        offsets the temperature for hot or cold days."""
        return D.rounded(_atmosphere(request.altitude_ft, request.delta_T_F))

    @mcp.tool()
    async def evaluate_requirements(request: RequirementsRequest) -> dict:
        """Check a design against every guarantee point AT THAT POINT'S OWN
        condition (Mach, altitude, hot/cold day, afterburner on/off).

        With airflow_mode 'size' (default) the engine is sized: the smallest
        corrected airflow that meets every full-power thrust requirement is
        found and held constant. Partial-power points are throttled to their
        required thrust before SFC is compared.

        Returns thrust and SFC margins with meets_thrust / meets_sfc flags.
        Targets are soft; weighing misses is engineering judgement. This is
        an on-design approximation at each point, not off-design matching.
        """
        a = D.assumptions_with(request.design.assumptions)
        d = request.design
        r = D.evaluate_requirements([gp.model_dump() for gp in request.guarantee_points],
                                    d.Tt4, d.Tt7, d.pi_c, d.pi_f, a, request.airflow_mode,
                                    request.corrected_airflow_lbm_per_sec,
                                    D.limits_with(request.limits), request.design_margins)
        r["method_note"] = D.REQUIREMENTS_NOTE
        return D.rounded(r)

    @mcp.tool()
    async def size_flowpath(request: FlowpathRequest) -> dict:
        """Flow areas, diameters, stage counts, component lengths, total length,
        maximum diameter and CG of the engine at the design point.

        Fan and compressor faces are sized from corrected flow per unit area
        (Mattingly Table 9-6); lengths come from blade height and aspect ratio
        and published L/D rules. Expect about +/-20% on lengths.
        """
        d = request.design
        a = D.assumptions_with(d.assumptions)
        cond = D.resolve_condition(d.M0, d.altitude_ft, d.T0, d.delta_T_F)
        out = D.cycle(cond, d.Tt4, d.Tt7, d.pi_c, d.pi_f, d.afterburner_on, a)
        airflow, _ = D.airflow_for(request.required_thrust_lbf, request.airflow_lbm_per_sec, out.F_over_m0)
        return D.rounded(D.flowpath(out, cond, airflow, a, d.afterburner_on, d.pi_f, request.sizing))

    @mcp.tool()
    async def estimate_weight(request: WeightRequest) -> dict:
        """Engine weight, length and diameter from statistical equations for
        current-technology turbofans (Raymer, Aircraft Design: A Conceptual
        Approach, Ch. 10). Uses maximum sea-level static thrust."""
        return D.rounded(D.raymer_weight(request.max_thrust_lbf, request.max_mach,
                                         request.bypass_ratio, request.afterburning))

    @mcp.tool()
    async def run_sensitivity(request: SensitivityRequest) -> dict:
        """How TSFC, specific thrust, airflow, fan diameter and weight change
        when one assumption changes at a time (required thrust held constant).
        Default set: e_c -0.01, e_t -0.01, Tt4 -100 R, pi_b -0.01, cooling +2%."""
        d = request.design
        a = D.assumptions_with(d.assumptions)
        cond = D.resolve_condition(d.M0, d.altitude_ft, d.T0, d.delta_T_F)
        changes = [c.model_dump() for c in request.changes] if request.changes else D.DEFAULT_SENSITIVITY
        rows = D.sensitivity(cond, d.Tt4, d.Tt7, d.pi_c, d.pi_f, d.afterburner_on, a,
                             request.required_thrust_lbf, request.max_mach, changes,
                             request.max_thrust_lbf)
        return D.rounded({"changes": rows, "units": "percent change from the baseline design"})

    @mcp.tool()
    async def evaluate_design(request: EvaluateDesignRequest) -> dict:
        """Evaluate one candidate engine completely in a single call: design-
        point performance, engine size (airflow), station data, mass flows,
        flowpath dimensions, weight, every guarantee point at its own
        condition, size-limit checks, and a list of violations.

        Prefer this over calling the individual tools one by one: it is one
        step instead of five. Every number comes from the physics code, and
        assumptions_used lists every value assumed.
        """
        d = request.design
        try:
            r = D.evaluate_design(
                request.design.model_dump(), request.required_thrust_lbf,
                [gp.model_dump() for gp in request.guarantee_points] if request.guarantee_points else None,
                request.airflow_mode, request.max_mach, request.max_airflow_lbm_per_sec,
                request.max_fan_diameter_ft, request.sizing, request.limits, request.design_margins,
                design_space=request.design_space)
        except ValueError as e:
            if "non-physical" not in str(e) and "no physical" not in str(e):
                raise  # bad input: a real tool error
            # A non-physical candidate is a design result (this corner of the
            # design space does not work), not a tool failure.
            r = {"non_physical": True, "meets_all_requirements": False,
                 "violations": [f"design point: {e}"],
                 "design": {"pi_c": d.pi_c, "pi_f": d.pi_f, "Tt4_R": d.Tt4, "Tt7_R": d.Tt7, "M0": d.M0,
                            "altitude_ft": d.altitude_ft},
                 "advice": "Non-physical: the turbine cannot drive the fan and compressor here. "
                           "Lower pi_f or pi_c, or raise Tt4."}
        r["rationale"] = request.rationale
        return r

    @mcp.tool()
    async def map_constraints(request: ConstraintMapRequest) -> dict:
        """Constraint carpet plot: evaluates every requirement (guarantee
        points, size limits, realism limits, margins) on a pi_c x pi_f grid
        (optionally several Tt4), sizing the engine at each point. Returns,
        per grid point, whether it meets everything or what it violates, the
        objective value and bypass ratio, plus the best feasible grid point.
        Use it first to see the feasible region, then refine the best point
        with evaluate_design. Up to 400 points.
        """
        try:
            return D.constraint_map(
                request.design.model_dump(), request.pi_c_range, request.pi_f_range,
                request.n_pi_c, request.n_pi_f, request.required_thrust_lbf,
                [gp.model_dump() for gp in request.guarantee_points] if request.guarantee_points else None,
                request.objective, request.Tt4_values, request.max_mach, request.max_airflow_lbm_per_sec,
                request.max_fan_diameter_ft, request.limits, request.design_margins, request.design_space)
        except ValueError as e:
            return {"error": str(e)}

    @mcp.tool()
    async def run_uncertainty(request: UncertaintyRequest) -> dict:
        """Robustness check of one candidate: Monte Carlo over component
        efficiencies and losses (conceptual-design uncertainty), re-sizing the
        engine in each sample (fixed_size=true holds the size). Returns the
        probability of meeting every requirement, which requirements fail
        most, and TSFC, weight and airflow percentiles. Run it on the final candidate before asking for approval.
        """
        try:
            return D.uncertainty(
                request.design.model_dump(), request.required_thrust_lbf,
                [gp.model_dump() for gp in request.guarantee_points] if request.guarantee_points else None,
                request.limits, request.design_margins, request.max_airflow_lbm_per_sec,
                request.max_fan_diameter_ft, request.max_mach, request.n_samples, request.ranges, request.seed,
                request.fixed_size)
        except ValueError as e:
            return {"error": str(e)}
