"""
Traceable KGS/KOSHA compliance checks for Korean hydrogen refueling stations.

This module intentionally separates prescriptive KGS rule checks from HyRAM
quantitative risk calculations.  FP216 and FP217 are selected by station supply
concept, not by 350/700 bar pressure class:

* FP216: on-site/manufacturing hydrogen refueling station code.
* FP217: stored/off-site supplied hydrogen refueling station code.
"""

from dataclasses import dataclass, asdict
from typing import Any

from hyram.qra.defaults.kr_defaults import (
    get_kr_safety_criteria,
)


PASS = "PASS"
FAIL = "FAIL"
NA = "N/A"
UNSPECIFIED = "KGS-UNSPECIFIED"


OFFICIAL_KGS_CODE_INFO = {
    "FP216": {
        "title": "제조식 수소연료 충전의 시설·기술·검사 기준",
        "revision": "2026-02-11",
        "source": "KGS FP216 2026 official PDF",
    },
    "FP217": {
        "title": "저장식 수소연료 충전의 시설·기술·검사 기준",
        "revision": "2026-02-11",
        "source": "KGS FP217 2026 official PDF",
    },
}


PROTECTED_FACILITY_DISTANCE_TABLE = [
    (10000, 17.0, 12.0),
    (20000, 21.0, 14.0),
    (30000, 24.0, 16.0),
    (40000, 27.0, 18.0),
    (50000, 30.0, 20.0),
    (990000, 30.0, 20.0),
    (float("inf"), 30.0, 20.0),
]


@dataclass(frozen=True)
class KgsRuleResult:
    rule_id: str
    title: str
    requirement: str
    status: str
    input_value: Any = None
    required_value: Any = None
    unit: str | None = None
    evidence: str | None = None
    source: str | None = None
    notes: str | None = None

    def to_dict(self):
        return asdict(self)


def get_path(data, path, default=None):
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return default
    return current


def _status_from_minimum(value, required):
    if value is None:
        return NA
    return PASS if value >= required else FAIL


def _status_from_maximum(value, required):
    if value is None:
        return NA
    return PASS if value <= required else FAIL


def resolve_kgs_code(site=None, station_type=None, kgs_code=None):
    """Resolve FP216/FP217 without inferring it from pressure rating."""
    site = site or {}
    explicit = (
        kgs_code
        or site.get("kgs_code")
        or site.get("code")
        or site.get("station_kind")
        or site.get("production_method")
        or station_type
    )
    if explicit is None:
        return UNSPECIFIED

    normalized = str(explicit).strip().lower()
    if normalized in {"fp216", "kgs fp216", "manufacturing", "onsite",
                      "on-site", "production", "제조식"}:
        return "FP216"
    if normalized in {"fp217", "kgs fp217", "storage", "stored",
                      "offsite", "off-site", "저장식"}:
        return "FP217"
    return UNSPECIFIED


def code_source(code):
    if code in OFFICIAL_KGS_CODE_INFO:
        info = OFFICIAL_KGS_CODE_INFO[code]
        return f"KGS {code} {info['revision']} {info['title']}"
    return "KGS FP216/FP217 not selected; provide site['kgs_code']"


def protected_facility_required_distance(capacity_nm3, facility_class):
    if capacity_nm3 is None:
        return None
    class_index = 1 if str(facility_class) in {"2", "class2", "second"} else 0
    for upper, class1, class2 in PROTECTED_FACILITY_DISTANCE_TABLE:
        if capacity_nm3 <= upper:
            return [class1, class2][class_index]
    return None


def _min_distance_rule(rule_id, title, site, input_path, required, source,
                       clause=None, note=None):
    value = get_path(site, input_path)
    return KgsRuleResult(
        rule_id=rule_id,
        title=title,
        requirement=f"Minimum separation distance >= {required:g} m",
        status=_status_from_minimum(value, required),
        input_value=value,
        required_value=required,
        unit="m",
        evidence=input_path,
        source=f"{source}, {clause}" if clause else source,
        notes=note,
    )


