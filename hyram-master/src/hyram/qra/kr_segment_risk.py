"""
KGS 기반 국내 수소충전소 구간별 QRA 계산 모듈.

이 모듈은 특허 구현 포인트가 되는 세 가지 계산을 제공합니다.
1. 설비 구간별 위험도 계산
2. 방호벽 손상 단계별 QRA 후처리
3. 설계 변수 변경이 위험도에 미치는 영향 반영
"""

from copy import deepcopy
import importlib.util
import math
import os
import sys

import numpy as np

from hyram.qra import analysis, probits
from hyram.qra.component import create_component_set
from hyram.qra.component_failure import create_failure_set
from hyram.qra.defaults.kr_defaults import (
    get_kr_700bar_defaults,
    get_kr_350bar_defaults,
    get_kr_safety_criteria,
    KR_DEFAULT_OCCUPANTS,
    KR_STATION_OPS,
)
from hyram.qra.defaults.dispenser_failures import kr_failure_set
from hyram.qra.kgs_compliance import evaluate_kgs_compliance


SEGMENT_DEFINITIONS = {
    'compressor_to_storage': {
        'label': '압축기 → 저장용기 구간',
        # 3개 구간 합계 = HyRAM+ 기본값(joint35·pipe5·valve7·instrument3·compressor1·vessel1·filter1·hose1)
        'component_counts': {
            'compressor': 1, 'filter': 1,
            'joint': 13, 'pipe': 2, 'valve': 3, 'instrument': 1,
        },
        'failure_set': None,
        'locations': [[6.0, 0.0, 1.0], [12.0, 0.0, 1.0], [25.0, 0.0, 1.0]],
        'occupant_hours': [2000, 500, 200],
        'occupant_counts': [2, 3, 5],
    },
    'storage_to_dispenser': {
        'label': '저장용기 → 디스펜서 구간',
        'component_counts': {
            'vessel': 1,
            'joint': 15, 'pipe': 2, 'valve': 3, 'instrument': 1,
        },
        'failure_set': None,
        'locations': [[5.0, 0.0, 1.0], [10.0, 0.0, 1.0], [20.0, 0.0, 1.0]],
        'occupant_hours': [2000, 500, 200],
        'occupant_counts': [2, 3, 5],
    },
    'dispenser_to_vehicle': {
        'label': '디스펜서 → 차량 구간',
        'component_counts': {
            'hose': 1,
            'joint': 7, 'pipe': 1, 'valve': 1, 'instrument': 1,
        },
        'failure_set': 'kr_dispenser',
        'locations': [[3.0, 0.0, 1.0], [5.0, 0.0, 1.0], [12.0, 0.0, 1.0]],
        'occupant_hours': [500, 2000, 200],
        'occupant_counts': [3, 2, 5],
    },
}


# ── 설비별(개별 기기) 누출원 정의 ────────────────────────────────────────
# GUI의 LeakSourceType(압축기·저장탱크·디스펜서·차량)에 1:1 대응한다.
# 구간(A→B) 방식과 달리 각 기기를 독립 누출원으로 보고, 그 기기에 귀속되는
# 부품(밸브·조인트·배관 등)의 누출빈도만으로 위험을 산정한다.
EQUIPMENT_DEFINITIONS = {
    'compressor': {
        'label': '압축기',
        # 합계가 HyRAM+ 기본값(compressor1·vessel1·filter1·hose1·joint35·pipe5·valve7·instrument3)이 되도록 분배
        'component_counts': {
            'compressor': 1, 'filter': 1, 'valve': 2,
            'joint': 10, 'pipe': 1, 'instrument': 1,
        },
        'failure_set': None,
        'locations': [[3.0, 0.0, 1.0], [8.0, 0.0, 1.0], [20.0, 0.0, 1.0]],
        'occupant_hours': [2000, 500, 200],
        'occupant_counts': [2, 3, 5],
    },
    'storage': {
        'label': '저장탱크',
        'component_counts': {
            'vessel': 1, 'valve': 2,
            'joint': 12, 'pipe': 2, 'instrument': 1,
        },
        'failure_set': None,
        'locations': [[3.0, 0.0, 1.0], [8.0, 0.0, 1.0], [20.0, 0.0, 1.0]],
        'occupant_hours': [2000, 500, 200],
        'occupant_counts': [2, 3, 5],
    },
    'dispenser': {
        'label': '디스펜서',
        'component_counts': {
            'valve': 2, 'joint': 8, 'pipe': 1, 'instrument': 1,
        },
        'failure_set': None,
        'locations': [[3.0, 0.0, 1.0], [5.0, 0.0, 1.0], [12.0, 0.0, 1.0]],
        'occupant_hours': [500, 2000, 200],
        'occupant_counts': [3, 2, 5],
    },
    'vehicle': {
        'label': '차량(충전)',
        'component_counts': {
            'hose': 1, 'valve': 1, 'joint': 5, 'pipe': 1,
        },
        'failure_set': 'kr_dispenser',   # 충전 중 사고(노즐·커플링·드라이브오프)
        'locations': [[2.0, 0.0, 1.0], [4.0, 0.0, 1.0], [10.0, 0.0, 1.0]],
        'occupant_hours': [500, 2000, 200],
        'occupant_counts': [3, 2, 5],
    },
}


WALL_DAMAGE_STATES = {
    'intact': {
        'label': '정상',
        'thermal_shield': 0.95,
        'overp_shield': 0.60,
        'height_factor': 1.00,
    },
    'cracked': {
        'label': '균열',
        'thermal_shield': 0.70,
        'overp_shield': 0.40,
        'height_factor': 1.00,
    },
    'partial': {
        'label': '부분 파괴',
        'thermal_shield': 0.40,
        'overp_shield': 0.20,
        'height_factor': 0.60,
    },
    'collapsed': {
        'label': '완전 붕괴',
        'thermal_shield': 0.00,
        'overp_shield': 0.00,
        'height_factor': 0.00,
    },
}


DEFAULT_WALL = {
    'x': 5.0,
    'y_min': -50.0,
    'y_max': 50.0,
    'height': 3.0,
}


PROVENANCE_SOURCES = {
    'KGS_KOSHA_CRITERIA': 'KGS/KOSHA safety criteria',
    'HYRAM_MODEL': 'HyRAM+ physics and QRA model',
    'KR_ASSUMED_SCENARIO': 'Korea-specific assumed scenario',
    'USER_INPUT': 'User supplied design variable',
    'DERIVED': 'Derived by HyRAM-KR calculation',
}


DEFAULT_WALL_STRUCTURAL_LIMITS = {
    'crack_overp_pa': 6.9e3,
    'partial_overp_pa': 17.0e3,
    'collapse_overp_pa': 83.0e3,
}

