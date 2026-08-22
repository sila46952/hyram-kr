# -*- coding: utf-8 -*-
"""
wall_response.py — 방호벽 폭발 구조 응답 모듈 (탄소성 SDOF, Newmark-β 수치적분)

목적
----
HyRAM+ BST 모델이 산출하는 방호벽 위치의 (과압 P, 임펄스 i)로부터
철근콘크리트 방호벽의 동적 구조 응답을 평가하고 손상·붕괴 단계를 판정한다.

기존 blast_wall_destruction.py 의 compute_sdof() 를 대체한다. 개선점:
  (1) 날조된 경험식 td = 0.4·P^-0.30  →  실제 임펄스 기반 td = 2i/P (등가 삼각펄스)
  (2) 조건분기 DLF 근사(충격영역 2π·td/T, 이론값의 2배 과대) → Newmark-β 수치적분
  (3) 탄성 전용 → 탄소성(elastic-perfectly-plastic) + 연성비 μ·등가 회전각 θ 기준
      (UFC 3-340-02 / ASCE 59-11 RC 응답한계)

방호벽의 경계조건은 KGS가 제시하는 기초 제원을 반영하여 하부 고정-상부
자유 캔틸레버로 한정한다. 상부 지지를 가정한 양단 단순지지 결과는 산정하지
않는다.

검증(3층)
  - 해석: 삼각펄스 충격/준정적 점근선(π·td/T, DLF→2)에 수치해가 수렴
  - P-I 선도: 붕괴 경계가 임펄스 점근선 i_a, 과압 점근선 P_a 에 수렴
  - 실험: 동일 하중영역 RC패널 폭발시험은 문헌 인용(향후 물리검증 과제)

참고: PDC-TR 06-01 Rev. 1 (2008); PDC-TR 06-08 (2025);
      ACI 318 (2019); J. M. Biggs (1964).

Copyright 2015-2025 NTESS. HyRAM-KR extension module.
"""
from __future__ import annotations
import math
from dataclasses import dataclass, field

import numpy as np


# ─────────────────────────────────────────────────────────────
# 재료·기하 → 등가 SDOF 물성
# ─────────────────────────────────────────────────────────────
def fc_from_mix(cement_kg, water_kg, sand_kg=0.0, gravel_kg=0.0):
    """콘크리트 배합 → 설계기준강도 f'c [MPa] 및 단위 질량 [kg/m³].

    물-시멘트비(W/C)로부터 압축강도를 추정한다. Abrams 법칙 계열의 국내 실무
    경험식 f'c = 21·(C/W) − 14 를 사용한다(KCI 콘크리트구조기준 해설의 배합강도
    산정 관행). 배합이 지정되면 이 값이 f'c 를 결정하므로, 배합 변경이 방호벽
    저항과 고유주기에 실제로 반영된다.

    Returns
    -------
    (fc_mpa, rho_concrete_kg_m3, wc_ratio)
    """
    wc = water_kg / max(cement_kg, 1.0)
    fc = 21.0 / max(wc, 0.2) - 14.0
    rho = cement_kg + water_kg + sand_kg + gravel_kg
    return max(fc, 10.0), (rho if rho > 0 else 2400.0), wc


# 국내 이형철근 공칭 단면적 [mm²] (KS D 3504 철근콘크리트용 봉강)
REBAR_AREA_MM2 = {10: 71.33, 13: 126.7, 16: 198.6, 19: 286.5, 22: 387.1, 25: 506.7}


