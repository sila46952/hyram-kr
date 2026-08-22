# -*- coding: utf-8 -*-
"""
디스펜서 고장 파라미터 기본값

★ 2026-07 복구 이력 ─────────────────────────────────────────────
이 파일은 이전에 상류 HyRAM+ 값과 다른 값을 담고 있었고, 그 결과
사건수(fault tree)가 조용히 붕괴하여 위험도가 547배 과대 산출되었다.
아래 값은 상류 원본(pip hyram==6.1)과 대조하여 복구한 것이다.

  검증 출처:
    - SAND2022-16425, HyRAM+ v5.0 Technical Reference Manual,
      Table 2-3(부품 고장) / Table 2-4(사고 발생), 식 (17)~(21)
    - pip hyram==6.1 : src/hyram/qra/defaults/dispenser_failures.py

  복구 전 오류 (참고):
    · 'Pressure-relief valve' 항목 부재 → component_failure.py 의
      calc_freq_overp_rupture 가 식(19)의 p_PRD,FTO 인자를 건너뜀
      → freq_overp_rupture 32,687배 과대
    · 'Accident' → 'Vehicle'/'Coupling' 으로 컴포넌트명이 바뀌어
      calc_prob_driveoff 에서 0.0065 가 중복 곱해짐 (식 20 위반)
    · Breakaway FTC 0.001 (상류 9.937e-05, 10배 과대)
    · 'Nozzle','Pop-off' 항목 부재

★ 국내화(localization) 범위
  본 포크가 국내화하는 것은 '처리량'뿐이다: 100대/일 × 2회/대 × 250일/년
  = 50,000 회/년 (KR_STATION_OPS, kr_defaults.py). 고장확률 자체는 국내
  실측 자료가 없으므로 상류 Sandia 값을 그대로 사용한다. 국내 고장 통계가
  확보되면 이 값들을 교체해야 한다.
"""
from ..component_failure import ComponentFailure, ComponentFailureSet

# ── 상류 HyRAM+ 6.1 원본: 불확실성 분포 정의 ──────────────────
# uncertainty.py:set_fueling_failure_definitions() 가 이 구조를 요구한다.
# (이전 포크는 이 이름을 처리량 dict 로 덮어써 UQ 모듈을 깨뜨렸다.)
default_fueling_parameters = {
    'Nozzle': {
        'mode': ['Pop-off', 'Failure to close'],
        'distribution_type': ['beta', 'deterministic'],
        'distribution_parameters': [
            {'a': 0.5, 'b': 610415.5},
            {'value': 0.002},
        ],
    },
    'Manual valve': {
        'mode': 'Failure to close',
        'distribution_type': 'deterministic',
        'distribution_parameters': {'value': 0.001},
    },
    'Solenoid valves': {
        'mode': ['Failure to close', 'Common-cause failure'],
        'distribution_type': ['deterministic', 'deterministic'],
        'distribution_parameters': [
            {'value': 0.002},
            {'value': 0.000127659574468085},
        ],
    },
    'Pressure-relief valve': {
        'mode': 'Failure to open',
        'distribution_type': 'log_normal',
        'distribution_parameters': {
            'mu': -11.7359368859313,
            'sigma': 0.667849415603714,
        },
    },
    'Breakaway coupling': {
        'mode': 'Failure to close',
        'distribution_type': 'beta',
        'distribution_parameters': {'a': 0.5, 'b': 5031},
    },
    'Accident': {
        'mode': ['Overpressure during fueling', 'Driveoff'],
        'distribution_type': ['beta', 'beta'],
        'distribution_parameters': [
            {'a': 3.5, 'b': 310289.5},
            {'a': 31.5, 'b': 610384.5},
        ],
    },
}

# ── 결정론적 대표값 (위 분포의 평균/중앙값) ───────────────────
# Beta 평균 = a/(a+b), Lognormal 중앙값 = exp(mu)
_upstream_failures = [
    ComponentFailure('Nozzle',                'Pop-off',                     8.191135225813216e-07),
    ComponentFailure('Nozzle',                'Failure to close',            0.002),
    ComponentFailure('Manual valve',          'Failure to close',            0.001),
    ComponentFailure('Solenoid valves',       'Failure to close',            0.002),
    ComponentFailure('Solenoid valves',       'Common-cause failure',        0.000127659574468085),
    ComponentFailure('Pressure-relief valve', 'Failure to open',             8.001057112661898e-06),
    ComponentFailure('Breakaway coupling',    'Failure to close',            9.937394415184339e-05),
    ComponentFailure('Accident',              'Overpressure during fueling', 1.1279661481245145e-05),
    ComponentFailure('Accident',              'Driveoff',                    5.160415192262326e-05),
]

# 상류 기본 세트 (20대/일) — 원본과 동일하게 유지
default_failure_set = ComponentFailureSet(
    num_vehicles=20,
    daily_fuelings=2,
    vehicle_days=250,
    failures=list(_upstream_failures),
)

# ── 국내 세트: 처리량만 국내화, 고장확률은 상류값 ─────────────
# 100대/일 × 2회/대 × 250일/년 = 50,000 회/년
KR_NUM_VEHICLES, KR_DAILY_FUELINGS, KR_VEHICLE_DAYS = 100, 2, 250

kr_failure_set = ComponentFailureSet(
    num_vehicles=KR_NUM_VEHICLES,
    daily_fuelings=KR_DAILY_FUELINGS,
    vehicle_days=KR_VEHICLE_DAYS,
    failures=list(_upstream_failures),
)

# 하위호환 별칭. 복구 전 이름은 _kr_failures 였고 '국내 고장확률'을 뜻하는 듯
# 보였으나, 실제로는 상류 기본값의 축자 복사였다(값이 한 개도 다르지 않았음).
# 오해를 피하기 위해 _upstream_failures 로 개명하고 별칭만 남긴다.
_kr_failures = _upstream_failures