# ── 폭풍하중 변환 상수 ────────────────────────────────────────────────────
# BST 모델은 자유장 입사(side-on) 과압을 산출하나, 폭풍을 마주보는 방호벽
# 전면에는 반사 과압이 작용한다. 구조응답(SDOF) 해석에는 부재 표면에 실제로
# 작용하는 하중을 입력해야 하므로 아래 변환을 거친다.
P_ATM_PA = 101325.0        # 대기압 [Pa]
A_SOUND_MS = 340.3         # 해면 표준 음속 [m/s]
DRAG_COEFF_FRONT = 1.0     # 전면 벽 항력계수 (UFC 3-340-02)
DEFAULT_LOAD_MODEL = 'reflected'   # 'reflected'(기본) | 'incident'(구 버전 대조용)

# wall_response.classify_damage stage → KR 손상 단계 매핑
# (elastic·light: 무손상/경미 → intact/cracked, heavy: 부분파괴, collapse: 붕괴)
SDOF_STAGE_TO_KR_STATE = {
    'elastic':  'intact',
    'light':    'cracked',
    'heavy':    'partial',
    'collapse': 'collapsed',
}

# KGS FP216/FP217 RC 방호벽 기준 최소 사양 (SDOF 구조 물성)
DEFAULT_WALL_SDOF_SPEC = {
    'thickness_m': 0.20,   # KGS FP216 2.7.2.2.1: t ≥ 0.20 m
    'fc_mpa':      24.0,   # KS C25 콘크리트 (설계기준강도 24 MPa)
    'rho_pct':    0.1534,  # φ10@300, 단위폭 1 m, 유효깊이 기준 인장철근비
    'fy_mpa':      400.0,  # SD400 이형철근 항복강도
}


def _load_wall_response():
    """현재 HyRAM-KR 배포본의 구조응답 모듈을 절대경로로 불러온다.

    시스템 검색경로에서 ``wall_response``를 가져오면 다른 HyRAM-KR 사본의
    동명 모듈이 선택될 수 있다. 이 파일을 기준으로 계산한 배포본 루트의
    ``wall_response.py``만 불러와 구조모델과 실행 결과의 일관성을 유지한다.
    """
    project_root = os.path.normpath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     '..', '..', '..', '..')
    )
    module_path = os.path.join(project_root, 'wall_response.py')
    if not os.path.isfile(module_path):
        raise ImportError(
            f'HyRAM-KR 구조응답 모듈을 찾을 수 없습니다: {module_path}')

    module_name = '_hyram_kr_wall_response'
    cached = sys.modules.get(module_name)
    if cached is not None:
        cached_path = os.path.normcase(os.path.abspath(cached.__file__))
        if cached_path == os.path.normcase(os.path.abspath(module_path)):
            return cached

    spec = importlib.util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(
            f'HyRAM-KR 구조응답 모듈을 불러올 수 없습니다: {module_path}')

    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(module_name, None)
        raise
    return module


def get_station_defaults(station_type='350bar'):
    if station_type == '700bar':
        return get_kr_700bar_defaults()
    if station_type == '350bar':
        return get_kr_350bar_defaults()
    raise ValueError("station_type은 '700bar' 또는 '350bar'를 사용하세요.")


def validate_operating_inputs(values):
    """사용자가 지정해야 하는 시설·환경 입력값을 검사한다."""
    pipe_inner_diam = values.get('pipe_inner_diam')
    if pipe_inner_diam is None or float(pipe_inner_diam) <= 0:
        raise ValueError('배관 내경은 대상 시설의 설계자료에 따라 입력해야 합니다.')

    rel_humid = values.get('rel_humid')
    if rel_humid is None or not 0.0 <= float(rel_humid) <= 1.0:
        raise ValueError('상대습도는 0과 1 사이의 부지 조건으로 입력해야 합니다.')


def build_segment_component_set(segment, design=None):
    """Build a segment set with the GUI-resolved per-component frequencies."""
    design = design or {}
    counts = {
        category: int(quantity)
        for category, quantity in segment['component_counts'].items()
        if int(quantity) > 0
    }
    categories = list(counts.keys())
    frequency_overrides = design.get('component_frequencies') or {}
    frequencies = None
    if frequency_overrides:
        frequencies = [frequency_overrides.get(category)
                       for category in categories]
        # A partial frequency dictionary must not mix GUI values and hidden
        # defaults.  Fall back as a whole for backwards-compatible callers.
        if any(value is None for value in frequencies):
            frequencies = None
    return create_component_set(
        categories=categories,
        quantities=list(counts.values()),
        species='h2',
        saturated_phase=None,
        frequencies=frequencies,
    )


def build_failure_set(segment, design):
    if segment.get('failure_set') != 'kr_dispenser':
        return None

    failure_override = design.get('failure_set_override')
    if failure_override is not None:
        return failure_override

    num_vehicles = design.get('num_vehicles', KR_STATION_OPS['num_vehicles'])
    daily_fuelings = design.get('daily_fuelings', KR_STATION_OPS['daily_fuelings'])
    vehicle_days = design.get('vehicle_days', KR_STATION_OPS['vehicle_days'])
    failure_factor = design.get('failure_probability_factor')

    if failure_factor is None:
        return kr_failure_set

    return create_failure_set(
        num_vehicles=num_vehicles,
        daily_fuelings=daily_fuelings,
        vehicle_days=vehicle_days,
        prob_noz_popoff=8.191135225813216e-07 * failure_factor,
        prob_noz_ftc=0.002 * failure_factor,
        prob_mvalve_ftc=0.001 * failure_factor,
        prob_svalve_ftc=0.002 * failure_factor,
        prob_svalve_ccf=0.000127659574468085 * failure_factor,
        prob_prvalve_fto=math.exp(-11.7359368859313) * failure_factor,
        prob_coupl_ftc=9.937394415184339e-05 * failure_factor,
        prob_overp=1.1279661481245145e-05 * failure_factor,
        prob_driveoff=5.160415192262326e-05 * failure_factor,
    )


def merge_segment_design(segment_key, design_variables=None):
    # 구간(SEGMENT_DEFINITIONS) 또는 설비(EQUIPMENT_DEFINITIONS) 키를 모두 허용
    _defs = {**SEGMENT_DEFINITIONS, **EQUIPMENT_DEFINITIONS}
    if segment_key not in _defs:
        raise ValueError(f"지원하지 않는 구간/설비입니다: {segment_key}")

    segment = deepcopy(_defs[segment_key])
    design = dict(design_variables or {})

    if 'component_counts' in design:
        segment['component_counts'].update(design['component_counts'])
    if 'locations' in design:
        segment['locations'] = design['locations']
    if 'occupant_hours' in design:
        segment['occupant_hours'] = design['occupant_hours']
    if 'occupant_counts' in design:
        segment['occupant_counts'] = design['occupant_counts']
    return segment, design


