# M1–M7 역할 및 결과 계약

폭발하중 → 벽면 압력 → 단면 저항 → 동적 변형 → 손상 평가.

| 단계 | 입력 → 출력 / 역할 |
|---|---|
| 외부 HyRAM+ BST | 물리적 폭발모델 계산. M1에서 BST 물리식을 재구현하지 않음 |
| M1 | 선택 거리의 최대 입사과압 P와 양의 임펄스 I+ 검증·정리 → M2; 거리·질량·적용성 audit |
| M2 | P, I+, 형상비 r, 수치 dt → Duvall 입사압 p_i(t); peak/impulse/tail 검증 |
| M3 | 전체 p_i(t)에 POINTWISE 정면반사 → p_wall(t); 외력 합력 V_base 및 기저 모멘트 |
| M4 | fiber 변형률·재료 설정 → 응력·균열·파단 상태 및 동적 강도 audit |
| M5 | M4를 각 fiber에서 호출, N=N_target을 root solve → 독립 양/음 M–κ 및 각 방향 Mcr/My/Mu |
| M5→M6 | κ=uφ'', R(u)=∫M(κ)φ''dz. Fiber 응력을 SDOF 저항력으로 직접 합산하지 않음 |
| M6 | M3 하중 적분 F_e와 M5 저항, 질량·감쇠 → Newmark 평균가속도 응답; 자유응답 포함 |
| M7 | M6 재료 이력·회전각 → 구성요소 한계상태 및 조건부 PDC 2025 회전각 구간 |

M5가 M4를 호출하는 구조이며, 독립적인 M4 시간이력을 먼저 생성하는 구조는 아니다.
철근 항복에 필요한 강도/변형률은 M4 응답에서 얻고, M5는 인장측 항복 event를
판정하여 fiber state에 저장한다. M7의 응답 이력 항복 판정은 인장·압축 절대값이다.

## 변경하지 않는 물리/수치 계약

- M2: p_i=Pξ(exp(-αt)-exp(-βt)); 국부 펄스 t=0. peak time은 도달시간이 아니다.
- M2 peak error ≤0.005, impulse error ≤0.01, tail ratio ≤1e-4.
- M3: p_wall=2p_i(7p0+4p_i)/(7p0+p_i). 반사 임펄스는 입사 임펄스와 같도록 보정하지 않는다.
- M5: ε_i=ε0+κy_i, N=Σσ_iA_i, M=Σσ_iA_iy_i. φ(H)=1.
- M6: m_e u¨+c_e u˙+R(u)=F_e; β=1/4, γ=1/2. F_e≠M3 V_base이며 내부 전단력도 아니다.
- 연구 baseline: STRAIN_RATE_INDEPENDENT, DIF=1, ζ=0. 이력/잔류변형 모델이나 임의 감쇠를 추가하지 않는다.
- 하중 수치 cutoff 이후 p=0 자유응답을 계속 계산한다. 최대값은 전체 저장 구간에서 찾고, dt/tail 수렴을 별도 검사한다.
- M7: response/chord rotation=atan(u/H). 하부 고정점의 support rotation과 다르다.
- conventional solid RC wall의 조건부 PDC 2025 구간은 회전각을 사용한다. μ는 diagnostic이며 지배기준이 아니다.

## 명확한 결과 표기

`directional_critical_summary.positive/negative`는 각 branch의 부호 있는
Mcr/My와 설정된 재료 한계 지점을 보존한다. M_u와 κ_u는 양·음
모든 방향에서 물리 한계가 도달하여 `ultimate_status=ESTABLISHED`일 때만
제공한다. 설정된 전체 곡률 sweep 범위의 최댓값은 `M_peak_scan_Nm`과
`kappa_peak_scan_1_per_m`에 진단값으로만 보고하며 M_u로 해석하지 않는다.
M6의 기존 보간 domain을 임의로 바꾸지 않기 위해 M–κ sweep은 그대로
전달하되, 물리 한계점은 별도 metadata와 M7 이용률로 추적한다. 물리 한계
이후의 계산값은 수요 진단일 뿐 파괴 후 거동이나 붕괴 예측이 아니다. 기존
결과 객체는 result contract version이 없으므로 기본 M6 경로에서
fail-closed로 거부된다.

M6 `response_extrema()`와 dictionary 출력은 signed max/min, absolute maximum,
각 발생시간, signed/absolute chord rotation을 제공한다. 동일 최대값이 여러
번이면 첫 발생시간을 저장한다. 보고 시 실제 계산종료시간을 함께 기록한다.

개별 그래프와 result_dashboard.png는 실제 계산 객체만 읽는다. 별도
`result_M6_resistance_backbone.png`는 M5 M–κ를 적분한 정적 연결함수이고,
`result_M6_response_path.png`는 시간순 (u(t),R(t)) 경로이며 이력손상 루프가 아니다.
M1/M2 그림은 동일 실제 load_result가 제공된 경우만 출력한다.

계산 연결/수치 검증과 실험 검증은 별개다. 조건부 PDC 회전각 구간은 모든
재료·전단 파괴를 통합한 시공벽 성능 인증이 아니며, 미제공 설정을 추정하지 않는다.
