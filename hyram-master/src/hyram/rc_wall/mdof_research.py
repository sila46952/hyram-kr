"""Opt-in linear multi-DOF blast-wall research model.

RESEARCH ONLY / UNVALIDATED.  This module is deliberately not connected to
the default QRA or M1--M7 pipeline.  It provides a small-displacement,
linear-elastic Euler--Bernoulli cantilever benchmark with consistent element
mass and Newmark average-acceleration time integration.  It predicts separate
mid-height and top displacement histories, but it does not model cracking,
cyclic material damage, reinforcement rupture, collapse, shear deformation,
rotary inertia, foundation flexibility, or geometric nonlinearity.

The state-dependent fiber model in :mod:`cyclic_research` remains a separate
SDOF experiment.  Coupling that material history to this MDOF discretization
requires additional formulation and validation and is not implied here.
"""

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math

import numpy as np
from scipy.linalg import cho_factor, cho_solve, eigh


MDOF_RESEARCH_MODEL_VERSION = (
    "research-linear-euler-bernoulli-mdof-newmark-0.1-unvalidated")
RESEARCH_SCOPE = "RESEARCH_ONLY_UNVALIDATED"
NEWMARK_BETA = 0.25
NEWMARK_GAMMA = 0.5

__all__ = [
    "MDOF_RESEARCH_MODEL_VERSION", "RESEARCH_SCOPE",
    "MDOFResearchConfig", "MDOFMeshMetadata", "MDOFConvergenceAudit",
    "MDOFResearchResult", "evaluate_linear_mdof",
    "evaluate_linear_mdof_from_m3", "solve_static_uniform_pressure",
]


class _InputError(ValueError):
    def __init__(self, message, code="INVALID_INPUT"):
        super().__init__(message)
        self.code = code


class _NumericalError(RuntimeError):
    def __init__(self, message, code="LINEAR_SOLVE_CONVERGENCE_FAILURE"):
        super().__init__(message)
        self.code = code


def _finite(value, name):
    if isinstance(value, bool):
        raise _InputError(f"{name} must be finite")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _InputError(f"{name} must be finite") from exc
    if not math.isfinite(number):
        raise _InputError(f"{name} must be finite")
    return number


def _positive(value, name):
    number = _finite(value, name)
    if number <= 0.0:
        raise _InputError(f"{name} must be positive")
    return number


def _nonnegative(value, name):
    number = _finite(value, name)
    if number < 0.0:
        raise _InputError(f"{name} must be nonnegative")
    return number


