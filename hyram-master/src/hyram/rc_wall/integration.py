"""Auditable M4 -> M5 -> M6 -> M7 orchestration.

This module does not invent missing physical inputs.  It exposes adaptive
numerical controls separately from the model parameters and returns PARTIAL
when a physically non-unique input has not been supplied.
"""

from dataclasses import asdict, dataclass, field, replace
import math
from pathlib import Path

from .autoconfig import AutoConfigResult
from .m5 import (
    M5_RESULT_VERSION, M5Result, SectionStateProvider, build_rectangular_rc_section,
    compare_fiber_convergence, generate_moment_curvature,
)
from .m6 import (
    M6Result, M6SolverConfig, equivalent_mass_kg, evaluate_from_m3_m5,
    populate_material_histories,
)
from .m7 import (
    M7Configuration, M7Result, evaluate_m7,
    pdc_2025_conventional_each_face_no_shear_database,
)
from .sources import source_records
from .response_convergence import converge_response, ResponseConvergenceAudit


@dataclass(frozen=True)
class ConvergenceAudit:
    status: str
    fiber_counts: tuple[int, ...] = field(default_factory=tuple)
    curvature_intervals: tuple[int, ...] = field(default_factory=tuple)
    fiber_relative_changes: dict = field(default_factory=dict)
    curvature_relative_changes: dict = field(default_factory=dict)
    tolerance: float | None = None
    fiber_refinement_budget: int = 0
    curvature_refinement_budget: int = 0
    final_fiber_count: int | None = None
    final_curvature_intervals: int | None = None
    error_code: str | None = None
    source_records: tuple = field(default_factory=tuple)


@dataclass(frozen=True)
class StructuralPipelineResult:
    status: str
    m5: M5Result | None = None
    m6: M6Result | None = None
    m7: M7Result | None = None
    convergence: ConvergenceAudit | None = None
    required_inputs: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = "M4-M7-integration-1.1"
    visualization_files: tuple[str, ...] = field(default_factory=tuple)
    response_convergence: ResponseConvergenceAudit | None = None

    def to_dict(self):
        from .reporting import branch_critical_summary, response_extrema, cracking_threshold_summary
        result = asdict(self)
        if self.m5 is not None:
            result["m5"]["directional_critical_summary"] = branch_critical_summary(self.m5)
        if self.m6 is not None:
            result["m6"].update(response_extrema(self.m6))
        result["cracking_assessment"] = cracking_threshold_summary(self.m5, self.m6)
        from .applicability import structural_applicability
        result["applicability_assessment"] = structural_applicability(self)
        return result


def _relative_metrics(a, b):
    names = (
        ("M_cr", "M_cr_Nm"), ("M_y", "M_y_Nm"),
        ("M_u", "M_u_Nm"), ("kappa_cr", "kappa_cr_1_per_m"),
        ("kappa_y", "kappa_y_1_per_m"),
        ("kappa_u", "kappa_u_1_per_m"),
        ("EI_eff", "EI_eff_Nm2"),
    )
    result = {}
    ultimate_established = (
        getattr(a, "ultimate_status", None) == "ESTABLISHED"
        and getattr(b, "ultimate_status", None) == "ESTABLISHED")
    for label, attribute in names:
        if label in ("M_u", "kappa_u") and not ultimate_established:
            result[label] = None
            continue
        av = getattr(a, attribute)
        bv = getattr(b, attribute)
        if av is None or bv is None:
            result[label] = None
        else:
            result[label] = abs(abs(bv) - abs(av)) / max(abs(bv), 1e-30)
    for direction in ("positive", "negative"):
        a_points = getattr(a, direction + "_critical_points", None)
        b_points = getattr(b, direction + "_critical_points", None)
        a_limit = getattr(a_points, "physical_limit", None)
        b_limit = getattr(b_points, "physical_limit", None)
        for suffix, attribute in (
                ("M", "moment_Nm"),
                ("kappa", "curvature_1_per_m")):
            label = suffix + "_physical_limit_" + direction
            av = getattr(a_limit, attribute, None)
            bv = getattr(b_limit, attribute, None)
            if not ultimate_established or av is None or bv is None:
                result[label] = None
            else:
                result[label] = (
                    abs(abs(bv) - abs(av)) / max(abs(bv), 1e-30))
    return result


