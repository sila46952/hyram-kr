import importlib.util
import math
from pathlib import Path
import sys
from copy import deepcopy

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = REPO_ROOT / "wall_response.py"
spec = importlib.util.spec_from_file_location("wall_response_current", MODULE_PATH)
wr = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = wr
spec.loader.exec_module(wr)

HYRAM_SRC = REPO_ROOT / "hyram-master" / "src"
sys.path.insert(0, str(HYRAM_SRC))


def exact_triangular_dlf(td_over_tn: float) -> float:
    """Exact peak DLF of an undamped elastic SDOF under a decaying triangle."""
    q = 2.0 * math.pi * td_over_tn
    # Resolve the forced interval densely enough to capture every local maximum.
    count = max(200_001, int(40_000 * td_over_tn) + 1)
    tau = np.linspace(0.0, 1.0, count)
    qt = q * tau
    forced = 1.0 - tau - np.cos(qt) + np.sin(qt) / q

    x_d = -math.cos(q) + math.sin(q) / q
    v_d_over_omega = math.sin(q) + (math.cos(q) - 1.0) / q
    free_amplitude = math.hypot(x_d, v_d_over_omega)
    return max(float(np.max(np.abs(forced))), free_amplitude)


def dlf_verification():
    wall = wr.WallSDOF(
        thickness_m=0.20,
        height_m=2.0,
        fc_mpa=24.0,
        rho_pct=0.30,
        fy_mpa=400.0,
    )
    p0 = 0.01 * wall.Ru_pa
    ratios = [0.05, 0.10, 0.20, 0.40, 0.70, 1.0, 2.0, 5.0, 10.0]
    rows = []
    for ratio in ratios:
        exact = exact_triangular_dlf(ratio)
        numeric = wr.newmark_epp(
            p0,
            ratio * wall.Tn_s,
            wall,
            n_steps=6000,
        )["DLF"]
        error_pct = abs(numeric - exact) / exact * 100.0
        rows.append((ratio, exact, numeric, error_pct))
    return rows


def convergence_verification():
    wall = wr.WallSDOF(
        thickness_m=0.20,
        height_m=2.0,
        fc_mpa=24.0,
        rho_pct=0.30,
        fy_mpa=400.0,
    )
    # Elastic representative response avoids censoring and isolates time integration.
    p0 = 0.75 * wall.Ru_pa
    td = 0.70 * wall.Tn_s
    steps = [500, 1000, 3000, 6000, 10000, 20000, 60000]
    results = {
        n: wr.newmark_epp(p0, td, wall, n_steps=n)["x_max_mm"]
        for n in steps
    }
    reference = results[60000]
    return [
        (n, results[n], abs(results[n] - reference) / reference * 100.0)
        for n in steps
    ]


