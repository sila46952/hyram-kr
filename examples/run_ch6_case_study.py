import json
import sys
from pathlib import Path

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[1]
PROJECT = REPO_ROOT / "hyram-master"
sys.path.insert(0, str(PROJECT / "src"))

from hyram.qra.kr_segment_risk import (  # noqa: E402
    EQUIPMENT_DEFINITIONS,
    classify_wall_damage_sdof,
    run_kr_segment_analysis,
)


OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True)

EQUIPMENT = ["compressor", "storage", "dispenser", "vehicle"]
LEAK_SIZES = [0.01, 0.1, 1.0, 10.0, 100.0]
DISTANCES_M = [5.0, 8.0, 10.0, 13.0, 15.0, 18.0, 20.0, 25.0, 30.0]
MACH_VALUES = [0.35, 0.70, 1.0, 1.4, 2.0, 3.0, 5.2]
PIPE_DIAMETERS_MM = [10.0, 12.0, 15.0]
THICKNESSES_M = [0.20, 0.25, 0.30, 0.35, 0.40]
REBAR_RATIOS_PCT = [0.1534, 0.20, 0.30, 0.40, 0.50]

REFERENCE_DISTANCE_M = 13.0
REFERENCE_PIPE_M = 0.012
REFERENCE_RH = 0.65
REFERENCE_MACH = 5.2

WALL = {
    "x": REFERENCE_DISTANCE_M,
    "y_min": -2.0,
    "y_max": 2.0,
    "height": 2.0,
    "thickness": 0.20,
    "installed": True,
    "type": "reinforced_concrete",
}
WALL_SPEC = {
    "thickness_m": 0.20,
    "fc_mpa": 24.0,
    "rho_pct": 0.1534,
    "fy_mpa": 400.0,
}


def clean(value):
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {key: clean(val) for key, val in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(val) for val in value]
    return value


def design(distance=REFERENCE_DISTANCE_M, mach=REFERENCE_MACH,
           pipe_m=REFERENCE_PIPE_M, locations=None):
    locations = locations or [[distance, 0.0, 1.0]]
    return {
        "pipe_inner_diam": pipe_m,
        "rel_humid": REFERENCE_RH,
        "amb_temp": 288.15,
        "amb_pres": 101325.0,
        "bst_flame_speed": mach,
        "locations": locations,
        "occupant_counts": [1] * len(locations),
        "occupant_hours": [1] * len(locations),
        "kgs_code": "FP216",
    }


def run(equipment="compressor", grade="700bar", distance=REFERENCE_DISTANCE_M,
        mach=REFERENCE_MACH, pipe_m=REFERENCE_PIPE_M, locations=None):
    wall = dict(WALL)
    wall["x"] = distance
    print(
        f"run equipment={equipment} grade={grade} distance={distance:g} "
        f"mach={mach:g} pipe={pipe_m * 1000:g} mm",
        flush=True,
    )
    return run_kr_segment_analysis(
        equipment,
        station_type=grade,
        design_variables=design(distance, mach, pipe_m, locations),
        wall=wall,
        wall_sdof_spec=WALL_SPEC,
        create_plots=False,
        verbose=False,
    )


def frequency_summary(result):
    leak_rows = result["hyRAM_results"]["leak_results"]
    leak_frequencies = [float(row["frequency"]) for row in leak_rows]
    explosion_frequencies = []
    for row in leak_rows:
        events = 0.0
        for branch in row["result_dicts"]:
            if branch.get("key") == "expl":
                events += float(branch.get("events", 0.0))
        explosion_frequencies.append(events)
    return {
        "leak_sizes_pct": LEAK_SIZES,
        "leak_frequencies_per_year": leak_frequencies,
        "explosion_frequencies_per_year": explosion_frequencies,
        "total_leak_frequency_per_year": sum(leak_frequencies),
        "total_explosion_frequency_per_year": sum(explosion_frequencies),
    }


def structural_row(sdof, leak_size=100.0):
    return {
        "leak_size_pct": leak_size,
        "incident_overpressure_kpa": float(sdof["overp_pa"]) / 1000.0,
        "incident_impulse_kpa_ms": float(sdof["impulse_pas"]),
        "reflected_overpressure_kpa": float(sdof["face_overp_pa"]) / 1000.0,
        "reflected_impulse_kpa_ms": float(sdof["face_impulse_pas"]),
        "reflection_coefficient": float(sdof["reflection_coeff"]),
        "displacement_mm": float(sdof["displacement_mm"]),
        "ductility": float(sdof["ductility"]),
        "rotation_deg": float(sdof["theta_deg"]),
        "damage_state": sdof["label"],
        "damage_key": sdof["kr_state"],
        "clearing_applied": bool(sdof["clearing_applied"]),
        "ultimate_resistance_kpa": float(sdof["Ru_kpa"]),
        "natural_period_ms": float(sdof["Tn_ms"]),
    }


