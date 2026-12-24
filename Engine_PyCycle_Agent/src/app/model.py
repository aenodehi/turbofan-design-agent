"""Two-spool mixed-flow afterburning turbofan on NASA pyCycle (design point).

Architecture (F100 / F110 / EJ200 class): fan on the low-pressure spool
driven by the LPT; high-pressure compressor on the high-pressure spool driven
by the HPT; no booster. Core and bypass streams meet in a mixer, then the
afterburner and a convergent-divergent nozzle.

Adapted from pyCycle's example_cycles/mixedflow_turbofan.py (NASA Glenn,
Apache 2.0): the booster (LPC) and zero-loss ducts are removed and the inputs
are mapped to the Mattingly cycle used by Engine_Sizing_Agent, so the two
models can be compared case by case.

Design-point balances (same physics as the Mattingly on-design cycle):
  airflow W        -> net thrust = required thrust   (or W given directly)
  bypass ratio     -> mixer total-pressure ratio Pt_core / Pt_bypass = 1
  main burner FAR  -> burner exit Tt = Tt4
  afterburner FAR  -> afterburner exit Tt = Tt7      (afterburner lit only)
  HPT, LPT PR      -> shaft power balances
Gas properties: chemical-equilibrium tables (CEA, Jet-A), not constant cp.
"""

from __future__ import annotations

import contextlib
import gzip
import io
import json
import math
import threading
import time

import numpy as np
from pathlib import Path
import openmdao.api as om
import pycycle.api as pyc

FUEL = "Jet-A(g)"

# Design Mach numbers that size each flow area (pyCycle example values).
DESIGN_MN = {
    "inlet": 0.751, "fan": 0.4578, "splitter.MN1": 0.3104, "splitter.MN2": 0.4518,
    "hpc": 0.2442, "bld3": 0.30, "burner": 0.1025, "hpt": 0.365, "lpt": 0.4127,
    "bypass_duct": 0.4463, "mixer_duct": 0.4463, "afterburner": 0.1025,
}
# Losses the cycle would otherwise treat as ideal. Defaults are the values in
# NASA's own pyCycle mixed-flow turbofan example (example_cycles/mixedflow_turbofan.py,
# https://github.com/OpenMDAO/pyCycle), which matches the NPSS reference model.
# They are cited, not fitted to the validation engines; any request may override them.
CAL = {
    "bypass_duct_loss": 0.0107,     # bypass duct total-pressure loss, dPt/Pt (NASA example: bypass_duct.dPqP)
    "core_duct_loss": 0.0107,       # LPT exit to mixer, dPt/Pt (NASA example: lpt_duct.dPqP)
    "nozzle_cfg": 0.9933,           # nozzle gross thrust coefficient (NASA example: mixed_nozz.Cfg)
    "cooling_work_fraction": 1.0,   # share of HPT cooling air that does work (NASA example: hpt.cool3:frac_P)
}

# Design shaft speeds only scale the component maps (used later off-design).
LP_NMECH_RPM = 9500.0
HP_NMECH_RPM = 14000.0