def build_input_provenance(segment_key, station_type, design, wall):
    """계산 입력값의 출처를 기준값/가정값/사용자 입력값으로 구분."""
    user_keys = set(design)
    provenance = {
        'station_type': provenance_record(station_type, 'KR_ASSUMED_SCENARIO'),
        'segment_definition': provenance_record(segment_key, 'KR_ASSUMED_SCENARIO'),
        'component_counts': provenance_record(
            'user override' if 'component_counts' in user_keys else segment_key,
            'USER_INPUT' if 'component_counts' in user_keys else 'KR_ASSUMED_SCENARIO',
        ),
        'qra_model': provenance_record('HyRAM+ conduct_analysis', 'HYRAM_MODEL'),
        'safety_criteria': provenance_record('PLL/FAR/AIR limits', 'KGS_KOSHA_CRITERIA'),
        'wall': provenance_record(
            dict(DEFAULT_WALL if wall is None else wall),
            'USER_INPUT' if wall is not None else 'KR_ASSUMED_SCENARIO',
        ),
        'design_overrides': {
            key: provenance_record(value, 'USER_INPUT')
            for key, value in design.items()
        },
    }
    return provenance


def build_kgs_site_snapshot(design, wall):
    """
    Build the prescriptive-compliance input snapshot.

    Distances are not inferred from QRA receptor coordinates because KGS
    separation distances are layout requirements between equipment/site objects,
    not consequence calculation points.  Projects should supply them explicitly
    through ``design_variables['distances']``.
    """
    return {
        'kgs_code': design.get('kgs_code'),
        'capacity_nm3': design.get('capacity_nm3'),
        'processing_capacity_nm3': design.get('processing_capacity_nm3'),
        'distances': dict(design.get('distances', {})),
        'wall': dict(DEFAULT_WALL if wall is None else wall),
    }


def provenance_record(value, source_key):
    return {
        'value': value,
        'source': source_key,
        'source_label': PROVENANCE_SOURCES[source_key],
    }


def check_kr_compliance(pll, far, air):
    criteria = get_kr_safety_criteria()
    return {
        'pll_value': pll,
        'far_value': far,
        'air_value': air,
        'pll_limit': criteria['pll_acceptable'],
        'far_limit': criteria['far_acceptable'],
        'air_limit': criteria['air_acceptable'],
        'pll_ok': pll <= criteria['pll_acceptable'],
        'far_ok': far <= criteria['far_acceptable'],
        'air_ok': air <= criteria['air_acceptable'],
        'overall_ok': (
            pll <= criteria['pll_acceptable']
            and far <= criteria['far_acceptable']
            and air <= criteria['air_acceptable']
        ),
    }


def estimate_wall_overpressure(results, locations, wall=None):
    """
    기존 QRA 위치별 과압 결과에서 방호벽 위치 과압을 근사합니다.

    방호벽 위치가 QRA location에 없을 수 있으므로 가장 가까운 위치의
    과압을 거리 제곱 감쇠로 보정합니다. 정밀 설계에서는 방호벽 중심점을
    QRA location에 직접 포함하는 것이 권장됩니다.
    """
    wall = dict(DEFAULT_WALL if wall is None else wall)
    overps = np.array(results['position_overps'], dtype=float)
    if overps.size == 0:
        return 0.0

    wall_x = max(float(wall['x']), 0.1)
    best_idx = min(
        range(len(locations)),
        key=lambda idx: abs(max(float(locations[idx][0]), 0.1) - wall_x),
    )
    loc_x = max(float(locations[best_idx][0]), 0.1)
    peak_at_location = float(np.max(overps[best_idx, :]))
    distance_factor = (loc_x / wall_x) ** 2
    return peak_at_location * distance_factor


def estimate_wall_hazard(results, locations, wall=None):
    """누출 크기별 방호벽 위치 과압·임펄스를 추정합니다 (SDOF 연계용).

    HyRAM+ 결과 배열(shape: [n_locations, n_leaks])에서 방호벽 x 좌표에
    가장 가까운 위치를 기준으로 거리 제곱 보정 후 각 누출 크기별 (Pa, Pa·s)를
    반환합니다.

    Returns
    -------
    wall_overps_pa : list[float]   길이 n_leaks, 각 누출 크기별 방호벽 과압 [Pa]
    wall_impulses_pas : list[float] 길이 n_leaks, 각 누출 크기별 방호벽 임펄스 [Pa·s]
    """
    wall = dict(DEFAULT_WALL if wall is None else wall)
    overps = np.array(results['position_overps'], dtype=float)
    impulses = np.array(results['position_impulses'], dtype=float)

    if overps.size == 0:
        return [], []

    n_leaks = overps.shape[1]
    wall_x = max(float(wall['x']), 0.1)
    best_idx = min(
        range(len(locations)),
        key=lambda i: abs(max(float(locations[i][0]), 0.1) - wall_x),
    )
    loc_x = max(float(locations[best_idx][0]), 0.1)
    # 역제곱 거리 보정: 방호벽이 참조 위치보다 더 가까우면 증가, 더 멀면 감소
    distance_factor = (loc_x / wall_x) ** 2

    wall_overps_pa = [
        max(0.0, float(overps[best_idx, j]) * distance_factor)
        for j in range(n_leaks)
    ]
    wall_impulses_pas = [
        max(0.0, float(impulses[best_idx, j]) * distance_factor)
        for j in range(n_leaks)
    ]
    return wall_overps_pa, wall_impulses_pas


def reflection_coefficient(ps_pa, p_atm=P_ATM_PA):
    """정면(수직) 반사계수 Cr = Pr/Ps.

    Rankine-Hugoniot 정면반사 관계(이상기체, γ = 1.4):
        Pr = 2 Ps (7 P0 + 4 Ps) / (7 P0 + Ps)
    약한 충격파에서 Cr → 2, 강한 충격파에서 Cr → 8 로 수렴한다.
    """
    if ps_pa <= 0.0:
        return 1.0
    return 2.0 * (7.0 * p_atm + 4.0 * ps_pa) / (7.0 * p_atm + ps_pa)


def shock_front_velocity(ps_pa, p_atm=P_ATM_PA, a0=A_SOUND_MS):
    """충격파면 전파속도 U = a0 sqrt(1 + 6 Ps / (7 P0))  [m/s]."""
    return a0 * math.sqrt(max(1.0 + 6.0 * max(ps_pa, 0.0) / (7.0 * p_atm), 1.0))


def peak_dynamic_pressure(ps_pa, p_atm=P_ATM_PA):
    """파면 통과 직후 최대 동압 q = 2.5 Ps² / (7 P0 + Ps)  [Pa]."""
    if ps_pa <= 0.0:
        return 0.0
    return 2.5 * ps_pa ** 2 / (7.0 * p_atm + ps_pa)


