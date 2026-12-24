"""Off-design: the designed engine run at other flight conditions and throttle settings.

The design point fixes the engine: every flow area, the nozzle throat and the
component-map scalars. At an off-design point pyCycle then finds the operating
point of that same engine (airflow, bypass ratio, spool speeds, where each
component sits on its map) for the given flight condition and control setting.
This replaces the basic model's approximation, which re-ran the design
calculation at every point with the same pi_c and pi_f.

Control at each point (power settings parsed like the basic model):
  maximum (non)augmented   main burner at Tt4 max; if a Tt3 limit is set and
                           would be exceeded, Tt4 is reduced to hold Tt3 at the
                           limit (as an engine control does at high Mach)
  partial / minimum        throttled to the required thrust: main burner when
                           dry, afterburner Tt7 when augmented
  afterburner lit          the core runs as when dry (the nozzle throat opens to
                           pass the hotter flow, as a variable nozzle is
                           scheduled to do); the afterburner heats to Tt7 or to
                           the required thrust
Size: the engine is computed at a reference airflow and scaled (thrust and
flows are proportional to size at fixed conditions) so that it just meets every
full-power thrust requirement, like the basic model's "size" mode.
"""
from __future__ import annotations

import contextlib
import io
import re
import time

from . import model as M
from .model import CAL

REF_AIRFLOW = 100.0                     # lbm/s at the design point; results are rescaled
THERMO = "TABULAR"                      # NASA Jet-A tables: several times faster than CEA
OD_TIME_BUDGET_S = 300.0                 # under the API's 360 s tool-call timeout

AREAS = [  # design output -> off-design input
    ("inlet.Fl_O:stat:area", "inlet.area"), ("fan.Fl_O:stat:area", "fan.area"),
    ("splitter.Fl_O1:stat:area", "splitter.area1"), ("splitter.Fl_O2:stat:area", "splitter.area2"),
    ("hpc.Fl_O:stat:area", "hpc.area"), ("bld3.Fl_O:stat:area", "bld3.area"),
    ("burner.Fl_O:stat:area", "burner.area"), ("hpt.Fl_O:stat:area", "hpt.area"),
    ("lpt.Fl_O:stat:area", "lpt.area"), ("lpt_duct.Fl_O:stat:area", "lpt_duct.area"),
    ("bypass_duct.Fl_O:stat:area", "bypass_duct.area"), ("mixer.Fl_O:stat:area", "mixer.area"),
    ("mixer.Fl_I1_calc:stat:area", "mixer.Fl_I1_stat_calc.area"),
    ("mixer_duct.Fl_O:stat:area", "mixer_duct.area"), ("afterburner.Fl_O:stat:area", "afterburner.area"),
]
MAP_SCALARS = [(c, s) for c in ("fan", "hpc") for s in ("s_PR", "s_Wc", "s_eff", "s_Nc")] + \
              [(t, s) for t in ("hpt", "lpt") for s in ("s_PR", "s_Wp", "s_eff", "s_Np")]

_DT = re.compile(r"std\s*([+-]\s*\d+(?:\.\d+)?)\s*([fc])", re.I)


def parse_power_setting(text: str) -> dict:
    """Same rules as Engine_Sizing_Agent.design.parse_power_setting."""
    t = (text or "").lower()
    ab = "augmented" in t and "nonaugmented" not in t and "non-augmented" not in t
    throttle = "partial" in t or "minimum" in t
    dT = 0.0
    m = _DT.search(t)
    if m:
        dT = float(m.group(1).replace(" ", "")) * (1.8 if m.group(2).lower() == "c" else 1.0)
    return {"afterburner_on": ab, "throttle_to_thrust": throttle, "delta_T_F": dT}


# ---------------------------------------------------------------- problems

class _ODSlot:
    def __init__(self, problem):
        self.problem = problem
        self.state = None       # converged outputs for self.inp
        self.inp = None
        self.solved: list[tuple] = []   # (state, inp) converged in this request


_od_slots: dict[tuple, _ODSlot] = {}


