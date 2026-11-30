"""Bounded M6 material reductions needed by M7 and result figures.

The summary is lossless for the current M7 material-limit calculations.  It
does not retain the full concrete-fiber history; callers needing that research
diagnostic must explicitly request the legacy full-history storage mode.
"""

from dataclasses import dataclass
from pathlib import Path
import errno
import hashlib
import json
import math
import pickle
import shutil
import zipfile

import numpy as np


MATERIAL_SUMMARY_VERSION = "M6-M7-material-assessment-summary-v2"
MATERIAL_SUMMARY_FORMAT = "npz-batch-summary-v2"


@dataclass(frozen=True)
class MaterialCriticalState:
    time_index: int
    z_index: int
    fiber_index: int
    strain: float
    stress_pa: float


@dataclass(frozen=True)
class MaterialAssessmentSummary:
    """Versioned sufficient statistics for the current M7 assessment.

    Steel histories are retained only for steel fibers because the result
    figures show the eventual critical steel trace.  Concrete retains its
    time-wise compression envelope and per-fiber minima.  The complete
    time×z×concrete-fiber tensor is deliberately absent.
    """

    contract_version: str
    time_count: int
    section_z_m: tuple[float, ...]
    fiber_ids: tuple[str, ...]
    material_types: tuple[str, ...]
    fiber_y_m: tuple[float, ...]
    fiber_area_m2: tuple[float, ...]
    provider_version: str | None
    steel_fiber_indices: tuple[int, ...]
    concrete_fiber_indices: tuple[int, ...]
    steel_max_abs_states: tuple[MaterialCriticalState, ...]
    steel_max_tension_states: tuple[MaterialCriticalState, ...]
    concrete_min_states: tuple[MaterialCriticalState, ...]
    steel_strain_history: object
    concrete_compression_strain: object
    concrete_compression_z_index: object
    concrete_compression_fiber_index: object
    source_shape: tuple[int, int, int]


_summary_worker_args = None


def _initialize_summary_worker(backbone, provider, height, segments, axial):
    global _summary_worker_args
    _summary_worker_args = (backbone, provider, height, segments, axial)


def _evaluate_history(backbone, provider, displacement, height, segments, axial):
    from .compiled_history import section_histories
    from .m6 import _section_histories
    data = section_histories(
        backbone, provider, displacement, height, segments, axial)
    if data is None:
        data = _section_histories(
            backbone, provider, displacement, height, segments, axial)
    return data


def _metadata(data):
    return tuple(data[i] for i in (0, 9, 10, 11, 12, 13))