def _finite_history(values, name):
    if isinstance(values, (str, bytes)):
        raise _InputError(f"{name} must be a numerical sequence")
    try:
        raw = tuple(values)
        if any(isinstance(value, bool) for value in raw):
            raise _InputError(f"{name} must be a numerical sequence")
        result = np.asarray(raw, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _InputError(f"{name} must be a numerical sequence") from exc
    if result.ndim != 1 or result.size < 2 or not np.isfinite(result).all():
        raise _InputError(f"{name} must contain at least two finite values")
    return result


@dataclass(frozen=True)
class MDOFResearchConfig:
    """Explicit numerical policy for the opt-in research calculation."""

    element_counts: tuple[int, ...] = (4, 8, 16)
    mesh_relative_tolerance: float = 0.02
    mesh_absolute_tolerance_m: float = 1.0e-9
    linear_solve_relative_tolerance: float = 1.0e-10
    maximum_time_step_period_ratio: float = 0.05
    damping_ratio: float = 0.0
    free_response_max_periods: float = 2.0
    free_response_time_step_s: float | None = None
    maximum_time_step_count: int = 500_000
    config_version: str = "research-mdof-policy-1"


@dataclass(frozen=True)
class MDOFMeshMetadata:
    formulation: str
    element_count: int
    node_count: int
    total_dof_count: int
    free_dof_count: int
    element_length_m: float
    mass_formulation: str
    midpoint_extraction: str


@dataclass(frozen=True)
class MDOFConvergenceAudit:
    status: str
    criterion: str
    element_counts_attempted: tuple[int, ...] = field(default_factory=tuple)
    top_absolute_changes_m: tuple[float, ...] = field(default_factory=tuple)
    midpoint_absolute_changes_m: tuple[float, ...] = field(default_factory=tuple)
    top_relative_changes: tuple[float, ...] = field(default_factory=tuple)
    midpoint_relative_changes: tuple[float, ...] = field(default_factory=tuple)
    mesh_relative_tolerance: float | None = None
    mesh_absolute_tolerance_m: float | None = None
    maximum_linear_solve_relative_residual: float | None = None
    maximum_dynamic_equilibrium_relative_residual: float | None = None
    maximum_time_step_to_first_period_ratio: float | None = None
    failure_code: str | None = None


@dataclass(frozen=True)
class MDOFResearchResult:
    status: str
    time_s: tuple[float, ...] = field(default_factory=tuple)
    top_displacement_m: tuple[float, ...] = field(default_factory=tuple)
    midpoint_displacement_m: tuple[float, ...] = field(default_factory=tuple)
    top_peak_abs_m: float | None = None
    midpoint_peak_abs_m: float | None = None
    natural_period_s: float | None = None
    natural_frequencies_rad_s: tuple[float, ...] = field(default_factory=tuple)
    wall_height_m: float | None = None
    analysis_width_m: float | None = None
    flexural_rigidity_Nm2: float | None = None
    damping_ratio: float | None = None
    pressure_peak_abs_pa: float | None = None
    pressure_end_time_s: float | None = None
    analysis_end_time_s: float | None = None
    post_pulse_peak_captured: bool = False
    mass_distribution_version: str | None = None
    width_mode: str | None = None
    mesh: MDOFMeshMetadata | None = None
    convergence: MDOFConvergenceAudit | None = None
    provenance: tuple[str, ...] = field(default_factory=tuple)
    input_signature: str | None = None
    source_model_version: str | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    scope: str = RESEARCH_SCOPE
    model_version: str = MDOF_RESEARCH_MODEL_VERSION

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class _BeamSystem:
    stiffness: np.ndarray
    mass: np.ndarray
    unit_pressure_load: np.ndarray
    element_count: int
    height_m: float
    analysis_width_m: float
    mass_sample_z_m: tuple[float, ...]
    line_mass_samples_kg_per_m: tuple[float, ...]


@dataclass(frozen=True)
class _MeshRun:
    time: np.ndarray
    top: np.ndarray
    midpoint: np.ndarray
    natural_period: float
    omega: np.ndarray
    mesh: MDOFMeshMetadata
    maximum_linear_residual: float
    maximum_equilibrium_residual: float
    maximum_dt_period_ratio: float
    mass_sample_z_m: tuple[float, ...]
    line_mass_samples_kg_per_m: tuple[float, ...]


def _validated_config(config):
    if not isinstance(config, MDOFResearchConfig):
        raise _InputError("config must be MDOFResearchConfig")
    try:
        counts = tuple(config.element_counts)
    except TypeError as exc:
        raise _InputError(
            "element_counts must be a sequence",
            "INVALID_MESH_REFINEMENT_POLICY") from exc
    if (len(counts) < 2 or any(isinstance(n, bool) or not isinstance(n, int)
                               or n < 4 for n in counts)
            or any(b <= a for a, b in zip(counts, counts[1:]))):
        raise _InputError(
            "element_counts must contain at least two strictly increasing "
            "integers, each at least 4", "INVALID_MESH_REFINEMENT_POLICY")
    rel = _nonnegative(config.mesh_relative_tolerance,
                       "mesh_relative_tolerance")
    absolute = _nonnegative(config.mesh_absolute_tolerance_m,
                            "mesh_absolute_tolerance_m")
    if rel == 0.0 and absolute == 0.0:
        # Exact equality is allowed as an intentional diagnostic policy.
        pass
    solve = _positive(config.linear_solve_relative_tolerance,
                      "linear_solve_relative_tolerance")
    ratio = _positive(config.maximum_time_step_period_ratio,
                      "maximum_time_step_period_ratio")
    damping = _nonnegative(config.damping_ratio, "damping_ratio")
    if damping >= 1.0:
        raise _InputError("damping_ratio must be less than 1")
    tail_periods = _nonnegative(
        config.free_response_max_periods, "free_response_max_periods")
    extension_dt = config.free_response_time_step_s
    if extension_dt is not None:
        extension_dt = _positive(
            extension_dt, "free_response_time_step_s")
    maximum_steps = config.maximum_time_step_count
    if (isinstance(maximum_steps, bool) or not isinstance(maximum_steps, int)
            or maximum_steps < 1):
        raise _InputError("maximum_time_step_count must be a positive integer")
    if not isinstance(config.config_version, str) or not config.config_version.strip():
        raise _InputError("config_version must be a nonempty string")
    return (counts, rel, absolute, solve, ratio, damping, tail_periods,
            extension_dt, maximum_steps)


def _mass_contract(mass_distribution, analysis_width_m):
    method = getattr(mass_distribution, "mass_per_height_kg_per_m", None)
    width = getattr(mass_distribution, "analysis_width_m", None)
    mode = getattr(mass_distribution, "width_mode", None)
    version = getattr(mass_distribution, "model_version", None)
    if (not callable(method) or width is None or mode not in
            ("UNIT_STRIP", "FULL_WIDTH") or not isinstance(version, str)
            or not version.strip()):
        raise _InputError(
            "mass distribution requires callable, width, mode and version",
            "MASS_METADATA_NOT_CONFIGURED")
    width = _positive(width, "mass analysis_width_m")
    if not math.isclose(width, analysis_width_m, rel_tol=0.0, abs_tol=1.0e-12):
        raise _InputError("mass and load widths differ", "WIDTH_MISMATCH")
    if mode == "UNIT_STRIP" and not math.isclose(
            width, 1.0, rel_tol=0.0, abs_tol=1.0e-12):
        raise _InputError("UNIT_STRIP mass width must be 1 m", "WIDTH_MISMATCH")
    return method, mode, version


def _assemble_system(*, height_m, analysis_width_m,
                     flexural_rigidity_Nm2, mass_function, element_count):
    """Assemble fixed-base Euler--Bernoulli matrices in free DOFs."""
    height = _positive(height_m, "height_m")
    width = _positive(analysis_width_m, "analysis_width_m")
    rigidity = _positive(flexural_rigidity_Nm2,
                         "flexural_rigidity_Nm2")
    if isinstance(element_count, bool) or not isinstance(element_count, int) \
            or element_count < 4:
        raise _InputError("element_count must be an integer of at least 4")
    length = height / element_count
    total_dof = 2 * (element_count + 1)
    stiffness = np.zeros((total_dof, total_dof), dtype=float)
    mass = np.zeros_like(stiffness)
    load = np.zeros(total_dof, dtype=float)
    mass_sample_z = []
    line_mass_samples = []
    k0 = rigidity / length**3
    local_k = k0 * np.array([
        [12.0, 6.0*length, -12.0, 6.0*length],
        [6.0*length, 4.0*length**2, -6.0*length, 2.0*length**2],
        [-12.0, -6.0*length, 12.0, -6.0*length],
        [6.0*length, 2.0*length**2, -6.0*length, 4.0*length**2],
    ])
    local_unit_pressure_load = width * np.array(
        [length/2.0, length**2/12.0, length/2.0, -length**2/12.0])
    for element in range(element_count):
        midpoint = (element + 0.5) * length
        line_mass = _finite(mass_function(midpoint),
                            "mass_per_height_kg_per_m(z)")
        if line_mass <= 0.0:
            raise _InputError("mass_per_height_kg_per_m(z) must be positive")
        mass_sample_z.append(midpoint)
        line_mass_samples.append(line_mass)
        local_m = line_mass * length / 420.0 * np.array([
            [156.0, 22.0*length, 54.0, -13.0*length],
            [22.0*length, 4.0*length**2, 13.0*length, -3.0*length**2],
            [54.0, 13.0*length, 156.0, -22.0*length],
            [-13.0*length, -3.0*length**2, -22.0*length, 4.0*length**2],
        ])
        indices = np.array((2*element, 2*element+1,
                            2*element+2, 2*element+3))
        stiffness[np.ix_(indices, indices)] += local_k
        mass[np.ix_(indices, indices)] += local_m
        load[indices] += local_unit_pressure_load
    # Fixed base: transverse displacement and rotation at z=0 are zero.
    free = slice(2, None)
    K = stiffness[free, free]
    M = mass[free, free]
    f = load[free]
    if not (np.isfinite(K).all() and np.isfinite(M).all()
            and np.isfinite(f).all()):
        raise _NumericalError("assembled matrices are nonfinite",
                              "NONFINITE_ASSEMBLY")
    return _BeamSystem(
        K, M, f, element_count, height, width,
        tuple(mass_sample_z), tuple(line_mass_samples))


def _relative_linear_residual(matrix, solution, rhs):
    numerator = float(np.linalg.norm(matrix @ solution - rhs, ord=np.inf))
    denominator = (float(np.linalg.norm(matrix, ord=np.inf))
                   * float(np.linalg.norm(solution, ord=np.inf))
                   + float(np.linalg.norm(rhs, ord=np.inf)))
    return numerator / max(denominator, np.finfo(float).tiny)


def _factor_and_solve(matrix, rhs, tolerance):
    try:
        factor = cho_factor(matrix, lower=True, check_finite=True)
        solution = cho_solve(factor, rhs, check_finite=True)
    except (ValueError, np.linalg.LinAlgError) as exc:
        raise _NumericalError("positive-definite linear solve failed") from exc
    residual = _relative_linear_residual(matrix, solution, rhs)
    if not math.isfinite(residual) or residual > tolerance:
        raise _NumericalError(
            f"linear solve residual {residual!r} exceeds {tolerance!r}")
    return solution, residual


def _modal_properties(system, solve_tolerance):
    try:
        eigenvalues, eigenvectors = eigh(
            system.stiffness, system.mass, check_finite=True)
    except (ValueError, np.linalg.LinAlgError) as exc:
        raise _NumericalError("generalized eigenvalue solution failed",
                              "EIGEN_SOLUTION_FAILURE") from exc
    if (not np.isfinite(eigenvalues).all()
            or np.any(eigenvalues <= 0.0)):
        raise _NumericalError("nonpositive or nonfinite eigenvalue",
                              "INVALID_EIGENVALUE")
    omega = np.sqrt(eigenvalues)
    # Also audit the first eigenpair through the generalized Rayleigh equation.
    vector = eigenvectors[:, 0]
    residual = _relative_linear_residual(
        system.stiffness, vector,
        eigenvalues[0] * system.mass @ vector)
    if not math.isfinite(residual) or residual > solve_tolerance:
        raise _NumericalError("eigen residual exceeds numerical tolerance",
                              "EIGEN_SOLUTION_FAILURE")
    return omega, 2.0 * math.pi / float(omega[0])


def _rayleigh_damping(mass, stiffness, omega, damping_ratio):
    if damping_ratio == 0.0:
        return np.zeros_like(mass)
    # Match the requested modal damping in modes 1 and 2.
    w1, w2 = float(omega[0]), float(omega[1])
    alpha = 2.0 * damping_ratio * w1 * w2 / (w1 + w2)
    beta = 2.0 * damping_ratio / (w1 + w2)
    return alpha * mass + beta * stiffness


def _full_dof(free_dof, element_count):
    full = np.zeros(2 * (element_count + 1), dtype=float)
    full[2:] = free_dof
    return full


def _transverse_at(full_dof, z_m, height_m, element_count):
    length = height_m / element_count
    if z_m <= 0.0:
        return 0.0
    if z_m >= height_m:
        return float(full_dof[-2])
    element = min(int(z_m / length), element_count - 1)
    xi = (z_m - element*length) / length
    shapes = np.array((1.0 - 3.0*xi**2 + 2.0*xi**3,
                       length*(xi - 2.0*xi**2 + xi**3),
                       3.0*xi**2 - 2.0*xi**3,
                       length*(-xi**2 + xi**3)))
    start = 2 * element
    return float(shapes @ full_dof[start:start+4])


def _run_mesh(*, time, pressure, height, width, rigidity, mass_function,
              element_count, damping_ratio, solve_tolerance,
              maximum_dt_period_ratio):
    system = _assemble_system(
        height_m=height, analysis_width_m=width,
        flexural_rigidity_Nm2=rigidity, mass_function=mass_function,
        element_count=element_count)
    omega, period = _modal_properties(system, solve_tolerance)
    dt = np.diff(time)
    dt_ratio = float(np.max(dt) / period)
    if dt_ratio > maximum_dt_period_ratio * (1.0 + 1.0e-12):
        raise _InputError(
            f"maximum time step / first period is {dt_ratio:.6g}, above "
            f"the configured {maximum_dt_period_ratio:.6g}",
            "TIME_STEP_TOO_LARGE")
    C = _rayleigh_damping(system.mass, system.stiffness, omega,
                          damping_ratio)
    size = len(system.unit_pressure_load)
    u = np.zeros(size)
    v = np.zeros(size)
    force = pressure[0] * system.unit_pressure_load
    acceleration_rhs = force - C @ v - system.stiffness @ u
    a, initial_residual = _factor_and_solve(
        system.mass, acceleration_rhs, solve_tolerance)
    top = np.zeros(time.size)
    midpoint = np.zeros(time.size)
    full = _full_dof(u, element_count)
    top[0] = _transverse_at(full, height, height, element_count)
    midpoint[0] = _transverse_at(full, height/2.0, height, element_count)
    max_linear_residual = initial_residual
    max_equilibrium_residual = 0.0
    factor_cache = {}
    beta = NEWMARK_BETA
    gamma = NEWMARK_GAMMA
    for index, step in enumerate(dt, start=1):
        a0 = 1.0 / (beta * step**2)
        a1 = gamma / (beta * step)
        a2 = 1.0 / (beta * step)
        a3 = 1.0 / (2.0*beta) - 1.0
        a4 = gamma / beta - 1.0
        a5 = step * (gamma/(2.0*beta) - 1.0)
        effective = system.stiffness + a0*system.mass + a1*C
        rhs = (pressure[index] * system.unit_pressure_load
               + system.mass @ (a0*u + a2*v + a3*a)
               + C @ (a1*u + a4*v + a5*a))
        key = float(step)
        try:
            factor = factor_cache.get(key)
            if factor is None:
                factor = cho_factor(effective, lower=True, check_finite=True)
                factor_cache[key] = factor
            u_next = cho_solve(factor, rhs, check_finite=True)
        except (ValueError, np.linalg.LinAlgError) as exc:
            raise _NumericalError("Newmark effective solve failed") from exc
        linear_residual = _relative_linear_residual(effective, u_next, rhs)
        if (not math.isfinite(linear_residual)
                or linear_residual > solve_tolerance):
            raise _NumericalError(
                "Newmark effective solve did not satisfy residual tolerance")
        a_next = a0*(u_next-u) - a2*v - a3*a
        v_next = v + step*((1.0-gamma)*a + gamma*a_next)
        physical_rhs = pressure[index] * system.unit_pressure_load
        equilibrium = (system.mass @ a_next + C @ v_next
                       + system.stiffness @ u_next - physical_rhs)
        denominator = (float(np.linalg.norm(system.mass @ a_next, np.inf))
                       + float(np.linalg.norm(C @ v_next, np.inf))
                       + float(np.linalg.norm(system.stiffness @ u_next, np.inf))
                       + float(np.linalg.norm(physical_rhs, np.inf)))
        equilibrium_residual = (float(np.linalg.norm(equilibrium, np.inf))
                                / max(denominator, np.finfo(float).tiny))
        if (not math.isfinite(equilibrium_residual)
                or equilibrium_residual > 10.0*solve_tolerance):
            raise _NumericalError(
                "dynamic equilibrium did not satisfy residual tolerance",
                "DYNAMIC_EQUILIBRIUM_FAILURE")
        u, v, a = u_next, v_next, a_next
        full = _full_dof(u, element_count)
        top[index] = _transverse_at(full, height, height, element_count)
        midpoint[index] = _transverse_at(
            full, height/2.0, height, element_count)
        max_linear_residual = max(max_linear_residual, linear_residual)
        max_equilibrium_residual = max(
            max_equilibrium_residual, equilibrium_residual)
    mesh = MDOFMeshMetadata(
        formulation="two-node cubic Euler-Bernoulli beam",
        element_count=element_count, node_count=element_count+1,
        total_dof_count=2*(element_count+1), free_dof_count=2*element_count,
        element_length_m=height/element_count,
        mass_formulation="consistent mass; midpoint piecewise line mass",
        midpoint_extraction="cubic Hermite interpolation at z=H/2")
    return _MeshRun(
        time=time, top=top, midpoint=midpoint, natural_period=period,
        omega=omega, mesh=mesh,
        maximum_linear_residual=max_linear_residual,
        maximum_equilibrium_residual=max_equilibrium_residual,
        maximum_dt_period_ratio=dt_ratio,
        mass_sample_z_m=system.mass_sample_z_m,
        line_mass_samples_kg_per_m=system.line_mass_samples_kg_per_m)


def _mesh_change(coarse, fine, absolute_tolerance):
    difference = float(np.max(np.abs(fine-coarse)))
    scale = max(float(np.max(np.abs(fine))), absolute_tolerance,
                np.finfo(float).tiny)
    return difference, difference/scale


def _post_pulse_peak_is_captured(history, pressure_end_index):
    values = np.abs(history[pressure_end_index:])
    if not np.any(values):
        return True
    if values.size < 2:
        return False
    if values[-1] > np.max(values[:-1]):
        return False
    if values[0] >= values[1]:
        return True
    return any(values[index] >= values[index-1]
               and values[index] >= values[index+1]
               for index in range(1, values.size-1))


def _signature(payload):
    return "sha256:" + hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _extend_free_response(time, pressure, *, period, periods,
                          extension_time_step, maximum_step_count):
    """Preserve the load grid and append an explicit zero-load tail."""
    pressure_end = float(time[-1])
    if time.size - 1 > maximum_step_count:
        raise _InputError(
            "input history exceeds maximum_time_step_count",
            "TIME_HISTORY_TOO_LARGE")
    if periods == 0.0:
        return time.copy(), pressure.copy(), pressure_end
    step = (float(np.min(np.diff(time))) if extension_time_step is None
            else extension_time_step)
    end = pressure_end + periods*period
    additional = int(math.ceil((end-pressure_end)/step))
    if time.size - 1 + additional > maximum_step_count:
        raise _InputError(
            "requested free-response history exceeds maximum_time_step_count",
            "TIME_HISTORY_TOO_LARGE")
    tail = pressure_end + step*np.arange(1, additional+1, dtype=float)
    if tail.size:
        tail[-1] = end
    return (np.concatenate((time, tail)),
            np.concatenate((pressure, np.zeros(additional))), pressure_end)


def evaluate_linear_mdof(*, time_s, wall_pressure_pa, wall_height_m,
                         analysis_width_m, flexural_rigidity_Nm2,
                         flexural_rigidity_source, mass_distribution,
                         config=MDOFResearchConfig(),
                         source_model_version="caller-supplied-load"):
    """Run the isolated linear MDOF benchmark with automatic mesh audit.

    Pressure is assumed uniform over the full height and is converted to a
    line load using ``analysis_width_m``.  The returned result is explicitly
    research-only even when ``status == 'OK'``.
    """
    runs = []
    top_abs = []
    midpoint_abs = []
    top_rel = []
    midpoint_rel = []
    try:
        (counts, mesh_rel, mesh_abs, solve_tol, max_dt_ratio, damping,
         tail_periods, extension_dt, maximum_steps) = _validated_config(config)
        source_time = _finite_history(time_s, "time_s")
        source_pressure = _finite_history(
            wall_pressure_pa, "wall_pressure_pa")
        if source_time.size != source_pressure.size:
            raise _InputError("time_s and wall_pressure_pa lengths differ")
        if not np.all(np.diff(source_time) > 0.0):
            raise _InputError("time_s must be strictly increasing")
        height = _positive(wall_height_m, "wall_height_m")
        width = _positive(analysis_width_m, "analysis_width_m")
        rigidity = _positive(flexural_rigidity_Nm2,
                             "flexural_rigidity_Nm2")
        if (not isinstance(flexural_rigidity_source, str)
                or not flexural_rigidity_source.strip()):
            raise _InputError(
                "flexural_rigidity_source must identify the EI assumption")
        if (not isinstance(source_model_version, str)
                or not source_model_version.strip()):
            raise _InputError("source_model_version must be nonempty")
        mass_function, width_mode, mass_version = _mass_contract(
            mass_distribution, width)
        reference_system = _assemble_system(
            height_m=height, analysis_width_m=width,
            flexural_rigidity_Nm2=rigidity, mass_function=mass_function,
            element_count=counts[0])
        _, reference_period = _modal_properties(
            reference_system, solve_tol)
        time, pressure, pressure_end = _extend_free_response(
            source_time, source_pressure, period=reference_period,
            periods=tail_periods, extension_time_step=extension_dt,
            maximum_step_count=maximum_steps)
        converged = False
        for count in counts:
            run = _run_mesh(
                time=time, pressure=pressure, height=height, width=width,
                rigidity=rigidity, mass_function=mass_function,
                element_count=count, damping_ratio=damping,
                solve_tolerance=solve_tol,
                maximum_dt_period_ratio=max_dt_ratio)
            runs.append(run)
            if len(runs) == 1:
                continue
            d_top, r_top = _mesh_change(runs[-2].top, run.top, mesh_abs)
            d_mid, r_mid = _mesh_change(
                runs[-2].midpoint, run.midpoint, mesh_abs)
            top_abs.append(d_top)
            midpoint_abs.append(d_mid)
            top_rel.append(r_top)
            midpoint_rel.append(r_mid)
            top_ok = d_top <= mesh_abs + mesh_rel*float(
                np.max(np.abs(run.top)))
            midpoint_ok = d_mid <= mesh_abs + mesh_rel*float(
                np.max(np.abs(run.midpoint)))
            if top_ok and midpoint_ok:
                converged = True
                break
        final = runs[-1]
        max_linear = max(run.maximum_linear_residual for run in runs)
        max_equilibrium = max(
            run.maximum_equilibrium_residual for run in runs)
        max_ratio = max(run.maximum_dt_period_ratio for run in runs)
        audit = MDOFConvergenceAudit(
            status="PASS" if converged else "FAIL",
            criterion=("successive-mesh L-infinity history difference <= "
                       "absolute + relative * fine-history peak"),
            element_counts_attempted=tuple(
                run.mesh.element_count for run in runs),
            top_absolute_changes_m=tuple(top_abs),
            midpoint_absolute_changes_m=tuple(midpoint_abs),
            top_relative_changes=tuple(top_rel),
            midpoint_relative_changes=tuple(midpoint_rel),
            mesh_relative_tolerance=mesh_rel,
            mesh_absolute_tolerance_m=mesh_abs,
            maximum_linear_solve_relative_residual=max_linear,
            maximum_dynamic_equilibrium_relative_residual=max_equilibrium,
            maximum_time_step_to_first_period_ratio=max_ratio,
            failure_code=None if converged else
            "MESH_REFINEMENT_NOT_CONVERGED")
        payload = {
            "source_time_s": source_time.tolist(),
            "source_wall_pressure_pa": source_pressure.tolist(),
            "wall_height_m": height, "analysis_width_m": width,
            "flexural_rigidity_Nm2": rigidity,
            "flexural_rigidity_source": flexural_rigidity_source,
            "mass_model_version": mass_version, "mass_width_mode": width_mode,
            # The callable's version string is metadata, not its numerical
            # value.  Hash every mass sample that actually formed the coarse
            # reference and attempted FE systems so different mass inputs
            # cannot share an input signature merely by reusing a version.
            "reference_mass_sampling": {
                "z_m": reference_system.mass_sample_z_m,
                "line_mass_kg_per_m": (
                    reference_system.line_mass_samples_kg_per_m),
            },
            "mesh_mass_sampling": tuple({
                "element_count": run.mesh.element_count,
                "z_m": run.mass_sample_z_m,
                "line_mass_kg_per_m": run.line_mass_samples_kg_per_m,
            } for run in runs),
            "source_model_version": source_model_version,
            "config": asdict(config), "model": MDOF_RESEARCH_MODEL_VERSION,
        }
        provenance = (
            "RESEARCH ONLY; not experimentally validated or design-certified",
            "linear elastic small-displacement Euler-Bernoulli cantilever",
            "uniform pressure over height; pressure multiplied by analysis width",
            "consistent beam-element mass with midpoint line-mass sampling",
            "Newmark average acceleration: beta=1/4, gamma=1/2",
            (f"zero-load free response appended for {tail_periods:g} "
             "coarse-mesh first-mode periods"),
            "Rayleigh damping matched at modes 1 and 2" if damping else
            "zero viscous damping",
            f"flexural rigidity source: {flexural_rigidity_source}",
            f"mass distribution: {mass_version}",
            f"load source: {source_model_version}",
        )
        pressure_end_index = source_time.size - 1
        peak_captured = (
            _post_pulse_peak_is_captured(final.top, pressure_end_index)
            and _post_pulse_peak_is_captured(
                final.midpoint, pressure_end_index))
        warnings = (
            "Research-only unvalidated result; do not use as a collapse, "
            "damage, or code-compliance prediction",
            "State-dependent cyclic material behavior is not coupled to this "
            "linear MDOF model",
        ) + (() if peak_captured else ("FREE_RESPONSE_PEAK_NOT_CAPTURED",))
        result_complete = converged and peak_captured
        result_error = (None if result_complete else
                        "MESH_REFINEMENT_NOT_CONVERGED" if not converged else
                        "FREE_RESPONSE_PEAK_NOT_CAPTURED")
        return MDOFResearchResult(
            status="OK" if result_complete else "NUMERICAL_FAILURE",
            time_s=tuple(float(value) for value in final.time),
            top_displacement_m=tuple(float(value) for value in final.top),
            midpoint_displacement_m=tuple(
                float(value) for value in final.midpoint),
            top_peak_abs_m=float(np.max(np.abs(final.top))),
            midpoint_peak_abs_m=float(np.max(np.abs(final.midpoint))),
            natural_period_s=final.natural_period,
            natural_frequencies_rad_s=tuple(
                float(value) for value in final.omega),
            wall_height_m=height, analysis_width_m=width,
            flexural_rigidity_Nm2=rigidity, damping_ratio=damping,
            pressure_peak_abs_pa=float(np.max(np.abs(source_pressure))),
            pressure_end_time_s=pressure_end,
            analysis_end_time_s=float(final.time[-1]),
            post_pulse_peak_captured=peak_captured,
            mass_distribution_version=mass_version, width_mode=width_mode,
            mesh=final.mesh, convergence=audit, provenance=provenance,
            input_signature=_signature(payload),
            source_model_version=source_model_version,
            warnings=warnings,
            error_code=result_error)
    except _InputError as exc:
        return MDOFResearchResult(
            status="INVALID_INPUT", error_code=exc.code,
            convergence=MDOFConvergenceAudit(
                status="NOT_RUN", criterion="input validation",
                element_counts_attempted=tuple(
                    run.mesh.element_count for run in runs),
                failure_code=exc.code),
            warnings=(str(exc), "Research-only MDOF analysis was not run"),
            source_model_version=(source_model_version
                                  if isinstance(source_model_version, str)
                                  else None))
    except (_NumericalError, ArithmeticError, OverflowError) as exc:
        code = getattr(exc, "code", "NUMERICAL_FAILURE")
        return MDOFResearchResult(
            status="NUMERICAL_FAILURE", error_code=code,
            convergence=MDOFConvergenceAudit(
                status="FAIL", criterion="direct linear solve residual check",
                element_counts_attempted=tuple(
                    run.mesh.element_count for run in runs),
                failure_code=code),
            warnings=(str(exc), "Research-only MDOF calculation failed"),
            source_model_version=(source_model_version
                                  if isinstance(source_model_version, str)
                                  else None))


def evaluate_linear_mdof_from_m3(*, m3_result, flexural_rigidity_Nm2,
                                 flexural_rigidity_source,
                                 mass_distribution,
                                 config=MDOFResearchConfig()):
    """Adapter that consumes an existing successful M3 pressure history."""
    get = (m3_result.get if isinstance(m3_result, dict)
           else lambda key, default=None: getattr(m3_result, key, default))
    if get("status") != "OK":
        return MDOFResearchResult(
            status="INVALID_INPUT", error_code="M3_NOT_READY",
            source_model_version=get("model_version"),
            convergence=MDOFConvergenceAudit(
                status="NOT_RUN", criterion="M3 adapter validation",
                failure_code="M3_NOT_READY"),
            warnings=("M3 status must be OK",))
    return evaluate_linear_mdof(
        time_s=get("time_s"), wall_pressure_pa=get("wall_pressure_pa"),
        wall_height_m=get("wall_height_m"),
        analysis_width_m=get("wall_width_m"),
        flexural_rigidity_Nm2=flexural_rigidity_Nm2,
        flexural_rigidity_source=flexural_rigidity_source,
        mass_distribution=mass_distribution, config=config,
        source_model_version=get("model_version", "M3-version-not-reported"))


def solve_static_uniform_pressure(*, wall_pressure_pa, wall_height_m,
                                  analysis_width_m,
                                  flexural_rigidity_Nm2,
                                  mass_distribution, element_count=4,
                                  linear_solve_relative_tolerance=1.0e-10):
    """Research verification helper for the cantilever static solution."""
    pressure = _finite(wall_pressure_pa, "wall_pressure_pa")
    height = _positive(wall_height_m, "wall_height_m")
    width = _positive(analysis_width_m, "analysis_width_m")
    rigidity = _positive(flexural_rigidity_Nm2,
                         "flexural_rigidity_Nm2")
    tolerance = _positive(linear_solve_relative_tolerance,
                          "linear_solve_relative_tolerance")
    mass_function, _, _ = _mass_contract(mass_distribution, width)
    system = _assemble_system(
        height_m=height, analysis_width_m=width,
        flexural_rigidity_Nm2=rigidity, mass_function=mass_function,
        element_count=element_count)
    displacement, residual = _factor_and_solve(
        system.stiffness, pressure*system.unit_pressure_load, tolerance)
    full = _full_dof(displacement, element_count)
    return {
        "top_displacement_m": _transverse_at(
            full, height, height, element_count),
        "midpoint_displacement_m": _transverse_at(
            full, height/2.0, height, element_count),
        "linear_solve_relative_residual": residual,
        "scope": RESEARCH_SCOPE,
        "model_version": MDOF_RESEARCH_MODEL_VERSION,
    }
