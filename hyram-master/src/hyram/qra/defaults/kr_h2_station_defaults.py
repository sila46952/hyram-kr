"""
HyRAM-KR 수소충전소 기준 입력값 설정
Korea Hydrogen Refueling Station Default Parameters

참조 기준:
- KGS FP216: 제조식 수소자동차 충전의 시설·기술·검사 기준
- KGS FP217: 저장식 수소자동차 충전의 시설·기술·검사 기준
    (원문 표지 확인: "저장식 수소자동차 충전의 시설·기술·검사 기준",
     Facility/Technical/Inspection Code for Vehicles Refueling by Type of
     Compressed Hydrogen Delivery, KGS FP217 2026, 산업통상자원부 승인
     2026.5.8. — FP216/FP217 은 '액화 vs 압축'이 아니라 '제조식 vs 저장식',
     즉 수소 공급 방식으로 구분된다. 둘 다 압축수소 충전이다.)
- KOSHA GUIDE P-172: 수소충전소 안전 가이드 (미검증 — 원문 대조 필요)
- 수소경제 육성 및 수소 안전관리에 관한 법률 (수소법)
- 국내 수소충전소 설비자료: 압력 및 수소온도 초기값

배관 내경과 부지 환경조건은 시설마다 달라질 수 있으므로 이 모듈에서
공칭충전압력별 국내 대표값으로 지정하지 않는다. 해당 값은 사용자가
대상 시설의 설계자료 또는 기상자료에 따라 입력해야 한다.

Copyright 2015-2025 National Technology & Engineering Solutions of Sandia, LLC (NTESS).
"""

import numpy as np

# ============================================================
# 기준 환경조건
# ============================================================

# 대기 조건
KR_AMB_TEMP_K = 288.15          # 화면 시작값 (K) = 15°C; 사용자가 부지 조건으로 변경
KR_AMB_TEMP_SUMMER_K = 308.15   # 참고 온도 (K) = 35°C
KR_AMB_TEMP_WINTER_K = 258.15   # 참고 온도 (K) = -15°C
KR_AMB_PRES_PA = 101325.0       # 대기압 (Pa)
KR_REL_HUMIDITY = 0.89          # HyRAM+ 화면 시작값; 사용자가 부지 기상자료로 변경

# 700 bar 공칭충전압력 조건의 설비자료 기반 초기값
KR_700BAR_REL_PRES_PA = 87.5e6  # 해석압력 (Pa) = 87.5 MPa
KR_700BAR_REL_TEMP_K = 233.15   # 수소온도 (K) = -40°C
KR_700BAR_PIPE_DIAM_M = None    # 배관 내경은 대상 시설의 설계자료에 따라 입력

# 350 bar 공칭충전압력 조건의 설비자료 기반 초기값
KR_350BAR_REL_PRES_PA = 45.0e6   # 해석압력 (Pa) = 45.0 MPa
KR_350BAR_REL_TEMP_K = 233.15    # 수소온도 (K) = -40°C
KR_350BAR_PIPE_DIAM_M = None     # 배관 내경은 대상 시설의 설계자료에 따라 입력

# ============================================================
# KGS 기준 이격거리 (단위: m)
# KGS FP216 Section 5 기준
# ============================================================

KR_SAFETY_DISTANCES = {
    # 충전설비 기준
    'dispenser_to_boundary': 5.0,        # 충전기 ~ 부지경계: 5m 이상
    'dispenser_to_building': 5.0,        # 충전기 ~ 건축물: 5m 이상
    'dispenser_to_flammable': 8.0,       # 충전기 ~ 가연성 시설: 8m 이상
    'dispenser_to_residence': 10.0,      # 충전기 ~ 주거시설: 10m 이상
    'dispenser_to_school': 30.0,         # 충전기 ~ 학교/의료시설: 30m 이상

    # 저장설비 기준
    'storage_to_boundary': 5.0,          # 저장용기 ~ 부지경계: 5m 이상
    'storage_to_building': 5.0,          # 저장용기 ~ 건축물: 5m 이상
    'storage_to_flammable': 8.0,         # 저장용기 ~ 가연성 시설: 8m 이상

    # 압축기 기준
    'compressor_to_boundary': 5.0,       # 압축기 ~ 부지경계: 5m 이상
    'compressor_to_building': 5.0,       # 압축기 ~ 건축물: 5m 이상

    # 충전소 내부 이격
    'storage_to_dispenser': 5.0,         # 저장설비 ~ 충전기: 5m 이상
    'compressor_to_dispenser': 3.0,      # 압축기 ~ 충전기: 3m 이상
}

