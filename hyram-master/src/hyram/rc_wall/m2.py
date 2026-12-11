"""M2 Duvall-type local incident pressure-time generator."""

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math


DEFAULT_SHAPE_RATIO_R = 1.5
TAIL_LIMIT = 1.0e-4
PEAK_ERROR_LIMIT = 0.005
IMPULSE_ERROR_LIMIT = 0.01
MAX_REFINED_TIME_STEPS = 100_000
M2_MODEL_VERSION = "M2 Duvall 1.0"


def _positive(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite and positive")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite and positive") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")
    return value


@dataclass(frozen=True)
class M2Result:
    status: str
    time_s: tuple[float, ...] = field(default_factory=tuple)
    incident_pressure_pa: tuple[float, ...] = field(default_factory=tuple)
    incident_peak_pa: float | None = None
    positive_impulse_pa_s: float | None = None
    shape_ratio_r: float | None = None
    peak_time_s: float | None = None
    alpha_s_inv: float | None = None
    beta_s_inv: float | None = None
    xi: float | None = None
    calculated_peak_pa: float | None = None
    calculated_impulse_pa_s: float | None = None
    peak_error: float | None = None
    impulse_error: float | None = None
    tail_ratio: float | None = None
    can_run_m3: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = M2_MODEL_VERSION
    config_version: str | None = None
    time_step_s: float | None = None
    end_time_s: float | None = None
    number_of_time_steps: int = 0

    def to_dict(self):
        return asdict(self)

    def to_m3_inputs(self):
        if not self.can_run_m3 or self.status != "OK":
            raise ValueError("M2 result cannot proceed to M3")
        return {"time_s": self.time_s,
                "incident_pressure_pa": self.incident_pressure_pa}


def _configuration_version(r, dt):
    config = {"shape_ratio_r": r, "time_step_s": dt,
              "tail_limit": TAIL_LIMIT, "peak_error_limit": PEAK_ERROR_LIMIT,
              "impulse_error_limit": IMPULSE_ERROR_LIMIT}
    return "sha256:" + hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def _trapezoid(values, time):
    return sum((values[i] + values[i - 1]) * (time[i] - time[i - 1]) * 0.5
               for i in range(1, len(time)))


def _duvall_scale(shape_ratio):
    delta = shape_ratio - 1.0
    return math.exp(math.log(shape_ratio) / delta) * shape_ratio / delta


def generate_duvall(incident_peak_pa, positive_impulse_pa_s, *,
                     shape_ratio_r=DEFAULT_SHAPE_RATIO_R, time_step_s=None,
                     fixed_duvall_amplitude=False):
    """Generate a pulse and optionally keep its reference amplitude fixed.

    With a fixed amplitude, incident_peak_pa is the peak used to establish
    the amplitude at DEFAULT_SHAPE_RATIO_R. The result records the applied
    peak at shape_ratio_r and retains the requested positive impulse.
    """
    audit = {}
    try:
        peak = _positive(incident_peak_pa, "incident_peak_pa")
        impulse = _positive(positive_impulse_pa_s, "positive_impulse_pa_s")
        r = _positive(shape_ratio_r, "shape_ratio_r")
        if r <= 1:
            raise ValueError("shape_ratio_r must be greater than one")
        if time_step_s is None:
            return M2Result(
                status="CONFIG_REQUIRED", incident_peak_pa=peak,
                positive_impulse_pa_s=impulse, shape_ratio_r=r,
                error_code="MISSING_TIME_STEP_S",
                warnings=("time_step_s must be supplied by the user or solver configuration",))
        dt = _positive(time_step_s, "time_step_s")

        delta = r - 1.0
        xi = _duvall_scale(r)
        if fixed_duvall_amplitude:
            peak *= _duvall_scale(DEFAULT_SHAPE_RATIO_R) / xi
        alpha = peak * xi * delta / (r * impulse)
        beta = r * alpha
        peak_time = math.log(r) / (alpha * delta)
        end_bound = math.nextafter((math.log(xi) - math.log(TAIL_LIMIT)) / alpha,
                                   math.inf)
        if not all(math.isfinite(v) and v > 0 for v in
                   (xi, alpha, beta, peak_time, end_bound)):
            raise ArithmeticError("non-finite Duvall parameter")
        if fixed_duvall_amplitude:
            dt = min(dt, peak_time / 20.0)
            if end_bound / dt > MAX_REFINED_TIME_STEPS:
                return M2Result(
                    status="INVALID_INPUT", error_code="EXCESSIVE_PRESSURE_SAMPLES",
                    warnings=("The sensitivity pulse requires too many pressure samples at this resolution",))
        config_version = _configuration_version(r, dt)
        audit.update(incident_peak_pa=peak, positive_impulse_pa_s=impulse,
                     shape_ratio_r=r, config_version=config_version, xi=xi,
                     alpha_s_inv=alpha, beta_s_inv=beta, peak_time_s=peak_time)

        steps = math.ceil(end_bound / dt)
        time = [i * dt for i in range(steps + 1)]
        pressure = [peak * xi * math.exp(-alpha * t) *
                    (-math.expm1(-(beta - alpha) * t)) for t in time]
        if not all(math.isfinite(v) and v >= 0 for v in pressure):
            raise ArithmeticError("generated history is not finite and nonnegative")
        calculated_peak = max(pressure)
        calculated_impulse = _trapezoid(pressure, time)
        peak_error = abs(calculated_peak - peak) / peak
        impulse_error = abs(calculated_impulse - impulse) / impulse
        tail_ratio = pressure[-1] / peak
        audit.update(time_s=tuple(time), incident_pressure_pa=tuple(pressure),
                     calculated_peak_pa=calculated_peak,
                     calculated_impulse_pa_s=calculated_impulse,
                     peak_error=peak_error, impulse_error=impulse_error,
                     tail_ratio=tail_ratio, time_step_s=dt,
                     end_time_s=time[-1], number_of_time_steps=len(time) - 1)
        failures = []
        if peak_error > PEAK_ERROR_LIMIT:
            failures.append("PEAK_RESOLUTION_FAILED")
        if impulse_error > IMPULSE_ERROR_LIMIT:
            failures.append("IMPULSE_RESOLUTION_FAILED")
        if tail_ratio > TAIL_LIMIT:
            failures.append("TAIL_CUTOFF_FAILED")
        if failures:
            return M2Result(status="VALIDATION_FAILED", error_code=failures[0],
                            warnings=(", ".join(failures),), **audit)
        return M2Result(status="OK", can_run_m3=True, **audit)
    except ValueError as exc:
        return M2Result(status="INVALID_INPUT", error_code="INVALID_INPUT",
                        warnings=(str(exc),), **audit)
    except (ArithmeticError, MemoryError, OverflowError) as exc:
        return M2Result(status="NUMERICAL_FAILURE", error_code="DUVALL_GENERATION_FAILED",
                        warnings=(str(exc),), **audit)


def generate_from_m1(m1_result, **options):
    get = m1_result.get if isinstance(m1_result, dict) else lambda k, d=None: getattr(m1_result, k, d)
    if get("status") != "OK" or not get("can_run_m2", False):
        return M2Result(status="INVALID_INPUT", error_code="M1_NOT_READY",
                        warnings=("M1 must be OK with can_run_m2=true",))
    return generate_duvall(get("incident_peak_pa"),
                           get("positive_impulse_pa_s"), **options)
