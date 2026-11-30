"""M3 POINTWISE normal-incidence reflected wall pressure."""

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math


DEFAULT_REFLECTION_MODE = "POINTWISE"
M3_MODEL_VERSION = "M3 pointwise normal-incidence reflection 1.0"


def _positive(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite and positive")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite and positive") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return number


def _history(values, name, *, nonnegative=False):
    if isinstance(values, (str, bytes)):
        raise ValueError(f"{name} must be a numerical sequence")
    try:
        raw_values = tuple(values)
        if any(isinstance(v, bool) for v in raw_values):
            raise ValueError(f"{name} must be a finite numerical sequence")
        result = tuple(float(v) for v in raw_values)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite numerical sequence") from exc
    if not result or not all(math.isfinite(v) for v in result):
        raise ValueError(f"{name} must be a nonempty finite numerical sequence")
    if nonnegative and any(v < 0 for v in result):
        raise ValueError(f"{name} violates the positive-phase contract")
    return result


def reflected_pressure(incident_pressure_pa, ambient_pressure_pa):
    """Apply the specified normal-incidence relation to one time sample."""
    p0 = _positive(ambient_pressure_pa, "ambient_pressure_pa")
    if isinstance(incident_pressure_pa, bool):
        raise ValueError("incident_pressure_pa must be finite and nonnegative")
    p = float(incident_pressure_pa)
    if not math.isfinite(p) or p < 0:
        raise ValueError("incident_pressure_pa must be finite and nonnegative")
    return 2.0 * p * (7.0 * p0 + 4.0 * p) / (7.0 * p0 + p)


@dataclass(frozen=True)
class M3Result:
    status: str
    time_s: tuple[float, ...] = field(default_factory=tuple)
    incident_pressure_pa: tuple[float, ...] = field(default_factory=tuple)
    reflected_pressure_pa: tuple[float, ...] = field(default_factory=tuple)
    wall_pressure_pa: tuple[float, ...] = field(default_factory=tuple)
    ambient_pressure_pa: float | None = None
    wall_width_m: float | None = None
    wall_height_m: float | None = None
    reflection_mode: str = DEFAULT_REFLECTION_MODE
    V_base_N: tuple[float, ...] = field(default_factory=tuple)
    M_base_Nm: tuple[float, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = M3_MODEL_VERSION
    config_version: str | None = None

    def to_dict(self):
        return asdict(self)


def evaluate_m3(time_s, incident_pressure_pa, ambient_pressure_pa,
                wall_width_m, wall_height_m,
                reflection_mode=DEFAULT_REFLECTION_MODE):
    """Convert the complete incident history and calculate actual wall resultants."""
    try:
        if reflection_mode != DEFAULT_REFLECTION_MODE:
            return M3Result(
                status="CONFIG_REQUIRED", reflection_mode=str(reflection_mode),
                error_code="REFLECTION_MODE_NOT_CONFIGURED",
                warnings=("Only the specified POINTWISE mode is configured",))
        time = _history(time_s, "time_s")
        incident = _history(incident_pressure_pa, "incident_pressure_pa",
                            nonnegative=True)
        if len(time) != len(incident):
            raise ValueError("time_s and incident_pressure_pa lengths must match")
        if any(b <= a for a, b in zip(time, time[1:])):
            raise ValueError("time_s must be strictly increasing")
        p0 = _positive(ambient_pressure_pa, "ambient_pressure_pa")
        width = _positive(wall_width_m, "wall_width_m")
        height = _positive(wall_height_m, "wall_height_m")
        reflected = tuple(reflected_pressure(p, p0) for p in incident)
        if not all(math.isfinite(p) and p >= 0 for p in reflected):
            raise ArithmeticError("reflected pressure is not finite and nonnegative")
        # Uniform height-pressure baseline: p_wall(t) equals p_reflected(t).
        wall = reflected
        shear = tuple(p * width * height for p in wall)
        moment = tuple(p * width * height**2 / 2.0 for p in wall)
        config = {"ambient_pressure_pa": p0, "wall_width_m": width,
                  "wall_height_m": height, "reflection_mode": reflection_mode}
        version = "sha256:" + hashlib.sha256(
            json.dumps(config, sort_keys=True).encode()).hexdigest()
        return M3Result(
            status="OK", time_s=time, incident_pressure_pa=incident,
            reflected_pressure_pa=reflected, wall_pressure_pa=wall,
            ambient_pressure_pa=p0, wall_width_m=width, wall_height_m=height,
            reflection_mode=reflection_mode, V_base_N=shear,
            M_base_Nm=moment, config_version=version)
    except ValueError as exc:
        return M3Result(status="INVALID_INPUT", error_code="INVALID_INPUT",
                        warnings=(str(exc),), reflection_mode=str(reflection_mode))
    except (ArithmeticError, OverflowError) as exc:
        return M3Result(status="NUMERICAL_FAILURE",
                        error_code="REFLECTION_CALCULATION_FAILED",
                        warnings=(str(exc),), reflection_mode=str(reflection_mode))


def evaluate_from_m2(m2_result, ambient_pressure_pa, wall_width_m,
                     wall_height_m, reflection_mode=DEFAULT_REFLECTION_MODE):
    """Read only M2's full-history contract; do not reconstruct its pulse."""
    get = m2_result.get if isinstance(m2_result, dict) else lambda k, d=None: getattr(m2_result, k, d)
    if get("status") != "OK" or not get("can_run_m3", False):
        return M3Result(status="INVALID_INPUT", error_code="M2_NOT_READY",
                        warnings=("M2 must be OK with can_run_m3=true",))
    return evaluate_m3(get("time_s"), get("incident_pressure_pa"),
                       ambient_pressure_pa, wall_width_m, wall_height_m,
                       reflection_mode)