def _validated_refinement_levels(values, name):
    try:
        levels = tuple(values)
    except TypeError as exc:
        raise ValueError(f"{name} must be an iterable of integers") from exc
    if len(levels) < 2:
        raise ValueError(f"{name} must contain at least two refinement levels")
    if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0
           for value in levels):
        raise ValueError(f"{name} must contain positive integers")
    if any(right <= left for left, right in zip(levels, levels[1:])):
        raise ValueError(f"{name} must be strictly increasing")
    return levels


def _same_m5_refinement_controls(left, right):
    """Return whether two fiber runs used the same numerical sweep controls."""
    names = (
        "positive_curvature_max_1_per_m",
        "negative_curvature_max_abs_1_per_m",
        "curvature_step_1_per_m",
        "epsilon_0_lower",
        "epsilon_0_upper",
        "axial_force_tolerance_N",
        "max_root_iterations",
        "concrete_ultimate_strain",
        "automatic_bracket_max_expansions",
        "automatic_bracket_initial_half_width",
        "event_curvature_tolerance_1_per_m",
    )
    for name in names:
        left_value = getattr(left, name)
        right_value = getattr(right, name)
        if isinstance(left_value, float) or isinstance(right_value, float):
            if left_value is None or right_value is None or not math.isclose(
                    left_value, right_value,
                    rel_tol=1.0e-12, abs_tol=1.0e-15):
                return False
        elif left_value != right_value:
            return False
    return True


def _section_for_count(values, count):
    design = values["design"]
    y_back, y_front = values["steel_layer_coordinates_m"]
    from .m5 import ReinforcementLayer
    layers = (
        ReinforcementLayer(
            "BACK_FACE", y_back, values["steel_area_each_face_m2"],
            values["steel_parameters"]),
        ReinforcementLayer(
            "FRONT_FACE", y_front, values["steel_area_each_face_m2"],
            values["steel_parameters"]),
    )
    return build_rectangular_rc_section(
        thickness_m=design.thickness_m,
        analysis_width_m=design.analysis_width_m,
        concrete_fiber_count=count,
        concrete_parameters=values["concrete_parameters"],
        reinforcement_layers=layers,
        concrete_characteristic_lengths_m=(
            values["localization_length_m"],) * count,
        width_mode=design.width_mode)


def _run_m5(values, fiber_count, intervals, curvature_scale=1.0):
    design = values["design"]
    epsilon_cu = values["concrete_ultimate_strain"]
    maximum = 2.0 * epsilon_cu / design.thickness_m * curvature_scale
    base_config = values["m5_config"]
    config = replace(
        base_config,
        positive_curvature_max_1_per_m=maximum,
        negative_curvature_max_abs_1_per_m=maximum,
        curvature_step_1_per_m=maximum / intervals,
        event_curvature_tolerance_1_per_m=maximum / intervals / 1024.0,
        config_version=(f"M5-auto-N{fiber_count}-K{intervals}-"
                        f"X{curvature_scale:g}"))
    section = _section_for_count(values, fiber_count)
    return generate_moment_curvature(
        section=section, material_model=values["material_model"],
        strain_rate_provider=values["strain_rate_provider"], config=config,
        N_target_N=0.0), section, config


