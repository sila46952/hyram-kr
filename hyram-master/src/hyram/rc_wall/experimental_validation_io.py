"""Strict, fail-closed I/O for RC-wall experiment comparisons.

This module verifies immutable inputs and builds :class:`ValidationTrace`
objects.  It never repairs, fits, shifts, fills, or extrapolates data.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import stat
from types import MappingProxyType
from typing import Any, Mapping, Sequence
from urllib.parse import urlparse

try:  # Python 3.10 project runtime
    import tomli
except ImportError:  # pragma: no cover - guarded by a fail-closed error below
    tomli = None

from .experimental_validation import (
    ComparisonIdentity,
    EvidenceAssessment,
    ExperimentalValidationError,
    ValidationLocation,
    ValidationTrace,
    classify_evidence,
)


_EXPERIMENT_SCHEMA_VERSION = "rc-wall-experiment-v1"
_PREDICTION_SCHEMA_VERSION = "rc-wall-prediction-v1"
_RUN_CONFIG_SCHEMA_VERSION = "rc-wall-run-config-v1"
_GENERATION_RECORD_SCHEMA_VERSION = "rc-wall-generation-record-v1"
_OBSERVED_HEADER = ("time_s", "value_si", "quality_flag")
_PREDICTED_HEADER = ("time_s", "value_si")
_QUALITY_FLAGS = {
    "VALID", "MISSING", "SATURATED", "SENSOR_FAILURE", "DIGITIZATION_GAP"
}
_PLACEHOLDER = re.compile(
    r"(?:^\s*<[^<>]+>\s*$|^\s*(?:TBD|TODO|PLACEHOLDER|REPLACE[_ -]?ME|"
    r"CHANGEME|FIXME)\s*$)", re.IGNORECASE)

# Bounds are deliberately generous for single-channel experiment traces while
# preventing an untrusted descriptor from forcing unbounded memory or I/O.
_MAX_JSON_BYTES = 16 * 1024 * 1024
_MAX_CONFIGURATION_BYTES = 16 * 1024 * 1024
_MAX_TRACE_BYTES = 256 * 1024 * 1024
_MAX_PROVENANCE_BYTES = 2 * 1024 * 1024 * 1024
_READ_BLOCK_BYTES = 1024 * 1024

_REQUIRED_MODEL_INPUTS = {
    "analysis_width_m": (("wall_geometry", "analysis_width_m"), "m"),
    "concrete_compressive_strength_pa": (
        ("concrete", "compressive_strength_pa"), "Pa"),
    "concrete_density_kg_per_m3": (("concrete", "density_kg_per_m3"), "kg/m3"),
    "concrete_ultimate_compressive_strain": (
        ("concrete", "ultimate_compressive_strain"), "1"),
    "reinforcement_yield_strength_pa": (
        ("reinforcement", "yield_strength_pa"), "Pa"),
    "reinforcement_ultimate_strength_pa": (
        ("reinforcement", "ultimate_strength_pa"), "Pa"),
    "reinforcement_elastic_modulus_pa": (
        ("reinforcement", "elastic_modulus_pa"), "Pa"),
    "reinforcement_rupture_strain": (("reinforcement", "rupture_strain"), "1"),
    "reinforcement_bar_diameter_m": (("reinforcement", "bar_diameter_m"), "m"),
    "reinforcement_bar_area_m2": (("reinforcement", "bar_area_m2"), "m2"),
    "reinforcement_horizontal_front_spacing_m": (
        ("reinforcement", "spacing_m", "horizontal_front_m"), "m"),
    "reinforcement_horizontal_back_spacing_m": (
        ("reinforcement", "spacing_m", "horizontal_back_m"), "m"),
    "reinforcement_vertical_front_spacing_m": (
        ("reinforcement", "spacing_m", "vertical_front_m"), "m"),
    "reinforcement_vertical_back_spacing_m": (
        ("reinforcement", "spacing_m", "vertical_back_m"), "m"),
    "reinforcement_cover_m": (("reinforcement", "cover_m"), "m"),
    "reinforcement_hardening_modulus_pa": (
        ("reinforcement", "hardening_modulus_pa"), "Pa"),
    "reinforcement_hardening_basis": (
        ("reinforcement", "hardening_basis"), "mode"),
    "concrete_localization_length_m": (
        ("material_model_configuration", "localization",
         "localization_length_m"), "m"),
    "rate_mode": (
        ("material_model_configuration", "rate_effects", "rate_mode"),
        "mode"),
    "concrete_compression_dif": (
        ("material_model_configuration", "rate_effects",
         "concrete_compression_dif"), "1"),
    "concrete_tension_dif": (
        ("material_model_configuration", "rate_effects",
         "concrete_tension_dif"), "1"),
    "reinforcement_yield_dif": (
        ("material_model_configuration", "rate_effects", "steel_yield_dif"),
        "1"),
    "reinforcement_ultimate_dif": (
        ("material_model_configuration", "rate_effects",
         "steel_ultimate_dif"), "1"),
    "damping_ratio": (("dynamics", "damping_ratio"), "1"),
    "source_to_wall_distance_m": (
        ("load_linkage", "source_to_wall_distance_m"), "m"),
    "m7_shear_reinforcement_ratio": (
        ("m7_assessment", "configuration", "shear_reinforcement_ratio"),
        "1"),
    "m7_critical_diagonal_tension_section_m": (
        ("m7_assessment", "configuration", "critical_DT_section_m"), "m"),
    "m7_critical_direct_shear_section_m": (
        ("m7_assessment", "configuration", "critical_DS_section_m"), "m"),
    "m7_net_tension_state": (
        ("m7_assessment", "configuration", "net_tension_state"), "bool"),
    "m7_expected_steel_yield_strength_pa": (
        ("m7_assessment", "configuration",
         "expected_steel_yield_strength_pa"), "Pa"),
    "m7_expected_concrete_strength_pa": (
        ("m7_assessment", "configuration",
         "expected_concrete_strength_pa"), "Pa"),
    "m7_pdc_reinforcement_category": (
        ("m7_assessment", "configuration", "pdc_reinforcement_category"),
        "category"),
}


@dataclass(frozen=True)
class VerifiedFile:
    """One descriptor-relative file whose SHA-256 was verified."""

    role: str
    path: Path
    sha256: str


@dataclass(frozen=True)
class LoadedValidationBundle:
    """Verified inputs needed for one like-for-like trace comparison."""

    observed: ValidationTrace
    predicted: ValidationTrace
    comparison_window_s: tuple[float, float]
    comparison_identity: ComparisonIdentity
    evidence_assessment: EvidenceAssessment
    blockers: tuple[str, ...]
    unresolved_model_inputs: tuple[str, ...]
    verified_policy_path: Path | None
    acceptance_policy: Mapping[str, Any]
    model_metadata: Mapping[str, Any]
    model_capabilities: Mapping[str, bool]
    observed_outcome: Mapping[str, Any]
    m7_limit_events: tuple[Mapping[str, Any], ...]
    verified_files: tuple[VerifiedFile, ...]

    @property
    def evidence_class(self) -> str:
        return self.evidence_assessment.classification


class _SchemaFailure(Exception):
    pass


def _error(code: str, message: str) -> ExperimentalValidationError:
    return ExperimentalValidationError(code, message)


def _strict_json_bytes(data: bytes, label: str, *,
                       reject_placeholders: bool = True) -> Any:
    def reject_duplicate(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise _error("DUPLICATE_JSON_KEY", f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value):
        raise _error("NONFINITE_JSON_NUMBER", f"invalid JSON number: {value}")

    try:
        text = data.decode("utf-8")
        document = json.loads(
            text, object_pairs_hook=reject_duplicate,
            parse_constant=reject_constant)
    except ExperimentalValidationError:
        raise
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise _error("INVALID_JSON", f"invalid JSON file: {label}") from exc
    if reject_placeholders:
        _reject_placeholders(document, label)
    return document


def _strict_json(path: Path, *, reject_placeholders: bool = True) -> Any:
    data = _read_stable_snapshot(
        path, max_bytes=_MAX_JSON_BYTES, role="JSON document")
    return _strict_json_bytes(
        data, str(path), reject_placeholders=reject_placeholders)


def _reject_placeholders(value: Any, where: str) -> None:
    if isinstance(value, str):
        if _PLACEHOLDER.fullmatch(value) or "<REQUIRED_" in value.upper():
            raise _error("PLACEHOLDER_VALUE", f"placeholder remains at {where}")
    elif isinstance(value, Mapping):
        for key, item in value.items():
            _reject_placeholders(item, f"{where}/{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            _reject_placeholders(item, f"{where}/{index}")


def _json_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return float(left) == float(right)
    return type(left) is type(right) and left == right


def _resolve_ref(root: Mapping[str, Any], reference: str) -> Mapping[str, Any]:
    if not reference.startswith("#/"):
        raise _SchemaFailure(f"unsupported schema reference {reference}")
    current: Any = root
    for token in reference[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        current = current[token]
    return current


def _matches_type(value: Any, expected: str) -> bool:
    return {
        "object": isinstance(value, Mapping),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
        "null": value is None,
    }.get(expected, False)


def _schema_validate(value: Any, schema: Mapping[str, Any] | bool,
                     root: Mapping[str, Any], where: str = "$") -> None:
    """Validate the JSON-Schema subset used by the tracked contracts."""
    if isinstance(schema, bool):
        if not schema:
            raise _SchemaFailure(f"{where}: value is forbidden by schema")
        return
    if "$ref" in schema:
        _schema_validate(value, _resolve_ref(root, schema["$ref"]), root, where)
        schema = {key: item for key, item in schema.items() if key != "$ref"}

    for child in schema.get("allOf", ()):
        _schema_validate(value, child, root, where)
    if "if" in schema:
        try:
            _schema_validate(value, schema["if"], root, where)
        except _SchemaFailure:
            branch = schema.get("else")
        else:
            branch = schema.get("then")
        if branch is not None:
            _schema_validate(value, branch, root, where)
    if "anyOf" in schema:
        successes = 0
        for child in schema["anyOf"]:
            try:
                _schema_validate(value, child, root, where)
                successes += 1
            except _SchemaFailure:
                pass
        if successes == 0:
            raise _SchemaFailure(f"{where}: no anyOf branch matched")
    if "oneOf" in schema:
        successes = 0
        for child in schema["oneOf"]:
            try:
                _schema_validate(value, child, root, where)
                successes += 1
            except _SchemaFailure:
                pass
        if successes != 1:
            raise _SchemaFailure(f"{where}: expected exactly one matching branch")
    if "not" in schema:
        try:
            _schema_validate(value, schema["not"], root, where)
        except _SchemaFailure:
            pass
        else:
            raise _SchemaFailure(f"{where}: forbidden value")

    expected_type = schema.get("type")
    if expected_type is not None:
        expected_types = [expected_type] if isinstance(expected_type, str) else expected_type
        if not any(_matches_type(value, item) for item in expected_types):
            raise _SchemaFailure(f"{where}: invalid type")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(float(value)):
            raise _SchemaFailure(f"{where}: number is not finite")
        if "minimum" in schema and value < schema["minimum"]:
            raise _SchemaFailure(f"{where}: below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise _SchemaFailure(f"{where}: above maximum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            raise _SchemaFailure(f"{where}: below exclusive minimum")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            raise _SchemaFailure(f"{where}: above exclusive maximum")
    if "const" in schema and not _json_equal(value, schema["const"]):
        raise _SchemaFailure(f"{where}: constant mismatch")
    if "enum" in schema and not any(_json_equal(value, item) for item in schema["enum"]):
        raise _SchemaFailure(f"{where}: unsupported enumerated value")

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise _SchemaFailure(f"{where}: string is too short")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            raise _SchemaFailure(f"{where}: string is too long")
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            raise _SchemaFailure(f"{where}: string pattern mismatch")
        if schema.get("format") == "date-time":
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise _SchemaFailure(f"{where}: invalid date-time") from exc
            if parsed.tzinfo is None:
                raise _SchemaFailure(f"{where}: date-time requires timezone")
        elif schema.get("format") == "uri":
            parsed = urlparse(value)
            if not parsed.scheme:
                raise _SchemaFailure(f"{where}: invalid URI")

    if isinstance(value, Mapping):
        if len(value) < schema.get("minProperties", 0):
            raise _SchemaFailure(f"{where}: too few properties")
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            raise _SchemaFailure(f"{where}: too many properties")
        required = schema.get("required", ())
        missing = [key for key in required if key not in value]
        if missing:
            raise _SchemaFailure(f"{where}: missing fields {', '.join(missing)}")
        properties = schema.get("properties", {})
        extras = sorted(set(value) - set(properties))
        additional = schema.get("additionalProperties", {})
        if additional is False:
            if extras:
                raise _SchemaFailure(f"{where}: unknown fields {', '.join(extras)}")
        elif isinstance(additional, (Mapping, bool)):
            for key in extras:
                _schema_validate(
                    value[key], additional, root, f"{where}/{key}")
        property_names = schema.get("propertyNames")
        if isinstance(property_names, (Mapping, bool)):
            for key in value:
                _schema_validate(key, property_names, root, f"{where}/<key>")
        for key, child in properties.items():
            if key in value:
                _schema_validate(value[key], child, root, f"{where}/{key}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise _SchemaFailure(f"{where}: too few items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            raise _SchemaFailure(f"{where}: too many items")
        if schema.get("uniqueItems"):
            tokens = [json.dumps(item, sort_keys=True, separators=(",", ":"))
                      for item in value]
            if len(tokens) != len(set(tokens)):
                raise _SchemaFailure(f"{where}: duplicate items")
        prefix_items = schema.get("prefixItems", ())
        for index, child in enumerate(prefix_items):
            if index < len(value):
                _schema_validate(value[index], child, root, f"{where}/{index}")
        items = schema.get("items")
        start = len(prefix_items) if prefix_items else 0
        if items is False and len(value) > start:
            raise _SchemaFailure(f"{where}: additional array items are forbidden")
        if isinstance(items, (Mapping, bool)):
            for index, item in enumerate(value[start:], start=start):
                _schema_validate(item, items, root, f"{where}/{index}")


def _validate_document(document: Any, schema_path: Path, label: str) -> None:
    schema = _strict_json(schema_path, reject_placeholders=False)
    try:
        _schema_validate(document, schema, schema)
    except (KeyError, TypeError, re.error, _SchemaFailure) as exc:
        raise _error("SCHEMA_VALIDATION_FAILED", f"{label}: {exc}") from exc


def validate_json_document(document: Any, schema_path: str | Path, *,
                           label: str = "JSON document") -> None:
    """Validate an in-memory document against a tracked strict JSON contract."""
    _validate_document(document, Path(schema_path), label)


def _descriptor_file(path_like: str | Path, label: str) -> Path:
    path = Path(path_like)
    if path.is_symlink():
        raise _error("SYMLINK_REJECTED", f"{label} must not be a symlink")
    if not path.is_file():
        raise _error("FILE_NOT_FOUND", f"{label} does not exist: {path}")
    return path.resolve(strict=True)


def _safe_relative_file(base: Path, relative: Any, label: str) -> Path:
    if not isinstance(relative, str) or not relative or "\x00" in relative:
        raise _error("UNSAFE_RELATIVE_PATH", f"{label} must be a relative path")
    raw = Path(relative)
    windows = PureWindowsPath(relative)
    if raw.is_absolute() or windows.is_absolute() or any(
            part in {"", ".", ".."} for part in windows.parts):
        raise _error("UNSAFE_RELATIVE_PATH", f"unsafe path for {label}: {relative}")
    base_resolved = base.resolve(strict=True)
    candidate = base_resolved.joinpath(*windows.parts)
    current = base_resolved
    for part in windows.parts:
        current = current / part
        if current.is_symlink():
            raise _error("SYMLINK_REJECTED", f"{label} contains a symlink")
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise _error("FILE_NOT_FOUND", f"{label} does not exist: {relative}") from exc
    if not resolved.is_relative_to(base_resolved) or not resolved.is_file():
        raise _error("UNSAFE_RELATIVE_PATH", f"{label} escapes its descriptor directory")
    return resolved


def _stat_fingerprint(info: os.stat_result) -> tuple[int, int, int, int, int]:
    """Return stable open-file identity and mutation indicators."""
    return (
        int(info.st_dev), int(info.st_ino), int(info.st_size),
        int(info.st_mtime_ns), int(info.st_ctime_ns))


def _check_open_file(info: os.stat_result, *, max_bytes: int, role: str) -> None:
    if not stat.S_ISREG(info.st_mode):
        raise _error("NOT_REGULAR_FILE", f"{role} is not a regular file")
    if info.st_size > max_bytes:
        raise _error(
            "FILE_TOO_LARGE",
            f"{role} exceeds the {max_bytes}-byte input limit")


def _read_stable_snapshot(path: Path, *, max_bytes: int, role: str) -> bytes:
    """Read one bounded snapshot and reject mutation of the opened file."""
    try:
        with path.open("rb") as stream:
            before = os.fstat(stream.fileno())
            _check_open_file(before, max_bytes=max_bytes, role=role)
            data = stream.read(max_bytes + 1)
            total = len(data)
            if total > max_bytes:
                raise _error(
                    "FILE_TOO_LARGE",
                    f"{role} exceeds the {max_bytes}-byte input limit")
            after = os.fstat(stream.fileno())
    except ExperimentalValidationError:
        raise
    except OSError as exc:
        raise _error("FILE_READ_FAILED", f"cannot read {role}: {path}") from exc
    if (_stat_fingerprint(before) != _stat_fingerprint(after) or
            total != before.st_size):
        raise _error(
            "FILE_CHANGED_DURING_READ", f"{role} changed while being read: {path}")
    return data


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json_sha256(value: Any) -> str:
    payload = json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode("utf-8")
    return _sha256_bytes(payload)


def _stable_stream_sha256(path: Path, *, max_bytes: int, role: str) -> str:
    """Hash a bounded open file while checking fstat before and after."""
    digest = hashlib.sha256()
    total = 0
    try:
        with path.open("rb") as stream:
            before = os.fstat(stream.fileno())
            _check_open_file(before, max_bytes=max_bytes, role=role)
            while True:
                block = stream.read(_READ_BLOCK_BYTES)
                if not block:
                    break
                total += len(block)
                if total > max_bytes:
                    raise _error(
                        "FILE_TOO_LARGE",
                        f"{role} exceeds the {max_bytes}-byte input limit")
                digest.update(block)
            after = os.fstat(stream.fileno())
    except ExperimentalValidationError:
        raise
    except OSError as exc:
        raise _error("FILE_READ_FAILED", f"cannot read {role}: {path}") from exc
    if (_stat_fingerprint(before) != _stat_fingerprint(after) or
            total != before.st_size):
        raise _error(
            "FILE_CHANGED_DURING_READ", f"{role} changed while being hashed: {path}")
    return digest.hexdigest()


def _verify(path: Path, expected: str, role: str,
            verified: list[VerifiedFile]) -> str:
    """Verify a hash-only provenance artifact with bounded stable streaming."""
    actual = _stable_stream_sha256(
        path, max_bytes=_MAX_PROVENANCE_BYTES, role=role)
    if actual != expected:
        raise _error("SHA256_MISMATCH", f"{role} SHA-256 does not match: {path}")
    verified.append(VerifiedFile(role=role, path=path, sha256=actual))
    return actual


def _verify_snapshot(path: Path, expected: str, role: str,
                     verified: list[VerifiedFile], *,
                     max_bytes: int) -> tuple[bytes, str]:
    """Verify and return the exact same bounded bytes used by parsers."""
    data = _read_stable_snapshot(path, max_bytes=max_bytes, role=role)
    actual = _sha256_bytes(data)
    if actual != expected:
        raise _error("SHA256_MISMATCH", f"{role} SHA-256 does not match: {path}")
    verified.append(VerifiedFile(role=role, path=path, sha256=actual))
    return data, actual


def _number(text: str, label: str) -> float:
    if not isinstance(text, str) or not text.strip():
        raise _error("INVALID_CSV_NUMBER", f"{label} is blank")
    try:
        result = float(text)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _error("INVALID_CSV_NUMBER", f"{label} is not numeric") from exc
    if not math.isfinite(result):
        raise _error("NONFINITE_CSV_NUMBER", f"{label} must be finite")
    return result


def _read_csv(data: bytes, *, observed: bool, label: str):
    header = _OBSERVED_HEADER if observed else _PREDICTED_HEADER
    times: list[float] = []
    values: list[float | None] = []
    flags: list[str] = []
    try:
        text = data.decode("utf-8-sig")
        with io.StringIO(text, newline="") as stream:
            rows = csv.reader(stream, strict=True)
            first = next(rows, None)
            if tuple(first or ()) != header:
                raise _error("INVALID_CSV_HEADER", f"exact CSV header required: {header}")
            for line_number, row in enumerate(rows, start=2):
                if len(row) != len(header):
                    raise _error("INVALID_CSV_ROW", f"wrong column count at line {line_number}")
                time = _number(row[0], f"time_s at line {line_number}")
                if times and time <= times[-1]:
                    raise _error(
                        "TIME_NOT_STRICTLY_INCREASING",
                        f"time_s is not strictly increasing at line {line_number}")
                times.append(time)
                if observed:
                    flag = row[2]
                    if flag not in _QUALITY_FLAGS:
                        raise _error("INVALID_QUALITY_FLAG", f"invalid flag at line {line_number}")
                    flags.append(flag)
                    if row[1].strip():
                        value = _number(row[1], f"value_si at line {line_number}")
                    elif flag == "VALID":
                        raise _error(
                            "MISSING_VALID_VALUE",
                            f"VALID row is blank at line {line_number}")
                    else:
                        value = None
                    values.append(value)
                else:
                    values.append(_number(row[1], f"value_si at line {line_number}"))
                    flags.append("VALID")
    except ExperimentalValidationError:
        raise
    except (UnicodeError, csv.Error) as exc:
        raise _error("INVALID_CSV", f"invalid CSV file: {label}") from exc
    if len(times) < 2:
        raise _error("INVALID_TRACE_SHAPE", "CSV requires at least two data rows")
    return tuple(times), tuple(values), tuple(flags)


def _interval_is_fully_valid(times: Sequence[float], flags: Sequence[str],
                             start: float, end: float) -> bool:
    if end <= start or start < times[0] or end > times[-1]:
        return False
    covered = 0.0
    for index in range(len(times) - 1):
        left = max(start, times[index])
        right = min(end, times[index + 1])
        if right <= left:
            continue
        if flags[index] != "VALID" or flags[index + 1] != "VALID":
            return False
        covered += right - left
    return math.isclose(covered, end - start, rel_tol=1e-12, abs_tol=1e-15)


def _same_number(left: Any, right: Any) -> bool:
    if left is None or right is None:
        return left is right
    return math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=1e-12)


def _crosscheck_location(sensor: Mapping[str, Any],
                         mapping: Mapping[str, Any]) -> None:
    if mapping["experiment_sensor_id"] != sensor["sensor_id"]:
        raise _error("SENSOR_ID_MISMATCH", "prediction targets a different sensor")
    for field in ("coordinate_system", "face", "measurement_direction",
                  "reinforcement_layer_id"):
        if mapping.get(field) != sensor.get(field):
            raise _error("LOCATION_MISMATCH", f"location {field} does not match")
    for field in ("x_m", "y_m", "z_m", "z_over_h"):
        if not _same_number(mapping.get(field), sensor.get(field)):
            raise _error("LOCATION_MISMATCH", f"location {field} does not match")


def _positive_phase(channel: Mapping[str, Any], prediction: Mapping[str, Any],
                    channel_index: int) -> tuple[tuple[float, float] | None, str]:
    observed = channel["positive_phase_window_s"]
    declared = prediction["positive_phase_window"]
    if channel["quantity"] != "PRESSURE":
        if declared["status"] != "NOT_APPLICABLE":
            raise _error("POSITIVE_PHASE_WINDOW_MISMATCH", "phase window is not applicable")
        return None, "UNKNOWN"
    if observed is None:
        if declared["status"] != "NOT_DECLARED":
            raise _error("POSITIVE_PHASE_WINDOW_MISMATCH", "undeclared phase was added")
        return None, "UNKNOWN"
    if declared["status"] != "LINKED_TO_EXPERIMENT_DECLARATION":
        raise _error("POSITIVE_PHASE_WINDOW_MISMATCH", "declared pressure phase is not linked")
    expected_pointer = f"/channels/{channel_index}/positive_phase_window_s"
    if (declared["experiment_manifest_json_pointer"] != expected_pointer or
            not _same_number(declared["start_s"], observed["start_s"]) or
            not _same_number(declared["end_s"], observed["end_s"])):
        raise _error("POSITIVE_PHASE_WINDOW_MISMATCH", "pressure phase declarations differ")
    return (float(observed["start_s"]), float(observed["end_s"])), observed["capture_status"]


def _load_configuration(data: bytes, label: str, format_name: str) -> Mapping[str, Any]:
    if format_name == "JSON":
        document = _strict_json_bytes(data, label)
        if not isinstance(document, Mapping):
            raise _error("INVALID_CONFIGURATION", "configuration must be an object")
        return document
    if format_name != "TOML" or tomli is None:
        raise _error("UNSUPPORTED_CONFIGURATION_FORMAT", "TOML parser is unavailable")
    try:
        document = tomli.loads(data.decode("utf-8"))
    except (UnicodeError, tomli.TOMLDecodeError) as exc:
        raise _error("INVALID_CONFIGURATION", f"invalid TOML configuration: {label}") from exc
    _reject_placeholders(document, label)
    _reject_nonfinite(document, label)
    if not isinstance(document, Mapping):
        raise _error("INVALID_CONFIGURATION", "configuration must be an object")
    return document


def _verify_load_source(
        config_dir: Path, source: Mapping[str, Any], *, role: str,
        run_id: str, load_model: Mapping[str, Any],
        verified: list[VerifiedFile]) -> Path:
    """Verify one frozen M1-M3 load source and its declared CSV semantics."""
    path = _safe_relative_file(config_dir, source["file"], role)
    data, _ = _verify_snapshot(
        path, source["sha256"], role, verified, max_bytes=_MAX_TRACE_BYTES)
    producer = source["producer_execution"]
    if source["source_type"] == "M1_M3_COMPUTED_OUTPUT" and (
            producer["run_id"] != run_id or
            producer["model_name"] != load_model["model_name"] or
            producer["model_version"] != load_model["model_version"]):
        raise _error(
            "LOAD_SOURCE_PRODUCER_MISMATCH",
            f"{role} producer does not match the frozen M1-M3 run")
    try:
        text = data.decode("utf-8-sig")
        with io.StringIO(text, newline="") as stream:
            rows = csv.reader(stream, strict=True)
            header = next(rows, None)
            if (not header or any(not name or name != name.strip() for name in header)
                    or len(header) != len(set(header))):
                raise _error(
                    "INVALID_LOAD_SOURCE_HEADER",
                    f"{role} requires unique nonblank column names")
            value_column = source["value_column"]
            if value_column not in header:
                raise _error(
                    "LOAD_SOURCE_COLUMN_NOT_FOUND",
                    f"{role} value column is absent")
            value_index = header.index(value_column)
            time_column = source["time_column"]
            time_index = None
            if time_column is not None:
                if time_column not in header:
                    raise _error(
                        "LOAD_SOURCE_COLUMN_NOT_FOUND",
                        f"{role} time column is absent")
                time_index = header.index(time_column)
            count = 0
            previous_time = None
            for line_number, row in enumerate(rows, start=2):
                if len(row) != len(header):
                    raise _error(
                        "INVALID_LOAD_SOURCE_ROW",
                        f"{role} has wrong column count at line {line_number}")
                value = _number(
                    row[value_index], f"{role} value at line {line_number}")
                if (source["data_kind"] == "POSITIVE_PHASE_IMPULSE" and
                        value < 0.0):
                    raise _error(
                        "INVALID_POSITIVE_PHASE_IMPULSE",
                        f"{role} impulse must be nonnegative")
                if time_index is not None:
                    current_time = _number(
                        row[time_index], f"{role} time at line {line_number}")
                    if (previous_time is not None and
                            current_time <= previous_time):
                        raise _error(
                            "TIME_NOT_STRICTLY_INCREASING",
                            f"{role} time is not strictly increasing")
                    previous_time = current_time
                count += 1
    except ExperimentalValidationError:
        raise
    except (UnicodeError, csv.Error) as exc:
        raise _error(
            "INVALID_LOAD_SOURCE_CSV", f"invalid CSV source: {path}") from exc
    if source["data_kind"] == "PRESSURE_TIME_HISTORY" and count < 2:
        raise _error(
            "INSUFFICIENT_LOAD_SOURCE_ROWS",
            f"{role} requires at least two pressure-history rows")
    if source["data_kind"] == "POSITIVE_PHASE_IMPULSE" and count != 1:
        raise _error(
            "INVALID_IMPULSE_SOURCE_ROWS",
            f"{role} requires exactly one impulse row")
    return path


def _nested_value(document: Mapping[str, Any], path: Sequence[str]) -> Any:
    value: Any = document
    for key in path:
        value = value[key]
    return value


def _same_declared_value(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return math.isclose(
            float(left), float(right), rel_tol=1e-12, abs_tol=1e-15)
    return type(left) is type(right) and left == right


def _strictly_increasing(values: Sequence[int]) -> bool:
    return all(right > left for left, right in zip(values, values[1:]))


def _validate_run_configuration(
        configuration: Mapping[str, Any], manifest: Mapping[str, Any]
        ) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Cross-check a schema-valid run configuration against experiment inputs."""
    geometry = configuration["wall_geometry"]
    specimen = manifest["specimen"]
    for config_field, specimen_field in (
            ("height_m", "height_m"), ("width_m", "width_m"),
            ("thickness_m", "thickness_m")):
        if not _same_declared_value(
                geometry[config_field], specimen[specimen_field]):
            raise _error(
                "RUN_CONFIG_SPECIMEN_MISMATCH",
                f"run configuration {config_field} differs from specimen")
    expected_boundary = (
        "USER_DEFINED_DOCUMENTED"
        if specimen["boundary_condition"]["type"] == "OTHER"
        else specimen["boundary_condition"]["type"])
    if geometry["boundary_condition"] != expected_boundary:
        raise _error(
            "RUN_CONFIG_SPECIMEN_MISMATCH",
            "run configuration boundary condition differs from specimen")
    if float(geometry["analysis_width_m"]) > float(geometry["width_m"]):
        raise _error(
            "INVALID_RUN_CONFIGURATION", "analysis width exceeds wall width")
    if (geometry["width_mode"] == "UNIT_STRIP" and not math.isclose(
            float(geometry["analysis_width_m"]), 1.0,
            rel_tol=0.0, abs_tol=1e-12)):
        raise _error(
            "INVALID_RUN_CONFIGURATION", "unit-strip analysis width must be 1 m")
    if (geometry["width_mode"] == "FULL_WIDTH" and not _same_declared_value(
            geometry["analysis_width_m"], geometry["width_m"])):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "full-width analysis width must equal the wall width")

    concrete = configuration["concrete"]
    reinforcement = configuration["reinforcement"]
    if float(reinforcement["ultimate_strength_pa"]) < float(
            reinforcement["yield_strength_pa"]):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "reinforcement ultimate strength is below yield strength")
    if (float(reinforcement["cover_m"]) +
            0.5 * float(reinforcement["bar_diameter_m"]) >=
            0.5 * float(geometry["thickness_m"])):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "cover and reinforcement diameter do not fit the wall thickness")
    expected_yield_strain = (
        float(reinforcement["yield_strength_pa"]) /
        float(reinforcement["elastic_modulus_pa"]))
    if not math.isclose(
            float(reinforcement["yield_strain"]), expected_yield_strain,
            rel_tol=1e-9, abs_tol=1e-15):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "reinforcement yield strain is inconsistent with fy/Es")
    if float(reinforcement["rupture_strain"]) <= expected_yield_strain:
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "reinforcement rupture strain must exceed yield strain")
    if reinforcement["hardening_basis"] == "DERIVED_FROM_ULTIMATE_REFERENCE_STRAIN":
        reference_strain = float(reinforcement["hardening_reference_strain"])
        if reference_strain <= expected_yield_strain:
            raise _error(
                "INVALID_RUN_CONFIGURATION",
                "hardening reference strain must exceed yield strain")
        expected_hardening = (
            float(reinforcement["ultimate_strength_pa"]) -
            float(reinforcement["yield_strength_pa"])) / (
                reference_strain - expected_yield_strain)
        if not math.isclose(
                float(reinforcement["hardening_modulus_pa"]),
                expected_hardening, rel_tol=1e-9, abs_tol=1e-6):
            raise _error(
                "INVALID_RUN_CONFIGURATION",
                "hardening modulus is inconsistent with its reference strain")
    expected_secant = (
        float(concrete["peak_compressive_strength_pa"]) /
        float(concrete["peak_compressive_strain"]))
    if not math.isclose(
            float(concrete["secant_modulus_pa"]), expected_secant,
            rel_tol=1e-9, abs_tol=1e-6):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "concrete secant modulus is inconsistent with peak stress/strain")
    if (float(concrete["ultimate_compressive_strain"]) <
            float(concrete["peak_compressive_strain"])):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "concrete ultimate strain precedes peak strain")

    m7 = configuration["m7_assessment"]["configuration"]
    duplicate_pairs = (
        (m7["concrete_ultimate_strain"],
         concrete["ultimate_compressive_strain"], "concrete ultimate strain"),
        (m7["steel_static_strength_pa"],
         reinforcement["yield_strength_pa"], "steel static strength"),
        (m7["concrete_static_strength_pa"],
         concrete["compressive_strength_pa"], "concrete static strength"),
        (m7["section_width_m"], geometry["analysis_width_m"], "section width"),
        (m7["width_mode"], geometry["width_mode"], "width mode"),
    )
    for m7_value, upstream_value, label in duplicate_pairs:
        if not _same_declared_value(m7_value, upstream_value):
            raise _error(
                "M7_CONFIGURATION_MISMATCH",
                f"M7 {label} differs from the upstream configuration")
    effective_depth = (
        float(geometry["thickness_m"]) - float(reinforcement["cover_m"]) -
        0.5 * float(reinforcement["bar_diameter_m"]))
    if not math.isclose(
            float(m7["effective_depth_m"]), effective_depth,
            rel_tol=1e-12, abs_tol=1e-15):
        raise _error(
            "M7_CONFIGURATION_MISMATCH",
            "M7 effective depth differs from wall geometry")
    front_area = (
        float(reinforcement["bar_area_m2"]) *
        float(geometry["analysis_width_m"]) /
        float(reinforcement["spacing_m"]["vertical_front_m"]))
    back_area = (
        float(reinforcement["bar_area_m2"]) *
        float(geometry["analysis_width_m"]) /
        float(reinforcement["spacing_m"]["vertical_back_m"]))
    if (not math.isclose(front_area, back_area, rel_tol=1e-12, abs_tol=1e-15)
            or not math.isclose(
                float(m7["reinforcement_area_m2"]), front_area,
                rel_tol=1e-12, abs_tol=1e-15)):
        raise _error(
            "M7_CONFIGURATION_MISMATCH",
            "M7 reinforcement area is not the common per-face vertical area")
    yield_limits = m7["steel_yield_strain_by_fiber"]
    rupture_limits = m7["steel_rupture_strain_by_fiber"]
    if set(yield_limits) != set(rupture_limits):
        raise _error(
            "M7_CONFIGURATION_MISMATCH",
            "M7 steel yield and rupture fiber sets differ")
    for fiber_id in yield_limits:
        if (not _same_declared_value(
                yield_limits[fiber_id], reinforcement["yield_strain"]) or
                not _same_declared_value(
                    rupture_limits[fiber_id], reinforcement["rupture_strain"]) or
                float(rupture_limits[fiber_id]) <=
                float(yield_limits[fiber_id])):
            raise _error(
                "M7_CONFIGURATION_MISMATCH",
                f"M7 steel strain limits differ for {fiber_id}")
    if (float(m7["critical_DT_section_m"]) > float(geometry["height_m"]) or
            float(m7["critical_DS_section_m"]) > float(geometry["height_m"])):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "M7 critical shear section lies outside the wall height")

    controls = configuration["numerical_controls"]
    m5 = controls["m5_section_analysis"]
    if (not _strictly_increasing(m5["fiber_refinement_counts"]) or
            not _strictly_increasing(m5["curvature_refinement_intervals"])):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "M5 refinement levels must be strictly increasing")
    m6 = controls["m6_dynamic_analysis"]
    if float(m6["minimum_time_step_s"]) > float(m6["time_step_s"]):
        raise _error(
            "INVALID_RUN_CONFIGURATION",
            "M6 minimum time step exceeds the initial time step")

    by_name: dict[str, Mapping[str, Any]] = {}
    for item in manifest["model_inputs"]:
        name = item["name"]
        if name in by_name:
            raise _error("DUPLICATE_MODEL_INPUT", f"duplicate model input: {name}")
        by_name[name] = item
    blockers: list[str] = []
    unresolved: list[str] = []
    for name, (path, expected_unit) in _REQUIRED_MODEL_INPUTS.items():
        item = by_name.get(name)
        if item is None:
            blockers.append(f"MISSING_REQUIRED_MODEL_INPUT:{name}")
            unresolved.append(name)
            continue
        status = item["status"]
        if status == "UNKNOWN":
            blockers.append(f"UNKNOWN_MODEL_INPUT:{name}")
            unresolved.append(name)
            continue
        if item["unit"] != expected_unit:
            raise _error(
                "MODEL_INPUT_UNIT_MISMATCH",
                f"model input {name} must use {expected_unit}")
        if not _same_declared_value(item["value"], _nested_value(configuration, path)):
            raise _error(
                "MODEL_INPUT_VALUE_MISMATCH",
                f"model input {name} differs from the frozen configuration")
        if status == "ASSUMED":
            blockers.append(f"ASSUMED_MODEL_INPUT:{name}")
            unresolved.append(name)
    return tuple(blockers), tuple(sorted(unresolved))


