"""
국내 수소 충전소 위험성 평가 편의 모듈
KGS FP216/FP217 기준 적용 HyRAM+ 분석 래퍼

사용 예시:
    from hyram.qra.kr_standards import run_kr_700bar_analysis, check_kr_compliance

Copyright 2015-2025 National Technology & Engineering Solutions of Sandia, LLC (NTESS).
"""

import logging
import numpy as np

from hyram.qra import analysis
from hyram.qra.defaults.kr_h2_station_defaults import (
    get_kr_700bar_defaults,
    get_kr_350bar_defaults,
    get_kr_safety_distances,
    get_kr_safety_criteria,
    KR_DEFAULT_OCCUPANTS,
    KR_STATION_DEFAULTS,
)
from hyram.qra.defaults.kr_component_counts import get_kr_component_counts
from hyram.qra.defaults import (
    get_default_ignition_probs,
    get_default_leak_frequencies,
)
from hyram.qra.component import create_component_set
from hyram.qra.defaults.dispenser_failures import kr_failure_set

log = logging.getLogger(__name__)


def _validate_site_inputs(values):
    """독립 실행 경로에서도 배관과 환경조건의 숨은 기본값을 금지한다."""
    if values.get('pipe_inner_diam') is None:
        raise ValueError('pipe_inner_diam을 대상 시설의 설계자료에 따라 입력하세요.')
    if values.get('rel_humid') is None:
        raise ValueError('rel_humid를 대상 부지의 기상조건에 따라 입력하세요.')


def create_kr_component_set(station_type='700bar', species='h2', saturated_phase=None):
    """
    KGS FP216/FP217 기준 부품 수량을 실제 QRA 누출빈도 계산에 반영합니다.

    HyRAM+ 원본 기본 부품 수량 대신 국내 충전소 유형별 compressor,
    vessel, hose, pipe, valve 등의 수량을 component_set으로 생성합니다.
    """
    counts = get_kr_component_counts(station_type)
    return create_component_set(
        categories=list(counts.keys()),
        quantities=list(counts.values()),
        species=species,
        saturated_phase=saturated_phase,
    )


def run_kr_700bar_analysis(
        locations=None,
        output_dir=None,
        create_plots=True,
        verbose=False,
        **overrides
):
    """
    KGS FP216 기준 700 bar 승용차용 수소 충전소 위험성 평가를 실행합니다.

    Parameters
    ----------
    locations : list of [x, y, z], optional
        재실자 위치 좌표 목록. None이면 국내 기준 기본값 사용.
    output_dir : str or None
        결과 저장 디렉토리
    create_plots : bool
        플롯 생성 여부
    verbose : bool
        상세 로그 출력 여부
    **overrides
        기본값을 덮어쓸 추가 파라미터

    Returns
    -------
    dict
        위험성 평가 결과 딕셔너리
        - 'pll': 잠재적 생명 손실 (fatalities/year)
        - 'far': 치명적 사고율 (fatalities/10^8 person-hours)
        - 'air': 평균 개인 위험도 (fatalities/year)
        - 'compliance': KGS 기준 적합 여부 딕셔너리

    Examples
    --------
    >>> results = run_kr_700bar_analysis(
    ...     output_dir='./결과', pipe_inner_diam=0.012, rel_humid=0.60)
    >>> print(f"PLL: {results['pll']:.2e} fatalities/year")
    >>> print(f"KGS 기준 적합 여부: {results['compliance']}")
    """
    defaults = get_kr_700bar_defaults()
    defaults.update(overrides)
    _validate_site_inputs(defaults)

    if locations is None:
        locations = [
            [occ['x_dist'], occ['y_dist'], occ['z_dist']]
            for occ in KR_DEFAULT_OCCUPANTS
        ]

    component_set = create_kr_component_set(
        station_type='700bar',
        species=defaults['rel_species'],
        saturated_phase=defaults['rel_phase'],
    )

    log.info("국내 KGS FP216 기준 700 bar 수소 충전소 위험성 평가 시작")
    log.info(f"  - 저장 압력: {defaults['rel_pres']/1e6:.1f} MPa")
    log.info(f"  - 충전 온도: {defaults['rel_temp'] - 273.15:.1f} °C")
    log.info(f"  - 주변 온도: {defaults['amb_temp'] - 273.15:.1f} °C")

    results = analysis.conduct_analysis(
        pipe_inner_diam=defaults['pipe_inner_diam'],
        amb_temp=defaults['amb_temp'],
        amb_pres=defaults['amb_pres'],
        rel_temp=defaults['rel_temp'],
        rel_pres=defaults['rel_pres'],
        rel_species=defaults['rel_species'],
        locations=locations,
        rel_phase=defaults['rel_phase'],
        component_set=component_set,
        failure_set=kr_failure_set,
        occupant_hours=defaults['occupant_hours'],
        discharge_coeff=defaults['discharge_coeff'],
        detection_credit=defaults['detection_credit'],
        overp_method=defaults['overp_method'],
        tnt_factor=defaults['tnt_factor'],
        bst_flame_speed=defaults['bst_flame_speed'],
        probit_thermal_id=defaults['probit_thermal_id'],
        exposure_time=defaults['exposure_time'],
        probit_overp_id=defaults['probit_overp_id'],
        nozzle_model=defaults['nozzle_model'],
        rel_humid=defaults['rel_humid'],
        verbose=verbose,
        output_dir=output_dir,
        create_plots=create_plots,
    )

    # KGS 기준 적합성 검토
    compliance = check_kr_compliance(results)
    results['compliance'] = compliance

    return results