def _reduce_batch(start, data):
    z, ids, kinds, _, _, _ = _metadata(data)
    curvature = np.asarray(data[1], dtype=float)
    moment = np.asarray(data[2], dtype=float)
    strain = np.asarray(data[3], dtype=float)
    stress = np.asarray(data[4], dtype=float)
    expected = (len(curvature), len(z), len(ids))
    if (curvature.shape != expected[:2] or moment.shape != expected[:2]
            or strain.shape != expected or stress.shape != expected
            or not np.isfinite(curvature).all()
            or not np.isfinite(moment).all()
            or not np.isfinite(strain).all()
            or not np.isfinite(stress).all()):
        raise ValueError("invalid material-summary batch")

    steel = tuple(i for i, kind in enumerate(kinds) if kind == "STEEL")
    concrete = tuple(i for i, kind in enumerate(kinds) if kind == "CONCRETE")
    steel_history = strain[:, :, steel]

    ns = len(steel)
    steel_abs = np.empty(ns)
    steel_time = np.empty(ns, dtype=np.int64)
    steel_z = np.empty(ns, dtype=np.int64)
    steel_strain = np.empty(ns)
    steel_stress = np.empty(ns)
    steel_tension = np.empty(ns)
    steel_tension_time = np.empty(ns, dtype=np.int64)
    steel_tension_z = np.empty(ns, dtype=np.int64)
    steel_tension_strain = np.empty(ns)
    steel_tension_stress = np.empty(ns)
    for j, fiber in enumerate(steel):
        values = np.abs(strain[:, :, fiber]).ravel()
        # M7's historical tuple max selects the latest time/z/fiber on ties.
        flat_index = len(values) - 1 - int(np.argmax(values[::-1]))
        ti, zi = (int(v) for v in np.unravel_index(
            flat_index, strain[:, :, fiber].shape))
        steel_abs[j] = values[flat_index]
        steel_time[j] = start + ti
        steel_z[j] = zi
        steel_strain[j] = strain[ti, zi, fiber]
        steel_stress[j] = stress[ti, zi, fiber]

        # Rupture is a tensile-only limit.  Retain its signed governing state
        # separately from the absolute-strain state used for yielding.
        values = strain[:, :, fiber].ravel()
        flat_index = len(values) - 1 - int(np.argmax(values[::-1]))
        ti, zi = (int(v) for v in np.unravel_index(
            flat_index, strain[:, :, fiber].shape))
        steel_tension[j] = values[flat_index]
        steel_tension_time[j] = start + ti
        steel_tension_z[j] = zi
        steel_tension_strain[j] = strain[ti, zi, fiber]
        steel_tension_stress[j] = stress[ti, zi, fiber]

    nc = len(concrete)
    concrete_min = np.empty(nc)
    concrete_time = np.empty(nc, dtype=np.int64)
    concrete_z = np.empty(nc, dtype=np.int64)
    concrete_stress = np.empty(nc)
    for j, fiber in enumerate(concrete):
        values = strain[:, :, fiber].ravel()
        # M7's historical tuple min selects the earliest time/z/fiber on ties.
        flat_index = int(np.argmin(values))
        ti, zi = (int(v) for v in np.unravel_index(
            flat_index, strain[:, :, fiber].shape))
        concrete_min[j] = values[flat_index]
        concrete_time[j] = start + ti
        concrete_z[j] = zi
        concrete_stress[j] = stress[ti, zi, fiber]

    if concrete:
        values = strain[:, :, concrete]
        flat = values.reshape(len(values), -1)
        locations = np.argmin(flat, axis=1)
        compression = flat[np.arange(len(flat)), locations]
        compression_z = locations // len(concrete)
        compression_fiber = np.asarray(concrete, dtype=np.int64)[
            locations % len(concrete)]
    else:
        compression = np.empty(len(strain))
        compression.fill(np.nan)
        compression_z = np.full(len(strain), -1, dtype=np.int64)
        compression_fiber = np.full(len(strain), -1, dtype=np.int64)

    return {
        "curvature": curvature,
        "moment": moment,
        "steel_history": steel_history,
        "compression": compression,
        "compression_z": compression_z,
        "compression_fiber": compression_fiber,
        "steel_abs": steel_abs,
        "steel_time": steel_time,
        "steel_z": steel_z,
        "steel_strain": steel_strain,
        "steel_stress": steel_stress,
        "steel_tension": steel_tension,
        "steel_tension_time": steel_tension_time,
        "steel_tension_z": steel_tension_z,
        "steel_tension_strain": steel_tension_strain,
        "steel_tension_stress": steel_tension_stress,
        "concrete_min": concrete_min,
        "concrete_time": concrete_time,
        "concrete_z": concrete_z,
        "concrete_stress": concrete_stress,
    }


def _summary_worker(task):
    start, displacement = task
    backbone, provider, height, segments, axial = _summary_worker_args
    data = _evaluate_history(
        backbone, provider, displacement, height, segments, axial)
    return start, _metadata(data), _reduce_batch(start, data)


def _atomic_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, separators=(",", ":")),
                         encoding="utf-8")
    temporary.replace(path)


def _batch_path(directory, start):
    return directory / f"summary_{start}.npz"


def _file_sha256(path):
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise ValueError(
            f"material summary checkpoint batch {path.stem} is missing, "
            "corrupt, or modified") from exc
    return digest.hexdigest()


def _write_batch(directory, start, batch):
    needed = sum(value.nbytes for value in batch.values()) + 64 * 1024**2
    if shutil.disk_usage(directory).free < needed:
        raise OSError(errno.ENOSPC,
                      "Insufficient space for next material-summary batch")
    path = _batch_path(directory, start)
    temporary = path.with_suffix(".npz.tmp")
    with temporary.open("wb") as stream:
        np.savez_compressed(stream, **batch)
    temporary.replace(path)


