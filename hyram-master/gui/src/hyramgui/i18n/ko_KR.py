"""
HyRAM+ 한국어 (ko_KR) 번역 사전
Korean Localization for HyRAM+

이 파일의 번역 문자열은 GUI QML 파일에서 사용됩니다.
QML에서 사용법:
    import "../../i18n/ko_KR.js" as KR
    text: KR.t("Welcome to HyRAM+")

Copyright 2015-2025 National Technology & Engineering Solutions of Sandia, LLC (NTESS).
"""

# ============================================================
# 앱 전체 공통
# ============================================================
APP = {
    "HyRAM+": "HyRAM+",
    "Hydrogen Plus Other Alternative Fuels Risk Assessment Models (HyRAM+)":
        "수소 및 대체연료 위험성 평가 모델 (HyRAM+)",
    "Welcome to HyRAM+": "HyRAM+에 오신 것을 환영합니다",
    "About HyRAM+": "HyRAM+ 정보",
    "Closing HyRAM+": "HyRAM+ 종료 중",
    "Please wait while HyRAM+ shuts down...": "HyRAM+를 종료하는 중입니다...",
    "Active fuel: ": "현재 연료: ",
    "Submit an analysis": "분석을 제출하세요",
}

# ============================================================
# 메뉴
# ============================================================
MENU = {
    "File": "파일",
    "New...": "새로 만들기...",
    "Open...": "열기...",
    "Save": "저장",
    "Save As...": "다른 이름으로 저장...",
    "Open Settings": "설정 열기",
    "Open Data Directory": "데이터 폴더 열기",
    "Quit": "종료",
    "Help": "도움말",
    "Dev": "개발자",
    "Print state": "상태 출력",
    "Print history": "이력 출력",
    "HyRAM+ files (*.hrm)": "HyRAM+ 파일 (*.hrm)",
    "JSON files (*.JSON *.json)": "JSON 파일 (*.JSON *.json)",
}

# ============================================================
# 툴바 / 사이드 메뉴
# ============================================================
TOOLBAR = {
    "View HyRAM+ settings": "HyRAM+ 설정 보기",
    "Save changes": "변경 사항 저장",
    "Undo last change": "마지막 변경 취소",
    "Revert last undo": "취소 되돌리기",
    "Shared State": "공통 상태",
    "QRA": "정량적 위험성 평가",
    "System Description": "시스템 설명",
    "Jet Plume": "제트 플룸",
    "Accumulation": "실내 축적",
    "Jet Flame": "제트 화염",
    "Unconfined Overpressure": "비구속 과압",
    "Tank Blowdown": "탱크 블로우다운",
}

# ============================================================
# 공통 상태 (StateForm) - 연료 및 시스템 설정
# ============================================================
STATE_FORM = {
    "Fuel Specification": "연료 사양",
    "Specify single fuel or fuel blend by adjusting concentrations":
        "단일 연료 또는 농도를 조정하여 혼합 연료를 지정하세요",
    "Select a preset fuel mixture": "미리 설정된 연료 혼합물 선택",
    "Concentration Total": "농도 합계",
    "Note: blends capabilities have not been validated due to limited availability of blends data.\n"
    "Analysis of blends may fail to solve or require additional time (>10 min).":
        "주의: 혼합 연료 기능은 데이터 부족으로 검증되지 않았습니다.\n"
        "혼합 연료 분석은 실패하거나 추가 시간(10분 초과)이 필요할 수 있습니다.",
    "Common Inputs": "공통 입력값",
    "Phase of release fluid": "방출 유체의 상태",
    "Click to view descriptions of fluid phases": "유체 상태 설명 보기",
    "Fluid Phases": "유체 상태",
    "Model for calculating diameter, velocity, and thermodynamic state after complex shock structure of an under-expanded jet":
        "과팽창 제트의 복잡한 충격파 구조 이후의 직경, 속도, 열역학적 상태를 계산하는 모델",
    "Click to view descriptions of notional nozzle models": "가상 노즐 모델 설명 보기",
    "Notional nozzle models": "가상 노즐 모델",
    "Release temperature of fluid": "방출 유체 온도",
    "Release pressure": "방출 압력",
    "Ambient temperature": "주변 온도",
    "Ambient pressure": "대기압",
    "Angle between centerline of jet near leak and the x-axis (horizontal).\nCenterline of jet is always on x-y plane.":
        "누출 지점 근처 제트 중심선과 수평(x축) 사이의 각도.\n제트 중심선은 항상 x-y 평면 위에 있습니다.",
    "Discharge coefficient": "방출 계수",
    "Relative humidity": "상대 습도",
    "Describe fuel and system state, then select an analysis form using the side-menu.":
        "연료 및 시스템 상태를 설명하고, 사이드 메뉴에서 분석 양식을 선택하세요.",
}