def kgs_rule_boundary_verification(evaluate_kgs_compliance, kgs_code):
    """Check every rule in an RC-wall code path at and beyond its boundary."""
    passing_site = {
        "kgs_code": kgs_code,
        "capacity_nm3": 20_000,
        "distances": {
            "protected_facility_class1": 21.0,
            "protected_facility_class2": 14.0,
            "occupied_building": 30.0,
            "high_voltage": 5.0,
            "low_voltage": 1.0,
            "fire_source_detour": 8.0,
            "flammable_storage": 8.0,
            "other_flammable_gas_equipment": 5.0,
            "oxygen_equipment": 10.0,
            "business_boundary": 5.0,
            "dispenser_to_road_boundary": 5.0,
            "railway": 30.0,
        },
        "wall": {
            "required": True,
            "installed": True,
            "type": "reinforced_concrete",
            "equipment_distance_m": 30.0,
            "sightline_blocked": True,
            "height": 2.0,
            "thickness": 0.20,
            "rebar_diameter_mm": 10.0,
            "horizontal_rebar_spacing": 0.30,
            "vertical_rebar_spacing": 0.30,
            "foundation_height": 0.58,
            "backfill_depth": 0.50,
            "foundation_thickness": 0.24,
        },
    }
    if kgs_code == "FP217":
        passing_site["distances"]["storage_to_dispenser"] = 8.0
    baseline = evaluate_kgs_compliance(passing_site)
    pass_ids = [r["rule_id"] for r in baseline["rules"]]
    expected_count = 24 if kgs_code == "FP217" else 23
    if len(pass_ids) != expected_count or baseline["summary"]["pass_count"] != expected_count:
        raise AssertionError(baseline["summary"])

    p = f"KGS-{kgs_code}"
    mutations = {
        f"{p}-2.1.1.1-PROTECTED-CLASS1": ("distances", "protected_facility_class1", 20.99),
        f"{p}-2.1.1.1-PROTECTED-CLASS2": ("distances", "protected_facility_class2", 13.99),
        f"{p}-2.1.1.2-OCCUPIED-BUILDING-WALL": ("distances", "occupied_building", 29.99),
        f"{p}-2.1.2.1-HIGH-VOLTAGE": ("distances", "high_voltage", 4.99),
        f"{p}-2.1.2.1-LOW-VOLTAGE": ("distances", "low_voltage", 0.99),
        f"{p}-2.1.2.2-FIRE": ("distances", "fire_source_detour", 7.99),
        f"{p}-2.1.2.3-FLAMMABLE-STORAGE": ("distances", "flammable_storage", 7.99),
        f"{p}-2.1.3.1-OTHER-FLAMMABLE-GAS": ("distances", "other_flammable_gas_equipment", 4.99),
        f"{p}-2.1.3.2-OXYGEN": ("distances", "oxygen_equipment", 9.99),
        f"{p}-2.1.4-BUSINESS-BOUNDARY": ("distances", "business_boundary", 4.99),
        f"{p}-2.1.5-ROAD-BOUNDARY": ("distances", "dispenser_to_road_boundary", 4.99),
        f"{p}-2.1.6-RAILWAY": ("distances", "railway", 29.99),
        f"{p}-2.7.2-INSTALL": ("wall", "installed", False),
        f"{p}-2.7.2-1.3-SIGHTLINE": ("wall", "sightline_blocked", False),
        f"{p}-2.7.2-TYPE": ("wall", "type", "invalid"),
        f"{p}-2.7.2-2.2.1-RC-HEIGHT": ("wall", "height", 1.99),
        f"{p}-2.7.2-2.2.1-RC-THICKNESS": ("wall", "thickness", 0.19),
        f"{p}-2.7.2-2.2.1-RC-REBAR-DIAMETER": ("wall", "rebar_diameter_mm", 9.99),
        f"{p}-2.7.2-2.2.1-RC-REBAR-SPACING-H": ("wall", "horizontal_rebar_spacing", 0.31),
        f"{p}-2.7.2-2.2.1-RC-REBAR-SPACING-V": ("wall", "vertical_rebar_spacing", 0.31),
        f"{p}-2.7.2-2.2.2-RC-FOUNDATION-HEIGHT": ("wall", "foundation_height", 0.57),
        f"{p}-2.7.2-2.2.2-RC-BACKFILL": ("wall", "backfill_depth", 0.49),
        f"{p}-2.7.2-2.2.2-RC-FOUNDATION-THICKNESS": ("wall", "foundation_thickness", 0.23),
    }
    if kgs_code == "FP217":
        mutations[f"{p}-2.1.1.4-STORAGE-DISPENSER"] = (
            "distances", "storage_to_dispenser", 7.99
        )

    failures = []
    for rule_id, (group, key, value) in mutations.items():
        site = deepcopy(passing_site)
        site[group][key] = value
        if rule_id.endswith("OCCUPIED-BUILDING-WALL"):
            site["wall"]["installed"] = False
        if rule_id.endswith("STORAGE-DISPENSER"):
            site["wall"]["installed"] = False
        result = evaluate_kgs_compliance(site)
        status = {r["rule_id"]: r["status"] for r in result["rules"]}.get(rule_id)
        if status != "FAIL":
            failures.append((rule_id, status))
    if failures:
        raise AssertionError(failures)
    return len(pass_ids) + len(mutations)


def load_conversion_verification(kr_segment_risk):
    """Independent algebraic checks for the incident-to-wall load conversion."""
    cases = 0
    p_atm = kr_segment_risk.P_ATM_PA
    for ps in (1.0, 1.0e3, 1.0e5, 1.0e7):
        expected = 2.0 * (7.0 * p_atm + 4.0 * ps) / (7.0 * p_atm + ps)
        actual = kr_segment_risk.reflection_coefficient(ps)
        if not math.isclose(actual, expected, rel_tol=1e-14, abs_tol=0.0):
            raise AssertionError((ps, expected, actual))
        cases += 1

    incident = kr_segment_risk.blast_face_load(
        100_000.0, 1_000.0, 2.0, 4.0, load_model="incident"
    )
    if incident["face_overp_pa"] != 100_000.0 or incident["face_impulse_pas"] != 1_000.0:
        raise AssertionError(incident)
    cases += 1

    # Short and long pulses exercise the no-clearing and clearing branches.
    for impulse in (100.0, 2_000.0):
        face = kr_segment_risk.blast_face_load(
            100_000.0, impulse, 2.0, 4.0, load_model="reflected"
        )
        reconstructed = 0.5 * face["face_overp_pa"] * face["face_td_s"]
        if not math.isclose(reconstructed, face["face_impulse_pas"], rel_tol=1e-14):
            raise AssertionError(face)
        cases += 1
    return cases


if __name__ == "__main__":
    print("DLF")
    for row in dlf_verification():
        print(f"{row[0]:>5.2f} exact={row[1]:.8f} numeric={row[2]:.8f} error={row[3]:.6f}%")
    print("CONVERGENCE")
    for row in convergence_verification():
        print(f"{row[0]:>6d} x={row[1]:.9f} mm error={row[2]:.6f}%")

    from hyram.qra.kgs_compliance import evaluate_kgs_compliance
    from hyram.qra import kr_segment_risk

    print("KGS")
    fp216 = kgs_rule_boundary_verification(evaluate_kgs_compliance, "FP216")
    fp217 = kgs_rule_boundary_verification(evaluate_kgs_compliance, "FP217")
    print(fp216 + fp217, "boundary cases passed")
    print("LOAD")
    print(load_conversion_verification(kr_segment_risk), "conversion cases passed")