def _load_batch(directory, start):
    required = (
        "curvature", "moment", "steel_history", "compression",
        "compression_z", "compression_fiber", "steel_abs",
        "steel_time", "steel_z", "steel_strain", "steel_stress",
        "steel_tension", "steel_tension_time", "steel_tension_z",
        "steel_tension_strain", "steel_tension_stress",
        "concrete_min", "concrete_time", "concrete_z",
        "concrete_stress")
    try:
        with np.load(_batch_path(directory, start), allow_pickle=False) as data:
            return {name: np.asarray(data[name]).copy() for name in required}
    except (OSError, ValueError, KeyError, EOFError,
            zipfile.BadZipFile) as exc:
        raise ValueError(
            f"material summary checkpoint batch {start} is missing, corrupt, "
            "or modified") from exc


def _verified_batch(directory, start, expected_sha256):
    path = _batch_path(directory, start)
    if _file_sha256(path) != expected_sha256:
        raise ValueError(
            f"material summary checkpoint batch {start} is missing, corrupt, "
            "or modified")
    return _load_batch(directory, start)


def _validate_stored_batch(batch, *, start, stop, metadata):
    z, _, kinds, _, _, _ = metadata
    count = stop - start
    nz = len(z)
    ns = sum(kind == "STEEL" for kind in kinds)
    nc = sum(kind == "CONCRETE" for kind in kinds)
    shapes = {
        "curvature": (count, nz), "moment": (count, nz),
        "steel_history": (count, nz, ns), "compression": (count,),
        "compression_z": (count,), "compression_fiber": (count,),
        "steel_abs": (ns,), "steel_time": (ns,), "steel_z": (ns,),
        "steel_strain": (ns,), "steel_stress": (ns,),
        "steel_tension": (ns,), "steel_tension_time": (ns,),
        "steel_tension_z": (ns,), "steel_tension_strain": (ns,),
        "steel_tension_stress": (ns,),
        "concrete_min": (nc,), "concrete_time": (nc,),
        "concrete_z": (nc,), "concrete_stress": (nc,),
    }
    if any(batch[name].shape != shape for name, shape in shapes.items()):
        raise ValueError(
            f"material summary checkpoint batch {start} shape mismatch")
    integer_names = (
        "compression_z", "compression_fiber", "steel_time", "steel_z",
        "steel_tension_time", "steel_tension_z", "concrete_time",
        "concrete_z")
    if any(batch[name].dtype.kind not in "iu" for name in integer_names):
        raise ValueError(
            f"material summary checkpoint batch {start} index type mismatch")
    finite_names = (
        "curvature", "moment", "steel_history", "steel_abs",
        "steel_strain", "steel_stress", "steel_tension",
        "steel_tension_strain", "steel_tension_stress", "concrete_min",
        "concrete_stress")
    if any(not np.isfinite(batch[name]).all() for name in finite_names):
        raise ValueError(
            f"material summary checkpoint batch {start} contains NaN or Inf")
    if ns and (np.any(batch["steel_time"] < start)
               or np.any(batch["steel_time"] >= stop)
               or np.any(batch["steel_z"] < 0)
               or np.any(batch["steel_z"] >= nz)):
        raise ValueError(
            f"material summary checkpoint batch {start} steel index mismatch")
    if ns and (np.any(batch["steel_tension_time"] < start)
               or np.any(batch["steel_tension_time"] >= stop)
               or np.any(batch["steel_tension_z"] < 0)
               or np.any(batch["steel_tension_z"] >= nz)):
        raise ValueError(
            f"material summary checkpoint batch {start} steel index mismatch")
    if nc:
        concrete = tuple(i for i, kind in enumerate(kinds)
                         if kind == "CONCRETE")
        if (not np.isfinite(batch["compression"]).all()
                or np.any(batch["compression_z"] < 0)
                or np.any(batch["compression_z"] >= nz)
                or any(int(value) not in concrete
                       for value in batch["compression_fiber"])
                or np.any(batch["concrete_time"] < start)
                or np.any(batch["concrete_time"] >= stop)
                or np.any(batch["concrete_z"] < 0)
                or np.any(batch["concrete_z"] >= nz)):
            raise ValueError(
                f"material summary checkpoint batch {start} concrete index mismatch")