# ============================================================
# 점화 확률 (국내 수소 충전소 기준)
# KGS FP216 및 수소 관련 위험성 분석 문헌 기반
# ============================================================

def get_kr_ignition_probs():
    """
    국내 기준 점화 확률을 반환합니다.
    KOSHA 및 KGS 가이드라인 기반.

    Returns
    -------
    dict
        즉시 점화 및 지연 점화 확률 딕셔너리
    """
    return {
        'flow_thresholds': [0.125, 6.25],   # kg/s (수소 기준)
        'immed_ign_probs': [0.008, 0.053, 0.23],
        'delayed_ign_probs': [0.004, 0.027, 0.12],
    }

# ============================================================
# 디스펜서 고장 파라미터 (국내 충전소 기준)
# ============================================================

# 국내 기준 충전소 운영 파라미터
KR_STATION_DEFAULTS = {
    'num_vehicles_per_day': 100,    # 일일 충전 차량 수 (승용차 기준)
    'daily_fuelings': 2,            # 차량당 일일 평균 충전 횟수
    'vehicle_days': 250,            # 연간 운영 일수
    'occupant_hours': 2000,         # 연간 근무자 노출 시간 (hr/year)
    'detection_credit': 0.9,        # 가스 감지기 신뢰도 (90%)
    'num_dispensers': 2,            # 기본 디스펜서 수
}

# ============================================================
# 누출 크기 기본값 (KGS FP216 위험성 평가 기준)
# ============================================================

KR_DEFAULT_LEAK_SIZES = [0.01, 0.10, 1.0, 10.0, 100.0]  # %

# ============================================================
# 안전 설계 기준값
# ============================================================

KR_SAFETY_CRITERIA = {
    # 열복사 기준 (KGS 가이드)
    'thermal_flux_fatality_kw_m2': 37.5,    # 사망 기준 열복사 (kW/m²)
    'thermal_flux_injury_kw_m2': 12.5,      # 부상 기준 열복사 (kW/m²)
    'thermal_flux_pain_kw_m2': 4.7,         # 통증 기준 열복사 (kW/m²)
    'thermal_flux_safe_kw_m2': 1.6,         # 안전 기준 열복사 (kW/m²)

    # 과압 기준 (KGS 가이드)
    'overp_fatality_kpa': 83.0,             # 사망 기준 과압 (kPa)
    'overp_injury_kpa': 17.0,               # 부상 기준 과압 (kPa)
    'overp_structural_kpa': 6.9,            # 구조물 손상 기준 과압 (kPa)

    # 위험성 지표 벤치마크 (국제 표준: IR 1e-6/yr = HSE R2P2 broadly acceptable.
    # P-30-2021 은 정량 수용값을 규정하지 않음 — 본 연구가 비교 목적으로 채택한 벤치마크임)
    'far_acceptable': 1.0,                  # 허용 FAR (fatalities/10^8 person-hours)
    'air_acceptable': 1e-6,                 # 허용 AIR (fatalities/year)
    'pll_acceptable': 1e-4,                 # 허용 PLL (fatalities/year)
}

# ============================================================
# 국내 기준 재실자 그룹 기본값
# ============================================================

# ── 2026-07 제거: 모순된 재실자 세트 ────────────────────────────
# 이 파일에는 3인 재실자 세트가 정의되어 있었고, kr_defaults.py 에는 별개의
# 7인 세트가 있어 두 값이 서로 모순되었다(작업자·고객의 x 위치가 뒤바뀌고,
# 고객 수 50 vs 3, 노출시간 10 h vs 500 h). 임포트 경로에 따라 다른 값이
# 쓰이는 상태였다:
#     from ...defaults import KR_DEFAULT_OCCUPANTS            -> 7인 (kr_defaults)
#     from ...defaults.kr_h2_station_defaults import ...      -> 3인 (여기)
# kr_standards.run_kr_*_analysis() 가 후자를 사용하여, 같은 시설에 대해
# 스크립트마다 다른 재실자 가정이 적용될 수 있었다.
#
# 논문 분석 스크립트(run_qra_canonical 등)는 모두 7인 세트를 사용하므로
# 논문 수치는 영향이 없다. 혼선을 없애기 위해 7인 세트를 정본으로 삼고
# 여기서는 그것을 re-export 한다.
#
# ※ 출처 주의: 7인 세트의 위치·인원은 KGS/KOSHA 근거가 없는 가정값이다.
#   FP216(128p)/FP217(109p) 원문에 재실자 규정 없음. 노출시간 2,000 h/yr 은
#   HyRAM+ 기본값(SAND2022-16425 §2.5.1)과 일치한다(주 5일 × 50주 × 8 h).
#   위치 가정의 영향은 재실자 위치 민감도(1~20 m)로 검증할 것.
def _canonical_occupants():
    from .kr_defaults import KR_DEFAULT_OCCUPANTS as _O
    return _O