def _reject_nonfinite(value: Any, where: str) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise _error("NONFINITE_CONFIGURATION_NUMBER", f"nonfinite number at {where}")
    if isinstance(value, Mapping):
        for key, item in value.items():
            _reject_nonfinite(item, f"{where}/{key}")
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        for index, item in enumerate(value):
            _reject_nonfinite(item, f"{where}/{index}")


def _validate_outcome(outcome: Mapping[str, Any], *, clock_id: str) -> None:
    if outcome["time_reference"] != clock_id:
        raise _error(
            "OUTCOME_TIME_REFERENCE_MISMATCH",
            "observed outcome time_reference must equal timebase.clock_id")
    start = float(outcome["observation_start_s"])
    end = float(outcome["observation_end_s"])
    if end <= start:
        raise _error("INVALID_OBSERVATION_WINDOW", "observation end must follow start")
    if outcome["label"] == "FAILURE":
        last = float(outcome["last_intact_time_s"])
        first = float(outcome["first_failed_time_s"])
        if not start <= last <= first <= end:
            raise _error("INVALID_FAILURE_INTERVAL", "failure interval is outside observation")
        exact = outcome["failure_time_s"]
        if exact is not None and not last <= float(exact) <= first:
            raise _error("INVALID_FAILURE_INTERVAL", "exact failure time is outside interval")


