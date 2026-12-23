"""Pydantic models for MCP tool inputs and outputs.

These give the MCP layer validated, self-documenting, structured I/O --
the LLM sees field descriptions and constraints, and invalid values are
rejected before reaching the physics code.
"""

from typing import List, Optional

from pydantic import BaseModel, Field, model_validator


class CycleAnalysisRequest(BaseModel):
    """Design-point inputs for a mixed-flow afterburning turbofan.

    Field groupings follow Mattingly's own taxonomy (Sec. 5-3):
    flight conditions, design limits, component performance, design choices.
    """

    # --- Flight conditions ---
    M0: float = Field(..., ge=0.0, le=3.0, description="Flight Mach number")
    T0: Optional[float] = Field(None, gt=0.0, description="Ambient static temperature, deg R. Omit when altitude_ft is given")
    altitude_ft: Optional[float] = Field(None, ge=-1000, le=155000, description="Pressure altitude, ft; T0 and P0 then come from the standard atmosphere")
    delta_T_F: float = Field(0.0, description="Temperature offset from standard day, deg F (e.g. 40 for a hot day)")

    # --- Engine size (optional; enables absolute station data) ---
    required_thrust_lbf: Optional[float] = Field(None, gt=0, description="Net thrust needed at this condition; sets airflow = thrust / specific thrust")
    airflow_lbm_per_sec: Optional[float] = Field(None, gt=0, description="Engine inlet airflow, lbm/s (alternative to required_thrust_lbf)")

    # --- Design limits ---
    Tt4: float = Field(..., gt=0.0, description="Burner exit total temperature, deg R")
    Tt7: float = Field(..., gt=0.0, description="Afterburner exit total temperature, deg R")

    # --- Design choices ---
    pi_c: float = Field(..., gt=1.0, description="Compressor total pressure ratio")
    pi_f: float = Field(..., gt=1.0, description="Fan total pressure ratio")
    M6: float = Field(0.4, gt=0.0, lt=1.0, description="Core Mach number at mixer entrance")
    afterburner_on: bool = Field(False, description="Whether the afterburner is lit")

    # --- Component figures of merit (defaults from Example 7-10) ---
    e_c: float = Field(0.90, gt=0.0, le=1.0, description="Compressor polytropic efficiency")
    e_f: float = Field(0.89, gt=0.0, le=1.0, description="Fan polytropic efficiency")
    e_t: float = Field(0.91, gt=0.0, le=1.0, description="Turbine polytropic efficiency")
    eta_b: float = Field(0.99, gt=0.0, le=1.0, description="Burner efficiency")
    eta_AB: float = Field(0.95, gt=0.0, le=1.0, description="Afterburner efficiency")
    eta_m: float = Field(0.99, gt=0.0, le=1.0, description="Mechanical efficiency")
    pi_d_max: float = Field(0.98, gt=0.0, le=1.0, description="Max diffuser pressure ratio")
    pi_b: float = Field(0.96, gt=0.0, le=1.0, description="Burner pressure ratio")
    pi_AB: float = Field(0.94, gt=0.0, le=1.0, description="Afterburner pressure ratio")
    pi_M_max: float = Field(0.98, gt=0.0, le=1.0, description="Max mixer pressure ratio")
    pi_n: float = Field(0.98, gt=0.0, le=1.0, description="Nozzle pressure ratio")
    P0_over_P9: float = Field(1.0, gt=0.0, description="Ambient to nozzle exit pressure ratio")

    # --- Gas properties ---
    gamma_c: float = Field(1.4, gt=1.0, description="Ratio of specific heats, cold section")
    cp_c: float = Field(0.240, gt=0.0, description="Specific heat, cold section, Btu/(lbm*R)")
    gamma_t: float = Field(1.3, gt=1.0, description="Ratio of specific heats, hot section")
    cp_t: float = Field(0.295, gt=0.0, description="Specific heat, hot section, Btu/(lbm*R)")
    gamma_AB: float = Field(1.3, gt=1.0, description="Ratio of specific heats, afterburner")
    cp_AB: float = Field(0.295, gt=0.0, description="Specific heat, afterburner, Btu/(lbm*R)")
    h_PR: float = Field(18400.0, gt=0.0, description="Fuel heating value, Btu/lbm")

    # --- Secondary flows ---
    bleed_fraction: float = Field(0.0, ge=0.0, lt=0.5, description="Customer bleed, fraction of core air taken at compressor exit")
    cooling_fraction: float = Field(0.0, ge=0.0, lt=0.5, description="Turbine cooling air, fraction of core air; bypasses the burner and re-mixes at turbine inlet")
    power_extraction_hp: float = Field(0.0, ge=0.0, description="Shaft power extraction, hp (needs airflow or required thrust)")

    # --- Duct and nozzle losses (defaults from NASA's pyCycle mixed-flow turbofan example) ---
    bypass_duct_loss: float = Field(0.0107, ge=0.0, le=0.1, description="Bypass duct total-pressure loss, dPt/Pt")
    core_duct_loss: float = Field(0.0107, ge=0.0, le=0.1, description="Core duct loss, turbine exit to mixer, dPt/Pt")
    nozzle_cfg: float = Field(0.9933, ge=0.9, le=1.0, description="Nozzle gross thrust coefficient")

    @model_validator(mode="after")
    def _need_condition(self):
        if self.T0 is None and self.altitude_ft is None:
            raise ValueError("give altitude_ft (preferred) or T0")
        return self


