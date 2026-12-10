"""Pydantic models for Engine Analysis Agent tool I/O."""

from typing import List, Optional

from pydantic import BaseModel, Field


class CompressorCheckRequest(BaseModel):
    """Compressor design parameters to check against Table 9-6.

    All fields are optional -- supply whichever values you have. Only
    supplied values are checked.
    """

    fan_pressure_ratio: Optional[float] = Field(
        None, gt=1.0, description="Fan or LPC total pressure ratio"
    )
    fan_stages: Optional[int] = Field(
        None, ge=1, le=10,
        description="Number of fan stages. Table 9-6 tabulates 1-3; more is reported as outside the tabulated range.",
    )
    fan_tip_speed_ft_per_sec: Optional[float] = Field(
        None, gt=0, description="Fan blade tip speed, ft/sec"
    )
    hpc_hub_tip_ratio_inlet: Optional[float] = Field(
        None, gt=0, lt=1, description="HPC hub/tip radius ratio at inlet"
    )
    hpc_hub_tip_ratio_exit: Optional[float] = Field(
        None, gt=0, lt=1, description="HPC hub/tip radius ratio at exit"
    )
    hpc_rim_speed_ft_per_sec: Optional[float] = Field(
        None, gt=0, description="HPC rim speed at exit, ft/sec"
    )
    hpc_flow_coefficient: Optional[float] = Field(
        None, gt=0, description="HPC flow coefficient (axial velocity / blade speed)"
    )
    hpc_stage_loading: Optional[float] = Field(
        None, gt=0, description="HPC stage loading coefficient"
    )
    diffusion_factor: Optional[float] = Field(
        None, gt=0, description="Blade row diffusion factor"
    )


class DesignFinding(BaseModel):
    """One parameter checked against one published range."""

    parameter: str
    value: float
    range_low: Optional[float] = Field(None, description="Range lower bound, if applicable")
    range_high: Optional[float] = Field(None, description="Range upper bound, if applicable")
    status: str = Field(
        ...,
        description="within_range | below_range | above_range | informational | not_checked",
    )
    message: str
    source: str


class CompressorCheckResult(BaseModel):
    """Findings from a compressor design review."""

    findings: List[DesignFinding]
    n_within_range: int
    n_outside_range: int
    method_note: str = Field(
        default=(
            "Rule checks against published design ranges (Mattingly, Table 9-6). "
            "A value outside the typical range is NOT necessarily infeasible -- real "
            "designs exceed common practice deliberately. These findings are flags "
            "for engineering review, not a pass/fail verdict."
        )
    )


class MaterialCheckRequest(BaseModel):
    """Metal temperature to check against material limits."""

    metal_temperature_R: float = Field(
        ..., gt=0, description="Component metal temperature, degrees Rankine"
    )
    component: str = Field(
        "turbine", description="Component name, e.g. 'turbine', 'compressor', 'fan'"
    )


class MaterialCheckResult(BaseModel):
    """Material feasibility assessment at a given temperature."""

    component: str
    temperature_R: float
    temperature_F: float
    status: str = Field(..., description="material_available | cooling_required")
    assessment: str
    caveat: str = Field(..., description="The source text's own caveat on its material data")
    temp_limits_note: str = Field(..., description="How the temperature limits were obtained")


class WheelSpeedCheckRequest(BaseModel):
    """Rotor wheel speed to check against allowable limits."""

    wheel_speed_ft_per_sec: float = Field(
        ..., gt=0, description="Rotor rim/wheel speed, ft/sec"
    )
    component: str = Field(
        "turbine", description="'turbine' or 'compressor' -- limits differ substantially"
    )


class WheelSpeedCheckResult(BaseModel):
    """Wheel speed assessment against Appendix J Example J-3 values."""

    component: str
    wheel_speed_ft_per_sec: float
    allowable_ft_per_sec: float
    status: str = Field(..., description="within_limit | exceeds_limit")
    message: str
    basis: str = Field(..., description="Material assumptions behind the limit")
    design_insight: str
    source: str