def _manifest_metadata(metadata):
    z, ids, kinds, y, area, provider = metadata
    return {
        "section_z_m": list(z), "fiber_ids": list(ids),
        "material_types": list(kinds), "fiber_y_m": list(y),
        "fiber_area_m2": list(area), "provider_version": provider,
    }


def _merge_batches(batches, metadata, time_count):
    z, ids, kinds, y, area, provider = metadata
    steel = tuple(i for i, kind in enumerate(kinds) if kind == "STEEL")
    concrete = tuple(i for i, kind in enumerate(kinds) if kind == "CONCRETE")
    curvature = np.concatenate([batch["curvature"] for batch in batches])
    moment = np.concatenate([batch["moment"] for batch in batches])
    steel_history = np.concatenate(
        [batch["steel_history"] for batch in batches])
    compression = np.concatenate([batch["compression"] for batch in batches])
    compression_z = np.concatenate(
        [batch["compression_z"] for batch in batches])
    compression_fiber = np.concatenate(
        [batch["compression_fiber"] for batch in batches])
    if len(curvature) != time_count:
        raise ValueError("material summary time axis mismatch")

    steel_states = []
    steel_tension_states = []
    for j, fiber in enumerate(steel):
        candidates = []
        for batch in batches:
            candidates.append((
                float(batch["steel_abs"][j]),
                int(batch["steel_time"][j]),
                int(batch["steel_z"][j]), fiber,
                float(batch["steel_strain"][j]),
                float(batch["steel_stress"][j])))
        _, ti, zi, fi, strain, stress = max(candidates)
        steel_states.append(MaterialCriticalState(
            ti, zi, fi, strain, stress))

        candidates = []
        for batch in batches:
            candidates.append((
                float(batch["steel_tension"][j]),
                int(batch["steel_tension_time"][j]),
                int(batch["steel_tension_z"][j]), fiber,
                float(batch["steel_tension_strain"][j]),
                float(batch["steel_tension_stress"][j])))
        _, ti, zi, fi, strain, stress = max(candidates)
        steel_tension_states.append(MaterialCriticalState(
            ti, zi, fi, strain, stress))

    concrete_states = []
    for j, fiber in enumerate(concrete):
        candidates = []
        for batch in batches:
            candidates.append((
                float(batch["concrete_min"][j]),
                int(batch["concrete_time"][j]),
                int(batch["concrete_z"][j]), fiber,
                float(batch["concrete_stress"][j])))
        strain, ti, zi, fi, stress = min(candidates)
        concrete_states.append(MaterialCriticalState(
            ti, zi, fi, strain, stress))

    for values in (steel_history, compression, compression_z,
                   compression_fiber):
        values.setflags(write=False)

    summary = MaterialAssessmentSummary(
        contract_version=MATERIAL_SUMMARY_VERSION,
        time_count=time_count,
        section_z_m=tuple(float(value) for value in z),
        fiber_ids=tuple(ids), material_types=tuple(kinds),
        fiber_y_m=tuple(float(value) for value in y),
        fiber_area_m2=tuple(float(value) for value in area),
        provider_version=provider,
        steel_fiber_indices=steel, concrete_fiber_indices=concrete,
        steel_max_abs_states=tuple(steel_states),
        steel_max_tension_states=tuple(steel_tension_states),
        concrete_min_states=tuple(concrete_states),
        steel_strain_history=steel_history,
        concrete_compression_strain=compression,
        concrete_compression_z_index=compression_z,
        concrete_compression_fiber_index=compression_fiber,
        source_shape=(time_count, len(z), len(ids)))
    return curvature, moment, summary


