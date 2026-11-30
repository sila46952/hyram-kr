"""M1 validates/processes external HyRAM+ BST selected-distance P_so,max/I+.

The provider owns the blast physics; M1 does not reimplement the BST model.
Distance, mass and applicability are retained as audit metadata for M2 input.
"""

from dataclasses import asdict, dataclass, field
import math
from typing import Protocol, runtime_checkable


HYDROGEN_HEAT_OF_COMBUSTION_J_KG = 1.20e8
M1_MODEL_VERSION = "M1 BST wall-distance interface 1.2"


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
class BSTDataset:
    dataset_id: str
    flame_mach_or_dataset_identifier: str
    scaled_peak_distance_values: tuple[float, ...]
    model_version: str
    config_version: str
    scaled_impulse_distance_values: tuple[float, ...] = field(default_factory=tuple)

    def __post_init__(self):
        values = tuple(
            _positive(v, "scaled peak distance")
            for v in self.scaled_peak_distance_values
        )
        if len(values) < 2 or any(
                b < a for a, b in zip(values, values[1:])):
            raise ValueError(
                "scaled_peak_distance_values must be an ordered BST dataset column")
        if not all(isinstance(v, str) and v.strip() for v in (
                self.dataset_id, self.flame_mach_or_dataset_identifier,
                self.model_version, self.config_version)):
            raise ValueError("dataset identifiers and versions are required")
        object.__setattr__(self, "scaled_peak_distance_values", values)
        impulse = tuple(_positive(v, "scaled impulse distance")
                        for v in self.scaled_impulse_distance_values)
        if impulse and (len(impulse) < 2 or any(
                b < a for a, b in zip(impulse, impulse[1:]))):
            raise ValueError("scaled_impulse_distance_values must be ordered")
        object.__setattr__(self, "scaled_impulse_distance_values", impulse)
        if self.z_prime_min > self.z_prime_max:
            raise ValueError("BST pressure and impulse domains do not overlap")

    @property
    def z_prime_min(self):
        return max(self.scaled_peak_distance_values[0],
                   self.scaled_impulse_distance_values[0]
                   if self.scaled_impulse_distance_values else 0.0)

    @property
    def z_prime_max(self):
        return min(self.scaled_peak_distance_values[-1],
                   self.scaled_impulse_distance_values[-1]
                   if self.scaled_impulse_distance_values else math.inf)


@dataclass(frozen=True)
class HyRAMPointResult:
    """Pressure and impulse returned by HyRAM+ at the requested distance."""

    incident_peak_pa: float
    positive_impulse_pa_s: float


@runtime_checkable
class HyRAMEvaluator(Protocol):
    """Required adapter around the actual HyRAM+ evaluation-point API."""

    model_version: str

    def evaluate(self, evaluation_distance_m: float) -> HyRAMPointResult: ...


@dataclass(frozen=True)
class M1Result:
    status: str
    z_wall_m: float | None = None
    z_max_m: float | None = None
    evaluation_distance_m: float | None = None
    flammable_mass_kg: float | None = None
    z_prime_max: float | None = None
    ambient_pressure_pa: float | None = None
    hydrogen_heat_of_combustion_j_kg: float = HYDROGEN_HEAT_OF_COMBUSTION_J_KG
    incident_peak_pa: float | None = None
    positive_impulse_pa_s: float | None = None
    can_run_m2: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    bst_dataset_id: str | None = None
    flame_mach_or_dataset_identifier: str | None = None
    model_version: str = M1_MODEL_VERSION
    hyram_model_version: str | None = None
    config_version: str | None = None
    explosion_energy_j: float | None = None
    energy_length_scale_m: float | None = None
    z_min_m: float | None = None
    z_prime_min: float | None = None
    energy_source: str = "HYDROGEN_DEFAULT"
    impulse_domain_checked: bool = False

    def to_dict(self):
        return asdict(self)


def _result_value(result, name):
    if isinstance(result, dict):
        if name not in result:
            raise ValueError(f"HyRAM+ result is missing {name}")
        return result[name]
    try:
        return getattr(result, name)
    except AttributeError as exc:
        raise ValueError(f"HyRAM+ result is missing {name}") from exc