def evaluate_distance_compliance(site, station_type=None, kgs_code=None):
    """
    Evaluate official FP216/FP217 prescriptive separation-distance checks.

    Parameters
    ----------
    site : dict
        Expected shape:
        {
            "distances": {
                "dispenser_to_boundary": 5.0,
                "storage_to_boundary": 5.0,
                ...
            }
        }
    station_type : str
        Supply concept such as "manufacturing"/"onsite" or "storage"/"offsite".
        Pressure labels such as "350bar" and "700bar" do not identify FP216/217.
    """
    code = resolve_kgs_code(site, station_type, kgs_code)
    source = code_source(code)
    prefix = f"KGS-{code}"
    results = []

    capacity = site.get("capacity_nm3") or site.get("processing_capacity_nm3")
    for facility_class, title, input_path in [
        ("1", "Protected facility class 1 distance",
         "distances.protected_facility_class1"),
        ("2", "Protected facility class 2 distance",
         "distances.protected_facility_class2"),
    ]:
        required = protected_facility_required_distance(capacity, facility_class)
        if required is None:
            status = NA
            value = get_path(site, input_path)
            results.append(KgsRuleResult(
                rule_id=f"{prefix}-2.1.1.1-PROTECTED-CLASS{facility_class}",
                title=title,
                requirement="Capacity-based protected-facility distance table",
                status=status,
                input_value=value,
                required_value=None,
                unit="m",
                evidence=input_path,
                source=f"{source}, clause 2.1.1.1 and Table 2.1.1.1",
                notes="Provide site['capacity_nm3'] to calculate the table value.",
            ))
        else:
            results.append(_min_distance_rule(
                f"{prefix}-2.1.1.1-PROTECTED-CLASS{facility_class}",
                title, site, input_path, required, source,
                clause="clause 2.1.1.1 and Table 2.1.1.1"))

    occupied_distance = get_path(site, "distances.occupied_building")
    wall_installed = get_path(site, "wall.installed")
    occupied_requires_wall = (
        occupied_distance is not None and occupied_distance < 30.0
    )
    if occupied_distance is None:
        status = NA
    elif occupied_requires_wall:
        status = PASS if wall_installed is True else FAIL
    else:
        status = PASS
    results.append(KgsRuleResult(
        rule_id=f"{prefix}-2.1.1.2-OCCUPIED-BUILDING-WALL",
        title="Blast wall for occupied/protected facility within 30 m",
        requirement="Install reinforced concrete blast wall per 2.7.2.2 when within 30 m",
        status=status,
        input_value={"distance_m": occupied_distance, "wall_installed": wall_installed},
        required_value={"distance_trigger_m": 30.0, "wall_installed": True},
        unit="m",
        evidence="distances.occupied_building, wall.installed",
        source=f"{source}, clause 2.1.1.2",
    ))

    results.extend([
        _min_distance_rule(f"{prefix}-2.1.2.1-HIGH-VOLTAGE",
                           "High-voltage source distance", site,
                           "distances.high_voltage", 5.0, source,
                           clause="clause 2.1.2.1"),
        _min_distance_rule(f"{prefix}-2.1.2.1-LOW-VOLTAGE",
                           "Low-voltage source distance", site,
                           "distances.low_voltage", 1.0, source,
                           clause="clause 2.1.2.1"),
        _min_distance_rule(f"{prefix}-2.1.2.2-FIRE",
                           "Open flame/fire source detour distance", site,
                           "distances.fire_source_detour", 8.0, source,
                           clause="clause 2.1.2.2"),
        _min_distance_rule(f"{prefix}-2.1.2.3-FLAMMABLE-STORAGE",
                           "Flammable/combustible storage distance", site,
                           "distances.flammable_storage", 8.0, source,
                           clause="clause 2.1.2.3"),
        _min_distance_rule(f"{prefix}-2.1.3.1-OTHER-FLAMMABLE-GAS",
                           "Other flammable gas equipment distance", site,
                           "distances.other_flammable_gas_equipment", 5.0,
                           source, clause="clause 2.1.3.1"),
        _min_distance_rule(f"{prefix}-2.1.3.2-OXYGEN",
                           "Oxygen equipment distance", site,
                           "distances.oxygen_equipment", 10.0, source,
                           clause="clause 2.1.3.2"),
    ])

    boundary_distance = get_path(site, "distances.business_boundary")
    boundary_required = 5.0 if wall_installed is True else 10.0
    results.append(_min_distance_rule(
        f"{prefix}-2.1.4-BUSINESS-BOUNDARY",
        "Business-site boundary distance", site,
        "distances.business_boundary", boundary_required, source,
        clause="clause 2.1.4",
        note="Minimum is 10 m, or 5 m when the applicable 2.7.2.2 wall is installed."))

    road_distance = get_path(site, "distances.dispenser_to_road_boundary")
    road_wall_exception = bool(get_path(site, "wall.road_boundary_exception"))
    road_status = NA if road_distance is None else (
        PASS if road_distance >= 5.0 or (road_wall_exception and wall_installed is True) else FAIL
    )
    results.append(KgsRuleResult(
        rule_id=f"{prefix}-2.1.5-ROAD-BOUNDARY",
        title="Dispenser to road boundary distance",
        requirement="Dispenser to road boundary >= 5 m unless 2.7.2 wall exception applies",
        status=road_status,
        input_value={"distance_m": road_distance,
                     "wall_exception": road_wall_exception,
                     "wall_installed": wall_installed},
        required_value=5.0,
        unit="m",
        evidence="distances.dispenser_to_road_boundary",
        source=f"{source}, clause 2.1.5",
    ))

    results.append(_min_distance_rule(
        f"{prefix}-2.1.6-RAILWAY",
        "Railway distance", site,
        "distances.railway", 30.0, source,
        clause="clause 2.1.6",
        note="Official exception requires KGS safety evaluation and facility improvements."))

    if code == "FP217":
        storage_to_dispenser = get_path(site, "distances.storage_to_dispenser")
        has_wall = bool(wall_installed)
        status = NA if storage_to_dispenser is None else (
            PASS if storage_to_dispenser >= 8.0 or has_wall else FAIL
        )
        results.append(KgsRuleResult(
            rule_id=f"{prefix}-2.1.1.4-STORAGE-DISPENSER",
            title="Storage equipment to dispenser distance",
            requirement="Storage equipment to dispenser >= 8 m unless 2.7.2 wall is installed",
            status=status,
            input_value={"distance_m": storage_to_dispenser,
                         "wall_installed": wall_installed},
            required_value=8.0,
            unit="m",
            evidence="distances.storage_to_dispenser, wall.installed",
            source=f"{source}, clause 2.1.1.4",
        ))

    return results


