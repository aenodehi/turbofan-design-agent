"""Deterministic support tools: parametric sweep and reference comparison."""

from typing import List, Optional

from .on_design_cycle import CycleInputs, run_on_design_cycle


def _linspace(lo: float, hi: float, n: int) -> List[float]:
    if n < 2:
        return [lo]
    step = (hi - lo) / (n - 1)
    return [lo + step * i for i in range(n)]


def sweep_cycles(
    M0: float,
    T0: Optional[float],
    Tt4: float,
    Tt7: float,
    pi_c: float,
    pi_f: float,
    M6: float,
    afterburner_on: bool,
    pi_c_range: Optional[List[float]],
    pi_f_range: Optional[List[float]],
    n_points: int,
    Tt4_range: Optional[List[float]] = None,
    altitude_ft: Optional[float] = None,
    delta_T_F: float = 0.0,
    assumptions: Optional[dict] = None,
):
    """Run a parametric sweep, returning one result per grid point.

    Follows Mattingly's baseline-plus-sweep pattern: hold everything at
    the baseline, vary only the requested design choice(s).
    """
    from .design import assumptions_with, cycle, resolve_condition

    a = assumptions_with(dict(assumptions or {}, M6=M6))
    cond = resolve_condition(M0, altitude_ft, T0, delta_T_F)
    pi_c_values = (
        _linspace(pi_c_range[0], pi_c_range[1], n_points) if pi_c_range else [pi_c]
    )
    pi_f_values = (
        _linspace(pi_f_range[0], pi_f_range[1], n_points) if pi_f_range else [pi_f]
    )
    Tt4_values = (
        _linspace(Tt4_range[0], Tt4_range[1], n_points) if Tt4_range else [Tt4]
    )

    swept = [n for n, r in (("pi_c", pi_c_range), ("pi_f", pi_f_range), ("Tt4", Tt4_range)) if r]

    results = []
    idx = 1
    for t4 in Tt4_values:
        for pc in pi_c_values:
            for pf in pi_f_values:
                try:
                    out = cycle(cond, t4, Tt7, pc, pf, afterburner_on, a)
                except (ValueError, ZeroDivisionError, TypeError):
                    # A grid point can be physically infeasible (e.g. the
                    # power balance yields a negative bypass ratio, or the
                    # mixer solution goes complex). Skip it rather than
                    # fabricating a result -- the caller sees fewer
                    # candidates, which is honest.
                    continue
                results.append(
                    {
                        "candidate_id": f"c{idx}",
                        "pi_c": pc,
                        "pi_f": pf,
                        "Tt4": t4,
                        "specific_thrust": out.F_over_m0,
                        "tsfc": out.S,
                        "bypass_ratio": out.alpha,
                        "overall_efficiency": out.eta_O,
                    }
                )
                idx += 1

    return results, swept


def compare_to_guarantees(
    specific_thrust: float,
    tsfc: float,
    mach: float,
    altitude_ft: float,
    guarantee_points: List[dict],
):
    """Compute deviations against guarantee-table targets.

    IMPORTANT: specific thrust (lbf per lbm/sec) is NOT net thrust (lbf).
    Converting requires the engine mass flow rate, which is a SIZING
    decision not made at this stage. Thrust margins are therefore only
    reported when the caller supplies a directly comparable value; this
    limitation is stated in each note rather than papered over with an
    assumed mass flow.
    """
    deviations = []
    thrust_deficits = []
    sfc_excesses = []

    for gp in guarantee_points:
        notes_parts = []
        thrust_margin = None
        sfc_margin = None

        if abs(gp.get("mach", -1) - mach) > 0.05:
            notes_parts.append(
                f"Condition mismatch: guarantee at M={gp.get('mach')}, "
                f"computed at M={mach}. Not directly comparable."
            )

        if gp.get("max_sfc") is not None:
            required = gp["max_sfc"]
            sfc_margin = (required - tsfc) / required * 100.0
            sfc_excesses.append(-sfc_margin)
            notes_parts.append(
                f"SFC {tsfc:.4f} vs max {required:.4f} "
                f"({'within' if sfc_margin >= 0 else 'exceeds'} target)"
            )

        if gp.get("min_net_thrust_lbf") is not None:
            airflow = gp.get("airflow_lbm_per_sec")
            if airflow:
                # net thrust = specific thrust x airflow
                computed_net_thrust = specific_thrust * airflow
                required = gp["min_net_thrust_lbf"]
                thrust_margin = (computed_net_thrust - required) / required * 100.0
                thrust_deficits.append(-thrust_margin)
                notes_parts.append(
                    f"Net thrust {computed_net_thrust:.0f} lbf "
                    f"(= {specific_thrust:.2f} x {airflow:g} lbm/sec) "
                    f"vs required min {required:.0f} lbf "
                    f"({'meets' if thrust_margin >= 0 else 'MISSES'} target "
                    f"by {abs(thrust_margin):.1f}%)."
                )
            else:
                notes_parts.append(
                    "Thrust margin not computed: guarantee is NET THRUST (lbf) "
                    "but cycle analysis yields SPECIFIC thrust (lbf per lbm/sec). "
                    "Supply airflow_lbm_per_sec for this point to enable the "
                    "comparison, or select an engine mass flow first."
                )

        deviations.append(
            {
                "point_id": gp.get("point_id", "unknown"),
                "thrust_margin_pct": thrust_margin,
                "sfc_margin_pct": sfc_margin,
                "notes": " ".join(notes_parts) if notes_parts else "No targets specified.",
            }
        )

    return (
        deviations,
        max(thrust_deficits) if thrust_deficits else None,
        max(sfc_excesses) if sfc_excesses else None,
    )