def _od_slot(core: str, ab: str | None) -> _ODSlot:
    key = (core, ab)
    if key not in _od_slots:
        p = M.om.Problem(reports=False)
        p.model = M.MixedFlowTurbofan2S(design=False, afterburner_on=ab is not None,
                                        core_control=core, ab_control=ab or "Tt7",
                                        fixed_W=ab is not None, thermo=THERMO)
        with contextlib.redirect_stdout(io.StringIO()):
            p.setup(check=False)
            p.final_setup()
        p.set_solver_print(level=-1)
        p.model.nonlinear_solver.options["maxiter"] = 20   # continuation steps need few; failures end sooner
        _od_slots[key] = _ODSlot(p)
    return _od_slots[key]


def _design_data(pd) -> dict:
    """Everything the off-design model needs from the solved design problem."""
    g = M._v
    return {
        "areas": {od: g(pd, des, "inch**2") for des, od in AREAS},
        "throat_in2": g(pd, "nozz.Throat:stat:area", "inch**2"),
        "maps": {f"{c}.{s}": g(pd, f"{c}.{s}") for c, s in MAP_SCALARS},
        "Nc_fan": g(pd, "fan.Nc", "rpm"), "Nc_hpc": g(pd, "hpc.Nc", "rpm"),
    }


def _warm_start(pd, po) -> None:
    """Copy every design output that the off-design model also has (same names)."""
    des = pd.model.get_io_metadata(iotypes="output", metadata_keys=["shape"])
    od = po.model.get_io_metadata(iotypes="output", metadata_keys=["shape"])
    for name, meta in des.items():
        if name in od and od[name]["shape"] == meta["shape"] and not name.startswith(("balance.", "_auto_ivc")):
            try:
                po.set_val(name, pd.get_val(name))
            except Exception:
                pass
    for b in ("BPR", "FAR_core"):
        po.set_val(f"balance.{b}", pd.get_val(f"balance.{b}"))
    if "balance.W" in od:  # only when airflow is solved
        po.set_val("balance.W", pd.get_val("fc.W", units="lbm/s"), units="lbm/s")
    po.set_val("balance.LP_Nmech", M.LP_NMECH_RPM, units="rpm")
    po.set_val("balance.HP_Nmech", M.HP_NMECH_RPM, units="rpm")


def _set_od_inputs(po, d: dict, design: dict, pt: dict, ab: str | None) -> None:
    """d: design data; design: design request; pt: the point (M0, alt, dT, targets)."""
    for name, val in d["areas"].items():
        po.set_val(name, val, units="inch**2")
    for name, val in d["maps"].items():
        po.set_val(name, val)
    if ab is None:
        po.set_val("balance.rhs:W", d["throat_in2"], units="inch**2")
    else:
        po.set_val("fc.W", pt["W"], units="lbm/s")
    po.set_val("fc.alt", pt["altitude_ft"], units="ft")
    po.set_val("fc.MN", max(pt["M0"], 0.001))
    po.set_val("fc.dTs", pt["delta_T_F"], units="degR")
    po.set_val("inlet.ram_recovery", M.ram_recovery(pt["M0"], design["pi_d_max"]))
    po.set_val("burner.dPqP", 1 - design["pi_b"])
    po.set_val("bypass_duct.dPqP", design.get("bypass_duct_loss", CAL["bypass_duct_loss"]))
    po.set_val("lpt_duct.dPqP", design.get("core_duct_loss", CAL["core_duct_loss"]))
    po.set_val("mixer_duct.dPqP", 1 - design["pi_M_max"])
    po.set_val("nozz.dPqP", 1 - design["pi_n"])
    po.set_val("nozz.Cfg", design.get("nozzle_cfg", CAL["nozzle_cfg"]))
    po.set_val("bld3.cool3:frac_W", design["cooling_fraction"])
    po.set_val("bld3.cust:frac_W", design["bleed_fraction"])
    po.set_val("hpt.cool3:frac_P", design.get("cooling_work_fraction", CAL["cooling_work_fraction"]))
    po.set_val("hp_shaft.HPX", design["power_extraction_hp"], units="hp")
    po.set_val("hp_shaft.fracLoss", 1 - design["eta_m"])
    po.set_val("lp_shaft.fracLoss", 1 - design["eta_m"])
    po.set_val("balance.rhs:FAR_core", pt["core_target"], units={"Tt4": "degR", "Tt3": "degR", "Fn": "lbf"}[pt["core"]])
    if ab is None:
        po.set_val("afterburner.Fl_I:FAR", 0.0)
        po.set_val("afterburner.dPqP", 0.0)
    else:
        po.set_val("afterburner.dPqP", 1 - design["pi_AB"])
        po.set_val("balance.rhs:FAR_ab", pt["ab_target"], units={"Tt7": "degR", "Fn": "lbf"}[ab])