def blast_face_load(ps_pa, is_pas, wall_height_m, wall_width_m=None,
                    load_model=None):
    """자유장 입사 폭풍(Ps, is)을 방호벽 전면 하중(Pr, ir)으로 변환한다.

    BST 모델이 산출하는 과압은 자유장 입사(side-on) 값이며, HyRAM+ 에서는
    인체 피해 프로빗 모델의 입력으로 사용된다. 폭풍을 마주보는 방호벽 전면은
    유동이 정지하며 반사 과압을 받으므로, 구조응답 해석에 앞서 다음을 수행한다.

      1) 정면반사   : Pr = Cr · Ps,  ir = Cr · is   (등가 지속시간 td 는 불변)
      2) 클리어링   : 유한 크기 벽에서는 자유단으로부터 희박파가 전파하여
                      반사압이 정체압(Ps + Cd·q)으로 완화된다.
                      완화 시간 tc = 3S/U,  S = min(H, W/2)
                      td ≤ tc 이면 하중 종료 전이므로 완화 없음.
      3) 유효 임펄스: 반사 삼각펄스와 클리어링 이력 중 작은 임펄스를 채택하고
                      (UFC 3-340-02), 첨두 Pr 을 유지하는 등가 삼각펄스로 환산.

    보수적 가정: 배면 회절파에 의한 배압 상쇄는 고려하지 않는다(자립식
    방호벽은 배면에도 지연된 하중을 받으므로 순 하중은 본 값보다 작다).

    Parameters
    ----------
    ps_pa : float          자유장 입사 최대 과압 [Pa]
    is_pas : float         자유장 입사 임펄스 [Pa·s]
    wall_height_m : float  방호벽 높이 [m]
    wall_width_m : float   방호벽 폭 [m]. None 이면 높이의 2배로 가정.
    load_model : str       'reflected'(기본) 또는 'incident'(변환 없음, 대조용)

    Returns
    -------
    dict : face_overp_pa, face_impulse_pas, face_td_s,
           Cr, td_free_s, tc_s, U_ms, q_pa, clearing_applied, load_model
    """
    model = (load_model or DEFAULT_LOAD_MODEL).lower()
    ps = max(float(ps_pa), 0.0)
    iss = max(float(is_pas), 0.0)
    td_free = (2.0 * iss / ps) if ps > 0.0 else 0.0

    if model == 'incident' or ps <= 0.0:
        return {
            'face_overp_pa': ps, 'face_impulse_pas': iss, 'face_td_s': td_free,
            'Cr': 1.0, 'td_free_s': td_free, 'tc_s': float('nan'),
            'U_ms': float('nan'), 'q_pa': 0.0,
            'clearing_applied': False, 'load_model': 'incident',
        }

    Cr = reflection_coefficient(ps)
    pr = Cr * ps
    ir_full = Cr * iss                    # 완전 반사 삼각펄스 임펄스

    U = shock_front_velocity(ps)
    H = max(float(wall_height_m), 0.1)
    W = float(wall_width_m) if wall_width_m else 2.0 * H
    S = min(H, max(W, 0.1) / 2.0)         # 클리어링 거리
    tc = 3.0 * S / U

    q = peak_dynamic_pressure(ps)
    p_stag = ps + DRAG_COEFF_FRONT * q    # 클리어링 후 정체압

    clearing = False
    i_eff = ir_full
    if tc < td_free:
        # 클리어링 이력: Pr → p_stag 로 tc 동안 선형 감소, 이후 td 까지 소멸
        i_cleared = 0.5 * (pr + p_stag) * tc + 0.5 * p_stag * (td_free - tc)
        if i_cleared < ir_full:
            i_eff = i_cleared
            clearing = True

    return {
        'face_overp_pa': pr,
        'face_impulse_pas': i_eff,
        'face_td_s': (2.0 * i_eff / pr) if pr > 0.0 else 0.0,
        'Cr': Cr, 'td_free_s': td_free, 'tc_s': tc, 'U_ms': U, 'q_pa': q,
        'clearing_applied': clearing, 'load_model': 'reflected',
    }


def estimate_wall_face_load(results, locations, wall=None, load_model=None,
                            wall_height_m=None, details=False):
    """방호벽 전면에 작용하는 하중(Pr, ir)을 누출 크기별로 반환한다.

    estimate_wall_hazard() 가 주는 자유장 입사 (Ps, is) 에 blast_face_load()
    변환(정면반사 + 클리어링)을 적용한 값으로, SDOF 해석에 직접 입력한다.
    반환 형식은 estimate_wall_hazard() 와 동일하여 대체 사용이 가능하다.

    Parameters
    ----------
    wall_height_m : float  방호벽 높이 [m]. None 이면 wall['height'] 사용.
    details : bool         True 이면 변환 진단값 dict 리스트를 함께 반환.
    """
    wall_d = dict(DEFAULT_WALL if wall is None else wall)
    ps_list, is_list = estimate_wall_hazard(results, locations, wall_d)
    if not ps_list:
        return ([], [], []) if details else ([], [])

    h = (float(wall_height_m) if wall_height_m is not None
         else float(wall_d.get('height', DEFAULT_WALL.get('height', 3.0))))
    w = abs(float(wall_d.get('y_max', 0.0)) - float(wall_d.get('y_min', 0.0)))

    faces = [blast_face_load(p, i, max(h, 0.5), w if w > 0.0 else None, load_model)
             for p, i in zip(ps_list, is_list)]
    pr = [f['face_overp_pa'] for f in faces]
    ir = [f['face_impulse_pas'] for f in faces]
    return (pr, ir, faces) if details else (pr, ir)


def classify_wall_damage_sdof(overp_pa, impulse_pas, wall_spec=None, wall_height_m=None,
                              wall_width_m=None, load_model=None):
    """SDOF 동적 구조 응답 기반 방호벽 손상 단계 및 차폐 계수 산정.

    Parameters
    ----------
    overp_pa : float     방호벽 위치 최대 과압 [Pa]
    impulse_pas : float  방호벽 위치 임펄스 [Pa·s]
    wall_spec : dict     SDOF 구조 물성 (thickness_m, fc_mpa, rho_pct, fy_mpa).
                         None 이면 DEFAULT_WALL_SDOF_SPEC 사용.
    wall_height_m : float  방호벽 높이 [m]. None 이면 DEFAULT_WALL['height'] 사용.

    Returns
    -------
    dict with keys: sdof_stage, sdof_note, kr_state, label,
                    thermal_shield, overp_shield, height_factor,
                    ductility, theta_deg, overp_pa, impulse_pas
    """
    wr = _load_wall_response()

    spec = dict(DEFAULT_WALL_SDOF_SPEC)
    if wall_spec:
        spec.update(wall_spec)

    h = wall_height_m if wall_height_m is not None else float(DEFAULT_WALL.get('height', 3.0))

    sdof_wall = wr.WallSDOF(
        thickness_m=spec['thickness_m'],
        height_m=max(h, 0.5),
        fc_mpa=spec['fc_mpa'],
        rho_pct=spec['rho_pct'],
        fy_mpa=spec['fy_mpa'],
    )

    # 자유장 입사 과압 → 방호벽 전면 하중 변환 (반사·클리어링)
    face = blast_face_load(overp_pa, impulse_pas, max(h, 0.5),
                           wall_width_m=wall_width_m, load_model=load_model)

    P0 = max(face['face_overp_pa'], 1e-3)
    imp = max(face['face_impulse_pas'], 0.0)
    res = wr.assess_wall(P0, imp, sdof_wall)

    sdof_stage = res['stage']
    kr_state = SDOF_STAGE_TO_KR_STATE.get(sdof_stage, 'collapsed')
    shield = WALL_DAMAGE_STATES[kr_state]

    return {
        'structural_model': 'fixed_base_free_top_cantilever_newmark_beta_sdof',
        'boundary_condition': 'fixed_base_free_top_cantilever',
        'sdof_stage':     sdof_stage,
        'sdof_note':      res.get('note', ''),
        'kr_state':       kr_state,
        'label':          shield['label'],
        'thermal_shield': shield['thermal_shield'],
        'overp_shield':   shield['overp_shield'],
        'height_factor':  shield['height_factor'],
        'ductility':      res.get('ductility', 0.0),
        'displacement_mm': res.get('x_max_mm', 0.0),
        'theta_deg':      res.get('theta_deg', 0.0),
        'DLF':            res.get('DLF', 0.0),
        'Tn_ms':          sdof_wall.Tn_s * 1e3,
        'Ru_kpa':         sdof_wall.Ru_pa / 1e3,
        # 자유장 입사값 (BST 원출력)
        'overp_pa':       overp_pa,
        'impulse_pas':    impulse_pas,
        # 방호벽 전면 하중 (SDOF 실제 입력)
        'face_overp_pa':      face['face_overp_pa'],
        'face_impulse_pas':   face['face_impulse_pas'],
        'face_td_ms':         face['face_td_s'] * 1e3,
        'reflection_coeff':   face['Cr'],
        'clearing_time_ms':   face['tc_s'] * 1e3,
        'td_free_ms':         face['td_free_s'] * 1e3,
        'clearing_applied':   face['clearing_applied'],
        'load_model':         face['load_model'],
    }