def main():
    output = {
        "reference_inputs": {
            "target": "Illustrative HRS configuration based on Samcheok Hydrogen Complex Station",
            "pressure_grades": ["350bar", "700bar"],
            "reference_pipe_inner_diameter_mm": REFERENCE_PIPE_M * 1000,
            "relative_humidity": REFERENCE_RH,
            "ambient_temperature_c": 15.0,
            "hydrogen_temperature_c": -40.0,
            "reference_distance_m": REFERENCE_DISTANCE_M,
            "reference_flame_mach_number": REFERENCE_MACH,
            "wall_width_m": 4.0,
            "wall_height_m": 2.0,
            "wall_spec": WALL_SPEC,
            "boundary_condition": "fixed_base_free_top_cantilever",
        },
        "equipment_frequency_700bar": {},
        "equipment_structural_700bar": {},
        "pressure_comparison": [],
        "distance_sensitivity_700bar": [],
        "mach_sensitivity_700bar": [],
        "pipe_sensitivity_700bar": [],
        "thickness_sensitivity_700bar": [],
        "rebar_sensitivity_700bar": [],
    }

    equipment_results = {}
    for equipment in EQUIPMENT:
        result = run(equipment=equipment, grade="700bar")
        equipment_results[equipment] = result
        output["equipment_frequency_700bar"][equipment] = frequency_summary(result)
        per_leak = result["structural_response"]["per_leak_sdof"]
        output["equipment_structural_700bar"][equipment] = [
            structural_row(sdof, leak_size)
            for sdof, leak_size in zip(per_leak, LEAK_SIZES)
        ]

    total_leak = sum(
        row["total_leak_frequency_per_year"]
        for row in output["equipment_frequency_700bar"].values()
    )
    total_explosion = sum(
        row["total_explosion_frequency_per_year"]
        for row in output["equipment_frequency_700bar"].values()
    )
    for row in output["equipment_frequency_700bar"].values():
        row["leak_contribution_pct"] = (
            100.0 * row["total_leak_frequency_per_year"] / total_leak)
        row["explosion_contribution_pct"] = (
            100.0 * row["total_explosion_frequency_per_year"] / total_explosion)
    output["frequency_totals_700bar"] = {
        "leak_frequency_per_year": total_leak,
        "explosion_frequency_per_year": total_explosion,
    }

    baseline_700 = equipment_results["compressor"]
    baseline_350 = run(equipment="compressor", grade="350bar")
    for grade, result in [("350bar", baseline_350), ("700bar", baseline_700)]:
        sdof = result["structural_response"]["per_leak_sdof"][-1]
        output["pressure_comparison"].append({
            "pressure_grade": grade,
            **structural_row(sdof),
        })

    distance_result = run(
        equipment="compressor",
        grade="700bar",
        locations=[[distance, 0.0, 1.0] for distance in DISTANCES_M],
    )
    hyram = distance_result["hyRAM_results"]
    for idx, distance in enumerate(DISTANCES_M):
        ps = float(hyram["position_overps"][idx, -1])
        impulse = float(hyram["position_impulses"][idx, -1])
        sdof = classify_wall_damage_sdof(
            ps,
            impulse,
            wall_spec=WALL_SPEC,
            wall_height_m=2.0,
            wall_width_m=4.0,
        )
        output["distance_sensitivity_700bar"].append({
            "distance_m": distance,
            **structural_row(sdof),
        })

    mach_cache = {REFERENCE_MACH: baseline_700}
    for mach in MACH_VALUES:
        result = mach_cache.get(mach) or run(
            equipment="compressor", grade="700bar", mach=mach)
        sdof = result["structural_response"]["per_leak_sdof"][-1]
        output["mach_sensitivity_700bar"].append({
            "flame_mach_number": mach,
            **structural_row(sdof),
        })

    pipe_cache = {REFERENCE_PIPE_M: baseline_700}
    for diameter_mm in PIPE_DIAMETERS_MM:
        diameter_m = diameter_mm / 1000.0
        result = pipe_cache.get(diameter_m) or run(
            equipment="compressor", grade="700bar", pipe_m=diameter_m)
        sdof = result["structural_response"]["per_leak_sdof"][-1]
        output["pipe_sensitivity_700bar"].append({
            "pipe_inner_diameter_mm": diameter_mm,
            **structural_row(sdof),
        })

    baseline_sdof = baseline_700["structural_response"]["per_leak_sdof"][-1]
    ps = float(baseline_sdof["overp_pa"])
    impulse = float(baseline_sdof["impulse_pas"])
    for thickness in THICKNESSES_M:
        spec = dict(WALL_SPEC)
        spec["thickness_m"] = thickness
        sdof = classify_wall_damage_sdof(
            ps, impulse, wall_spec=spec, wall_height_m=2.0, wall_width_m=4.0)
        output["thickness_sensitivity_700bar"].append({
            "wall_thickness_m": thickness,
            **structural_row(sdof),
        })

    for ratio in REBAR_RATIOS_PCT:
        spec = dict(WALL_SPEC)
        spec["rho_pct"] = ratio
        sdof = classify_wall_damage_sdof(
            ps, impulse, wall_spec=spec, wall_height_m=2.0, wall_width_m=4.0)
        output["rebar_sensitivity_700bar"].append({
            "tensile_rebar_ratio_pct": ratio,
            **structural_row(sdof),
        })

    output = clean(output)
    path = OUT / "chapter6_case_study_results.json"
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(path, flush=True)


if __name__ == "__main__":
    main()