def _od_ok(po, pt: dict, ab: str | None) -> list[str]:
    g = M._v
    bad = []
    units = {"Tt4": "degR", "Tt3": "degR", "Tt7": "degR", "Fn": "lbf"}
    lhs = {"Tt4": "burner.Fl_O:tot:T", "Tt3": "hpc.Fl_O:tot:T", "Fn": "perf.Fn"}
    got = g(po, lhs[pt["core"]], units[pt["core"]])
    tol = 1.0 if pt["core"] != "Fn" else 1e-3 * abs(pt["core_target"])
    if not abs(got - pt["core_target"]) <= tol:
        bad.append(f"{pt['core']} {got:.1f} vs {pt['core_target']:.1f}")
    if ab is not None:
        got = g(po, "afterburner.Fl_O:tot:T" if ab == "Tt7" else "perf.Fn", units[ab])
        tol = 1.0 if ab == "Tt7" else 1e-3 * abs(pt["ab_target"])
        if not abs(got - pt["ab_target"]) <= tol:
            bad.append(f"afterburner {got:.1f} vs {pt['ab_target']:.1f}")
    else:
        if abs(g(po, "nozz.Throat:stat:area", "inch**2") - g(po, "balance.rhs:W", "inch**2")) > 1e-3 * g(po, "balance.rhs:W", "inch**2"):
            bad.append("nozzle throat not matched")
    if abs(g(po, "mixer.Fl_I1_calc:stat:P", "psi") - g(po, "bypass_duct.Fl_O:stat:P", "psi")) > 1e-3 * g(po, "bypass_duct.Fl_O:stat:P", "psi"):
        bad.append("mixer static pressures not matched")
    for s in ("lp_shaft", "hp_shaft"):
        if abs(g(po, f"{s}.pwr_net", "hp")) > 1e-3 * max(g(po, f"{s}.pwr_in", "hp"), 1.0):
            bad.append(f"{s} power not balanced")
    bpr = g(po, "splitter.BPR")
    if not (0.011 < bpr < 9.99):
        bad.append(f"bypass ratio at its bound ({bpr:.3f})")
    return bad


_NUM = ("M0", "altitude_ft", "delta_T_F", "core_target", "ab_target", "W")


def _blend_pt(a: dict, b: dict, t: float) -> dict:
    out = dict(b)
    for k in _NUM:
        if a.get(k) is not None and b.get(k) is not None:
            out[k] = a[k] + (b[k] - a[k]) * t
    return out


def _distance(a: dict, b: dict) -> float:
    """How far apart two operating points are, in rough continuation steps."""
    d = abs(a["M0"] - b["M0"]) / 0.3 + abs(a["altitude_ft"] - b["altitude_ft"]) / 10000.0 \
        + abs(a["delta_T_F"] - b["delta_T_F"]) / 30.0
    for k in ("core_target", "ab_target", "W"):
        if a.get(k) and b.get(k):
            d += abs(a[k] - b[k]) / abs(b[k]) / 0.1
    return d