def evaluate_qra_acceptance(qra_metrics):
    """
    Compare HyRAM-derived QRA metrics against encoded KOSHA/KGS acceptance values.

    This is not a prescriptive KGS calculation procedure.  It is a traceable
    acceptance screening layer for PLL/FAR/AIR values computed elsewhere.
    """
    criteria = get_kr_safety_criteria()
    definitions = [
        ("PLL", "Potential loss of life", "pll", "pll_acceptable",
         "fatalities/year"),
        ("FAR", "Fatal accident rate", "far", "far_acceptable",
         "fatalities/1e8 person-hours"),
        ("AIR", "Average individual risk", "air", "air_acceptable",
         "fatalities/year"),
    ]
    results = []
    for suffix, title, input_key, criteria_key, unit in definitions:
        value = qra_metrics.get(input_key)
        required = criteria[criteria_key]
        results.append(KgsRuleResult(
            rule_id=f"KGS-KOSHA-QRA-{suffix}",
            title=title,
            requirement=f"{suffix} <= {required:g}",
            status=_status_from_maximum(value, required),
            input_value=value,
            required_value=required,
            unit=unit,
            evidence=input_key,
            source="KOSHA/KGS encoded risk acceptance criteria",
            notes="Screening check for HyRAM-derived risk metrics.",
        ))
    return results


