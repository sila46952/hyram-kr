"""Shared QRA input policy, not a statement of code/design compliance.

The input box accepts user strengths; automatic material derivation has a
documented C12-C120 support domain. General legacy RC APIs remain separate.
"""
import math

from .concrete_mc2010 import MIN_FCK_MPA, MAX_FCK_MPA

MAX_RESEARCH_FCK_MPA = MAX_FCK_MPA
QRA_MIN_FCK_MPA = MIN_FCK_MPA
QRA_WALL_BOUNDS = {
    'wall_x': ('방호벽 거리', 1.0, math.inf, 'm'),
    'wall_width': ('방호벽 해석폭', 1.0, math.inf, 'm'),
    'wall_height': ('방호벽 높이', 0.5, math.inf, 'm'),
    'wall_thickness': ('방호벽 두께', 0.1, math.inf, 'm'),
    'wall_concrete_fc': ('콘크리트 강도', QRA_MIN_FCK_MPA, MAX_RESEARCH_FCK_MPA, 'MPa'),
    'wall_damping_percent': ('감쇠비', 0.0, math.inf, '%'),
}

QRA_STRUCTURAL_WALL_KEYS = (
    'wall_width',
    'wall_height',
    'wall_thickness',
    'wall_concrete_fc',
    'wall_damping_percent',
)


def _finite(value, label):
    try:
        if isinstance(value, bool):
            raise ValueError()
        number = float(value)
        if not math.isfinite(number):
            raise ValueError()
        return number
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f'{label}: 유한한 숫자를 입력하세요') from None


def _validate_qra_wall_bounds(params, keys):
    for key in keys:
        label, lower, upper, unit = QRA_WALL_BOUNDS[key]
        value = _finite(params.get(key, 0.0 if key == 'wall_damping_percent' else None), label)
        if not lower <= value <= upper:
            bounds = f'{lower:g}–{upper:g}' if math.isfinite(upper) else f'{lower:g} 이상'
            suffix = ' (자동 재료모델 지원 범위; 범위 밖은 별도 모델 검증 필요)' if key == 'wall_concrete_fc' else ''
            raise ValueError(f'{label}: {bounds} {unit}로 입력하세요{suffix}')


def validate_qra_structural_wall_inputs(params):
    """Validate only values consumed by the M4--M7 wall configuration.

    ``wall_x`` belongs to the M1--M3 load-location contract and is therefore
    deliberately not required when constructing a structural configuration.
    """
    _validate_qra_wall_bounds(params, QRA_STRUCTURAL_WALL_KEYS)


def validate_qra_wall_inputs(params, *, load_controls=False):
    """Validate prepared SI values (fc in MPa, damping in percent), no clamping."""
    _validate_qra_wall_bounds(params, QRA_WALL_BOUNDS)
    if load_controls:
        ratio = _finite(params.get('wall_m2_shape_ratio'), 'M2 형상비 r')
        if ratio < 1.0000001:
            raise ValueError('M2 형상비 r: 1.0000001 이상으로 입력하세요 (r > 1 필요)')
        dt = _finite(params.get('wall_m2_time_step'), 'M2 시간이력 간격 dt')
        if dt <= 0:
            raise ValueError('M2 시간이력 간격 dt: 0보다 큰 시간(s)을 입력하세요')
        sweep = params.get('wall_distance_sweep')
        if not isinstance(sweep, (list, tuple)) or not sweep:
            raise ValueError('M1 거리 스윕: 하나 이상의 거리를 입력하세요')
        for distance in sweep:
            if _finite(distance, 'M1 거리 스윕') <= 0:
                raise ValueError('M1 거리 스윕: 모든 거리는 0보다 커야 합니다 (m)')