def _solve_od(slot: _ODSlot, d: dict, design: dict, pt: dict, ab: str | None,
              anchor: tuple, deadline: float) -> list[str]:
    """Walk from the nearest converged point (of this request, or the design-condition
    anchor) to pt, in a number of steps set by the distance; more steps if that fails."""
    po = slot.problem
    starts = sorted(slot.solved + [anchor], key=lambda si: _distance(si[1], pt))[:2]
    bad = ["not run"]
    for state, inp in starts:
        n0 = max(1, int(_distance(inp, pt) + 0.999))
        for n in (n0, 2 * n0 + 2, 4 * n0 + 6):
            po.model._outputs.asarray()[:] = state
            ok = True
            for k in range(1, n + 1):
                step = _blend_pt(inp, pt, k / n)
                _set_od_inputs(po, d, design, step, ab)
                with contextlib.redirect_stdout(io.StringIO()):
                    po.run_model()
                bad = _od_ok(po, step, ab)
                if bad or time.monotonic() > deadline:
                    ok = False
                    break
            if ok:
                slot.state, slot.inp = po.model._outputs.asarray().copy(), dict(pt)
                slot.solved.append((slot.state, slot.inp))
                return []
            if time.monotonic() > deadline:
                return bad + ["time budget used up"]
    return bad


# ---------------------------------------------------------------- results

def _point_result(po, design: dict, scale: float, ab_on: bool) -> dict:
    g = lambda n, u=None: M._v(po, n, u)
    W = g("inlet.Fl_O:stat:W", "lbm/s")
    wf_main = g("burner.Wfuel", "lbm/s") / design["eta_b"]
    wf_ab = g("afterburner.Wfuel", "lbm/s") / design["eta_AB"] if ab_on else 0.0
    fn = g("perf.Fn", "lbf")
    a8, a9 = g("nozz.Throat:stat:area", "ft**2"), g("nozz.Fl_O:stat:area", "ft**2")
    return {
        "net_thrust_lbf": fn * scale,
        "tsfc": (wf_main + wf_ab) * 3600 / fn if fn > 0 else None,
        "airflow_lbm_per_sec": W * scale,
        "bypass_ratio": g("splitter.BPR"),
        "Tt3_R": g("hpc.Fl_O:tot:T", "degR"), "Pt3_psia": g("hpc.Fl_O:tot:P", "psi"),
        "Tt4_R": g("burner.Fl_O:tot:T", "degR"),
        "EGT_R": g("lpt.Fl_O:tot:T", "degR"),
        "Tt7_R": g("afterburner.Fl_O:tot:T", "degR") if ab_on else None,
        "fan_pressure_ratio": g("fan.PR"), "hpc_pressure_ratio": g("hpc.PR"),
        "overall_pressure_ratio": g("perf.OPR"),
        "f_overall": (wf_main + wf_ab) / W,
        "nozzle_area_ratio": a9 / a8 if a8 > 0 else None,
        "nozzle_throat_vs_design": None,
        # mechanical speeds relative to the design point (the design rpm itself is
        # assumed, so only the ratio is meaningful)
        "lp_spool_speed_pct": 100 * g("LP_Nmech", "rpm") / M.LP_NMECH_RPM,
        "hp_spool_speed_pct": 100 * g("HP_Nmech", "rpm") / M.HP_NMECH_RPM,
        "fan_corrected_speed_pct": None, "hpc_corrected_speed_pct": None,
        "_Nc": (g("fan.Nc", "rpm"), g("hpc.Nc", "rpm")),
        "_A8_ft2": a8,
    }


def _realism(r: dict, limits: dict) -> list[str]:
    out = []
    checks = (("Tt3_max_R", "Tt3_R", "Tt3"), ("Pt3_max_psia", "Pt3_psia", "Pt3"),
              ("f_overall_max", "f_overall", "overall fuel-air ratio"),
              ("nozzle_area_ratio_max", "nozzle_area_ratio", "nozzle A9/A8"),
              ("EGT_max_R", "EGT_R", "EGT"))
    for lim, key, label in checks:
        v, mx = r.get(key), (limits or {}).get(lim)
        if mx is not None and v is not None and v > mx * (1 + 1e-6):
            out.append(f"{label} {v:.4g} above limit {mx:g}")
    return out