class MixedFlowTurbofan2S(pyc.Cycle):
    """Design point (design=True) or one off-design operating point (design=False).

    Design options: size_by_thrust, afterburner_on.
    Off-design options (the engine's areas and map scalars come from a design run):
      core_control  what the main-burner fuel flow is set by: "Tt4" (burner exit
                    temperature), "Tt3" (compressor exit temperature limit) or "Fn"
                    (net thrust, for throttled points)
      ab_control    with the afterburner lit: "Tt7" or "Fn"
      fixed_W       airflow is given (afterburner lit: the nozzle throat opens so the
                    engine upstream runs as when dry); otherwise airflow is solved so the
                    nozzle throat equals its design area
    """

    def initialize(self):
        self.options.declare("size_by_thrust", default=True, types=bool)
        self.options.declare("afterburner_on", default=False, types=bool)
        self.options.declare("core_control", default="Tt4", values=("Tt4", "Tt3", "Fn"))
        self.options.declare("ab_control", default="Tt7", values=("Tt7", "Fn"))
        self.options.declare("fixed_W", default=False, types=bool)
        self.options.declare("thermo", default="CEA", values=("CEA", "TABULAR"))
        super().initialize()

    def setup(self):
        # CEA: chemical equilibrium (design tool). TABULAR: NASA's precomputed Jet-A
        # tables, several times faster (used for the many off-design solves).
        if self.options["thermo"] == "TABULAR":
            self.options["thermo_method"] = "TABULAR"
            self.options["thermo_data"] = pyc.AIR_JETA_TAB_SPEC
            fuel = "FAR"
        else:
            self.options["thermo_method"] = "CEA"
            self.options["thermo_data"] = pyc.species_data.janaf
            fuel = FUEL
        by_thrust = self.options["size_by_thrust"]
        ab_on = self.options["afterburner_on"]

        self.add_subsystem("fc", pyc.FlightConditions())
        self.add_subsystem("inlet", pyc.Inlet())
        self.add_subsystem("fan", pyc.Compressor(map_data=pyc.AXI5, map_extrap=True),
                           promotes_inputs=[("Nmech", "LP_Nmech")])
        self.add_subsystem("splitter", pyc.Splitter())
        self.add_subsystem("bypass_duct", pyc.Duct())
        self.add_subsystem("hpc", pyc.Compressor(map_data=pyc.HPCMap, map_extrap=True),
                           promotes_inputs=[("Nmech", "HP_Nmech")])
        self.add_subsystem("bld3", pyc.BleedOut(bleed_names=["cool3", "cust"]))
        self.add_subsystem("burner", pyc.Combustor(fuel_type=fuel))
        self.add_subsystem("hpt", pyc.Turbine(map_data=pyc.HPTMap, map_extrap=True,
                                              bleed_names=["cool3"]),
                           promotes_inputs=[("Nmech", "HP_Nmech")])
        self.add_subsystem("lpt", pyc.Turbine(map_data=pyc.LPTMap, map_extrap=True),
                           promotes_inputs=[("Nmech", "LP_Nmech")])
        self.add_subsystem("lpt_duct", pyc.Duct())          # sets core Mach at the mixer (M6)
        self.add_subsystem("mixer", pyc.Mixer(designed_stream=1))
        self.add_subsystem("mixer_duct", pyc.Duct())        # mixer total-pressure loss
        self.add_subsystem("afterburner", pyc.Combustor(fuel_type=fuel))
        self.add_subsystem("nozz", pyc.Nozzle(nozzType="CD", lossCoef="Cfg"))
        self.add_subsystem("lp_shaft", pyc.Shaft(num_ports=2), promotes_inputs=[("Nmech", "LP_Nmech")])
        self.add_subsystem("hp_shaft", pyc.Shaft(num_ports=2), promotes_inputs=[("Nmech", "HP_Nmech")])
        self.add_subsystem("perf", pyc.Performance(num_nozzles=1, num_burners=2))

        flow = self.pyc_connect_flow
        flow("fc.Fl_O", "inlet.Fl_I")
        flow("inlet.Fl_O", "fan.Fl_I")
        flow("fan.Fl_O", "splitter.Fl_I")
        flow("splitter.Fl_O1", "hpc.Fl_I")
        flow("splitter.Fl_O2", "bypass_duct.Fl_I")
        flow("hpc.Fl_O", "bld3.Fl_I")
        flow("bld3.Fl_O", "burner.Fl_I")
        flow("burner.Fl_O", "hpt.Fl_I")
        flow("hpt.Fl_O", "lpt.Fl_I")
        flow("lpt.Fl_O", "lpt_duct.Fl_I")
        flow("lpt_duct.Fl_O", "mixer.Fl_I1")
        flow("bypass_duct.Fl_O", "mixer.Fl_I2")
        flow("mixer.Fl_O", "mixer_duct.Fl_I")
        flow("mixer_duct.Fl_O", "afterburner.Fl_I")
        flow("afterburner.Fl_O", "nozz.Fl_I")
        flow("bld3.cool3", "hpt.cool3", connect_stat=False)

        c = self.connect
        c("inlet.Fl_O:tot:P", "perf.Pt2")
        c("hpc.Fl_O:tot:P", "perf.Pt3")
        c("burner.Wfuel", "perf.Wfuel_0")
        c("afterburner.Wfuel", "perf.Wfuel_1")
        c("inlet.F_ram", "perf.ram_drag")
        c("nozz.Fg", "perf.Fg_0")
        c("fan.trq", "lp_shaft.trq_0")
        c("lpt.trq", "lp_shaft.trq_1")
        c("hpc.trq", "hp_shaft.trq_0")
        c("hpt.trq", "hp_shaft.trq_1")
        c("fc.Fl_O:stat:P", "nozz.Ps_exhaust")              # full expansion, P9 = P0

        bal = self.add_subsystem("balance", om.BalanceComp())
        if not self.options["design"]:
            self._off_design_balances(bal, ab_on)
            self._solver()
            super().setup()
            return
        if by_thrust:
            bal.add_balance("W", units="lbm/s", eq_units="lbf", lower=1.0, upper=2000.0, val=150.0)
            c("balance.W", "fc.W")
            c("perf.Fn", "balance.lhs:W")
        bal.add_balance("BPR", eq_units=None, lower=0.02, upper=6.0, val=0.6, rhs_val=1.0)
        c("balance.BPR", "splitter.BPR")
        c("mixer.ER", "balance.lhs:BPR")
        bal.add_balance("FAR_core", eq_units="degR", lower=1e-4, upper=0.06, val=0.025)
        c("balance.FAR_core", "burner.Fl_I:FAR")
        c("burner.Fl_O:tot:T", "balance.lhs:FAR_core")
        if ab_on:
            bal.add_balance("FAR_ab", eq_units="degR", lower=1e-4, upper=0.08, val=0.035)
            c("balance.FAR_ab", "afterburner.Fl_I:FAR")
            c("afterburner.Fl_O:tot:T", "balance.lhs:FAR_ab")
        bal.add_balance("lpt_PR", val=2.5, lower=1.001, upper=12.0, eq_units="hp", rhs_val=0.0)
        c("balance.lpt_PR", "lpt.PR")
        c("lp_shaft.pwr_net", "balance.lhs:lpt_PR")
        bal.add_balance("hpt_PR", val=3.0, lower=1.001, upper=12.0, eq_units="hp", rhs_val=0.0)
        c("balance.hpt_PR", "hpt.PR")
        c("hp_shaft.pwr_net", "balance.lhs:hpt_PR")
        self._solver()
        super().setup()

    def _off_design_balances(self, bal, ab_on):
        c = self.connect
        if not self.options["fixed_W"]:
            bal.add_balance("W", units="lbm/s", eq_units="inch**2", lower=1.0, upper=3000.0, val=100.0)
            c("balance.W", "fc.W")
            c("nozz.Throat:stat:area", "balance.lhs:W")
        bal.add_balance("BPR", lower=0.01, upper=10.0, eq_units="psi", val=0.6)
        c("balance.BPR", "splitter.BPR")
        c("mixer.Fl_I1_calc:stat:P", "balance.lhs:BPR")
        c("bypass_duct.Fl_O:stat:P", "balance.rhs:BPR")
        core = self.options["core_control"]
        lhs, units = {"Tt4": ("burner.Fl_O:tot:T", "degR"), "Tt3": ("hpc.Fl_O:tot:T", "degR"),
                      "Fn": ("perf.Fn", "lbf")}[core]
        bal.add_balance("FAR_core", eq_units=units, lower=1e-4, upper=0.06, val=0.025)
        c("balance.FAR_core", "burner.Fl_I:FAR")
        c(lhs, "balance.lhs:FAR_core")
        if ab_on:
            lhs, units = {"Tt7": ("afterburner.Fl_O:tot:T", "degR"), "Fn": ("perf.Fn", "lbf")}[self.options["ab_control"]]
            bal.add_balance("FAR_ab", eq_units=units, lower=1e-4, upper=0.08, val=0.03)
            c("balance.FAR_ab", "afterburner.Fl_I:FAR")
            c(lhs, "balance.lhs:FAR_ab")
        bal.add_balance("LP_Nmech", val=LP_NMECH_RPM, units="rpm", lower=500.0, upper=40000.0, eq_units="hp", rhs_val=0.0)
        c("balance.LP_Nmech", "LP_Nmech")
        c("lp_shaft.pwr_net", "balance.lhs:LP_Nmech")
        bal.add_balance("HP_Nmech", val=HP_NMECH_RPM, units="rpm", lower=500.0, upper=60000.0, eq_units="hp", rhs_val=0.0)
        c("balance.HP_Nmech", "HP_Nmech")
        c("hp_shaft.pwr_net", "balance.lhs:HP_Nmech")

    def _solver(self):
        newton = self.nonlinear_solver = om.NewtonSolver()
        newton.options["atol"] = 1e-6
        newton.options["rtol"] = 1e-10
        newton.options["iprint"] = -1
        newton.options["maxiter"] = 40
        newton.options["solve_subsystems"] = True
        newton.options["max_sub_solves"] = 100
        newton.options["reraise_child_analysiserror"] = False
        newton.options["err_on_non_converge"] = False
        newton.linesearch = om.BoundsEnforceLS()
        newton.linesearch.options["bound_enforcement"] = "scalar"
        newton.linesearch.options["iprint"] = -1
        self.linear_solver = om.DirectSolver(assemble_jac=True)


