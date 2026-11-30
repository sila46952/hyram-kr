"""Separate numerical verification from experimental damage applicability.

No physical damage domain has been established by the current evidence.
Software tests or a converged individual case cannot add a domain here.
"""
import math

EVIDENCE_VERSION = "rc-wall-applicability-2026-10-10"

def structural_applicability(result):
    section = getattr(result, "convergence", None)
    response = getattr(result, "response_convergence", None)
    m6 = getattr(result, "m6", None)
    changes = getattr(response, "dt_metric_relative_changes", {}) or {}
    tolerance = getattr(response, "displacement_relative_tolerance", None)
    try:
        metrics_ok = (isinstance(tolerance, (float, int)) and not isinstance(tolerance, bool)
                      and math.isfinite(tolerance) and tolerance > 0
                      and all(k in changes and not isinstance(changes[k], bool)
                              and math.isfinite(float(changes[k]))
                              and 0 <= changes[k] <= tolerance
                              for k in ("displacement", "velocity", "acceleration")))
    except (TypeError, ValueError, OverflowError):
        metrics_ok = False
    numerical = (getattr(section, "status", None) == "PASS"
                 and getattr(response, "status", None) == "PASS"
                 and getattr(m6, "status", None) == "OK" and metrics_ok)
    return {
        "version": EVIDENCE_VERSION,
        "status": "EXPERIMENTAL_VALIDATION_PENDING" if numerical else "NUMERICAL_VERIFICATION_PENDING",
        "numerical_status": "PASS" if numerical else "NOT_ESTABLISHED",
        "numerical_scope": "SECTION_DISCRETIZATION_AND_SDOF_RESPONSE_PEAKS; NOT_SPATIAL_MODE_CONVERGENCE",
        "experimental_damage_status": "NOT_ESTABLISHED",
        "validated_damage_domains": [],
        "physical_damage_prediction_allowed": False,
        "safety_determination_allowed": False,
        "allowed_use": "CONDITIONAL_RESPONSE_AND_INDIVIDUAL_LIMIT_DIAGNOSTICS" if numerical else "NUMERICAL_DIAGNOSTICS_ONLY",
        "limitations": ["fixed SDOF displacement shape", "cyclic damage propagation not validated",
                        "bond slip and crack shear transfer not experimentally validated",
                        "case convergence does not validate the M1-M7 load-to-damage chain"],
    }

def applicability_text(assessment):
    # Do not accept a saved/foreign assessment's claim to a physical validated domain.
    numerical = isinstance(assessment, dict) and assessment.get("numerical_status") == "PASS"
    return (("수치 검산: 단면 분할·변위/속도/가속도 수렴 확인" if numerical else
             "수치 검산: 확인 필요(미실행·미수렴 또는 이전 결과)")
            + "\n손상 예측의 실험 검증 범위: 미확립 · 안전·손상 확정 판정에 사용 불가")
