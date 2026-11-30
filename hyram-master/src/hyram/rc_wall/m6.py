"""M6 nonlinear SDOF response using Newmark average acceleration."""

from bisect import bisect_right
from dataclasses import asdict, dataclass, field, replace
import math
from typing import Callable, Protocol, runtime_checkable

from .m5 import M5_RESULT_VERSION, cantilever_phi, cantilever_phi_dd
from .sources import source_records


M6_MODEL_VERSION = "M6 nonlinear SDOF Newmark average-acceleration 2.0"
NEWMARK_BETA = 0.25
NEWMARK_GAMMA = 0.5


@runtime_checkable
class SectionStateProvider(Protocol):
    model_version: str

    def evaluate_section_state(self, *, curvature_1_per_m: float,
                               N_target_N: float = 0.0): ...


@runtime_checkable
class MassDistribution(Protocol):
    analysis_width_m: float
    width_mode: str
    model_version: str

    def mass_per_height_kg_per_m(self, z_m: float) -> float: ...


@dataclass(frozen=True)
class CallableMassDistribution:
    """Attach required width metadata to an externally supplied m(z)."""

    function: Callable[[float], float]
    analysis_width_m: float
    width_mode: str
    model_version: str

    def mass_per_height_kg_per_m(self, z_m):
        return self.function(z_m)


class _InvalidInput(Exception):
    def __init__(self, message, code="INVALID_INPUT"):
        super().__init__(message)
        self.code = code