def apply_wall_damage_sdof(results, locations, occupant_counts, occupant_hours,
                            wall=None, wall_spec=None):
    """누출 크기별 캔틸레버 SDOF 손상 판정과 차폐 위험도를 산정한다.

    각 누출크기의 자유장 입사 과압과 임펄스를 정면 반사하중으로 변환한 후
    하부 고정-상부 자유 캔틸레버의 Newmark-β EPP-SDOF 응답을 계산한다.

    Returns
    -------
    dict : per_leak_sdof (누출 크기별 SDOF 결과), shielded_locations,
           pll, far, air, compliance
    """
    wall_dict = dict(DEFAULT_WALL if wall is None else wall)

    qrads = np.array(results['position_qrads'], dtype=float)
    overps = np.array(results['position_overps'], dtype=float)
    impulses = np.array(results['position_impulses'], dtype=float)
    leak_freqs = [leak['frequency'] for leak in results['leak_results']]

    # 누출 크기별 방호벽 (과압, 임펄스) 추정
    wall_overps_pa, wall_impulses_pas = estimate_wall_hazard(results, locations, wall_dict)
    n_leaks = len(leak_freqs)

    # 누출 크기별 SDOF 손상 판정
    wall_height = float(wall_dict.get('height', DEFAULT_WALL.get('height', 3.0)))
    wall_width = abs(float(wall_dict.get('y_max', 0.0)) - float(wall_dict.get('y_min', 0.0)))
    per_leak_sdof = []
    for j in range(n_leaks):
        sdof_res = classify_wall_damage_sdof(
            wall_overps_pa[j] if j < len(wall_overps_pa) else 0.0,
            wall_impulses_pas[j] if j < len(wall_impulses_pas) else 0.0,
            wall_spec=wall_spec,
            wall_height_m=wall_height,
            wall_width_m=wall_width if wall_width > 0.0 else None,
        )
        per_leak_sdof.append(sdof_res)

    # 차폐 위치 판정 (기하학적 그림자: intact 높이 기준으로 그림자 영역 결정)
    intact_state = WALL_DAMAGE_STATES['intact']
    shield_flags = [is_wall_shadowed(loc, wall_dict, intact_state) for loc in locations]

    # 누출 크기별 차폐 계수 적용
    qrads_mod = qrads.copy()
    overps_mod = overps.copy()
    impulses_mod = impulses.copy()

    for j, sdof in enumerate(per_leak_sdof):
        th_shield = sdof['thermal_shield']
        op_shield = sdof['overp_shield']
        # height_factor: 부분파괴 시 방호벽이 낮아진 효과 반영
        hf = sdof['height_factor']
        for idx, shielded in enumerate(shield_flags):
            if not shielded:
                continue
            # 높이 계수 < 1이면 shadow_h가 줄어 일부 차폐 손실 보정
            effective_th = th_shield * hf
            effective_op = op_shield * hf
            qrads_mod[idx, j] *= (1.0 - effective_th)
            overps_mod[idx, j] *= (1.0 - effective_op)
            impulses_mod[idx, j] *= (1.0 - effective_op)

    pll, far, air = recalculate_risk_metrics(
        qrads_mod, overps_mod, impulses_mod,
        leak_freqs, occupant_counts, occupant_hours,
    )

    return {
        'method':            'newmark_beta_sdof_cantilever',
        'boundary_condition': 'fixed_base_free_top_cantilever',
        'per_leak_sdof':     per_leak_sdof,
        'shielded_locations': shield_flags,
        'pll':               pll,
        'far':               far,
        'air':               air,
        'compliance':        check_kr_compliance(pll, far, air),
    }


def classify_wall_damage_state(overp_pa, wall=None):
    """
    방호벽 위치 과압과 구조 한계값을 비교해 손상 단계를 자동 판정합니다.
    """
    wall = dict(DEFAULT_WALL if wall is None else wall)
    limits = dict(DEFAULT_WALL_STRUCTURAL_LIMITS)
    limits.update(wall.get('structural_limits', {}))

    if overp_pa >= limits['collapse_overp_pa']:
        state = 'collapsed'
    elif overp_pa >= limits['partial_overp_pa']:
        state = 'partial'
    elif overp_pa >= limits['crack_overp_pa']:
        state = 'cracked'
    else:
        state = 'intact'

    return {
        'state': state,
        'label': WALL_DAMAGE_STATES[state]['label'],
        'wall_overp_pa': overp_pa,
        'limits': limits,
    }


def is_wall_shadowed(location, wall, state):
    x, y, z = location
    if x <= wall['x']:
        return False

    effective_height = wall['height'] * state['height_factor']
    if effective_height <= 0:
        return False

    t = wall['x'] / x
    y_cross = y * t
    z_cross = z * t
    return (
        wall['y_min'] <= y_cross <= wall['y_max']
        and z_cross <= effective_height
    )


def apply_wall_damage_state(results, locations, occupant_counts, occupant_hours,
                            wall=None, state_name='intact'):
    wall = dict(DEFAULT_WALL if wall is None else wall)
    state = WALL_DAMAGE_STATES[state_name]

    qrads = np.array(results['position_qrads'], dtype=float)
    overps = np.array(results['position_overps'], dtype=float)
    impulses = np.array(results['position_impulses'], dtype=float)
    leak_freqs = [leak['frequency'] for leak in results['leak_results']]

    shield_flags = [is_wall_shadowed(loc, wall, state) for loc in locations]
    for idx, shielded in enumerate(shield_flags):
        if shielded:
            qrads[idx, :] *= (1 - state['thermal_shield'])
            overps[idx, :] *= (1 - state['overp_shield'])
            impulses[idx, :] *= (1 - state['overp_shield'])

    pll, far, air = recalculate_risk_metrics(
        qrads, overps, impulses, leak_freqs, occupant_counts, occupant_hours)

    return {
        'state': state_name,
        'label': state['label'],
        'thermal_shield': state['thermal_shield'],
        'overp_shield': state['overp_shield'],
        'shielded_locations': shield_flags,
        'pll': pll,
        'far': far,
        'air': air,
        'compliance': check_kr_compliance(pll, far, air),
    }