def run_off_design(design: dict, guarantee_points: list[dict], limits: dict | None = None,
                   margins: dict | None = None) -> dict:
    """Design the engine (dry, at the design point), then run every guarantee point."""
    limits = limits or {}
    m_thrust = float((margins or {}).get("thrust_pct") or 0.0)
    m_sfc = float((margins or {}).get("sfc_pct") or 0.0)
    ref = dict(design, afterburner_on=False, required_thrust_lbf=None, airflow_lbm_per_sec=REF_AIRFLOW)
    ref, by_thrust, _ = M._prepare(ref)
    t0 = time.monotonic()
    deadline = t0 + OD_TIME_BUDGET_S
    with M._lock:
        pd = M._solve_design_locked(ref, False, False, THERMO)
        d = _design_data(pd)
        des_fn = M._v(pd, "perf.Fn", "lbf")
        des_egt = M._v(pd, "lpt.Fl_O:tot:T", "degR")
        des_cond = {"M0": ref["M0"], "altitude_ft": ref["altitude_ft"], "delta_T_F": ref["delta_T_F"]}
        tt3_lim = limits.get("Tt3_max_R")
        anchors = {}

        def anchor_for(slot_key, slot, ab):
            """The slot solved at the design condition (reproduces the design point)."""
            if slot_key not in anchors:
                slot.solved = []
                po = slot.problem
                _warm_start(pd, po)
                pt = dict(des_cond, core="Tt4", core_target=design["Tt4"], ab_target=None, W=None)
                core = slot_key[0]
                if core == "Tt3":
                    pt["core"], pt["core_target"] = "Tt3", M._v(pd, "hpc.Fl_O:tot:T", "degR")
                elif core == "Fn":
                    pt["core"], pt["core_target"] = "Fn", des_fn
                if ab is not None:
                    pt["W"] = REF_AIRFLOW
                    t6 = M._v(pd, "mixer_duct.Fl_O:tot:T", "degR")
                    pt["ab_target"] = t6 + 300.0 if ab == "Tt7" else des_fn * 1.15
                    po.set_val("balance.FAR_ab", 0.005)
                _set_od_inputs(po, d, design, pt, ab)
                with contextlib.redirect_stdout(io.StringIO()):
                    po.run_model()
                bad = _od_ok(po, pt, ab)
                if bad:
                    raise ValueError("off-design model did not reproduce the design point: " + "; ".join(bad))
                anchors[slot_key] = (po.model._outputs.asarray().copy(), pt)
                slot.state, slot.inp = anchors[slot_key]
            return anchors[slot_key]

        def solve(core, core_target, ab, ab_target, cond, W=None, dry=None):
            """dry: the solved dry problem at this point. An afterburning solve starts
            from it (afterburner just lit) and raises only the afterburner setting."""
            slot = _od_slot(core, ab)
            pt = dict(cond, core=core, core_target=core_target, ab=ab, ab_target=ab_target, W=W)
            if ab is not None and dry is not None:
                po = slot.problem
                _warm_start(dry, po)
                po.set_val("balance.FAR_ab", 0.002)
                t6 = M._v(dry, "mixer_duct.Fl_O:tot:T", "degR")
                lit = t6 + 60.0 if ab == "Tt7" else M._v(dry, "perf.Fn", "lbf") * 1.02
                start_pt = dict(pt, ab_target=lit)
                _set_od_inputs(po, d, design, start_pt, ab)
                anchor = (po.model._outputs.asarray().copy(), start_pt)
                slot.state, slot.solved = None, []
            else:
                anchor = anchor_for((core, ab), slot, ab)
            bad = _solve_od(slot, d, design, pt, ab, anchor, deadline)
            return slot.problem, bad

        def dry_full_power(cond):
            """Main burner at Tt4 max, or less if that would exceed the Tt3 limit."""
            po, bad = solve("Tt4", design["Tt4"], None, None, cond)
            control = "Tt4 max"
            if not bad and tt3_lim and M._v(po, "hpc.Fl_O:tot:T", "degR") > tt3_lim:
                po, bad = solve("Tt3", tt3_lim, None, None, cond)
                control = f"Tt3 limit {tt3_lim:g} R (Tt4 reduced)"
            return po, bad, control

        rows, scale_need = [], []
        parsed = []
        for gp in guarantee_points:
            ps = parse_power_setting(gp.get("power_setting", ""))
            dT = gp.get("delta_T_F") if gp.get("delta_T_F") is not None else ps["delta_T_F"]
            cond = {"M0": float(gp["mach"]), "altitude_ft": float(gp["altitude_ft"]), "delta_T_F": float(dT)}
            parsed.append((gp, ps, cond))

        results = {}
        # 1) full-power points at the reference size -> engine scale
        for gp, ps, cond in parsed:
            if ps["throttle_to_thrust"]:
                continue
            po, bad, control = dry_full_power(cond)
            if not bad and ps["afterburner_on"]:
                W, tt4 = M._v(po, "fc.W", "lbm/s"), M._v(po, "burner.Fl_O:tot:T", "degR")
                po, bad = solve("Tt4", tt4, "Tt7", design["Tt7"], cond, W, dry=po)
                control += f"; afterburner Tt7 {design['Tt7']:g} R"
            if bad:
                results[gp.get("point_id")] = {"error": "; ".join(bad)}
                continue
            r = _point_result(po, design, 1.0, ps["afterburner_on"])
            r["control"] = control
            results[gp.get("point_id")] = r
            if gp.get("min_net_thrust_lbf"):
                scale_need.append((gp["min_net_thrust_lbf"] * (1 + m_thrust / 100) / r["net_thrust_lbf"], gp.get("point_id")))
        if scale_need:
            scale, sizing_point = max(scale_need)
        elif design.get("required_thrust_lbf"):
            scale, sizing_point = design["required_thrust_lbf"] / des_fn, "design point"
        else:
            scale, sizing_point = 1.0, None

        # 2) throttled points: solved at the reference size for target / scale
        for gp, ps, cond in parsed:
            if not ps["throttle_to_thrust"]:
                continue
            req = gp.get("min_net_thrust_lbf")
            if not req:
                results[gp.get("point_id")] = {"error": "throttled point without a thrust requirement"}
                continue
            target = req * (1 + m_thrust / 100) / scale
            po, bad, control = dry_full_power(cond)
            status = "solved"
            if bad:
                results[gp.get("point_id")] = {"error": "; ".join(bad)}
                continue
            full_fn = M._v(po, "perf.Fn", "lbf")
            if ps["afterburner_on"]:
                W, tt4 = M._v(po, "fc.W", "lbm/s"), M._v(po, "burner.Fl_O:tot:T", "degR")
                if target <= full_fn * 1.02:
                    # dry thrust already enough: afterburner just lit
                    t6 = M._v(po, "mixer_duct.Fl_O:tot:T", "degR")
                    po, bad = solve("Tt4", tt4, "Tt7", t6 + 60.0, cond, W, dry=po)
                    status, control = "above", control + f"; afterburner just lit (Tt7 {t6 + 60:.0f} R)"
                else:
                    dry = po
                    po, bad = solve("Tt4", tt4, "Fn", target, cond, W, dry=dry)
                    if not bad and M._v(po, "afterburner.Fl_O:tot:T", "degR") > design["Tt7"] + 1:
                        po, bad = solve("Tt4", tt4, "Tt7", design["Tt7"], cond, W, dry=dry)
                        status, control = "below", control + f"; afterburner at Tt7 max {design['Tt7']:g} R"
                    else:
                        control += "; afterburner throttled to the required thrust"
            else:
                if target < full_fn * 0.9995:
                    po, bad = solve("Fn", target, None, None, cond)
                    control = "main burner throttled to the required thrust"
                elif target > full_fn * 1.0005:
                    status = "below"
                else:
                    status, control = "solved", "full power just gives the required thrust"
            if bad:
                results[gp.get("point_id")] = {"error": "; ".join(bad)}
                continue
            r = _point_result(po, design, scale, ps["afterburner_on"])
            r["control"], r["throttle_status"] = control, status
            results[gp.get("point_id")] = dict(r, _scaled=True)

        # 3) rows
        for gp, ps, cond in parsed:
            pid = gp.get("point_id")
            r = results.get(pid, {"error": "not run"})
            row = {"point_id": pid, "power_setting": gp.get("power_setting", ""),
                   "condition": dict(cond, afterburner_on=ps["afterburner_on"])}
            if "error" in r:
                row.update({"error": "no operating point found: " + r["error"],
                            "meets_thrust": None, "meets_sfc": None})
                rows.append(row)
                continue
            if not r.pop("_scaled", False):
                r["net_thrust_lbf"] *= scale
                r["airflow_lbm_per_sec"] *= scale
            nc_f, nc_h = r.pop("_Nc")
            r["fan_corrected_speed_pct"] = 100 * nc_f / d["Nc_fan"]
            r["hpc_corrected_speed_pct"] = 100 * nc_h / d["Nc_hpc"]
            r["nozzle_throat_vs_design"] = r.pop("_A8_ft2") * 144 / d["throat_in2"]
            req_F, sfc_max = gp.get("min_net_thrust_lbf"), gp.get("max_sfc")
            tm = (r["net_thrust_lbf"] - req_F) / req_F * 100 if req_F else None
            sm = (sfc_max - r["tsfc"]) / sfc_max * 100 if (sfc_max and r["tsfc"]) else None
            row.update({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
            row.update({
                "required_min_thrust_lbf": req_F, "required_max_sfc": sfc_max,
                "thrust_margin_pct": None if tm is None else round(tm, 2),
                "sfc_margin_pct": None if sm is None else round(sm, 2),
                # thrust within the throttle/sizing solve tolerance (0.1%) counts as met
                "meets_thrust": None if tm is None else tm >= m_thrust - 0.1,
                "meets_sfc": None if sm is None else sm >= m_sfc - 1e-9,
                "realism_violations": _realism(r, limits),
            })
            rows.append(row)
        stations = M.station_table(pd, scale)

    ok_rows = [r for r in rows if "error" not in r]
    meets_all = bool(rows) and len(ok_rows) == len(rows) and all(
        r["meets_thrust"] is not False and r["meets_sfc"] is not False and not r["realism_violations"] for r in rows)
    return {
        "model": "pyCycle two-spool mixed-flow turbofan, real gas, off-design with component maps",
        "design_point": {"M0": ref["M0"], "altitude_ft": ref["altitude_ft"], "pi_c": design["pi_c"],
                         "pi_f": design["pi_f"], "Tt4_R": design["Tt4"],
                         "net_thrust_lbf": round(des_fn * scale, 1),
                         "airflow_lbm_per_sec": round(REF_AIRFLOW * scale, 2),
                         "EGT_R": round(des_egt, 1),
                         "nozzle_throat_area_ft2": round(d["throat_in2"] / 144 * scale, 4)},
        "engine_scale": {"sizing_point": sizing_point, "design_airflow_lbm_per_sec": round(REF_AIRFLOW * scale, 2)},
        "points": rows,
        "meets_all_requirements": meets_all,
        "n_points": len(rows),
        "n_points_meeting_all": sum(1 for r in ok_rows if r["meets_thrust"] is not False
                                    and r["meets_sfc"] is not False and not r["realism_violations"]),
        "n_points_without_operating_point": len(rows) - len(ok_rows),
        "run_seconds": round(time.monotonic() - t0, 1),
        "method_note": (
            "Fixed engine from the design point (areas, nozzle throat, map scalars); each point is "
            "a matched operating point on the component maps. Full power: Tt4 max, reduced to hold "
            "the Tt3 limit if one is set. Partial and minimum power: throttled to the required "
            "thrust. Afterburner lit: core as when dry, nozzle throat opens, afterburner to Tt7 max "
            "or to the required thrust. Engine scaled to just meet every full-power thrust "
            "requirement. Component maps are pyCycle's generic maps scaled to this design; no inlet "
            "spillage or installation losses. Conceptual-design fidelity."),
        "stations": stations,           # design point; last, so a cut-off result keeps the points
    }
