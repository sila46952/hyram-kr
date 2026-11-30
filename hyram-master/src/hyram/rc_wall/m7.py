"""M7 individual-limit utilization and conditional PDC rotation assessment.

This stage does not evolve physical damage or predict structural collapse.
"""

from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass, field
import math

from .m5 import M5_RESULT_VERSION
from .sources import SourceCategory, SourceRecord, source_records


M7_MODEL_VERSION = "M7 individual limit utilization assessment 2.4"
M7_ASSESSMENT_SCOPE = (
    "INDIVIDUAL_LIMIT_UTILIZATION_AND_CONDITIONAL_PDC_ROTATION")
DAMAGE_LABELS = {
    0: "ELASTIC",
    1: "SUPERFICIAL",
    2: "MODERATE",
    3: "HEAVY",
    4: "HAZARDOUS",
}
PDC2025_BAND_LABELS = {
    0: "SUPERFICIAL", 1: "MODERATE", 2: "HEAVY",
    3: "HAZARDOUS", 4: "BEYOND_HAZARDOUS_LIMIT",
}


class _InvalidInput(Exception):
    def __init__(self, message, code="INVALID_INPUT"):
        super().__init__(message)
        self.code = code


class _ConfigRequired(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def _field(value, name, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _finite(value, name):
    if isinstance(value, bool):
        raise _InvalidInput(f"{name} must be finite")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _InvalidInput(f"{name} must be finite") from exc
    if not math.isfinite(number):
        raise _InvalidInput(f"{name} must be finite")
    return number


def _positive(value, name, *, config_code=None):
    if value is None and config_code:
        raise _ConfigRequired(f"{name} is not configured", config_code)
    number = _finite(value, name)
    if number <= 0.0:
        raise _InvalidInput(f"{name} must be positive")
    return number


def _nonnegative(value, name):
    number = _finite(value, name)
    if number < 0.0:
        raise _InvalidInput(f"{name} must be nonnegative")
    return number


def _level(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value not in range(5):
        raise _InvalidInput(f"{name} must be an integer from 0 through 4")
    return value


@dataclass(frozen=True)
class M7Configuration:
    steel_yield_strain_by_fiber: dict[str, float] | None
    steel_rupture_strain_by_fiber: dict[str, float] | None
    concrete_ultimate_strain: float | None
    reinforcement_area_m2: float | None
    steel_static_strength_pa: float | None
    concrete_static_strength_pa: float | None
    section_width_m: float | None
    effective_depth_m: float | None
    shear_reinforcement_ratio: float | None
    critical_DT_section_m: float | None
    critical_DS_section_m: float | None
    net_tension_state: bool | None
    width_mode: str | None
    config_version: str
    expected_steel_yield_strength_pa: float | None = None
    expected_concrete_strength_pa: float | None = None
    expected_strength_source_id: str | None = None
    pdc_reinforcement_category: str | None = None


@dataclass(frozen=True)
class PDCThresholdRow:
    RI_min_percent: float
    RI_max_percent: float | None
    ductility_thresholds: tuple[float, float, float, float] | None
    rotation_thresholds: tuple[float, float, float, float]


@dataclass(frozen=True)
class VersionedPDCDatabase:
    rows: tuple[PDCThresholdRow, ...]
    version: str
    rotation_unit: str
    boundary_rule: str
    model: str = "TABULATED"
    source_key: str = "PDC_RC_ROTATION"

    def thresholds_for(self, RI_percent):
        ri = _finite(RI_percent, "RI_percent")
        if self.model == "PDC2025_CONVENTIONAL_EACH_FACE_NO_SHEAR":
            if ri < 0.0:
                raise _InvalidInput("RI_percent must be nonnegative")
            if ri <= 3.0:
                rotation = (0.5, 4.0, 8.0, 12.0)
                upper = 3.0
            else:
                rotation = (
                    0.5,
                    6.4 * ri ** -0.43,
                    12.8 * ri ** -0.43,
                    18.2 * ri ** -0.38,
                )
                upper = None
            return PDCThresholdRow(
                RI_min_percent=0.0 if ri <= 3.0 else 3.0,
                RI_max_percent=upper,
                ductility_thresholds=None,
                rotation_thresholds=rotation)
        for row in self.rows:
            lower = _finite(row.RI_min_percent, "RI_min_percent")
            upper = (None if row.RI_max_percent is None else
                     _finite(row.RI_max_percent, "RI_max_percent"))
            if ri >= lower and (upper is None or ri < upper):
                return row
        raise _ConfigRequired(
            "PDC database has no row for the calculated RI",
            "PDC_DAMAGE_TABLE_NOT_CONFIGURED")


@dataclass(frozen=True)
class DamageLevelPolicy:
    steel_yield_level: int
    steel_rupture_level: int
    concrete_crushing_level: int
    diagonal_tension_failure_level: int
    direct_shear_failure_level: int
    version: str


@dataclass(frozen=True)
class IntegratedDamagePolicy:
    """Explicit project policy; never inferred from PDC rotation bands.

    band_to_damage maps the selected database's five band indices into the
    project's ELASTIC..HAZARDOUS scale. Sources/approval must be supplied.
    No physical thresholds or failure-level defaults are provided here.
    """
    failure_policy: DamageLevelPolicy
    band_to_damage: tuple[int, int, int, int, int]
    ductility_thresholds: tuple[float, float, float, float]
    ductility_boundary_rule: str
    version: str
    source_or_approval: str


def integrate_damage_assessment(result, policy=None):
    """Aggregate already calculated M7 demands without rerunning M1-M6."""
    unavailable = dict(status="CONFIG_REQUIRED", damage_level=None,
                       damage_label=None, governing_modes=(), governing_mode=None)
    if _field(result, "status") != "OK":
        return dict(unavailable, error_code="M7_COMPONENT_ASSESSMENT_NOT_READY")
    if policy is None:
        return dict(unavailable, error_code="INTEGRATED_DAMAGE_POLICY_NOT_CONFIGURED")
    try:
        if not isinstance(policy, IntegratedDamagePolicy):
            raise _InvalidInput("IntegratedDamagePolicy is required")
        if not policy.version.strip() or not policy.source_or_approval.strip():
            raise _InvalidInput("version and source_or_approval are required")
        if len(policy.band_to_damage) != 5:
            raise _InvalidInput("five explicit band mappings are required")
        mapping = tuple(_level(x, "band_to_damage") for x in policy.band_to_damage)
        if any(a > b for a, b in zip(mapping, mapping[1:])):
            raise _InvalidInput("band mappings must be nondecreasing")
        rotation_band = _level(_field(result, "pdc_rotation_damage"), "pdc_rotation_damage")
        mu = _nonnegative(_field(result, "ductility_mu"), "ductility_mu")
        flags = {name: _field(result, name) for name in (
            "steel_yield", "steel_rupture", "concrete_crushing",
            "diagonal_tension_failure", "direct_shear_failure")}
        if any(not isinstance(x, bool) for x in flags.values()):
            raise _InvalidInput("all component failure flags must be explicit booleans")
        material = _policy_levels(policy.failure_policy, flags)
        levels = dict(ROTATION=mapping[rotation_band],
            DUCTILITY=damage_level_from_thresholds(mu, policy.ductility_thresholds,
                                                 policy.ductility_boundary_rule),
            STEEL=material["L_steel"], CONCRETE=material["L_concrete"],
            SHEAR=material["L_shear"])
        final = max(levels.values())
        governing = tuple(name for name, level in levels.items() if level == final)
        return dict(status="OK", error_code=None, damage_level=final,
            damage_label=DAMAGE_LABELS[final], governing_modes=governing,
            governing_mode=governing[0], component_levels=levels,
            policy_version=policy.version, source_or_approval=policy.source_or_approval)
    except _ConfigRequired as exc:
        return dict(unavailable, error_code=exc.code, warning=str(exc))
    except (ValueError, TypeError, AttributeError, _InvalidInput) as exc:
        return dict(unavailable, status="INVALID_INPUT", error_code="INVALID_DAMAGE_POLICY",
                    warning=str(exc))


@dataclass(frozen=True)
class M7Result:
    status: str
    integrated_assessment_status: str = "CONFIG_REQUIRED"
    integrated_assessment_error_code: str | None = "INTEGRATED_DAMAGE_POLICY_NOT_CONFIGURED"
    steel_yield_utilization: float | None = None
    steel_yield: bool | None = None
    steel_rupture_utilization: float | None = None
    steel_rupture: bool | None = None
    concrete_crushing_utilization: float | None = None
    concrete_crushing: bool | None = None
    u_y_m: float | None = None
    ductility_mu: float | None = None
    chord_rotation_rad: float | None = None
    chord_rotation_deg: float | None = None
    RI_percent: float | None = None
    RI_nominal_percent: float | None = None
    RI_PDC_percent: float | None = None
    pdc_rotation_damage: int | None = None
    steel_yield_state: str | None = None
    steel_rupture_state: str | None = None
    concrete_crushing_state: str | None = None
    diagonal_tension_state: str | None = None
    direct_shear_state: str | None = None
    ductility_diagnostic: float | None = None
    f_dc_DT_MPa: float | None = None
    rho: float | None = None
    v_c_DT_MPa: float | None = None
    v_c_DT_upper_MPa: float | None = None
    V_d_DT_N: float | None = None
    V_c_DT_N: float | None = None
    U_DT: float | None = None
    diagonal_tension_failure: bool | None = None
    f_dc_DS_MPa: float | None = None
    V_d_DS_N: float | None = None
    V_c_DS_N: float | None = None
    U_DS: float | None = None
    direct_shear_failure: bool | None = None
    U_shear: float | None = None
    shear_failure: bool | None = None
    L_rotation: int | None = None
    L_ductility: int | None = None
    L_steel: int | None = None
    L_concrete: int | None = None
    L_shear: int | None = None
    damage_level: int | None = None
    damage_label: str | None = None
    governing_mode: str | None = None
    governing_modes: tuple[str, ...] = field(default_factory=tuple)
    critical_steel_yield: dict | None = None
    critical_steel_rupture: dict | None = None
    critical_concrete_crushing: dict | None = None
    critical_DT_section_m: float | None = None
    critical_DS_section_m: float | None = None
    shear_history_N: tuple[tuple[float, ...], ...] = field(default_factory=tuple)
    external_equilibrium_max_abs_difference_N: float | None = None
    PDC_database_version: str | None = None
    damage_policy_version: str | None = None
    expected_strength_source_id: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = M7_MODEL_VERSION
    config_version: str | None = None
    source_records: tuple = field(default_factory=tuple)
    assessment_scope: str = M7_ASSESSMENT_SCOPE
    collapse_prediction: bool = False

    def to_dict(self):
        return asdict(self)


def pdc_2025_conventional_each_face_no_shear_database():
    """Versioned PDC 2025 Table 4-1 lookup for one explicit RC category."""
    return VersionedPDCDatabase(
        rows=(), version="PDC-TR-06-08-2025-04-23-T4.1",
        rotation_unit="DEG", boundary_rule="LOWER_LEVEL_AT_THRESHOLD",
        model="PDC2025_CONVENTIONAL_EACH_FACE_NO_SHEAR")


def diagonal_tension_capacity_N(f_c_static_pa, rho, width_m,
                                effective_depth_m):
    f_c_mpa = _positive(f_c_static_pa, "f_c_static_pa") / 1.0e6
    ratio = _finite(rho, "rho")
    if ratio < 0.0:
        raise _InvalidInput("rho must be nonnegative")
    width = _positive(width_m, "width_m")
    depth = _positive(effective_depth_m, "effective_depth_m")
    f_dc = f_c_mpa
    raw = 0.15777 * math.sqrt(f_dc) + 17.2369 * ratio
    upper = 0.29062 * math.sqrt(f_dc)
    strength = min(raw, upper)
    capacity = strength * 1.0e6 * width * depth
    return capacity, f_dc, strength, upper


def direct_shear_capacity_N(f_c_static_pa, width_m, effective_depth_m,
                            chord_rotation_rad, net_tension_state):
    f_c_mpa = _positive(f_c_static_pa, "f_c_static_pa") / 1.0e6
    width = _positive(width_m, "width_m")
    depth = _positive(effective_depth_m, "effective_depth_m")
    theta = abs(_finite(chord_rotation_rad, "chord_rotation_rad"))
    if not isinstance(net_tension_state, bool):
        raise _ConfigRequired(
            "net tension state is not available",
            "NET_TENSION_STATE_NOT_AVAILABLE")
    f_dc = 1.10 * f_c_mpa
    eligible = theta <= math.radians(2.0) and not net_tension_state
    capacity = (0.16 * f_dc * 1.0e6 * width * depth
                if eligible else 0.0)
    return capacity, f_dc, eligible


def reinforcement_index_percent(A_s_m2, f_s_static_pa, width_m,
                                effective_depth_m, f_c_static_pa):
    area = _positive(A_s_m2, "A_s_m2")
    steel = _positive(f_s_static_pa, "f_s_static_pa")
    width = _positive(width_m, "width_m")
    depth = _positive(effective_depth_m, "effective_depth_m")
    concrete = _positive(f_c_static_pa, "f_c_static_pa")
    return area * steel / (width * depth * concrete) * 100.0


def _three_point_derivative(x0, x1, x2, y0, y1, y2, x):
    """Derivative of the three-point Lagrange interpolating polynomial."""
    term0 = y0 * (2.0 * x - x1 - x2) / ((x0-x1) * (x0-x2))
    term1 = y1 * (2.0 * x - x0 - x2) / ((x1-x0) * (x1-x2))
    term2 = y2 * (2.0 * x - x0 - x1) / ((x2-x0) * (x2-x1))
    return term0 + term1 + term2


def recover_shear_history_N(section_z_m, section_moment_Nm):
    z = tuple(_finite(value, "section_z_m") for value in section_z_m)
    if len(z) < 3 or any(b <= a for a, b in zip(z, z[1:])):
        raise _InvalidInput(
            "at least three strictly increasing section z coordinates required")
    history = []
    for row in section_moment_Nm:
        moments = tuple(_finite(value, "section moment") for value in row)
        if len(moments) != len(z):
            raise _InvalidInput("moment row length must match section z")
        derivatives = []
        for index, coordinate in enumerate(z):
            if index == 0:
                indices = (0, 1, 2)
            elif index == len(z) - 1:
                indices = (len(z)-3, len(z)-2, len(z)-1)
            else:
                indices = (index-1, index, index+1)
            i0, i1, i2 = indices
            derivatives.append(_three_point_derivative(
                z[i0], z[i1], z[i2], moments[i0], moments[i1],
                moments[i2], coordinate))
        history.append(tuple(derivatives))
    if not history:
        raise _InvalidInput("section moment history is empty")
    return tuple(history)


def _interpolate_at(z, values, target):
    location = _finite(target, "critical section")
    if location < z[0] or location > z[-1]:
        raise _InvalidInput("critical section lies outside section z domain")
    index = bisect_left(z, location)
    if index < len(z) and z[index] == location:
        return values[index]
    ratio = (location - z[index-1]) / (z[index] - z[index-1])
    return values[index-1] + ratio * (values[index] - values[index-1])


def shear_demand_N(section_z_m, shear_history_N, critical_section_m):
    z = tuple(section_z_m)
    return max(abs(_interpolate_at(z, row, critical_section_m))
               for row in shear_history_N)


def utilization(demand, capacity):
    demand_value = abs(_finite(demand, "demand"))
    capacity_value = _finite(capacity, "capacity")
    if capacity_value < 0.0:
        raise _InvalidInput("capacity must be nonnegative")
    if capacity_value == 0.0:
        return math.inf if demand_value > 0.0 else 0.0
    return demand_value / capacity_value


def damage_level_from_thresholds(value, thresholds, boundary_rule):
    number = _finite(value, "damage demand")
    limits = tuple(_finite(item, "damage threshold") for item in thresholds)
    if len(limits) != 4 or any(item < 0.0 for item in limits) or any(
            b <= a for a, b in zip(limits, limits[1:])):
        raise _InvalidInput("four strictly increasing nonnegative thresholds required")
    if boundary_rule == "UPPER_LEVEL_AT_THRESHOLD":
        return bisect_right(limits, number)
    if boundary_rule == "LOWER_LEVEL_AT_THRESHOLD":
        return bisect_left(limits, number)
    raise _InvalidInput("unsupported PDC threshold boundary rule")


def _critical_record(m6_result, candidate_indices):
    time_index, z_index, fiber_index = candidate_indices
    return {
        "time_index": time_index,
        "time_s": _field(m6_result, "time_s")[time_index],
        "section_z_m": _field(m6_result, "section_z_m")[z_index],
        "fiber_id": _field(m6_result, "material_fiber_ids")[fiber_index],
        "strain": _field(m6_result, "material_strain")[time_index][z_index][fiber_index],
        "stress_pa": _field(m6_result, "material_stress_pa")[time_index][z_index][fiber_index],
    }


def _summary_critical_record(m6_result, state):
    return {
        "time_index": state.time_index,
        "time_s": _field(m6_result, "time_s")[state.time_index],
        "section_z_m": _field(m6_result, "section_z_m")[state.z_index],
        "fiber_id": _field(m6_result, "material_fiber_ids")[
            state.fiber_index],
        "strain": state.strain,
        "stress_pa": state.stress_pa,
    }


def _validate_material_summary(m6_result):
    from .material_summary import (
        MATERIAL_SUMMARY_VERSION, MaterialAssessmentSummary)
    import numpy as np
    summary = _field(m6_result, "material_assessment_summary")
    if not isinstance(summary, MaterialAssessmentSummary):
        return None
    time = tuple(_field(m6_result, "time_s", ()))
    z = tuple(_field(m6_result, "section_z_m", ()))
    ids = tuple(_field(m6_result, "material_fiber_ids", ()))
    kinds = tuple(_field(m6_result, "material_types", ()))
    y_values = tuple(_field(m6_result, "material_fiber_y_m", ()))
    areas = tuple(_field(m6_result, "material_fiber_area_m2", ()))
    steel = tuple(i for i, kind in enumerate(kinds) if kind == "STEEL")
    concrete = tuple(i for i, kind in enumerate(kinds)
                     if kind == "CONCRETE")
    if (summary.contract_version != MATERIAL_SUMMARY_VERSION
            or tuple(_field(m6_result, "material_state_axes", ())) !=
                ("time", "section_z", "fiber")
            or summary.time_count != len(time)
            or summary.source_shape != (len(time), len(z), len(ids))
            or summary.section_z_m != z or summary.fiber_ids != ids
            or summary.material_types != kinds
            or summary.fiber_y_m != y_values
            or summary.fiber_area_m2 != areas
            or summary.steel_fiber_indices != steel
            or summary.concrete_fiber_indices != concrete
            or len(summary.steel_max_abs_states) != len(steel)
            or len(summary.steel_max_tension_states) != len(steel)
            or len(summary.concrete_min_states) != len(concrete)
            or not steel or not concrete):
        raise _ConfigRequired(
            "M6 material summary is incomplete",
            "M6_MATERIAL_HISTORY_NOT_AVAILABLE")
    if any(kind not in ("STEEL", "CONCRETE") for kind in kinds):
        raise _InvalidInput("material_types contains an unsupported type")
    steel_history = np.asarray(summary.steel_strain_history, dtype=float)
    compression = np.asarray(summary.concrete_compression_strain, dtype=float)
    compression_z = np.asarray(
        summary.concrete_compression_z_index, dtype=np.int64)
    compression_fiber = np.asarray(
        summary.concrete_compression_fiber_index, dtype=np.int64)
    if (steel_history.shape != (len(time), len(z), len(steel))
            or compression.shape != (len(time),)
            or compression_z.shape != (len(time),)
            or compression_fiber.shape != (len(time),)
            or not np.isfinite(steel_history).all()
            or not np.isfinite(compression).all()
            or np.any(compression_z < 0) or np.any(compression_z >= len(z))
            or any(int(value) not in concrete for value in compression_fiber)):
        raise _InvalidInput("M6 material summary arrays are invalid")
    for state, fiber in zip(summary.steel_max_abs_states, steel):
        if (state.fiber_index != fiber or not 0 <= state.time_index < len(time)
                or not 0 <= state.z_index < len(z)
                or not math.isfinite(state.strain)
                or not math.isfinite(state.stress_pa)):
            raise _InvalidInput("M6 steel material summary is invalid")
    for state, fiber in zip(summary.steel_max_tension_states, steel):
        if (state.fiber_index != fiber or not 0 <= state.time_index < len(time)
                or not 0 <= state.z_index < len(z)
                or not math.isfinite(state.strain)
                or not math.isfinite(state.stress_pa)):
            raise _InvalidInput("M6 steel material summary is invalid")
    for state, fiber in zip(summary.concrete_min_states, concrete):
        if (state.fiber_index != fiber or not 0 <= state.time_index < len(time)
                or not 0 <= state.z_index < len(z)
                or not math.isfinite(state.strain)
                or not math.isfinite(state.stress_pa)):
            raise _InvalidInput("M6 concrete material summary is invalid")
    return summary


def _validate_material_history(m6_result):
    if tuple(_field(m6_result, "material_state_axes", ())) != (
            "time", "section_z", "fiber"):
        raise _ConfigRequired(
            "M6 material-state axes are not configured",
            "M6_MATERIAL_HISTORY_NOT_AVAILABLE")
    time = tuple(_field(m6_result, "time_s", ()))
    z = tuple(_field(m6_result, "section_z_m", ()))
    ids = tuple(_field(m6_result, "material_fiber_ids", ()))
    types = tuple(_field(m6_result, "material_types", ()))
    strains = _field(m6_result, "material_strain", ())
    stresses = _field(m6_result, "material_stress_pa", ())
    yielded = tuple(_field(m6_result, "material_yielded", ()))
    ruptured = tuple(_field(m6_result, "material_ruptured", ()))
    y_values = tuple(_field(m6_result, "material_fiber_y_m", ()))
    areas = tuple(_field(m6_result, "material_fiber_area_m2", ()))
    if (not time or not z or not ids or len(types) != len(ids)
            or len(y_values) != len(ids) or len(areas) != len(ids)
            or not len(strains) or not len(stresses) or not yielded or not ruptured):
        raise _ConfigRequired(
            "M6 material histories are incomplete",
            "M6_MATERIAL_HISTORY_NOT_AVAILABLE")
    for history, name in ((strains, "strain"), (stresses, "stress"),
                          (yielded, "yielded"), (ruptured, "ruptured")):
        if len(history) != len(time):
            raise _InvalidInput(f"material {name} time axis mismatch")
        for row in history:
            if len(row) != len(z) or any(len(fibers) != len(ids)
                                         for fibers in row):
                raise _InvalidInput(f"material {name} axes mismatch")
    for history, name in ((strains, "strain"), (stresses, "stress")):
        from .history_storage import all_finite
        if not all_finite(history):
            raise _InvalidInput(f"material {name} contains NaN or Inf")
    if any(material not in ("STEEL", "CONCRETE") for material in types):
        raise _InvalidInput("material_types contains an unsupported type")
    return time, z, ids, types, strains, stresses


def _material_assessment(m6_result, config):
    summary = _validate_material_summary(m6_result)
    if summary is not None:
        ids = summary.fiber_ids
        yield_limits = config.steel_yield_strain_by_fiber
        rupture_limits = config.steel_rupture_strain_by_fiber
        if yield_limits is None or rupture_limits is None:
            raise _ConfigRequired(
                "steel yield and rupture strains are not configured",
                "STEEL_MATERIAL_LIMITS_NOT_CONFIGURED")
        epsilon_cu = _positive(
            config.concrete_ultimate_strain, "concrete_ultimate_strain",
            config_code="CONCRETE_ULTIMATE_STRAIN_NOT_CONFIGURED")

        def governing_steel(states, limits, label, *, absolute):
            candidates = []
            for state in states:
                limit = _positive(
                    limits.get(ids[state.fiber_index]),
                    f"{label} strain for {ids[state.fiber_index]}",
                    config_code="STEEL_MATERIAL_LIMITS_NOT_CONFIGURED")
                demand = abs(state.strain) if absolute else state.strain
                candidates.append((
                    demand / limit, state.time_index,
                    state.z_index, state.fiber_index, state))
            utilization, *governing = max(candidates)
            return max(0.0, utilization), *governing

        uy, _, _, _, yield_state = governing_steel(
            summary.steel_max_abs_states, yield_limits, "yield",
            absolute=True)
        ur, _, _, _, rupture_state = governing_steel(
            summary.steel_max_tension_states, rupture_limits, "rupture",
            absolute=False)
        concrete_state = min(
            summary.concrete_min_states,
            key=lambda state: (state.strain, state.time_index,
                               state.z_index, state.fiber_index))
        uc = abs(concrete_state.strain) / epsilon_cu
        return {
            "steel_yield_utilization": uy,
            "steel_yield": uy >= 1.0,
            "steel_rupture_utilization": ur,
            "steel_rupture": ur >= 1.0,
            "concrete_crushing_utilization": uc,
            "concrete_crushing": uc >= 1.0,
            "critical_steel_yield": _summary_critical_record(
                m6_result, yield_state),
            "critical_steel_rupture": _summary_critical_record(
                m6_result, rupture_state),
            "critical_concrete_crushing": _summary_critical_record(
                m6_result, concrete_state),
        }
    time, z, ids, types, strains, _ = _validate_material_history(m6_result)
    del time, z
    steel_indices = [i for i, material in enumerate(types)
                     if material == "STEEL"]
    concrete_indices = [i for i, material in enumerate(types)
                        if material == "CONCRETE"]
    if not steel_indices or not concrete_indices:
        raise _ConfigRequired(
            "steel and concrete fibers are required",
            "M6_MATERIAL_HISTORY_NOT_AVAILABLE")
    yield_limits = config.steel_yield_strain_by_fiber
    rupture_limits = config.steel_rupture_strain_by_fiber
    if yield_limits is None or rupture_limits is None:
        raise _ConfigRequired(
            "steel yield and rupture strains are not configured",
            "STEEL_MATERIAL_LIMITS_NOT_CONFIGURED")
    epsilon_cu = _positive(
        config.concrete_ultimate_strain, "concrete_ultimate_strain",
        config_code="CONCRETE_ULTIMATE_STRAIN_NOT_CONFIGURED")

    # Bounded reductions preserve the old tuple max/min rules, including ties.
    import numpy as np
    yl = np.array([_positive(yield_limits.get(ids[i]), f'yield strain for {ids[i]}',
        config_code='STEEL_MATERIAL_LIMITS_NOT_CONFIGURED') for i in steel_indices])
    rl = np.array([_positive(rupture_limits.get(ids[i]), f'rupture strain for {ids[i]}',
        config_code='STEEL_MATERIAL_LIMITS_NOT_CONFIGURED') for i in steel_indices])
    best_y = best_r = best_c = None
    for start in range(0, len(strains), 16):
        block = np.asarray(strains[start:start+16], dtype=float)
        steel_signed = block[:, :, steel_indices]
        for ratios, which in ((np.abs(steel_signed) / yl, 'yield'),
                              (steel_signed / rl, 'rupture')):
            flat = ratios.ravel()
            index = len(flat)-1-int(np.argmax(flat[::-1]))
            ti, zi, fi = (int(v) for v in np.unravel_index(index, ratios.shape))
            candidate = (float(flat[index]), start+ti, zi, steel_indices[fi])
            if which == 'yield':
                best_y = candidate if best_y is None else max(best_y, candidate)
            else:
                best_r = candidate if best_r is None else max(best_r, candidate)
        concrete = block[:, :, concrete_indices]
        index = int(np.argmin(concrete))
        ti, zi, fi = (int(v) for v in np.unravel_index(index, concrete.shape))
        candidate = (float(concrete.flat[index]), start+ti, zi, concrete_indices[fi])
        best_c = candidate if best_c is None else min(best_c, candidate)
    uy, yti, yzi, yfi = best_y
    ur, rti, rzi, rfi = best_r
    ur = max(0.0, ur)
    min_concrete, cti, czi, cfi = best_c
    uc = abs(min_concrete) / epsilon_cu
    return {
        "steel_yield_utilization": uy,
        "steel_yield": uy >= 1.0,
        "steel_rupture_utilization": ur,
        "steel_rupture": ur >= 1.0,
        "concrete_crushing_utilization": uc,
        "concrete_crushing": uc >= 1.0,
        "critical_steel_yield": _critical_record(m6_result, (yti, yzi, yfi)),
        "critical_steel_rupture": _critical_record(m6_result, (rti, rzi, rfi)),
        "critical_concrete_crushing": _critical_record(
            m6_result, (cti, czi, cfi)),
    }


def _validate_pdc(database, RI_percent):
    if database is None:
        raise _ConfigRequired("PDC damage table is not configured",
                              "PDC_DAMAGE_TABLE_NOT_CONFIGURED")
    if (not isinstance(database.version, str) or not database.version.strip()
            or database.rotation_unit not in ("RAD", "DEG")):
        raise _InvalidInput("PDC database metadata is invalid")
    if not database.version.startswith("PDC-TR-06-08-2025-04-23"):
        raise _InvalidInput(
            "only PDC TR-06-08 dated 23 April 2025 is supported",
            "PDC_DATABASE_VERSION_MISMATCH")
    row = database.thresholds_for(RI_percent)
    return row


def _policy_levels(policy, flags):
    if policy is None:
        raise _ConfigRequired(
            "failure-to-damage mapping is not configured",
            "FAILURE_DAMAGE_MAPPING_NOT_CONFIGURED")
    if not isinstance(policy.version, str) or not policy.version.strip():
        raise _InvalidInput("damage policy version is required")
    levels = {
        "steel_yield": _level(policy.steel_yield_level,
                              "steel_yield_level"),
        "steel_rupture": _level(policy.steel_rupture_level,
                                "steel_rupture_level"),
        "concrete": _level(policy.concrete_crushing_level,
                           "concrete_crushing_level"),
        "DT": _level(policy.diagonal_tension_failure_level,
                     "diagonal_tension_failure_level"),
        "DS": _level(policy.direct_shear_failure_level,
                     "direct_shear_failure_level"),
    }
    return {
        "L_steel": max(levels["steel_yield"] if flags["steel_yield"] else 0,
                       levels["steel_rupture"] if flags["steel_rupture"] else 0),
        "L_concrete": levels["concrete"] if flags["concrete_crushing"] else 0,
        "L_shear": max(levels["DT"] if flags["diagonal_tension_failure"] else 0,
                       levels["DS"] if flags["direct_shear_failure"] else 0),
    }


def evaluate_m7(*, m5_result, m6_result, config,
                pdc_database=None, damage_policy=None, m3_result=None):
    """Assess only the seven configured M7 damage/failure modes."""
    values = {
        "config_version": _field(config, "config_version"),
        "source_records": source_records(
            "PDC_RI", "PDC_RC_ROTATION", "UFC_DIAGONAL_TENSION",
            "UFC_DIRECT_SHEAR"),
    }
    result_warnings = [
        "INDIVIDUAL_LIMIT_UTILIZATION_NOT_DAMAGE_EVOLUTION_OR_COLLAPSE_PREDICTION"
    ]
    try:
        if (_field(m6_result, "status") != "OK"
                or _field(m6_result, "can_run_m7") is not True):
            raise _ConfigRequired("M6 is not ready for M7",
                                  "M6_NOT_READY_FOR_M7")
        if _field(m5_result, "status") != "OK":
            raise _ConfigRequired("M5 result is not ready", "M5_NOT_READY")
        if _field(m5_result, "result_version") != M5_RESULT_VERSION:
            raise _ConfigRequired(
                "M5 result contract is absent or obsolete",
                "M5_RESULT_CONTRACT_MISMATCH")
        if _field(m5_result, "ultimate_status") != "ESTABLISHED":
            raise _ConfigRequired(
                "M5 physical ultimate is not established in both directions",
                "M5_PHYSICAL_LIMIT_NOT_ESTABLISHED")
        # New M5 results explicitly distinguish a configured tensile rupture
        # limit from an unevaluable one.  Legacy external fixtures without the
        # field remain governed by the explicit M7 configuration below.
        if _field(m5_result, "steel_rupture_evaluable") is False:
            raise _ConfigRequired(
                "M5 steel rupture strain is not configured",
                "STEEL_MATERIAL_LIMITS_NOT_CONFIGURED")
        if not isinstance(config, M7Configuration):
            raise _ConfigRequired("M7 configuration is required",
                                  "M7_CONFIGURATION_NOT_CONFIGURED")
        if not isinstance(config.config_version, str) or not config.config_version.strip():
            raise _InvalidInput("config_version is required")

        width5 = _positive(_field(m5_result, "analysis_width_m"),
                           "M5 analysis_width_m")
        width6 = _positive(_field(m6_result, "analysis_width_m"),
                           "M6 analysis_width_m")
        width_capacity = _positive(
            config.section_width_m, "section_width_m",
            config_code="SECTION_GEOMETRY_NOT_CONFIGURED")
        mode5 = _field(m5_result, "width_mode")
        mode6 = _field(m6_result, "width_mode")
        if (mode5 != mode6 or mode5 != config.width_mode
                or not math.isclose(width5, width6, rel_tol=1e-12, abs_tol=1e-12)
                or not math.isclose(width5, width_capacity,
                                    rel_tol=1e-12, abs_tol=1e-12)
                or (mode5 == "UNIT_STRIP" and not math.isclose(
                    width5, 1.0, rel_tol=0.0, abs_tol=1e-12))):
            raise _InvalidInput("M5/M6/capacity width conventions differ",
                                "WIDTH_CONVENTION_MISMATCH")

        values.update(_material_assessment(m6_result, config))
        values.update(
            steel_yield_state=("YIELDED" if values["steel_yield"]
                               else "NOT_YIELDED"),
            steel_rupture_state=("RUPTURED" if values["steel_rupture"]
                                 else "NOT_RUPTURED"),
            concrete_crushing_state=(
                "CRUSHED" if values["concrete_crushing"]
                else "NOT_CRUSHED"),
        )
        height = _positive(_field(m6_result, "wall_height_m"),
                           "wall_height_m")
        kappa_y = _field(m5_result, "kappa_y_1_per_m")
        if kappa_y is None:
            raise _ConfigRequired("kappa_y is unavailable",
                                  "YIELD_CURVATURE_NOT_CONFIGURED")
        kappa_y = _finite(kappa_y, "kappa_y_1_per_m")
        u_y = kappa_y * height**2 / 4.0
        if u_y == 0.0:
            raise _ConfigRequired("yield displacement is zero",
                                  "YIELD_DISPLACEMENT_NOT_AVAILABLE")
        u_max = _nonnegative(_field(m6_result, "u_max_m"), "u_max_m")
        mu = u_max / abs(u_y)
        theta_rad = math.atan(u_max / height)
        theta_deg = math.degrees(theta_rad)
        values.update(u_y_m=u_y, ductility_mu=mu,
                      ductility_diagnostic=mu,
                      chord_rotation_rad=theta_rad,
                      chord_rotation_deg=theta_deg)

        area = _positive(
            config.reinforcement_area_m2, "reinforcement_area_m2",
            config_code="RI_CONFIGURATION_NOT_CONFIGURED")
        steel_static = _positive(
            config.steel_static_strength_pa, "steel_static_strength_pa",
            config_code="RI_CONFIGURATION_NOT_CONFIGURED")
        concrete_static = _positive(
            config.concrete_static_strength_pa,
            "concrete_static_strength_pa",
            config_code="RI_CONFIGURATION_NOT_CONFIGURED")
        depth = _positive(
            config.effective_depth_m, "effective_depth_m",
            config_code="SECTION_GEOMETRY_NOT_CONFIGURED")
        RI_nominal = reinforcement_index_percent(
            area, steel_static, width_capacity, depth, concrete_static)
        values["RI_nominal_percent"] = RI_nominal

        if (config.expected_steel_yield_strength_pa is None
                or config.expected_concrete_strength_pa is None
                or not isinstance(config.expected_strength_source_id, str)
                or not config.expected_strength_source_id.strip()):
            raise _ConfigRequired(
                "PDC RI requires expected concrete and steel strengths "
                "including applicable SIF, with a traceable source",
                "EXPECTED_STRENGTH_REQUIRED")
        expected_steel = _positive(
            config.expected_steel_yield_strength_pa,
            "expected_steel_yield_strength_pa")
        expected_concrete = _positive(
            config.expected_concrete_strength_pa,
            "expected_concrete_strength_pa")
        RI = reinforcement_index_percent(
            area, expected_steel, width_capacity, depth, expected_concrete)
        values.update(
            RI_percent=RI, RI_PDC_percent=RI,
            expected_strength_source_id=config.expected_strength_source_id)

        if (config.pdc_reinforcement_category
                != "CONVENTIONAL_EACH_FACE_NO_SHEAR"):
            raise _ConfigRequired(
                "PDC Table 4-1 reinforcement category must be explicitly "
                "confirmed",
                "PDC_REINFORCEMENT_CATEGORY_REQUIRED")

        row = _validate_pdc(pdc_database, RI)
        rotation_demand = (theta_deg if pdc_database.rotation_unit == "DEG"
                           else theta_rad)
        L_rotation = damage_level_from_thresholds(
            rotation_demand, row.rotation_thresholds,
            pdc_database.boundary_rule)
        values.update(L_ductility=None, L_rotation=L_rotation,
                      pdc_rotation_damage=L_rotation,
                      PDC_database_version=pdc_database.version)

        if config.shear_reinforcement_ratio is None:
            raise _ConfigRequired(
                "rho is not configured",
                "SHEAR_REINFORCEMENT_RATIO_NOT_CONFIGURED")
        if (config.critical_DT_section_m is None
                or config.critical_DS_section_m is None):
            raise _ConfigRequired(
                "shear critical sections are not configured",
                "SHEAR_CRITICAL_SECTION_REQUIRED")
        rho = _finite(config.shear_reinforcement_ratio, "rho")
        if rho < 0.0:
            raise _InvalidInput("rho must be nonnegative")
        z = tuple(_field(m6_result, "section_z_m", ()))
        moments = tuple(_field(m6_result, "section_moment_Nm", ()))
        shear_history = recover_shear_history_N(z, moments)
        demand_dt = shear_demand_N(
            z, shear_history, config.critical_DT_section_m)
        demand_ds = shear_demand_N(
            z, shear_history, config.critical_DS_section_m)
        capacity_dt, f_dc_dt, v_dt, v_upper = (
            diagonal_tension_capacity_N(
                concrete_static, rho, width_capacity, depth))
        capacity_ds, f_dc_ds, _ = direct_shear_capacity_N(
            concrete_static, width_capacity, depth, theta_rad,
            config.net_tension_state)
        u_dt = utilization(demand_dt, capacity_dt)
        u_ds = utilization(demand_ds, capacity_ds)
        failure_dt = u_dt >= 1.0
        failure_ds = u_ds >= 1.0
        u_shear = max(u_dt, u_ds)
        values.update(
            f_dc_DT_MPa=f_dc_dt, rho=rho, v_c_DT_MPa=v_dt,
            v_c_DT_upper_MPa=v_upper, V_d_DT_N=demand_dt,
            V_c_DT_N=capacity_dt, U_DT=u_dt,
            diagonal_tension_failure=failure_dt,
            diagonal_tension_state=("FAIL" if failure_dt else "PASS"),
            f_dc_DS_MPa=f_dc_ds, V_d_DS_N=demand_ds,
            V_c_DS_N=capacity_ds, U_DS=u_ds,
            direct_shear_failure=failure_ds, U_shear=u_shear,
            direct_shear_state=("FAIL" if failure_ds else "PASS"),
            shear_failure=u_shear >= 1.0,
            critical_DT_section_m=float(config.critical_DT_section_m),
            critical_DS_section_m=float(config.critical_DS_section_m),
            shear_history_N=shear_history)

        flags = {
            "steel_yield": values["steel_yield"],
            "steel_rupture": values["steel_rupture"],
            "concrete_crushing": values["concrete_crushing"],
            "diagonal_tension_failure": failure_dt,
            "direct_shear_failure": failure_ds,
        }
        if damage_policy is None:
            values.update(L_steel=None, L_concrete=None, L_shear=None)
            values["damage_policy_version"] = "PDC2025_ROTATION_ONLY"
            component_levels = {"PDC_ROTATION": values["L_rotation"]}
        else:
            if pdc_database.model == "PDC2025_CONVENTIONAL_EACH_FACE_NO_SHEAR":
                raise _ConfigRequired(
                    "PDC band indices and project damage levels have different meanings; "
                    "use integrate_damage_assessment with an explicit band mapping",
                    "PDC_BAND_DAMAGE_SCALE_MAPPING_REQUIRED")
            values.update(_policy_levels(damage_policy, flags))
            values["damage_policy_version"] = damage_policy.version
            component_levels = {
                "PDC_ROTATION": values["L_rotation"],
                "STEEL_POLICY": values["L_steel"],
                "CONCRETE_POLICY": values["L_concrete"],
                "SHEAR_POLICY": values["L_shear"],
            }
            result_warnings.append(
                "FAILURE_DAMAGE_MAPPING_IS_PROJECT_POLICY_NOT_PDC_TABLE_4_1")
        final_level = max(component_levels.values())
        governing = tuple(name for name, level in component_levels.items()
                          if level == final_level)
        values.update(damage_level=final_level,
                      damage_label=(PDC2025_BAND_LABELS[final_level]
                          if damage_policy is None and pdc_database.model ==
                          "PDC2025_CONVENTIONAL_EACH_FACE_NO_SHEAR"
                          else DAMAGE_LABELS[final_level]),
                      governing_mode=governing[0],
                      governing_modes=governing)

        if m3_result is not None and _field(m3_result, "status") == "OK":
            external = tuple(_field(m3_result, "V_base_N", ()))
            if len(external) == len(shear_history):
                internal_base = tuple(row[0] for row in shear_history)
                values["external_equilibrium_max_abs_difference_N"] = max(
                    abs(ext-intv) for ext, intv in zip(external, internal_base))
            else:
                result_warnings.append(
                    "EXTERNAL_EQUILIBRIUM_AUDIT_LENGTH_MISMATCH")
        return M7Result(status="OK", warnings=tuple(result_warnings), **values)
    except _ConfigRequired as exc:
        return M7Result(status="CONFIG_REQUIRED", error_code=exc.code,
                        warnings=(str(exc),), **values)
    except _InvalidInput as exc:
        return M7Result(status="INVALID_INPUT", error_code=exc.code,
                        warnings=(str(exc),), **values)
    except (ArithmeticError, OverflowError, ValueError, TypeError) as exc:
        return M7Result(status="NUMERICAL_FAILURE",
                        error_code="NUMERICAL_FAILURE",
                        warnings=(str(exc),), **values)
