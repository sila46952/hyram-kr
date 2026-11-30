"""Normal-weight, 28-day concrete for the new QRA research profile.

fib MC2010 Eqs. 5.1-1, 5.1-3a/b, 5.1-9, 5.1-21, 5.1-26;
Table 5.1-8, cross-checked against fib International StructuralCodes:
https://fib-international.github.io/structuralcodes/api/codes/mc2010/material_concrete.html
https://github.com/fib-international/structuralcodes/blob/main/structuralcodes/codes/mc2010/_concrete_material_properties.py
Accessed 2026-09-09. Linear interpolation, no strength extrapolation.
"""
from bisect import bisect_left
from dataclasses import asdict, dataclass
import math

MIN_FCK_MPA, MAX_FCK_MPA = 12.0, 120.0
VERSION = 'QRA-MC2010-SARGIN-MEAN-2026-09-09-v1'
GRADES = (12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 70, 80, 90, 100, 110, 120)
PEAK_PER_MILLE = (1.9, 2, 2.1, 2.2, 2.3, 2.3, 2.4, 2.5, 2.6, 2.6, 2.7, 2.7, 2.8, 2.9, 3, 3, 3)
LIMIT_PER_MILLE = (3.5, 3.5, 3.5, 3.5, 3.5, 3.5, 3.5, 3.5, 3.4, 3.4, 3.3, 3.2, 3.1, 3, 3, 3, 3)


def validate_strength(fck_mpa):
    value = float(fck_mpa)
    if not math.isfinite(value) or not MIN_FCK_MPA <= value <= MAX_FCK_MPA:
        raise ValueError('콘크리트 강도: 자동 재료모델은 12–120 MPa를 지원합니다. '
                         '범위 밖은 별도 재료모델 검증이 필요합니다.')
    return value


def _interpolate(value, table):
    index = bisect_left(GRADES, value)
    if index == 0 or GRADES[index] == value:
        return table[index] / 1000.0
    fraction = (value-GRADES[index-1])/(GRADES[index]-GRADES[index-1])
    return (table[index-1] + fraction*(table[index]-table[index-1]))/1000.0


@dataclass(frozen=True)
class ConcreteProperties:
    fck_mpa: float
    fcm_pa: float
    Eci_pa: float
    fctm_pa: float
    Gf_N_per_m: float
    epsilon_peak: float
    epsilon_limit: float
    model_version: str = VERSION
    compression_law: str = 'SARGIN'
    assumptions: str = ('Normal-weight concrete, 28 days, aggregate factor alpha_E=1; '
        'compression peak uses estimated mean fcm=fck+8, not measured strength; '
        'monotonic envelope, no cyclic damage; UFC fixed DIF is a separate research assumption')

    def to_dict(self):
        return asdict(self)


def properties(fck_mpa):
    fck = validate_strength(fck_mpa)
    fcm = fck + 8.0
    tensile = .30*fck**(2/3) if fck <= 50 else 2.12*math.log(1+.1*fcm)
    return ConcreteProperties(fck, fcm*1e6, 21500*(fcm/10)**(1/3)*1e6,
        tensile*1e6, 73*fcm**.18, _interpolate(fck, PEAK_PER_MILLE),
        _interpolate(fck, LIMIT_PER_MILLE))