def run_kr_350bar_analysis(
        locations=None,
        output_dir=None,
        create_plots=True,
        verbose=False,
        **overrides
):
    """
    KGS FP216 기준 350 bar 버스/상용차용 수소 충전소 위험성 평가를 실행합니다.

    Parameters
    ----------
    locations : list of [x, y, z], optional
        재실자 위치 좌표 목록
    output_dir : str or None
        결과 저장 디렉토리
    create_plots : bool
        플롯 생성 여부
    verbose : bool
        상세 로그 출력 여부
    **overrides
        기본값을 덮어쓸 추가 파라미터

    Returns
    -------
    dict
        위험성 평가 결과 딕셔너리
    """
    defaults = get_kr_350bar_defaults()
    defaults.update(overrides)
    _validate_site_inputs(defaults)

    if locations is None:
        locations = [
            [occ['x_dist'], occ['y_dist'], occ['z_dist']]
            for occ in KR_DEFAULT_OCCUPANTS
        ]

    component_set = create_kr_component_set(
        station_type='350bar',
        species=defaults['rel_species'],
        saturated_phase=defaults['rel_phase'],
    )

    log.info("국내 KGS FP216 기준 350 bar 수소 충전소 위험성 평가 시작")

    results = analysis.conduct_analysis(
        pipe_inner_diam=defaults['pipe_inner_diam'],
        amb_temp=defaults['amb_temp'],
        amb_pres=defaults['amb_pres'],
        rel_temp=defaults['rel_temp'],
        rel_pres=defaults['rel_pres'],
        rel_species=defaults['rel_species'],
        locations=locations,
        rel_phase=defaults['rel_phase'],
        component_set=component_set,
        failure_set=kr_failure_set,
        occupant_hours=defaults['occupant_hours'],
        discharge_coeff=defaults['discharge_coeff'],
        detection_credit=defaults['detection_credit'],
        overp_method=defaults['overp_method'],
        tnt_factor=defaults['tnt_factor'],
        bst_flame_speed=defaults['bst_flame_speed'],
        probit_thermal_id=defaults['probit_thermal_id'],
        exposure_time=defaults['exposure_time'],
        probit_overp_id=defaults['probit_overp_id'],
        nozzle_model=defaults['nozzle_model'],
        rel_humid=defaults['rel_humid'],
        verbose=verbose,
        output_dir=output_dir,
        create_plots=create_plots,
    )

    compliance = check_kr_compliance(results)
    results['compliance'] = compliance

    return results