# ---------------------------------------------------------------- helpers

def free_stream_totals(M0: float, alt_ft: float, dT_F: float = 0.0) -> tuple[float, float]:
    """Approximate free-stream total pressure (psia) and temperature (deg R) from the
    1976 standard atmosphere; used only as solver starting guesses."""
    if alt_ft <= 36089:
        P0, T0 = 14.696 * (1 - 6.8756e-6 * alt_ft) ** 5.2559, 518.67 - 0.003566 * alt_ft
    else:
        P0, T0 = 3.2835 * math.exp(-(alt_ft - 36089) / 20806.0), 389.97
    T0 += dT_F
    k = 1 + 0.2 * M0 * M0
    return P0 * k ** 3.5, T0 * k


def ram_recovery(M0: float, pi_d_max: float) -> float:
    """Same as the Mattingly model: pi_d = pi_d_max * eta_R (MIL-E-5008B)."""
    eta_r = 1.0 if M0 <= 1 else 1 - 0.075 * (M0 - 1) ** 1.35
    return pi_d_max * eta_r


def isentropic_from_polytropic_comp(pr: float, e: float, g: float = 1.4) -> float:
    k = (g - 1) / g
    return (pr ** k - 1) / (pr ** (k / e) - 1)


def isentropic_from_polytropic_turb(pr: float, e: float, g: float = 1.33) -> float:
    k = (g - 1) / g
    return (1 - pr ** (-k * e)) / (1 - pr ** (-k))


