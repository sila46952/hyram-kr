"""Numerical dt/window refinement of an unchanged M6 solver and physical case."""
from dataclasses import dataclass, field, replace
import math


@dataclass(frozen=True)
class ResponseConvergencePolicy:
    # Project numerical criteria, not material properties or code limits.
    displacement_relative_tolerance: float = 0.02
    tail_relative_tolerance: float = 0.02
    maximum_dt_refinements: int = 6
    maximum_tail_extensions: int = 3


@dataclass(frozen=True)
class ResponseConvergenceAudit:
    status: str
    runs: tuple = field(default_factory=tuple)
    dt_relative_change: float | None = None
    tail_relative_change: float | None = None
    displacement_relative_tolerance: float | None = None
    tail_relative_tolerance: float | None = None
    maximum_dt_refinements: int = 0
    maximum_tail_extensions: int = 0
    final_time_step_s: float | None = None
    final_tail_periods: float | None = None
    error_code: str | None = None
    dt_metric_relative_changes: dict = field(default_factory=dict)
    metric_scope: str = "PEAK_DISPLACEMENT_VELOCITY_ACCELERATION_WHEN_AVAILABLE"
    model_version: str = "dt-tail-convergence-1.2"


def _change(old, new):
    if not (math.isfinite(old) and math.isfinite(new)):
        return math.inf
    if new == 0:
        return 0.0 if old == 0 else math.inf
    return abs(new-old)/abs(new)