# ============================================================
# QRA 분석 폼 (QraForm)
# ============================================================
QRA_FORM = {
    "Quantitative Risk Assessment": "정량적 위험성 평가 (QRA)",
    "System Description": "시스템 설명",
    "Pipe inner diameter": "배관 내경",
    "Pipe outer diameter": "배관 외경",
    "Pipe wall thickness": "배관 벽 두께",
    "Pipe length": "배관 길이",
    "Leak frequencies": "누출 빈도",
    "Component": "부품",
    "Compressor": "압축기",
    "Vessel": "저장용기",
    "Filter": "필터",
    "Hose": "호스",
    "Joint": "조인트",
    "Pipe": "배관",
    "Valve": "밸브",
    "Instrument": "계측기기",
    "Exchanger": "열교환기",
    "Flange": "플랜지",
    "Occupant groups": "재실자 그룹",
    "Add occupant group": "재실자 그룹 추가",
    "Remove": "삭제",
    "Description": "설명",
    "Number of occupants": "재실자 수",
    "Hours per year": "연간 노출 시간 (시간/년)",
    "X location (m)": "X 위치 (m)",
    "Y location (m)": "Y 위치 (m)",
    "Z location (m)": "Z 위치 (m)",
    "Ignition probabilities": "점화 확률",
    "Mass flow rate threshold": "질량 유량 임계값",
    "Immediate ignition probability": "즉시 점화 확률",
    "Delayed ignition probability": "지연 점화 확률",
    "Add ignition threshold": "점화 임계값 추가",
    "Consequence models": "결과 모델",
    "Thermal probit model": "열복사 프로빗 모델",
    "Overpressure probit model": "과압 프로빗 모델",
    "Exposure time": "노출 시간",
    "Overpressure method": "과압 계산 방법",
    "TNT equivalence factor": "TNT 등가 인수",
    "BST flame speed": "BST 화염 속도",
    "Detection credit": "감지 신뢰도",
    "Mass flow rate overrides": "질량 유량 재정의",
    "Number of vehicles": "차량 수",
    "Daily fuelings per vehicle": "차량당 일일 충전 횟수",
    "Vehicle days per year": "연간 운영 일수",
    "Submit QRA": "QRA 분석 실행",
    "Random seed": "무작위 시드",
}

# ============================================================
# QRA 결과 페이지
# ============================================================
QRA_RESULTS = {
    "QRA Results": "QRA 분석 결과",
    "Risk Metrics": "위험성 지표",
    "Potential Loss of Life (PLL)": "잠재적 생명 손실 (PLL)",
    "Fatal Accident Rate (FAR)": "치명적 사고율 (FAR)",
    "Average Individual Risk (AIR)": "평균 개인 위험도 (AIR)",
    "Scenario Breakdown": "시나리오 분석",
    "Leak size": "누출 크기",
    "Scenario": "시나리오",
    "Frequency": "발생 빈도",
    "Probability": "확률",
    "Expected fatalities": "예상 사망자",
    "PLL contribution": "PLL 기여도",
    "Jet fire": "제트 화재",
    "Explosion": "폭발",
    "No ignition": "점화 없음",
    "Immediate ignition": "즉시 점화",
    "Delayed ignition": "지연 점화",
    "Risk plots": "위험성 플롯",
    "fatalities/year": "사망/년",
    "fatalities/10^8 person-hours": "사망/10^8 인시간",
    "per year": "연간",
    "Export results": "결과 내보내기",
    "Analysis parameters": "분석 파라미터",
}

# ============================================================
# 물리 분석 공통
# ============================================================
PHYSICS = {
    "Jet Plume Analysis": "제트 플룸 분석",
    "Accumulation Analysis": "실내 축적 분석",
    "Jet Flame Analysis": "제트 화염 분석",
    "Unconfined Overpressure Analysis": "비구속 과압 분석",
    "Tank Blowdown (ETK)": "탱크 블로우다운 (ETK)",
    "Submit": "분석 실행",
    "Results": "결과",
    "Plots": "플롯",
    "Mass flow rate": "질량 유량",
    "Visible flame length": "가시 화염 길이",
    "Radiant fraction": "복사 비율",
    "Srad": "복사열",
    "Mole fraction contours": "몰 분율 등고선",
    "Plot title": "플롯 제목",
    "X minimum": "X 최솟값",
    "X maximum": "X 최댓값",
    "Y minimum": "Y 최솟값",
    "Y maximum": "Y 최댓값",
    "Leak diameter": "누출 구멍 직경",
    "Release angle": "방출 각도",
    "Fluid mass flow rate (unchoked)": "유체 질량 유량 (비질식 흐름)",
    "Automatically set plot limits": "플롯 범위 자동 설정",

    # 실내 축적
    "Enclosure height": "공간 높이",
    "Enclosure width": "공간 너비",
    "Enclosure depth": "공간 깊이",
    "Release height": "방출 높이",
    "Ceiling vent area": "천장 환기구 면적",
    "Floor vent area": "바닥 환기구 면적",
    "Simulation time": "시뮬레이션 시간",
    "Max flammable mass": "최대 가연성 질량",
    "Max overpressure": "최대 과압",

    # 과압
    "Overpressure method": "과압 계산 방법",
    "BST": "BST 방법",
    "TNT": "TNT 방법",
    "Bauwens": "Bauwens 방법",
}