_lock = threading.Lock()

# Converged reference: pyCycle's own example flight condition with the
# Mattingly-model default assumptions. Every request starts from the last
# converged state of its problem and, if Newton fails, walks there in steps.
REFERENCE = dict(
    M0=0.9, altitude_ft=36000.0, delta_T_F=0.0, required_thrust_lbf=5000.0,
    airflow_lbm_per_sec=100.0, Tt4=3200.0, Tt7=3600.0, pi_c=24.0, pi_f=3.5, M6=0.4,
    e_c=0.90, e_f=0.89, e_t=0.91, eta_m=0.99, pi_d_max=0.98, pi_b=0.96, pi_AB=0.94,
    pi_M_max=0.98, pi_n=0.98, eta_b=0.99, eta_AB=0.95,
    bleed_fraction=0.0, cooling_fraction=0.0, power_extraction_hp=0.0,
)
REFERENCE.update(CAL)
_GEOMETRIC = {"pi_c", "pi_f", "required_thrust_lbf", "airflow_lbm_per_sec"}
TIME_BUDGET_S = 75.0


class _Slot:
    def __init__(self, problem, state, inp, eff):
        self.problem, self.state, self.inp, self.eff = problem, state, inp, eff


_slots: dict[tuple, _Slot] = {}


def _first_eff(inp: dict) -> dict:
    return {
        "fan": isentropic_from_polytropic_comp(inp["pi_f"], inp["e_f"]),
        "hpc": isentropic_from_polytropic_comp(inp["pi_c"] / inp["pi_f"], inp["e_c"]),
        "hpt": isentropic_from_polytropic_turb(3.0, inp["e_t"]),
        "lpt": isentropic_from_polytropic_turb(2.5, inp["e_t"]),
    }


REF_STATES_FILE = Path(__file__).with_name("ref_states.json.gz")
_ref_states: dict | None = None


def slot_key_str(key: tuple) -> str:
    by_thrust, ab_on, thermo = key
    return f"{'thrust' if by_thrust else 'airflow'}-{'ab' if ab_on else 'dry'}-{thermo}"


def _saved_state(key: tuple):
    """(outputs by name, isentropic efficiencies) for a reference slot, if shipped."""
    global _ref_states
    if _ref_states is None:
        try:
            with gzip.open(REF_STATES_FILE, "rt") as f:
                _ref_states = json.load(f)
        except (OSError, ValueError):
            _ref_states = {}
    st = _ref_states.get(slot_key_str(key))
    return None if st is None else (st["outputs"], st["eff"])


def _load_outputs(p, outputs: dict) -> bool:
    """Set every saved output that exists with the same size; False if the layout differs."""
    meta = p.model.get_io_metadata(iotypes="output", metadata_keys=["size"])
    hit = 0
    for name, val in outputs.items():
        m = meta.get(name)
        if m is not None and m["size"] == len(val):
            p.set_val(name, np.asarray(val).reshape(p.get_val(name).shape))
            hit += 1
    return hit >= 0.9 * len(outputs) and hit > 0


def dump_outputs(p) -> dict:
    """All solver outputs by name (except auto-created inputs), for ref_states.json.gz."""
    meta = p.model.get_io_metadata(iotypes="output", metadata_keys=["size"])
    return {n: np.asarray(p.get_val(n)).ravel().tolist() for n in meta if not n.startswith("_auto_ivc")}


