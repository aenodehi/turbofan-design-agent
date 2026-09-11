"""MCP tool registrations for the Engine Analysis Agent."""

from ..app.feasibility import (
    check_compressor_design,
    check_material_temperature,
    check_wheel_speed,
)
from ..schemas import (
    CompressorCheckRequest,
    CompressorCheckResult,
    DesignFinding,
    MaterialCheckRequest,
    MaterialCheckResult,
    WheelSpeedCheckRequest,
    WheelSpeedCheckResult,
)


def register_tools(mcp):
    @mcp.tool()
    async def check_compressor_feasibility(
        request: CompressorCheckRequest,
    ) -> CompressorCheckResult:
        """Check compressor design parameters against published design ranges.

        Compares fan/HPC pressure ratios, tip and rim speeds, hub/tip ratios,
        flow coefficient, stage loading, and diffusion factor against the
        ranges tabulated in Mattingly, "Elements of Gas Turbine Propulsion",
        Table 9-6.

        Supply whichever parameters you have -- all are optional and only
        supplied values are checked.

        A value falling outside the typical range is a FLAG FOR REVIEW, not
        a rejection: real designs exceed common practice deliberately, at
        the cost of unusual materials, construction, or reduced life.
        """
        findings = check_compressor_design(
            fan_pressure_ratio=request.fan_pressure_ratio,
            fan_stages=request.fan_stages,
            fan_tip_speed_ft_per_sec=request.fan_tip_speed_ft_per_sec,
            hpc_hub_tip_ratio_inlet=request.hpc_hub_tip_ratio_inlet,
            hpc_hub_tip_ratio_exit=request.hpc_hub_tip_ratio_exit,
            hpc_rim_speed_ft_per_sec=request.hpc_rim_speed_ft_per_sec,
            hpc_flow_coefficient=request.hpc_flow_coefficient,
            hpc_stage_loading=request.hpc_stage_loading,
            diffusion_factor=request.diffusion_factor,
        )
        within = sum(1 for f in findings if f["status"] == "within_range")
        outside = sum(
            1 for f in findings if f["status"] in ("above_range", "below_range")
        )
        return CompressorCheckResult(
            findings=[DesignFinding(**f) for f in findings],
            n_within_range=within,
            n_outside_range=outside,
        )

    @mcp.tool()
    async def check_material_feasibility(
        request: MaterialCheckRequest,
    ) -> MaterialCheckResult:
        """Check whether a material exists for a component at a given metal
        temperature, using the material types of Mattingly Appendix J,
        Table J-3.

        IMPORTANT: real turbine inlet temperatures routinely EXCEED bare
        material limits because blades are cooled. This conceptual model
        does not include turbine cooling. A 'cooling_required' result
        therefore means exactly that -- cooling is needed and is not
        modeled here -- NOT that the design is impossible.

        Note also that the metal temperature is generally lower than the
        gas total temperature for a cooled component; if you pass Tt4
        directly you are assuming an uncooled blade.
        """
        result = check_material_temperature(
            metal_temperature_R=request.metal_temperature_R,
            component=request.component,
        )
        return MaterialCheckResult(**result)

    @mcp.tool()
    async def check_wheel_speed_limit(
        request: WheelSpeedCheckRequest,
    ) -> WheelSpeedCheckResult:
        """Check rotor wheel speed against allowable limits from
        Mattingly Appendix J, Example J-3 (via Eq. J-12).

        Turbine and compressor limits differ substantially (roughly 850 vs
        1400 ft/sec for the book's illustrative materials), because turbine
        materials are denser and weaker at temperature.

        These limits assume specific illustrative material properties; a
        different material choice moves them. The basis is returned with
        the result so the assumption is visible.
        """
        result = check_wheel_speed(
            wheel_speed_ft_per_sec=request.wheel_speed_ft_per_sec,
            component=request.component,
        )
        return WheelSpeedCheckResult(**result)