def rho_from_rebar(dia_mm, spacing_mm, thickness_m, cover_m=0.04):
    """배근 사양(직경·간격) → 인장철근비 ρ [%].

    KGS FP217 2.7.2.2.1 은 "직경 10 mm 이상의 철근을 가로·세로 300 mm 이하의
    간격으로 배근"만 규정하고 배근 층수·지지조건·피복을 규정하지 않는다.
    따라서 아래 가정을 명시적으로 둔다(민감도로 검증할 것).

      가정 1. 단위폭 1 m 의 1방향 휨으로 해석한다.
      가정 2. 인장측 1개 층이 휨에 기여한다(단배근 인장측 또는 복배근의
              인장면). 압축철근 기여는 무시한다(보수적).
      가정 3. 유효깊이 d = t − cover 로 둔다(WallSDOF.__post_init__ 과 동일
              정의). 철근 반경만큼의 추가 감소는 무시한다.
      가정 4. 피복은 기본 40 mm (옥외 노출 콘크리트 실무값). KGS 미규정.

    ρ = A_s / (b · d),  A_s = (1000/spacing) · A_bar  [mm²/m],  b = 1000 mm

    Parameters
    ----------
    dia_mm : int      철근 공칭 직경 (10, 13, 16, ...)
    spacing_mm : float  배근 간격
    thickness_m : float 벽 두께
    cover_m : float     피복

    Returns
    -------
    rho_pct : float   인장철근비 [%]
    """
    ab = REBAR_AREA_MM2.get(int(dia_mm))
    if ab is None:
        ab = math.pi * dia_mm ** 2 / 4.0
    as_per_m = (1000.0 / spacing_mm) * ab           # mm²/m
    d_mm = max(thickness_m - cover_m, 0.03) * 1000.0
    return as_per_m / (1000.0 * d_mm) * 100.0