def _validate_limit_events(events: Sequence[Mapping[str, Any]], *,
                           time_reference: str) -> None:
    """Enforce M7 cross-field and clock invariants before bundle creation."""
    seen_modes: set[str] = set()
    for index, event in enumerate(events):
        mode = event["mode"]
        if mode in seen_modes:
            raise _error("DUPLICATE_M7_LIMIT_MODE", f"duplicate M7 mode: {mode}")
        seen_modes.add(mode)
        if event["time_reference"] != time_reference:
            raise _error(
                "M7_TIME_REFERENCE_MISMATCH",
                f"M7 event {index} time_reference differs from experiment clock")
        start = float(event["analysis_start_s"])
        end = float(event["analysis_end_s"])
        if end <= start:
            raise _error(
                "INVALID_M7_ANALYSIS_WINDOW",
                f"M7 event {index} analysis end must follow start")
        hit_status = event["hit_status"]
        hit = event["first_hit_time_s"]
        crossing = event["crossing_method"]
        if hit_status == "REACHED":
            hit_time = float(hit)
            if not start <= hit_time <= end:
                raise _error(
                    "M7_HIT_OUTSIDE_ANALYSIS",
                    f"M7 event {index} first hit lies outside analysis history")
            if crossing not in {"SAMPLED_EXACT", "LINEAR_INTERPOLATION"}:
                raise _error(
                    "M7_CROSSING_PROVENANCE_REQUIRED",
                    f"M7 event {index} requires a crossing method")
        elif hit is not None or crossing is not None:
            raise _error(
                "INCONSISTENT_M7_HIT_STATUS",
                f"M7 event {index} non-reached status requires null hit and method")
        if (event["collapse_prediction"] is not False or
                event["physical_damage_prediction"] is not False):
            raise _error(
                "M7_CLAIM_FORBIDDEN",
                "M7 individual limits cannot claim collapse or physical damage")