def evaluate_m1(*, z_wall_m, dataset: BSTDataset, flammable_mass_kg,
                ambient_pressure_pa, hyram_evaluator=None,
                explosion_energy_j=None):
    """Check the BST domain, then evaluate HyRAM+ exactly at ``z_wall_m``."""
    audit = {}
    try:
        z_wall = _positive(z_wall_m, "z_wall_m")
        mass = _positive(flammable_mass_kg, "flammable_mass_kg")
        p0 = _positive(ambient_pressure_pa, "ambient_pressure_pa")
        if not isinstance(dataset, BSTDataset):
            raise ValueError("dataset must be a validated BSTDataset")

        energy = (2.0 * mass * HYDROGEN_HEAT_OF_COMBUSTION_J_KG
                  if explosion_energy_j is None else
                  _positive(explosion_energy_j, "explosion_energy_j"))
        length = (energy / p0) ** (1.0 / 3.0)
        z_max = dataset.z_prime_max * length
        z_min = dataset.z_prime_min * length
        audit = dict(
            z_wall_m=z_wall,
            z_max_m=z_max,
            flammable_mass_kg=mass,
            z_prime_max=dataset.z_prime_max,
            ambient_pressure_pa=p0,
            bst_dataset_id=dataset.dataset_id,
            flame_mach_or_dataset_identifier=(
                dataset.flame_mach_or_dataset_identifier),
            hyram_model_version=dataset.model_version,
            config_version=dataset.config_version,
            explosion_energy_j=energy,
            energy_length_scale_m=length,
            z_min_m=z_min,
            z_prime_min=dataset.z_prime_min,
            energy_source=("HYDROGEN_DEFAULT" if explosion_energy_j is None
                           else "HYRAM_MODEL"),
            impulse_domain_checked=bool(dataset.scaled_impulse_distance_values),
        )

        # Preserve the inclusive z_wall == z_max boundary despite the final
        # binary floating-point rounding of the cube-root calculation.
        at_upper_boundary = math.isclose(
            z_wall, z_max, rel_tol=1.0e-12, abs_tol=1.0e-12)
        at_lower_boundary = math.isclose(
            z_wall, z_min, rel_tol=1.0e-12, abs_tol=1.0e-12)
        if ((z_wall > z_max and not at_upper_boundary)
                or (z_wall < z_min and not at_lower_boundary)):
            return M1Result(
                status="OUT_OF_BST_DOMAIN",
                error_code="OUT_OF_BST_DOMAIN",
                warnings=(
                    "z_wall is outside the selected BST tabulated distance domain; "
                    "endpoint clipping is not a valid pressure/impulse prediction",),
                **audit,
            )

        if hyram_evaluator is None or not callable(
                getattr(hyram_evaluator, "evaluate", None)):
            return M1Result(
                status="CONFIG_REQUIRED",
                error_code="HYRAM_EVALUATOR_NOT_CONFIGURED",
                warnings=(
                    "A HyRAM+ adapter with evaluate(z_wall_m) is required",),
                **audit,
            )

        # z_wall is the evaluation point. It is not compared with a second,
        # independently supplied distance and is never interpolated by M1.
        point_result = hyram_evaluator.evaluate(z_wall)
        peak = _positive(
            _result_value(point_result, "incident_peak_pa"),
            "incident_peak_pa",
        )
        impulse = _positive(
            _result_value(point_result, "positive_impulse_pa_s"),
            "positive_impulse_pa_s",
        )
        evaluator_version = getattr(hyram_evaluator, "model_version", None)
        if isinstance(evaluator_version, str) and evaluator_version.strip():
            audit["hyram_model_version"] = evaluator_version
        return M1Result(
            status="OK",
            evaluation_distance_m=z_wall,
            incident_peak_pa=peak,
            positive_impulse_pa_s=impulse,
            can_run_m2=True,
            **audit,
        )
    except (TypeError, ValueError, OverflowError) as exc:
        return M1Result(
            status="INVALID_INPUT",
            error_code="INVALID_INPUT",
            warnings=(str(exc),),
            **audit,
        )
    except Exception as exc:
        return M1Result(
            status="HYRAM_EVALUATION_FAILED",
            error_code="HYRAM_EVALUATION_FAILED",
            warnings=(str(exc),),
            **audit,
        )
