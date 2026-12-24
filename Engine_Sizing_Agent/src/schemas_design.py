"""Request models for the design-level tools (atmosphere, requirements,
flowpath, weight, sensitivity, and the one-call design evaluation)."""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from .schemas_extra import GuaranteePoint


class DesignPoint(BaseModel):
    """One engine design: flight condition plus the design choices."""

    M0: float = Field(..., ge=0.0, le=3.0, description="Design flight Mach number")
    altitude_ft: Optional[float] = Field(None, ge=-1000, le=155000, description="Design pressure altitude, ft (preferred over T0)")
    delta_T_F: float = Field(0.0, description="Temperature offset from standard day, deg F")
    T0: Optional[float] = Field(None, gt=0, description="Ambient temperature, deg R, if no altitude is given")
    Tt4: float = Field(..., gt=0, description="Burner exit total temperature, deg R")
    Tt7: float = Field(..., gt=0, description="Afterburner exit total temperature, deg R")
    pi_c: float = Field(..., gt=1, description="Compressor pressure ratio")
    pi_f: float = Field(..., gt=1, description="Fan pressure ratio")
    afterburner_on: bool = Field(False, description="Afterburner lit at the design point")
    assumptions: Optional[dict] = Field(
        None,
        description=(
            "Overrides of component assumptions, keyed by name: e_c, e_f, e_t, eta_b, "
            "eta_AB, eta_m, pi_d_max, pi_b, pi_AB, pi_M_max, pi_n, P0_over_P9, M6, "
            "h_PR, gamma_c, cp_c, gamma_t, cp_t, gamma_AB, cp_AB, bleed_fraction, "
            "cooling_fraction, power_extraction_hp, bypass_duct_loss, core_duct_loss, "
            "nozzle_cfg. Omitted keys use the defaults (Mattingly Example 7-10; duct "
            "losses and nozzle_cfg from NASA's pyCycle example)."
        ),
    )

    @model_validator(mode="after")
    def _need_condition(self):
        if self.T0 is None and self.altitude_ft is None:
            raise ValueError("give altitude_ft (preferred) or T0")
        return self


class AtmosphereRequest(BaseModel):
    altitude_ft: float = Field(..., ge=-1000, le=155000, description="Pressure altitude, ft")
    delta_T_F: float = Field(0.0, description="Temperature offset from standard day, deg F")


class RequirementsRequest(BaseModel):
    design: DesignPoint
    guarantee_points: List[GuaranteePoint] = Field(..., description="Requirement rows to check")
    airflow_mode: Literal["size", "table", "given"] = Field(
        "size",
        description=(
            "'size': find the smallest engine (corrected airflow) meeting every full-power "
            "thrust requirement and hold it; 'table': use each row's airflow; 'given': use "
            "corrected_airflow_lbm_per_sec"
        ),
    )
    corrected_airflow_lbm_per_sec: Optional[float] = Field(None, gt=0)
    limits: Optional[dict] = Field(None, description="Realism limits to check (see evaluate_design); off unless set")
    design_margins: Optional[dict] = Field(None, description="{thrust_pct, sfc_pct} required margins")


class FlowpathRequest(BaseModel):
    design: DesignPoint
    required_thrust_lbf: Optional[float] = Field(None, gt=0, description="Thrust at the design point; sets airflow")
    airflow_lbm_per_sec: Optional[float] = Field(None, gt=0, description="Design-point airflow, lbm/s")
    sizing: Optional[dict] = Field(None, description="Overrides of sizing rules (hub/tip ratios, aspect ratios, L/D)")

    @model_validator(mode="after")
    def _need_size(self):
        if not self.required_thrust_lbf and not self.airflow_lbm_per_sec:
            raise ValueError("give required_thrust_lbf or airflow_lbm_per_sec")
        return self


class WeightRequest(BaseModel):
    max_thrust_lbf: float = Field(..., gt=0, description="Maximum sea-level static thrust, lbf (max augmented if afterburning)")
    max_mach: float = Field(..., ge=0, le=4, description="Maximum flight Mach number")
    bypass_ratio: float = Field(..., ge=0)
    afterburning: bool = True


class SensitivityChange(BaseModel):
    parameter: str = Field(..., description="Tt4 or any assumption name, e.g. e_c, pi_b, cooling_fraction")
    delta: float = Field(..., description="Change to apply, in the parameter's own units")


class SensitivityRequest(BaseModel):
    design: DesignPoint
    required_thrust_lbf: float = Field(..., gt=0, description="Thrust held constant at the design point")
    max_mach: float = Field(..., ge=0, le=4)
    max_thrust_lbf: Optional[float] = Field(None, gt=0, description="Max sea-level thrust for the weight estimate")
    changes: Optional[List[SensitivityChange]] = Field(None, description="Omit for the default set")