class _OccupantsProxy(list):
    """kr_defaults.KR_DEFAULT_OCCUPANTS 를 지연 로딩하는 리스트 프록시.

    kr_defaults 가 이 모듈을 임포트하므로 순환을 피하기 위해 최초 접근 시
    채운다.
    """
    _loaded = False

    def _ensure(self):
        if not self._loaded:
            super().extend(_canonical_occupants())
            self._loaded = True

    def __iter__(self):
        self._ensure(); return super().__iter__()

    def __len__(self):
        self._ensure(); return super().__len__()

    def __getitem__(self, i):
        self._ensure(); return super().__getitem__(i)

    def __repr__(self):
        self._ensure(); return super().__repr__()


KR_DEFAULT_OCCUPANTS = _OccupantsProxy()

# ============================================================
# 편의 함수
# ============================================================

def get_kr_700bar_defaults(pipe_inner_diam=None, rel_humid=None):
    """
    700 bar 공칭충전압력 조건의 해석 초기값을 반환합니다.

    배관 내경과 상대습도는 자동으로 설정하지 않으며 호출자가 대상 시설과
    부지 조건에 따라 전달해야 합니다.

    Returns
    -------
    dict
        분석에 사용할 기본값 딕셔너리
    """
    return {
        # 물리 파라미터
        'rel_species': 'h2',
        'rel_temp': KR_700BAR_REL_TEMP_K,
        'rel_pres': KR_700BAR_REL_PRES_PA,
        'amb_temp': KR_AMB_TEMP_K,
        'amb_pres': KR_AMB_PRES_PA,
        'rel_humid': rel_humid,
        'pipe_inner_diam': pipe_inner_diam,
        'rel_phase': None,

        # 분석 파라미터
        'discharge_coeff': 1.0,
        'detection_credit': KR_STATION_DEFAULTS['detection_credit'],
        'occupant_hours': KR_STATION_DEFAULTS['occupant_hours'],

        # 모델 선택
        'nozzle_model': 'yuce',
        'overp_method': 'bst',
        'tnt_factor': 0.03,
        'bst_flame_speed': 0.35,
        'probit_thermal_id': 'eise',
        'exposure_time': 30,
        'probit_overp_id': 'head',

        # 누출 크기
        'leak_sizes': KR_DEFAULT_LEAK_SIZES,

        # 점화 확률
        'ign_probs': get_kr_ignition_probs(),
    }


def get_kr_350bar_defaults(pipe_inner_diam=None, rel_humid=None):
    """
    350 bar 공칭충전압력 조건의 해석 초기값을 반환합니다.

    배관 내경과 상대습도는 자동으로 설정하지 않으며 호출자가 대상 시설과
    부지 조건에 따라 전달해야 합니다.

    Returns
    -------
    dict
        분석에 사용할 기본값 딕셔너리
    """
    defaults = get_kr_700bar_defaults(
        pipe_inner_diam=pipe_inner_diam,
        rel_humid=rel_humid,
    )
    defaults.update({
        'rel_temp': KR_350BAR_REL_TEMP_K,
        'rel_pres': KR_350BAR_REL_PRES_PA,
    })
    return defaults


def get_kr_safety_distances():
    """국내 KGS 기준 이격거리를 반환합니다."""
    return KR_SAFETY_DISTANCES.copy()


def get_kr_safety_criteria():
    """국내 수소 충전소 안전 기준값을 반환합니다."""
    return KR_SAFETY_CRITERIA.copy()