def _verify_policy(manifest_dir: Path, policy: Mapping[str, Any],
                   verified: list[VerifiedFile]) -> Path | None:
    if policy["status"] == "NOT_ESTABLISHED":
        return None
    path = _safe_relative_file(manifest_dir, policy["policy_file"], "policy file")
    data, _ = _verify_snapshot(
        path, policy["policy_sha256"], "acceptance_policy", verified,
        max_bytes=_MAX_JSON_BYTES)
    document = _strict_json_bytes(data, str(path))
    fields = (
        "policy_id", "established_at", "established_before_model_comparison",
        "basis", "basis_type", "basis_source_locator", "approved_by", "thresholds")
    expected = {field: policy[field] for field in fields}
    if document != expected:
        raise _error("POLICY_CONTENT_MISMATCH", "policy file differs from manifest")
    return path


def load_validation_bundle(
        prediction_descriptor_path: str | Path, *,
        experiment_manifest_path: str | Path | None = None) -> LoadedValidationBundle:
    """Load and verify one experiment/prediction pair.

    Integrity or contract violations raise :class:`ExperimentalValidationError`.
    Scientifically unresolved fields are retained in ``blockers``; callers must
    not run an acceptance comparison while that tuple is non-empty.
    """
    prediction_path = _descriptor_file(
        prediction_descriptor_path, "prediction descriptor")
    root = Path(__file__).resolve().parents[3]
    schema_dir = root / "validation" / "experiments"
    experiment_schema = schema_dir / "schema-v1.json"
    prediction_schema = schema_dir / "prediction-schema-v1.json"
    run_config_schema = schema_dir / "run-config-schema-v1.json"
    generation_record_schema = schema_dir / "generation-record-schema-v1.json"

    descriptor_data = _read_stable_snapshot(
        prediction_path, max_bytes=_MAX_JSON_BYTES,
        role="prediction descriptor")
    descriptor_hash = _sha256_bytes(descriptor_data)
    descriptor = _strict_json_bytes(descriptor_data, str(prediction_path))
    _validate_document(descriptor, prediction_schema, "prediction descriptor")
    if descriptor["schema_version"] != _PREDICTION_SCHEMA_VERSION:
        raise _error("SCHEMA_VERSION_MISMATCH", "unsupported prediction schema")
    verified: list[VerifiedFile] = [VerifiedFile(
        role="prediction_descriptor", path=prediction_path, sha256=descriptor_hash)]

    target = descriptor["experiment_target"]
    manifest_path = _safe_relative_file(
        prediction_path.parent, target["manifest_file"], "experiment manifest")
    if experiment_manifest_path is not None:
        supplied = _descriptor_file(experiment_manifest_path, "experiment manifest")
        if supplied != manifest_path:
            raise _error("MANIFEST_PATH_MISMATCH", "supplied manifest is not descriptor target")
    manifest_data, manifest_hash = _verify_snapshot(
        manifest_path, target["manifest_sha256"], "experiment_manifest", verified,
        max_bytes=_MAX_JSON_BYTES)
    manifest = _strict_json_bytes(manifest_data, str(manifest_path))
    _validate_document(manifest, experiment_schema, "experiment manifest")
    if manifest["schema_version"] != _EXPERIMENT_SCHEMA_VERSION:
        raise _error("SCHEMA_VERSION_MISMATCH", "unsupported experiment schema")
    if (target["study_id"], target["case_id"]) != (
            manifest["study_id"], manifest["case_id"]):
        raise _error("EXPERIMENT_ID_MISMATCH", "descriptor targets another experiment")

    manifest_dir = manifest_path.parent
    provenance_by_id: dict[str, tuple[Mapping[str, Any], Path]] = {}
    provenance_entries: list[tuple[Mapping[str, Any], Path]] = []
    for item in manifest["provenance"]["files"]:
        if item["file_id"] in provenance_by_id:
            raise _error("DUPLICATE_FILE_ID", f"duplicate provenance ID: {item['file_id']}")
        path = _safe_relative_file(manifest_dir, item["path"], "provenance file")
        _verify(path, item["sha256"], f"provenance:{item['file_id']}", verified)
        provenance_by_id[item["file_id"]] = (item, path)
        provenance_entries.append((item, path))

    freeze_path = None
    freeze = manifest["independence"].get("freeze_evidence")
    if isinstance(freeze, Mapping):
        freeze_path = _safe_relative_file(
            manifest_dir, freeze["record_file"], "freeze evidence")
        _verify(freeze_path, freeze["record_sha256"], "freeze_evidence", verified)

    channel_ids: set[str] = set()
    selected = None
    selected_index = -1
    selected_csv = None
    selected_canonical_path = None
    selected_source_entry = None
    selected_source_path = None
    for index, channel in enumerate(manifest["channels"]):
        channel_id = channel["channel_id"]
        if channel_id in channel_ids:
            raise _error("DUPLICATE_CHANNEL_ID", f"duplicate channel ID: {channel_id}")
        channel_ids.add(channel_id)
        if channel["source_file_id"] not in provenance_by_id:
            raise _error(
                "SOURCE_FILE_NOT_FOUND",
                f"unknown source_file_id: {channel['source_file_id']}")
        source_entry, source_path = provenance_by_id[channel["source_file_id"]]
        canonical_path = _safe_relative_file(
            manifest_dir, channel["canonical_data_file"], "canonical trace")
        canonical_data, _ = _verify_snapshot(
            canonical_path, channel["canonical_data_sha256"],
            f"canonical:{channel_id}", verified, max_bytes=_MAX_TRACE_BYTES)
        canonical_matches = [entry for entry, path in provenance_entries
                             if path == canonical_path and
                             entry["sha256"] == channel["canonical_data_sha256"]]
        if not canonical_matches:
            raise _error("CANONICAL_PROVENANCE_MISMATCH",
                         f"canonical trace is absent from provenance: {channel_id}")
        history = channel["processing_history"]
        if history[0]["input_sha256"] != source_entry["sha256"]:
            raise _error("PROCESSING_PROVENANCE_MISMATCH",
                         f"first processing input does not match source: {channel_id}")
        for left, right in zip(history, history[1:]):
            if left["output_sha256"] != right["input_sha256"]:
                raise _error("PROCESSING_CHAIN_MISMATCH",
                             f"processing hashes are discontinuous: {channel_id}")
        if history[-1]["output_sha256"] != channel["canonical_data_sha256"]:
            raise _error("PROCESSING_CANONICAL_MISMATCH",
                         f"final processing output is not canonical: {channel_id}")
        csv_data = _read_csv(
            canonical_data, observed=True, label=str(canonical_path))
        if channel_id == target["channel_id"]:
            selected = channel
            selected_index = index
            selected_csv = csv_data
            selected_canonical_path = canonical_path
            selected_source_entry = source_entry
            selected_source_path = source_path
    if selected is None:
        raise _error("CHANNEL_NOT_FOUND", "target experiment channel does not exist")

    experiment_timebase = manifest["timebase"]
    outcome = manifest["observed_outcome"]
    policy_path = _verify_policy(
        manifest_dir, manifest["acceptance_policy"], verified)
    _validate_outcome(outcome, clock_id=experiment_timebase["clock_id"])

    frozen = descriptor["frozen_configuration"]
    config_path = _safe_relative_file(
        prediction_path.parent, frozen["file"], "frozen configuration")
    config_data, config_hash = _verify_snapshot(
        config_path, frozen["sha256"], "frozen_configuration", verified,
        max_bytes=_MAX_CONFIGURATION_BYTES)
    configuration = _load_configuration(
        config_data, str(config_path), frozen["format"])
    _validate_document(
        configuration, run_config_schema, "frozen run configuration")
    if (frozen["configuration_schema_version"] !=
            _RUN_CONFIG_SCHEMA_VERSION or
            configuration["schema_version"] != _RUN_CONFIG_SCHEMA_VERSION):
        raise _error(
            "SCHEMA_VERSION_MISMATCH",
            "unsupported frozen run configuration schema")
    config_blockers, unresolved_inputs = _validate_run_configuration(
        configuration, manifest)
    load_linkage = configuration["load_linkage"]
    for field, role in (
            ("pressure_time_history_source", "run_config_pressure_history"),
            ("positive_phase_impulse_source", "run_config_positive_impulse")):
        _verify_load_source(
            config_path.parent, load_linkage[field], role=role,
            run_id=descriptor["run_id"],
            load_model=load_linkage["m1_m3_model"], verified=verified)
    prediction_channel = descriptor["prediction_channel"]
    prediction_data = prediction_channel["prediction_data"]
    prediction_csv_path = _safe_relative_file(
        prediction_path.parent, prediction_data["file"], "prediction trace")
    prediction_csv_data, prediction_hash = _verify_snapshot(
        prediction_csv_path, prediction_data["sha256"], "prediction_trace",
        verified, max_bytes=_MAX_TRACE_BYTES)
    predicted_csv = _read_csv(
        prediction_csv_data, observed=False, label=str(prediction_csv_path))

    generation_reference = descriptor["generation_record"]
    generation_path = _safe_relative_file(
        prediction_path.parent, generation_reference["file"],
        "generation record")
    generation_data, _ = _verify_snapshot(
        generation_path, generation_reference["sha256"],
        "generation_record", verified, max_bytes=_MAX_JSON_BYTES)
    generation_record = _strict_json_bytes(
        generation_data, str(generation_path))
    _validate_document(
        generation_record, generation_record_schema, "generation record")
    if (generation_reference["schema_version"] !=
            _GENERATION_RECORD_SCHEMA_VERSION or
            generation_record["schema_version"] !=
            _GENERATION_RECORD_SCHEMA_VERSION):
        raise _error(
            "SCHEMA_VERSION_MISMATCH", "unsupported generation record schema")
    environment_lock_path = _safe_relative_file(
        generation_path.parent,
        generation_record["execution_environment_lock_file"],
        "execution environment lock")
    _verify(
        environment_lock_path,
        generation_record["execution_environment_lock_sha256"],
        "execution_environment_lock", verified)

    model_revision = descriptor["model_revision"]
    expected_generation_links = {
        "run_id": descriptor["run_id"],
        "model_name": model_revision["model_name"],
        "model_revision": model_revision["revision"],
        "source_commit": model_revision["source_commit"],
        "working_tree_clean": model_revision["working_tree_clean"],
        "configuration_sha256": config_hash,
        "experiment_manifest_sha256": manifest_hash,
        "prediction_trace_sha256": prediction_hash,
        "m7_limit_events_sha256": _canonical_json_sha256(
            descriptor["m7_limit_events"]),
        "channel_id": target["channel_id"],
    }
    for field, expected in expected_generation_links.items():
        if not _same_declared_value(generation_record[field], expected):
            raise _error(
                "GENERATION_RECORD_LINK_MISMATCH",
                f"generation record {field} does not match the descriptor")

    if prediction_channel["prediction_channel_id"] != target["channel_id"]:
        raise _error("CHANNEL_ID_MISMATCH", "prediction and experiment channel IDs differ")
    for prediction_key, experiment_key in (
            ("quantity", "quantity"), ("observable", "observable"),
            ("value_unit", "value_unit"), ("sign_convention", "sign_convention")):
        if prediction_channel[prediction_key] != selected[experiment_key]:
            raise _error("TRACE_METADATA_MISMATCH",
                         f"prediction {prediction_key} differs from experiment")
    expected_pressure = selected["pressure_basis"] or "NOT_APPLICABLE"
    if prediction_channel["pressure_basis"] != expected_pressure:
        raise _error("PRESSURE_BASIS_MISMATCH", "prediction pressure basis differs")

    prediction_timebase = descriptor["timebase"]
    if (prediction_timebase["clock_id"] != experiment_timebase["clock_id"] or
            prediction_timebase["time_zero_definition"] !=
            experiment_timebase["time_zero_definition"]):
        raise _error("TIMEBASE_MISMATCH", "prediction clock or time zero differs")
    _validate_limit_events(
        descriptor["m7_limit_events"],
        time_reference=experiment_timebase["clock_id"])

    mapping = prediction_channel["location_mapping"]
    sensor = selected["sensor"]
    blockers: list[str] = list(config_blockers)
    if sensor["position_status"] != "DOCUMENTED" or sensor["face"] == "UNKNOWN":
        blockers.append(f"LOCATION_NOT_DOCUMENTED:{selected['channel_id']}")
    else:
        _crosscheck_location(sensor, mapping)
    phase_window, phase_status = _positive_phase(
        selected, prediction_channel, selected_index)

    if experiment_timebase["synchronization_status"] == "UNKNOWN":
        blockers.append("TIME_SYNCHRONIZATION_UNKNOWN")
    alignment = selected["time_alignment"]
    if alignment["method"] == "UNKNOWN":
        blockers.append(f"TIME_ALIGNMENT_UNKNOWN:{selected['channel_id']}")
    if experiment_timebase["record_termination"]["reason"] == "UNKNOWN":
        blockers.append("RECORD_TERMINATION_UNKNOWN")
    if not experiment_timebase["comparison_window_s"][
            "declared_before_model_comparison"]:
        blockers.append("COMPARISON_WINDOW_NOT_PREDECLARED")

    window = experiment_timebase["comparison_window_s"]
    comparison_window = (float(window["start_s"]), float(window["end_s"]))
    if comparison_window[1] <= comparison_window[0]:
        raise _error("INVALID_COMPARISON_WINDOW", "comparison end must follow start")
    if outcome["label"] == "FAILURE" and comparison_window[1] > float(
            outcome["last_intact_time_s"]):
        raise _error("COMPARISON_AFTER_LAST_INTACT",
                     "failure-case comparison must end by last intact time")

    observed_times, observed_values, observed_flags = selected_csv
    predicted_times, predicted_values, predicted_flags = predicted_csv
    if (comparison_window[0] < observed_times[0] or
            comparison_window[1] > observed_times[-1] or
            comparison_window[0] < predicted_times[0] or
            comparison_window[1] > predicted_times[-1]):
        raise _error("COMPARISON_WINDOW_REQUIRES_EXTRAPOLATION",
                     "declared comparison window is outside a trace")
    if phase_window is not None and (
            phase_window[0] < observed_times[0] or phase_window[1] > observed_times[-1] or
            phase_window[0] < predicted_times[0] or phase_window[1] > predicted_times[-1]):
        raise _error("POSITIVE_PHASE_REQUIRES_EXTRAPOLATION",
                     "positive phase is outside a trace")
    if phase_window is not None:
        if phase_window[1] <= phase_window[0]:
            raise _error("INVALID_POSITIVE_PHASE", "positive phase end must follow start")
        if phase_status == "CONFIRMED" and not (
                _interval_is_fully_valid(
                    observed_times, observed_flags, *phase_window) and
                _interval_is_fully_valid(
                    predicted_times, predicted_flags, *phase_window)):
            raise _error("POSITIVE_PHASE_NOT_FULLY_VALID",
                         "confirmed positive phase contains missing coverage")

    termination = experiment_timebase["record_termination"]
    uncertainty = selected["uncertainty"]
    observed_location = ValidationLocation(
        position_status=sensor["position_status"], x_m=sensor["x_m"],
        y_m=sensor["y_m"], z_m=sensor["z_m"], z_over_h=sensor["z_over_h"],
        face=sensor["face"], measurement_direction=sensor["measurement_direction"],
        coordinate_system=sensor["coordinate_system"],
        reinforcement_layer_id=sensor.get("reinforcement_layer_id"))
    predicted_location = ValidationLocation(
        position_status="DOCUMENTED", x_m=mapping["x_m"], y_m=mapping["y_m"],
        z_m=mapping["z_m"], z_over_h=mapping["z_over_h"], face=mapping["face"],
        measurement_direction=mapping["measurement_direction"],
        coordinate_system=mapping["coordinate_system"],
        reinforcement_layer_id=mapping["reinforcement_layer_id"])
    trace_common = dict(
        study_id=manifest["study_id"], case_id=manifest["case_id"],
        channel_id=selected["channel_id"], quantity=selected["quantity"],
        observable=selected["observable"], unit=selected["value_unit"],
        sign_convention=selected["sign_convention"],
        clock_id=experiment_timebase["clock_id"],
        time_zero_definition=experiment_timebase["time_zero_definition"],
        synchronization_status=experiment_timebase["synchronization_status"],
        time_alignment_method=alignment["method"],
        time_alignment_offset_s=alignment["offset_s"],
        pressure_basis=selected["pressure_basis"],
        positive_phase_window_s=phase_window,
        positive_phase_capture_status=phase_status)
    observed_trace = ValidationTrace(
        **trace_common, time_s=observed_times, values=observed_values,
        quality_flags=observed_flags, location=observed_location,
        truncated=termination["truncated"], cutoff_time_s=termination["cutoff_time_s"],
        termination_reason=termination["reason"],
        peak_capture_status=termination["peak_capture_status"],
        uncertainty_status=uncertainty["status"],
        standard_uncertainty_si=uncertainty["standard_uncertainty_si"],
        uncertainty_basis=uncertainty["basis"])
    predicted_trace = ValidationTrace(
        **trace_common, time_s=predicted_times, values=predicted_values,
        quality_flags=predicted_flags, location=predicted_location,
        truncated=False, cutoff_time_s=None,
        termination_reason="ACQUISITION_COMPLETE", peak_capture_status="CONFIRMED",
        uncertainty_status="NOT_AVAILABLE", standard_uncertainty_si=None,
        uncertainty_basis="prediction uncertainty not quantified by descriptor")

    identity = ComparisonIdentity(
        study_id=manifest["study_id"], case_id=manifest["case_id"],
        channel_id=selected["channel_id"],
        experiment_manifest_sha256=manifest_hash,
        observed_trace_sha256=selected["canonical_data_sha256"],
        prediction_descriptor_sha256=descriptor_hash,
        prediction_trace_sha256=prediction_hash,
        model_revision=model_revision["revision"],
        configuration_sha256=config_hash)

    source_role = selected_source_entry["role"]
    evidence_source_entry = selected_source_entry
    evidence_source_path = selected_source_path
    assessment = classify_evidence(
        manifest["independence"], source_role=source_role,
        unresolved_model_inputs=unresolved_inputs,
        freeze_record_path=freeze_path,
        source_data_path=evidence_source_path,
        source_data_sha256=evidence_source_entry["sha256"],
        comparison_identity=identity)

    capabilities = descriptor["model_capabilities"]
    metadata = MappingProxyType({
        "run_id": descriptor["run_id"],
        "model_name": model_revision["model_name"],
        "revision": model_revision["revision"],
        "source_commit": model_revision["source_commit"],
        "working_tree_clean": model_revision["working_tree_clean"],
        "configuration_path": str(config_path),
        "configuration_sha256": config_hash,
        "configuration_format": frozen["format"],
        "configuration_schema_version": configuration["schema_version"],
        "generation_record_path": str(generation_path),
        "generation_record_sha256": generation_reference["sha256"],
        "generator_name": generation_record["generator_name"],
        "generator_version": generation_record["generator_version"],
        "generation_completed_at": generation_record["completed_at"],
        "generation_chronology_status": "SELF_DECLARED_ONLY",
        "execution_environment_lock_path": str(environment_lock_path),
        "execution_environment_lock_sha256":
            generation_record["execution_environment_lock_sha256"],
        "model_output_location_id": mapping["model_output_location_id"],
    })
    return LoadedValidationBundle(
        observed=observed_trace, predicted=predicted_trace,
        comparison_window_s=comparison_window, comparison_identity=identity,
        evidence_assessment=assessment,
        blockers=tuple(dict.fromkeys(blockers)),
        unresolved_model_inputs=unresolved_inputs,
        verified_policy_path=policy_path,
        acceptance_policy=MappingProxyType(dict(manifest["acceptance_policy"])),
        model_metadata=metadata,
        model_capabilities=MappingProxyType(dict(capabilities)),
        observed_outcome=MappingProxyType(dict(outcome)),
        m7_limit_events=tuple(
            MappingProxyType(dict(event))
            for event in descriptor["m7_limit_events"]),
        verified_files=tuple(verified))


__all__ = [
    "LoadedValidationBundle", "VerifiedFile", "load_validation_bundle",
    "validate_json_document"
]
