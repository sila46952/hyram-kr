"""M5 fiber section, moment-curvature, and M-kappa resistance interface."""

from bisect import bisect_left
from dataclasses import asdict, dataclass, field, fields, replace
from collections import namedtuple
import math
from typing import Any, Protocol, runtime_checkable

from .m4 import ConcreteParameters, MaterialModel, SteelParameters
from .sources import source_records


M5_MODEL_VERSION = "M5 fiber section and moment-curvature 2.4"
M5_RESULT_VERSION = "M5Result ultimate-and-scan-peak contract 1.0"
SIGN_CONVENTION = "TENSION_POSITIVE"


class _M5ConfigRequired(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


class _M5InvalidInput(Exception):
    pass


class _M5EquilibriumFailure(Exception):
    def __init__(self, message, code="SECTION_EQUILIBRIUM_NON_CONVERGENCE"):
        super().__init__(message)
        self.code = code


def _finite(value, name):
    if isinstance(value, bool):
        raise _M5InvalidInput(f"{name} must be finite")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _M5InvalidInput(f"{name} must be finite") from exc
    if not math.isfinite(number):
        raise _M5InvalidInput(f"{name} must be finite")
    return number


def _positive(value, name):
    number = _finite(value, name)
    if number <= 0.0:
        raise _M5InvalidInput(f"{name} must be positive")
    return number


def _positive_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise _M5InvalidInput(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class ReinforcementLayer:
    layer_id: str
    y_m: float
    area_m2: float
    material_parameters: SteelParameters


@dataclass(frozen=True)
class Fiber:
    fiber_id: str
    material_type: str
    area_m2: float
    y_m: float
    material_parameters: ConcreteParameters | SteelParameters
    characteristic_length_m: float | None = None
    reinforcement_layer_id: str | None = None


@dataclass(frozen=True)
class RCSection:
    fibers: tuple[Fiber, ...]
    thickness_m: float
    analysis_width_m: float
    width_mode: str

    @property
    def concrete_fiber_count(self):
        return sum(f.material_type == "CONCRETE" for f in self.fibers)

    @property
    def steel_fiber_count(self):
        return sum(f.material_type == "STEEL" for f in self.fibers)


@runtime_checkable
class FiberStrainRateProvider(Protocol):
    model_version: str

    def strain_rate_s_inv(self, *, fiber: Fiber, epsilon_0: float,
                          curvature_1_per_m: float) -> float: ...


@dataclass(frozen=True)
class M5SolverConfig:
    positive_curvature_max_1_per_m: float
    negative_curvature_max_abs_1_per_m: float
    curvature_step_1_per_m: float
    epsilon_0_lower: float | None
    epsilon_0_upper: float | None
    axial_force_tolerance_N: float
    max_root_iterations: int
    config_version: str
    concrete_ultimate_strain: float | None = None
    automatic_bracket_max_expansions: int = 32
    automatic_bracket_initial_half_width: float | None = None
    event_curvature_tolerance_1_per_m: float | None = None


@dataclass(frozen=True)
class FiberState:
    fiber_id: str
    material_type: str
    area_m2: float
    y_m: float
    strain: float
    strain_rate_s_inv: float
    stress_pa: float
    force_N: float
    moment_Nm: float
    characteristic_length_m: float | None
    cracked: bool
    yielded: bool
    ruptured: bool
    cracking_strain: float | None
    dynamic_yield_strength_pa: float | None
    tangent_modulus_pa: float | None = None
    rupture_evaluable: bool = False


_TrialFiberState = namedtuple('_TrialFiberState', [f.name for f in fields(FiberState)])


@dataclass(frozen=True)
class SectionPoint:
    curvature_1_per_m: float
    epsilon_0: float
    axial_force_N: float
    axial_force_residual_N: float
    moment_Nm: float
    root_iterations: int
    fiber_states: tuple[FiberState, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CriticalPoint:
    curvature_1_per_m: float
    moment_Nm: float
    axial_force_residual_N: float
    governing_fiber_id: str | None
    governing_condition: str
    fiber_strains: tuple[float, ...]
    fiber_stresses_pa: tuple[float, ...]


@dataclass(frozen=True)
class BranchCriticalPoints:
    cracking: CriticalPoint | None
    yielding: CriticalPoint | None
    ultimate: CriticalPoint | None
    # The first configured material-limit point is distinct from the maximum
    # resistance attained before it.  Appended for positional compatibility.
    physical_limit: CriticalPoint | None = None


@dataclass(frozen=True)
class M5Result:
    status: str
    positive_curvature_1_per_m: tuple[float, ...] = field(default_factory=tuple)
    positive_moment_Nm: tuple[float, ...] = field(default_factory=tuple)
    negative_curvature_1_per_m: tuple[float, ...] = field(default_factory=tuple)
    negative_moment_Nm: tuple[float, ...] = field(default_factory=tuple)
    M_cr_Nm: float | None = None
    kappa_cr_1_per_m: float | None = None
    M_y_Nm: float | None = None
    kappa_y_1_per_m: float | None = None
    M_u_Nm: float | None = None
    kappa_u_1_per_m: float | None = None
    EI_eff_Nm2: float | None = None
    N_target_N: float | None = None
    analysis_width_m: float | None = None
    width_mode: str | None = None
    fiber_count: int = 0
    concrete_fiber_count: int = 0
    steel_fiber_count: int = 0
    maximum_axial_force_residual_N: float | None = None
    critical_direction_cr: str | None = None
    critical_direction_y: str | None = None
    critical_direction_u: str | None = None
    ultimate_governing_condition: str | None = None
    positive_critical_points: BranchCriticalPoints | None = None
    negative_critical_points: BranchCriticalPoints | None = None
    positive_section_points: tuple[SectionPoint, ...] = field(default_factory=tuple)
    negative_section_points: tuple[SectionPoint, ...] = field(default_factory=tuple)
    sign_convention: str = SIGN_CONVENTION
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = M5_MODEL_VERSION
    config_version: str | None = None
    rate_dependent: bool = False
    source_records: tuple = field(default_factory=tuple)
    # Appended to preserve the positional signature of the public dataclass.
    steel_rupture_evaluable: bool | None = None
    # None identifies results produced before this explicit result contract.
    result_version: str | None = None
    ultimate_status: str | None = None
    M_peak_scan_Nm: float | None = None
    kappa_peak_scan_1_per_m: float | None = None
    critical_direction_peak_scan: str | None = None

    def to_dict(self):
        from .reporting import branch_critical_summary
        return {**asdict(self), "directional_critical_summary": branch_critical_summary(self)}

    def resistance_backbone(self):
        """Return the established M5 sweep used by the existing M6 solver.

        The numerical branch arrays are intentionally preserved.  Physical
        limit points remain explicit metadata for convergence and M7 limit
        assessment; silently truncating this interpolation domain would alter
        the established M6 response contract.
        """
        if self.status != "OK":
            raise ValueError("an OK M5 result is required")
        # getattr is intentional: an old pickle can be materialized with the
        # current class while its instance dictionary lacks appended fields.
        if getattr(self, "result_version", None) != M5_RESULT_VERSION:
            raise ValueError("M5_RESULT_CONTRACT_MISMATCH")
        if getattr(self, "ultimate_status", None) != "ESTABLISHED":
            raise ValueError("M5_PHYSICAL_LIMIT_NOT_ESTABLISHED")
        positive_limit = getattr(
            self.positive_critical_points, "physical_limit", None)
        negative_limit = getattr(
            self.negative_critical_points, "physical_limit", None)
        if positive_limit is None or negative_limit is None:
            raise ValueError(
                "an ESTABLISHED M5 result requires both physical-limit points")

        def require_limit_on_branch(curvatures, moments, limit):
            candidates = [
                index for index, curvature in enumerate(curvatures)
                if math.isclose(
                    curvature, limit.curvature_1_per_m,
                    rel_tol=1.0e-12, abs_tol=1.0e-14)]
            if not candidates or not math.isclose(
                    moments[candidates[0]], limit.moment_Nm,
                    rel_tol=1.0e-12, abs_tol=1.0e-9):
                raise ValueError(
                    "physical-limit point is absent from the M-kappa branch")

        require_limit_on_branch(
            self.positive_curvature_1_per_m,
            self.positive_moment_Nm, positive_limit)
        require_limit_on_branch(
            self.negative_curvature_1_per_m,
            self.negative_moment_Nm, negative_limit)

        return ResistanceBackbone(
            negative_curvature_1_per_m=self.negative_curvature_1_per_m,
            negative_moment_Nm=self.negative_moment_Nm,
            positive_curvature_1_per_m=self.positive_curvature_1_per_m,
            positive_moment_Nm=self.positive_moment_Nm,
            kappa_y_1_per_m=self.kappa_y_1_per_m,
            kappa_u_1_per_m=self.kappa_u_1_per_m,
            rate_dependent=self.rate_dependent,
        )

    def diagnostic_scan_backbone(self):
        """Return the finite sweep for diagnostics, never an M6 backbone.

        This explicit research-only view deliberately accepts legacy result
        versions.  It strips ``kappa_u`` so callers cannot mistake a stored or
        finite sweep boundary/peak for an established physical ultimate.
        """
        if self.status != "OK":
            raise ValueError("an OK M5 result is required")
        return ResistanceBackbone(
            negative_curvature_1_per_m=self.negative_curvature_1_per_m,
            negative_moment_Nm=self.negative_moment_Nm,
            positive_curvature_1_per_m=self.positive_curvature_1_per_m,
            positive_moment_Nm=self.positive_moment_Nm,
            kappa_y_1_per_m=self.kappa_y_1_per_m,
            kappa_u_1_per_m=None,
            rate_dependent=self.rate_dependent,
        )


@dataclass(frozen=True)
class FiberConvergenceResult:
    status: str
    relative_changes: dict[str, float | None]
    tolerance: float | None
    error_code: str | None = None


@dataclass(frozen=True)
class EquilibriumSeed:
    """Only a numerical initial guess, never a section/material result."""
    curvature_1_per_m: float
    epsilon_0: float


@dataclass(frozen=True)
class SectionStateProvider:
    """Thin public adapter over M5's existing section-equilibrium solver."""

    section: RCSection
    material_model: Any
    strain_rate_provider: Any
    config: M5SolverConfig
    N_target_N: float = 0.0
    model_version: str = "M5 section-state provider 1.0"
    equilibrium_seed_points: tuple = ()
    _seed_curvatures: tuple = field(init=False, repr=False, default=())
    _seed_strains: tuple = field(init=False, repr=False, default=())

    def __post_init__(self):
        curvatures = tuple(_finite(p.curvature_1_per_m, "seed curvature") for p in self.equilibrium_seed_points)
        strains = tuple(_finite(p.epsilon_0, "seed axial strain") for p in self.equilibrium_seed_points)
        if any(b <= a for a, b in zip(curvatures, curvatures[1:])):
            raise _M5InvalidInput("equilibrium seed curvatures must increase strictly")
        object.__setattr__(self, "_seed_curvatures", curvatures)
        object.__setattr__(self, "_seed_strains", strains)

    @property
    def rate_dependent(self):
        return bool(getattr(self.material_model, "rate_dependent", True))

    def evaluate_section_state(self, *, curvature_1_per_m,
                               N_target_N=None):
        """Return the existing M5 SectionPoint at one queried curvature."""
        _validate_section(self.section)
        if not isinstance(self.material_model, MaterialModel) and not callable(
                getattr(self.material_model, "evaluate_fiber", None)):
            raise _M5InvalidInput(
                "material_model must provide the M4 evaluate_fiber interface")
        (_, _, _, lower, upper, tolerance, iterations,
         _, expansions, initial_half_width) = _validate_config(self.config)
        curvature = _finite(curvature_1_per_m, "curvature_1_per_m")
        target = _finite(
            self.N_target_N if N_target_N is None else N_target_N,
            "N_target_N")
        _rate(self.strain_rate_provider, self.section.fibers[0], 0.0,
              curvature)
        center = 0.0
        accelerated = bool(self.equilibrium_seed_points) and not self.rate_dependent
        if accelerated:
            # Interpolation supplies only a root initial guess, never stresses.
            center = _linear_query(
                self._seed_curvatures, self._seed_strains, curvature, _validated=True)
        return _solve_section_point(
            self.section, self.material_model, self.strain_rate_provider,
            curvature, target, lower, upper, tolerance, iterations,
            center=center, max_bracket_expansions=expansions,
            initial_half_width=initial_half_width,
            use_material_tangent=accelerated)


def build_rectangular_rc_section(*, thickness_m, analysis_width_m,
                                 concrete_fiber_count,
                                 concrete_parameters,
                                 reinforcement_layers=(),
                                 concrete_characteristic_lengths_m=None,
                                 width_mode="FULL_WIDTH"):
    """Discretize concrete geometrically; l_ch remains explicit configuration."""
    thickness = _positive(thickness_m, "thickness_m")
    width = _positive(analysis_width_m, "analysis_width_m")
    count = _positive_integer(concrete_fiber_count, "concrete_fiber_count")
    if not isinstance(concrete_parameters, ConcreteParameters):
        raise _M5InvalidInput(
            "concrete_parameters must be ConcreteParameters")
    if width_mode not in ("UNIT_STRIP", "FULL_WIDTH"):
        raise _M5InvalidInput("width_mode must be UNIT_STRIP or FULL_WIDTH")
    if width_mode == "UNIT_STRIP" and width != 1.0:
        raise _M5InvalidInput(
            "UNIT_STRIP requires analysis_width_m exactly 1.0")

    if concrete_characteristic_lengths_m is None:
        lengths = (None,) * count
    else:
        lengths = tuple(concrete_characteristic_lengths_m)
        if len(lengths) != count:
            raise _M5InvalidInput(
                "one characteristic length is required per concrete fiber")
        lengths = tuple(_positive(v, "characteristic_length_m")
                        for v in lengths)

    dy = thickness / count
    fibers = []
    for index in range(count):
        y = -thickness / 2.0 + (index + 0.5) * dy
        fibers.append(Fiber(
            fiber_id=f"C{index + 1}", material_type="CONCRETE",
            area_m2=width * dy, y_m=y,
            material_parameters=concrete_parameters,
            characteristic_length_m=lengths[index],
        ))

    for index, layer in enumerate(reinforcement_layers):
        if not isinstance(layer, ReinforcementLayer):
            raise _M5InvalidInput(
                "reinforcement_layers must contain ReinforcementLayer")
        y = _finite(layer.y_m, "reinforcement y_m")
        area = _positive(layer.area_m2, "reinforcement area_m2")
        if abs(y) > thickness / 2.0:
            raise _M5InvalidInput(
                "reinforcement y_m must lie within section thickness")
        if not isinstance(layer.layer_id, str) or not layer.layer_id.strip():
            raise _M5InvalidInput("reinforcement layer_id is required")
        if not isinstance(layer.material_parameters, SteelParameters):
            raise _M5InvalidInput(
                "reinforcement material must be SteelParameters")
        fibers.append(Fiber(
            fiber_id=f"S{index + 1}", material_type="STEEL",
            area_m2=area, y_m=y,
            material_parameters=layer.material_parameters,
            reinforcement_layer_id=layer.layer_id,
        ))
    if not reinforcement_layers:
        raise _M5InvalidInput("at least one reinforcement layer is required")
    return RCSection(tuple(fibers), thickness, width, width_mode)


def _validate_config(config):
    if not isinstance(config, M5SolverConfig):
        raise _M5InvalidInput("config must be M5SolverConfig")
    positive_max = _positive(
        config.positive_curvature_max_1_per_m,
        "positive_curvature_max_1_per_m")
    negative_max = _positive(
        config.negative_curvature_max_abs_1_per_m,
        "negative_curvature_max_abs_1_per_m")
    step = _positive(config.curvature_step_1_per_m,
                     "curvature_step_1_per_m")
    lower = (None if config.epsilon_0_lower is None else
             _finite(config.epsilon_0_lower, "epsilon_0_lower"))
    upper = (None if config.epsilon_0_upper is None else
             _finite(config.epsilon_0_upper, "epsilon_0_upper"))
    if (lower is None) != (upper is None):
        raise _M5InvalidInput(
            "epsilon_0 bracket must be fully specified or fully automatic")
    if lower is not None and lower >= upper:
        raise _M5InvalidInput("epsilon_0_lower must be below epsilon_0_upper")
    tolerance = _positive(config.axial_force_tolerance_N,
                          "axial_force_tolerance_N")
    iterations = _positive_integer(config.max_root_iterations,
                                    "max_root_iterations")
    if not isinstance(config.config_version, str) or not config.config_version.strip():
        raise _M5InvalidInput("config_version is required")
    epsilon_cu = config.concrete_ultimate_strain
    if epsilon_cu is not None:
        epsilon_cu = _positive(epsilon_cu, "concrete_ultimate_strain")
    expansions = _positive_integer(
        config.automatic_bracket_max_expansions,
        "automatic_bracket_max_expansions")
    initial_half_width = config.automatic_bracket_initial_half_width
    if initial_half_width is not None:
        initial_half_width = _positive(
            initial_half_width, "automatic_bracket_initial_half_width")
    return (positive_max, negative_max, step, lower, upper, tolerance,
            iterations, epsilon_cu, expansions, initial_half_width)


def _grid(maximum, step):
    values = [0.0]
    index = 1
    while index * step < maximum:
        values.append(index * step)
        index += 1
    if values[-1] != maximum:
        values.append(maximum)
    return tuple(values)


def _validate_section(section):
    if not isinstance(section, RCSection) or not section.fibers:
        raise _M5InvalidInput("section must be a nonempty RCSection")
    _positive(section.thickness_m, "section thickness_m")
    _positive(section.analysis_width_m, "section analysis_width_m")
    if section.width_mode == "UNIT_STRIP" and section.analysis_width_m != 1.0:
        raise _M5InvalidInput("UNIT_STRIP width must be 1.0 m")
    ids = set()
    for fiber in section.fibers:
        if not isinstance(fiber.fiber_id, str) or not fiber.fiber_id.strip():
            raise _M5InvalidInput("fiber_id is required")
        if fiber.fiber_id in ids:
            raise _M5InvalidInput("fiber_id values must be unique")
        ids.add(fiber.fiber_id)
        _positive(fiber.area_m2, "fiber area_m2")
        _finite(fiber.y_m, "fiber y_m")
        if fiber.material_type not in ("CONCRETE", "STEEL"):
            raise _M5InvalidInput("fiber material_type is invalid")
        if fiber.material_type == "CONCRETE":
            if fiber.characteristic_length_m is None:
                raise _M5ConfigRequired(
                    "concrete fiber characteristic lengths are not configured",
                    "LOCALIZATION_LENGTH_REQUIRED")
            _positive(fiber.characteristic_length_m,
                      "fiber characteristic_length_m")


def _rate(rate_provider, fiber, epsilon_0, curvature):
    if rate_provider is None:
        raise _M5ConfigRequired(
            "validated fiber strain-rate provider is required",
            "RATE_MODEL_REQUIRED")
    method = getattr(rate_provider, "strain_rate_s_inv", None)
    version = getattr(rate_provider, "model_version", None)
    if not callable(method) or not isinstance(version, str) or not version.strip():
        raise _M5ConfigRequired(
            "strain-rate provider must implement strain_rate_s_inv and model_version",
            "RATE_MODEL_REQUIRED")
    return _finite(method(
        fiber=fiber, epsilon_0=epsilon_0,
        curvature_1_per_m=curvature), "fiber strain rate")


def _evaluate_section(section, material_model, rate_provider,
                      epsilon_0, curvature, N_target, *, compact_states=False):
    states = []
    axial_force = 0.0
    moment = 0.0
    for fiber in section.fibers:
        strain = epsilon_0 + curvature * fiber.y_m
        rate = _rate(rate_provider, fiber, epsilon_0, curvature)
        characteristic_length = (
            fiber.characteristic_length_m
            if fiber.material_type == "CONCRETE" else None)
        response = material_model.evaluate_fiber(
            material_type=fiber.material_type,
            strain=strain,
            strain_rate_s_inv=rate,
            material_parameters=fiber.material_parameters,
            characteristic_length_m=characteristic_length,
        )
        if response.status == "CONFIG_REQUIRED":
            raise _M5ConfigRequired(
                "; ".join(response.warnings) or "M4 configuration required",
                response.error_code or "M4_CONFIG_REQUIRED")
        if response.status != "OK" or response.stress_pa is None:
            raise _M5InvalidInput(
                f"M4 failed for {fiber.fiber_id}: {response.error_code}")
        stress = _finite(response.stress_pa, "M4 stress_pa")
        force = stress * fiber.area_m2
        fiber_moment = force * fiber.y_m
        axial_force += force
        moment += fiber_moment
        yielded = False
        if fiber.material_type == "STEEL":
            dynamic_yield = response.dynamic_yield_strength_pa
            if dynamic_yield is None:
                raise _M5InvalidInput(
                    "M4 steel response lacks dynamic yield strength")
            yield_strain = dynamic_yield / fiber.material_parameters.E_s_pa
            # The material state is signed: yielding occurs in tension or
            # compression.  BranchCriticalPoints below deliberately retains
            # the established tensile-yield definition of scalar M_y.
            yielded = abs(strain) >= yield_strain
        states.append((_TrialFiberState if compact_states else FiberState)(
            fiber_id=fiber.fiber_id,
            material_type=fiber.material_type,
            area_m2=fiber.area_m2,
            y_m=fiber.y_m,
            strain=strain,
            strain_rate_s_inv=rate,
            stress_pa=stress,
            force_N=force,
            moment_Nm=fiber_moment,
            characteristic_length_m=characteristic_length,
            cracked=bool(response.cracked),
            yielded=yielded,
            ruptured=bool(response.ruptured),
            cracking_strain=response.cracking_strain,
            dynamic_yield_strength_pa=response.dynamic_yield_strength_pa,
            tangent_modulus_pa=getattr(response, "tangent_modulus_pa", None),
            rupture_evaluable=bool(getattr(
                response, "rupture_evaluable", False)),
        ))
    return axial_force, moment, tuple(states), axial_force - N_target


def _solve_section_point(*args, **kwargs):
    point = _solve_section_point_impl(*args, **kwargs)
    if isinstance(point.fiber_states, _KernelStates):
        section, model, rate, target = point.fiber_states.context
        n, m, states, residual = _evaluate_section(section, model, rate,
            point.epsilon_0, point.curvature_1_per_m, target)
        # Only canonical M4 public states leave the trial solver.
        point = replace(point, axial_force_N=n, moment_Nm=m,
                        axial_force_residual_N=residual, fiber_states=states)
        if abs(residual) > args[7]:
            return _solve_section_point(*args, **dict(kwargs, use_kernel=False))
    if point.fiber_states and type(point.fiber_states[0]) is _TrialFiberState:
        point = replace(point, fiber_states=tuple(FiberState(*s) for s in point.fiber_states))
    return point


class _KernelStates:
    def __init__(self, context, tangent, area):
        self.context = context
        self.derivative = sum(float(t)*float(a) for t,a in zip(tangent,area))


def _solve_section_point_impl(section, material_model, rate_provider, curvature,
                         N_target, lower, upper, tolerance, max_iterations,
                         *, center=0.0, max_bracket_expansions=32,
                         initial_half_width=None, use_material_tangent=False,
                         compact_states=True, use_kernel=True):
    curvature = _finite(curvature, "curvature_1_per_m")
    # Reuse exact repeated trial strains within this solve only. Unknown,
    # rate-dependent or history-dependent providers retain the original path.
    from .autoconfig import ZeroFiberStrainRateProvider
    from .m4 import StrainRateIndependentDIFProvider
    from .ufc_fixed_dif import UFCFarBendingDIF
    reuse = (type(material_model) is MaterialModel
             and type(material_model.dif_provider) in (StrainRateIndependentDIFProvider, UFCFarBendingDIF)
             and type(rate_provider) is ZeroFiberStrainRateProvider)
    trials = {}
    from .m4_trial_kernel import prepared, compiled
    kernel_data = prepared(section, material_model, rate_provider) if use_kernel and compact_states else None

    def evaluate(epsilon):
        if reuse and epsilon in trials:
            return trials[epsilon]
        if kernel_data is not None:
            n, m, stress, tangent = compiled(*kernel_data, epsilon, curvature)
            if not math.isfinite(n) or not math.isfinite(m):
                raise _M5InvalidInput('nonfinite compiled trial response')
            result = (n, m, _KernelStates((section, material_model, rate_provider, N_target),
                                         tangent, kernel_data[2]), n-N_target)
        else:
            result = _evaluate_section(section, material_model, rate_provider,
                                       epsilon, curvature, N_target, compact_states=compact_states)
        if reuse:
            trials[epsilon] = result
        return result

    if use_material_tangent and (lower is None or lower <= center <= upper):
        n, m, states, residual = evaluate(center)
        if abs(residual) <= tolerance:
            return SectionPoint(curvature, center, n, residual, m, 0, states)
    if lower is None:
        half_width = (initial_half_width if initial_half_width is not None
                      else max(1.0e-6,
                               abs(curvature) * section.thickness_m))
        lo = center - half_width
        hi = center + half_width
    else:
        lo = lower
        hi = upper
    n_lo, _, _, residual_lo = evaluate(lo)
    if abs(residual_lo) <= tolerance:
        n, m, states, residual = evaluate(lo)
        return SectionPoint(curvature, lo, n, residual, m, 0, states)
    n_hi, _, _, residual_hi = evaluate(hi)
    if abs(residual_hi) <= tolerance:
        n, m, states, residual = evaluate(hi)
        return SectionPoint(curvature, hi, n, residual, m, 0, states)
    if lower is None:
        expansion = 0
        while residual_lo * residual_hi > 0.0 and expansion < max_bracket_expansions:
            half_width *= 2.0
            lo = center - half_width
            hi = center + half_width
            _, _, _, residual_lo = evaluate(lo)
            _, _, _, residual_hi = evaluate(hi)
            expansion += 1
    if residual_lo * residual_hi > 0.0:
        raise _M5EquilibriumFailure(
            f"axial-force root bracket failed at curvature {curvature}",
            "AXIAL_EQUILIBRIUM_BRACKET_FAILURE")

    next_trial = center if lo < center < hi else (lo + hi) / 2.0
    for iteration in range(1, max_iterations + 1):
        mid = next_trial if use_material_tangent else (lo + hi) / 2.0
        n_mid, m_mid, states_mid, residual_mid = evaluate(mid)
        if abs(residual_mid) <= tolerance:
            return SectionPoint(
                curvature, mid, n_mid, residual_mid, m_mid,
                iteration, states_mid)
        if residual_lo * residual_mid <= 0.0:
            hi = mid
            residual_hi = residual_mid
        else:
            lo = mid
            residual_lo = residual_mid
        next_trial = (lo + hi) / 2.0
        if use_material_tangent and (isinstance(states_mid, _KernelStates) or all(s.tangent_modulus_pa is not None for s in states_mid)):
            derivative = (states_mid.derivative if isinstance(states_mid, _KernelStates) else
                          sum(s.tangent_modulus_pa * s.area_m2 for s in states_mid))
            if math.isfinite(derivative) and derivative != 0:
                candidate = mid - residual_mid / derivative
                if lo < candidate < hi:
                    next_trial = candidate
    raise _M5EquilibriumFailure(
        f"axial equilibrium did not converge at curvature {curvature}")


def _critical(point, fiber_id, condition):
    return CriticalPoint(
        curvature_1_per_m=point.curvature_1_per_m,
        moment_Nm=point.moment_Nm,
        axial_force_residual_N=point.axial_force_residual_N,
        governing_fiber_id=fiber_id,
        governing_condition=condition,
        fiber_strains=tuple(state.strain for state in point.fiber_states),
        fiber_stresses_pa=tuple(state.stress_pa for state in point.fiber_states),
    )


def _branch_analysis(points_outward, concrete_ultimate_strain, *,
                     limits_configured=None):
    cracking = None
    yielding = None
    first_limit_index = None
    first_limit_condition = None
    first_limit_fiber = None
    for index, point in enumerate(points_outward):
        if cracking is None:
            cracked = next((s for s in point.fiber_states
                            if s.material_type == "CONCRETE" and s.cracked), None)
            if cracked is not None:
                cracking = _critical(point, cracked.fiber_id,
                                     "FIRST_CONCRETE_TENSILE_CRACKING")
        if yielding is None:
            yielded = next((s for s in point.fiber_states
                            if (s.material_type == "STEEL" and s.yielded
                                and s.strain >= 0.0)), None)
            if yielded is not None:
                yielding = _critical(point, yielded.fiber_id,
                                     "FIRST_STEEL_YIELD")
        ruptured = next((s for s in point.fiber_states
                         if s.material_type == "STEEL" and s.ruptured), None)
        crushed = None
        if concrete_ultimate_strain is not None:
            crushed = next((s for s in point.fiber_states
                            if s.material_type == "CONCRETE"
                            and s.strain <= -concrete_ultimate_strain), None)
        if first_limit_index is None and (ruptured is not None or crushed is not None):
            first_limit_index = index
            if ruptured is not None and crushed is not None:
                first_limit_condition = (
                    "STEEL_RUPTURE_AND_CONCRETE_STRAIN_LIMIT")
                first_limit_fiber = f"{ruptured.fiber_id},{crushed.fiber_id}"
            elif ruptured is not None:
                first_limit_condition = "STEEL_RUPTURE_LIMIT"
                first_limit_fiber = ruptured.fiber_id
            else:
                first_limit_condition = "CONCRETE_STRAIN_LIMIT"
                first_limit_fiber = crushed.fiber_id
            break

    end = first_limit_index if first_limit_index is not None else len(points_outward) - 1
    eligible = points_outward[:end + 1]
    maximum_index = max(range(len(eligible)),
                        key=lambda i: abs(eligible[i].moment_Nm))
    scan_maximum_index = max(
        range(len(points_outward)),
        key=lambda i: abs(points_outward[i].moment_Nm))
    scan_condition = (
        "FINITE_SWEEP_BOUNDARY_MAXIMUM"
        if scan_maximum_index in (0, len(points_outward) - 1)
        else "FINITE_SWEEP_INTERIOR_MAXIMUM")
    scan_peak = _critical(
        points_outward[scan_maximum_index], None, scan_condition)
    physical_limit = (
        _critical(points_outward[first_limit_index], first_limit_fiber,
                  first_limit_condition)
        if first_limit_index is not None else None)

    if limits_configured is None:
        steel_states = tuple(
            state for point in points_outward for state in point.fiber_states
            if state.material_type == "STEEL")
        limits_configured = (
            concrete_ultimate_strain is not None
            and bool(steel_states)
            and all(getattr(state, "rupture_evaluable", False)
                    for state in steel_states))

    ultimate = None
    if limits_configured and first_limit_index is not None:
        if maximum_index == end:
            ultimate = _critical(
                eligible[maximum_index], first_limit_fiber,
                first_limit_condition)
        else:
            ultimate = _critical(
                eligible[maximum_index], None,
                "MAXIMUM_SECTION_RESISTANCE_BEFORE_"
                + first_limit_condition)
    return (BranchCriticalPoints(
        cracking, yielding, ultimate, physical_limit), scan_peak,
        first_limit_index is not None)


def _branch_critical(points_outward, concrete_ultimate_strain):
    """Backward-compatible critical-point view for one signed branch."""
    return _branch_analysis(points_outward, concrete_ultimate_strain)[0]


def _governing(positive_point, negative_point):
    if positive_point is None and negative_point is None:
        return None, None
    if positive_point is None:
        return negative_point, "NEGATIVE"
    if negative_point is None:
        return positive_point, "POSITIVE"
    positive_capacity = abs(positive_point.moment_Nm)
    negative_capacity = abs(negative_point.moment_Nm)
    if math.isclose(positive_capacity, negative_capacity,
                    rel_tol=1.0e-10, abs_tol=1.0e-9):
        return positive_point, "POSITIVE"
    if positive_capacity < negative_capacity:
        return positive_point, "POSITIVE"
    return negative_point, "NEGATIVE"


def _maximum_directional(positive_point, negative_point):
    """Return the signed point with the largest absolute scan response."""
    if positive_point is None and negative_point is None:
        return None, None
    if negative_point is None:
        return positive_point, "POSITIVE"
    if positive_point is None:
        return negative_point, "NEGATIVE"
    if abs(positive_point.moment_Nm) >= abs(negative_point.moment_Nm):
        return positive_point, "POSITIVE"
    return negative_point, "NEGATIVE"


def generate_moment_curvature(*, section, material_model,
                              strain_rate_provider, config,
                              N_target_N=0.0):
    """Generate independently solved positive and negative M-kappa curves."""
    base_audit = {"result_version": M5_RESULT_VERSION}
    try:
        _validate_section(section)
        if not isinstance(material_model, MaterialModel) and not callable(
                getattr(material_model, "evaluate_fiber", None)):
            raise _M5InvalidInput(
                "material_model must provide the M4 evaluate_fiber interface")
        (positive_max, negative_max, step, lower, upper, tolerance,
         iterations, epsilon_cu, expansions, initial_half_width) = (
            _validate_config(config))
        N_target = _finite(N_target_N, "N_target_N")
        # Validate the rate contract before entering repeated root evaluations.
        _rate(strain_rate_provider, section.fibers[0], 0.0, 0.0)
        steel_fibers = tuple(
            fiber for fiber in section.fibers
            if fiber.material_type == "STEEL")
        steel_rupture_evaluable = bool(steel_fibers) and all(
            getattr(fiber.material_parameters, "epsilon_su", None) is not None
            for fiber in steel_fibers)
        base_audit.update(
            N_target_N=N_target,
            analysis_width_m=section.analysis_width_m,
            width_mode=section.width_mode,
            fiber_count=len(section.fibers),
            concrete_fiber_count=section.concrete_fiber_count,
            steel_fiber_count=section.steel_fiber_count,
            steel_rupture_evaluable=steel_rupture_evaluable,
            config_version=config.config_version,
            rate_dependent=bool(
                getattr(material_model, "rate_dependent", True)),
            source_records=source_records(
                "M5_FIBER_CONVERGENCE", "M5_CURVATURE_CONVERGENCE"),
        )

        positive_grid = _grid(positive_max, step)
        event_tolerance = config.event_curvature_tolerance_1_per_m
        if event_tolerance is not None:
            event_tolerance = _positive(event_tolerance, "event_curvature_tolerance_1_per_m")
        negative_outward_grid = tuple(-value for value in
                                      _grid(negative_max, step))

        def solve_outward(grid):
            points = []
            center = 0.0
            for curvature in grid:
                point = _solve_section_point(
                    section, material_model, strain_rate_provider, curvature,
                    N_target, lower, upper, tolerance, iterations,
                    center=center, max_bracket_expansions=expansions,
                    initial_half_width=initial_half_width)
                points.append(point)
                center = point.epsilon_0
            # Optional numerical localization of first cracking/tensile yield.
            # Every inserted point uses the same axial equilibrium and M4 laws.
            # Keep the event-side point, so the original event definition holds.
            if event_tolerance is not None:
                inserted = []
                for attribute, material in (("cracked", "CONCRETE"),
                                             ("tensile_yield", "STEEL"),
                                             ("ruptured", "STEEL"),
                                             ("compression_limit", "CONCRETE")):
                    def reached(point):
                        if attribute == "compression_limit":
                            return epsilon_cu is not None and any(
                                s.material_type == "CONCRETE" and s.strain <= -epsilon_cu
                                for s in point.fiber_states)
                        if attribute == "tensile_yield":
                            return any(
                                s.material_type == "STEEL" and s.yielded
                                and s.strain >= 0.0
                                for s in point.fiber_states)
                        return any(s.material_type == material and getattr(s, attribute)
                                   for s in point.fiber_states)
                    for left, right in zip(points, points[1:]):
                        if not reached(left) and reached(right):
                            for _ in range(iterations):
                                if abs(right.curvature_1_per_m - left.curvature_1_per_m) <= event_tolerance:
                                    break
                                middle = _solve_section_point(
                                    section, material_model, strain_rate_provider,
                                    (left.curvature_1_per_m + right.curvature_1_per_m) / 2,
                                    N_target, lower, upper, tolerance, iterations,
                                    center=(left.epsilon_0 + right.epsilon_0) / 2,
                                    max_bracket_expansions=expansions,
                                    initial_half_width=initial_half_width)
                                if reached(middle):
                                    right = middle
                                else:
                                    left = middle
                            else:
                                raise _M5EquilibriumFailure("event curvature localization did not converge")
                            inserted.append(right)
                            break
                by_curvature = {p.curvature_1_per_m: p for p in points + inserted}
                points = sorted(by_curvature.values(), key=lambda p: abs(p.curvature_1_per_m))
                # Shared coarse bins can falsely suggest convergence of kappa_u.
                # Locate the actual local maximum by querying unchanged M4/M5
                # equilibrium inside its neighbouring curvature bracket.
                eligible = []
                for point in points:
                    eligible.append(point)
                    if any(s.ruptured or (epsilon_cu is not None
                           and s.material_type == "CONCRETE"
                           and s.strain <= -epsilon_cu) for s in point.fiber_states):
                        break
                peak = max(range(len(eligible)), key=lambda i: abs(eligible[i].moment_Nm))
                if 0 < peak < len(eligible)-1:
                    from scipy.optimize import minimize_scalar
                    bounds = sorted((eligible[peak-1].curvature_1_per_m,
                                     eligible[peak+1].curvature_1_per_m))
                    def query_peak(curvature):
                        return _solve_section_point(
                            section, material_model, strain_rate_provider, curvature,
                            N_target, lower, upper, tolerance, iterations,
                            center=eligible[peak].epsilon_0,
                            max_bracket_expansions=expansions,
                            initial_half_width=initial_half_width)
                    optimum = minimize_scalar(lambda k: -abs(query_peak(k).moment_Nm),
                        bounds=bounds, method="bounded",
                        options={"xatol": event_tolerance, "maxiter": iterations})
                    if not optimum.success:
                        raise _M5EquilibriumFailure("maximum-moment curvature localization did not converge")
                    peak_point = query_peak(optimum.x)
                    points.append(peak_point)
                    points.sort(key=lambda p: abs(p.curvature_1_per_m))
            return tuple(points)

        positive_points = solve_outward(positive_grid)
        negative_outward_points = solve_outward(negative_outward_grid)
        negative_points = tuple(reversed(negative_outward_points))

        limits_configured = epsilon_cu is not None and steel_rupture_evaluable
        (positive_critical, positive_scan_peak,
         positive_limit_reached) = _branch_analysis(
             positive_points, epsilon_cu,
             limits_configured=limits_configured)
        (negative_critical, negative_scan_peak,
         negative_limit_reached) = _branch_analysis(
             negative_outward_points, epsilon_cu,
             limits_configured=limits_configured)
        cracking, direction_cr = _governing(
            positive_critical.cracking, negative_critical.cracking)
        yielding, direction_y = _governing(
            positive_critical.yielding, negative_critical.yielding)
        scan_peak, direction_scan_peak = _maximum_directional(
            positive_scan_peak, negative_scan_peak)
        if not limits_configured:
            ultimate_status = "LIMIT_CONFIGURATION_INCOMPLETE"
        elif positive_limit_reached and negative_limit_reached:
            ultimate_status = "ESTABLISHED"
        elif positive_limit_reached or negative_limit_reached:
            ultimate_status = "PARTIAL_DIRECTIONAL_REACH"
        else:
            ultimate_status = "NOT_REACHED_WITHIN_CONFIGURED_SWEEP"
        if ultimate_status == "ESTABLISHED":
            ultimate, direction_u = _governing(
                positive_critical.ultimate, negative_critical.ultimate)
        else:
            ultimate, direction_u = None, None

        positive_near = positive_points[1]
        negative_near = negative_points[-2]
        EI_eff = ((positive_near.moment_Nm - negative_near.moment_Nm)
                  / (positive_near.curvature_1_per_m
                     - negative_near.curvature_1_per_m))
        residual = max(abs(point.axial_force_residual_N)
                       for point in positive_points + negative_points)
        warnings = []
        if epsilon_cu is None:
            warnings.append("CONCRETE_ULTIMATE_STRAIN_SOURCE_REQUIRED")
        if not steel_rupture_evaluable:
            warnings.append("STEEL_RUPTURE_STRAIN_NOT_CONFIGURED")
        if ultimate_status == "LIMIT_CONFIGURATION_INCOMPLETE":
            warnings.append("ULTIMATE_LIMIT_CONFIGURATION_INCOMPLETE")
        elif ultimate_status == "PARTIAL_DIRECTIONAL_REACH":
            warnings.append("ULTIMATE_REACHED_IN_ONE_DIRECTION_ONLY")
        elif ultimate_status == "NOT_REACHED_WITHIN_CONFIGURED_SWEEP":
            warnings.append("ULTIMATE_NOT_REACHED_WITHIN_CONFIGURED_SWEEP")
        return M5Result(
            status="OK",
            positive_curvature_1_per_m=tuple(
                p.curvature_1_per_m for p in positive_points),
            positive_moment_Nm=tuple(p.moment_Nm for p in positive_points),
            negative_curvature_1_per_m=tuple(
                p.curvature_1_per_m for p in negative_points),
            negative_moment_Nm=tuple(p.moment_Nm for p in negative_points),
            M_cr_Nm=cracking.moment_Nm if cracking else None,
            kappa_cr_1_per_m=(
                cracking.curvature_1_per_m if cracking else None),
            M_y_Nm=yielding.moment_Nm if yielding else None,
            kappa_y_1_per_m=(
                yielding.curvature_1_per_m if yielding else None),
            M_u_Nm=ultimate.moment_Nm if ultimate else None,
            kappa_u_1_per_m=(
                ultimate.curvature_1_per_m if ultimate else None),
            EI_eff_Nm2=EI_eff,
            maximum_axial_force_residual_N=residual,
            critical_direction_cr=direction_cr,
            critical_direction_y=direction_y,
            critical_direction_u=direction_u,
            ultimate_governing_condition=(
                ultimate.governing_condition if ultimate else None),
            positive_critical_points=positive_critical,
            negative_critical_points=negative_critical,
            positive_section_points=positive_points,
            negative_section_points=negative_points,
            warnings=tuple(warnings),
            ultimate_status=ultimate_status,
            M_peak_scan_Nm=scan_peak.moment_Nm,
            kappa_peak_scan_1_per_m=scan_peak.curvature_1_per_m,
            critical_direction_peak_scan=direction_scan_peak,
            **base_audit,
        )
    except _M5ConfigRequired as exc:
        return M5Result(
            status="CONFIG_REQUIRED", error_code=exc.code,
            warnings=(str(exc),), **base_audit)
    except _M5InvalidInput as exc:
        return M5Result(
            status="INVALID_INPUT", error_code="INVALID_INPUT",
            warnings=(str(exc),), **base_audit)
    except _M5EquilibriumFailure as exc:
        return M5Result(
            status="SECTION_EQUILIBRIUM_NON_CONVERGENCE",
            error_code=exc.code,
            warnings=(str(exc),), **base_audit)
    except (ArithmeticError, OverflowError) as exc:
        return M5Result(
            status="NUMERICAL_FAILURE", error_code="NUMERICAL_FAILURE",
            warnings=(str(exc),), **base_audit)


def cantilever_phi(z_m, height_m):
    z = _finite(z_m, "z_m")
    height = _positive(height_m, "height_m")
    if z < 0.0 or z > height:
        raise ValueError("z_m must lie in [0, height_m]")
    return z**2 * (6.0 * height**2 - 4.0 * height * z + z**2) / (
        3.0 * height**4)


def cantilever_phi_dd(z_m, height_m):
    z = _finite(z_m, "z_m")
    height = _positive(height_m, "height_m")
    if z < 0.0 or z > height:
        raise ValueError("z_m must lie in [0, height_m]")
    return 4.0 * (height - z)**2 / height**4


def base_curvature_1_per_m(displacement_m, height_m):
    displacement = _finite(displacement_m, "displacement_m")
    height = _positive(height_m, "height_m")
    return 4.0 * displacement / height**2


@dataclass(frozen=True)
class ResistanceBackbone:
    """M-kappa-only bridge; deliberately contains no fibers or stresses."""

    negative_curvature_1_per_m: tuple[float, ...]
    negative_moment_Nm: tuple[float, ...]
    positive_curvature_1_per_m: tuple[float, ...]
    positive_moment_Nm: tuple[float, ...]
    kappa_y_1_per_m: float | None = None
    kappa_u_1_per_m: float | None = None
    rate_dependent: bool = False

    def __post_init__(self):
        # Freeze and validate once; scanning an unchanged branch at every
        # Gauss point makes long Newmark histories unnecessarily quadratic.
        for prefix in ("negative", "positive"):
            x_name, y_name = prefix+"_curvature_1_per_m", prefix+"_moment_Nm"
            x, y = tuple(getattr(self, x_name)), tuple(getattr(self, y_name))
            if len(x) < 2 or len(x) != len(y):
                raise ValueError("a valid M-kappa branch is required")
            if not all(math.isfinite(v) for v in x+y) or any(b <= a for a, b in zip(x, x[1:])):
                raise ValueError("finite values and strictly increasing curvature are required")
            object.__setattr__(self, x_name, x)
            object.__setattr__(self, y_name, y)

    def moment_Nm(self, curvature_1_per_m):
        curvature = _finite(curvature_1_per_m, "curvature_1_per_m")
        if curvature >= 0.0:
            return _linear_query(
                self.positive_curvature_1_per_m,
                self.positive_moment_Nm, curvature, _validated=True)
        return _linear_query(
            self.negative_curvature_1_per_m,
            self.negative_moment_Nm, curvature, _validated=True)

    def generalized_resistance_N(self, *, displacement_m, height_m,
                                 integration_segments):
        displacement = _finite(displacement_m, "displacement_m")
        height = _positive(height_m, "height_m")
        segments = _positive_integer(integration_segments,
                                     "integration_segments")
        dz = height / segments
        total = 0.0
        # Composite three-point Gauss-Legendre integration.  The linear
        # consistency integrand is quartic in z and is integrated exactly by
        # this numerical rule, while the segment count remains configurable.
        node = math.sqrt(3.0 / 5.0)
        nodes = (-node, 0.0, node)
        weights = (5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0)
        for segment in range(segments):
            midpoint = (segment + 0.5) * dz
            half = dz / 2.0
            for local_node, weight in zip(nodes, weights):
                z = midpoint + half * local_node
                phi_dd = cantilever_phi_dd(z, height)
                curvature = displacement * phi_dd
                total += weight * self.moment_Nm(curvature) * phi_dd * half
        return total

    def generalized_tangent_N_per_m(self, *, displacement_m, height_m,
                                    integration_segments):
        """Piecewise-analytical dR/du integrated over the assumed shape."""
        displacement = _finite(displacement_m, "displacement_m")
        height = _positive(height_m, "height_m")
        segments = _positive_integer(integration_segments,
                                     "integration_segments")
        dz = height / segments
        node = math.sqrt(3.0 / 5.0)
        nodes = (-node, 0.0, node)
        weights = (5.0 / 9.0, 8.0 / 9.0, 5.0 / 9.0)
        total = 0.0
        for segment in range(segments):
            midpoint = (segment + 0.5) * dz
            half = dz / 2.0
            for local_node, weight in zip(nodes, weights):
                z = midpoint + half * local_node
                phi_dd = cantilever_phi_dd(z, height)
                curvature = displacement * phi_dd
                slope = self.moment_tangent_Nm2(curvature)
                total += weight * slope * phi_dd**2 * half
        return total

    def moment_tangent_Nm2(self, curvature_1_per_m):
        curvature = _finite(curvature_1_per_m, "curvature_1_per_m")
        if curvature >= 0.0:
            x_values = self.positive_curvature_1_per_m
            y_values = self.positive_moment_Nm
        else:
            x_values = self.negative_curvature_1_per_m
            y_values = self.negative_moment_Nm
        if len(x_values) != len(y_values) or len(x_values) < 2:
            raise ValueError("a valid M-kappa branch is required")
        index = bisect_left(x_values, curvature)
        if index <= 0:
            index = 1
        elif index >= len(x_values):
            index = len(x_values) - 1
        return ((y_values[index] - y_values[index - 1]) /
                (x_values[index] - x_values[index - 1]))

    def critical_displacements_m(self, height_m):
        height = _positive(height_m, "height_m")
        return {
            "u_y_m": (self.kappa_y_1_per_m * height**2 / 4.0
                      if self.kappa_y_1_per_m is not None else None),
            "u_u_m": (self.kappa_u_1_per_m * height**2 / 4.0
                      if self.kappa_u_1_per_m is not None else None),
        }


def _linear_query(x_values, y_values, x, *, _validated=False):
    if len(x_values) != len(y_values) or len(x_values) < 2:
        raise ValueError("a valid M-kappa branch is required")
    if not _validated and any(b <= a for a, b in zip(x_values, x_values[1:])):
        raise ValueError("curvature branch must be strictly increasing")
    if x < x_values[0] or x > x_values[-1]:
        raise ValueError("curvature is outside the M-kappa backbone")
    index = bisect_left(x_values, x)
    if index < len(x_values) and x_values[index] == x:
        return y_values[index]
    x0, x1 = x_values[index - 1], x_values[index]
    y0, y1 = y_values[index - 1], y_values[index]
    ratio = (x - x0) / (x1 - x0)
    return y0 + ratio * (y1 - y0)


def compare_fiber_convergence(coarse_result, fine_result, tolerance=None):
    if coarse_result.status != "OK" or fine_result.status != "OK":
        raise ValueError("two OK M5 results are required")
    metrics = {
        "M_cr": (coarse_result.M_cr_Nm, fine_result.M_cr_Nm),
        "M_y": (coarse_result.M_y_Nm, fine_result.M_y_Nm),
        "M_u": (coarse_result.M_u_Nm, fine_result.M_u_Nm),
        "kappa_cr": (coarse_result.kappa_cr_1_per_m,
                     fine_result.kappa_cr_1_per_m),
        "kappa_y": (coarse_result.kappa_y_1_per_m,
                    fine_result.kappa_y_1_per_m),
        "kappa_u": (coarse_result.kappa_u_1_per_m,
                    fine_result.kappa_u_1_per_m),
        "EI_eff": (coarse_result.EI_eff_Nm2, fine_result.EI_eff_Nm2),
    }
    for direction in ("positive", "negative"):
        coarse_points = getattr(
            coarse_result, direction + "_critical_points", None)
        fine_points = getattr(
            fine_result, direction + "_critical_points", None)
        coarse_limit = getattr(coarse_points, "physical_limit", None)
        fine_limit = getattr(fine_points, "physical_limit", None)
        metrics["M_physical_limit_" + direction] = (
            getattr(coarse_limit, "moment_Nm", None),
            getattr(fine_limit, "moment_Nm", None))
        metrics["kappa_physical_limit_" + direction] = (
            getattr(coarse_limit, "curvature_1_per_m", None),
            getattr(fine_limit, "curvature_1_per_m", None))
    changes = {}
    for name, (coarse, fine) in metrics.items():
        if coarse is None or fine is None:
            changes[name] = None
        else:
            coarse_magnitude = abs(coarse)
            fine_magnitude = abs(fine)
            changes[name] = (abs(fine_magnitude - coarse_magnitude)
                             / fine_magnitude if fine_magnitude > 0.0
                             else abs(fine_magnitude - coarse_magnitude))
    if (getattr(coarse_result, "ultimate_status", None) != "ESTABLISHED"
            or getattr(fine_result, "ultimate_status", None) != "ESTABLISHED"):
        return FiberConvergenceResult(
            status="CONFIG_REQUIRED", relative_changes=changes,
            tolerance=tolerance,
            error_code="M5_PHYSICAL_LIMIT_NOT_ESTABLISHED")
    if any(value is None for value in changes.values()):
        return FiberConvergenceResult(
            status="CONFIG_REQUIRED", relative_changes=changes,
            tolerance=tolerance,
            error_code="INCOMPLETE_CONVERGENCE_METRICS")
    if tolerance is None:
        return FiberConvergenceResult(
            status="CONFIG_REQUIRED", relative_changes=changes,
            tolerance=None,
            error_code="CONVERGENCE_TOLERANCE_NOT_CONFIGURED")
    tolerance_value = _positive(tolerance, "convergence tolerance")
    return FiberConvergenceResult(
        status=("PASS" if max(changes.values()) <= tolerance_value
                else "FAIL"),
        relative_changes=changes,
        tolerance=tolerance_value,
    )
