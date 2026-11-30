"""Adapters that connect the frozen M1 contract to HyRAM+ 6.1 BST.

This module does not reproduce the BST equations.  It evaluates the actual
``BST_method`` instance already created by HyRAM+ and translates only its
documented pressure/impulse result into the M1 interface.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math

from hyram import __version__ as HYRAM_VERSION

from .m1 import BSTDataset, HyRAMPointResult, evaluate_m1


ADAPTER_MODEL_VERSION = f"HyRAM+ {HYRAM_VERSION} BST direct adapter 1.1"


def _finite(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _unit_vector(direction):
    values = tuple(_finite(value, "direction component") for value in direction)
    if len(values) != 3:
        raise ValueError("direction must contain exactly three components")
    magnitude = math.sqrt(sum(value * value for value in values))
    if magnitude <= 0.0:
        raise ValueError("direction must be nonzero")
    return tuple(value / magnitude for value in values)


def _bst_key(model):
    mach = _finite(getattr(model, "mach_flame_speed", None),
                   "BST Mach flame speed")
    return f"Mf{mach}"


def bst_dataset_from_hyram_model(model):
    """Describe the exact peak-distance column held by a HyRAM+ BST model."""
    key = _bst_key(model)
    data = getattr(model, "scaled_peak_overpressure_data", None)
    if not isinstance(data, dict) or f"scaled_distance_{key}" not in data:
        raise ValueError("model does not expose the selected BST distance data")
    distances = tuple(float(value) for value in data[f"scaled_distance_{key}"])
    impulse_data = getattr(model, "all_scaled_impulse_data", None)
    impulse_distances = ()
    if impulse_data is not None:
        if not isinstance(impulse_data, dict) or f"scaled_distance_{key}" not in impulse_data:
            raise ValueError("model does not expose the selected BST impulse distance data")
        impulse_distances = tuple(float(value) for value in
                                  impulse_data[f"scaled_distance_{key}"])
    payload = {"hyram_version": HYRAM_VERSION, "key": key,
               "scaled_distances": distances,
               "scaled_overpressures": tuple(float(v) for v in
                   data.get(f"scaled_overpressure_{key}", ())),
               "scaled_impulse_distances": impulse_distances,
               "scaled_impulses": tuple(float(v) for v in
                   (impulse_data or {}).get(f"scaled_impulse_{key}", ()))}
    digest = hashlib.sha256(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()
    return BSTDataset(
        dataset_id=f"HyRAM+-{HYRAM_VERSION}-BST-{key}",
        flame_mach_or_dataset_identifier=key,
        scaled_peak_distance_values=distances,
        scaled_impulse_distance_values=impulse_distances,
        model_version=ADAPTER_MODEL_VERSION,
        config_version=f"sha256:{digest}",
    )


@dataclass(frozen=True)
class HyRAMBSTPointEvaluator:
    """Evaluate the real HyRAM+ BST object at radius ``distance_m``."""

    model: object
    direction: tuple[float, float, float] = (1.0, 0.0, 0.0)
    model_version: str = ADAPTER_MODEL_VERSION

    def evaluate(self, evaluation_distance_m):
        distance = _finite(evaluation_distance_m, "evaluation_distance_m")
        if distance <= 0.0:
            raise ValueError("evaluation_distance_m must be positive")
        origin = tuple(_finite(value, "BST origin component")
                       for value in getattr(self.model, "origin", ()))
        if len(origin) != 3:
            raise ValueError("HyRAM+ BST origin must contain three coordinates")
        direction = _unit_vector(self.direction)
        location = [[origin[index] + distance * direction[index]
                     for index in range(3)]]
        pressure = self.model.calc_overpressure(location)
        impulse = self.model.calc_impulse(location)
        if len(pressure) != 1 or len(impulse) != 1:
            raise ValueError("HyRAM+ BST point evaluation must return one value")
        return HyRAMPointResult(
            incident_peak_pa=float(pressure[0]),
            positive_impulse_pa_s=float(impulse[0]),
        )


def evaluate_m1_from_hyram_bst_model(model, *, wall_distance_m,
                                     direction=(1.0, 0.0, 0.0)):
    """Run frozen M1 using the same in-memory BST object used by HyRAM+."""
    dataset = bst_dataset_from_hyram_model(model)
    evaluator = HyRAMBSTPointEvaluator(model=model, direction=tuple(direction))
    return evaluate_m1(
        z_wall_m=wall_distance_m,
        dataset=dataset,
        flammable_mass_kg=getattr(model, "flammable_mass", None),
        ambient_pressure_pa=getattr(model, "ambient_pressure", None),
        hyram_evaluator=evaluator,
        explosion_energy_j=getattr(model, "energy", None),
    )


def evaluate_m1_distance_sweep_from_hyram_bst_model(
        model, distances_m, *, direction=(1.0, 0.0, 0.0)):
    """Evaluate M1 at each explicitly requested distance using HyRAM+ BST.

    The sweep is a reporting/plotting operation.  Every point is still
    evaluated by the actual HyRAM+ ``calc_overpressure``/``calc_impulse``
    methods; no inverse-square or other distance approximation is introduced.
    """
    if isinstance(distances_m, (str, bytes)):
        raise ValueError("distances_m must be a finite increasing sequence")
    distances = tuple(_finite(value, "distance") for value in distances_m)
    if (not distances or any(value <= 0.0 for value in distances)
            or any(b <= a for a, b in zip(distances, distances[1:]))):
        raise ValueError("distances_m must be a finite increasing sequence")
    return tuple(
        evaluate_m1_from_hyram_bst_model(
            model, wall_distance_m=distance, direction=direction)
        for distance in distances
    )