@dataclass
class WallSDOF:
    """하부 고정-상부 자유 RC 방호벽 스트립(단위폭 1 m)의 등가 SDOF 계.

    Parameters
    ----------
    thickness_m : 벽 두께 t [m]
    height_m    : 순 높이(경간) L [m]
    fc_mpa      : 콘크리트 설계기준강도 f'c [MPa]. mix_* 가 주어지면 무시되고
                  배합으로부터 산정된 값이 사용된다.
    rho_pct     : 인장철근비 ρ [%] (0 → 무근, 휨강도는 파괴계수 사용)
    fy_mpa      : 철근 항복강도 [MPa]
    cover_m     : 피복 [m]
    mix_cement_kg, mix_water_kg, mix_sand_kg, mix_gravel_kg :
                  콘크리트 배합 [kg/m³]. 시멘트·물이 모두 지정되면 W/C 로부터
                  f'c 를 산정하고 단위 질량도 배합 합계로 대체한다.
    하중-질량 변환계수 K_LM은 캔틸레버 균등분포하중의 탄성 변형형상에
    해당하는 0.65로 고정한다.
    철근콘크리트 단면의 유효단면2차모멘트는 PDC-TR 06-01에 따라
    총단면과 균열환산단면의 평균 Ie=(Ig+Ic)/2로 산정한다.
    """
    thickness_m: float = 0.12
    height_m:    float = 2.0
    fc_mpa:      float = 25.0
    rho_pct:     float = 0.3
    fy_mpa:      float = 400.0
    Es_gpa:      float = 200.0          # 철근 탄성계수 [GPa]
    cover_m:     float = 0.03
    rho_concrete: float = 2400.0        # kg/m³
    mix_cement_kg: float = 0.0
    mix_water_kg:  float = 0.0
    mix_sand_kg:   float = 0.0
    mix_gravel_kg: float = 0.0
    klm_elastic: float = field(init=False, default=0.65)
    wc_ratio:    float = field(init=False, default=0.0)

    # 파생 물성(post-init에서 채움)
    Ec_pa:   float = field(init=False)
    Es_pa:   float = field(init=False)
    Ig_m3:   float = field(init=False)  # 총단면2차모멘트 [m^4/m]
    Ic_m3:   float = field(init=False)  # 균열환산단면2차모멘트 [m^4/m]
    Ie_m3:   float = field(init=False)  # 평균 유효단면2차모멘트 [m^4/m]
    EI:      float = field(init=False)   # N·m²/m (단위폭)
    k_area:  float = field(init=False)   # 저항강성 [Pa/m] (압력/처짐)
    m_area:  float = field(init=False)   # 등가 단위면적 질량 [kg/m²]
    Ru_pa:   float = field(init=False)   # 극한 저항압력 [Pa]
    y_el_m:  float = field(init=False)   # 항복 처짐 [m]
    Tn_s:    float = field(init=False)   # 고유주기 [s]
    gov:     str   = field(init=False)   # 지배 파괴모드

    def __post_init__(self):
        # 배합이 지정되면 W/C 로부터 f'c 와 단위 질량을 산정한다(배합→강도 연결).
        if self.mix_cement_kg > 0 and self.mix_water_kg > 0:
            fc_mix, rho_mix, wc = fc_from_mix(
                self.mix_cement_kg, self.mix_water_kg,
                self.mix_sand_kg, self.mix_gravel_kg)
            self.fc_mpa = fc_mix
            self.rho_concrete = rho_mix
            self.wc_ratio = wc

        t, L, fc = self.thickness_m, self.height_m, max(self.fc_mpa, 10.0)
        d = max(t - self.cover_m, 0.03)

        # 강성: PDC-TR 06-01의 RC 평균단면2차모멘트 Ie=(Ig+Ic)/2.
        # Ic는 인장콘크리트를 무시하고 인장철근을 콘크리트로 환산한
        # 단배근 직사각형 균열단면에서 계산한다(모든 값은 단위 폭 기준).
        self.Ec_pa = 4700.0 * math.sqrt(fc) * 1e6
        self.Es_pa = self.Es_gpa * 1e9
        self.Ig_m3 = t ** 3 / 12.0               # m⁴/m
        if self.rho_pct > 0:
            rho = self.rho_pct / 100.0
            as_per_width = rho * d               # m²/m
            modular_ratio = self.Es_pa / self.Ec_pa
            na = modular_ratio * as_per_width
            neutral_axis = math.sqrt(na ** 2 + 2.0 * na * d) - na
            self.Ic_m3 = (neutral_axis ** 3 / 3.0
                          + na * (d - neutral_axis) ** 2)
            self.Ie_m3 = 0.5 * (self.Ig_m3 + self.Ic_m3)
        else:
            # 무근콘크리트는 PDC의 RC 균열환산단면 적용대상이 아니다.
            # 기존 입력 호환을 위해 균열 후 인장강성을 0으로 둔 평균값을
            # 사용하되, KGS 방호벽 평가는 rho_pct > 0 조건으로 수행한다.
            self.Ic_m3 = 0.0
            self.Ie_m3 = 0.5 * self.Ig_m3
        self.EI = self.Ec_pa * self.Ie_m3        # N·m²/m
        # 캔틸레버 균등분포하중 자유단: δ = wL⁴/(8EI), w=p(Pa)·1m
        self.k_area = 8.0 * self.EI / L ** 4             # Pa/m

        # 질량(탄성 KLM 적용)
        self.m_area = self.klm_elastic * self.rho_concrete * t   # kg/m²

        # 극한 저항압력: 휨(ACI) vs 전단(ACI) 중 작은 값
        if self.rho_pct > 0:
            rho = self.rho_pct / 100.0
            Mn = rho * self.fy_mpa * 1e6 * d ** 2 * (1.0 - 0.59 * rho * self.fy_mpa / fc)  # N·m/m
        else:
            fr = 0.63 * math.sqrt(fc) * 1e6      # 파괴계수 Pa
            Mn = fr * (t ** 2 / 6.0)             # 무근 휨: fr·S
        # 캔틸레버 고정단 모멘트 M = wL²/2
        p_flex = 2.0 * Mn / L ** 2               # w_u = 2Mn/L² [Pa]

        Vc = 0.17 * math.sqrt(fc) * 1e6 * d      # N/m (ACI 전단, 단위폭)
        p_shear = Vc / L                         # 고정단 전단력 wL=Vc → Pa

        self.gov = 'shear' if p_shear < p_flex else 'flexure'
        self.Ru_pa = min(p_flex, p_shear)
        self.y_el_m = self.Ru_pa / self.k_area
        self.Tn_s = 2.0 * math.pi * math.sqrt(self.m_area / self.k_area)

    # ── 진단 출력 ──
    def summary(self):
        return {
            'thickness_m': self.thickness_m, 'height_m': self.height_m,
            'rho_pct': self.rho_pct, 'gov_mode': self.gov,
            'boundary_condition': 'fixed_base_free_top_cantilever',
            'klm': self.klm_elastic,
            'Ig_m4_per_m': self.Ig_m3,
            'Ic_m4_per_m': self.Ic_m3,
            'Ie_m4_per_m': self.Ie_m3,
            'inertia_method': 'PDC_average_(Ig+Ic)/2',
            'Ru_kpa': self.Ru_pa / 1e3, 'k_kpa_per_mm': self.k_area / 1e6,
            'y_el_mm': self.y_el_m * 1e3, 'Tn_ms': self.Tn_s * 1e3,
        }