# ============================================================
# 단위 표시
# ============================================================
UNITS = {
    "K": "K (켈빈)",
    "°C": "°C (섭씨)",
    "MPa": "MPa (메가파스칼)",
    "Pa": "Pa (파스칼)",
    "bar": "bar",
    "kg/s": "kg/s",
    "m": "m (미터)",
    "mm": "mm (밀리미터)",
    "m²": "m²",
    "m³": "m³",
    "s": "s (초)",
    "hr": "시간",
    "kW/m²": "kW/m²",
    "kPa": "kPa",
    "%": "%",
    "deg": "도 (°)",
}

# ============================================================
# 오류/경고 메시지
# ============================================================
MESSAGES = {
    "Analysis complete": "분석 완료",
    "Analysis failed": "분석 실패",
    "Analysis cancelled": "분석 취소됨",
    "Analysis in progress...": "분석 진행 중...",
    "Invalid input": "잘못된 입력값",
    "Value must be greater than 0": "값은 0보다 커야 합니다",
    "Value must be between 0 and 1": "값은 0과 1 사이여야 합니다",
    "Total concentration must equal 100%": "농도 합계는 100%이어야 합니다",
    "No occupant groups defined": "재실자 그룹이 정의되지 않았습니다",
    "Please define at least one location": "위치를 하나 이상 정의하세요",
    "Saving...": "저장 중...",
    "Saved": "저장됨",
    "Loading...": "불러오는 중...",
    "Error": "오류",
    "Warning": "경고",
    "Information": "정보",
    "OK": "확인",
    "Cancel": "취소",
    "Close": "닫기",
    "in-progress": "진행 중",
}

# ============================================================
# 연료 이름
# ============================================================
FUELS = {
    "Hydrogen": "수소",
    "Methane": "메탄",
    "Propane": "프로판",
    "Nitrogen": "질소",
    "Carbon dioxide": "이산화탄소",
    "Ethane": "에탄",
    "N-Butane": "노말뷰탄",
    "Isobutane": "아이소뷰탄",
    "N-Pentane": "노말펜탄",
    "Isopentane": "아이소펜탄",
    "N-Hexane": "노말헥산",
    "Blend": "혼합 연료",
    "Blend (manual)": "혼합 연료 (수동)",
    "Hydrogen (gas)": "수소 (기체)",
    "Hydrogen (liquid)": "수소 (액체)",
    "Methane (gas)": "메탄 (기체)",
}

# ============================================================
# 유체 상태
# ============================================================
PHASES = {
    "Gas": "기체",
    "Liquid": "액체",
    "Saturated vapor": "포화 증기",
    "Saturated liquid": "포화 액체",
    "Fluid": "유체 (기본)",
    "None": "없음",
}

# ============================================================
# 노즐 모델
# ============================================================
NOZZLE_MODELS = {
    "Yuceil/Otugen (yuce)": "유세일/오투겐 (yuce)",
    "Birch (birc)": "버치 (birc)",
    "Birch 2 (bir2)": "버치2 (bir2)",
    "Ewan/Moodie (ewan)": "이완/무디 (ewan)",
    "Mach 2 (mach)": "마하2 (mach)",
}

# ============================================================
# 프로빗 모델
# ============================================================
PROBIT_MODELS = {
    "Eisenberg": "아이젠버그",
    "Tsao/Perry": "차오/페리",
    "TNO": "TNO",
    "Lees": "리스",
    "Head impact": "두부 충격",
    "Lung hemorrhage": "폐출혈",
    "Whole body impact": "전신 충격",
}

# ============================================================
# 설정 페이지
# ============================================================
SETTINGS = {
    "Settings": "설정",
    "Session directory": "세션 저장 경로",
    "Browse...": "찾아보기...",
    "Reset to defaults": "기본값으로 초기화",
    "Apply": "적용",
    "Language": "언어",
    "Korean (한국어)": "한국어",
    "English": "영어",
    "Theme": "테마",
    "Light": "밝은 테마",
    "Dark": "어두운 테마",
}


def t(key, fallback=None):
    """
    주어진 키에 해당하는 한국어 번역 문자열을 반환합니다.
    번역이 없으면 키 자체 또는 fallback을 반환합니다.

    Parameters
    ----------
    key : str
        번역할 원본 영어 문자열
    fallback : str or None
        번역이 없을 경우 반환할 문자열. None이면 key 반환.

    Returns
    -------
    str
        한국어 번역 문자열
    """
    all_dicts = [APP, MENU, TOOLBAR, STATE_FORM, QRA_FORM, QRA_RESULTS,
                 PHYSICS, UNITS, MESSAGES, FUELS, PHASES, NOZZLE_MODELS,
                 PROBIT_MODELS, SETTINGS]
    for d in all_dicts:
        if key in d:
            return d[key]
    return fallback if fallback is not None else key