def converge_response(solve, config, policy=ResponseConvergencePolicy()):
    """solve(config) must rerun the same physical case; never adjust loads.

    First compare a doubled free-response window at fixed dt, then compare
    dt/2 on that longer window. Repeat after a failed dt/window comparison.
    Return the longest/finer run, with every actual maximum in the audit.
    """
    for value in (policy.displacement_relative_tolerance, policy.tail_relative_tolerance):
        if isinstance(value, bool) or not math.isfinite(value) or value <= 0:
            raise ValueError("positive finite convergence tolerance required")
    for value in (policy.maximum_dt_refinements, policy.maximum_tail_extensions):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError("positive integer refinement budget required")
    records = []
    dt_error = tail_error = None
    dt_changes = {}
    current_config = config

    def run(cfg):
        result = solve(cfg)
        status = getattr(result, "status", None)
        u_max = getattr(result, "u_max_m", None)
        end_time = getattr(result, "free_response_end_time_s", None)
        metric_error = None
        if status == "OK":
            try:
                finite_metrics = (not isinstance(u_max, bool)
                                  and not isinstance(end_time, bool)
                                  and math.isfinite(float(u_max))
                                  and math.isfinite(float(end_time)))
            except (TypeError, ValueError, OverflowError):
                finite_metrics = False
            if not finite_metrics:
                metric_error = "NONFINITE_CONVERGENCE_METRIC"
            if hasattr(result, "displacement_m"):
                histories = [getattr(result, name, ()) for name in
                             ("time_s", "displacement_m", "velocity_m_s", "acceleration_m_s2")]
                try:
                    valid = (len(histories[0]) >= 2
                             and all(len(h) == len(histories[0]) for h in histories)
                             and all(math.isfinite(float(x)) for h in histories for x in h)
                             and all(b > a for a, b in zip(histories[0], histories[0][1:])))
                except (TypeError, ValueError, OverflowError):
                    valid = False
                if not valid:
                    metric_error = "INVALID_RESPONSE_HISTORY"
        records.append({
            "time_step_s": cfg.time_step_s,
            "tail_periods": cfg.free_response_max_periods,
            "status": status,
            "u_max_m": u_max,
            "end_time_s": end_time,
            "post_pulse_peak_captured": getattr(
                result, "post_pulse_peak_captured", False),
            "error_code": getattr(result, "error_code", None),
            "convergence_error_code": metric_error})
        return result, metric_error

    def finish(result, code=None):
        final_record = records[-1] if records else {}
        return result, ResponseConvergenceAudit(
            status=("PASS" if code is None else
                    "FAIL" if code in {"NONFINITE_CONVERGENCE_METRIC", "INVALID_RESPONSE_HISTORY"}
                    else "PARTIAL"),
            runs=tuple(records),
            dt_relative_change=dt_error, tail_relative_change=tail_error,
            dt_metric_relative_changes=dict(dt_changes),
            displacement_relative_tolerance=(
                policy.displacement_relative_tolerance),
            tail_relative_tolerance=policy.tail_relative_tolerance,
            maximum_dt_refinements=policy.maximum_dt_refinements,
            maximum_tail_extensions=policy.maximum_tail_extensions,
            final_time_step_s=final_record.get("time_step_s"),
            final_tail_periods=final_record.get("tail_periods"),
            error_code=code)

    current, metric_error = run(current_config)
    if metric_error is not None:
        return finish(current, metric_error)
    for refinement in range(policy.maximum_dt_refinements):
        if current.status != "OK":
            return finish(current, current.error_code or "M6_SOLVER_FAILED")
        tail_converged = False
        for extension in range(policy.maximum_tail_extensions):
            longer_config = replace(current_config,
                free_response_max_periods=current_config.free_response_max_periods*2)
            longer, metric_error = run(longer_config)
            if metric_error is not None:
                return finish(longer, metric_error)
            if longer.status != "OK":
                return finish(longer, longer.error_code or "M6_SOLVER_FAILED")
            tail_error = _change(current.u_max_m, longer.u_max_m)
            current, current_config = longer, longer_config
            if (tail_error <= policy.tail_relative_tolerance
                    and current.post_pulse_peak_captured):
                tail_converged = True
                break
        if not tail_converged:
            return finish(current, "FREE_RESPONSE_WINDOW_NOT_CONVERGED")
        finer_dt = current_config.time_step_s/2
        if finer_dt < current_config.minimum_time_step_s:
            return finish(current, "DT_REFINEMENT_MINIMUM_REACHED")
        finer_config = replace(current_config, time_step_s=finer_dt)
        finer, metric_error = run(finer_config)
        if metric_error is not None:
            return finish(finer, metric_error)
        if finer.status != "OK":
            return finish(finer, finer.error_code or "M6_SOLVER_FAILED")
        dt_changes = {"displacement": _change(current.u_max_m, finer.u_max_m)}
        for label, attr in (("velocity", "velocity_m_s"), ("acceleration", "acceleration_m_s2")):
            old_values, new_values = getattr(current, attr, ()), getattr(finer, attr, ())
            if len(old_values) and len(new_values):
                dt_changes[label] = _change(max(abs(x) for x in old_values), max(abs(x) for x in new_values))
        # Keep the historical displacement field meaningful. All recorded peaks must converge.
        dt_error = dt_changes["displacement"]
        current, current_config = finer, finer_config
        if (max(dt_changes.values()) <= policy.displacement_relative_tolerance
                and finer.post_pulse_peak_captured):
            # Reconfirm window length at the final, finer dt.
            final_config = replace(finer_config,
                free_response_max_periods=finer_config.free_response_max_periods*2)
            final, metric_error = run(final_config)
            if metric_error is not None:
                return finish(final, metric_error)
            if final.status != "OK":
                return finish(final, final.error_code or "M6_SOLVER_FAILED")
            tail_error = _change(finer.u_max_m, final.u_max_m)
            if (tail_error <= policy.tail_relative_tolerance
                    and final.post_pulse_peak_captured):
                return finish(final)
            current, current_config = final, final_config
            if refinement + 1 == policy.maximum_dt_refinements:
                return finish(
                    current, "FREE_RESPONSE_WINDOW_NOT_CONVERGED")
    return finish(current, "TIME_STEP_NOT_CONVERGED")