# ─────────────────────────────────────────────────────────────
# Newmark-β (평균가속도, β=1/4 γ=1/2) 탄소성 SDOF 적분
# ─────────────────────────────────────────────────────────────
def newmark_epp(P0_pa, td_s, wall: WallSDOF, zeta=0.0,
                t_end_factor=6.0, n_steps=6000):
    """등가 삼각펄스 F(t)=P0·max(0,1−t/td) 하 EPP-SDOF 응답.

    단위면적 기준(Pa, m, kg/m²). 반환: 최대처짐·연성비·등가 회전각·등가 DLF.
    """
    m, k, Ru, y_el = wall.m_area, wall.k_area, wall.Ru_pa, wall.y_el_m
    c = 2.0 * zeta * math.sqrt(k * m)
    L = wall.height_m

    t_end = max(t_end_factor * wall.Tn_s, 1.5 * td_s)
    dt = t_end / n_steps
    # 안정·정확도 확보
    dt = min(dt, wall.Tn_s / 60.0, td_s / 40.0 if td_s > 0 else wall.Tn_s / 60.0)
    n = int(math.ceil(t_end / dt))

    beta, gamma = 0.25, 0.5
    a0 = 1.0 / (beta * dt ** 2)
    a1 = gamma / (beta * dt)
    a2 = 1.0 / (beta * dt)
    a3 = 1.0 / (2.0 * beta) - 1.0

    def force(t):
        return P0_pa * max(0.0, 1.0 - t / td_s) if td_s > 0 else 0.0

    def resistance(x_new, x_pl_c):
        """EPP 저항 및 접선강성(return mapping, 이동경화 없음)."""
        r_tr = k * (x_new - x_pl_c)
        if r_tr > Ru:
            return Ru, 0.0
        if r_tr < -Ru:
            return -Ru, 0.0
        return r_tr, k

    x = v = 0.0
    x_pl = 0.0                      # 확정된 누적 소성변위
    a = (force(0.0) - c * v - 0.0) / m
    x_max = 0.0
    # 캔틸레버 등가 회전각 θ=atan(ymax/L)의 붕괴 한계 변위.
    x_lim = L * math.tan(math.radians(THETA_COLLAPSE_DEG))
    v_peak = 0.0
    v_at_lim = None

    for i in range(1, n + 1):
        t = i * dt
        p = force(t)
        x_new = x                   # 초기 추정
        for _ in range(40):
            a_new = a0 * (x_new - x) - a2 * v - a3 * a
            v_new = v + dt * ((1.0 - gamma) * a + gamma * a_new)
            r_new, kt = resistance(x_new, x_pl)
            G = m * a_new + c * v_new + r_new - p
            keff = kt + a0 * m + a1 * c
            dx = G / keff
            x_new -= dx
            if abs(dx) < 1e-13:
                break
        # 수렴 후 상태 확정
        a_new = a0 * (x_new - x) - a2 * v - a3 * a
        v_new = v + dt * ((1.0 - gamma) * a + gamma * a_new)
        r_tr = k * (x_new - x_pl)
        if r_tr > Ru:
            x_pl = x_new - Ru / k
        elif r_tr < -Ru:
            x_pl = x_new + Ru / k
        x, v, a = x_new, v_new, a_new
        if abs(x) > abs(x_max):
            x_max = abs(x)
        # 붕괴 한계 도달 시점의 속도 (파편 초기속도 하한 추정용)
        if v_at_lim is None and abs(x) >= x_lim > 0.0:
            v_at_lim = abs(v)
        if abs(v) > v_peak:
            v_peak = abs(v)

    x_max = abs(x_max)
    mu = x_max / y_el if y_el > 0 else float('inf')
    theta_deg = math.degrees(math.atan(x_max / L))         # 캔틸레버 등가 회전각
    dlf = x_max / (P0_pa / k)                               # 등가 동적하중계수
    return {
        'v_peak_ms': v_peak,
        'v_at_collapse_ms': v_at_lim,
        'x_max_mm': x_max * 1e3, 'ductility': mu,
        'theta_deg': theta_deg, 'DLF': dlf,
        'td_ms': td_s * 1e3, 'td_over_Tn': td_s / wall.Tn_s,
    }


