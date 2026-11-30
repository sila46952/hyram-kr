"""Fail-closed diagnostics for RC-wall experiment comparisons.

The routines in this module do not fit, shift, scale, smooth, or extrapolate
experimental data. M7 results remain individual limit checks; they are never
reported as a physical-damage or collapse prediction.
"""

from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Mapping, Sequence

import numpy as np


VALIDATION_MODEL_VERSION = "RC experimental comparison 2.0"
_UNITS = {"PRESSURE": "Pa", "DISPLACEMENT": "m", "REINFORCEMENT_STRAIN": "1"}
_OBSERVABLES = {
    "PRESSURE": {"INCIDENT_PRESSURE", "REFLECTED_PRESSURE",
                 "WALL_FRONT_PRESSURE", "WALL_BACK_PRESSURE",
                 "NET_WALL_PRESSURE"},
    "DISPLACEMENT": {"WALL_TRANSVERSE_DISPLACEMENT"},
    "REINFORCEMENT_STRAIN": {"AXIAL_REINFORCEMENT_STRAIN"},
}
_QUALITY_FLAGS = {"VALID", "MISSING", "SATURATED", "SENSOR_FAILURE",
                  "DIGITIZATION_GAP"}
_TERMINATION_REASONS = {"ACQUISITION_COMPLETE", "SPECIMEN_FAILURE",
                        "SENSOR_FAILURE", "PUBLISHED_FIGURE_LIMIT",
                        "OPERATOR_STOP", "UNKNOWN"}
_PEAK_CAPTURE = {"CONFIRMED", "NOT_CONFIRMED", "UNKNOWN"}
_SYNC_STATUS = {"HARDWARE_TRIGGERED", "SOURCE_DOCUMENTED",
                "POST_PROCESSED_DOCUMENTED", "UNKNOWN"}
_ALIGNMENT_METHODS = {"NONE", "HARDWARE_TRIGGER", "SOURCE_DOCUMENTED_OFFSET",
                      "POST_PROCESSED_DOCUMENTED", "UNKNOWN"}
_FACES = {"FRONT", "BACK", "EDGE", "REINFORCEMENT_FRONT",
          "REINFORCEMENT_BACK", "NOT_APPLICABLE", "UNKNOWN"}
_EVIDENCE_CLASSES = {"DEPENDENT_BENCHMARK", "INDEPENDENCE_UNRESOLVED",
                     "CONDITIONAL_COMPARISON", "INDEPENDENT_RAW_CANDIDATE",
                     "INDEPENDENT_AUTHOR_DATA_CANDIDATE",
                     "INDEPENDENT_DIGITIZED_CANDIDATE"}
_LIMIT_MODES = {"REINFORCEMENT_YIELD", "REINFORCEMENT_RUPTURE",
                "CONCRETE_CRUSHING", "DIAGONAL_TENSION", "DIRECT_SHEAR",
                "SUPPORT_ROTATION"}