def _slot(by_thrust: bool, ab_on: bool, thermo: str = "CEA") -> _Slot:
    key = (by_thrust, ab_on, thermo)
    if key not in _slots:
        p = om.Problem(reports=False)
        p.model = MixedFlowTurbofan2S(design=True, size_by_thrust=by_thrust, afterburner_on=ab_on, thermo=thermo)
        p.setup(check=False)
        p.set_solver_print(level=-1)
        ref = dict(REFERENCE, afterburner_on=ab_on)
        if not by_thrust:
            ref["required_thrust_lbf"] = None
        p.final_setup()
        start = p.model._outputs.asarray().copy()
        # 1) Start from the converged reference state shipped with the code
        #    (tools/make_ref_states.py): Newton then converges in a step or two on
        #    any machine, independent of small floating-point differences.
        ok, bad, eff = False, ["no saved state"], _first_eff(ref)
        saved = _saved_state(key)
        if saved is not None:
            names, eff0 = saved
            if _load_outputs(p, names):
                ok, bad, eff = _solve_here(p, ref, dict(eff0), ab_on, by_thrust, refine=True)
        # 2) Fallback: starting guesses. The mixer's internal pressure guess decides
        #    whether Newton starts well; try a few.
        guesses = () if ok else ((False, None), (True, 50.0), (False, 10.0), (True, 10.0), (False, 25.0))
        for fc_fixed, ptot in guesses:
            p.model._outputs.asarray()[:] = start
            _guesses(p, ref, 1.0, ab_on, by_thrust)
            if fc_fixed:                      # the original fixed guesses
                p["fc.balance.Pt"], p["fc.balance.Tt"] = 14.7, 520.0
            if ptot is not None:
                p["mixer.balance.P_tot"] = ptot
            ok, bad, eff = _solve_here(p, ref, _first_eff(ref), ab_on, by_thrust, refine=True)
            if ok:
                break
        if not ok:
            raise RuntimeError("pyCycle reference design did not converge: " + "; ".join(bad))
        _slots[key] = _Slot(p, p.model._outputs.asarray().copy(), ref, eff)
    return _slots[key]


def _blend(a: dict, b: dict, t: float) -> dict:
    out = dict(b)
    for k, vb in b.items():
        va = a.get(k)
        if isinstance(vb, bool) or vb is None or va is None or isinstance(va, bool):
            continue
        if k in _GEOMETRIC and va > 0 and vb > 0:
            out[k] = va * (vb / va) ** t
        else:
            out[k] = va + (vb - va) * t
    return out


def _solve_here(p, inp: dict, eff: dict, ab_on: bool, by_thrust: bool, refine: bool):
    """Newton from the current state. With refine, also match polytropic e."""
    target = {"fan": inp["e_f"], "hpc": inp["e_c"], "hpt": inp["e_t"], "lpt": inp["e_t"]}
    bad: list[str] = []
    for _ in range(5 if refine else 1):
        _set_inputs(p, inp, eff, ab_on, by_thrust)
        with contextlib.redirect_stdout(io.StringIO()):
            p.run_model()
        bad = _residual_check(p, inp, ab_on, by_thrust)
        if bad:
            return False, bad, eff
        err = {k: target[k] - _v(p, f"{k}.eff_poly") for k in eff}
        if not refine or max(abs(e) for e in err.values()) < 2e-4:
            break
        eff = {k: min(0.999, eff[k] + err[k]) for k in eff}
    return True, bad, eff


def _v(p, name, units=None) -> float:
    return float(np.asarray(p.get_val(name, units=units) if units else p.get_val(name)).ravel()[0])


def _guesses(p, inp: dict, scale: float, ab_on: bool, by_thrust: bool) -> None:
    pi_hpc = inp["pi_c"] / inp["pi_f"]
    if by_thrust:
        st = 95.0 if ab_on else 60.0                         # lbf/(lbm/s), rough
        p["balance.W"] = max(5.0, inp["required_thrust_lbf"] / st) * scale
    p["balance.BPR"] = 0.6 * scale
    p["balance.FAR_core"] = 0.028
    if ab_on:
        p["balance.FAR_ab"] = 0.035
    p["balance.hpt_PR"] = max(1.5, min(6.0, pi_hpc ** 0.55))
    p["balance.lpt_PR"] = max(1.3, min(6.0, inp["pi_f"] ** 0.9))
    pt0, tt0 = free_stream_totals(inp["M0"], inp["altitude_ft"], inp.get("delta_T_F", 0.0))
    p["fc.balance.Pt"] = pt0
    p["fc.balance.Tt"] = tt0
    p["mixer.balance.P_tot"] = pt0 * inp["pi_f"] * 0.9