# ─────────────────────────────────────────────────────────────
# 손상·붕괴 판정 (UFC 3-340-02 / ASCE 59-11 RC 일방향 휨 응답한계)
# ─────────────────────────────────────────────────────────────
def classify_damage(res, wall: WallSDOF,
                    theta_partial=2.0, theta_collapse=5.0):
    """연성비 μ와 캔틸레버 등가 회전각 θ에 따른 네 단계 판정.

    휨지배 단면은 μ≤1을 무손상, μ>1이면서 θ<2°를 균열,
    2°≤θ<5°를 부분파괴, θ≥5°를 붕괴기준 초과로 판정한다.
    전단지배 단면은 연성거동을 기대하지 않으므로 μ>1에서 붕괴기준
    초과로 분류한다.
    """
    mu, th = res['ductility'], res['theta_deg']
    if wall.gov == 'shear' and mu > 1.0:
        return 'collapse', '전단지배 붕괴기준 초과(μ>1)'
    if mu <= 1.0:
        return 'elastic', '탄성(무손상)'
    if th < theta_partial:
        return 'light', f'균열(θ={th:.2f}°)'
    if th < theta_collapse:
        return 'heavy', f'부분파괴(θ={th:.2f}°)'
    return 'collapse', f'붕괴기준 초과(θ={th:.2f}° ≥ {theta_collapse}°)'


# ─────────────────────────────────────────────────────────────
# 응답 절단 (right-censoring)
# ─────────────────────────────────────────────────────────────
# EPP-SDOF 는 기하학적 비선형(P-Δ)·재료 파단·부재 분리를 모사하지 않으므로
# 붕괴 한계를 넘어선 뒤에도 적분을 계속한다. 한계 초과 이후의 회전각·연성비는
# 수치 적분의 잔여값일 뿐 예측값으로서 의미가 없다. 따라서 한계 초과 표본은
# '붕괴'로만 계수하고(우측 절단), 응답 크기는 미붕괴 표본에서만 요약한다.
THETA_COLLAPSE_DEG = 5.0


def theta_report(theta_deg, theta_collapse=THETA_COLLAPSE_DEG, fmt='{:.3f}'):
    """보고용 회전각 문자열. 붕괴 한계 초과 시 절단 표기."""
    if theta_deg is None or theta_deg != theta_deg:
        return 'n/a'
    if theta_deg > theta_collapse:
        return f'>{theta_collapse:g} (붕괴)'
    return fmt.format(theta_deg)


def censored_summary(theta_deg, collapsed=None, theta_collapse=THETA_COLLAPSE_DEG,
                     quantiles=(5, 25, 50, 75, 95, 99)):
    """붕괴 한계 초과 표본을 우측 절단 처리한 회전각 요약.

    Parameters
    ----------
    theta_deg : array_like   회전각 표본 [°]
    collapsed : array_like   붕괴 판정 불리언. None 이면 theta > theta_collapse.

    Returns
    -------
    dict : p_collapse, n_collapse, n_total, n_valid,
           q (미붕괴 표본 분위수), theta_max_valid, censored_at
    """
    th = np.asarray(theta_deg, dtype=float)
    col = (th > theta_collapse) if collapsed is None else np.asarray(collapsed, dtype=bool)
    valid = th[~col]
    q = (np.percentile(valid, list(quantiles)) if valid.size
         else np.full(len(quantiles), np.nan))
    return {
        'p_collapse': float(col.mean()) if th.size else 0.0,
        'n_collapse': int(col.sum()),
        'n_total': int(th.size),
        'n_valid': int(valid.size),
        'q': q,
        'theta_max_valid': float(valid.max()) if valid.size else float('nan'),
        'censored_at': float(theta_collapse),
    }