class EvaluateDesignRequest(BaseModel):
    """Everything about one candidate in a single call."""

    design: DesignPoint
    required_thrust_lbf: Optional[float] = Field(None, gt=0, description="Required net thrust at the design point")
    guarantee_points: Optional[List[GuaranteePoint]] = Field(None, description="Requirement rows to check")
    airflow_mode: Literal["size", "table", "given"] = "size"
    max_mach: Optional[float] = Field(None, ge=0, le=4, description="Max flight Mach for the weight estimate; default = highest Mach in the requirements")
    max_airflow_lbm_per_sec: Optional[float] = Field(None, gt=0, description="Size limit: maximum sea-level static airflow")
    max_fan_diameter_ft: Optional[float] = Field(None, gt=0, description="Size limit: maximum fan tip diameter")
    sizing: Optional[dict] = None
    limits: Optional[dict] = Field(None, description="Realism limits to check (off unless set). Keys: Tt3_max_R, Pt3_max_psia, f_overall_max, nozzle_area_ratio_max, EGT_max_R (turbine exit temperature, only if the specification gives one); typical values 1700, 600, 0.067, 3.0, none")
    design_margins: Optional[dict] = Field(None, description="Required margins in percent: {thrust_pct, sfc_pct}. A point passes only if it beats the requirement by this much")
    design_space: Optional[dict] = Field(None, description="Bounds from the requirements, e.g. {\"pi_c\": [10, 40], \"pi_f\": [1.8, 6.0], \"Tt4_R\": [2600, null]}; designs outside are violations. Pass it whenever the requirements give it")
    rationale: Optional[str] = Field(None, description="One sentence: why you are trying this candidate (shown in the iteration log)")


class UncertaintyRequest(BaseModel):
    """Monte Carlo robustness of one candidate cycle."""

    design: DesignPoint
    required_thrust_lbf: Optional[float] = Field(None, gt=0)
    guarantee_points: Optional[List[GuaranteePoint]] = None
    max_mach: Optional[float] = Field(None, ge=0, le=4)
    max_airflow_lbm_per_sec: Optional[float] = Field(None, gt=0)
    max_fan_diameter_ft: Optional[float] = Field(None, gt=0)
    limits: Optional[dict] = None
    design_margins: Optional[dict] = None
    n_samples: int = Field(200, ge=20, le=2000)
    ranges: Optional[dict] = Field(None, description="Override offset ranges, e.g. {\"e_c\": [-0.03, 0.01]}. Keys: e_c, e_f, e_t, eta_b, eta_AB, pi_b, pi_d_max, pi_n")
    seed: int = 1
    fixed_size: bool = Field(False, description="Hold the nominal engine size instead of re-sizing each sample (an engine already built)")


class MapDesignPoint(DesignPoint):
    """Design point for the map: pi_c and pi_f are swept, so optional here."""

    pi_c: Optional[float] = Field(None, gt=1, description="Ignored (swept)")
    pi_f: Optional[float] = Field(None, gt=1, description="Ignored (swept)")


class ConstraintMapRequest(BaseModel):
    """Constraint carpet plot over pi_c x pi_f (and optionally Tt4)."""

    design: MapDesignPoint = Field(..., description="Design point (M0, altitude_ft, Tt4, Tt7, assumptions); pi_c and pi_f are not needed")
    pi_c_range: List[float] = Field(..., min_length=2, max_length=2, description="[min, max] compressor pressure ratio")
    pi_f_range: List[float] = Field(..., min_length=2, max_length=2, description="[min, max] fan pressure ratio")
    n_pi_c: int = Field(7, ge=1, le=25)
    n_pi_f: int = Field(9, ge=1, le=25)
    Tt4_values: Optional[List[float]] = Field(None, description="Tt4 values to map; default the design Tt4")
    objective: str = Field("minimum TSFC", description="minimum TSFC, minimum weight or minimum fan diameter")
    required_thrust_lbf: Optional[float] = Field(None, gt=0)
    guarantee_points: Optional[List[GuaranteePoint]] = None
    max_mach: Optional[float] = Field(None, ge=0, le=4)
    max_airflow_lbm_per_sec: Optional[float] = Field(None, gt=0)
    max_fan_diameter_ft: Optional[float] = Field(None, gt=0)
    limits: Optional[dict] = None
    design_margins: Optional[dict] = None
    design_space: Optional[dict] = Field(None, description="Bounds from the requirements, e.g. {\"pi_c\": [10, 40], \"pi_f\": [1.8, 6.0], \"Tt4_R\": [2600, null]}; the map stays inside it. Pass it whenever the requirements give it")