def _boolean_rule(rule_id, title, value, required, evidence, source,
                  clause=None, requirement=None):
    if required is None:
        status = NA
    else:
        status = PASS if bool(value) == bool(required) else FAIL
    return KgsRuleResult(
        rule_id=rule_id,
        title=title,
        requirement=requirement or f"{evidence} is {required}",
        status=status,
        input_value=value,
        required_value=required,
        evidence=evidence,
        source=f"{source}, {clause}" if clause else source,
    )


def _wall_min_rule(prefix, suffix, title, wall, key, required, unit, source,
                   clause):
    value = wall.get(key)
    return KgsRuleResult(
        rule_id=f"{prefix}-{suffix}",
        title=title,
        requirement=f"{key} >= {required:g} {unit}",
        status=_status_from_minimum(value, required),
        input_value=value,
        required_value=required,
        unit=unit,
        evidence=f"wall.{key}",
        source=f"{source}, {clause}",
    )


def _wall_max_rule(prefix, suffix, title, wall, key, required, unit, source,
                   clause):
    value = wall.get(key)
    return KgsRuleResult(
        rule_id=f"{prefix}-{suffix}",
        title=title,
        requirement=f"{key} <= {required:g} {unit}",
        status=_status_from_maximum(value, required),
        input_value=value,
        required_value=required,
        unit=unit,
        evidence=f"wall.{key}",
        source=f"{source}, {clause}",
    )


