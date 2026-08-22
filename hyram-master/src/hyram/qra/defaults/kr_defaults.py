"""
HyRAM-KR 한국 기본값 (KGS FP216/FP217 기반)
kr_h2_station_defaults.py 의 내용을 re-export하고 누락 항목을 추가.
"""
from .kr_h2_station_defaults import (
    KR_AMB_TEMP_K, KR_AMB_PRES_PA, KR_REL_HUMIDITY,
    KR_700BAR_REL_PRES_PA, KR_700BAR_REL_TEMP_K, KR_700BAR_PIPE_DIAM_M,
    KR_350BAR_REL_PRES_PA, KR_350BAR_REL_TEMP_K, KR_350BAR_PIPE_DIAM_M,
    KR_SAFETY_DISTANCES, KR_SAFETY_CRITERIA, KR_DEFAULT_LEAK_SIZES,
    KR_STATION_DEFAULTS,
    get_kr_700bar_defaults, get_kr_350bar_defaults,
    get_kr_safety_distances, get_kr_safety_criteria, get_kr_ignition_probs,
)

# __init__.py 에서 요구하는 추가 항목 ──────────────────────────

# 재실자 목록 (run_kgs_official.py 기준 — dict with x_dist, y_dist, z_dist, count, hours, label)
KR_DEFAULT_OCCUPANTS = [
    {'label': 'Station worker',            'x_dist':   3, 'y_dist': 0, 'z_dist': 1, 'count': 2,  'hours': 2000},
    {'label': 'Customer (in vehicle)',     'x_dist':   5, 'y_dist': 0, 'z_dist': 1, 'count': 3,  'hours':  500},
    {'label': 'Nearby pedestrian',         'x_dist':  10, 'y_dist': 0, 'z_dist': 1, 'count': 5,  'hours':  200},
    {'label': 'Site boundary',             'x_dist':  20, 'y_dist': 0, 'z_dist': 1, 'count': 2,  'hours':  100},
    # 기본 QRA는 방호벽 차폐를 모델링하지 않는다. 아래 결과는 거리 효과만 반영한다.
    {'label': 'Remote resident (unshielded base QRA)',   'x_dist': 110, 'y_dist': 0, 'z_dist': 1, 'count': 4, 'hours': 6000},
    {'label': 'Remote office (unshielded base QRA)',     'x_dist': 120, 'y_dist': 0, 'z_dist': 1, 'count': 6, 'hours': 2000},
    {'label': 'Remote pedestrian (unshielded base QRA)', 'x_dist': 130, 'y_dist': 0, 'z_dist': 1, 'count': 3, 'hours':  300},
]

# 점화 확률 상수
KR_IGNITION_PROBS = get_kr_ignition_probs()

# 충전소 운영 상수 — GUI가 요구하는 키 이름으로 정규화
KR_STATION_OPS = {
    'num_vehicles':  KR_STATION_DEFAULTS.get('num_vehicles_per_day',
                     KR_STATION_DEFAULTS.get('num_vehicles', 100)),
    'daily_fuelings': KR_STATION_DEFAULTS.get('daily_fuelings', 2),
    'vehicle_days':   KR_STATION_DEFAULTS.get('vehicle_days', 250),
    'occupant_hours': KR_STATION_DEFAULTS.get('occupant_hours', 2000),
    'detection_credit': KR_STATION_DEFAULTS.get('detection_credit', 0.9),
    'num_dispensers': KR_STATION_DEFAULTS.get('num_dispensers', 2),
}


def get_kr_occupant_locations():
    """재실자 위치 목록 반환."""
    return [
        [o['x_dist'], o['y_dist'], o['z_dist']]
        for o in KR_DEFAULT_OCCUPANTS
    ]


def check_kr_compliance(pll, far, air):
    """채택한 위험 수용 벤치마크(IR 1e-6/yr 등) 대비 판정. P-30-2021 은 정량값 미규정."""
    return {
        'pll_ok':  pll <= KR_SAFETY_CRITERIA['pll_acceptable'],
        'far_ok':  far <= KR_SAFETY_CRITERIA['far_acceptable'],
        'air_ok':  air <= KR_SAFETY_CRITERIA['air_acceptable'],
        'overall': (pll <= KR_SAFETY_CRITERIA['pll_acceptable'] and
                    far <= KR_SAFETY_CRITERIA['far_acceptable'] and
                    air <= KR_SAFETY_CRITERIA['air_acceptable']),
    }