def check_kr_compliance(results):
    """
    위험성 평가 결과를 국내 KGS 기준과 비교하여 적합성을 판단합니다.

    Parameters
    ----------
    results : dict
        conduct_analysis() 반환값

    Returns
    -------
    dict
        기준별 적합 여부 및 평가 결과
        - 'pll_ok': PLL 기준 적합 여부
        - 'far_ok': FAR 기준 적합 여부
        - 'air_ok': AIR 기준 적합 여부
        - 'overall_ok': 전체 적합 여부
        - 'summary': 판정 요약 문자열
    """
    criteria = get_kr_safety_criteria()

    pll = results.get('total_pll', None)
    far = results.get('far', None)
    air = results.get('air', None)

    compliance = {
        'pll_value': pll,
        'far_value': far,
        'air_value': air,
        'pll_limit': criteria['pll_acceptable'],
        'far_limit': criteria['far_acceptable'],
        'air_limit': criteria['air_acceptable'],
        'pll_ok': (pll is not None and pll <= criteria['pll_acceptable']),
        'far_ok': (far is not None and far <= criteria['far_acceptable']),
        'air_ok': (air is not None and air <= criteria['air_acceptable']),
    }

    compliance['overall_ok'] = all([
        compliance['pll_ok'],
        compliance['far_ok'],
        compliance['air_ok'],
    ])

    lines = [
        "=" * 50,
        "  국내 KGS 수소 충전소 위험성 평가 기준 적합성 검토",
        "=" * 50,
    ]
    for metric, label, limit_key in [
        ('pll', 'PLL (fatalities/year)', 'pll_acceptable'),
        ('far', 'FAR (fatalities/10^8 person-hr)', 'far_acceptable'),
        ('air', 'AIR (fatalities/year)', 'air_acceptable'),
    ]:
        val = compliance.get(f'{metric}_value')
        limit = criteria[limit_key]
        ok = compliance.get(f'{metric}_ok')
        val_str = f"{val:.2e}" if val is not None else "N/A"
        status = "적합 ✓" if ok else "부적합 ✗"
        lines.append(f"  {label}")
        lines.append(f"    계산값: {val_str}  |  허용기준: {limit:.2e}  |  판정: {status}")

    lines.append("-" * 50)
    overall = "[ 전체 판정: 적합 ✓ ]" if compliance['overall_ok'] else "[ 전체 판정: 부적합 ✗ - 설계 재검토 필요 ]"
    lines.append(f"  {overall}")
    lines.append("=" * 50)

    compliance['summary'] = "\n".join(lines)
    return compliance


def print_kr_safety_distances():
    """국내 KGS 기준 이격거리 표를 출력합니다."""
    distances = get_kr_safety_distances()
    print("=" * 55)
    print("  KGS FP216 수소 충전소 이격거리 기준")
    print("=" * 55)
    labels = {
        'dispenser_to_boundary':  '충전기  →  부지경계',
        'dispenser_to_building':  '충전기  →  건축물',
        'dispenser_to_flammable': '충전기  →  가연성 시설',
        'dispenser_to_residence': '충전기  →  주거시설',
        'dispenser_to_school':    '충전기  →  학교/의료시설',
        'storage_to_boundary':    '저장용기 → 부지경계',
        'storage_to_building':    '저장용기 → 건축물',
        'storage_to_flammable':   '저장용기 → 가연성 시설',
        'compressor_to_boundary': '압축기  →  부지경계',
        'compressor_to_building': '압축기  →  건축물',
        'storage_to_dispenser':   '저장설비 → 충전기',
        'compressor_to_dispenser':'압축기  →  충전기',
    }
    for key, label in labels.items():
        dist = distances.get(key, '-')
        print(f"  {label:<26}  {dist:>5.1f} m 이상")
    print("=" * 55)