def evaluate_blast_wall_compliance(site, station_type=None, kgs_code=None):
    """
    Evaluate traceable blast-wall design inputs.

    Evaluate wall rules in FP216/FP217 2.7.2.  Sight-line/geometric shielding
    is represented by explicit boolean inputs because it depends on layout
    geometry outside this prescriptive module.
    """
    code = resolve_kgs_code(site, station_type, kgs_code)
    wall = site.get("wall", {})
    source = code_source(code)
    prefix = f"KGS-{code}-2.7.2"

    installed = wall.get("installed")
    required = wall.get("required")
    if required is None:
        required = get_path(site, "wall.requirements.installed")
    if required is None:
        install_status = NA
    elif required:
        install_status = PASS if installed is True else FAIL
    else:
        install_status = PASS

    results = [
        KgsRuleResult(
            rule_id=f"{prefix}-INSTALL",
            title="Blast wall installation applicability",
            requirement="Blast wall installed when required",
            status=install_status,
            input_value=installed,
            required_value=required,
            evidence="wall.installed",
            source=f"{source}, clause 2.7.2",
        )
    ]

    if installed is not True:
        return results

    equipment_distance = wall.get("equipment_distance_m")
    requires_sightline = (
        equipment_distance is None or equipment_distance <= 30.0
    )
    sightline_ok = wall.get("sightline_blocked")
    if requires_sightline:
        sightline_status = NA if sightline_ok is None else (
            PASS if sightline_ok else FAIL
        )
    else:
        sightline_status = PASS
    results.append(KgsRuleResult(
        rule_id=f"{prefix}-1.3-SIGHTLINE",
        title="Wall sight-line shielding",
        requirement="Wall top and both ends block sight line between equipment unless distance exceeds 30 m",
        status=sightline_status,
        input_value={"equipment_distance_m": equipment_distance,
                     "sightline_blocked": sightline_ok},
        required_value=True,
        evidence="wall.sightline_blocked",
        source=f"{source}, clause 2.7.2.1.3",
    ))

    angle = wall.get("slope_angle_deg")
    if angle is not None:
        results.append(_wall_max_rule(
            prefix, "1.1-SLOPE-ANGLE", "Sloped wall angle", wall,
            "slope_angle_deg", 90.0, "deg", source, "clause 2.7.2.1.1"))
    if "covers_equipment_top" in wall:
        results.append(_boolean_rule(
            f"{prefix}-1.1-NO-TOP-COVER", "Sloped wall does not cover equipment top",
            wall.get("covers_equipment_top"), False,
            "wall.covers_equipment_top", source, "clause 2.7.2.1.1"))

    wall_type = wall.get("type") or wall.get("material")
    if wall_type == "engineered_equivalent":
        results.append(KgsRuleResult(
            rule_id=f"{prefix}-1.2-ENGINEERED-EQUIVALENT",
            title="Professionally designed equivalent wall",
            requirement="Professional design confirms safety equivalent to 2.7.2.2 through 2.7.2.4",
            status=PASS if wall.get("professional_design_confirmed") else FAIL,
            input_value=wall.get("professional_design_confirmed"),
            required_value=True,
            evidence="wall.professional_design_confirmed",
            source=f"{source}, clause 2.7.2.1.2",
        ))
        return results

    results.append(KgsRuleResult(
        rule_id=f"{prefix}-TYPE",
        title="Blast wall construction type",
        requirement="reinforced_concrete, concrete_block, steel_plate, or engineered equivalent",
        status=PASS if wall_type in {
            "reinforced_concrete", "concrete_block", "steel_plate",
        } else FAIL if wall_type is not None else NA,
        input_value=wall_type,
        required_value=["reinforced_concrete", "concrete_block", "steel_plate"],
        evidence="wall.type",
        source=f"{source}, clause 2.7.2.2 to 2.7.2.4",
    ))

    if wall_type == "reinforced_concrete":
        results.extend([
            _wall_min_rule(prefix, "2.2.1-RC-HEIGHT", "Reinforced concrete wall height",
                           wall, "height", 2.0, "m", source, "clause 2.7.2.2.1"),
            _wall_min_rule(prefix, "2.2.1-RC-THICKNESS",
                           "Reinforced concrete wall thickness", wall,
                           "thickness", 0.2, "m", source, "clause 2.7.2.2.1"),
            _wall_min_rule(prefix, "2.2.1-RC-REBAR-DIAMETER",
                           "Rebar diameter", wall, "rebar_diameter_mm", 10.0,
                           "mm", source, "clause 2.7.2.2.1"),
            _wall_max_rule(prefix, "2.2.1-RC-REBAR-SPACING-H",
                           "Horizontal rebar spacing", wall,
                           "horizontal_rebar_spacing", 0.3, "m", source,
                           "clause 2.7.2.2.1"),
            _wall_max_rule(prefix, "2.2.1-RC-REBAR-SPACING-V",
                           "Vertical rebar spacing", wall,
                           "vertical_rebar_spacing", 0.3, "m", source,
                           "clause 2.7.2.2.1"),
            _wall_min_rule(prefix, "2.2.2-RC-FOUNDATION-HEIGHT",
                           "Reinforced concrete foundation height", wall,
                           "foundation_height", 0.58, "m", source,
                           "clause 2.7.2.2.2"),
            _wall_min_rule(prefix, "2.2.2-RC-BACKFILL",
                           "Reinforced concrete foundation backfill depth",
                           wall, "backfill_depth", 0.5, "m", source,
                           "clause 2.7.2.2.2"),
        ])
        foundation_thickness = wall.get("foundation_thickness")
        wall_thickness = wall.get("thickness")
        required_foundation = (
            1.2 * wall_thickness if wall_thickness is not None else None
        )
        results.append(KgsRuleResult(
            rule_id=f"{prefix}-2.2.2-RC-FOUNDATION-THICKNESS",
            title="Reinforced concrete foundation thickness",
            requirement="Foundation thickness >= 120% of wall lowest thickness",
            status=(
                NA if required_foundation is None
                else _status_from_minimum(foundation_thickness,
                                          required_foundation)
            ),
            input_value=foundation_thickness,
            required_value=required_foundation,
            unit="m",
            evidence="wall.foundation_thickness",
            source=f"{source}, clause 2.7.2.2.2",
        ))
    elif wall_type == "concrete_block":
        results.extend([
            _wall_min_rule(prefix, "2.3.1-BLOCK-HEIGHT", "Concrete block wall height",
                           wall, "height", 2.0, "m", source, "clause 2.7.2.3.1"),
            _wall_min_rule(prefix, "2.3.1-BLOCK-THICKNESS",
                           "Concrete block wall thickness", wall,
                           "thickness", 0.15, "m", source, "clause 2.7.2.3.1"),
            _wall_min_rule(prefix, "2.3.1-BLOCK-REBAR-DIAMETER",
                           "Concrete block rebar diameter", wall,
                           "rebar_diameter_mm", 10.0, "mm", source,
                           "clause 2.7.2.3.1"),
            _wall_max_rule(prefix, "2.3.1-BLOCK-REBAR-SPACING-H",
                           "Horizontal rebar spacing", wall,
                           "horizontal_rebar_spacing", 0.3, "m", source,
                           "clause 2.7.2.3.1"),
            _wall_max_rule(prefix, "2.3.1-BLOCK-REBAR-SPACING-V",
                           "Vertical rebar spacing", wall,
                           "vertical_rebar_spacing", 0.3, "m", source,
                           "clause 2.7.2.3.1"),
            _wall_min_rule(prefix, "2.3.2-AUX-WALL-THICKNESS",
                           "Auxiliary wall thickness", wall,
                           "auxiliary_wall_thickness", 0.15, "m", source,
                           "clause 2.7.2.3.2"),
            _wall_max_rule(prefix, "2.3.2-AUX-WALL-SPACING",
                           "Auxiliary wall spacing", wall,
                           "auxiliary_wall_spacing", 3.2, "m", source,
                           "clause 2.7.2.3.2"),
            _wall_min_rule(prefix, "2.3.3-AUX-WALL-PROTRUSION",
                           "Auxiliary wall protrusion", wall,
                           "auxiliary_wall_protrusion", 0.4, "m", source,
                           "clause 2.7.2.3.3"),
            _wall_min_rule(prefix, "2.3.4-BLOCK-FOUNDATION-HEIGHT",
                           "Concrete block foundation height", wall,
                           "foundation_height", 0.35, "m", source,
                           "clause 2.7.2.3.4"),
            _wall_min_rule(prefix, "2.3.4-BLOCK-BACKFILL",
                           "Concrete block foundation backfill depth", wall,
                           "backfill_depth", 0.3, "m", source,
                           "clause 2.7.2.3.4"),
        ])
    elif wall_type == "steel_plate":
        plate_thickness = wall.get("plate_thickness_mm")
        reinforced_plate = (
            plate_thickness is not None and plate_thickness >= 3.2
            and wall.get("angle_steel_mm") is not None
            and wall.get("angle_steel_mm") >= 30
            and wall.get("grid_spacing") is not None
            and wall.get("grid_spacing") <= 0.4
        )
        plate_status = NA if plate_thickness is None else (
            PASS if plate_thickness >= 6.0 or reinforced_plate else FAIL
        )
        results.extend([
            _wall_min_rule(prefix, "2.4.1-STEEL-HEIGHT", "Steel plate wall height",
                           wall, "height", 2.0, "m", source, "clause 2.7.2.4.1"),
            KgsRuleResult(
                rule_id=f"{prefix}-2.4.1-STEEL-PLATE",
                title="Steel plate thickness or reinforced plate grid",
                requirement="Plate >= 6 mm, or plate >= 3.2 mm with >=30 mm angle grid at <=0.4 m",
                status=plate_status,
                input_value={
                    "plate_thickness_mm": plate_thickness,
                    "angle_steel_mm": wall.get("angle_steel_mm"),
                    "grid_spacing": wall.get("grid_spacing"),
                },
                required_value={"plain_plate_mm": 6.0,
                                "reinforced_plate_mm": 3.2,
                                "angle_steel_mm": 30.0,
                                "grid_spacing_m": 0.4},
                evidence="wall.plate_thickness_mm",
                source=f"{source}, clause 2.7.2.4.1",
            ),
            _wall_max_rule(prefix, "2.4.3-POST-SPACING",
                           "Steel wall post spacing", wall, "post_spacing",
                           1.8, "m", source, "clause 2.7.2.4.3"),
            _wall_min_rule(prefix, "2.4.7-STEEL-FOUNDATION-HEIGHT",
                           "Steel wall foundation height", wall,
                           "foundation_height", 0.35, "m", source,
                           "clause 2.7.2.4.7"),
            _wall_min_rule(prefix, "2.4.7-STEEL-BACKFILL",
                           "Steel wall foundation backfill depth", wall,
                           "backfill_depth", 0.3, "m", source,
                           "clause 2.7.2.4.7"),
        ])
        if wall.get("post_buried_depth") is not None or wall.get("anchor_bolt_size") is not None:
            anchor_ok = str(wall.get("anchor_bolt_size", "")).upper().startswith("M")
            if anchor_ok:
                try:
                    anchor_ok = float(str(wall.get("anchor_bolt_size")).upper().replace("M", "")) >= 20
                except ValueError:
                    anchor_ok = False
            buried_ok = (
                wall.get("post_buried_depth") is not None
                and wall.get("post_buried_depth") >= 0.4
            )
            results.append(KgsRuleResult(
                rule_id=f"{prefix}-2.4.7-POST-ANCHORAGE",
                title="Steel post anchorage",
                requirement="Posts buried >= 0.4 m or fixed with M20+ anchor bolts",
                status=PASS if buried_ok or anchor_ok else FAIL,
                input_value={"post_buried_depth": wall.get("post_buried_depth"),
                             "anchor_bolt_size": wall.get("anchor_bolt_size")},
                required_value={"post_buried_depth_m": 0.4,
                                "anchor_bolt_size": "M20+"},
                evidence="wall.post_buried_depth, wall.anchor_bolt_size",
                source=f"{source}, clause 2.7.2.4.7",
            ))
    return results