def _set_inputs(p, inp: dict, eff: dict, ab_on: bool, by_thrust: bool) -> None:
    p.set_val("fc.alt", inp["altitude_ft"], units="ft")
    p.set_val("fc.MN", inp["M0"])
    p.set_val("fc.dTs", inp["delta_T_F"], units="degR")
    if by_thrust:
        p.set_val("balance.rhs:W", inp["required_thrust_lbf"], units="lbf")
    else:
        p.set_val("fc.W", inp["airflow_lbm_per_sec"], units="lbm/s")
    p.set_val("balance.rhs:FAR_core", inp["Tt4"], units="degR")
    if ab_on:
        p.set_val("balance.rhs:FAR_ab", inp["Tt7"], units="degR")
        p.set_val("afterburner.dPqP", 1 - inp["pi_AB"])
    else:
        p.set_val("afterburner.Fl_I:FAR", 0.0)
        p.set_val("afterburner.dPqP", 0.0)
    p.set_val("inlet.ram_recovery", ram_recovery(inp["M0"], inp["pi_d_max"]))
    p.set_val("fan.PR", inp["pi_f"])
    p.set_val("hpc.PR", inp["pi_c"] / inp["pi_f"])
    p.set_val("fan.eff", eff["fan"])
    p.set_val("hpc.eff", eff["hpc"])
    p.set_val("hpt.eff", eff["hpt"])
    p.set_val("lpt.eff", eff["lpt"])
    p.set_val("burner.dPqP", 1 - inp["pi_b"])
    p.set_val("bypass_duct.dPqP", inp.get("bypass_duct_loss", CAL["bypass_duct_loss"]))
    p.set_val("lpt_duct.dPqP", inp.get("core_duct_loss", CAL["core_duct_loss"]))
    p.set_val("mixer_duct.dPqP", 1 - inp["pi_M_max"])
    p.set_val("nozz.dPqP", 1 - inp["pi_n"])
    p.set_val("nozz.Cfg", inp.get("nozzle_cfg", CAL["nozzle_cfg"]))
    p.set_val("bld3.cool3:frac_W", inp["cooling_fraction"])
    p.set_val("bld3.cust:frac_W", inp["bleed_fraction"])
    p.set_val("hpt.cool3:frac_P", inp.get("cooling_work_fraction", CAL["cooling_work_fraction"]))
    p.set_val("hp_shaft.HPX", inp["power_extraction_hp"], units="hp")
    p.set_val("hp_shaft.fracLoss", 1 - inp["eta_m"])
    p.set_val("lp_shaft.fracLoss", 1 - inp["eta_m"])
    p.set_val("LP_Nmech", LP_NMECH_RPM, units="rpm")
    p.set_val("HP_Nmech", HP_NMECH_RPM, units="rpm")
    for k, mn in DESIGN_MN.items():
        p.set_val(k if "." in k else f"{k}.MN", mn)
    p.set_val("lpt_duct.MN", inp["M6"])


def _residual_check(p, inp: dict, ab_on: bool, by_thrust: bool) -> list[str]:
    bad = []
    if by_thrust:
        fn = _v(p, "perf.Fn", "lbf")
        if not math.isfinite(fn) or abs(fn - inp["required_thrust_lbf"]) > 1e-3 * inp["required_thrust_lbf"]:
            bad.append(f"net thrust {fn:.1f} lbf vs required {inp['required_thrust_lbf']:.1f}")
    if abs(_v(p, "burner.Fl_O:tot:T", "degR") - inp["Tt4"]) > 1.0:
        bad.append("burner exit temperature does not match Tt4")
    if ab_on and abs(_v(p, "afterburner.Fl_O:tot:T", "degR") - inp["Tt7"]) > 1.0:
        bad.append("afterburner exit temperature does not match Tt7")
    if abs(_v(p, "mixer.ER") - 1.0) > 1e-3:
        bad.append(f"mixer pressures not matched (ER {_v(p, 'mixer.ER'):.4f})")
    for s in ("lp_shaft", "hp_shaft"):
        pin, pout = _v(p, f"{s}.pwr_in", "hp"), abs(_v(p, f"{s}.pwr_out", "hp"))
        if abs(_v(p, f"{s}.pwr_net", "hp")) > 1e-3 * max(pin, pout, 1.0):
            bad.append(f"{s} power not balanced")
    return bad