def adaptive_m5(autoconfig, *, fiber_counts=(40, 80, 160, 320),
                curvature_intervals=(200, 400, 800), tolerance=0.01,
                initial_curvature_scale=1.0):
    """Apply project numerical refinement without changing physical inputs."""
    if not isinstance(autoconfig, AutoConfigResult):
        raise TypeError("autoconfig must be AutoConfigResult")
    fiber_counts = _validated_refinement_levels(fiber_counts, "fiber_counts")
    curvature_intervals = _validated_refinement_levels(
        curvature_intervals, "curvature_intervals")
    if (isinstance(tolerance, bool) or not isinstance(tolerance, (int, float))
            or not math.isfinite(tolerance) or tolerance <= 0):
        raise ValueError("tolerance must be finite and positive")
    tolerance = float(tolerance)
    if isinstance(initial_curvature_scale, bool) or not math.isfinite(initial_curvature_scale) or initial_curvature_scale <= 0:
        raise ValueError("initial_curvature_scale must be finite and positive")
    fiber_budget = len(fiber_counts) - 1
    curvature_budget = len(curvature_intervals) - 1
    values = autoconfig.values
    required = (
        "material_model", "strain_rate_provider", "steel_parameters",
        "localization_length_m", "m5_config")
    if any(name not in values for name in required):
        return None, ConvergenceAudit(
            status="PARTIAL", error_code="M5_PHYSICAL_CONFIGURATION_REQUIRED",
            tolerance=tolerance, fiber_refinement_budget=fiber_budget,
            curvature_refinement_budget=curvature_budget,
            source_records=source_records(
                "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))

    results = []
    sections = []
    configs = []
    search_scale = initial_curvature_scale
    # A physical limit can lie beyond the former finite-scan window. Expand
    # the numerical window, not any material limit or convergence tolerance,
    # and cap the complete multi-mesh search at one absolute ×64 budget.
    search_multipliers = (1., 2., 4., 8., 16., 32., 64.)
    maximum_search_scale = initial_curvature_scale * search_multipliers[-1]
    for count in fiber_counts:
        result = section = config = None
        for scale in search_multipliers:
            trial_scale = scale * search_scale
            if trial_scale > maximum_search_scale and not math.isclose(
                    trial_scale, maximum_search_scale,
                    rel_tol=1.0e-12, abs_tol=0.0):
                break
            result, section, config = _run_m5(
                values, count, curvature_intervals[0], trial_scale)
            if (result.status != "OK"
                    or getattr(result, "ultimate_status", None) in (
                        "ESTABLISHED", "LIMIT_CONFIGURATION_INCOMPLETE")):
                break
        results.append(result)
        sections.append(section)
        configs.append(config)
        if result.status != "OK":
            return result, ConvergenceAudit(
                status="FAIL",
                fiber_counts=(section.concrete_fiber_count,),
                curvature_intervals=(curvature_intervals[0],),
                tolerance=tolerance,
                fiber_refinement_budget=fiber_budget,
                curvature_refinement_budget=curvature_budget,
                final_fiber_count=section.concrete_fiber_count,
                final_curvature_intervals=curvature_intervals[0],
                error_code="M5_FIBER_REFINEMENT_FAILED",
                source_records=source_records(
                    "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))
        if (result.status == "OK"
                and getattr(result, "ultimate_status", None)
                == "LIMIT_CONFIGURATION_INCOMPLETE"):
            return result, ConvergenceAudit(
                status="PARTIAL",
                fiber_counts=(section.concrete_fiber_count,),
                curvature_intervals=(curvature_intervals[0],),
                tolerance=tolerance,
                fiber_refinement_budget=fiber_budget,
                curvature_refinement_budget=curvature_budget,
                final_fiber_count=section.concrete_fiber_count,
                final_curvature_intervals=curvature_intervals[0],
                error_code="M5_PHYSICAL_CONFIGURATION_REQUIRED",
                source_records=source_records(
                    "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))
        if (result.status == "OK"
                and getattr(result, "ultimate_status", None)
                != "ESTABLISHED"):
            return result, ConvergenceAudit(
                status="PARTIAL",
                fiber_counts=(section.concrete_fiber_count,),
                curvature_intervals=(curvature_intervals[0],),
                tolerance=tolerance,
                fiber_refinement_budget=fiber_budget,
                curvature_refinement_budget=curvature_budget,
                final_fiber_count=section.concrete_fiber_count,
                final_curvature_intervals=curvature_intervals[0],
                error_code="M5_PHYSICAL_LIMIT_NOT_ESTABLISHED",
                source_records=source_records(
                    "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))
        # Reuse only the discovered numerical search range, never section results.
        # Avoid repeating insufficient ranges on each finer fiber mesh.
        current_search_scale = (
            config.positive_curvature_max_1_per_m /
            (2.0 * values['concrete_ultimate_strain'] /
             values['design'].thickness_m))
        if len(results) >= 2:
            # A finer mesh may need a wider curvature search before it reaches
            # the physical limit.  Establish both adjacent meshes at one
            # common range so fiber convergence changes only fiber count.
            previous_count = sections[-2].concrete_fiber_count
            current_count = sections[-1].concrete_fiber_count
            common_scale = current_search_scale
            while True:
                if not _same_m5_refinement_controls(configs[-2], configs[-1]):
                    previous_result, previous_section, previous_config = _run_m5(
                        values, previous_count, curvature_intervals[0],
                        common_scale)
                    results[-2] = previous_result
                    sections[-2] = previous_section
                    configs[-2] = previous_config

                for pair_result, pair_section in zip(
                        results[-2:], sections[-2:]):
                    if pair_result.status != "OK":
                        return pair_result, ConvergenceAudit(
                            status="FAIL",
                            fiber_counts=tuple(
                                item.concrete_fiber_count
                                for item in sections[-2:]),
                            curvature_intervals=(curvature_intervals[0],),
                            tolerance=tolerance,
                            fiber_refinement_budget=fiber_budget,
                            curvature_refinement_budget=curvature_budget,
                            final_fiber_count=(
                                pair_section.concrete_fiber_count),
                            final_curvature_intervals=(
                                curvature_intervals[0]),
                            error_code="M5_FIBER_REFINEMENT_FAILED",
                            source_records=source_records(
                                "M5_FIBER_CONVERGENCE",
                                "M5_CURVATURE_CONVERGENCE"))
                    pair_ultimate_status = getattr(
                        pair_result, "ultimate_status", None)
                    if pair_ultimate_status == "LIMIT_CONFIGURATION_INCOMPLETE":
                        return pair_result, ConvergenceAudit(
                            status="PARTIAL",
                            fiber_counts=tuple(
                                item.concrete_fiber_count
                                for item in sections[-2:]),
                            curvature_intervals=(curvature_intervals[0],),
                            tolerance=tolerance,
                            fiber_refinement_budget=fiber_budget,
                            curvature_refinement_budget=curvature_budget,
                            final_fiber_count=(
                                pair_section.concrete_fiber_count),
                            final_curvature_intervals=(
                                curvature_intervals[0]),
                            error_code="M5_PHYSICAL_CONFIGURATION_REQUIRED",
                            source_records=source_records(
                                "M5_FIBER_CONVERGENCE",
                                "M5_CURVATURE_CONVERGENCE"))

                pair_established = all(
                    getattr(item, "ultimate_status", None) == "ESTABLISHED"
                    for item in results[-2:])
                controls_match = _same_m5_refinement_controls(
                    configs[-2], configs[-1])
                if pair_established and controls_match:
                    break
                if pair_established:
                    return result, ConvergenceAudit(
                        status="FAIL",
                        fiber_counts=tuple(
                            item.concrete_fiber_count
                            for item in sections[-2:]),
                        curvature_intervals=(curvature_intervals[0],),
                        tolerance=tolerance,
                        fiber_refinement_budget=fiber_budget,
                        curvature_refinement_budget=curvature_budget,
                        final_fiber_count=current_count,
                        final_curvature_intervals=curvature_intervals[0],
                        error_code="M5_FIBER_SOLVER_CONFIG_MISMATCH",
                        source_records=source_records(
                            "M5_FIBER_CONVERGENCE",
                            "M5_CURVATURE_CONVERGENCE"))

                next_common_scale = common_scale * 2.0
                if (next_common_scale > maximum_search_scale
                        and not math.isclose(
                            next_common_scale, maximum_search_scale,
                            rel_tol=1.0e-12, abs_tol=0.0)):
                    unresolved_index = next(
                        index for index, item in enumerate(results[-2:])
                        if getattr(item, "ultimate_status", None)
                        != "ESTABLISHED")
                    unresolved_result = results[-2:][unresolved_index]
                    unresolved_section = sections[-2:][unresolved_index]
                    return unresolved_result, ConvergenceAudit(
                        status="PARTIAL",
                        fiber_counts=tuple(
                            item.concrete_fiber_count
                            for item in sections[-2:]),
                        curvature_intervals=(curvature_intervals[0],),
                        tolerance=tolerance,
                        fiber_refinement_budget=fiber_budget,
                        curvature_refinement_budget=curvature_budget,
                        final_fiber_count=(
                            unresolved_section.concrete_fiber_count),
                        final_curvature_intervals=curvature_intervals[0],
                        error_code="M5_PHYSICAL_LIMIT_NOT_ESTABLISHED",
                        source_records=source_records(
                            "M5_FIBER_CONVERGENCE",
                            "M5_CURVATURE_CONVERGENCE"))

                common_scale = next_common_scale
                for offset, count_for_pair in ((-2, previous_count),
                                                (-1, current_count)):
                    pair_result, pair_section, pair_config = _run_m5(
                        values, count_for_pair, curvature_intervals[0],
                        common_scale)
                    results[offset] = pair_result
                    sections[offset] = pair_section
                    configs[offset] = pair_config
                result, section, config = (
                    results[-1], sections[-1], configs[-1])

            current_search_scale = common_scale
            comparison = compare_fiber_convergence(
                results[-2], results[-1], tolerance=tolerance)
            # The final audit also requires event curvatures. Do not stop
            # refining merely because moment magnitudes have converged.
            current_changes = _relative_metrics(results[-2], results[-1])
            if comparison.status == "PASS" and all(
                    value is not None and value <= tolerance
                    for value in current_changes.values()):
                break
            if comparison.status == "CONFIG_REQUIRED":
                break
        search_scale = current_search_scale

    if len(results) < 2:
        return results[-1] if results else None, ConvergenceAudit(
            status="FAIL", fiber_counts=tuple(fiber_counts[:len(results)]),
            curvature_intervals=((curvature_intervals[0],) if results else ()),
            tolerance=tolerance, fiber_refinement_budget=fiber_budget,
            curvature_refinement_budget=curvature_budget,
            final_fiber_count=(sections[-1].concrete_fiber_count
                               if sections else None),
            final_curvature_intervals=(curvature_intervals[0]
                                       if results else None),
            error_code="M5_FIBER_REFINEMENT_FAILED",
            source_records=source_records(
                "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))
    fiber_changes = _relative_metrics(results[-2], results[-1])
    if getattr(results[-1], "ultimate_status", None) != "ESTABLISHED":
        return results[-1], ConvergenceAudit(
            status="PARTIAL",
            fiber_counts=tuple(
                section.concrete_fiber_count for section in sections),
            curvature_intervals=(curvature_intervals[0],),
            fiber_relative_changes=fiber_changes,
            tolerance=tolerance, fiber_refinement_budget=fiber_budget,
            curvature_refinement_budget=curvature_budget,
            final_fiber_count=sections[-1].concrete_fiber_count,
            final_curvature_intervals=curvature_intervals[0],
            error_code="M5_PHYSICAL_LIMIT_NOT_ESTABLISHED",
            source_records=source_records(
                "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))

    curvature_results = [results[-1]]
    final_fiber_count = sections[-1].concrete_fiber_count
    scale = (configs[-1].positive_curvature_max_1_per_m /
             (2.0 * values["concrete_ultimate_strain"] /
              values["design"].thickness_m))
    for intervals in curvature_intervals[1:]:
        result, _, _ = _run_m5(
            values, final_fiber_count, intervals, scale)
        curvature_results.append(result)
        if (result.status != "OK"
                or getattr(result, "ultimate_status", None) != "ESTABLISHED"):
            break
        changes = _relative_metrics(curvature_results[-2], result)
        if all(value is not None and value <= tolerance
               for value in changes.values()):
            break
    curvature_changes = (
        _relative_metrics(curvature_results[-2], curvature_results[-1])
        if len(curvature_results) >= 2 else {})
    final_ultimate_status = getattr(
        curvature_results[-1], "ultimate_status", None)
    if final_ultimate_status != "ESTABLISHED":
        error_code = (
            "M5_PHYSICAL_CONFIGURATION_REQUIRED"
            if final_ultimate_status == "LIMIT_CONFIGURATION_INCOMPLETE"
            else "M5_PHYSICAL_LIMIT_NOT_ESTABLISHED")
        return curvature_results[-1], ConvergenceAudit(
            status="PARTIAL",
            fiber_counts=tuple(
                section.concrete_fiber_count for section in sections),
            curvature_intervals=tuple(
                curvature_intervals[:len(curvature_results)]),
            fiber_relative_changes=fiber_changes,
            curvature_relative_changes=curvature_changes,
            tolerance=tolerance,
            fiber_refinement_budget=fiber_budget,
            curvature_refinement_budget=curvature_budget,
            final_fiber_count=final_fiber_count,
            final_curvature_intervals=(
                curvature_intervals[len(curvature_results) - 1]),
            error_code=error_code,
            source_records=source_records(
                "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))
    complete = (all(value is not None and value <= tolerance
                    for value in fiber_changes.values())
                and curvature_changes
                and all(value is not None and value <= tolerance
                        for value in curvature_changes.values()))
    audit = ConvergenceAudit(
        status="PASS" if complete else "PARTIAL",
        fiber_counts=tuple(
            section.concrete_fiber_count for section in sections),
        curvature_intervals=tuple(
            curvature_intervals[:len(curvature_results)]),
        fiber_relative_changes=fiber_changes,
        curvature_relative_changes=curvature_changes,
        tolerance=tolerance, fiber_refinement_budget=fiber_budget,
        curvature_refinement_budget=curvature_budget,
        final_fiber_count=final_fiber_count,
        final_curvature_intervals=curvature_intervals[len(curvature_results)-1],
        error_code=None if complete else "NUMERICAL_CONVERGENCE_NOT_DEMONSTRATED",
        source_records=source_records(
            "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"))
    return curvature_results[-1], audit


def run_m4_m7_pipeline(*, m3_result, m2_peak_time_s, autoconfig,
                       fiber_counts=(40, 80), curvature_intervals=(100, 200),
                       output_directory=None, progress=None, curvature_range_scale=1.0,
                       defer_material_assessment=False,
                       m5_convergence_tolerance=0.01):
    """Run the full chain only when every required physical input is explicit."""
    if autoconfig.status == "FAIL":
        return StructuralPipelineResult(
            status="FAIL", required_inputs=autoconfig.required_inputs,
            warnings=autoconfig.warnings, error_code=autoconfig.error_code)
    if progress:
        progress("M5 fiber/curvature refinement")
    from .section_cache import cached_section
    controls = dict(
        fiber_counts=fiber_counts, curvature_intervals=curvature_intervals,
        tolerance=m5_convergence_tolerance,
        initial_curvature_scale=curvature_range_scale)
    (m5_result, convergence), cache_hit = cached_section(
        autoconfig, controls, lambda: adaptive_m5(autoconfig, **controls))
    if progress:
        progress('M5 exact-input cache hit' if cache_hit else 'M5 fresh section calculation')
    if m5_result is None or m5_result.status != "OK":
        return StructuralPipelineResult(
            status="PARTIAL", m5=m5_result, convergence=convergence,
            required_inputs=autoconfig.required_inputs,
            error_code=(convergence.error_code if convergence else
                        "M5_CONFIGURATION_REQUIRED"))
    if progress:
        from .reporting import branch_critical_summary
        progress(f"M5 {convergence.status}: {m5_result.concrete_fiber_count} concrete fibers; "
                 f"signed branch events={branch_critical_summary(m5_result)}")
    if convergence.status != "PASS":
        return StructuralPipelineResult(status="PARTIAL", m5=m5_result,
            convergence=convergence, error_code=convergence.error_code)
    if output_directory is not None:
        from .staged_visualization import export_completed_stages
        export_completed_stages(output_directory, m5_result)
    return run_response_for_section(
        m3_result=m3_result, m2_peak_time_s=m2_peak_time_s,
        autoconfig=autoconfig, m5_result=m5_result, convergence=convergence,
        output_directory=output_directory, progress=progress,
        defer_material_assessment=defer_material_assessment)


def run_response_for_section(*, m3_result, m2_peak_time_s, autoconfig,
                             m5_result, convergence, output_directory=None,
                             progress=None, defer_material_assessment=False):
    """Reuse an explicitly supplied section for another load, without refitting it.

    The caller must supply the same physical section configuration. Width
    consistency remains checked by the M6 interface. Final export still
    requires both section and response convergence.
    """
    if getattr(m5_result, "result_version", None) != M5_RESULT_VERSION:
        return StructuralPipelineResult(
            status="PARTIAL", m5=m5_result, convergence=convergence,
            error_code="M5_RESULT_CONTRACT_MISMATCH")
    if getattr(m5_result, "ultimate_status", None) != "ESTABLISHED":
        return StructuralPipelineResult(
            status="PARTIAL", m5=m5_result, convergence=convergence,
            error_code="M5_PHYSICAL_LIMIT_NOT_ESTABLISHED")
    values = autoconfig.values
    for required in ("mass_distribution", "damping_ratio"):
        if required not in values:
            return StructuralPipelineResult(
                status="PARTIAL", m5=m5_result, convergence=convergence,
                required_inputs=autoconfig.required_inputs,
                error_code="M6_PHYSICAL_CONFIGURATION_REQUIRED")

    backbone = m5_result.resistance_backbone()
    design = values["design"]
    mass = equivalent_mass_kg(values["mass_distribution"], design.height_m, 20)
    k0 = backbone.generalized_tangent_N_per_m(
        displacement_m=0.0, height_m=design.height_m,
        integration_segments=20)
    period = 2.0 * math.pi * math.sqrt(mass / k0)
    dt_limit = min(float(m2_peak_time_s) / 20.0, period / 100.0)
    config6 = M6SolverConfig(
        time_step_s=0.8 * dt_limit, abs_tolerance_N=1e-3,
        rel_tolerance=1e-8, max_newton_iterations=30,
        maximum_retry_count=8, minimum_time_step_s=dt_limit / 1024.0,
        retry_reduction_factor=0.5, integration_segments=20,
        tangent_displacement_m=1e-8,
        config_version="M6-auto-numerical-1.0", defer_material_history=True)
    section_provider = SectionStateProvider(
        section=_section_for_count(values, m5_result.concrete_fiber_count),
        material_model=values["material_model"],
        strain_rate_provider=values["strain_rate_provider"],
        config=values["m5_config"], N_target_N=0.0,
        equilibrium_seed_points=(m5_result.negative_section_points[:-1]
                                 + m5_result.positive_section_points))
    def solve_response(solver_config):
        if progress:
            progress(f"M6 dt={solver_config.time_step_s:g}, tail={solver_config.free_response_max_periods:g} Tn")
        return evaluate_from_m3_m5(
            m3_result=m3_result, m5_result=m5_result,
            damping_ratio=values["damping_ratio"],
            t_r_s=m2_peak_time_s, config=solver_config,
            mass_distribution=values["mass_distribution"],
            section_state_provider=section_provider)
    m6_result, response_audit = converge_response(solve_response, config6)
    if response_audit.status != "PASS":
        return StructuralPipelineResult(
            status="PARTIAL", m5=m5_result, m6=m6_result,
            convergence=convergence, response_convergence=response_audit,
            error_code=response_audit.error_code)
    if progress:
        progress("M6 converged; evaluating final M5/M4 material histories")
    if output_directory is not None:
        # Preserve real converged response before the expensive state audit.
        # This is a checkpoint, explicitly not a final/M7-ready result.
        import pickle
        from pathlib import Path
        directory = Path(output_directory)
        directory.mkdir(parents=True, exist_ok=True)
        checkpoint_temp = directory / "response_checkpoint.pkl.tmp"
        with checkpoint_temp.open("wb") as stream:
            pickle.dump((m3_result, m5_result, convergence, m6_result, response_audit), stream)
        checkpoint_temp.replace(directory / "response_checkpoint.pkl")
        from .staged_visualization import export_completed_stages
        export_completed_stages(directory, m5_result, m6_result)
    if defer_material_assessment:
        return StructuralPipelineResult(status="PARTIAL", m5=m5_result,
            m6=m6_result, convergence=convergence, response_convergence=response_audit,
            error_code="MATERIAL_ASSESSMENT_DEFERRED")
    return complete_material_assessment(
        m3_result=m3_result, m5_result=m5_result, convergence=convergence,
        m6_result=m6_result, response_audit=response_audit, autoconfig=autoconfig,
        output_directory=output_directory)


def complete_material_assessment(*, m3_result, m5_result, convergence,
                                 m6_result, response_audit, autoconfig,
                                 output_directory=None, material_history_workers=1,
                                 additional_equilibrium_seeds=()):
    """Finish a converged actual response checkpoint; never regenerate its load."""
    if m6_result.status != "OK" or response_audit.status != "PASS":
        raise ValueError("A numerically converged response is required")
    values = autoconfig.values
    design = values["design"]
    backbone = m5_result.resistance_backbone()
    seed_map = {p.curvature_1_per_m: p for p in (
        m5_result.negative_section_points[:-1] + m5_result.positive_section_points)}
    seed_map.update({p.curvature_1_per_m: p for p in additional_equilibrium_seeds})
    section_provider = SectionStateProvider(
        section=_section_for_count(values, m5_result.concrete_fiber_count),
        material_model=values["material_model"],
        strain_rate_provider=values["strain_rate_provider"],
        config=values["m5_config"], N_target_N=0.0,
        equilibrium_seed_points=tuple(seed_map[k] for k in sorted(seed_map)))
    m6_result = populate_material_histories(m6_result,
        resistance_backbone=backbone, section_state_provider=section_provider,
        integration_segments=20, workers=material_history_workers,
        storage_directory=(Path(output_directory)/'material_summary'
                           if output_directory is not None else None),
        progress=lambda message: print(message, flush=True),
        storage_mode="summary")
    if m6_result.status != "OK":
        return StructuralPipelineResult(
            status="FAIL", m5=m5_result, m6=m6_result,
            convergence=convergence, error_code=m6_result.error_code)

    supplemental = values["supplemental"]
    section = section_provider.section
    yield_limits = {
        fiber.fiber_id: values["steel_yield_strain"]
        for fiber in section.fibers if fiber.material_type == "STEEL"}
    rupture_limits = {
        fiber.fiber_id: values["steel_parameters"].epsilon_su
        for fiber in section.fibers if fiber.material_type == "STEEL"}
    config7 = M7Configuration(
        steel_yield_strain_by_fiber=yield_limits,
        steel_rupture_strain_by_fiber=rupture_limits,
        concrete_ultimate_strain=values["concrete_ultimate_strain"],
        reinforcement_area_m2=values["steel_area_each_face_m2"],
        steel_static_strength_pa=design.steel_fy_pa,
        concrete_static_strength_pa=design.concrete_fck_pa,
        section_width_m=design.analysis_width_m,
        effective_depth_m=values["effective_depth_m"],
        shear_reinforcement_ratio=supplemental.shear_reinforcement_ratio,
        critical_DT_section_m=supplemental.critical_DT_section_m,
        critical_DS_section_m=supplemental.critical_DS_section_m,
        net_tension_state=supplemental.net_tension_state,
        width_mode=design.width_mode, config_version="M7-auto-1.0",
        expected_steel_yield_strength_pa=(
            supplemental.expected_steel_yield_strength_pa),
        expected_concrete_strength_pa=(
            supplemental.expected_concrete_strength_pa),
        expected_strength_source_id=(
            supplemental.expected_strength_source_id),
        pdc_reinforcement_category=(
            supplemental.pdc_reinforcement_category))
    m7_result = evaluate_m7(
        m5_result=m5_result, m6_result=m6_result, config=config7,
        pdc_database=pdc_2025_conventional_each_face_no_shear_database())
    status = "PASS" if (m7_result.status == "OK"
                        and convergence.status == "PASS") else "PARTIAL"
    result = StructuralPipelineResult(
        status=status, m5=m5_result, m6=m6_result, m7=m7_result,
        convergence=convergence, response_convergence=response_audit,
        required_inputs=autoconfig.required_inputs,
        error_code=(None if status == "PASS" else
                    (m7_result.error_code or convergence.error_code)))
    if status == "PASS" and output_directory is not None:
        from .visualization import export_final_figures
        paths = export_final_figures(
            pipeline_result=result, m3_result=m3_result,
            material_limits=config7, output_directory=output_directory,
            integration_segments=20,
            calculation_label=(f"Research model | {autoconfig.values.get('concrete_model', {}).get('model_version', 'legacy concrete')} | {supplemental.rate_mode} | "
                               f"viscous damping ratio={m6_result.damping_ratio:g} | "
                               "Conditional PDC rotation band; not design certification"))
        result = replace(result, visualization_files=paths)
    return result