def recalculate_risk_metrics(qrads, overps, impulses, leak_freqs,
                             occupant_counts, occupant_hours):
    total_hours = sum(n * h for n, h in zip(occupant_counts, occupant_hours))
    pll = 0.0
    individual_risks = []

    for loc_idx in range(len(occupant_counts)):
        individual_risk = 0.0
        for leak_idx, freq in enumerate(leak_freqs):
            p_thermal = thermal_fatality_probability(qrads[loc_idx, leak_idx])
            p_overp = overpressure_fatality_probability(
                overps[loc_idx, leak_idx], impulses[loc_idx, leak_idx])
            p_fatal = 1 - (1 - p_thermal) * (1 - p_overp)
            pll += freq * p_fatal * occupant_counts[loc_idx] * (occupant_hours[loc_idx] / 8760)
            individual_risk += freq * p_fatal
        individual_risks.append(individual_risk)

    far = pll * 1e8 / total_hours if total_hours > 0 else 0.0
    air = max(individual_risks) if individual_risks else 0.0
    return pll, far, air


def thermal_fatality_probability(heat_flux):
    if heat_flux <= 0:
        return 0.0
    return float(probits.compute_thermal_fatality_prob('eise', heat_flux, 30.0))


def overpressure_fatality_probability(overp, impulse):
    if overp <= 0 or impulse <= 0:
        return 0.0
    return float(probits.compute_overpressure_fatality_prob('head', overp, impulse))


def run_kr_segment_analysis(segment_key, station_type='350bar',
                            design_variables=None, wall=None,
                            wall_states=None, output_dir=None,
                            create_plots=False, verbose=False,
                            use_sdof=True, wall_sdof_spec=None,
                            calculate_structural_response=True):
    """
    국내 수소충전소 특정 설비 구간의 QRA를 수행합니다.

    design_variables 예:
        {
            'pipe_inner_diam': 0.012,
            'detection_credit': 0.95,
            'locations': [[5, 0, 1], [15, 0, 1]],
            'occupant_counts': [2, 5],
            'occupant_hours': [2000, 300],
            'component_counts': {'valve': 8},
        }

    Parameters
    ----------
    use_sdof : bool
        하위 버전 호출 호환성을 위해 유지한다. 공식 구조응답 경로는 항상
        하부 고정-상부 자유 캔틸레버 Newmark-β SDOF이며 False는 허용하지 않는다.
    wall_sdof_spec : dict or None
        SDOF 구조 물성 오버라이드. None 이면 DEFAULT_WALL_SDOF_SPEC 사용.
        예: {'thickness_m': 0.25, 'fc_mpa': 30.0, 'rho_pct': 0.5}
    calculate_structural_response : bool
        False이면 기본 QRA와 KGS 판정만 수행하고 방호벽 SDOF 구조응답은
        계산하지 않는다. 방호벽 미설치 시 사용하는 명시적 분기이다.
    """
    if not use_sdof:
        raise ValueError('구형 과압 임계값 판정은 제거되었습니다. 캔틸레버 SDOF를 사용하세요.')

    segment, design = merge_segment_design(segment_key, design_variables)
    defaults = get_station_defaults(station_type)

    for key in [
        'rel_pres', 'rel_temp', 'pipe_inner_diam', 'amb_temp', 'amb_pres',
        'rel_species', 'rel_phase', 'rel_humid', 'detection_credit',
        'discharge_coeff', 'overp_method', 'tnt_factor', 'bst_flame_speed',
        'ign_probs', 'probit_thermal_id', 'exposure_time',
        'probit_overp_id', 'nozzle_model', 'rel_angle', 'mass_flow_rates',
        'ft_overrides',
    ]:
        if key in design:
            defaults[key] = design[key]

    validate_operating_inputs(defaults)

    component_set = build_segment_component_set(segment, design)
    failure_set = build_failure_set(segment, design)
    locations = segment['locations']
    occupant_hours = segment['occupant_hours']
    occupant_counts = segment['occupant_counts']

    results = analysis.conduct_analysis(
        pipe_inner_diam=defaults['pipe_inner_diam'],
        amb_temp=defaults['amb_temp'],
        amb_pres=defaults['amb_pres'],
        rel_temp=defaults['rel_temp'],
        rel_pres=defaults['rel_pres'],
        rel_species=defaults['rel_species'],
        locations=locations,
        rel_phase=defaults['rel_phase'],
        ign_probs=defaults.get('ign_probs'),
        component_set=component_set,
        failure_set=failure_set,
        occupant_hours=occupant_hours,
        discharge_coeff=defaults['discharge_coeff'],
        detection_credit=defaults['detection_credit'],
        overp_method=defaults['overp_method'],
        tnt_factor=defaults['tnt_factor'],
        bst_flame_speed=defaults['bst_flame_speed'],
        probit_thermal_id=defaults['probit_thermal_id'],
        exposure_time=defaults['exposure_time'],
        probit_overp_id=defaults['probit_overp_id'],
        nozzle_model=defaults['nozzle_model'],
        rel_angle=defaults.get('rel_angle', 0.0),
        rel_humid=defaults['rel_humid'],
        mass_flow_rates=defaults.get('mass_flow_rates'),
        ft_overrides=defaults.get('ft_overrides'),
        verbose=verbose,
        output_dir=output_dir,
        create_plots=create_plots,
    )

    base_pll, base_far, base_air = recalculate_risk_metrics(
        np.array(results['position_qrads'], dtype=float),
        np.array(results['position_overps'], dtype=float),
        np.array(results['position_impulses'], dtype=float),
        [leak['frequency'] for leak in results['leak_results']],
        occupant_counts,
        occupant_hours,
    )

    wall_for_calc = dict(DEFAULT_WALL if wall is None else wall)
    kgs_traceable_compliance = evaluate_kgs_compliance(
        build_kgs_site_snapshot(design, wall_for_calc),
        station_type=station_type,
        qra_metrics={
            'pll': base_pll,
            'far': base_far,
            'air': base_air,
        },
    )

    structural_response = None
    if calculate_structural_response:
        # 공식 구조응답 경로: 반사과압·반사임펄스 → 캔틸레버 Newmark-β SDOF.
        sdof_spec = dict(DEFAULT_WALL_SDOF_SPEC)
        if wall_sdof_spec:
            sdof_spec.update(wall_sdof_spec)
        sdof_spec['height_m'] = float(
            wall_for_calc.get('height', DEFAULT_WALL.get('height', 3.0)))
        structural_response = apply_wall_damage_sdof(
            results, locations, occupant_counts, occupant_hours,
            wall=wall_for_calc,
            wall_spec=sdof_spec,
        )

    return {
        'segment_key': segment_key,
        'segment_label': segment['label'],
        'station_type': station_type,
        'design_variables': design,
        'component_counts': segment['component_counts'],
        'locations': locations,
        'occupant_counts': occupant_counts,
        'occupant_hours': occupant_hours,
        'provenance': build_input_provenance(segment_key, station_type, design, wall),
        'hyRAM_results': results,
        'base_metrics': {
            'pll': base_pll,
            'far': base_far,
            'air': base_air,
            'compliance': check_kr_compliance(base_pll, base_far, base_air),
        },
        'kgs_traceable_compliance': kgs_traceable_compliance,
        'structural_response': structural_response,
    }