def build_material_assessment_summary(
        result, backbone, provider, segments, axial, workers,
        directory=None, batch_size=16, progress=None):
    """Evaluate bounded batches and retain only M7/figure sufficient data."""
    if not isinstance(workers, int) or isinstance(workers, bool) or workers <= 0:
        raise ValueError("material_summary_workers must be a positive integer")
    if not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError("material_summary_batch_size must be positive")
    if not result.time_s:
        raise ValueError("material summary requires a nonempty response")

    probe = _evaluate_history(
        backbone, provider, result.displacement_m[:1], result.wall_height_m,
        segments, axial)
    metadata = _metadata(probe)
    starts = list(range(0, len(result.time_s), batch_size))
    completed = set()
    state = None
    storage = Path(directory) if directory is not None else None
    if storage is not None:
        # A signature is needed only for a persistent checkpoint.  Keeping
        # transient, single-process reduction free of serialization also
        # supports valid providers with intentionally unpickleable state.
        signature = hashlib.sha256(pickle.dumps((
            MATERIAL_SUMMARY_VERSION, result.time_s, result.displacement_m,
            backbone, provider, result.wall_height_m, segments, axial,
            batch_size))).hexdigest()
        storage.mkdir(parents=True, exist_ok=True)
        manifest = storage / "summary_manifest.json"
        if manifest.exists():
            try:
                state = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise ValueError(
                    "material summary checkpoint manifest is corrupt") from exc
            if (state.get("signature") != signature
                    or state.get("format") != MATERIAL_SUMMARY_FORMAT
                    or state.get("contract_version") != MATERIAL_SUMMARY_VERSION
                    or state.get("metadata") != _manifest_metadata(metadata)):
                raise ValueError("material summary checkpoint input mismatch")
            completed_values = state.get("completed")
            if (not isinstance(completed_values, list)
                    or any(type(value) is not int
                           for value in completed_values)
                    or len(set(completed_values)) != len(completed_values)
                    or not set(completed_values).issubset(starts)):
                raise ValueError(
                    "material summary checkpoint completed batches are invalid")
            hashes = state.get("batch_sha256")
            expected_hash_keys = {str(value) for value in completed_values}
            if (not isinstance(hashes, dict)
                    or set(hashes) != expected_hash_keys
                    or any(not isinstance(value, str) or len(value) != 64
                           or any(character not in "0123456789abcdef"
                                  for character in value)
                           for value in hashes.values())):
                raise ValueError(
                    "material summary checkpoint batch hashes are invalid")
            completed = set(completed_values)
            for start in completed:
                batch = _verified_batch(storage, start, hashes[str(start)])
                _validate_stored_batch(
                    batch, start=start,
                    stop=min(start + batch_size, len(result.time_s)),
                    metadata=metadata)
        elif any(storage.iterdir()):
            raise ValueError(
                "Unowned material-summary directory; choose a new directory")
        else:
            state = {
                "signature": signature, "format": MATERIAL_SUMMARY_FORMAT,
                "contract_version": MATERIAL_SUMMARY_VERSION,
                "metadata": _manifest_metadata(metadata), "completed": [],
                "batch_sha256": {}}
            _atomic_json(manifest, state)

    tasks = [(start, result.displacement_m[start:start + batch_size])
             for start in starts if start not in completed]
    args = (backbone, provider, result.wall_height_m, segments, axial)
    if workers == 1:
        _initialize_summary_worker(*args)
        generated = map(_summary_worker, tasks)
    else:
        from concurrent.futures import ProcessPoolExecutor
        pool = ProcessPoolExecutor(
            max_workers=workers, initializer=_initialize_summary_worker,
            initargs=args)
        generated = pool.map(_summary_worker, tasks)
    try:
        transient = {}
        for start, returned_metadata, batch in generated:
            if returned_metadata != metadata:
                raise ValueError("parallel material summary metadata mismatch")
            if storage is None:
                transient[start] = batch
            else:
                _write_batch(storage, start, batch)
                digest = _file_sha256(_batch_path(storage, start))
                _validate_stored_batch(
                    _load_batch(storage, start), start=start,
                    stop=min(start + batch_size, len(result.time_s)),
                    metadata=metadata)
                state["completed"].append(start)
                state["completed"].sort()
                state["batch_sha256"][str(start)] = digest
                _atomic_json(storage / "summary_manifest.json", state)
            if progress:
                progress(
                    f"Material summary: {min(start + batch_size, len(result.time_s))}/"
                    f"{len(result.time_s)} time steps reduced")
    finally:
        if workers != 1:
            pool.shutdown()

    if storage is None:
        batches = [transient[start] for start in starts]
    else:
        batches = []
        for start in starts:
            batch = _verified_batch(
                storage, start, state["batch_sha256"][str(start)])
            _validate_stored_batch(
                batch, start=start,
                stop=min(start + batch_size, len(result.time_s)),
                metadata=metadata)
            batches.append(batch)
    return _merge_batches(batches, metadata, len(result.time_s))