class _ConfigRequired(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


class _NonConvergence(Exception):
    pass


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


def _positive(value, name):
    number = _finite(value, name)
    if number <= 0.0:
        raise _InvalidInput(f"{name} must be positive")
    return number


def _nonnegative(value, name):
    number = _finite(value, name)
    if number < 0.0:
        raise _InvalidInput(f"{name} must be nonnegative")
    return number


def _positive_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _InvalidInput(f"{name} must be a positive integer")
    return value


def _nonnegative_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _InvalidInput(f"{name} must be a nonnegative integer")
    return value


def _sequence(values, name, *, nonnegative=False):
    if isinstance(values, (str, bytes)):
        raise _InvalidInput(f"{name} must be a numerical sequence")
    try:
        raw = tuple(values)
        if any(isinstance(value, bool) for value in raw):
            raise _InvalidInput(f"{name} must be a numerical sequence")
        result = tuple(float(value) for value in raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _InvalidInput(f"{name} must be a numerical sequence") from exc
    if len(result) < 2 or not all(math.isfinite(value) for value in result):
        raise _InvalidInput(f"{name} must contain at least two finite values")
    if nonnegative and any(value < 0.0 for value in result):
        raise _InvalidInput(f"{name} must be nonnegative")
    return result


@dataclass(frozen=True)
class M6SolverConfig:
    time_step_s: float
    abs_tolerance_N: float
    rel_tolerance: float
    max_newton_iterations: int
    maximum_retry_count: int
    minimum_time_step_s: float
    retry_reduction_factor: float
    integration_segments: int
    tangent_displacement_m: float
    config_version: str
    free_response_max_periods: float = 2.0
    free_response_velocity_tolerance_m_s: float = 0.0
    defer_material_history: bool = False


@dataclass(frozen=True)
class M6Result:
    status: str
    time_s: tuple[float, ...] = field(default_factory=tuple)
    generalized_force_N: tuple[float, ...] = field(default_factory=tuple)
    displacement_m: tuple[float, ...] = field(default_factory=tuple)
    velocity_m_s: tuple[float, ...] = field(default_factory=tuple)
    acceleration_m_s2: tuple[float, ...] = field(default_factory=tuple)
    resistance_N: tuple[float, ...] = field(default_factory=tuple)
    u_max_m: float | None = None
    equivalent_mass_kg: float | None = None
    initial_stiffness_N_per_m: float | None = None
    omega_n_rad_s: float | None = None
    natural_period_s: float | None = None
    damping_coefficient_N_s_per_m: float | None = None
    damping_ratio: float | None = None
    time_step_s: float | None = None
    newmark_beta: float = NEWMARK_BETA
    newmark_gamma: float = NEWMARK_GAMMA
    maximum_newton_iterations_used: int = 0
    retry_count: int = 0
    maximum_equilibrium_residual_N: float | None = None
    equilibrium_residual_N: tuple[float, ...] = field(default_factory=tuple)
    newton_residual_history_N: tuple[tuple[float, ...], ...] = field(
        default_factory=tuple)
    analysis_width_m: float | None = None
    wall_height_m: float | None = None
    width_mode: str | None = None
    section_z_m: tuple[float, ...] = field(default_factory=tuple)
    section_curvature_1_per_m: tuple[tuple[float, ...], ...] = field(
        default_factory=tuple)
    section_moment_Nm: tuple[tuple[float, ...], ...] = field(
        default_factory=tuple)
    material_strain: tuple = field(default_factory=tuple)
    material_stress_pa: tuple = field(default_factory=tuple)
    material_strain_rate_s_inv: tuple = field(default_factory=tuple)
    material_cracked: tuple = field(default_factory=tuple)
    material_yielded: tuple = field(default_factory=tuple)
    material_ruptured: tuple = field(default_factory=tuple)
    material_fiber_ids: tuple[str, ...] = field(default_factory=tuple)
    material_types: tuple[str, ...] = field(default_factory=tuple)
    material_fiber_y_m: tuple[float, ...] = field(default_factory=tuple)
    material_fiber_area_m2: tuple[float, ...] = field(default_factory=tuple)
    material_state_axes: tuple[str, ...] = field(default_factory=tuple)
    material_assessment_summary: object | None = None
    material_state_provider_version: str | None = None
    mass_distribution_version: str | None = None
    mass_analysis_width_m: float | None = None
    mass_width_mode: str | None = None
    can_run_m7: bool = False
    pressure_end_time_s: float | None = None
    free_response_end_time_s: float | None = None
    post_pulse_peak_captured: bool = False
    post_pulse_peak_time_s: float | None = None
    source_records: tuple = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = M6_MODEL_VERSION
    config_version: str | None = None

    def to_dict(self):
        return {**asdict(self), **self.response_extrema()}

    def __setstate__(self, state):
        """Load pre-summary M6 checkpoints without invalidating their physics."""
        for name, value in state.items():
            object.__setattr__(self, name, value)
        if "material_assessment_summary" not in state:
            object.__setattr__(self, "material_assessment_summary", None)

    def response_extrema(self):
        """Reporting only; includes the complete free-response history."""
        from .reporting import response_extrema
        return response_extrema(self)


def _gauss_integral(function, height, segments):
    node = math.sqrt(3.0 / 5.0)
    nodes = (-node, 0.0, node)
    weights = (5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0)
    dz = height / segments
    total = 0.0
    for segment in range(segments):
        midpoint = (segment + 0.5) * dz
        half = dz / 2.0
        for local_node, weight in zip(nodes, weights):
            z = midpoint + half * local_node
            value = _finite(function(z), "integrand")
            total += weight * value * half
    return total


def _mass_contract(mass_distribution):
    if mass_distribution is None:
        raise _ConfigRequired(
            "mass distribution is required",
            "MASS_DISTRIBUTION_NOT_CONFIGURED")
    method = getattr(mass_distribution, "mass_per_height_kg_per_m", None)
    width = getattr(mass_distribution, "analysis_width_m", None)
    mode = getattr(mass_distribution, "width_mode", None)
    version = getattr(mass_distribution, "model_version", None)
    if (not callable(method) or width is None or mode is None
            or not isinstance(version, str) or not version.strip()):
        raise _ConfigRequired(
            "mass distribution requires callable, width, mode, and version",
            "MASS_WIDTH_METADATA_NOT_CONFIGURED")
    width = _positive(width, "mass analysis_width_m")
    if mode not in ("UNIT_STRIP", "FULL_WIDTH"):
        raise _InvalidInput(
            "mass width_mode must be UNIT_STRIP or FULL_WIDTH",
            "WIDTH_CONVENTION_MISMATCH")
    if mode == "UNIT_STRIP" and not math.isclose(
            width, 1.0, rel_tol=0.0, abs_tol=1.0e-12):
        raise _InvalidInput(
            "UNIT_STRIP mass distribution requires width 1.0 m",
            "WIDTH_CONVENTION_MISMATCH")
    return method, width, mode, version


def _section_state_contract(section_state_provider):
    if section_state_provider is None:
        raise _ConfigRequired(
            "SectionStateProvider is required for material histories",
            "MATERIAL_STATE_PROVIDER_NOT_CONFIGURED")
    method = getattr(section_state_provider, "evaluate_section_state", None)
    version = getattr(section_state_provider, "model_version", None)
    if not callable(method) or not isinstance(
            version, str) or not version.strip():
        raise _ConfigRequired(
            "SectionStateProvider requires callable and model_version",
            "MATERIAL_STATE_PROVIDER_NOT_CONFIGURED")
    return version


def equivalent_mass_kg(mass_distribution, wall_height_m,
                       integration_segments):
    """Numerically evaluate integral m(z)*phi(z)^2 dz."""
    height = _positive(wall_height_m, "wall_height_m")
    segments = _positive_integer(integration_segments,
                                 "integration_segments")
    method, _, _, _ = _mass_contract(mass_distribution)

    def integrand(z):
        mass = _nonnegative(method(z), "mass_per_height(z)")
        return mass * cantilever_phi(z, height) ** 2

    mass = _gauss_integral(integrand, height, segments)
    if not math.isfinite(mass) or mass <= 0.0:
        raise _InvalidInput("equivalent mass must be finite and positive",
                            "INVALID_EQUIVALENT_MASS")
    return mass


def generalized_force_N(wall_pressure_pa, wall_height_m, analysis_width_m,
                        integration_segments):
    """Numerically evaluate B*integral p_wall(t)*phi(z) dz."""
    pressure = _nonnegative(wall_pressure_pa, "wall_pressure_pa")
    height = _positive(wall_height_m, "wall_height_m")
    width = _positive(analysis_width_m, "analysis_width_m")
    segments = _positive_integer(integration_segments,
                                 "integration_segments")
    force = width * _gauss_integral(
        lambda z: pressure * cantilever_phi(z, height), height, segments)
    return _finite(force, "generalized_force_N")


def _resistance(backbone, displacement, height, segments):
    if not callable(getattr(backbone, "generalized_resistance_N", None)):
        raise _InvalidInput(
            "resistance_backbone must provide generalized_resistance_N")
    try:
        value = backbone.generalized_resistance_N(
            displacement_m=displacement, height_m=height,
            integration_segments=segments)
    except (ArithmeticError, OverflowError, ValueError) as exc:
        raise _InvalidInput(f"M5 resistance evaluation failed: {exc}",
                            "RESISTANCE_EVALUATION_FAILED") from exc
    return _finite(value, "R(u)")


def _tangent(backbone, displacement, height, segments, difference):
    analytical = getattr(backbone, "generalized_tangent_N_per_m", None)
    if callable(analytical):
        try:
            return _finite(analytical(
                displacement_m=displacement, height_m=height,
                integration_segments=segments), "dR/du")
        except (ArithmeticError, OverflowError, ValueError):
            # Preserve compatibility with older backbones by using the
            # converged finite-difference fallback below.
            pass
    try:
        plus = _resistance(
            backbone, displacement + difference, height, segments)
        minus = _resistance(
            backbone, displacement - difference, height, segments)
        tangent = (plus - minus) / (2.0 * difference)
    except _InvalidInput:
        base = _resistance(backbone, displacement, height, segments)
        try:
            plus = _resistance(
                backbone, displacement + difference, height, segments)
            tangent = (plus - base) / difference
        except _InvalidInput:
            minus = _resistance(
                backbone, displacement - difference, height, segments)
            tangent = (base - minus) / difference
    return _finite(tangent, "dR/du")


def _interpolate(time, values, target):
    if target <= time[0]:
        return values[0]
    if target >= time[-1]:
        return values[-1]
    index = bisect_right(time, target)
    t0, t1 = time[index - 1], time[index]
    ratio = (target - t0) / (t1 - t0)
    return values[index - 1] + ratio * (values[index] - values[index - 1])


def _validate_config(config):
    if not isinstance(config, M6SolverConfig):
        raise _InvalidInput("config must be an M6SolverConfig")
    dt = _positive(config.time_step_s, "time_step_s")
    abs_tolerance = _positive(config.abs_tolerance_N, "abs_tolerance_N")
    rel_tolerance = _nonnegative(config.rel_tolerance, "rel_tolerance")
    max_iterations = _positive_integer(
        config.max_newton_iterations, "max_newton_iterations")
    retry_count = _nonnegative_integer(
        config.maximum_retry_count, "maximum_retry_count")
    minimum_dt = _positive(config.minimum_time_step_s,
                           "minimum_time_step_s")
    reduction = _positive(config.retry_reduction_factor,
                          "retry_reduction_factor")
    if reduction >= 1.0:
        raise _InvalidInput("retry_reduction_factor must be less than 1")
    segments = _positive_integer(config.integration_segments,
                                 "integration_segments")
    difference = _positive(config.tangent_displacement_m,
                           "tangent_displacement_m")
    if minimum_dt > dt:
        raise _InvalidInput("minimum_time_step_s cannot exceed time_step_s")
    tail_periods = _positive(
        config.free_response_max_periods, "free_response_max_periods")
    velocity_tolerance = _nonnegative(
        config.free_response_velocity_tolerance_m_s,
        "free_response_velocity_tolerance_m_s")
    return (dt, abs_tolerance, rel_tolerance, max_iterations, retry_count,
            minimum_dt, reduction, segments, difference, tail_periods,
            velocity_tolerance)


def _advance(*, time_next, step, force_next, state, mass, damping, backbone,
             height, segments, tangent_difference, abs_tolerance,
             rel_tolerance, max_iterations):
    u_n, v_n, a_n = state
    u_pred = u_n + step * v_n + (0.5 - NEWMARK_BETA) * step**2 * a_n
    v_pred = v_n + (1.0 - NEWMARK_GAMMA) * step * a_n
    displacement_gain = NEWMARK_BETA * step**2
    velocity_gain = NEWMARK_GAMMA * step
    # Solve for acceleration directly: recovering it from u - u_pred loses
    # force balance when a short step makes that difference nearly one ulp.
    trial_acceleration = 0.0
    last_residual = math.inf
    last_resistance = math.nan
    residual_history = []

    def trial_state(acceleration):
        displacement = u_pred + displacement_gain * acceleration
        velocity = v_pred + velocity_gain * acceleration
        try:
            resistance = _resistance(backbone, displacement, height, segments)
        except _InvalidInput as exc:
            raise _InvalidInput(
                f"{exc}; trial time={time_next:.12g} s, "
                f"trial u={displacement:.12g} m, "
                f"base curvature={4*displacement/height**2:.12g} 1/m; "
                "this trial is not a converged response or a collapse verdict",
                exc.code) from exc
        residual = force_next - (
            mass * acceleration + damping * velocity + resistance)
        return displacement, velocity, resistance, residual

    for iteration in range(1, max_iterations + 1):
        trial, velocity, resistance, residual = trial_state(
            trial_acceleration)
        last_residual = residual
        last_resistance = resistance
        residual_history.append(abs(residual))
        threshold = abs_tolerance + rel_tolerance * max(
            abs(force_next), abs(resistance))
        if abs(residual) <= threshold:
            return (trial, velocity, trial_acceleration, resistance,
                    iteration, abs(residual), tuple(residual_history))
        tangent = _tangent(
            backbone, trial, height, segments, tangent_difference)
        effective = mass + velocity_gain * damping + displacement_gain * tangent
        if not math.isfinite(effective) or effective == 0.0:
            raise _NonConvergence("nonfinite or zero effective tangent")
        trial_acceleration += residual / effective
        _finite(trial_acceleration, "Newton trial acceleration")

    trial, velocity, resistance, residual = trial_state(trial_acceleration)
    residual_history.append(abs(residual))
    threshold = abs_tolerance + rel_tolerance * max(
        abs(force_next), abs(resistance))
    if abs(residual) <= threshold:
        return (trial, velocity, trial_acceleration, resistance,
                max_iterations, abs(residual), tuple(residual_history))
    raise _NonConvergence(
        f"Newton residual {residual} exceeds {threshold}; "
        f"previous residual={last_residual}, resistance={last_resistance}")


def _field(value, name, default=None):
    if isinstance(value, dict):
        return value.get(name, default)
    return getattr(value, name, default)


def _section_histories(backbone, section_state_provider, displacements,
                       height, segments, N_target_N, defer=False):
    if defer:
        # Empty means explicitly deferred, never a fabricated zero history.
        return ((),)*13 + (getattr(section_state_provider, "model_version", None),)
    if not callable(getattr(backbone, "moment_Nm", None)):
        raise _InvalidInput("M5 backbone must provide moment_Nm")
    evaluator = getattr(
        section_state_provider, "evaluate_section_state", None)
    provider_version = getattr(section_state_provider, "model_version", None)
    if not callable(evaluator) or not isinstance(
            provider_version, str) or not provider_version.strip():
        raise _ConfigRequired(
            "SectionStateProvider is required for material histories",
            "MATERIAL_STATE_PROVIDER_NOT_CONFIGURED")
    # Exact-query reuse is restricted to the built-in stateless baseline.
    # Never round curvatures or cache an external/stateful material provider.
    from functools import lru_cache
    from .m5 import SectionStateProvider as BuiltinSectionStateProvider
    from .m4 import MaterialModel, StrainRateIndependentDIFProvider
    from .ufc_fixed_dif import UFCFarBendingDIF
    from .autoconfig import ZeroFiberStrainRateProvider
    if (type(section_state_provider) is BuiltinSectionStateProvider
            and type(section_state_provider.material_model) is MaterialModel
            and type(section_state_provider.material_model.dif_provider)
                in (StrainRateIndependentDIFProvider, UFCFarBendingDIF)
            and type(section_state_provider.strain_rate_provider)
                is ZeroFiberStrainRateProvider):
        evaluator = lru_cache(maxsize=128)(evaluator)
    z_values = tuple(height * index / segments
                     for index in range(segments + 1))
    curvature_history = []
    moment_history = []
    strain_history = []
    stress_history = []
    rate_history = []
    cracked_history = []
    yielded_history = []
    ruptured_history = []
    fiber_ids = None
    material_types = None
    fiber_y = None
    fiber_area = None
    for displacement in displacements:
        curvatures = tuple(
            displacement * cantilever_phi_dd(z, height) for z in z_values)
        try:
            moments = tuple(backbone.moment_Nm(value)
                            for value in curvatures)
        except (ArithmeticError, OverflowError, ValueError) as exc:
            raise _InvalidInput(f"M5 M-kappa query failed: {exc}",
                                "RESISTANCE_EVALUATION_FAILED") from exc
        if not all(math.isfinite(value) for value in moments):
            raise _InvalidInput("M(z,t) contains NaN or Inf")
        strains_at_time = []
        stresses_at_time = []
        rates_at_time = []
        cracked_at_time = []
        yielded_at_time = []
        ruptured_at_time = []
        for curvature in curvatures:
            try:
                point = evaluator(
                    curvature_1_per_m=curvature,
                    N_target_N=N_target_N)
            except Exception as exc:
                raise _InvalidInput(
                    f"section-state evaluation failed: {exc}",
                    "MATERIAL_STATE_EVALUATION_FAILED") from exc
            states = _field(point, "fiber_states")
            if not states:
                raise _InvalidInput(
                    "section-state provider returned no fiber states",
                    "MATERIAL_STATE_EVALUATION_FAILED")
            ids = tuple(_field(state, "fiber_id") for state in states)
            types = tuple(_field(state, "material_type") for state in states)
            y_values = tuple(_finite(_field(state, "y_m"), "fiber y_m")
                             for state in states)
            areas = tuple(_positive(_field(state, "area_m2"),
                                    "fiber area_m2") for state in states)
            if (any(not isinstance(value, str) or not value.strip()
                    for value in ids + types)):
                raise _InvalidInput(
                    "fiber id and material type metadata are required",
                    "MATERIAL_STATE_EVALUATION_FAILED")
            if fiber_ids is None:
                fiber_ids = ids
                material_types = types
                fiber_y = y_values
                fiber_area = areas
            elif ((ids, types, y_values, areas)
                  != (fiber_ids, material_types, fiber_y, fiber_area)):
                raise _InvalidInput(
                    "fiber metadata changed within material history",
                    "MATERIAL_STATE_EVALUATION_FAILED")
            strains = tuple(_finite(_field(state, "strain"), "fiber strain")
                            for state in states)
            stresses = tuple(_finite(_field(state, "stress_pa"),
                                     "fiber stress_pa") for state in states)
            rates = tuple(
                (None if _field(state, "strain_rate_s_inv") is None
                 else _finite(_field(state, "strain_rate_s_inv"),
                              "fiber strain_rate_s_inv"))
                for state in states)
            strains_at_time.append(strains)
            stresses_at_time.append(stresses)
            rates_at_time.append(rates)
            cracked_at_time.append(tuple(
                bool(_field(state, "cracked", False)) for state in states))
            yielded_at_time.append(tuple(
                bool(_field(state, "yielded", False)) for state in states))
            ruptured_at_time.append(tuple(
                bool(_field(state, "ruptured", False)) for state in states))
        curvature_history.append(curvatures)
        moment_history.append(moments)
        strain_history.append(tuple(strains_at_time))
        stress_history.append(tuple(stresses_at_time))
        rate_history.append(tuple(rates_at_time))
        cracked_history.append(tuple(cracked_at_time))
        yielded_history.append(tuple(yielded_at_time))
        ruptured_history.append(tuple(ruptured_at_time))
    return (
        z_values, tuple(curvature_history), tuple(moment_history),
        tuple(strain_history), tuple(stress_history), tuple(rate_history),
        tuple(cracked_history), tuple(yielded_history),
        tuple(ruptured_history), fiber_ids or (), material_types or (),
        fiber_y or (), fiber_area or (), provider_version,
    )


def evaluate_m6(*, time_s, wall_pressure_pa, resistance_backbone,
                wall_height_m, analysis_width_m, width_mode,
                damping_ratio, t_r_s, config, mass_distribution=None,
                section_state_provider=None, N_target_N=0.0,
                initial_displacement_m=0.0, initial_velocity_m_s=0.0,
                mass_per_height=None):
    """Solve m_e*u_ddot+c_e*u_dot+R(u)=F_e(t)."""
    audit = {"config_version": getattr(config, "config_version", None)}
    total_retries = 0
    max_iterations_used = 0
    try:
        time = _sequence(time_s, "time_s")
        pressure = _sequence(
            wall_pressure_pa, "wall_pressure_pa", nonnegative=True)
        if len(time) != len(pressure):
            raise _InvalidInput(
                "time_s and wall_pressure_pa lengths must match")
        if time[0] != 0.0 or any(b <= a for a, b in zip(time, time[1:])):
            raise _InvalidInput(
                "time_s must start at zero and be strictly increasing")
        height = _positive(wall_height_m, "wall_height_m")
        width = _positive(analysis_width_m, "analysis_width_m")
        if width_mode not in ("UNIT_STRIP", "FULL_WIDTH"):
            raise _InvalidInput("width_mode must be UNIT_STRIP or FULL_WIDTH")
        if width_mode == "UNIT_STRIP" and not math.isclose(
                width, 1.0, rel_tol=0.0, abs_tol=1.0e-12):
            raise _InvalidInput("UNIT_STRIP requires analysis_width_m=1.0",
                                "WIDTH_CONVENTION_MISMATCH")
        provider_version = _section_state_contract(section_state_provider)
        rate_dependent = bool(
            getattr(section_state_provider, "rate_dependent", False)
            or getattr(resistance_backbone, "rate_dependent", False))
        if rate_dependent:
            raise _ConfigRequired(
                "precomputed M-kappa resistance cannot represent actual "
                "time-varying fiber strain-rate coupling",
                "RATE_COUPLING_NOT_AVAILABLE")
        if mass_distribution is None and mass_per_height is not None:
            raise _ConfigRequired(
                "legacy mass callable has no width metadata",
                "MASS_WIDTH_METADATA_NOT_CONFIGURED")
        mass_method, mass_width, mass_mode, mass_version = _mass_contract(
            mass_distribution)
        del mass_method
        if (not math.isclose(width, mass_width, rel_tol=1.0e-12,
                             abs_tol=1.0e-12)
                or width_mode != mass_mode):
            raise _InvalidInput(
                "load, section, and mass width conventions must match",
                "WIDTH_CONVENTION_MISMATCH")
        if damping_ratio is None:
            raise _ConfigRequired("damping_ratio is required",
                                  "DAMPING_RATIO_NOT_CONFIGURED")
        if t_r_s is None:
            raise _ConfigRequired("t_r_s is required",
                                  "RISE_TIME_NOT_CONFIGURED")
        if config is None:
            raise _ConfigRequired("M6 solver config is required",
                                  "SOLVER_CONFIG_NOT_CONFIGURED")
        zeta = _nonnegative(damping_ratio, "damping_ratio")
        rise_time = _positive(t_r_s, "t_r_s")
        u0 = _finite(initial_displacement_m, "initial_displacement_m")
        v0 = _finite(initial_velocity_m_s, "initial_velocity_m_s")
        N_target = _finite(N_target_N, "N_target_N")
        (dt, abs_tolerance, rel_tolerance, max_iterations, max_retries,
         minimum_dt, reduction, segments, tangent_difference, tail_periods,
         velocity_tolerance) = (
            _validate_config(config))

        mass = equivalent_mass_kg(mass_distribution, height, segments)
        k0 = _tangent(
            resistance_backbone, 0.0, height, segments,
            tangent_difference)
        if k0 <= 0.0:
            raise _InvalidInput("initial stiffness must be positive",
                                "INVALID_INITIAL_STIFFNESS")
        omega = math.sqrt(k0 / mass)
        period = 2.0 * math.pi / omega
        damping = 2.0 * zeta * mass * omega
        for value, name in ((omega, "omega_n"), (period, "T_n"),
                            (damping, "c_e")):
            _finite(value, name)
        dt_limit = min(rise_time / 20.0, period / 100.0)
        if dt > dt_limit and not math.isclose(
                dt, dt_limit, rel_tol=1.0e-12, abs_tol=0.0):
            raise _InvalidInput(
                f"time_step_s={dt} exceeds limit={dt_limit}",
                "TIME_STEP_TOO_LARGE")

        def force_at(target):
            if target > time[-1]:
                return 0.0
            p = _interpolate(time, pressure, target)
            return generalized_force_N(p, height, width, segments)

        force0 = force_at(0.0)
        resistance0 = _resistance(
            resistance_backbone, u0, height, segments)
        acceleration0 = (force0 - damping * v0 - resistance0) / mass
        _finite(acceleration0, "initial acceleration")
        output_time = [0.0]
        forces = [force0]
        displacements = [u0]
        velocities = [v0]
        accelerations = [acceleration0]
        resistances = [resistance0]
        residuals = [abs(force0 - (
            mass * acceleration0 + damping * v0 + resistance0))]
        newton_histories = [(residuals[0],)]
        current = 0.0
        pressure_end = time[-1]
        integration_end = pressure_end + tail_periods * period
        post_pulse_peak_captured = False
        post_pulse_peak_time = None

        # Retain the complete configured free-response window, not just its
        # first extremum.  A finite window is not an infinite-time guarantee.
        while current < integration_end:
            # Repeated floating-point additions can stop a nominally aligned
            # structural grid a few ulps short of the pressure endpoint.
            # Snap that roundoff remainder instead of sending an effectively
            # zero-length step to Newmark/Newton (which cannot resolve its
            # displacement increment at double precision).
            if (current < pressure_end and pressure_end - current <= max(
                    128.0 * math.ulp(pressure_end), 1.0e-10 * dt)):
                current = pressure_end
                output_time[-1] = pressure_end
            remaining = integration_end - current
            if current < pressure_end < current + dt:
                nominal_end = pressure_end
            else:
                # Finish on a full structural step at/after the requested
                # tail horizon; avoid an arbitrarily tiny final remainder.
                nominal_end = current + dt
            pending = [(current, nominal_end,
                        (displacements[-1], velocities[-1],
                         accelerations[-1]), 0)]
            while pending:
                start, end, state, retries = pending.pop(0)
                step = end - start
                force_next = force_at(end)
                try:
                    (u, v, a, resistance, iterations, residual,
                     residual_history) = _advance(
                        time_next=end, step=step, force_next=force_next,
                        state=state, mass=mass, damping=damping,
                        backbone=resistance_backbone, height=height,
                        segments=segments,
                        tangent_difference=tangent_difference,
                        abs_tolerance=abs_tolerance,
                        rel_tolerance=rel_tolerance,
                        max_iterations=max_iterations)
                except _NonConvergence:
                    max_iterations_used = max(
                        max_iterations_used, max_iterations)
                    reduced = step * reduction
                    if (retries >= max_retries
                            or reduced < minimum_dt):
                        raise
                    parts = []
                    part_start = start
                    while part_start < end:
                        part_end = min(part_start + reduced, end)
                        parts.append((part_start, part_end, None,
                                      retries + 1))
                        part_start = part_end
                    parts[0] = (parts[0][0], parts[0][1], state,
                                parts[0][3])
                    pending[0:0] = parts
                    total_retries += 1
                    continue
                output_time.append(end)
                forces.append(force_next)
                displacements.append(u)
                velocities.append(v)
                accelerations.append(a)
                resistances.append(resistance)
                residuals.append(residual)
                newton_histories.append(residual_history)
                max_iterations_used = max(max_iterations_used, iterations)
                if pending and pending[0][2] is None:
                    next_item = pending[0]
                    pending[0] = (next_item[0], next_item[1],
                                  (u, v, a), next_item[3])
            current = nominal_end
            if current > pressure_end and len(velocities) >= 2:
                previous_velocity = velocities[-2]
                current_velocity = velocities[-1]
                crossed = (
                    abs(current_velocity) <= velocity_tolerance
                    or (previous_velocity != 0.0
                        and previous_velocity * current_velocity <= 0.0))
                local_extremum = False
                if len(displacements) >= 3:
                    a_abs, b_abs, c_abs = map(
                        abs, displacements[-3:])
                    local_extremum = b_abs >= a_abs and b_abs >= c_abs
                if (crossed or local_extremum) and not post_pulse_peak_captured:
                    post_pulse_peak_captured = True
                    post_pulse_peak_time = (
                        output_time[-2] if local_extremum else output_time[-1])

        # A response still attaining its largest magnitude at the right edge
        # is truncated, even if an earlier local extremum was detected.
        if abs(displacements[-1]) > max(map(abs, displacements[:-1])):
            post_pulse_peak_captured = False
        for series_name, series in (
                ("F_e", forces), ("u", displacements),
                ("v", velocities), ("a", accelerations),
                ("R", resistances)):
            if not all(math.isfinite(value) for value in series):
                raise _InvalidInput(f"{series_name} contains NaN or Inf")
        (z_values, curvature_history, moment_history, material_strain,
         material_stress, material_rate, material_cracked,
         material_yielded, material_ruptured, fiber_ids, material_types,
         fiber_y, fiber_area, _) = _section_histories(
            resistance_backbone, section_state_provider, displacements,
            height, segments, N_target, defer=config.defer_material_history)
        warnings = [
            "Load-grid differences use linear time interpolation without "
            "pressure peak or impulse correction",
        ]
        if not post_pulse_peak_captured:
            warnings.append("FREE_RESPONSE_PEAK_NOT_CAPTURED")
        return M6Result(
            status="OK", time_s=tuple(output_time),
            generalized_force_N=tuple(forces),
            displacement_m=tuple(displacements),
            velocity_m_s=tuple(velocities),
            acceleration_m_s2=tuple(accelerations),
            resistance_N=tuple(resistances),
            u_max_m=max(abs(value) for value in displacements),
            equivalent_mass_kg=mass, initial_stiffness_N_per_m=k0,
            omega_n_rad_s=omega, natural_period_s=period,
            damping_coefficient_N_s_per_m=damping, damping_ratio=zeta,
            time_step_s=dt,
            maximum_newton_iterations_used=max_iterations_used,
            retry_count=total_retries,
            maximum_equilibrium_residual_N=max(residuals),
            equilibrium_residual_N=tuple(residuals),
            newton_residual_history_N=tuple(newton_histories),
            analysis_width_m=width, wall_height_m=height,
            width_mode=width_mode, section_z_m=z_values,
            section_curvature_1_per_m=curvature_history,
            section_moment_Nm=moment_history,
            material_strain=material_strain,
            material_stress_pa=material_stress,
            material_strain_rate_s_inv=material_rate,
            material_cracked=material_cracked,
            material_yielded=material_yielded,
            material_ruptured=material_ruptured,
            material_fiber_ids=fiber_ids, material_types=material_types,
            material_fiber_y_m=fiber_y,
            material_fiber_area_m2=fiber_area,
            material_state_axes=("time", "section_z", "fiber"),
            material_state_provider_version=provider_version,
            mass_distribution_version=mass_version,
            mass_analysis_width_m=mass_width,
            mass_width_mode=mass_mode, can_run_m7=(post_pulse_peak_captured
                                                 and not config.defer_material_history),
            pressure_end_time_s=pressure_end,
            free_response_end_time_s=output_time[-1],
            post_pulse_peak_captured=post_pulse_peak_captured,
            post_pulse_peak_time_s=post_pulse_peak_time,
            source_records=source_records(
                "NEWMARK_AVERAGE_ACCELERATION", "CANTILEVER_SHAPE",
                "M6_TIME_STEP_CONVERGENCE"),
            warnings=tuple(warnings),
            **audit)
    except _NonConvergence as exc:
        return M6Result(
            status="NON_CONVERGENCE", error_code="NON_CONVERGENCE",
            warnings=(str(exc),), retry_count=total_retries,
            maximum_newton_iterations_used=max_iterations_used, **audit)
    except _ConfigRequired as exc:
        return M6Result(
            status="CONFIG_REQUIRED", error_code=exc.code,
            warnings=(str(exc),), **audit)
    except _InvalidInput as exc:
        return M6Result(
            status="INVALID_INPUT", error_code=exc.code,
            warnings=(str(exc),), **audit)
    except (ArithmeticError, OverflowError, ValueError) as exc:
        return M6Result(
            status="NUMERICAL_FAILURE", error_code="NUMERICAL_FAILURE",
            warnings=(str(exc),), **audit)


def populate_material_histories(result, *, resistance_backbone,
                                section_state_provider, integration_segments,
                                N_target_N=0.0, workers=1, storage_directory=None,
                                progress=None, compact_storage=False,
                                storage_mode="summary"):
    """Evaluate M5/M4 states once after numerical response convergence.

    ``summary`` is the production default and retains the exact sufficient
    statistics used by the current M7 assessment.  ``full`` is an explicit
    research/diagnostic opt-in that preserves the legacy full fiber histories.
    """
    if result.status != "OK":
        return result
    try:
        workers = _positive_integer(workers, "material_history_workers")
        if storage_mode not in ("summary", "full"):
            raise _InvalidInput(
                "material storage_mode must be 'summary' or 'full'")
        if storage_mode == "summary":
            from .material_summary import build_material_assessment_summary
            curvature, moment, summary = build_material_assessment_summary(
                result, resistance_backbone, section_state_provider,
                integration_segments, N_target_N, workers,
                directory=storage_directory, progress=progress)
            return replace(
                result,
                section_z_m=summary.section_z_m,
                section_curvature_1_per_m=curvature,
                section_moment_Nm=moment,
                material_strain=(), material_stress_pa=(),
                material_strain_rate_s_inv=(), material_cracked=(),
                material_yielded=(), material_ruptured=(),
                material_fiber_ids=summary.fiber_ids,
                material_types=summary.material_types,
                material_fiber_y_m=summary.fiber_y_m,
                material_fiber_area_m2=summary.fiber_area_m2,
                material_state_axes=("time", "section_z", "fiber"),
                material_assessment_summary=summary,
                material_state_provider_version=summary.provider_version,
                can_run_m7=result.post_pulse_peak_captured)
        if storage_directory is not None:
            from .history_storage import store_material_histories
            data = store_material_histories(result, resistance_backbone,
                section_state_provider, integration_segments, N_target_N,
                workers, storage_directory, progress=progress, compact=compact_storage)
        elif workers == 1:
            data = _section_histories(resistance_backbone, section_state_provider,
                result.displacement_m, result.wall_height_m, integration_segments, N_target_N)
        else:
            # Process independent section queries, preserving exact time order.
            # No numerical decimation, stress interpolation, or new material law.
            from concurrent.futures import ProcessPoolExecutor
            from itertools import repeat
            chunk_size = max(1, math.ceil(len(result.displacement_m) / workers))
            chunks = [result.displacement_m[i:i+chunk_size]
                      for i in range(0, len(result.displacement_m), chunk_size)]
            with ProcessPoolExecutor(max_workers=workers) as pool:
                parts = list(pool.map(_section_histories,
                    repeat(resistance_backbone), repeat(section_state_provider), chunks,
                    repeat(result.wall_height_m), repeat(integration_segments), repeat(N_target_N)))
            data = list(parts[0])
            for part in parts[1:]:
                if any(part[i] != data[i] for i in (0, 9, 10, 11, 12, 13)):
                    raise _InvalidInput("parallel material history metadata mismatch")
            for index in range(1, 9):
                data[index] = tuple(row for part in parts for row in part[index])
        names = ("section_z_m", "section_curvature_1_per_m", "section_moment_Nm",
                 "material_strain", "material_stress_pa", "material_strain_rate_s_inv",
                 "material_cracked", "material_yielded", "material_ruptured",
                 "material_fiber_ids", "material_types", "material_fiber_y_m",
                 "material_fiber_area_m2", "material_state_provider_version")
        return replace(result, **dict(zip(names, data)),
                       material_assessment_summary=None,
                       can_run_m7=result.post_pulse_peak_captured)
    except (_InvalidInput, _ConfigRequired) as exc:
        return replace(result, status="CONFIG_REQUIRED", can_run_m7=False,
                       error_code=exc.code, warnings=result.warnings+(str(exc),))


def evaluate_from_m3_m5(*, m3_result, m5_result,
                        damping_ratio, t_r_s, config,
                        mass_distribution=None,
                        section_state_provider=None,
                        initial_displacement_m=0.0,
                        initial_velocity_m_s=0.0,
                        mass_per_height=None):
    """Connect only the documented M3 pressure and M5 M-kappa contracts."""
    get3 = (m3_result.get if isinstance(m3_result, dict)
            else lambda key, default=None: getattr(m3_result, key, default))
    get5 = (m5_result.get if isinstance(m5_result, dict)
            else lambda key, default=None: getattr(m5_result, key, default))
    if get3("status") != "OK":
        return M6Result(status="INVALID_INPUT", error_code="M3_NOT_READY",
                        warnings=("M3 status must be OK",))
    if get5("status") != "OK":
        return M6Result(status="INVALID_INPUT", error_code="M5_NOT_READY",
                        warnings=("M5 status must be OK",))
    if get5("result_version") != M5_RESULT_VERSION:
        return M6Result(
            status="INVALID_INPUT", error_code="M5_RESULT_CONTRACT_MISMATCH",
            warnings=("M5 result contract is absent or obsolete",))
    if get5("ultimate_status") != "ESTABLISHED":
        return M6Result(
            status="INVALID_INPUT",
            error_code="M5_PHYSICAL_LIMIT_NOT_ESTABLISHED",
            warnings=("M5 physical ultimate is not established in both directions",))
    width3 = get3("wall_width_m")
    width5 = get5("analysis_width_m")
    if (width3 is None or width5 is None
            or not math.isclose(float(width3), float(width5),
                                rel_tol=1.0e-12, abs_tol=1.0e-12)):
        return M6Result(
            status="INVALID_INPUT", error_code="WIDTH_CONVENTION_MISMATCH",
            warnings=("M3 load width and M5 analysis width must match",))
    backbone_factory = getattr(m5_result, "resistance_backbone", None)
    if not callable(backbone_factory):
        return M6Result(
            status="INVALID_INPUT", error_code="M5_BACKBONE_NOT_AVAILABLE",
            warnings=("M5 must provide resistance_backbone()",))
    try:
        backbone = backbone_factory()
    except (ValueError, TypeError, ArithmeticError) as exc:
        return M6Result(status="INVALID_INPUT", error_code="INVALID_M5_BACKBONE",
                        warnings=(str(exc),))
    return evaluate_m6(
        time_s=get3("time_s"),
        wall_pressure_pa=get3("wall_pressure_pa"),
        resistance_backbone=backbone,
        wall_height_m=get3("wall_height_m"),
        analysis_width_m=width5,
        width_mode=get5("width_mode"),
        mass_distribution=mass_distribution,
        section_state_provider=section_state_provider,
        N_target_N=(get5("N_target_N")
                    if get5("N_target_N") is not None else 0.0),
        mass_per_height=mass_per_height,
        damping_ratio=damping_ratio,
        t_r_s=t_r_s,
        config=config,
        initial_displacement_m=initial_displacement_m,
        initial_velocity_m_s=initial_velocity_m_s,
    )