_OBSERVED_FAILURE_MODES = {"GLOBAL_COLLAPSE", "REINFORCEMENT_RUPTURE",
                           "CONCRETE_CRUSHING", "FLEXURAL_FAILURE",
                           "DIAGONAL_TENSION", "DIRECT_SHEAR",
                           "SUPPORT_FAILURE", "OTHER"}
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ExperimentalValidationError(ValueError):
    """Invalid, untraceable, or physically incomparable validation input."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _finite(value, name: str) -> float:
    if isinstance(value, bool):
        raise ExperimentalValidationError("NONFINITE_VALUE", f"{name} must be finite")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ExperimentalValidationError(
            "NONFINITE_VALUE", f"{name} must be finite") from exc
    if not math.isfinite(number):
        raise ExperimentalValidationError("NONFINITE_VALUE", f"{name} must be finite")
    return number


def _nonempty(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExperimentalValidationError("FIELD_REQUIRED", f"{name} is required")
    return value


@dataclass(frozen=True)
class ValidationLocation:
    """A sensor/model location expressed in experiment wall coordinates."""

    position_status: str
    x_m: float | None
    y_m: float | None
    z_m: float | None
    z_over_h: float | None
    face: str
    measurement_direction: str
    coordinate_system: str = "WALL_LOCAL_X_WIDTH_Y_THICKNESS_Z_HEIGHT"
    reinforcement_layer_id: str | None = None

    def __post_init__(self):
        if self.position_status not in {"DOCUMENTED", "PARTIAL", "UNKNOWN"}:
            raise ExperimentalValidationError(
                "INVALID_POSITION_STATUS", "unsupported position_status")
        if self.coordinate_system != "WALL_LOCAL_X_WIDTH_Y_THICKNESS_Z_HEIGHT":
            raise ExperimentalValidationError(
                "COORDINATE_SYSTEM_MISMATCH", "unsupported wall coordinate system")
        if self.face not in _FACES:
            raise ExperimentalValidationError("INVALID_FACE", "unsupported wall face")
        _nonempty(self.measurement_direction, "measurement_direction")
        for name in ("x_m", "y_m", "z_m", "z_over_h"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _finite(value, name))
        if self.z_over_h is not None and not 0.0 <= float(self.z_over_h) <= 1.0:
            raise ExperimentalValidationError(
                "INVALID_NORMALIZED_HEIGHT", "z_over_h must lie in [0, 1]")
        if self.position_status == "DOCUMENTED" and (
                self.z_m is None and self.z_over_h is None):
            raise ExperimentalValidationError(
                "HEIGHT_REQUIRED", "documented locations require z_m or z_over_h")
        if self.reinforcement_layer_id is not None:
            _nonempty(self.reinforcement_layer_id, "reinforcement_layer_id")


@dataclass(frozen=True)
class ValidationTrace:
    """One immutable observed or predicted history in declared SI units."""

    study_id: str
    case_id: str
    channel_id: str
    time_s: tuple[float, ...]
    values: tuple[float | None, ...]
    quantity: str
    observable: str
    unit: str
    location: ValidationLocation
    sign_convention: str
    clock_id: str
    time_zero_definition: str
    synchronization_status: str
    quality_flags: tuple[str, ...] = ()
    time_alignment_method: str = "NONE"
    time_alignment_offset_s: float | None = 0.0
    truncated: bool = False
    cutoff_time_s: float | None = None
    termination_reason: str = "ACQUISITION_COMPLETE"
    peak_capture_status: str = "CONFIRMED"
    pressure_basis: str | None = None
    positive_phase_window_s: tuple[float, float] | None = None
    positive_phase_capture_status: str = "UNKNOWN"
    uncertainty_status: str = "NOT_AVAILABLE"
    standard_uncertainty_si: float | None = None
    uncertainty_basis: str = "not available"

    def __post_init__(self):
        for name in ("study_id", "case_id", "channel_id", "sign_convention",
                     "clock_id", "time_zero_definition", "uncertainty_basis"):
            _nonempty(getattr(self, name), name)
        if self.quantity not in _UNITS:
            raise ExperimentalValidationError(
                "UNSUPPORTED_QUANTITY", f"unsupported quantity: {self.quantity}")
        if self.unit != _UNITS[self.quantity]:
            raise ExperimentalValidationError(
                "UNIT_MISMATCH", f"{self.quantity} must use {_UNITS[self.quantity]}")
        if self.observable not in _OBSERVABLES[self.quantity]:
            raise ExperimentalValidationError(
                "OBSERVABLE_MISMATCH", "observable does not match quantity")
        if not isinstance(self.location, ValidationLocation):
            raise ExperimentalValidationError(
                "LOCATION_REQUIRED", "location must be ValidationLocation")
        if self.synchronization_status not in _SYNC_STATUS:
            raise ExperimentalValidationError(
                "INVALID_SYNCHRONIZATION_STATUS", "unsupported synchronization status")
        if self.time_alignment_method not in _ALIGNMENT_METHODS:
            raise ExperimentalValidationError(
                "INVALID_TIME_ALIGNMENT", "unsupported time-alignment method")
        if self.time_alignment_method == "UNKNOWN":
            if self.time_alignment_offset_s is not None:
                raise ExperimentalValidationError(
                    "INVALID_TIME_ALIGNMENT", "unknown alignment requires null offset")
        else:
            offset = _finite(self.time_alignment_offset_s, "time_alignment_offset_s")
            object.__setattr__(self, "time_alignment_offset_s", offset)
            if self.time_alignment_method == "NONE" and offset != 0.0:
                raise ExperimentalValidationError(
                    "INVALID_TIME_ALIGNMENT", "NONE alignment requires zero offset")
        if self.termination_reason not in _TERMINATION_REASONS:
            raise ExperimentalValidationError(
                "INVALID_TERMINATION_REASON", "unsupported termination reason")
        if self.peak_capture_status not in _PEAK_CAPTURE:
            raise ExperimentalValidationError(
                "INVALID_PEAK_CAPTURE_STATUS", "unsupported peak-capture status")
        if self.positive_phase_capture_status not in _PEAK_CAPTURE:
            raise ExperimentalValidationError(
                "INVALID_PHASE_CAPTURE_STATUS", "unsupported positive-phase status")
        if not isinstance(self.truncated, bool):
            raise ExperimentalValidationError("INVALID_TRUNCATION", "truncated must be boolean")
        if self.truncated:
            cutoff = _finite(self.cutoff_time_s, "cutoff_time_s")
            object.__setattr__(self, "cutoff_time_s", cutoff)
        elif self.cutoff_time_s is not None:
            raise ExperimentalValidationError(
                "INVALID_TRUNCATION", "complete records require null cutoff_time_s")
        else:
            cutoff = None

        if len(self.time_s) != len(self.values) or len(self.time_s) < 2:
            raise ExperimentalValidationError(
                "INVALID_TRACE_SHAPE", "trace requires at least two time/value rows")
        times = tuple(_finite(value, "time_s") for value in self.time_s)
        object.__setattr__(self, "time_s", times)
        if any(right <= left for left, right in zip(times, times[1:])):
            raise ExperimentalValidationError(
                "TIME_NOT_STRICTLY_INCREASING",
                "time values must be unique and strictly increasing")
        flags = self.quality_flags or tuple("VALID" for _ in times)
        if len(flags) != len(times) or any(flag not in _QUALITY_FLAGS for flag in flags):
            raise ExperimentalValidationError(
                "INVALID_QUALITY_FLAGS", "one supported quality flag is required per row")
        object.__setattr__(self, "quality_flags", tuple(flags))
        normalized_values = []
        for value, flag in zip(self.values, flags):
            if flag == "VALID":
                normalized_values.append(_finite(value, "value_si"))
            elif value is not None:
                normalized_values.append(_finite(value, "invalid_row_value_si"))
            else:
                normalized_values.append(None)
        object.__setattr__(self, "values", tuple(normalized_values))
        if cutoff is not None:
            if cutoff < times[0] or cutoff > times[-1]:
                raise ExperimentalValidationError(
                    "INVALID_TRUNCATION", "cutoff lies outside the trace")
            matching = [index for index, time in enumerate(times)
                        if math.isclose(time, cutoff, rel_tol=0.0, abs_tol=1e-15)]
            if not matching or flags[matching[0]] != "VALID":
                raise ExperimentalValidationError(
                    "CUTOFF_SAMPLE_REQUIRED",
                    "cutoff must equal a valid recorded sample time")
            if any(flag == "VALID" and time > cutoff
                   for time, flag in zip(times, flags)):
                raise ExperimentalValidationError(
                    "VALID_DATA_AFTER_CUTOFF",
                    "valid data cannot occur after the declared cutoff")

        if self.quantity == "PRESSURE":
            if self.pressure_basis != "GAUGE_OVERPRESSURE":
                raise ExperimentalValidationError(
                    "PRESSURE_BASIS_REQUIRED", "pressure must be gauge overpressure")
            if self.positive_phase_window_s is not None:
                if len(self.positive_phase_window_s) != 2:
                    raise ExperimentalValidationError(
                        "INVALID_POSITIVE_PHASE", "positive phase needs start and end")
                phase_start = _finite(self.positive_phase_window_s[0], "phase_start")
                phase_end = _finite(self.positive_phase_window_s[1], "phase_end")
                if phase_end <= phase_start:
                    raise ExperimentalValidationError(
                        "INVALID_POSITIVE_PHASE", "positive phase end must follow start")
                object.__setattr__(
                    self, "positive_phase_window_s", (phase_start, phase_end))
        elif any(value is not None for value in (
                self.pressure_basis, self.positive_phase_window_s)):
            raise ExperimentalValidationError(
                "PRESSURE_METADATA_NOT_APPLICABLE",
                "pressure metadata is only valid for pressure channels")
        if self.quantity != "PRESSURE" and self.positive_phase_capture_status != "UNKNOWN":
            raise ExperimentalValidationError(
                "PRESSURE_METADATA_NOT_APPLICABLE",
                "positive-phase status is only valid for pressure channels")

        if self.uncertainty_status not in {"QUANTIFIED", "NOT_AVAILABLE"}:
            raise ExperimentalValidationError(
                "INVALID_UNCERTAINTY_STATUS", "unsupported uncertainty status")
        if self.uncertainty_status == "QUANTIFIED":
            uncertainty = _finite(self.standard_uncertainty_si,
                                  "standard_uncertainty_si")
            if uncertainty < 0.0:
                raise ExperimentalValidationError(
                    "NEGATIVE_UNCERTAINTY", "standard uncertainty must be nonnegative")
            object.__setattr__(self, "standard_uncertainty_si", uncertainty)
        elif self.standard_uncertainty_si is not None:
            raise ExperimentalValidationError(
                "INVALID_UNCERTAINTY", "unavailable uncertainty requires a null value")


@dataclass(frozen=True)
class TraceMetrics:
    study_id: str
    case_id: str
    channel_id: str
    quantity: str
    observable: str
    unit: str
    acceptance_scope: str
    comparison_window_status: str
    requested_window_start_s: float
    requested_window_end_s: float
    comparison_start_s: float
    comparison_end_s: float
    requested_window_duration_s: float
    valid_duration_s: float
    joint_valid_fraction: float
    largest_uncovered_gap_s: float
    acceptance_coverage_status: str
    valid_segment_count: int
    observed_valid_sample_count: int
    evaluation_point_count: int
    time_weighted_rmse: float
    time_weighted_mae: float
    time_weighted_bias: float
    maximum_absolute_error: float
    nrmse_by_observed_abs_peak: float | None
    time_weighted_zero_lag_pearson_r: float | None
    observed_positive_peak: float
    predicted_positive_peak: float
    positive_peak_error: float | None
    observed_negative_peak: float
    predicted_negative_peak: float
    negative_peak_error: float | None
    observed_absolute_peak: float
    predicted_absolute_peak: float
    absolute_peak_error: float | None
    absolute_peak_error_magnitude: float | None
    absolute_peak_relative_error: float | None
    absolute_peak_relative_error_magnitude: float | None
    absolute_peak_time_difference_s: float | None
    absolute_peak_time_error_s: float | None
    observed_peak_status: str
    observed_peak_time_status: str
    predicted_peak_time_status: str
    observed_peak_at_window_boundary: bool
    predicted_peak_at_window_boundary: bool
    positive_impulse_status: str
    observed_positive_impulse: float | None = None
    predicted_positive_impulse: float | None = None
    positive_impulse_error: float | None = None
    positive_impulse_relative_error: float | None = None
    positive_impulse_relative_error_magnitude: float | None = None
    residual_status: str = "NOT_REQUESTED"
    observed_residual_mean: float | None = None
    predicted_residual_mean: float | None = None
    residual_mean_error: float | None = None
    observed_standard_uncertainty_si: float | None = None
    predicted_standard_uncertainty_si: float | None = None
    uncertainty_interpretation: str = "REPORTED_NOT_PROPAGATED"
    comparison_identity: "ComparisonIdentity | None" = None
    model_version: str = VALIDATION_MODEL_VERSION

    @property
    def sample_count(self):
        return self.observed_valid_sample_count

    @property
    def zero_lag_pearson_r(self):
        return self.time_weighted_zero_lag_pearson_r

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class ComparisonIdentity:
    """Hashes and revision binding one comparison to immutable inputs."""

    study_id: str
    case_id: str
    channel_id: str
    experiment_manifest_sha256: str
    observed_trace_sha256: str
    prediction_descriptor_sha256: str
    prediction_trace_sha256: str
    model_revision: str
    configuration_sha256: str

    def __post_init__(self):
        for field in ("study_id", "case_id", "channel_id", "model_revision"):
            _nonempty(getattr(self, field), field)
        for field in ("experiment_manifest_sha256", "observed_trace_sha256",
                      "prediction_descriptor_sha256", "prediction_trace_sha256",
                      "configuration_sha256"):
            value = getattr(self, field)
            if not isinstance(value, str) or not _SHA256.fullmatch(value):
                raise ExperimentalValidationError(
                    "INVALID_COMPARISON_IDENTITY", f"{field} must be SHA-256")


@dataclass(frozen=True)
class EvidenceAssessment:
    """Provenance assessment tied to the exact comparison identity."""

    classification: str
    comparison_identity: ComparisonIdentity
    source_data_sha256: str
    freeze_record_sha256: str | None
    chronology_status: str
    independence_programmatically_established: bool

    def __post_init__(self):
        if self.classification not in _EVIDENCE_CLASSES:
            raise ExperimentalValidationError(
                "INVALID_EVIDENCE_CLASS", "unsupported evidence class")
        if not isinstance(self.comparison_identity, ComparisonIdentity):
            raise ExperimentalValidationError(
                "INVALID_EVIDENCE_SCOPE", "comparison identity is required")
        if not isinstance(self.source_data_sha256, str) or not _SHA256.fullmatch(
                self.source_data_sha256):
            raise ExperimentalValidationError(
                "INVALID_SOURCE_HASH", "source data hash must be SHA-256")
        if self.freeze_record_sha256 is not None and (
                not isinstance(self.freeze_record_sha256, str) or
                not _SHA256.fullmatch(self.freeze_record_sha256)):
            raise ExperimentalValidationError(
                "INVALID_FREEZE_EVIDENCE", "freeze hash must be SHA-256")
        if self.chronology_status not in {
                "EXTERNALLY_VERIFIED", "SELF_DECLARED_ONLY", "NOT_APPLICABLE"}:
            raise ExperimentalValidationError(
                "INVALID_CHRONOLOGY_STATUS", "unsupported chronology status")
        if not isinstance(self.independence_programmatically_established, bool):
            raise ExperimentalValidationError(
                "INVALID_INDEPENDENCE_STATUS", "independence status must be boolean")
        if (self.independence_programmatically_established and
                self.chronology_status != "EXTERNALLY_VERIFIED"):
            raise ExperimentalValidationError(
                "CHRONOLOGY_NOT_VERIFIED",
                "independence requires externally verified chronology")


def _location_matches(left: ValidationLocation, right: ValidationLocation) -> bool:
    if left.position_status != "DOCUMENTED" or right.position_status != "DOCUMENTED":
        raise ExperimentalValidationError(
            "LOCATION_NOT_DOCUMENTED", "both physical locations must be documented")
    for field in ("coordinate_system", "face", "measurement_direction",
                  "reinforcement_layer_id"):
        if getattr(left, field) != getattr(right, field):
            raise ExperimentalValidationError(
                "LOCATION_MISMATCH", f"location {field} values do not match")
    for field in ("x_m", "y_m", "z_m", "z_over_h"):
        first, second = getattr(left, field), getattr(right, field)
        if first is None and second is None:
            continue
        if first is None or second is None or not math.isclose(
                float(first), float(second), rel_tol=0.0, abs_tol=1e-12):
            raise ExperimentalValidationError(
                "LOCATION_MISMATCH", f"location {field} values do not match")
    return True


def _valid_arrays(trace: ValidationTrace):
    time = np.asarray(trace.time_s, dtype=float)
    values = np.asarray([float(value) if flag == "VALID" else np.nan
                         for value, flag in zip(trace.values, trace.quality_flags)],
                        dtype=float)
    valid = np.asarray([flag == "VALID" for flag in trace.quality_flags], dtype=bool)
    return time, values, valid


def _merge_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        if end <= start:
            continue
        if merged and math.isclose(start, merged[-1][1], rel_tol=0.0,
                                   abs_tol=1e-15):
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    return merged


def _valid_intervals(trace: ValidationTrace, start: float, end: float):
    time, _, valid = _valid_arrays(trace)
    intervals = []
    for index in range(len(time) - 1):
        if not (valid[index] and valid[index + 1]):
            continue
        left = max(float(time[index]), start)
        right = min(float(time[index + 1]), end)
        if right > left:
            intervals.append((left, right))
    return _merge_intervals(intervals)


def _intersect_intervals(left, right):
    intersections = []
    first = second = 0
    while first < len(left) and second < len(right):
        start = max(left[first][0], right[second][0])
        end = min(left[first][1], right[second][1])
        if end > start:
            intersections.append((start, end))
        if left[first][1] <= right[second][1]:
            first += 1
        else:
            second += 1
    return _merge_intervals(intersections)


def _segment_grid(observed: ValidationTrace, predicted: ValidationTrace,
                  start: float, end: float):
    knots = [start, end]
    for trace in (observed, predicted):
        knots.extend(float(value) for value in trace.time_s if start < value < end)
    grid = np.asarray(sorted(set(knots)), dtype=float)
    obs_time, obs_values, obs_valid = _valid_arrays(observed)
    pred_time, pred_values, pred_valid = _valid_arrays(predicted)
    return (grid,
            np.interp(grid, obs_time[obs_valid], obs_values[obs_valid]),
            np.interp(grid, pred_time[pred_valid], pred_values[pred_valid]))


def _integral_linear(grid, values):
    dt = np.diff(grid)
    return float(np.sum(dt * (values[:-1] + values[1:]) / 2.0))


def _integral_square_linear(grid, values):
    left, right = values[:-1], values[1:]
    return float(np.sum(np.diff(grid) * (
        left * left + left * right + right * right) / 3.0))


def _integral_product_linear(grid, first, second):
    a, b = first[:-1], first[1:]
    c, d = second[:-1], second[1:]
    return float(np.sum(np.diff(grid) * (
        2.0 * a * c + a * d + b * c + 2.0 * b * d) / 6.0))


def _integral_absolute_linear(grid, values):
    total = 0.0
    for dt, left, right in zip(np.diff(grid), values[:-1], values[1:]):
        if left * right >= 0.0:
            total += float(dt) * (abs(float(left)) + abs(float(right))) / 2.0
        else:
            denominator = abs(float(left)) + abs(float(right))
            total += float(dt) * (float(left) ** 2 + float(right) ** 2) / (
                2.0 * denominator)
    return total


def _integral_positive_linear(grid, values):
    return (_integral_linear(grid, values) +
            _integral_absolute_linear(grid, values)) / 2.0


def _sum_integrals(grids, arrays, integrator):
    return float(sum(integrator(grid, values)
                     for grid, values in zip(grids, arrays)))


def _absolute_peak(time, values):
    magnitude = float(np.max(np.abs(values)))
    tolerance = max(1e-15, magnitude * 1e-12)
    indices = np.flatnonzero(np.abs(np.abs(values) - magnitude) <= tolerance)
    return magnitude, tuple(float(time[index]) for index in indices)


def _window_covered_by_one_segment(intervals, start, end):
    return any(left <= start and right >= end for left, right in intervals)


def _largest_uncovered_gap(intervals, start, end):
    cursor = start
    largest = 0.0
    for left, right in intervals:
        largest = max(largest, max(0.0, left - cursor))
        cursor = max(cursor, right)
    return max(largest, max(0.0, end - cursor))


def compare_trace(observed: ValidationTrace, predicted: ValidationTrace, *,
                  window_s: Sequence[float] | None = None,
                  residual_window_s: Sequence[float] | None = None,
                  residual_supported: bool = False,
                  identity: ComparisonIdentity | None = None) -> TraceMetrics:
    """Compare like-for-like traces on unfitted, synchronized clocks."""
    if not isinstance(observed, ValidationTrace) or not isinstance(
            predicted, ValidationTrace):
        raise ExperimentalValidationError(
            "TRACE_TYPE_REQUIRED", "observed and predicted must be ValidationTrace")
    for field in ("study_id", "case_id", "channel_id", "quantity", "observable",
                  "unit", "sign_convention", "clock_id", "time_zero_definition",
                  "pressure_basis"):
        if getattr(observed, field) != getattr(predicted, field):
            raise ExperimentalValidationError(
                field.upper() + "_MISMATCH", f"trace {field} values do not match")
    if (observed.quantity == "PRESSURE" and
            observed.positive_phase_window_s != predicted.positive_phase_window_s):
        raise ExperimentalValidationError(
            "POSITIVE_PHASE_WINDOW_MISMATCH",
            "prediction must use the declared experimental positive-phase window")
    _location_matches(observed.location, predicted.location)
    if identity is not None:
        if not isinstance(identity, ComparisonIdentity):
            raise ExperimentalValidationError(
                "INVALID_COMPARISON_IDENTITY", "identity has the wrong type")
        if (identity.study_id, identity.case_id, identity.channel_id) != (
                observed.study_id, observed.case_id, observed.channel_id):
            raise ExperimentalValidationError(
                "COMPARISON_IDENTITY_SCOPE_MISMATCH",
                "identity does not match the trace scope")
    if "UNKNOWN" in {observed.synchronization_status,
                      predicted.synchronization_status}:
        raise ExperimentalValidationError(
            "TIME_SYNCHRONIZATION_UNKNOWN", "trace synchronization must be documented")
    if observed.time_alignment_method == "UNKNOWN" or \
            predicted.time_alignment_method == "UNKNOWN":
        raise ExperimentalValidationError(
            "TIME_ALIGNMENT_UNKNOWN", "trace time alignment must be documented")
    if (observed.time_alignment_method != predicted.time_alignment_method or
            observed.time_alignment_offset_s != predicted.time_alignment_offset_s):
        raise ExperimentalValidationError(
            "TIME_ALIGNMENT_MISMATCH", "trace time alignment does not match")

    common_start = max(float(observed.time_s[0]), float(predicted.time_s[0]))
    common_end = min(float(observed.time_s[-1]), float(predicted.time_s[-1]))
    if observed.truncated:
        common_end = min(common_end, float(observed.cutoff_time_s))
    if predicted.truncated:
        common_end = min(common_end, float(predicted.cutoff_time_s))
    window_status = "AUTOMATIC_COMMON_OVERLAP"
    if window_s is None:
        start, end = common_start, common_end
    else:
        window_status = "EXPLICIT_PREDECLARED_REQUIRED_FOR_ACCEPTANCE"
        if len(window_s) != 2:
            raise ExperimentalValidationError(
                "INVALID_WINDOW", "window_s requires start and end")
        start = _finite(window_s[0], "window_start")
        end = _finite(window_s[1], "window_end")
        if end <= start:
            raise ExperimentalValidationError(
                "INVALID_WINDOW", "window end must follow start")
        if start < common_start or end > common_end:
            raise ExperimentalValidationError(
                "WINDOW_REQUIRES_EXTRAPOLATION",
                "requested comparison window is not fully covered")
    if end <= start:
        raise ExperimentalValidationError(
            "NO_COMMON_WINDOW", "observed and predicted traces do not overlap")

    obs_intervals = _valid_intervals(observed, start, end)
    pred_intervals = _valid_intervals(predicted, start, end)
    intervals = _intersect_intervals(obs_intervals, pred_intervals)
    if not intervals:
        raise ExperimentalValidationError(
            "NO_JOINT_VALID_SEGMENT", "no jointly valid trace interval exists")

    grids, observed_segments, predicted_segments = [], [], []
    for left, right in intervals:
        grid, obs_values, pred_values = _segment_grid(observed, predicted, left, right)
        grids.append(grid)
        observed_segments.append(obs_values)
        predicted_segments.append(pred_values)
    duration = sum(float(grid[-1] - grid[0]) for grid in grids)
    if duration <= 0.0:
        raise ExperimentalValidationError(
            "INSUFFICIENT_COMMON_SAMPLES", "positive valid duration is required")

    error_segments = [pred - obs for pred, obs in zip(
        predicted_segments, observed_segments)]
    rmse = math.sqrt(sum(
        _integral_square_linear(grid, error)
        for grid, error in zip(grids, error_segments)) / duration)
    mae = sum(
        _integral_absolute_linear(grid, error)
        for grid, error in zip(grids, error_segments)) / duration
    bias = _sum_integrals(grids, error_segments, _integral_linear) / duration
    max_error = max(float(np.max(np.abs(error))) for error in error_segments)

    all_time = np.concatenate(grids)
    all_observed = np.concatenate(observed_segments)
    all_predicted = np.concatenate(predicted_segments)
    obs_abs, obs_peak_times = _absolute_peak(all_time, all_observed)
    pred_abs, pred_peak_times = _absolute_peak(all_time, all_predicted)
    denominator = obs_abs if obs_abs > 0.0 else None

    obs_mean = _sum_integrals(grids, observed_segments, _integral_linear) / duration
    pred_mean = _sum_integrals(grids, predicted_segments, _integral_linear) / duration
    covariance = sum(
        _integral_product_linear(
            grid, obs - obs_mean, pred - pred_mean)
        for grid, obs, pred in zip(
            grids, observed_segments, predicted_segments)) / duration
    obs_variance = sum(
        _integral_square_linear(grid, obs - obs_mean)
        for grid, obs in zip(grids, observed_segments)) / duration
    pred_variance = sum(
        _integral_square_linear(grid, pred - pred_mean)
        for grid, pred in zip(grids, predicted_segments)) / duration
    if obs_variance <= 0.0 or pred_variance <= 0.0:
        correlation = None
    else:
        correlation = float(covariance / math.sqrt(obs_variance * pred_variance))
        correlation = max(-1.0, min(1.0, correlation))

    boundaries = [boundary for interval in intervals for boundary in interval]
    observed_boundary = any(math.isclose(
        peak_time, boundary, rel_tol=0.0, abs_tol=1e-15)
        for peak_time in obs_peak_times for boundary in boundaries)
    predicted_boundary = any(math.isclose(
        peak_time, boundary, rel_tol=0.0, abs_tol=1e-15)
        for peak_time in pred_peak_times for boundary in boundaries)
    coverage_complete = math.isclose(
        duration, end - start, rel_tol=1e-12, abs_tol=1e-15)
    observed_record_end = (float(observed.cutoff_time_s) if observed.truncated
                           else float(observed.time_s[-1]))
    predicted_record_end = (float(predicted.cutoff_time_s) if predicted.truncated
                            else float(predicted.time_s[-1]))
    window_covers_records = (
        math.isclose(start, float(observed.time_s[0]), rel_tol=0.0, abs_tol=1e-15) and
        math.isclose(start, float(predicted.time_s[0]), rel_tol=0.0, abs_tol=1e-15) and
        math.isclose(end, observed_record_end, rel_tol=0.0, abs_tol=1e-15) and
        math.isclose(end, predicted_record_end, rel_tol=0.0, abs_tol=1e-15))
    peak_is_definite = (
        not observed.truncated and not predicted.truncated and
        observed.termination_reason == "ACQUISITION_COMPLETE" and
        predicted.termination_reason == "ACQUISITION_COMPLETE" and
        observed.peak_capture_status == "CONFIRMED" and
        predicted.peak_capture_status == "CONFIRMED" and coverage_complete and
        window_covers_records and not observed_boundary and not predicted_boundary)
    peak_status = "CONFIRMED" if peak_is_definite else "WINDOW_MAX_LOWER_BOUND"
    positive_peak_error = negative_peak_error = None
    absolute_peak_error = absolute_peak_relative_error = peak_time_difference = None
    absolute_peak_error_magnitude = absolute_peak_relative_error_magnitude = None
    absolute_peak_time_error = None
    if peak_is_definite:
        positive_peak_error = float(np.max(all_predicted) - np.max(all_observed))
        negative_peak_error = float(np.min(all_predicted) - np.min(all_observed))
        absolute_peak_error = pred_abs - obs_abs
        absolute_peak_error_magnitude = abs(absolute_peak_error)
        if denominator is not None:
            absolute_peak_relative_error = absolute_peak_error / denominator
            absolute_peak_relative_error_magnitude = abs(absolute_peak_relative_error)
        if len(obs_peak_times) == 1 and len(pred_peak_times) == 1:
            peak_time_difference = pred_peak_times[0] - obs_peak_times[0]
            absolute_peak_time_error = abs(peak_time_difference)

    impulse_status = "NOT_APPLICABLE"
    impulse_observed = impulse_predicted = impulse_error = None
    impulse_relative_error = impulse_relative_error_magnitude = None
    if observed.quantity == "PRESSURE":
        phase = observed.positive_phase_window_s
        if not peak_is_definite:
            impulse_status = "INCOMPLETE_RECORD"
        elif phase is None:
            impulse_status = "PHASE_WINDOW_NOT_DECLARED"
        elif observed.positive_phase_capture_status != "CONFIRMED":
            impulse_status = "PHASE_CAPTURE_NOT_CONFIRMED"
        elif not _window_covered_by_one_segment(intervals, phase[0], phase[1]):
            impulse_status = "PHASE_WINDOW_NOT_FULLY_VALID"
        else:
            phase_grid, phase_obs, phase_pred = _segment_grid(
                observed, predicted, float(phase[0]), float(phase[1]))
            impulse_observed = _integral_positive_linear(phase_grid, phase_obs)
            impulse_predicted = _integral_positive_linear(phase_grid, phase_pred)
            impulse_error = impulse_predicted - impulse_observed
            if impulse_observed > 0.0:
                impulse_relative_error = impulse_error / impulse_observed
                impulse_relative_error_magnitude = abs(impulse_relative_error)
                impulse_status = "EVALUATED"
            else:
                impulse_status = "ZERO_OBSERVED_IMPULSE"

    residual_status = "NOT_REQUESTED"
    observed_residual = predicted_residual = residual_error = None
    if residual_window_s is not None:
        if len(residual_window_s) != 2:
            raise ExperimentalValidationError(
                "INVALID_RESIDUAL_WINDOW", "residual window needs start and end")
        residual_start = _finite(residual_window_s[0], "residual_start")
        residual_end = _finite(residual_window_s[1], "residual_end")
        if residual_end <= residual_start:
            raise ExperimentalValidationError(
                "INVALID_RESIDUAL_WINDOW", "residual window end must follow start")
        if not residual_supported:
            residual_status = "MODEL_CAPABILITY_NOT_SUPPORTED"
        elif observed.quantity != "DISPLACEMENT":
            residual_status = "QUANTITY_NOT_SUPPORTED"
        elif not peak_is_definite:
            residual_status = "OBSERVATION_INCOMPLETE"
        elif not _window_covered_by_one_segment(intervals, residual_start, residual_end):
            residual_status = "RESIDUAL_WINDOW_NOT_FULLY_VALID"
        else:
            residual_grid, residual_obs, residual_pred = _segment_grid(
                observed, predicted, residual_start, residual_end)
            residual_duration = residual_end - residual_start
            observed_residual = _integral_linear(
                residual_grid, residual_obs) / residual_duration
            predicted_residual = _integral_linear(
                residual_grid, residual_pred) / residual_duration
            residual_error = predicted_residual - observed_residual
            residual_status = "DIAGNOSTIC_ONLY"

    observed_time = np.asarray(observed.time_s, dtype=float)
    observed_valid = np.asarray([flag == "VALID" for flag in observed.quality_flags],
                                dtype=bool)
    observed_sample_count = int(sum(
        1 for time, valid in zip(observed_time, observed_valid)
        if valid and any(left <= time <= right for left, right in intervals)))
    return TraceMetrics(
        study_id=observed.study_id, case_id=observed.case_id,
        channel_id=observed.channel_id, quantity=observed.quantity,
        observable=observed.observable, unit=observed.unit,
        acceptance_scope=f"{observed.study_id}/{observed.case_id}/{observed.channel_id}",
        comparison_window_status=window_status,
        requested_window_start_s=start,
        requested_window_end_s=end,
        comparison_start_s=min(left for left, _ in intervals),
        comparison_end_s=max(right for _, right in intervals),
        requested_window_duration_s=end - start,
        valid_duration_s=duration,
        joint_valid_fraction=duration / (end - start),
        largest_uncovered_gap_s=_largest_uncovered_gap(intervals, start, end),
        acceptance_coverage_status=(
            "COMPLETE" if coverage_complete else "INCOMPLETE"),
        valid_segment_count=len(intervals),
        observed_valid_sample_count=observed_sample_count,
        evaluation_point_count=sum(len(grid) for grid in grids),
        time_weighted_rmse=float(rmse), time_weighted_mae=float(mae),
        time_weighted_bias=float(bias), maximum_absolute_error=max_error,
        nrmse_by_observed_abs_peak=(
            rmse / denominator if peak_is_definite and denominator else None),
        time_weighted_zero_lag_pearson_r=correlation,
        observed_positive_peak=float(np.max(all_observed)),
        predicted_positive_peak=float(np.max(all_predicted)),
        positive_peak_error=positive_peak_error,
        observed_negative_peak=float(np.min(all_observed)),
        predicted_negative_peak=float(np.min(all_predicted)),
        negative_peak_error=negative_peak_error,
        observed_absolute_peak=obs_abs, predicted_absolute_peak=pred_abs,
        absolute_peak_error=absolute_peak_error,
        absolute_peak_error_magnitude=absolute_peak_error_magnitude,
        absolute_peak_relative_error=absolute_peak_relative_error,
        absolute_peak_relative_error_magnitude=absolute_peak_relative_error_magnitude,
        absolute_peak_time_difference_s=peak_time_difference,
        absolute_peak_time_error_s=absolute_peak_time_error,
        observed_peak_status=peak_status,
        observed_peak_time_status=(
            "UNIQUE" if len(obs_peak_times) == 1 else "NON_UNIQUE"),
        predicted_peak_time_status=(
            "UNIQUE" if len(pred_peak_times) == 1 else "NON_UNIQUE"),
        observed_peak_at_window_boundary=observed_boundary,
        predicted_peak_at_window_boundary=predicted_boundary,
        positive_impulse_status=impulse_status,
        observed_positive_impulse=impulse_observed,
        predicted_positive_impulse=impulse_predicted,
        positive_impulse_error=impulse_error,
        positive_impulse_relative_error=impulse_relative_error,
        positive_impulse_relative_error_magnitude=impulse_relative_error_magnitude,
        residual_status=residual_status,
        observed_residual_mean=observed_residual,
        predicted_residual_mean=predicted_residual,
        residual_mean_error=residual_error,
        observed_standard_uncertainty_si=observed.standard_uncertainty_si,
        predicted_standard_uncertainty_si=predicted.standard_uncertainty_si,
        comparison_identity=identity)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def classify_evidence(independence: Mapping, *, source_role: str,
                      unresolved_model_inputs: Sequence[str] = (),
                      freeze_record_path: str | Path | None = None,
                      source_data_path: str | Path | None = None,
                      source_data_sha256: str | None = None,
                      comparison_identity: ComparisonIdentity | None = None
                      ) -> EvidenceAssessment:
    """Classify evidence provenance without making a validation claim."""
    if not isinstance(independence, Mapping):
        raise ExperimentalValidationError(
            "INDEPENDENCE_DECLARATION_REQUIRED", "independence object is required")
    status = independence.get("status")
    used = independence.get("used_for_model_development_or_calibration")
    if status not in {"INDEPENDENT", "DEVELOPMENT_DATA", "UNKNOWN"} or \
            not isinstance(used, bool):
        raise ExperimentalValidationError(
            "INDEPENDENCE_DECLARATION_REQUIRED", "independence fields are invalid")
    if not isinstance(comparison_identity, ComparisonIdentity):
        raise ExperimentalValidationError(
            "COMPARISON_IDENTITY_REQUIRED", "comparison identity is required")
    if (not isinstance(source_data_sha256, str) or
            not _SHA256.fullmatch(source_data_sha256) or source_data_path is None):
        raise ExperimentalValidationError(
            "SOURCE_DATA_NOT_VERIFIED", "source data file and hash are required")
    source_path = Path(source_data_path)
    if source_path.is_symlink() or not source_path.is_file() or \
            _file_sha256(source_path) != source_data_sha256:
        raise ExperimentalValidationError(
            "SOURCE_DATA_NOT_VERIFIED", "source data hash does not match")
    freeze_hash = None
    if status == "DEVELOPMENT_DATA" or used:
        classification = "DEPENDENT_BENCHMARK"
        chronology = "NOT_APPLICABLE"
    elif status == "UNKNOWN":
        classification = "INDEPENDENCE_UNRESOLVED"
        chronology = "SELF_DECLARED_ONLY"
    else:
        freeze = independence.get("freeze_evidence")
        if (independence.get("model_frozen_before_data_access") is not True or
                not isinstance(freeze, Mapping)):
            raise ExperimentalValidationError(
                "FREEZE_EVIDENCE_REQUIRED", "independent data require freeze evidence")
        if set(freeze) != {"revision", "record_file", "record_sha256"}:
            raise ExperimentalValidationError(
                "INVALID_FREEZE_EVIDENCE", "freeze evidence fields are incomplete")
        _nonempty(freeze["revision"], "freeze revision")
        if freeze["revision"] != comparison_identity.model_revision:
            raise ExperimentalValidationError(
                "FREEZE_REVISION_MISMATCH",
                "freeze revision does not match the evaluated model")
        _nonempty(freeze["record_file"], "freeze record file")
        freeze_hash = freeze["record_sha256"]
        if not isinstance(freeze_hash, str) or not _SHA256.fullmatch(freeze_hash):
            raise ExperimentalValidationError(
                "INVALID_FREEZE_EVIDENCE", "freeze record hash is invalid")
        if freeze_record_path is None:
            raise ExperimentalValidationError(
                "FREEZE_RECORD_NOT_VERIFIED", "freeze record file must be verified")
        record_path = Path(freeze_record_path)
        if record_path.is_symlink() or not record_path.is_file() or \
                _file_sha256(record_path) != freeze_hash:
            raise ExperimentalValidationError(
                "FREEZE_RECORD_NOT_VERIFIED", "freeze record hash does not match")
        chronology = "SELF_DECLARED_ONLY"
        if unresolved_model_inputs:
            classification = "CONDITIONAL_COMPARISON"
        else:
            mapping = {"RAW_SENSOR_EXPORT": "INDEPENDENT_RAW_CANDIDATE",
                       "AUTHOR_DATASET": "INDEPENDENT_AUTHOR_DATA_CANDIDATE",
                       "DIGITIZATION_SOURCE": "INDEPENDENT_DIGITIZED_CANDIDATE"}
            if source_role not in mapping:
                raise ExperimentalValidationError(
                    "UNSUPPORTED_SOURCE_ROLE",
                    "source role cannot establish evidence class")
            classification = mapping[source_role]
    return EvidenceAssessment(
        classification=classification,
        comparison_identity=comparison_identity,
        source_data_sha256=source_data_sha256,
        freeze_record_sha256=freeze_hash,
        chronology_status=chronology,
        independence_programmatically_established=False)


_ACCEPTANCE_METRICS = {
    "RMSE": ("time_weighted_rmse", "TRACE_UNIT", set(_UNITS)),
    "NRMSE_MEASURED_ABS_PEAK": (
        "nrmse_by_observed_abs_peak", "1", set(_UNITS)),
    "ABS_PEAK_RELATIVE_ERROR": (
        "absolute_peak_relative_error_magnitude", "1", set(_UNITS)),
    "PEAK_TIME_ABSOLUTE_ERROR": (
        "absolute_peak_time_error_s", "s", set(_UNITS)),
    "POSITIVE_WINDOW_IMPULSE_RELATIVE_ERROR": (
        "positive_impulse_relative_error_magnitude", "1", {"PRESSURE"}),
}


def _strict_json_file(path: Path, *, expected_sha256: str | None = None):
    def reject_duplicate(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ExperimentalValidationError(
                    "DUPLICATE_JSON_KEY", f"duplicate JSON key: {key}")
            result[key] = value
        return result

    try:
        payload = path.read_bytes()
        if (expected_sha256 is not None and
                hashlib.sha256(payload).hexdigest() != expected_sha256):
            raise ExperimentalValidationError(
                "POLICY_FILE_NOT_VERIFIED",
                "acceptance-policy hash does not match")
        return json.loads(
            payload.decode("utf-8"), object_pairs_hook=reject_duplicate,
            parse_constant=lambda value: (_ for _ in ()).throw(
                ExperimentalValidationError(
                    "NONFINITE_JSON_NUMBER", f"invalid JSON number: {value}")))
    except ExperimentalValidationError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ExperimentalValidationError(
            "INVALID_POLICY_FILE", "acceptance policy file is not valid JSON") from exc


def _validate_policy_file(policy: Mapping, policy_file_path: str | Path | None):
    expected_hash = policy.get("policy_sha256")
    if not isinstance(expected_hash, str) or not _SHA256.fullmatch(expected_hash):
        raise ExperimentalValidationError(
            "INVALID_POLICY_HASH", "acceptance-policy hash is invalid")
    if policy_file_path is None:
        raise ExperimentalValidationError(
            "POLICY_FILE_NOT_VERIFIED", "acceptance-policy file is required")
    path = Path(policy_file_path)
    if path.is_symlink() or not path.is_file():
        raise ExperimentalValidationError(
            "POLICY_FILE_NOT_VERIFIED", "acceptance-policy hash does not match")
    document = _strict_json_file(path, expected_sha256=expected_hash)
    content_fields = {
        "policy_id", "established_at", "established_before_model_comparison",
        "basis", "basis_type", "basis_source_locator", "approved_by", "thresholds",
    }
    expected = {field: policy.get(field) for field in content_fields}
    if document != expected:
        raise ExperimentalValidationError(
            "POLICY_CONTENT_MISMATCH",
            "hashed policy content does not match manifest acceptance fields")


def evaluate_acceptance(metrics: TraceMetrics, policy: Mapping | None, *,
                        evidence: EvidenceAssessment,
                        policy_file_path: str | Path | None = None) -> dict:
    """Evaluate only whitelisted magnitude metrics in a verified policy."""
    if not isinstance(evidence, EvidenceAssessment):
        raise ExperimentalValidationError(
            "VERIFIED_EVIDENCE_REQUIRED", "EvidenceAssessment is required")
    if metrics.comparison_identity is None or \
            evidence.comparison_identity != metrics.comparison_identity:
        raise ExperimentalValidationError(
            "EVIDENCE_SCOPE_MISMATCH",
            "evidence hashes and scope do not match the comparison")
    if policy is None or policy.get("status") == "NOT_ESTABLISHED":
        return {"status": "DIAGNOSTIC_ONLY",
                "reason": "NO_PREDECLARED_ACCEPTANCE_POLICY", "criteria": [],
                "validation_claim": "NOT_ESTABLISHED_AUTOMATICALLY"}
    if metrics.acceptance_coverage_status != "COMPLETE":
        return {"status": "CRITERIA_NOT_EVALUABLE",
                "reason": "INCOMPLETE_COMPARISON_WINDOW_COVERAGE", "criteria": [],
                "validation_claim": "NOT_ESTABLISHED_AUTOMATICALLY"}
    if metrics.comparison_window_status != "EXPLICIT_PREDECLARED_REQUIRED_FOR_ACCEPTANCE":
        return {"status": "CRITERIA_NOT_EVALUABLE",
                "reason": "COMPARISON_WINDOW_NOT_EXPLICIT", "criteria": [],
                "validation_claim": "NOT_ESTABLISHED_AUTOMATICALLY"}
    if policy.get("status") != "PREDECLARED":
        raise ExperimentalValidationError(
            "INVALID_ACCEPTANCE_POLICY", "unsupported policy status")
    required = {"policy_id", "policy_file", "policy_sha256", "established_at",
                "established_before_model_comparison", "basis", "basis_type",
                "basis_source_locator", "approved_by", "thresholds"}
    if not required.issubset(policy):
        raise ExperimentalValidationError(
            "INCOMPLETE_ACCEPTANCE_POLICY", "acceptance policy is incomplete")
    for field in ("policy_id", "policy_file", "basis", "basis_source_locator",
                  "approved_by"):
        _nonempty(policy[field], field)
    if policy["basis_type"] not in {"PREREGISTERED", "SOURCE_BASED"}:
        raise ExperimentalValidationError(
            "INVALID_POLICY_BASIS", "unsupported acceptance-policy basis")
    try:
        established = datetime.fromisoformat(
            str(policy["established_at"]).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ExperimentalValidationError(
            "INVALID_POLICY_DATE", "established_at must be an ISO date-time") from exc
    if established.tzinfo is None:
        raise ExperimentalValidationError(
            "INVALID_POLICY_DATE", "established_at requires a timezone")
    _validate_policy_file(policy, policy_file_path)
    if policy["established_before_model_comparison"] is not True:
        return {"status": "DIAGNOSTIC_ONLY",
                "reason": "POLICY_NOT_ESTABLISHED_BEFORE_COMPARISON", "criteria": [],
                "validation_claim": "NOT_ESTABLISHED_AUTOMATICALLY"}
    thresholds = policy["thresholds"]
    if not isinstance(thresholds, list) or not thresholds:
        raise ExperimentalValidationError(
            "INCOMPLETE_ACCEPTANCE_POLICY", "at least one threshold is required")
    selected = [item for item in thresholds
                if item.get("quantity") == metrics.quantity and
                item.get("scope") == metrics.acceptance_scope]
    if not selected:
        return {"status": "CRITERIA_NOT_EVALUABLE",
                "reason": "NO_THRESHOLD_FOR_CHANNEL_SCOPE", "criteria": [],
                "validation_claim": "NOT_ESTABLISHED_AUTOMATICALLY"}
    values = metrics.to_dict()
    results = []
    for criterion in selected:
        if (_finite(criterion.get("window_start_s"), "window_start_s") !=
                metrics.requested_window_start_s or
                _finite(criterion.get("window_end_s"), "window_end_s") !=
                metrics.requested_window_end_s):
            raise ExperimentalValidationError(
                "ACCEPTANCE_WINDOW_MISMATCH",
                "criterion comparison window does not match the evaluated window")
        metric_name = criterion.get("metric")
        if metric_name not in _ACCEPTANCE_METRICS:
            raise ExperimentalValidationError(
                "UNSUPPORTED_ACCEPTANCE_METRIC", "metric is not valid for a trace")
        value_field, expected_unit, allowed_quantities = _ACCEPTANCE_METRICS[metric_name]
        if metrics.quantity not in allowed_quantities:
            raise ExperimentalValidationError(
                "ACCEPTANCE_QUANTITY_MISMATCH",
                "criterion metric is not applicable to this quantity")
        expected_unit = metrics.unit if expected_unit == "TRACE_UNIT" else expected_unit
        if criterion.get("unit") != expected_unit:
            raise ExperimentalValidationError(
                "ACCEPTANCE_UNIT_MISMATCH", "criterion unit does not match metric")
        maximum = _finite(criterion.get("maximum"), "maximum")
        if maximum < 0.0:
            raise ExperimentalValidationError(
                "INVALID_ACCEPTANCE_THRESHOLD", "maximum must be nonnegative")
        value = values[value_field]
        result = "NOT_EVALUABLE" if value is None else (
            "PASS" if float(value) <= maximum else "FAIL")
        results.append({**criterion, "value": value, "result": result})
    outcomes = {item["result"] for item in results}
    status = ("DOES_NOT_MEET_PREDECLARED_CRITERIA" if "FAIL" in outcomes else
              "CRITERIA_NOT_EVALUABLE" if "NOT_EVALUABLE" in outcomes else
              "MEETS_PREDECLARED_CRITERIA")
    if not evidence.independence_programmatically_established:
        status += "_INDEPENDENCE_NOT_PROGRAMMATICALLY_ESTABLISHED"
    return {"status": status, "criteria": results,
            "evidence_class": evidence.classification,
            "independence_status": (
                "PROGRAMMATICALLY_ESTABLISHED"
                if evidence.independence_programmatically_established else
                "NOT_PROGRAMMATICALLY_ESTABLISHED"),
            "policy_chronology_status": "SELF_DECLARED_ONLY",
            "validation_claim": "NOT_ESTABLISHED_AUTOMATICALLY"}


def compare_limit_event(observed_outcome: Mapping, limit_event: Mapping) -> dict:
    """Compare an M7 individual-limit event with a censored observation."""
    if not isinstance(observed_outcome, Mapping) or not isinstance(limit_event, Mapping):
        raise ExperimentalValidationError(
            "OUTCOME_REQUIRED", "observed outcome and limit event are required")
    label = observed_outcome.get("label")
    if label not in {"FAILURE", "NON_FAILURE", "INDETERMINATE"}:
        raise ExperimentalValidationError(
            "INVALID_OUTCOME", "unsupported observed outcome label")
    if limit_event.get("collapse_prediction") is not False:
        raise ExperimentalValidationError(
            "COLLAPSE_CLAIM_FORBIDDEN",
            "M7 individual limits require collapse_prediction=false")
    if limit_event.get("physical_damage_prediction") is not False:
        raise ExperimentalValidationError(
            "PHYSICAL_DAMAGE_CLAIM_FORBIDDEN",
            "M7 individual limits require physical_damage_prediction=false")
    mode = limit_event.get("mode")
    if mode not in _LIMIT_MODES:
        raise ExperimentalValidationError(
            "INVALID_LIMIT_MODE", "unsupported M7 individual-limit mode")
    hit_status = limit_event.get("hit_status")
    if hit_status not in {"REACHED", "NOT_REACHED", "HISTORY_UNAVAILABLE"}:
        raise ExperimentalValidationError(
            "INVALID_HIT_STATUS", "limit hit_status is required")
    time_reference = _nonempty(limit_event.get("time_reference"), "time_reference")
    if time_reference != observed_outcome.get("time_reference"):
        raise ExperimentalValidationError(
            "TIME_REFERENCE_MISMATCH", "outcome and limit-event clocks differ")
    analysis_start = _finite(limit_event.get("analysis_start_s"), "analysis_start_s")
    analysis_end = _finite(limit_event.get("analysis_end_s"), "analysis_end_s")
    if analysis_end <= analysis_start:
        raise ExperimentalValidationError(
            "INVALID_ANALYSIS_WINDOW", "analysis end must follow start")
    hit = limit_event.get("first_hit_time_s")
    if hit_status == "REACHED":
        hit = _finite(hit, "first_hit_time_s")
        if not analysis_start <= hit <= analysis_end:
            raise ExperimentalValidationError(
                "HIT_OUTSIDE_ANALYSIS", "first hit lies outside analysis history")
        if limit_event.get("crossing_method") not in {
                "SAMPLED_EXACT", "LINEAR_INTERPOLATION"}:
            raise ExperimentalValidationError(
                "CROSSING_PROVENANCE_REQUIRED", "first-hit method is required")
    elif (hit is not None or
          limit_event.get("crossing_method") is not None):
        raise ExperimentalValidationError(
            "INCONSISTENT_HIT_STATUS",
            "non-reached limits require null first-hit time and crossing method")

    observed_modes = observed_outcome.get("failure_modes", [])
    if not isinstance(observed_modes, list) or any(
            item not in _OBSERVED_FAILURE_MODES for item in observed_modes):
        raise ExperimentalValidationError(
            "INVALID_FAILURE_MODE", "unsupported observed failure mode")
    if label in {"NON_FAILURE", "INDETERMINATE"} and any(
            observed_outcome.get(field) is not None for field in (
                "failure_time_s", "last_intact_time_s",
                "first_failed_time_s")):
        raise ExperimentalValidationError(
            "FAILURE_TIME_NOT_APPLICABLE",
            "non-failure and indeterminate outcomes require null failure times")
    if label == "INDETERMINATE" and (
            not isinstance(observed_outcome.get("indeterminate_reason"), str) or
            not observed_outcome["indeterminate_reason"].strip()):
        raise ExperimentalValidationError(
            "INDETERMINATE_REASON_REQUIRED",
            "indeterminate outcomes require a nonblank reason")
    result = {
        "scope": "INDIVIDUAL_LIMIT_EVENT_COMPARISON",
        "collapse_prediction": False, "physical_damage_prediction": False,
        "observed_label": label, "observed_failure_modes": observed_modes,
        "limit_mode": mode, "hit_status": hit_status, "first_hit_time_s": hit,
        "analysis_window_s": [analysis_start, analysis_end],
        "time_reference": time_reference, "timing_class": "NOT_AVAILABLE",
        "mode_comparison": "NOT_APPLICABLE"}
    if hit_status == "NOT_REACHED":
        result["timing_class"] = "NOT_REACHED_IN_ANALYSIS_WINDOW"
    elif hit_status == "HISTORY_UNAVAILABLE":
        result["timing_class"] = "HISTORY_UNAVAILABLE"

    if label == "FAILURE":
        if not observed_modes:
            raise ExperimentalValidationError(
                "FAILURE_MODE_REQUIRED", "failure requires an observed mode")
        observation_start = _finite(
            observed_outcome.get("observation_start_s"), "observation_start_s")
        observation_end = _finite(
            observed_outcome.get("observation_end_s"), "observation_end_s")
        last_intact = _finite(
            observed_outcome.get("last_intact_time_s"), "last_intact_time_s")
        first_failed = _finite(
            observed_outcome.get("first_failed_time_s"), "first_failed_time_s")
        if not observation_start <= last_intact <= first_failed <= observation_end:
            raise ExperimentalValidationError(
                "INVALID_FAILURE_INTERVAL", "failure interval is outside observation")
        exact_failure = observed_outcome.get("failure_time_s")
        if exact_failure is not None:
            exact_failure = _finite(exact_failure, "failure_time_s")
            if not last_intact <= exact_failure <= first_failed:
                raise ExperimentalValidationError(
                    "INVALID_FAILURE_INTERVAL",
                    "exact failure time is outside the censoring interval")
        result["observed_failure_interval_s"] = [last_intact, first_failed]
        result["observed_failure_time_s"] = exact_failure
        if analysis_start > observation_start or analysis_end < first_failed:
            result["timing_class"] = "INSUFFICIENT_ANALYSIS_COVERAGE"
        elif hit_status == "REACHED":
            if exact_failure is not None:
                tolerance = max(1e-12, abs(exact_failure) * 1e-9)
                result["timing_class"] = (
                    "AT_EXACT_FAILURE_TIME" if math.isclose(
                        hit, exact_failure, rel_tol=0.0, abs_tol=tolerance) else
                    "BEFORE_EXACT_FAILURE_TIME" if hit < exact_failure else
                    "AFTER_EXACT_FAILURE_TIME")
            else:
                result["timing_class"] = (
                    "BEFORE_OBSERVED_FAILURE_INTERVAL" if hit < last_intact else
                    "WITHIN_OBSERVED_FAILURE_INTERVAL" if hit <= first_failed else
                    "AFTER_OBSERVED_FAILURE_INTERVAL")
        result["mode_comparison"] = (
            "SAME_EXPLICIT_MODE" if mode in observed_modes else
            "NO_SAME_EXPLICIT_MODE")
    elif label == "NON_FAILURE":
        if observed_modes:
            raise ExperimentalValidationError(
                "FAILURE_MODE_NOT_APPLICABLE",
                "non-failure outcome cannot contain failure modes")
        observation_start = _finite(
            observed_outcome.get("observation_start_s"), "observation_start_s")
        observation_end = _finite(
            observed_outcome.get("observation_end_s"), "observation_end_s")
        if observation_end <= observation_start:
            raise ExperimentalValidationError(
                "INVALID_OBSERVATION_WINDOW", "observation end must follow start")
        result["observation_end_s"] = observation_end
        if analysis_start > observation_start or analysis_end < observation_end:
            result["timing_class"] = "INSUFFICIENT_ANALYSIS_COVERAGE"
        elif hit_status == "REACHED":
            result["timing_class"] = (
                "INDIVIDUAL_LIMIT_REACHED_DURING_NONFAILURE_OBSERVATION"
                if observation_start <= hit <= observation_end else
                "INDIVIDUAL_LIMIT_REACHED_BEFORE_OBSERVATION"
                if hit < observation_start else
                "INDIVIDUAL_LIMIT_REACHED_AFTER_OBSERVATION")
        elif hit_status == "NOT_REACHED":
            result["timing_class"] = "NOT_REACHED_THROUGH_NONFAILURE_OBSERVATION"
    return result