# Station numbers follow SAE AS755.
STATIONS = [
    ("0", "fc.Fl_O", "Free stream"), ("2", "inlet.Fl_O", "Fan face"),
    ("13", "splitter.Fl_O2", "Fan exit, bypass"), ("16", "bypass_duct.Fl_O", "Bypass at mixer"),
    ("25", "splitter.Fl_O1", "HP compressor inlet"),
    ("3", "hpc.Fl_O", "Compressor exit"), ("4", "burner.Fl_O", "Burner exit"),
    ("45", "hpt.Fl_O", "HP turbine exit"), ("5", "lpt.Fl_O", "LP turbine exit (EGT)"),
    ("6", "lpt_duct.Fl_O", "Core at mixer"), ("64", "mixer_duct.Fl_O", "Mixer exit"),
    ("7", "afterburner.Fl_O", "Afterburner exit"), ("8", "nozz.Throat", "Nozzle throat"), ("9", "nozz.Fl_O", "Nozzle exit"),
]


def station_table(p, scale: float = 1.0) -> list[dict]:
    """Station data of a solved problem; scale multiplies flows and areas (an
    engine of another size at the same conditions)."""
    g = lambda n, u=None: _v(p, n, u)
    rows = []
    for sid, pre, name in STATIONS:
        # the throat has static outputs only; its totals are those of the nozzle exit
        tot = "nozz.Fl_O" if pre == "nozz.Throat" else pre
        Tt, Pt = g(f"{tot}:tot:T", "degR"), g(f"{tot}:tot:P", "psi")
        W = g(f"{tot}:stat:W", "lbm/s") * scale
        row = {"station": sid, "name": name, "Tt_R": round(Tt, 1), "Pt_psia": round(Pt, 3),
               "W_lbm_per_s": round(W, 3),
               "W_corrected_lbm_per_s": round(W * math.sqrt(Tt / 518.67) / (Pt / 14.696), 3)}
        try:
            row["Mach"] = round(g(f"{pre}:stat:MN"), 4)
            row["area_ft2"] = round(g(f"{pre}:stat:area", "ft**2") * scale, 4)
        except KeyError:
            pass
        rows.append(row)
    return rows


def _prepare(inp: dict) -> tuple[dict, bool, bool]:
    by_thrust = inp.get("required_thrust_lbf") is not None
    ab_on = bool(inp["afterburner_on"])
    if inp["pi_c"] <= inp["pi_f"]:
        raise ValueError("pi_c (overall) must be greater than pi_f")
    if inp["bleed_fraction"] + inp["cooling_fraction"] >= 0.5:
        raise ValueError("bleed + cooling fractions must be < 0.5")
    inp = dict(inp, M0=max(inp["M0"], 0.001))               # pyCycle needs a small Mach for static
    if by_thrust:
        inp["airflow_lbm_per_sec"] = None
    return inp, by_thrust, ab_on


def _solve_design_locked(inp: dict, by_thrust: bool, ab_on: bool, thermo: str = "CEA"):
    """Solve the design point; caller holds _lock. Returns the solved problem."""
    t0 = time.monotonic()
    slot = _slot(by_thrust, ab_on, thermo)
    p = slot.problem
    bad = ["not run"]
    for n_steps in (1, 4, 12):
        p.model._outputs.asarray()[:] = slot.state
        eff, ok = dict(slot.eff), True
        for k in range(1, n_steps + 1):
            last = k == n_steps
            ok, bad, eff = _solve_here(p, _blend(slot.inp, inp, k / n_steps), eff,
                                       ab_on, by_thrust, refine=last)
            if not ok or time.monotonic() - t0 > TIME_BUDGET_S:
                break
        if ok:
            slot.state = p.model._outputs.asarray().copy()
            slot.inp, slot.eff = inp, eff
            return p
        if time.monotonic() - t0 > TIME_BUDGET_S:
            break
    p.model._outputs.asarray()[:] = slot.state
    raise ValueError("non-physical or unsolved design: pyCycle did not converge ("
                     + "; ".join(bad) + "). Check that the inputs give a physical engine, "
                     "e.g. a lower fan pressure ratio for this compressor pressure ratio.")


def run_design_point(inp: dict) -> dict:
    """Run the design point. `inp` holds the request fields (see schemas)."""
    inp, by_thrust, ab_on = _prepare(inp)
    with _lock:
        p = _solve_design_locked(inp, by_thrust, ab_on)
        return _collect(p, inp, ab_on)


