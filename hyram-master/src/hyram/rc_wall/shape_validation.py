"""Auditable checks for an assumed wall displacement shape.

This module reports evidence; it does not calibrate the structural model and
does not convert same-campaign figure digitisation into independent validation.
"""

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class MidpointPeakObservation:
    case_id: str
    top_absolute_peak_mm: float
    midpoint_absolute_peak_mm: float
    experimental_collapse: bool

    @property
    def midpoint_to_top_ratio(self):
        return self.midpoint_absolute_peak_mm / self.top_absolute_peak_mm


@dataclass(frozen=True)
class ShapeRatioAudit:
    status: str
    model_midpoint_to_top_ratio: float
    included_case_ids: tuple[str, ...]
    excluded_collapse_case_ids: tuple[str, ...]
    observed_ratios: tuple[float, ...]
    mean_observed_ratio: float
    mean_signed_error: float
    mean_absolute_error: float
    max_absolute_error: float
    tolerance: float | None
    warning: str


def audit_midpoint_peak_ratio(observations, *, model_ratio, tolerance=None,
                              exclude_collapse=True):
    """Compare measured midpoint/top peak ratios without fitting either trace.

    ``tolerance=None`` deliberately returns ``DIAGNOSTIC_ONLY``.  A caller may
    supply a documented, preselected tolerance; only then is a within/outside
    tolerance status produced.
    """
    ratio = float(model_ratio)
    if not math.isfinite(ratio) or ratio < 0.0:
        raise ValueError("model_ratio must be finite and nonnegative")
    if tolerance is not None:
        tolerance = float(tolerance)
        if not math.isfinite(tolerance) or tolerance <= 0.0:
            raise ValueError("tolerance must be finite and positive")

    included = []
    excluded = []
    for item in observations:
        if not isinstance(item, MidpointPeakObservation):
            raise TypeError("observations must contain MidpointPeakObservation")
        top = float(item.top_absolute_peak_mm)
        midpoint = float(item.midpoint_absolute_peak_mm)
        if not all(map(math.isfinite, (top, midpoint))) or top <= 0.0 or midpoint < 0.0:
            raise ValueError("observed absolute peaks must be finite; top > 0 and midpoint >= 0")
        if exclude_collapse and item.experimental_collapse:
            excluded.append(item.case_id)
        else:
            included.append(item)
    if not included:
        raise ValueError("at least one observation must remain after exclusions")

    observed = tuple(item.midpoint_to_top_ratio for item in included)
    errors = tuple(value - ratio for value in observed)
    absolute = tuple(abs(value) for value in errors)
    status = "DIAGNOSTIC_ONLY"
    if tolerance is not None:
        status = "WITHIN_TOLERANCE" if max(absolute) <= tolerance else "OUTSIDE_TOLERANCE"
    return ShapeRatioAudit(
        status=status,
        model_midpoint_to_top_ratio=ratio,
        included_case_ids=tuple(item.case_id for item in included),
        excluded_collapse_case_ids=tuple(excluded),
        observed_ratios=observed,
        mean_observed_ratio=sum(observed) / len(observed),
        mean_signed_error=sum(errors) / len(errors),
        mean_absolute_error=sum(absolute) / len(absolute),
        max_absolute_error=max(absolute),
        tolerance=tolerance,
        warning=("Figure-digitised peak ratios are a shape-adequacy diagnostic, "
                 "not independent validation or a collapse verdict."),
    )