def td_from_impulse(P0_pa, impulse_pas):
    """HyRAM+ (과압 P, 임펄스 i) → 등가 삼각펄스 지속시간 td = 2i/P."""
    if P0_pa <= 0:
        return 0.0
    return 2.0 * impulse_pas / P0_pa


def assess_wall(P0_pa, impulse_pas, wall: WallSDOF):
    """(과압, 임펄스) 한 점에 대한 전체 평가."""
    td = td_from_impulse(P0_pa, impulse_pas)
    res = newmark_epp(P0_pa, td, wall)
    stage, note = classify_damage(res, wall)
    res.update({'stage': stage, 'note': note,
                'P0_kpa': P0_pa / 1e3, 'impulse_pas': impulse_pas})
    return res


# ─────────────────────────────────────────────────────────────
# 검증층 (1) 해석 점근선  (2) P-I 선도 수렴
# ─────────────────────────────────────────────────────────────
def analytic_asymptotes(wall: WallSDOF, mu_allow):
    """EPP-SDOF P-I 선도 해석 점근선.

    임펄스 점근선(에너지평형): i_a = sqrt(2·m·Ru·y_el·(μ−0.5))
    과압  점근선(준정적):     P_a = Ru·(1 − 1/(2μ))
    """
    m, Ru, y_el = wall.m_area, wall.Ru_pa, wall.y_el_m
    i_a = math.sqrt(2.0 * m * Ru * y_el * (mu_allow - 0.5))
    P_a = Ru * (1.0 - 1.0 / (2.0 * mu_allow))
    return {'i_asym_pas': i_a, 'P_asym_kpa': P_a / 1e3}


def elastic_dlf_spectrum(wall: WallSDOF, td_over_Tn_list):
    """탄성 삼각펄스 shock spectrum: 수치 DLF vs 이론 점근선.

    충격영역 이론값 DLF → π·(td/Tn),  준정적 → 2.0(급작스런 상승 삼각펄스).
    """
    rows = []
    for r in td_over_Tn_list:
        td = r * wall.Tn_s
        # 탄성 응답: Ru를 크게 하여 항복 방지
        big = WallSDOF(thickness_m=wall.thickness_m, height_m=wall.height_m,
                       fc_mpa=wall.fc_mpa, rho_pct=max(wall.rho_pct, 5.0),
                       fy_mpa=wall.fy_mpa)
        res = newmark_epp(1.0e3, td, big)   # 1 kPa, 탄성 유지
        dlf_num = res['DLF']
        dlf_imp = math.pi * r          # 충격 점근선
        rows.append({'td_over_Tn': r, 'DLF_num': dlf_num,
                     'DLF_impulse_asym': dlf_imp})
    return rows


def pi_collapse_boundary(wall: WallSDOF, mu_allow, theta_collapse=5.0):
    """수치적으로 붕괴 경계(θ=theta_collapse)의 (P,i) 궤적을 구해 점근선과 비교."""
    Ru = wall.Ru_pa
    boundary = []
    for P_mult in [1.05, 1.2, 1.5, 2.0, 3.0, 5.0, 10.0, 30.0]:
        P0 = P_mult * Ru
        # 해당 P0에서 붕괴(θ=theta_collapse)를 유발하는 임펄스 이분탐색
        lo, hi = 1.0, 5e4
        for _ in range(40):
            mid = 0.5 * (lo + hi)
            td = td_from_impulse(P0, mid)
            th = newmark_epp(P0, td, wall)['theta_deg']
            if th < theta_collapse:
                lo = mid
            else:
                hi = mid
        boundary.append({'P0_kpa': P0 / 1e3, 'i_collapse_pas': 0.5 * (lo + hi)})
    return boundary


