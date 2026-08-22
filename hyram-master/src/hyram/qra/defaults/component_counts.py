"""
부품 수량 기본값 (HyRAM 상류 원본 + 국내 충전소 구성 가정)

★ 2026-07 출처 정정 ─────────────────────────────────────────────
이전 판은 아래 _KR_* 수량에 "KGS FP216 §4 기준", "KGS FP217 기준" 이라는
출처를 표기하였으나, 이는 사실이 아니다. 원문을 전수 검색하여 확인한 결과:

  · KGS FP216 2026 (제조식, 128p) — 부품 수량 명세 0건
  · KGS FP217 2026 (저장식, 109p) — 부품 수량 명세 0건

가스안전 코드는 설비의 '요구사항'(이격거리·방호벽·안전장치 등)을 규정할 뿐
시설의 '부품 인벤토리'를 규정하지 않는다. 따라서 아래 수량은 KGS 근거가 없는
**국내 표준 충전소 구성 가정값**이며, 실측(P&ID·준공도면) 자료가 아니다.

★ 700bar/350bar 라벨에 대한 경고
이전 판은 '700bar'를 FP216, '350bar'를 FP217 에 대응시켰으나 이 역시 틀렸다.
FP216/FP217 은 압력이 아니라 **수소 공급 방식**으로 구분된다.
  · FP216 = 제조식 (On-Site Hydrogen Production)
  · FP217 = 저장식 (Compressed Hydrogen Delivery)
둘 다 압축수소 충전이며, FP217 은 압력을 언급조차 하지 않는다(검색 0건).
FP216 의 압력 언급은 "CHSS 의 압력은 87.5 ㎫를 초과하지 않아야 한다"(차량
저장시스템 상한) 2건뿐이다. 아래 '700bar'/'350bar' 키는 **시나리오 라벨**로만
해석해야 하며 규제 구분이 아니다.

★ 중요: 이 수량은 위험도의 지배 입력이다
사건수 복구(dispenser_failures.py, 2026-07) 이후 충전 운영사고 기여도는 약
11% 로 낮아졌고, 나머지 약 90% 를 부품 누출이 지배한다. 즉 아래 수량 가정이
결론을 좌우하므로 반드시 민감도 분석과 함께 보고해야 한다.
"""

# ── HyRAM 원본: 수소 가스 기본 부품 수량 ──────────────────────
_H2_GAS_COUNTS = {
    'compressor': 1,
    'vessel':     1,
    'filter':     1,
    'hose':       1,
    'joint':     35,
    'pipe':       5,
    'valve':      7,
    'instrument': 3,
    'extra component 1': 0,
    'extra component 2': 0,
}

_H2_LIQ_COUNTS = {
    'compressor': 1,
    'vessel':     1,
    'filter':     1,
    'hose':       1,
    'joint':     19,
    'pipe':       5,
    'valve':      7,
    'instrument': 3,
    'extra component 1': 0,
    'extra component 2': 0,
}


def get_component_counts_for_species(species, saturated_phase=None):
    """
    HyRAM 기본 부품 수량 반환.

    Parameters
    ----------
    species : str or dict
    saturated_phase : str or None

    Returns
    -------
    dict  {category: count}
    """
    if isinstance(species, dict):
        # 혼합 가스 → 수소 기본값 사용
        return _H2_GAS_COUNTS.copy()

    sp = species.lower()
    if saturated_phase in ('liquid', 'sat_liquid', 'liq'):
        return _H2_LIQ_COUNTS.copy()
    return _H2_GAS_COUNTS.copy()


# ── 부품 수량 = HyRAM+ 문서화 기본값 (2026-08 교체) ──────────────
# 이전 판의 _KR_700/350BAR_COUNTS(조인트43~50·밸브10~15 등)는 KGS 근거도
# 실측(P&ID)도 없는 과다 가정값이어서, Sandia HyRAM+ 가 문서화한 일반 수소
# 시스템 기본 구성값(_H2_GAS_COUNTS)으로 교체하였다. 이는 특정 국내 충전소의
# 실측이 아니라 '문서화된 대표 기본값'이며, 국내 실측 P&ID 확보 시 갱신해야 한다.
# 350bar/700bar 는 부품 수량이 동일하고(문서화된 차이 근거 없음), 압력·온도·
# 압력 등급을 변경해도 사용자가 입력한 배관 내경과 부품 수량은 유지한다.
_HYRAM_DEFAULT_COUNTS = {
    'compressor': 1,
    'vessel':     1,
    'filter':     1,
    'hose':       1,
    'joint':     35,
    'pipe':       5,   # 배관 길이 [m]
    'valve':      7,
    'instrument': 3,
}
_KR_700BAR_COUNTS = dict(_HYRAM_DEFAULT_COUNTS)
_KR_350BAR_COUNTS = dict(_HYRAM_DEFAULT_COUNTS)

# 시나리오 라벨 'lh2' (가정값, 실측 아님)
_KR_LH2_COUNTS = {
    'compressor': 1,
    'vessel':     1,
    'filter':     2,
    'hose':       3,
    'joint':     25,
    'pipe':      20,
    'valve':     12,
    'instrument': 5,
}

# 시나리오 라벨 'combined' (가정값, 실측 아님)
_KR_COMBINED_COUNTS = {
    'compressor': 2,
    'vessel':     3,
    'filter':     3,
    'hose':       4,
    'joint':     60,
    'pipe':      45,
    'valve':     20,
    'instrument': 8,
}


# GUI models.py 호환 상수 별칭
kr_h2_gas_700bar_component_counts = _KR_700BAR_COUNTS
kr_h2_gas_350bar_component_counts = _KR_350BAR_COUNTS
kr_h2_liquid_component_counts = {**_KR_LH2_COUNTS, 'flange': 8}


def get_kr_component_counts(station_type: str) -> dict:
    """
    국내 충전소 부품 수량 가정값 반환.

    주의: 이 값은 KGS 근거가 없는 가정값이다(모듈 상단 주석 참조).
    station_type 의 '700bar'/'350bar' 는 시나리오 라벨이며 FP216/FP217
    구분(제조식/저장식)과 무관하다.

    Parameters
    ----------
    station_type : str
        '700bar', '350bar', 'lh2', 'combined'

    Returns
    -------
    dict  {category: count}
    """
    st = station_type.lower().replace(' ', '')
    mapping = {
        '700bar': _KR_700BAR_COUNTS,
        '350bar': _KR_350BAR_COUNTS,
        'lh2':    _KR_LH2_COUNTS,
        'combined': _KR_COMBINED_COUNTS,
    }
    if st not in mapping:
        raise ValueError(f"station_type must be one of {list(mapping.keys())}, got '{station_type}'")
    return mapping[st].copy()