def run_all_kr_segments(station_type='350bar', design_variables_by_segment=None,
                        wall=None, wall_states=None, output_dir=None,
                        create_plots=False, verbose=False):
    design_variables_by_segment = design_variables_by_segment or {}
    return {
        segment_key: run_kr_segment_analysis(
            segment_key=segment_key,
            station_type=station_type,
            design_variables=design_variables_by_segment.get(segment_key),
            wall=wall,
            wall_states=wall_states,
            output_dir=output_dir,
            create_plots=create_plots,
            verbose=verbose,
        )
        for segment_key in SEGMENT_DEFINITIONS
    }


def find_kgs_compliant_design(segment_key, station_type='350bar',
                              base_design_variables=None, base_wall=None,
                              candidate_space=None, wall_state='auto',
                              objective_weights=None,
                              create_plots=False, verbose=False):
    """
    Solve a discrete constrained wall-design optimization problem.

    The optimizer enumerates the supplied discrete candidate set and selects
    the lowest objective value among candidates satisfying both the HyRAM QRA
    acceptance constraints and the KGS prescriptive-rule checks:

        minimize    C(x)
        subject to  PLL(x) <= PLL_limit
                    FAR(x) <= FAR_limit
                    AIR(x) <= AIR_limit
                    KGS rule failures(x) = 0

    If no feasible candidate exists, `selected` is the least-infeasible
    candidate according to the normalized violation margin.
    """
    base_design_variables = dict(base_design_variables or {})
    base_wall = dict(DEFAULT_WALL if base_wall is None else base_wall)
    candidate_space = candidate_space or default_design_candidate_space()
    objective_weights = dict(default_objective_weights(), **(objective_weights or {}))

    evaluations = []
    for candidate in expand_candidate_space(candidate_space):
        design = deepcopy(base_design_variables)
        wall = deepcopy(base_wall)
        apply_candidate_to_design(design, wall, candidate)

        result = run_kr_segment_analysis(
            segment_key=segment_key,
            station_type=station_type,
            design_variables=design,
            wall=wall,
            wall_states=wall_state,
            create_plots=create_plots,
            verbose=verbose,
        )
        metrics = select_constraint_metrics(result, wall_state)
        compliance = check_kr_compliance(metrics['pll'], metrics['far'], metrics['air'])
        constraints = evaluate_design_constraints(result, metrics, compliance)
        margin = compliance_margin(metrics['pll'], metrics['far'], metrics['air'])
        objective = design_objective_value(candidate, design, wall, objective_weights)
        evaluations.append({
            'candidate': candidate,
            'design_variables': design,
            'wall': wall,
            'metrics': metrics,
            'compliance': compliance,
            'constraints': constraints,
            'objective': objective,
            'margin': margin,
            'result': result,
        })

    feasible = [item for item in evaluations if item['constraints']['overall_feasible']]
    selected = min(
        feasible if feasible else evaluations,
        key=lambda item: item['objective']['total']
        if feasible else (
            item['constraints']['violation_margin'],
            item['objective']['total'],
        ),
    )

    return {
        'segment_key': segment_key,
        'station_type': station_type,
        'optimization_problem': {
            'type': 'discrete_constrained_optimization',
            'objective': 'minimize construction-cost proxy C(x)',
            'constraints': [
                'PLL(x) <= PLL_limit',
                'FAR(x) <= FAR_limit',
                'AIR(x) <= AIR_limit',
                'KGS prescriptive rule failures(x) = 0',
            ],
            'candidate_count': len(evaluations),
            'objective_weights': objective_weights,
        },
        'feasible_found': bool(feasible),
        'selected': selected,
        'evaluations': evaluations,
        'evaluated_count': len(evaluations),
    }


def default_design_candidate_space():
    return {
        'wall_height': [3.0, 4.0, 5.0],
        'wall_length': [20.0, 40.0, 60.0],
        'wall_thickness': [0.20, 0.25, 0.30],
        'wall_x': [5.0, 7.0],
        'detection_credit': [0.90, 0.95, 0.99],
        'failure_probability_factor': [1.0, 0.75, 0.5],
        'distance_factor': [1.0, 1.25],
    }


def expand_candidate_space(candidate_space):
    keys = list(candidate_space)
    candidates = [{}]
    for key in keys:
        values = candidate_space[key]
        candidates = [
            {**candidate, key: value}
            for candidate in candidates
            for value in values
        ]
    return candidates


def apply_candidate_to_design(design, wall, candidate):
    if 'wall_height' in candidate:
        wall['height'] = candidate['wall_height']
    if 'wall_length' in candidate:
        wall['length'] = candidate['wall_length']
        half_length = candidate['wall_length'] / 2
        wall['y_min'] = -half_length
        wall['y_max'] = half_length
    if 'wall_thickness' in candidate:
        wall['thickness'] = candidate['wall_thickness']
    if 'wall_x' in candidate:
        wall['x'] = candidate['wall_x']
    if 'detection_credit' in candidate:
        design['detection_credit'] = candidate['detection_credit']
    if 'failure_probability_factor' in candidate:
        design['failure_probability_factor'] = candidate['failure_probability_factor']
    if 'pipe_inner_diam' in candidate:
        design['pipe_inner_diam'] = candidate['pipe_inner_diam']
    if 'distance_factor' in candidate:
        factor = candidate['distance_factor']
        if 'locations' in design:
            design['locations'] = [
                [loc[0] * factor, loc[1], loc[2]]
                for loc in design['locations']
            ]


def select_constraint_metrics(result, wall_state):
    if wall_state == 'auto':
        state_result = result['structural_response']
        per_leak = state_result.get('per_leak_sdof', [])
        state_name = per_leak[-1]['kr_state'] if per_leak else None
        return {
            'pll': state_result['pll'],
            'far': state_result['far'],
            'air': state_result['air'],
            'wall_state': state_name,
        }
    return {
        'pll': result['base_metrics']['pll'],
        'far': result['base_metrics']['far'],
        'air': result['base_metrics']['air'],
        'wall_state': None,
    }


def compliance_margin(pll, far, air):
    criteria = get_kr_safety_criteria()
    return max(
        pll / criteria['pll_acceptable'],
        far / criteria['far_acceptable'],
        air / criteria['air_acceptable'],
    )