# ─────────────────────────────────────────────────────────────
# 단독 실행: 자기검증 + 대표 방호벽 사양 비교
# ─────────────────────────────────────────────────────────────
if __name__ == '__main__':
    import json

    print('=' * 64)
    print(' wall_response.py 자기검증')
    print('=' * 64)

    # KGS 최소사양 방호벽 (RC 최소 t=0.20 m, h=2.0 m, ρ≈0.3%)
    kgs_min = WallSDOF(thickness_m=0.20, height_m=2.0, rho_pct=0.3)
    reinforced = WallSDOF(thickness_m=0.20, height_m=2.0, rho_pct=0.5)
    thick = WallSDOF(thickness_m=0.30, height_m=2.0, rho_pct=0.5)

    for name, w in [('KGS 최소(t0.20,ρ0.3)', kgs_min),
                    ('보강(t0.20,ρ0.5)', reinforced),
                    ('두꺼운(t0.30,ρ0.5)', thick)]:
        s = w.summary()
        print(f'\n[{name}] gov={s["gov_mode"]}  Ru={s["Ru_kpa"]:.1f} kPa  '
              f'y_el={s["y_el_mm"]:.2f} mm  Tn={s["Tn_ms"]:.1f} ms')

    # (1) 탄성 shock spectrum 점근선 수렴
    print('\n' + '-' * 64)
    print(' (검증1) 탄성 삼각펄스 DLF: 수치 vs 충격 점근선 π·(td/Tn)')
    print('-' * 64)
    for row in elastic_dlf_spectrum(kgs_min, [0.02, 0.05, 0.1, 0.3, 1.0, 3.0, 10.0]):
        print(f"  td/Tn={row['td_over_Tn']:5.2f}  "
              f"DLF_num={row['DLF_num']:.3f}  "
              f"π·td/Tn={row['DLF_impulse_asym']:.3f}")

    # (2) P-I 선도 붕괴경계 vs 해석 점근선 (μ_allow는 θ=5°에서 역산)
    print('\n' + '-' * 64)
    print(' (검증2) P-I 붕괴경계 수렴 (KGS 최소사양, θ_collapse=5°)')
    print('-' * 64)
    # 캔틸레버 θ=5° → x=L·tan5° → μ_allow
    x_col = kgs_min.height_m * math.tan(math.radians(5.0))
    mu_allow = x_col / kgs_min.y_el_m
    asy = analytic_asymptotes(kgs_min, mu_allow)
    print(f"  μ_allow(θ=5°)={mu_allow:.1f}  "
          f"P_asym={asy['P_asym_kpa']:.2f} kPa  i_asym={asy['i_asym_pas']:.1f} Pa·s")
    for b in pi_collapse_boundary(kgs_min, mu_allow):
        print(f"  P0={b['P0_kpa']:8.1f} kPa → i_collapse={b['i_collapse_pas']:7.1f} Pa·s")
    print(f"  → 큰 P0에서 i_collapse → i_asym({asy['i_asym_pas']:.1f}) 로 수렴해야 함")

    # (3) 대표 하중점 평가 예시 (P, i는 실제로는 HyRAM+ 산출값 주입)
    print('\n' + '-' * 64)
    print(' (예시) 하중점 (P0, i) → 손상단계  [실사용시 HyRAM+ 값 주입]')
    print('-' * 64)
    demo = [(40e3, 300.0), (22e3, 180.0), (10e3, 90.0), (4e3, 40.0)]
    for P0, imp in demo:
        for name, w in [('KGS최소', kgs_min), ('보강', reinforced)]:
            r = assess_wall(P0, imp, w)
            print(f"  [{name}] P0={P0/1e3:.0f}kPa i={imp:.0f}Pa·s → "
                  f"td={r['td_ms']:.1f}ms μ={r['ductility']:.1f} "
                  f"θ={r['theta_deg']:.2f}° :: {r['stage']} ({r['note']})")
