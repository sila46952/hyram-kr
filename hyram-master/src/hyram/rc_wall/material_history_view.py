"""Read-only material-history reductions; never alter solver state."""
import numpy as np
from .history_storage import all_finite


def concrete_compression_history(result):
    """Time-wise compression envelope over every z and concrete fiber.

    The governing fiber may change with time. Positive-only sections have
    zero compression demand. Fixed-fiber histories remain in the result.
    """
    summary = getattr(result, 'material_assessment_summary', None)
    if summary is not None:
        from .material_summary import (
            MATERIAL_SUMMARY_VERSION, MaterialAssessmentSummary)
        if (not isinstance(summary, MaterialAssessmentSummary)
                or summary.contract_version != MATERIAL_SUMMARY_VERSION):
            raise ValueError('INVALID_MATERIAL_SUMMARY_FOR_COMPRESSION_ENVELOPE')
        minimum = np.asarray(summary.concrete_compression_strain, dtype=float)
        locations = np.asarray(
            summary.concrete_compression_z_index, dtype=int)
        fibers = np.asarray(
            summary.concrete_compression_fiber_index, dtype=int)
        if (minimum.shape != (len(result.time_s),)
                or locations.shape != minimum.shape
                or fibers.shape != minimum.shape
                or not np.isfinite(minimum).all()):
            raise ValueError('INVALID_MATERIAL_SUMMARY_FOR_COMPRESSION_ENVELOPE')
        return np.minimum(minimum, 0.0), locations, fibers

    strains = np.asarray(result.material_strain, dtype=float)
    indices = [i for i, kind in enumerate(result.material_types)
               if kind == 'CONCRETE']
    if (strains.ndim != 3 or not indices
            or strains.shape != (len(result.time_s), len(result.section_z_m),
                                 len(result.material_fiber_ids))
            or len(result.material_types) != strains.shape[2]
            or not all_finite(strains)):
        raise ValueError('INVALID_MATERIAL_HISTORY_FOR_COMPRESSION_ENVELOPE')
    minimum = np.empty(len(result.time_s))
    locations = np.empty(len(result.time_s), dtype=int)
    # Identical reduction order, bounded temporary allocation for disk histories.
    for start in range(0, len(result.time_s), 16):
        values = strains[start:start+16, :, indices]
        flat = values.reshape(len(values), -1)
        local = np.argmin(flat, axis=1)
        locations[start:start+len(values)] = local
        minimum[start:start+len(values)] = flat[np.arange(len(values)), local]
    return (np.minimum(minimum, 0.0), locations // len(indices),
            np.asarray(indices)[locations % len(indices)])


def critical_steel_strain_history(result, critical):
    """Return the fixed-z/fiber trace named by an M7 critical record."""
    fiber_index = tuple(result.material_fiber_ids).index(
        critical['fiber_id'])
    z_index = tuple(result.section_z_m).index(critical['section_z_m'])
    summary = getattr(result, 'material_assessment_summary', None)
    if summary is not None:
        from .material_summary import (
            MATERIAL_SUMMARY_VERSION, MaterialAssessmentSummary)
        if (not isinstance(summary, MaterialAssessmentSummary)
                or summary.contract_version != MATERIAL_SUMMARY_VERSION
                or fiber_index not in summary.steel_fiber_indices):
            raise ValueError('INVALID_MATERIAL_SUMMARY_FOR_STEEL_TRACE')
        steel_index = summary.steel_fiber_indices.index(fiber_index)
        values = np.asarray(summary.steel_strain_history, dtype=float)
        expected = (len(result.time_s), len(result.section_z_m),
                    len(summary.steel_fiber_indices))
        if values.shape != expected or not np.isfinite(values).all():
            raise ValueError('INVALID_MATERIAL_SUMMARY_FOR_STEEL_TRACE')
        return values[:, z_index, steel_index]
    strains = np.asarray(result.material_strain, dtype=float)
    return strains[:, z_index, fiber_index]
