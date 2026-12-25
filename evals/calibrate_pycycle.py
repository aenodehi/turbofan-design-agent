"""Calibrate pyCycle's loss parameters against published engine data.

pyCycle treats some losses as ideal unless told otherwise: the bypass duct
and the core duct to the mixer have no pressure loss, the nozzle has a
gross thrust coefficient of 1, and all turbine cooling air does work in the
high-pressure turbine. Real engines have these losses. This script fits
them, inside ranges taken from the literature, to the published F100, F110
and EJ200 data (the same data the Validation tab uses), and checks the fit
by leaving out one engine at a time.

    python3 evals/calibrate_pycycle.py            # fit + leave-one-out; writes evals/calibration.json

The component efficiencies are not fitted: they are design inputs shared
with the basic model. Each engine is run at sea-level static with its
published pressure ratio, airflow and turbine temperature, cooling 12% and
bleed 1.5%; the fan pressure ratio is solved so the bypass ratio equals the
published one. Tabular gas properties (as the off-design verdict uses).
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np
from openmdao.utils.om_warnings import SolverWarning

SolverWarning.filter = "ignore"
ROOT = Path(__file__).resolve().parents[1]
warnings.filterwarnings("ignore")
sys.path.insert(0, str(ROOT / "Engine_Sizing_Agent"))
sys.path.insert(0, str(ROOT / "evals"))
from validate_engines import ENGINES as ALL_ENGINES, REALISTIC, TT7_R  # noqa: E402

ENGINES = {n: ALL_ENGINES[n] for n in ("F100-PW-229", "F110-GE-129", "EJ200")}   # the calibration set

# pyCycle's model module, loaded by path (both servers name their package "src")
_spec = importlib.util.spec_from_file_location("pyc_model", ROOT / "Engine_PyCycle_Agent" / "src" / "app" / "model.py")
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

THERMO = "TABULAR"
# name: (low, high, literature note)
PARAMS = {
    "nozzle_cfg": (0.96, 1.0, "convergent-divergent nozzle gross thrust coefficient"),
    "bypass_duct_loss": (0.0, 0.05, "bypass duct dPt/Pt"),
    "core_duct_loss": (0.0, 0.03, "LPT exit to mixer dPt/Pt"),
    "cooling_work_fraction": (0.3, 1.0, "share of cooling air doing work in the HPT"),
}
QUANT = [(e, q) for e, d in ENGINES.items() for q in ("thrust_dry", "sfc_dry", "thrust_ab") if d.get(q)]


def run_dp(inp: dict, ab: bool) -> dict:
    inp, by_thrust, _ = M._prepare(dict(inp, afterburner_on=ab))
    with M._lock:
        p = M._solve_design_locked(inp, by_thrust, ab, THERMO)
        return M._collect(p, inp, ab)


def engine_inputs(e: dict, cal: dict, pi_f: float) -> dict:
    return dict(M.REFERENCE, **cal, M0=0.0, altitude_ft=0.0, delta_T_F=0.0, Tt4=e["Tt4_R"], Tt7=TT7_R,
                pi_c=e["opr"], pi_f=pi_f, required_thrust_lbf=None, airflow_lbm_per_sec=e["airflow"],
                cooling_fraction=REALISTIC["cooling_fraction"], bleed_fraction=REALISTIC["bleed_fraction"])


_pf_cache: dict[str, float] = {}


def predict(cal: dict) -> dict:
    """Published-quantity predictions for every engine with these loss values."""
    out = {}
    for name, e in ENGINES.items():
        x0 = _pf_cache.get(name, 3.0)

        def bpr_err(pf):
            return run_dp(engine_inputs(e, cal, pf), False)["bypass_ratio"] - e["bpr"]
        x1 = x0 * 1.05
        f0, f1 = bpr_err(x0), bpr_err(x1)
        for _ in range(10):
            if abs(f1) < 1e-3:
                break
            x0, x1, f0 = x1, min(max(x1 - f1 * (x1 - x0) / (f1 - f0), 1.3), e["opr"] - 0.5), f1
            f1 = bpr_err(x1)
        _pf_cache[name] = x1
        dry = run_dp(engine_inputs(e, cal, x1), False)
        ab = run_dp(engine_inputs(e, cal, x1), True)
        out[name] = {"pi_f": x1, "thrust_dry": dry["net_thrust_lbf"], "sfc_dry": dry["tsfc"],
                     "thrust_ab": ab["net_thrust_lbf"]}
    return out


def residuals(pred: dict, which=QUANT) -> np.ndarray:
    """Relative errors (prediction / published - 1) for the selected quantities."""
    return np.array([pred[e][q] / ENGINES[e][q] - 1.0 for e, q in which])


def vec(cal: dict, names) -> np.ndarray:
    return np.array([cal[n] for n in names])


def fit(start: dict, names: list[str], which, steps: int = 4, h: float = None) -> tuple[dict, dict]:
    """Bounded Gauss-Newton on the selected parameters (finite-difference Jacobian)."""
    cal = dict(start)
    pred = predict(cal)
    for it in range(steps):
        r = residuals(pred, which)
        J = []
        for n in names:
            lo, hi = PARAMS[n][:2]
            d = (hi - lo) * 0.1
            c2 = dict(cal, **{n: cal[n] + d if cal[n] + d <= hi else cal[n] - d})
            J.append((residuals(predict(c2), which) - r) / (c2[n] - cal[n]))
        J = np.array(J).T
        step, *_ = np.linalg.lstsq(J, -r, rcond=None)
        new = dict(cal)
        for n, s in zip(names, step):
            lo, hi = PARAMS[n][:2]
            new[n] = float(np.clip(cal[n] + s, lo, hi))
        new_pred = predict(new)
        print(f"  iter {it + 1}: rms {100 * np.sqrt(np.mean(r ** 2)):.2f}% -> "
              f"{100 * np.sqrt(np.mean(residuals(new_pred, which) ** 2)):.2f}%  "
              + ", ".join(f"{n}={new[n]:.4f}" for n in names), flush=True)
        if np.allclose(vec(new, names), vec(cal, names), atol=1e-4):
            cal, pred = new, new_pred
            break
        cal, pred = new, new_pred
    return cal, pred


def main():
    t0 = time.time()
    ideal = {n: M.CAL[n] for n in PARAMS}
    ideal.update({"nozzle_cfg": 1.0, "bypass_duct_loss": 0.0, "core_duct_loss": 0.0, "cooling_work_fraction": 1.0})
    if "--sens" in sys.argv:          # one-at-a-time sensitivities, for choosing what to fit
        base = predict(ideal)
        r0 = residuals(base)
        print("baseline errors %:", {f"{e} {q}": round(100 * x, 1) for (e, q), x in zip(QUANT, r0)})
        for n, (lo, hi, _) in PARAMS.items():
            mid = lo + 0.5 * (hi - lo) if n != "cooling_work_fraction" else 0.5
            r = residuals(predict(dict(ideal, **{n: mid})))
            print(f"{n}={mid}: change in error (pct points):", [round(100 * (a - b), 1) for a, b in zip(r, r0)])
        print(f"{time.time() - t0:.0f} s")
        return
    names = [a for a in sys.argv[1:] if a in PARAMS] or ["nozzle_cfg", "bypass_duct_loss", "cooling_work_fraction"]
    print("fitting", names, "on all engines")
    cal, pred = fit(ideal, names, QUANT)
    base = predict(ideal)
    report = {"fitted": names, "calibrated": {n: round(cal[n], 4) for n in PARAMS},
              "ranges": {n: [lo, hi, note] for n, (lo, hi, note) in PARAMS.items()},
              "errors_ideal_pct": {f"{e} {q}": round(100 * x, 1) for (e, q), x in zip(QUANT, residuals(base))},
              "errors_calibrated_pct": {f"{e} {q}": round(100 * x, 1) for (e, q), x in zip(QUANT, residuals(pred))},
              "leave_one_out_pct": {}}
    for held in ENGINES:
        which = [(e, q) for e, q in QUANT if e != held]
        print(f"leave out {held}")
        cal_h, _ = fit(ideal, names, which)
        p = predict(cal_h)
        report["leave_one_out_pct"][held] = {
            "params": {n: round(cal_h[n], 4) for n in names},
            "held_out_errors": {q: round(100 * (p[held][q] / ENGINES[held][q] - 1), 1)
                                for e, q in QUANT if e == held}}
    report["run_seconds"] = round(time.time() - t0)
    (ROOT / "evals" / "calibration.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