def default_objective_weights():
    return {
        'wall_volume': 1.0,
        'foundation_volume': 0.35,
        'land_setback': 0.20,
        'detection_upgrade': 0.15,
        'failure_reduction': 0.10,
    }


def design_objective_value(candidate, design, wall, weights=None):
    """
    Estimate the optimization objective as a transparent construction-cost proxy.

    The default coefficients are dimensionless study weights, not market costs.
    They can be replaced by project-specific unit costs without changing the
    optimization formulation.
    """
    weights = dict(default_objective_weights(), **(weights or {}))
    height = float(wall.get('height', DEFAULT_WALL['height']))
    length = float(wall.get('length', wall.get('y_max', 50.0) - wall.get('y_min', -50.0)))
    thickness = float(wall.get('thickness', 0.20))
    foundation_height = float(wall.get('foundation_height', max(0.35, 0.25 * height)))
    foundation_width = float(wall.get('foundation_width', max(1.2 * thickness, 0.30)))

    wall_volume = height * length * thickness
    foundation_volume = length * foundation_width * foundation_height
    setback_factor = float(candidate.get('distance_factor', 1.0))
    land_setback = max(0.0, setback_factor - 1.0) * length * max(height, 1.0)
    detection_upgrade = max(0.0, float(design.get('detection_credit', 0.90)) - 0.90)
    failure_reduction = max(
        0.0,
        1.0 - float(design.get('failure_probability_factor', 1.0)),
    )

    components = {
        'wall_volume': wall_volume * weights['wall_volume'],
        'foundation_volume': foundation_volume * weights['foundation_volume'],
        'land_setback': land_setback * weights['land_setback'],
        'detection_upgrade': detection_upgrade * weights['detection_upgrade'],
        'failure_reduction': failure_reduction * weights['failure_reduction'],
    }
    return {
        'total': sum(components.values()),
        'components': components,
        'raw': {
            'wall_volume_m3': wall_volume,
            'foundation_volume_m3': foundation_volume,
            'land_setback_proxy': land_setback,
            'detection_credit_increase': detection_upgrade,
            'failure_probability_reduction': failure_reduction,
        },
        'weights': weights,
    }


def evaluate_design_constraints(result, metrics, compliance):
    kgs_summary = result.get('kgs_traceable_compliance', {}).get('summary', {})
    kgs_failures = kgs_summary.get('fail_count', 0)
    risk_margin = compliance_margin(metrics['pll'], metrics['far'], metrics['air'])
    qra_ok = compliance['overall_ok']
    kgs_ok = kgs_summary.get('overall_ok') is True
    violation_margin = max(0.0, risk_margin - 1.0) + float(kgs_failures)

    return {
        'pll_ok': compliance['pll_ok'],
        'far_ok': compliance['far_ok'],
        'air_ok': compliance['air_ok'],
        'qra_ok': qra_ok,
        'kgs_ok': kgs_ok,
        'kgs_fail_count': kgs_failures,
        'risk_margin': risk_margin,
        'violation_margin': violation_margin,
        'overall_feasible': qra_ok and kgs_ok,
    }


def candidate_complexity_score(candidate):
    """Backward-compatible alias for older reports; use objective['total']."""
    wall = dict(DEFAULT_WALL)
    design = {}
    apply_candidate_to_design(design, wall, candidate)
    return design_objective_value(candidate, design, wall)['total']


def diagnose_segment_result(segment_result):
    """
    구간별 QRA 결과에서 위험도 지배 요인을 추출합니다.

    반환 항목:
    - 기준 초과 비율이 가장 큰 지표
    - 위치별 개인 위험도(AIR 후보)
    - 누출 크기별 PLL 기여도
    - 방호벽 정상 대비 완전 붕괴의 PLL 감소율
    """
    hy_results = segment_result['hyRAM_results']
    qrads = np.array(hy_results['position_qrads'], dtype=float)
    overps = np.array(hy_results['position_overps'], dtype=float)
    impulses = np.array(hy_results['position_impulses'], dtype=float)
    leak_results = hy_results['leak_results']
    leak_freqs = [leak['frequency'] for leak in leak_results]
    leak_sizes = [leak['leak_size'] for leak in leak_results]
    occupant_counts = segment_result['occupant_counts']
    occupant_hours = segment_result['occupant_hours']
    locations = segment_result['locations']

    location_risks = []
    leak_pll_contribs = [0.0 for _ in leak_results]

    for loc_idx, loc in enumerate(locations):
        individual_risk = 0.0
        pll_contrib = 0.0
        for leak_idx, freq in enumerate(leak_freqs):
            p_thermal = thermal_fatality_probability(qrads[loc_idx, leak_idx])
            p_overp = overpressure_fatality_probability(
                overps[loc_idx, leak_idx], impulses[loc_idx, leak_idx])
            p_fatal = 1 - (1 - p_thermal) * (1 - p_overp)
            individual_risk += freq * p_fatal
            contrib = (
                freq * p_fatal * occupant_counts[loc_idx]
                * (occupant_hours[loc_idx] / 8760)
            )
            pll_contrib += contrib
            leak_pll_contribs[leak_idx] += contrib

        location_risks.append({
            'index': loc_idx,
            'location': loc,
            'occupant_count': occupant_counts[loc_idx],
            'occupant_hours': occupant_hours[loc_idx],
            'individual_risk': individual_risk,
            'pll_contribution': pll_contrib,
        })

    criteria = get_kr_safety_criteria()
    base = segment_result['base_metrics']
    metric_ratios = {
        'pll': base['pll'] / criteria['pll_acceptable'],
        'far': base['far'] / criteria['far_acceptable'],
        'air': base['air'] / criteria['air_acceptable'],
    }
    dominant_metric = max(metric_ratios, key=metric_ratios.get)
    dominant_location = max(location_risks, key=lambda item: item['individual_risk'])

    leak_contributions = [
        {
            'leak_size': leak_sizes[idx],
            'frequency': leak_freqs[idx],
            'pll_contribution': leak_pll_contribs[idx],
        }
        for idx in range(len(leak_results))
    ]
    dominant_leak = max(leak_contributions, key=lambda item: item['pll_contribution'])

    wall_effect = None
    structural = segment_result.get('structural_response') or {}
    if structural:
        wall_pll = structural.get('pll', base['pll'])
        wall_effect = {
            'structural_model': structural.get('method'),
            'wall_pll': wall_pll,
            'unshielded_pll': base['pll'],
            'pll_reduction_fraction': (
                1 - wall_pll / base['pll'] if base['pll'] > 0 else 0.0
            ),
        }

    return {
        'segment_key': segment_result['segment_key'],
        'segment_label': segment_result['segment_label'],
        'dominant_metric': dominant_metric,
        'metric_ratios': metric_ratios,
        'dominant_location': dominant_location,
        'location_risks': location_risks,
        'dominant_leak': dominant_leak,
        'leak_contributions': leak_contributions,
        'wall_effect': wall_effect,
    }


def diagnose_all_segments(results):
    return {
        segment_key: diagnose_segment_result(segment_result)
        for segment_key, segment_result in results.items()
    }