class CycleAnalysisResult(BaseModel):
    """On-design cycle performance results."""

    specific_thrust: float = Field(..., description="F/m0, lbf/(lbm/sec)")
    tsfc: float = Field(..., description="Thrust specific fuel consumption, (lbm/hr)/lbf")
    bypass_ratio: float = Field(..., description="alpha (an OUTPUT for mixed-flow architecture)")
    fuel_air_ratio: float = Field(..., description="Main burner fuel/air ratio")
    afterburner_fuel_air_ratio: float = Field(..., description="Afterburner fuel/air ratio")
    overall_fuel_air_ratio: float = Field(..., description="Total fuel/air ratio")
    thermal_efficiency: float = Field(..., description="eta_T")
    propulsive_efficiency: float = Field(..., description="eta_P")
    overall_efficiency: float = Field(..., description="eta_O")
    compressor_efficiency: float = Field(..., description="eta_c (isentropic)")
    turbine_efficiency: float = Field(..., description="eta_t (isentropic)")
    mixer_bypass_mach: float = Field(..., description="M16, bypass stream at mixer")
    mixer_exit_mach: float = Field(..., description="M6A, mixed stream")
    T0_R: Optional[float] = Field(None, description="Ambient temperature used, deg R")
    P0_psia: Optional[float] = Field(None, description="Ambient pressure used, psia (None if only T0 was given)")
    turbine_rotor_inlet_temperature_R: Optional[float] = Field(None, description="Tt4.1 after cooling air mixes in")
    nozzle_exit_mach: Optional[float] = None
    jet_velocity_ft_per_sec: Optional[float] = None
    airflow_lbm_per_sec: Optional[float] = None
    net_thrust_lbf: Optional[float] = None
    fuel_flow_lbm_per_sec: Optional[float] = None
    mass_flows_lbm_per_sec: Optional[dict] = Field(None, description="core, bypass, fuel_main, fuel_afterburner, bleed, cooling, exit")
    stations: Optional[List[dict]] = Field(None, description="Tt (R), Pt (psia), mass flow, Mach and area (ft2) at each station")

    method_note: str = Field(
        default=(
            "Conceptual-design fidelity. Single-spool, constant specific heats; "
            "bleed, turbine cooling air and power extraction modelled as simple "
            "mass and energy balances. Method: Mattingly, 'Elements of "
            "Gas Turbine Propulsion', Sec. 7-6, Eqs. (7-95a)-(7-95ax). "
            "Results are preliminary estimates requiring expert validation, "
            "not certified engineering data."
        ),
        description="Fidelity and provenance disclosure",
    )