def summarize_results(results):
    counts = {PASS: 0, FAIL: 0, NA: 0}
    for result in results:
        counts[result.status] = counts.get(result.status, 0) + 1
    pass_count = counts.get(PASS, 0)
    fail_count = counts.get(FAIL, 0)
    if fail_count > 0:
        overall_ok = False
        overall_status = FAIL
    elif pass_count > 0:
        overall_ok = True
        overall_status = PASS
    else:
        # 모든 규칙이 N/A인 경우는 적합을 입증한 것이 아니다.
        overall_ok = None
        overall_status = "INCOMPLETE"
    return {
        "overall_ok": overall_ok,
        "overall_status": overall_status,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "not_applicable_count": counts.get(NA, 0),
    }


def evaluate_kgs_compliance(site, station_type=None, qra_metrics=None,
                            kgs_code=None):
    """
    Run the traceable KGS/KOSHA compliance layer.

    Returns a serializable dictionary with a summary and per-rule results.
    """
    results = []
    code = resolve_kgs_code(site, station_type, kgs_code)
    results.extend(evaluate_distance_compliance(site, station_type, code))
    results.extend(evaluate_blast_wall_compliance(site, station_type, code))
    # KOSHA 수용기준(PLL/FAR/AIR) 판정 — 프로그램에서 반영하지 않음 (제거).
    # KGS 적합성 = 이격거리·방호벽 규칙(처방적 설계기준)만으로 판정한다.
    _ = qra_metrics  # (호환용 인자, 사용 안 함)

    return {
        "station_type": station_type,
        "kgs_code": code,
        "kgs_code_info": OFFICIAL_KGS_CODE_INFO.get(code),
        "summary": summarize_results(results),
        "rules": [result.to_dict() for result in results],
    }
