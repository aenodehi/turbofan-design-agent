"""Request schema for the pyCycle design-point tool.

Field names and defaults match Engine_Sizing_Agent's CycleAnalysisRequest so
the agent can send the same design to both models.
"""

from typing import Optional

from pydantic import BaseModel, Field, model_validator

from .app.model import CAL


class PyCycleDesignRequest(BaseModel):
    # Flight condition
    M0: float = Field(..., ge=0.0, le=2.5, description="Flight Mach number (0 = sea-level static)")
    altitude_ft: float = Field(..., ge=0.0, le=60000.0, description="Pressure altitude, ft (1976 standard atmosphere)")
    delta_T_F: float = Field(0.0, ge=-60.0, le=60.0, description="Temperature offset from standard day, deg F")

    # Size: give exactly one
    required_thrust_lbf: Optional[float] = Field(None, gt=0, description="Net thrust at this condition; the airflow is solved to give it")
    airflow_lbm_per_sec: Optional[float] = Field(None, gt=0, description="Engine inlet airflow, lbm/s (instead of required_thrust_lbf)")

    # Cycle
    Tt4: float = Field(..., ge=2000.0, le=4000.0, description="Burner exit total temperature, deg R")
    Tt7: float = Field(3600.0, ge=2000.0, le=4200.0, description="Afterburner exit total temperature, deg R (used when afterburner_on)")
    pi_c: float = Field(..., gt=2.0, le=60.0, description="Overall compressor pressure ratio Pt3/Pt2 (fan x HPC)")
    pi_f: float = Field(..., gt=1.2, le=8.0, description="Fan pressure ratio; the HPC ratio is pi_c / pi_f")
    M6: float = Field(0.4, gt=0.1, lt=0.8, description="Core Mach number at the mixer entrance")
    afterburner_on: bool = Field(False, description="Whether the afterburner is lit")

    # Component performance (same defaults as the Mattingly model)
    e_c: float = Field(0.90, gt=0.5, le=1.0, description="HPC polytropic efficiency")
    e_f: float = Field(0.89, gt=0.5, le=1.0, description="Fan polytropic efficiency")
    e_t: float = Field(0.91, gt=0.5, le=1.0, description="Turbine polytropic efficiency (HPT and LPT)")
    eta_b: float = Field(0.99, gt=0.5, le=1.0, description="Burner efficiency (applied to fuel flow)")
    eta_AB: float = Field(0.95, gt=0.5, le=1.0, description="Afterburner efficiency (applied to fuel flow)")
    eta_m: float = Field(0.99, gt=0.5, le=1.0, description="Mechanical efficiency of each spool")
    pi_d_max: float = Field(0.98, gt=0.5, le=1.0, description="Max inlet pressure recovery (MIL-E-5008B above Mach 1)")
    pi_b: float = Field(0.96, gt=0.5, le=1.0, description="Burner total-pressure ratio")
    pi_AB: float = Field(0.94, gt=0.5, le=1.0, description="Afterburner total-pressure ratio (lit)")
    pi_M_max: float = Field(0.98, gt=0.5, le=1.0, description="Mixer total-pressure ratio")
    pi_n: float = Field(0.98, gt=0.5, le=1.0, description="Nozzle total-pressure ratio")

    # Secondary flows
    bleed_fraction: float = Field(0.0, ge=0.0, lt=0.3, description="Customer bleed, fraction of core air at compressor exit")
    cooling_fraction: float = Field(0.0, ge=0.0, lt=0.3, description="Turbine cooling air, fraction of core air; re-enters at the HPT rotor inlet")
    power_extraction_hp: float = Field(0.0, ge=0.0, le=2000.0, description="Shaft power taken from the high-pressure spool, hp")

    # Losses calibrated against published engine data (leave out to use the calibrated defaults)
    bypass_duct_loss: float = Field(CAL["bypass_duct_loss"], ge=0.0, le=0.1, description="Bypass duct total-pressure loss dPt/Pt (default from NASA pyCycle example)")
    core_duct_loss: float = Field(CAL["core_duct_loss"], ge=0.0, le=0.1, description="Core duct loss, LPT exit to mixer, dPt/Pt (default from NASA pyCycle example)")
    nozzle_cfg: float = Field(CAL["nozzle_cfg"], ge=0.9, le=1.0, description="Nozzle gross thrust coefficient (default from NASA pyCycle example)")
    cooling_work_fraction: float = Field(CAL["cooling_work_fraction"], ge=0.0, le=1.0, description="Share of turbine cooling air that does work in the HPT (default from NASA pyCycle example)")

    @model_validator(mode="after")
    def _one_size(self):
        if (self.required_thrust_lbf is None) == (self.airflow_lbm_per_sec is None):
            raise ValueError("give exactly one of required_thrust_lbf or airflow_lbm_per_sec")
        if self.pi_c <= self.pi_f:
            raise ValueError("pi_c is the overall ratio and must be greater than pi_f")
        if self.afterburner_on and self.Tt7 <= self.Tt4 * 0.6:
            raise ValueError("Tt7 is too low for a lit afterburner")
        return self


class GuaranteePointIn(BaseModel):
    """One requirement row, as in the guarantee table."""
    point_id: str
    power_setting: str = Field(..., description="e.g. 'Maximum augmented', 'Partial nonaugmented', 'Maximum augmented (Std +40 F)'")
    mach: float = Field(..., ge=0.0, le=3.0)
    altitude_ft: float = Field(..., ge=0.0, le=70000.0)
    min_net_thrust_lbf: Optional[float] = Field(None, gt=0)
    max_sfc: Optional[float] = Field(None, gt=0)
    delta_T_F: Optional[float] = Field(None, ge=-60.0, le=60.0, description="Hot/cold day offset; if omitted, parsed from power_setting")


class OffDesignPoint(PyCycleDesignRequest):
    """The design for off-design checks: thrust and airflow are optional, because
    the engine is sized from the guarantee table (required_thrust_lbf, if given,
    sizes it only when no full-power point has a thrust requirement)."""

    @model_validator(mode="after")
    def _one_size(self):            # replaces the parent's check of the same name
        if self.required_thrust_lbf is not None and self.airflow_lbm_per_sec is not None:
            raise ValueError("give at most one of required_thrust_lbf or airflow_lbm_per_sec")
        if self.pi_c <= self.pi_f:
            raise ValueError("pi_c is the overall ratio and must be greater than pi_f")
        return self


class OffDesignRequest(BaseModel):
    design: OffDesignPoint = Field(..., description="The chosen design, same fields as run_design_point (thrust optional); the engine is designed dry at this point and sized from the guarantee table")
    guarantee_points: list[GuaranteePointIn] = Field(..., min_length=1, max_length=20)
    limits: Optional[dict] = Field(None, description="Realism limits: Tt3_max_R (also used as the control limit), Pt3_max_psia, f_overall_max, nozzle_area_ratio_max, EGT_max_R (LP turbine exit temperature; checked, not controlled to)")
    design_margins: Optional[dict] = Field(None, description="Required margins in percent: {thrust_pct, sfc_pct}")