def _collect(p, inp: dict, ab_on: bool) -> dict:
    g = lambda n, u=None: _v(p, n, u)
    W = g("inlet.Fl_O:stat:W", "lbm/s")
    fn, fg = g("perf.Fn", "lbf"), g("perf.Fg", "lbf")
    # pyCycle burns to equilibrium (100% efficient). Fuel needed for the same
    # temperature with a real burner = ideal fuel / efficiency (unburned fuel
    # releases no heat; its small extra mass is neglected).
    wf_main_ideal, wf_ab_ideal = g("burner.Wfuel", "lbm/s"), g("afterburner.Wfuel", "lbm/s")
    wf_main = wf_main_ideal / inp["eta_b"]
    wf_ab = wf_ab_ideal / inp["eta_AB"] if ab_on else 0.0
    bpr = g("splitter.BPR")
    core = W / (1 + bpr)
    V0 = g("fc.Fl_O:stat:V", "ft/s")
    V9 = g("nozz.Fl_O:stat:V", "ft/s")
    W9 = g("nozz.Fl_O:stat:W", "lbm/s")
    gc, J = 32.174, 778.169
    ke = (W9 * V9 ** 2 - W * V0 ** 2) / (2 * gc)              # ft*lbf/s
    q_fuel = (wf_main_ideal + wf_ab_ideal) * 18400.0 * J                   # nominal LHV for the efficiency only
    return {
        "model": "pyCycle two-spool mixed-flow turbofan, real gas (CEA), design point",
        "net_thrust_lbf": round(fn, 2),
        "gross_thrust_lbf": round(fg, 2),
        "ram_drag_lbf": round(g("inlet.F_ram", "lbf"), 2),
        "airflow_lbm_per_sec": round(W, 3),
        "specific_thrust": round(fn / W, 3),
        "tsfc": round((wf_main + wf_ab) * 3600 / fn, 4),
        "tsfc_ideal_combustion": round(g("perf.TSFC", "lbm/(h*lbf)"), 4),
        "bypass_ratio": round(bpr, 4),
        "fuel_air_ratio": round(wf_main / core, 5),                  # per unit core air
        "afterburner_fuel_air_ratio": round(wf_ab / W, 5),           # per unit inlet air, as in Mattingly
        "overall_fuel_air_ratio": round((wf_main + wf_ab) / W, 5),
        "fuel_flow_lbm_per_sec": round(wf_main + wf_ab, 4),
        "overall_pressure_ratio": round(g("perf.OPR"), 3),
        "fan_pressure_ratio": round(g("fan.PR"), 3),
        "hpc_pressure_ratio": round(g("hpc.PR"), 3),
        "hpt_pressure_ratio": round(g("hpt.PR"), 3),
        "lpt_pressure_ratio": round(g("lpt.PR"), 3),
        "isentropic_efficiencies": {k: round(g(f"{k}.eff"), 4) for k in ("fan", "hpc", "hpt", "lpt")},
        "polytropic_efficiencies": {k: round(g(f"{k}.eff_poly"), 4) for k in ("fan", "hpc", "hpt", "lpt")},
        "Tt3_R": round(g("hpc.Fl_O:tot:T", "degR"), 1),
        "Pt3_psia": round(g("hpc.Fl_O:tot:P", "psi"), 2),
        "Tt4_R": round(g("burner.Fl_O:tot:T", "degR"), 1),
        "Tt7_R": round(g("afterburner.Fl_O:tot:T", "degR"), 1),
        "EGT_R": round(g("lpt.Fl_O:tot:T", "degR"), 1),
        "jet_velocity_ft_per_sec": round(V9, 1),
        "nozzle_exit_mach": round(g("nozz.Fl_O:stat:MN"), 4),
        "nozzle_throat_area_ft2": round(g("nozz.Throat:stat:area", "ft**2"), 4),
        "nozzle_exit_area_ft2": round(g("nozz.Fl_O:stat:area", "ft**2"), 4),
        "thermal_efficiency": round(ke / q_fuel, 4) if q_fuel > 0 else None,
        "propulsive_efficiency": round(2 * fn * V0 / ke, 4) if ke > 0 and V0 > 0 else None,
        "mass_flows_lbm_per_sec": {
            "core": round(core, 3), "bypass": round(W - core, 3),
            "fuel_main": round(wf_main, 4), "fuel_afterburner": round(wf_ab, 4),
            "bleed": round(g("bld3.cust:stat:W", "lbm/s"), 4),
            "cooling": round(g("bld3.cool3:stat:W", "lbm/s"), 4),
            "exit": round(W9, 3),
        },
        "stations": station_table(p),
        "method_note": (
            "NASA pyCycle (OpenMDAO), two spools (fan+LPT, HPC+HPT), chemical-equilibrium "
            "gas properties for Jet-A combustion products. Design point only: the bypass ratio "
            "comes from the mixer total-pressure match, like the Mattingly model. Burner "
            "efficiency is 100% (equilibrium combustion); efficiency inputs are polytropic and "
            "matched to pyCycle's real-gas values. Conceptual-design fidelity."
        ),
    }
