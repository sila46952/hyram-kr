"""
KGS 기준 위험 구역 시각화  v3.0  —  공학 보고서 스타일
밝은 배경 · 표준 공학 색상 · ISO 안전 팔레트 · GIS+HyRAM 혼합 스타일
"""
import os, math, logging, re
import textwrap
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.gridspec as gridspec
import matplotlib.transforms
import matplotlib.patheffects as pe
from matplotlib.patches import (Circle, Rectangle, Ellipse,
                                 FancyBboxPatch, Arc, Wedge)
from matplotlib.lines import Line2D
from scipy.interpolate import interp1d

from hyram.qra.defaults.kr_defaults import KR_SAFETY_CRITERIA, KR_SAFETY_DISTANCES
from hyram.qra.kgs_compliance import evaluate_kgs_compliance

log = logging.getLogger(__name__)


def _required_input(params, key, context):
    """숨은 대체값을 사용하지 않고 해석 입력값을 읽는다."""
    if params is None or params.get(key) is None:
        raise ValueError(f'{context}: {key} 입력값이 필요합니다.')
    return float(params[key])


def _optional_float(params, key):
    """빈 입력을 KGS 판정의 N/A로 유지하면서 수치만 변환한다."""
    if params is None:
        return None
    value = params.get(key)
    if value in (None, ''):
        return None
    return float(value)


def build_kgs_site_input(rel_params, wall_params=None):
    """GUI 입력을 ``evaluate_kgs_compliance``의 추적 가능한 입력으로 변환한다."""
    rel_params = rel_params or {}
    wall_params = wall_params or {}
    code = str(rel_params.get('kgs_code', 'fp216')).upper()
    installed = bool(rel_params.get('kgs_wall_installed', False))
    distances = {
        'protected_facility_class1': _optional_float(rel_params, 'kgs_dist_protected_class1'),
        'protected_facility_class2': _optional_float(rel_params, 'kgs_dist_protected_class2'),
        'occupied_building': _optional_float(rel_params, 'kgs_dist_occupied_building'),
        'high_voltage': _optional_float(rel_params, 'kgs_dist_high_voltage'),
        'low_voltage': _optional_float(rel_params, 'kgs_dist_low_voltage'),
        'fire_source_detour': _optional_float(rel_params, 'kgs_dist_fire_source_detour'),
        'flammable_storage': _optional_float(rel_params, 'kgs_dist_flammable_storage'),
        'other_flammable_gas_equipment': _optional_float(rel_params, 'kgs_dist_other_flammable_gas'),
        'oxygen_equipment': _optional_float(rel_params, 'kgs_dist_oxygen_equipment'),
        'business_boundary': _optional_float(rel_params, 'kgs_dist_business_boundary'),
        'dispenser_to_road_boundary': _optional_float(rel_params, 'kgs_dist_dispenser_road'),
        'railway': _optional_float(rel_params, 'kgs_dist_railway'),
        'storage_to_dispenser': _optional_float(rel_params, 'kgs_dist_storage_dispenser'),
    }

    occupied = distances['occupied_building']
    boundary = distances['business_boundary']
    road = distances['dispenser_to_road_boundary']
    storage_dispenser = distances['storage_to_dispenser']
    wall_required = any([
        occupied is not None and occupied < 30.0,
        boundary is not None and boundary < 10.0,
        road is not None and road < 5.0,
        code == 'FP217' and storage_dispenser is not None and storage_dispenser < 8.0,
    ])

    wall = {
        'required': wall_required,
        'installed': installed,
        'type': 'reinforced_concrete',
        'height': _optional_float(wall_params, 'height'),
        'thickness': _optional_float(wall_params, 'thickness'),
        'equipment_distance_m': _optional_float(rel_params, 'kgs_wall_equipment_distance'),
        'sightline_blocked': bool(rel_params.get('kgs_wall_sightline_blocked', False)),
        'road_boundary_exception': bool(rel_params.get('kgs_wall_road_exception', False)),
        'rebar_diameter_mm': _optional_float(rel_params, 'kgs_rebar_diameter_mm'),
        'horizontal_rebar_spacing': _optional_float(rel_params, 'kgs_rebar_spacing_h'),
        'vertical_rebar_spacing': _optional_float(rel_params, 'kgs_rebar_spacing_v'),
        'foundation_height': _optional_float(rel_params, 'kgs_foundation_height'),
        'backfill_depth': _optional_float(rel_params, 'kgs_backfill_depth'),
        'foundation_thickness': _optional_float(rel_params, 'kgs_foundation_thickness'),
        'slope_angle_deg': 90.0,
        'covers_equipment_top': False,
    }
    return {
        'kgs_code': code,
        'capacity_nm3': _optional_float(rel_params, 'kgs_capacity_nm3'),
        'processing_capacity_nm3': _optional_float(rel_params, 'kgs_capacity_nm3'),
        'distances': distances,
        'wall': wall,
    }


def _format_kgs_value(value):
    if value is None:
        return '—'
    if isinstance(value, bool):
        return '예' if value else '아니오'
    if isinstance(value, float):
        return f'{value:.4g}'
    if isinstance(value, dict):
        parts = [f'{key}={_format_kgs_value(val)}' for key, val in value.items()]
        return ', '.join(parts)
    if isinstance(value, (list, tuple)):
        return ', '.join(_format_kgs_value(val) for val in value)
    return str(value)


_PUBLICATION_EQUIPMENT_ORDER = (
    ('compressor', 'Compressor'),
    ('storage', 'Storage tank'),
    ('dispenser', 'Dispenser'),
    ('vehicle', 'Vehicle'),
)


def _set_publication_rc():
    """Apply the common journal-figure style without touching result data."""
    matplotlib.rcParams.update({
        'font.family': ['Times New Roman', 'Malgun Gothic', 'DejaVu Serif'],
        'mathtext.fontset': 'stix',
        'axes.unicode_minus': False,
        'figure.dpi': 150,
        'savefig.dpi': 600,
        'font.size': 9,
        'axes.facecolor': 'white',
        'figure.facecolor': 'white',
        'axes.edgecolor': 'black',
        'axes.linewidth': 0.8,
        'axes.grid': False,
        'xtick.color': 'black',
        'ytick.color': 'black',
        'text.color': 'black',
        'pdf.fonttype': 42,
        'ps.fonttype': 42,
        'svg.fonttype': 'none',
    })


def apply_publication_style(ax):
    """Use a white field, black four-sided frame, and no decorative grid."""
    ax.set_facecolor('white')
    ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(True)
        spine.set_color('black')
        spine.set_linewidth(0.8)
    ax.tick_params(axis='both', colors='black', direction='out', width=0.8,
                   length=3.5, labelsize=8)
    ax.xaxis.label.set_color('black')
    ax.yaxis.label.set_color('black')
    ax.title.set_color('black')
    return ax


def format_scientific_axis(ax, axis='y', logarithmic=False):
    """Format a numeric axis in standard scientific notation."""
    target = ax.yaxis if axis == 'y' else ax.xaxis
    if logarithmic:
        target.set_major_formatter(matplotlib.ticker.LogFormatterMathtext())
    else:
        formatter = matplotlib.ticker.ScalarFormatter(useMathText=True)
        formatter.set_scientific(True)
        formatter.set_powerlimits((-3, 3))
        target.set_major_formatter(formatter)
    return ax


def format_percentage_axis(ax):
    """Apply a percentage scale while preserving the original percentage data."""
    ax.set_xlim(0.0, 105.0)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(20.0))
    return ax


def style_publication_table(table, result_col=None, statuses=None):
    """Style a Matplotlib table so statuses remain legible in grayscale."""
    table.auto_set_font_size(False)
    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor('black')
        cell.set_linewidth(0.55)
        cell.PAD = 0.025
        if row == 0:
            cell.set_facecolor('#D9D9D9')
            cell.get_text().set_weight('bold')
            cell.get_text().set_color('black')
            cell.get_text().set_ha('center')
        else:
            cell.set_facecolor('#F5F5F5' if row % 2 == 0 else 'white')
            cell.get_text().set_color('black')
            if result_col is not None and col == result_col and statuses:
                status = str(statuses[row - 1]).upper()
                cell.get_text().set_weight('bold')
                if status == 'FAIL':
                    cell.set_facecolor('#BFBFBF')
                elif status in ('N/A', 'NA'):
                    cell.set_facecolor('#E6E6E6')
                    cell.get_text().set_style('italic')
    return table


def _publication_vector_formats():
    """Return opt-in vector formats; PNG remains the only default output."""
    raw = str(os.environ.get('HYRAM_KR_VECTOR_OUTPUT', '')).strip().lower()
    if raw in ('1', 'true', 'yes', 'both', 'all'):
        return ('svg', 'pdf')
    requested = tuple(item.strip() for item in raw.replace(';', ',').split(','))
    return tuple(item for item in requested if item in ('svg', 'pdf'))


def save_publication_figure(fig, output_dir, filename):
    """Save the required 600-dpi PNG and optional same-basename vector files."""
    os.makedirs(output_dir, exist_ok=True)
    out = os.path.join(output_dir, filename)
    fig.savefig(out, dpi=600, bbox_inches='tight', pad_inches=0.04,
                facecolor='white', edgecolor='none')
    stem, _ = os.path.splitext(out)
    for extension in _publication_vector_formats():
        fig.savefig(f'{stem}.{extension}', format=extension,
                    bbox_inches='tight', pad_inches=0.04,
                    facecolor='white', edgecolor='none')
    plt.close(fig)
    return out


def _ordered_equipment(equipment):
    """Return existing equipment in the fixed publication order."""
    by_key = {item.get('key'): item for item in equipment}
    return [by_key[key] for key, _ in _PUBLICATION_EQUIPMENT_ORDER if key in by_key]


def _equipment_display_name(key):
    return dict(_PUBLICATION_EQUIPMENT_ORDER).get(key, str(key))


def _extract_kgs_clause(rule):
    source = str(rule.get('source') or '')
    match = re.search(r'clause\s+(.+)$', source, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    if ',' in source:
        return source.split(',')[-1].strip()
    return str(rule.get('rule_id', ''))


def _kgs_rule_unit(rule):
    title = str(rule.get('title', '')).lower()
    if 'angle' in title:
        return '°'
    if 'rebar diameter' in title:
        return 'mm'
    if 'capacity' in title:
        return 'Nm³'
    if any(token in title for token in (
            'distance', 'height', 'thickness', 'spacing', 'backfill')):
        return 'm'
    return ''


def _format_kgs_rule_value(value, rule):
    """Add an unambiguous display unit without altering the rule value."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        unit = _kgs_rule_unit(rule)
        formatted = _format_kgs_value(value)
        return f'{formatted} {unit}'.rstrip()
    return _format_kgs_value(value)


def _format_scientific_value(value, precision=2):
    value = float(value)
    if value == 0.0:
        return '0'
    exponent = int(math.floor(math.log10(abs(value))))
    mantissa = value / (10.0 ** exponent)
    return rf'${mantissa:.{precision}f}\times10^{{{exponent}}}$'


def generate_kgs_compliance_report(compliance, output_dir):
    """Save the existing KGS rule results as a publication-ready table."""
    _set_publication_rc()
    rules = compliance.get('rules', [])
    summary = compliance.get('summary', {})
    status = summary.get('overall_status', 'INCOMPLETE')
    code = str(compliance.get('kgs_code', ''))

    rows = []
    for rule in rules:
        title = '\n'.join(textwrap.wrap(str(rule.get('title', '')), width=43))
        input_value = '\n'.join(textwrap.wrap(
            _format_kgs_rule_value(rule.get('input_value'), rule), width=25))
        required = '\n'.join(textwrap.wrap(
            _format_kgs_rule_value(rule.get('required_value'), rule), width=25))
        rows.append([
            code, '\n'.join(textwrap.wrap(_extract_kgs_clause(rule), width=18)),
            title, input_value, required,
            str(rule.get('status', 'N/A')).upper(),
        ])

    height = max(6.0, 1.65 + len(rows) * 0.48)
    fig, ax = plt.subplots(figsize=(11.7, height))
    ax.axis('off')
    ax.text(
        0.0, 0.995,
        f'KGS {code}  |  Overall: {status}  |  '
        f'PASS {summary.get("pass_count", 0)}  |  '
        f'FAIL {summary.get("fail_count", 0)}  |  '
        f'N/A {summary.get("not_applicable_count", 0)}',
        transform=ax.transAxes, color='black', fontsize=9.2,
        fontweight='bold', va='top')
    table = ax.table(
        cellText=rows,
        colLabels=['Code', 'Clause', 'Requirement', 'Input value',
                   'Required value', 'Result'],
        colWidths=[0.07, 0.11, 0.31, 0.21, 0.21, 0.09],
        cellLoc='left', colLoc='center', loc='upper center',
        bbox=[0.0, 0.045, 1.0, 0.90])
    table.set_fontsize(7.5)
    statuses = [row[-1] for row in rows]
    style_publication_table(table, result_col=5, statuses=statuses)
    for row in range(1, len(rows) + 1):
        table[(row, 0)].get_text().set_ha('center')
        table[(row, 1)].get_text().set_ha('center')
        table[(row, 5)].get_text().set_ha('center')
    ax.text(0.0, 0.008,
            'N/A: exposure target is absent or a required judgement input was not provided.',
            transform=ax.transAxes, fontsize=7.6, color='black', va='bottom')
    return save_publication_figure(
        fig, output_dir, 'kr_kgs_compliance.png')

matplotlib.rcParams.update({
    'font.family':        ['Malgun Gothic', 'DejaVu Sans'],
    'axes.unicode_minus': False,
    'figure.dpi':         200,
    'font.size':          10,
    'axes.facecolor':     '#F7F9FC',
    'axes.edgecolor':     '#90A4AE',
    'axes.linewidth':     1.0,
    'axes.grid':          True,
    'grid.color':         '#CFD8DC',
    'grid.linewidth':     0.5,
    'grid.alpha':         0.7,
    'figure.facecolor':   '#ECEFF1',
    'xtick.color':        '#546E7A',
    'ytick.color':        '#546E7A',
    'text.color':         '#212121',
})

# ── 밝은 공학 팔레트 (ISO 3864 안전색 기반) ──────────────────
C_BG      = '#ECEFF1'   # 연한 회색 배경
C_PANEL   = '#F7F9FC'   # 패널 배경
C_GRID    = '#263238'   # 격자선
C_SPINE   = '#90A4AE'   # 축 테두리
C_TEXT    = '#212121'   # 기본 텍스트 (진한 회색)
C_MUTED   = '#546E7A'   # 보조 텍스트
C_FATAL   = '#C62828'   # 사망 구역 (딥레드)
C_INJURY  = '#E65100'   # 부상 구역 (딥오렌지)
C_PAIN    = '#F9A825'   # 통증 구역 (앰버)
C_SAFE    = '#2E7D32'   # 안전 구역 (딥그린)
C_PRIMARY = '#1565C0'   # 주 강조색 (딥블루)
C_OVERP_F = '#6A1B9A'   # 과압 사망 (딥퍼플)
C_OVERP_I = '#283593'   # 과압 부상 (인디고)
C_OVERP_S = '#00695C'   # 과압 구조 (틸)
LEAK_PALETTE = ['#1565C0', '#2E7D32', '#F57F17', '#BF360C', '#B71C1C']

LEAK_FRACTIONS   = [0.0001, 0.001, 0.01, 0.1, 1.0]
LEAK_LABELS      = ['0.01%', '0.10%', '1.00%', '10.0%', '100%']
SAMPLE_DISTANCES = np.linspace(0.5, 200.0, 400)

_C = KR_SAFETY_CRITERIA
THERMAL_THRESHOLDS = {
    'fatality': _C['thermal_flux_fatality_kw_m2'] * 1e3,
    'injury':   _C['thermal_flux_injury_kw_m2']   * 1e3,
    'pain':     _C['thermal_flux_pain_kw_m2']     * 1e3,
}
OVERP_THRESHOLDS = {
    'fatality': _C['overp_fatality_kpa']   * 1e3,
    'injury':   _C['overp_injury_kpa']     * 1e3,
    'struct':   _C['overp_structural_kpa'] * 1e3,
}


# ══════════════════════════════════════════════════════════════
# 물리 계산 (변경 없음)
# ══════════════════════════════════════════════════════════════

def _find_radius(distances, flux_values, threshold):
    try:
        xs = np.asarray(distances, dtype=float)
        ys = np.asarray(flux_values, dtype=float)
        if np.all(ys < threshold):  return 0.0
        if np.all(ys >= threshold): return float(xs[-1]) * 1.5
        f = interp1d(ys[::-1], xs[::-1], kind='linear',
                     bounds_error=False, fill_value=(float(xs[-1]) * 1.5, 0.0))
        return max(float(f(threshold)), 0.0)
    except Exception:
        return 0.0


def _calc_thermal_radii_physics(rel_params, leak_idx):
    try:
        from hyram.phys import api as phys_api
        pipe_d = rel_params['pipe_d']
        orif_d = pipe_d * math.sqrt(LEAK_FRACTIONS[leak_idx])
        amb_fluid = phys_api.create_fluid(
            species=rel_params['rel_species'],
            temp=rel_params['amb_t'], pres=rel_params['amb_p'])
        rel_fluid = phys_api.create_fluid(
            species=rel_params['rel_species'],
            temp=rel_params['rel_t'], pres=rel_params['rel_p'],
            phase=rel_params.get('rel_phase', None))
        coords = [(float(x), 0.0, 1.0) for x in SAMPLE_DISTANCES]
        _, _, pos_flux, *_ = phys_api.jet_flame_analysis(
            amb_fluid=amb_fluid, rel_fluid=rel_fluid, orif_diam=orif_d,
            dis_coeff=rel_params.get('discharge', 1.0),
            rel_humid=_required_input(rel_params, 'rel_humid', '열복사 반경 해석'),
            nozzle_key=rel_params.get('nozzle', 'yuce'),
            create_temp_plot=False, create_flux_plot=False,
            analyze_flux=True, flux_coordinates=coords, verbose=False)
        if pos_flux is None or len(pos_flux) == 0:
            return {'fatality': 0.0, 'injury': 0.0, 'pain': 0.0}
        flux_vals = np.array(pos_flux, dtype=float).flatten()
        return {k: _find_radius(SAMPLE_DISTANCES, flux_vals, v)
                for k, v in THERMAL_THRESHOLDS.items()}
    except Exception as e:
        log.warning(f"열복사 계산 실패 (leak {leak_idx}): {e}")
        return {'fatality': 0.0, 'injury': 0.0, 'pain': 0.0}


def _calc_overp_radii_qra(pos_overps, loc_x, leak_idx):
    """작업자 위치 기반 과압 반경 (폴백용)."""
    if pos_overps is None or pos_overps.size == 0:
        return {'fatality': 0.0, 'injury': 0.0, 'struct': 0.0}
    try:
        overp = pos_overps[:, leak_idx]
        return {k: _find_radius(loc_x, overp, v) for k, v in OVERP_THRESHOLDS.items()}
    except Exception:
        return {'fatality': 0.0, 'injury': 0.0, 'struct': 0.0}


def _calc_overp_at_wall(rel_params, leak_idx, wall_x):
    """TNT 당량법으로 벽 위치(wall_x m)에서의 실제 과압을 kPa로 반환."""
    try:
        import hyram.phys as phys_mod
        pipe_d = rel_params['pipe_d']
        orif_d = pipe_d * math.sqrt(LEAK_FRACTIONS[leak_idx])
        amb = phys_mod.Fluid(
            species=rel_params.get('rel_species', 'H2'),
            T=rel_params['amb_t'], P=rel_params['amb_p'])
        rel = phys_mod.Fluid(
            species=rel_params.get('rel_species', 'H2'),
            T=rel_params['rel_t'], P=rel_params['rel_p'])
        orif = phys_mod.Orifice(orif_d, Cd=rel_params.get('discharge', 1.0))
        jet  = phys_mod.Jet(rel, orif, amb, verbose=False, suppressWarnings=True)
        tnt  = phys_mod.TNT_method(jet, equivalence_factor=0.03)
        overp = tnt.calc_overpressure([[float(wall_x), 0.0, 0.0]])
        return max(0.0, float(overp[0]) / 1000.0)   # Pa → kPa
    except Exception as e:
        log.warning(f"벽 위치 과압 계산 실패 (leak {leak_idx}): {e}")
        return 0.0


def _compute_concrete_limits(wt_m, wh_m, fc_mpa=25.0,
                             ft_mpa=0.0, fr_mpa=0.0, fv_mpa=0.0,
                             cement_kg=350.0, water_kg=175.0,
                             sand_kg=700.0, gravel_kg=1050.0):
    """
    Johansen yield-line theory (one-way slab, simply supported) for blast wall capacity,
    extended with user-supplied material strengths and mix proportions.

    Strength inputs (0 = auto-derive from f'c via ACI 318):
      ft_mpa  — 인장강도  (0 → 0.56√f'c)
      fr_mpa  — 휨강도    (0 → 0.63√f'c); yield-line에 직접 사용
      fv_mpa  — 전단강도  (0 → 0.17√f'c); 전단파괴 압력 검토

    Mix proportions (kg/m³):
      cement_kg, water_kg → W/C 비율 → Abrams 법칙으로 f'c 역산(참고값)
      sand_kg, gravel_kg  → 콘크리트 단위 밀도 산정

    Returns dict with keys:
      crack, partial, full   — [kPa] 파괴 임계 압력
      failure_mode           — 'flexure' or 'shear'
      ft, fr_kpa, fv         — 실제 사용된 강도값
      fc_mix                 — W/C 법칙으로 역산된 f'c [MPa] (참고)
      wc_ratio               — 물/시멘트 비율
      rho_concrete           — 배합 단위 밀도 [kg/m³]

    Calibration: at fc=25, t=0.3, h=3.0, all strengths=0 (auto) →
      fr = 0.63√25 = 3.15 MPa → fr_kpa = 3150 ≈ 3100 (≈620√25)
      p_static = (4/3) × 3150 × 0.01 = 42.0 kPa
      crack ≈ 5.0 / partial ≈ 28.1 / full ≈ 101.6 kPa
    """
    fc_safe = max(fc_mpa, 10.0)

    # ── 인장강도 (ft): 결과 표시용, 계산에 직접 미사용 ──
    ft_use = ft_mpa if (ft_mpa is not None and ft_mpa > 0) else None

    # ── 휨강도 (fr): yield-line에 필수
    #    우선순위: fr 직접입력 > ft 기반 유도 > f'c 기반 산정
    if fr_mpa is not None and fr_mpa > 0:
        fr_use   = fr_mpa
        fr_src   = '직접입력'
    elif ft_mpa is not None and ft_mpa > 0:
        fr_use   = ft_mpa * (0.63 / 0.56)   # 표준 ft→fr 변환비
        fr_src   = f'ft({ft_mpa:.2f})→유도'
    else:
        fr_use   = 0.63 * math.sqrt(fc_safe)
        fr_src   = f"f'c({fc_mpa:.0f})→ACI"
    fr_kpa = fr_use * 1000.0

    # ── Johansen yield-line: 1방향 단순지지 슬래브 ──
    p_static_flex = (4.0 / 3.0) * fr_kpa * (wt_m / max(wh_m, 0.5)) ** 2

    # ── 전단파괴 검토: fv 미입력 시 생략 (휨파괴만 적용) ──
    if fv_mpa is not None and fv_mpa > 0:
        cover  = 0.04
        d_eff  = max(wt_m - cover, 0.05)
        p_shear      = 2.0 * fv_mpa * 1000.0 * d_eff / max(wh_m, 0.5)
        failure_mode = 'shear' if p_shear < p_static_flex else 'flexure'
        p_static     = min(p_static_flex, p_shear)
        fv_use       = fv_mpa
    else:
        p_static     = p_static_flex
        failure_mode = 'flexure'
        fv_use       = None

    p_crack   = max(0.12 * p_static, 0.5)
    p_partial = max(0.67 * p_static, 1.0)
    p_full    = max(2.42 * p_static, 5.0)

    # ── 배합 → Abrams 법칙 역산 (참고값) ──
    wc_ratio    = water_kg / max(cement_kg, 1.0)
    fc_mix      = 21.0 / max(wc_ratio, 0.2) - 14.0    # 28일 압축강도 추정 [MPa] — KCI 경험식: fc=21(C/W)-14
    rho_concrete = cement_kg + water_kg + sand_kg + gravel_kg  # kg/m³

    return {
        'crack':        p_crack,
        'partial':      p_partial,
        'full':         p_full,
        'failure_mode': failure_mode,
        'ft':           ft_use,
        'fr_kpa':       fr_kpa,
        'fr_src':       fr_src,
        'fv':           fv_use,
        'fc_mix':       fc_mix,
        'wc_ratio':     wc_ratio,
        'rho_concrete': rho_concrete,
    }


def _compute_rc_capacity(wt_m, wh_m, fc_mpa, rho_pct, fy_mpa=400.0):
    """
    ACI 318 철근 보강 콘크리트 극한 휨강도 기반 방호벽 저항 압력.

    rho_pct : 철근비 (%), 0 이하 → None 반환 (무근)
    fy_mpa  : 철근 항복강도 [MPa]

    Returns p_rc_kpa (float) or None
    """
    if rho_pct is None or rho_pct <= 0:
        return None
    rho = rho_pct / 100.0
    cover = 0.04                         # 피복 두께 40 mm
    d = max(wt_m - cover, 0.05)         # 유효 깊이 [m]

    # 균형철근비 초과 방지 (ACI 318)
    rho_bal = 0.85 * 0.85 * (fc_mpa / fy_mpa) * (600.0 / (600.0 + fy_mpa))
    rho_max = 0.75 * rho_bal
    rho_use = min(rho, rho_max)

    # 등가 압축 깊이 a [m]
    a = rho_use * fy_mpa * d / (0.85 * fc_mpa)

    # 극한 모멘트 Mn [MN·m/m 폭] → [kN·m/m]
    Mn_kNm = rho_use * fy_mpa * 1000.0 * d * (d - a / 2.0) / 1000.0

    # 강도 감소 계수 φ=0.9 (인장 지배)
    phi = 0.9

    # 단순지지 균등 분포하중: p = 8φMn / L²
    p_rc_kpa = 8.0 * phi * Mn_kNm / max(wh_m, 0.5) ** 2
    return p_rc_kpa


def _load_wall_response():
    """현재 HyRAM-KR 배포본의 wall_response 모듈을 불러온다.

    kr_viz.py 는 hyram-master/gui/src/hyramgui/models/ 에 있으므로
    dirname 기준 5단계 상위가 현재 배포본의 프로젝트 루트다. 시스템
    검색경로의 동명 모듈은 사용하지 않는다.
    """
    import importlib.util as _imp_util, os as _os, sys as _sys
    project_root = _os.path.normpath(
        _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                      '..', '..', '..', '..', '..')
    )
    module_path = _os.path.join(project_root, 'wall_response.py')
    if not _os.path.isfile(module_path):
        raise ImportError(
            f'HyRAM-KR 구조응답 모듈을 찾을 수 없습니다: {module_path}')

    module_name = '_hyram_kr_wall_response'
    cached = _sys.modules.get(module_name)
    if cached is not None:
        cached_path = _os.path.normcase(_os.path.abspath(cached.__file__))
        if cached_path == _os.path.normcase(_os.path.abspath(module_path)):
            return cached

    spec = _imp_util.spec_from_file_location(module_name, module_path)
    if spec is None or spec.loader is None:
        raise ImportError(
            f'HyRAM-KR 구조응답 모듈을 불러올 수 없습니다: {module_path}')

    module = _imp_util.module_from_spec(spec)
    _sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        _sys.modules.pop(module_name, None)
        raise
    return module


# wall_response.classify_damage stage → 한글 손상 단계
_SDOF_KR_LABEL = {
    'elastic':  '탄성(무손상)',
    'light':    '균열',
    'heavy':    '부분파괴',
    'collapse': '붕괴기준 초과',
}


def _compute_sdof(wt_m, wh_m, fc_mpa, overp_kpa, rebar_ratio_pct=0.0,
                  impulse_pas=None, fy_mpa=400.0):
    """SDOF 동적 폭발 응답 분석 — Newmark-β EPP (UFC 3-340-02 / ASCE 59-11).

    wall_response.py 의 WallSDOF + newmark_epp() 를 사용한다.
    impulse_pas 가 주어지면 td = 2i/P (등가 삼각펄스 정확값),
    없으면 경험식 td = 0.4·P^(-0.30) 을 사용한다.

    Returns dict — 기존 키(Tn, fn, DLF, td, ratio, regime, demand_kpa,
    delta_max_mm, Ec_mpa) 를 유지하고 아래를 추가:
      ductility   — 연성비 μ
      theta_deg   — 지지단 회전각 θ [°]
      Ru_kpa      — RC 극한저항압력 [kPa]
      kr_state    — KR 손상 단계 한글 문자열
    """
    try:
        wr   = _load_wall_response()
        wall = wr.WallSDOF(
            thickness_m = wt_m,
            height_m    = max(wh_m, 0.5),
            fc_mpa      = max(fc_mpa, 10.0),
            rho_pct     = max(rebar_ratio_pct, 0.0),
            fy_mpa      = fy_mpa,
        )
        P0_pa = overp_kpa * 1e3

        if impulse_pas is not None and P0_pa > 1.0:
            td_s = 2.0 * impulse_pas / P0_pa
        else:
            td_s = max(0.02, 0.4 * max(overp_kpa, 0.1) ** (-0.30))

        res   = wr.newmark_epp(P0_pa, td_s, wall, n_steps=3000)
        stage, _ = wr.classify_damage(res, wall)

        Tn     = wall.Tn_s
        ratio  = td_s / Tn
        regime = ('준정적' if ratio >= 10.0 else '충격' if ratio <= 0.1 else '동적')

        return {
            'Tn':           Tn,
            'fn':           1.0 / Tn,
            'DLF':          res['DLF'],
            'td':           td_s,
            'ratio':        ratio,
            'regime':       regime,
            'demand_kpa':   res['DLF'] * overp_kpa,
            'delta_max_mm': res['x_max_mm'],
            'Ec_mpa':       wall.Ec_pa / 1e6,
            'ductility':    res['ductility'],
            'theta_deg':    res['theta_deg'],
            'Ru_kpa':       wall.Ru_pa / 1e3,
            'kr_state':     _SDOF_KR_LABEL.get(stage, stage),
        }
    except Exception as _e:
        raise RuntimeError('캔틸레버 Newmark-β SDOF 계산에 실패했습니다.') from _e


def _compute_shielding(wall_x, wall_h, behind_x=150.0, person_h=1.8):
    """
    기하학적 열복사 차폐율 + 과압 감쇠율 계산.

    wall_x    : 누출원~방호벽 거리 [m]
    wall_h    : 방호벽 높이 [m]
    behind_x  : 보호 대상 위치 (누출원 기준) [m]
    person_h  : 보호 대상 높이 [m] (기본 1.8 m)

    Returns dict: thermal_block, blast_attn, shadow_h
      thermal_block : 열복사 차단율 (0=차단 없음, 0.95=완전 차단)
      blast_attn    : 과압 투과율 (1=차단 없음, 0.1=90% 감쇠)
      shadow_h      : 방호벽 뒤 그림자 높이 [m]
    """
    if behind_x <= wall_x or wall_x <= 0:
        return {'thermal_block': 0.0, 'blast_attn': 1.0, 'shadow_h': 0.0}

    # 누출원(0,0) → 방호벽 상단(wall_x, wall_h)을 지나는 직선의
    # behind_x 위치에서의 y (그림자 경계 높이)
    shadow_h = wall_h * behind_x / wall_x             # [m]

    # 열복사 차단율 (기하학적 음영)
    if shadow_h >= person_h:
        thermal_block = 0.95   # 완전 차단 (5% 회절·반사 잔류)
    else:
        thermal_block = max(0.0, 0.95 * shadow_h / person_h)

    # 과압 감쇠 (UFC 3-340-02 단순화)
    # 방호벽 뒤에서의 압력비: H/X 비율 기반 경험식
    dx    = behind_x - wall_x
    HX    = wall_h / max(wall_x, 1.0)
    blast_attn = max(0.05, 0.35 * math.exp(-1.5 * HX * wall_h / max(dx, 1.0)))

    return {
        'thermal_block': thermal_block,
        'blast_attn':    blast_attn,
        'shadow_h':      shadow_h,
    }


def _compute_safe_distances(fatal_r, injury_r, pain_r,
                             crack_kpa, partial_kpa,
                             wall_x, overp_at_wall):
    """
    안전 이격 거리 권장값 계산.

    Returns dict with safe distance recommendations and current wall status.
    """
    d_thermal_min  = fatal_r * 1.10    # 치사 반경 × 1.1 여유
    d_struct_ok    = overp_at_wall < crack_kpa

    if wall_x >= fatal_r and d_struct_ok:
        status       = '✓ 적합'
        status_color = 'green'
    elif wall_x >= injury_r:
        status       = '△ 조건부'
        status_color = 'yellow'
    else:
        status       = '✗ 부적합'
        status_color = 'red'

    d_recommend = max(d_thermal_min, wall_x if d_struct_ok else wall_x * 1.2)

    return {
        'd_fatal_r':      fatal_r,
        'd_injury_r':     injury_r,
        'd_pain_r':       pain_r,
        'd_thermal_min':  d_thermal_min,
        'd_recommend':    d_recommend,
        'd_struct_ok':    d_struct_ok,
        'status':         status,
        'status_color':   status_color,
        'overp_at_wall':  overp_at_wall,
    }


def _compute_bleve_physics(rel_pres_pa, amb_pres_pa, rel_temp_k,
                            tank_vol_m3=0.7, wall_x=100.0,
                            eta_phys=0.04, eta_chem=0.10):
    """
    Roberts fireball model + TNT 당량법 BLEVE 열복사/과압 계산.

    Returns (radii_dict, overp_kpa, m_h2_kg, r_fireball_m)
      radii_dict : {'fatal', 'injury', 'pain'} [m] — 화구(fireball) 열복사 반경
      overp_kpa  : 벽 위치(wall_x m) 과압 [kPa]
      m_h2_kg    : 탱크 내 수소 질량 [kg]
      r_fb       : 화구 반경 [m]

    Roberts model: r_fb = 2.665 × m^0.327, t_fb = 0.852 × m^0.26
    SEP_H2 = 150 kW/m² (H₂ fireball 표면 복사 강도)
    """
    # ── H₂ 밀도 (HyRAM Fluid 또는 실가스 근사) ──────────────────
    try:
        import hyram.phys as _phys
        _fl = _phys.Fluid(species='H2', T=rel_temp_k, P=rel_pres_pa)
        rho_h2 = float(_fl.rho)
    except Exception:
        P_bar = rel_pres_pa / 1e5
        Z = 1.0 + 6.4e-3 * P_bar          # H₂ 실가스 압축 인수 (간이식)
        rho_h2 = rel_pres_pa / (Z * 4124.0 * rel_temp_k)

    m_h2 = max(rho_h2 * tank_vol_m3, 0.1)

    # ── Roberts fireball ──────────────────────────────────────────
    r_fb = 2.665 * m_h2 ** 0.327           # 화구 반경 [m]
    SEP_H2 = 150.0                          # kW/m²

    # q(d) = SEP × r_fb² / (4 × d²)  →  d = r_fb × sqrt(SEP / (4 × q_thr))
    radii = {}
    for name, q_thr in [('fatal', 37.5), ('injury', 12.5), ('pain', 4.7)]:
        d = r_fb * math.sqrt(SEP_H2 / (4.0 * q_thr))
        radii[name] = max(d, r_fb)          # 최소 = 화구 반경

    # ── TNT 당량 (물리 에너지 + 화학 연소 에너지) ────────────────
    gamma = 1.405
    E_phys = rel_pres_pa * tank_vol_m3 / (gamma - 1.0) * (
        1.0 - (amb_pres_pa / rel_pres_pa) ** ((gamma - 1.0) / gamma))
    E_chem = m_h2 * 120e6                   # H₂ 저위발열량 = 120 MJ/kg
    W_tnt  = (eta_phys * E_phys + eta_chem * E_chem) / 4_520_000.0  # kg TNT

    # ── Brode 스케일링 (P_s [kPa], Z = d / W^{1/3} [m/kg^{1/3}]) ──
    if W_tnt > 0 and wall_x > 0:
        Z = wall_x / W_tnt ** (1.0 / 3.0)
        overp = 84.0 / Z + 270.0 / Z**2 + 350.0 / Z**3   # kPa
    else:
        overp = 0.0

    return radii, max(overp, 0.0), m_h2, r_fb


def _calc_overp_radii_physics(rel_params, leak_idx):
    """누출원 기준 폭발(과압) 위험 반경 — TNT 당량법, 열복사와 동일한 방식.

    _calc_thermal_radii_physics()와 대칭 구조.
    0.5~300m 촘촘한 격자에서 HyRAM TNT 모델로 과압 계산 후 임계값 반경 보간.
    """
    try:
        import hyram.phys as phys_mod
        pipe_d = rel_params['pipe_d']
        orif_d = pipe_d * math.sqrt(LEAK_FRACTIONS[leak_idx])

        # 유체 설정
        amb = phys_mod.Fluid(
            species=rel_params.get('rel_species', 'H2'),
            T=rel_params['amb_t'],
            P=rel_params['amb_p'])
        rel = phys_mod.Fluid(
            species=rel_params.get('rel_species', 'H2'),
            T=rel_params['rel_t'],
            P=rel_params['rel_p'])
        orif = phys_mod.Orifice(orif_d,
                                Cd=rel_params.get('discharge', 1.0))

        # Jet 생성 (suppressWarnings: 수렴 경고 억제)
        jet = phys_mod.Jet(rel, orif, amb,
                           verbose=False, suppressWarnings=True)

        # TNT 당량법 (equivalence_factor=0.03: CCPS 권장 수소 기본값)
        tnt = phys_mod.TNT_method(jet, equivalence_factor=0.03)

        # 0.5~300m 격자 (근거리 촘촘, 원거리 성김)
        dists = np.concatenate([
            np.linspace(0.5,  20.0,  80),
            np.linspace(20.0, 300.0, 200),
        ])
        locs  = [[float(d), 0.0, 0.0] for d in dists]
        overp = np.array(tnt.calc_overpressure(locs), dtype=float)

        return {k: _find_radius(dists, overp, v)
                for k, v in OVERP_THRESHOLDS.items()}
    except Exception as e:
        log.warning(f"폭발 과압 물리 계산 실패 (leak {leak_idx}): {e}")
        return {'fatality': 0.0, 'injury': 0.0, 'struct': 0.0}


# ══════════════════════════════════════════════════════════════
# 스타일 헬퍼
# ══════════════════════════════════════════════════════════════

def _dark_ax(ax):
    ax.set_facecolor(C_PANEL)
    ax.grid(True, alpha=0.13, color=C_GRID, linewidth=0.7, linestyle='-')
    ax.tick_params(colors=C_MUTED, labelsize=8)
    for sp in ax.spines.values():
        sp.set_color(C_SPINE); sp.set_linewidth(1.3)
    ax.xaxis.label.set_color(C_MUTED)
    ax.yaxis.label.set_color(C_MUTED)
    ax.axhline(0, color=C_SPINE, lw=0.7, alpha=0.8)
    ax.axvline(0, color=C_SPINE, lw=0.7, alpha=0.8)


def _glow(ax, cx, cy, r, color, zorder=2):
    """글로우 효과: 여러 겹 반투명 원."""
    for alpha, scale in [(0.04, 1.40), (0.08, 1.20), (0.15, 1.07), (0.25, 1.00)]:
        ax.add_patch(Circle((cx, cy), r * scale,
                            color=color, alpha=alpha, zorder=zorder, lw=0))


def _ring(ax, r, color, lw=2.0, ls='--', alpha=0.9, zorder=3):
    ax.add_patch(Circle((0, 0), r, fill=False,
                        edgecolor=color, linewidth=lw,
                        linestyle=ls, alpha=alpha, zorder=zorder))


def _badge(ax, x, y, text, color, bg=None, fontsize=8.5, zorder=10, **kw):
    if bg is None: bg = C_PANEL
    ax.text(x, y, text, color=color, fontsize=fontsize, fontweight='bold',
            ha='center', va='center', zorder=zorder,
            bbox=dict(boxstyle='round,pad=0.3', fc=bg, ec=color,
                      lw=1.3, alpha=0.92), **kw)


# ══════════════════════════════════════════════════════════════
# A. 위험 구역 동심원도  (공개 entry-point)
# ══════════════════════════════════════════════════════════════

def generate_concentric_circles(analysis_dict, locations, output_dir, rel_params=None):
    leak_results = analysis_dict.get('leak_results', [])
    pos_qrads    = np.array(analysis_dict.get('position_qrads', []))
    pos_overps   = np.array(analysis_dict.get('position_overps', []))
    loc_x        = np.array([loc[0] for loc in locations], dtype=float)
    thermal_radii, overp_radii, leak_freqs = [], [], []

    for i, lr in enumerate(leak_results):
        leak_freqs.append(lr.get('frequency', 0.0))
        if rel_params is not None:
            tr = _calc_thermal_radii_physics(rel_params, i)
        else:
            if pos_qrads.size > 0 and i < pos_qrads.shape[1]:
                qrad = pos_qrads[:, i]
                tr = {k: _find_radius(loc_x, qrad, v) for k, v in THERMAL_THRESHOLDS.items()}
            else:
                tr = {'fatality': 0.0, 'injury': 0.0, 'pain': 0.0}
        thermal_radii.append(tr)
        or_ = _calc_overp_radii_qra(pos_overps if pos_overps.size > 0 else None, loc_x, i)
        overp_radii.append(or_)

    if rel_params is not None:
        h2_pres = rel_params.get('h2_pressure', 'bar350')
        plabel = '700bar' if h2_pres == 'bar700' else '350bar'
    else:
        plabel = '350bar'

    return _plot_concentric(thermal_radii, overp_radii, leak_freqs,
                            locations, loc_x, output_dir, pressure_label=plabel)


# ══════════════════════════════════════════════════════════════
# B. 제트화염 비교도
# ══════════════════════════════════════════════════════════════

def generate_flame_comparison(thermal_radii, leak_freqs, output_dir, rel_params=None):
    # 기본값: rel_params 없을 때 폴백용 (350bar/15mm 표준)
    _FLAME_META_DEFAULT = [
        {'len': 1.4,   'flow': 0.0004},
        {'len': 4.4,   'flow': 0.0043},
        {'len': 13.9,  'flow': 0.0429},
        {'len': 43.8,  'flow': 0.4290},
        {'len': 115.6, 'flow': 4.2899},
    ]

    def _build_flame_meta():
        """rel_params가 있으면 HyRAM jet_flame_analysis로 실제 화염 길이·질량유량 계산."""
        if rel_params is None:
            return _FLAME_META_DEFAULT
        try:
            from hyram.phys import api as _phys_api
            amb = _phys_api.create_fluid(
                species=rel_params.get('rel_species', 'h2'),
                temp=rel_params['amb_t'], pres=rel_params['amb_p'])
            rel = _phys_api.create_fluid(
                species=rel_params.get('rel_species', 'h2'),
                temp=rel_params['rel_t'], pres=rel_params['rel_p'],
                phase=rel_params.get('rel_phase'))
            meta = []
            for i in range(5):
                orif_d = rel_params['pipe_d'] * math.sqrt(LEAK_FRACTIONS[i])
                try:
                    res = _phys_api.jet_flame_analysis(
                        amb_fluid=amb, rel_fluid=rel, orif_diam=orif_d,
                        dis_coeff=rel_params.get('discharge', 1.0),
                        rel_humid=_required_input(rel_params, 'rel_humid', '화염 길이 해석'),
                        nozzle_key=rel_params.get('nozzle', 'yuce'),
                        create_temp_plot=False, create_flux_plot=False,
                        analyze_flux=False, output_dir=None, verbose=False,
                    )
                    # 반환: (temp_fp, flux_fp, pos_flux, mass_flow, srad, visible_length, radiant_frac)
                    mdot       = float(res[3])
                    flame_len  = float(res[5])
                    meta.append({'len': max(flame_len, 0.1), 'flow': max(mdot, 1e-6)})
                except Exception as _e:
                    log.warning(f'화염 메타 계산 실패 (leak {i}): {_e}')
                    meta.append(_FLAME_META_DEFAULT[i])
            return meta
        except Exception as _e:
            log.warning(f'화염 메타 전체 계산 실패: {_e}')
            return _FLAME_META_DEFAULT

    FLAME_META = _build_flame_meta()
    MAX_R = max(m['len'] for m in FLAME_META) * 1.15  # 최대 화염 길이 기반 자동 스케일

    fig, axes = plt.subplots(1, 5, figsize=(26, 11))
    fig.patch.set_facecolor(C_BG)
    fig.text(0.5, 0.97,
             '누출 크기별 제트화염 비교  ·  동일 스케일 측면도',
             fontsize=16, fontweight='bold', color=C_TEXT,
             ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.945,
             '열복사 위험 구역 (원형)  ·  화염 길이 (수직 척도)  ·  KGS FP216 기준',
             fontsize=9.5, color=C_MUTED, ha='center', va='top')

    for ax, tr, freq, meta, label, lc in zip(
            axes, thermal_radii, leak_freqs, FLAME_META, LEAK_LABELS, LEAK_PALETTE):

        _dark_ax(ax)

        # 패널별 독립 스케일 — 소규모 누출 패널은 확대해서 표시
        fl = meta['len']
        panel_max_r = max(tr.get('fatality', 0), tr.get('injury', 0),
                          tr.get('pain', 0), fl, 0.1)
        if panel_max_r < MAX_R * 0.06:   # 매우 소규모 누출 → 독립 스케일
            _panel_r = max(panel_max_r * 2.0, 10.0)
            ax.set_xlim(-_panel_r * 0.62, _panel_r * 0.62)
            ax.set_ylim(-8, _panel_r * 1.12)
            _is_zoomed = True
        else:
            ax.set_xlim(-MAX_R * 0.62, MAX_R * 0.62)
            ax.set_ylim(-8, MAX_R * 1.12)
            _is_zoomed = False
        ax.set_aspect('equal')

        fl = meta['len']
        fw = fl * 0.20

        # 열복사 구역 글로우 (바깥 → 안)
        for zone, color, z in [
            ('pain',     C_PAIN,   2),
            ('injury',   C_INJURY, 3),
            ('fatality', C_FATAL,  4),
        ]:
            r = tr.get(zone, 0)
            if r > 0:
                _glow(ax, 0, 0, r, color, zorder=z)
                _ring(ax, r, color, lw=1.5, ls='-', alpha=0.7, zorder=z+1)

        # 화염 (그라데이션 레이어, 아래서 위로)
        n = 28
        for k in range(n, 0, -1):
            t  = k / n
            cy = fl * t * 0.48
            w  = fw * 2.2 * (1 - t * 0.55)
            h  = fl * t * 1.05

            # 색상: 아래 = 파란 → 흰 → 노란 → 주황 → 빨강
            if t < 0.2:
                col = (0.8, 0.9, 1.0)          # 투명 파랑 (베이스)
            elif t < 0.45:
                col = (1.0, 1.0, 0.9)          # 흰-노랑 (코어)
            elif t < 0.70:
                col = (1.0, 0.65 * (1-t) + 0.35, 0.05)   # 주황
            else:
                col = (0.9 * t, 0.12, 0.02)    # 빨강 (팁)

            ax.add_patch(Ellipse((0, cy), width=w, height=h,
                                 color=col, alpha=0.72 / n * 5, zorder=5))

        # 화염 코어 (밝은 중심)
        ax.add_patch(Ellipse((0, fl * 0.28),
                             width=fw * 0.55, height=fl * 0.42,
                             color='#FFFFEE', alpha=0.75, zorder=6))

        # 대형 누출 → 충격파 링
        if fl > 40:
            for sw_r, sw_a in [(fl * 0.35, 0.20), (fl * 0.55, 0.12), (fl * 0.75, 0.06)]:
                ax.add_patch(Circle((0, fl * 0.3), sw_r, fill=False,
                                    edgecolor='#FFFFFF', linewidth=1.2,
                                    alpha=sw_a, linestyle=':', zorder=4))

        # 충전기 박스
        ax.add_patch(FancyBboxPatch((-2.2, -7), 4.4, 6,
                                    boxstyle='round,pad=0.3',
                                    facecolor='#1565C0', edgecolor='#42A5F5',
                                    linewidth=1.5, zorder=8))
        ax.text(0, -4.2, 'H₂\n충전기', ha='center', va='center',
                color='white', fontsize=7, fontweight='bold', zorder=9)

        # 화염 길이 치수선
        if fl > 2:
            ann_x = MAX_R * 0.44
            ax.annotate('', xy=(ann_x, fl), xytext=(ann_x, 0),
                        arrowprops=dict(arrowstyle='<->', color='#263238', lw=1.2,
                                        mutation_scale=10))
            _badge(ax, ann_x + 7, fl * 0.5,
                   f'화염\n{fl:.0f}m', '#263238', fontsize=7)

        # 반경 수평선 + ⑦ HyRAM 계산 포인트 마커
        for zone, color, lbl in [
            ('fatality', C_FATAL,  '사망'),
            ('injury',   C_INJURY, '부상'),
            ('pain',     C_PAIN,   '통증'),
        ]:
            r = tr.get(zone, 0)
            if 0 < r < MAX_R:
                ax.axhline(y=r, color=color, lw=0.9, ls='--', alpha=0.7, zorder=3)
                ax.text(-MAX_R * 0.58, r, f'{lbl}\n{r:.0f}m',
                        color=color, fontsize=6.5, va='center', ha='left',
                        bbox=dict(boxstyle='round,pad=0.15', fc=C_PANEL,
                                  ec=color, lw=0.7, alpha=0.85))
                # HyRAM 계산 포인트: 수평선 위에 원형 마커
                ax.scatter(r, r, s=38, color=color, zorder=10,
                           edgecolors='white', linewidths=0.8, marker='o')
                ax.scatter(-r, r, s=38, color=color, zorder=10,
                           edgecolors='white', linewidths=0.8, marker='o')

        ax.set_title(f'{label}  누출', color=lc, fontsize=11,
                     fontweight='bold', pad=10)
        ax.text(0.5, 1.025, f'{meta["flow"]:.4f} kg/s  |  {freq:.2e} /yr',
                transform=ax.transAxes, ha='center', fontsize=7.5, color=C_MUTED)
        ax.set_xlabel('거리 (m)', fontsize=8.5)
        ax.set_ylabel('화염 높이 (m)', fontsize=8.5)

        # 소규모 패널: 줌인 표시 배지
        if _is_zoomed:
            ax.text(0.02, 0.98, '[ZOOM] 확대 표시',
                    transform=ax.transAxes, ha='left', va='top',
                    fontsize=7.5, color='#546E7A',
                    bbox=dict(boxstyle='round,pad=0.25', fc='#ECEFF1',
                              ec='#90A4AE', lw=0.8, alpha=0.9))

        # 누출량이 매우 작아 화염이 미미한 경우 추가 안내
        if fl < 2.0:
            ax.text(0.5, 0.45, '화염 미발생 수준\n(소량 누출)',
                    transform=ax.transAxes, ha='center', va='center',
                    fontsize=10, color='#607D8B', fontweight='bold',
                    alpha=0.75,
                    bbox=dict(boxstyle='round,pad=0.4', fc='#FAFAFA',
                              ec='#90A4AE', lw=0.8, alpha=0.85))

    # 공통 범례
    leg = [
        mpatches.Patch(fc=C_FATAL,  alpha=0.5, ec=C_FATAL,  lw=1.5,
                       label='사망 구역 (≥37.5 kW/m²)'),
        mpatches.Patch(fc=C_INJURY, alpha=0.5, ec=C_INJURY, lw=1.5,
                       label='부상 구역 (≥12.5 kW/m²)'),
        mpatches.Patch(fc=C_PAIN,   alpha=0.5, ec=C_PAIN,   lw=1.5,
                       label='통증 구역 (≥4.7 kW/m²)'),
        Line2D([0],[0], color='white', lw=1.0, ls=':', alpha=0.6, label='충격파 링'),
    ]
    fig.legend(handles=leg, loc='lower center', ncol=4, fontsize=9.5,
               facecolor='#ECEFF1', edgecolor=C_SPINE, labelcolor=C_TEXT,
               bbox_to_anchor=(0.5, 0.01), framealpha=0.95)

    plt.tight_layout(rect=[0, 0.06, 1, 0.93])
    out_path = os.path.join(output_dir, 'kr_flame_comparison.png')
    fig.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='#ECEFF1')
    plt.close(fig)
    return out_path


# ══════════════════════════════════════════════════════════════
# B-2. 폭발(과압) 위험 구역 비교도
# ══════════════════════════════════════════════════════════════

def generate_explosion_comparison(thermal_radii, overp_radii, leak_freqs, output_dir):
    """누출 크기별 폭발(과압) 위험 구역 탑뷰 비교도."""

    # ── 최대 반경 결정 (스케일 통일) ─────────────────────────
    all_r = []
    for tr, or_ in zip(thermal_radii, overp_radii):
        all_r += [tr.get('fatality', 0), tr.get('injury', 0), tr.get('pain', 0),
                  or_.get('fatality', 0), or_.get('injury', 0), or_.get('struct', 0)]
    all_r = [v for v in all_r if v > 0]  # 유효값만
    MAX_R = max(max(all_r) * 1.15 if all_r else 30.0, 20.0)

    # ── 그리드: 상단(과압 5패널) + 하단(열복사 vs 과압 비교 바차트) ──
    fig = plt.figure(figsize=(28, 18), facecolor='#ECEFF1')
    gs  = gridspec.GridSpec(2, 5, figure=fig,
                            top=0.88, bottom=0.17,
                            left=0.03, right=0.97,
                            hspace=0.35, wspace=0.22,
                            height_ratios=[1.6, 1.0])

    fig.text(0.5, 0.955,
             '누출 크기별 폭발(과압) 위험 구역 비교  ·  탑뷰 · 동일 스케일',
             fontsize=17, fontweight='bold', color=C_TEXT,
             ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.925,
             '과압 위험 구역 (원형)  ·  열복사 위험 구역 (점선)  ·  KGS FP216 기준  ·  HyRAM QRA 분석',
             fontsize=10, color=C_MUTED, ha='center', va='top')

    # ── 상단 5패널: 과압 탑뷰 ────────────────────────────────
    for ci, (tr, or_, freq, label, lc) in enumerate(
            zip(thermal_radii, overp_radii, leak_freqs, LEAK_LABELS, LEAK_PALETTE)):
        ax = fig.add_subplot(gs[0, ci])
        _dark_ax(ax)
        ax.set_xlim(-MAX_R, MAX_R)
        ax.set_ylim(-MAX_R, MAX_R)
        ax.set_aspect('equal')

        r_op_f = or_.get('fatality', 0.0)
        r_op_i = or_.get('injury',   0.0)
        r_op_s = or_.get('struct',   0.0)
        r_th_f = tr.get('fatality',  0.0)
        r_th_i = tr.get('injury',    0.0)
        r_th_p = tr.get('pain',      0.0)

        # 과압 구역 (채움)
        for r, col, z in [
            (r_op_s, C_OVERP_S, 2),
            (r_op_i, C_OVERP_I, 3),
            (r_op_f, C_OVERP_F, 4),
        ]:
            if r > 0:
                _glow(ax, 0, 0, r, col, zorder=z)
                _ring(ax, r, col, lw=2.0, ls='-', alpha=0.85, zorder=z+1)

        # 열복사 구역 (점선 오버레이)
        for r, col, z in [
            (r_th_p, C_PAIN,   6),
            (r_th_i, C_INJURY, 7),
            (r_th_f, C_FATAL,  8),
        ]:
            if r > 0:
                _ring(ax, r, col, lw=1.2, ls='--', alpha=0.55, zorder=z)

        # 폭발 파이어볼 (중심 글로우)
        for alpha, scale in [(0.08, 4.0), (0.14, 2.8), (0.22, 1.9),
                              (0.30, 1.3), (0.45, 0.9)]:
            fb_r = max(r_op_f * 0.10, MAX_R * 0.035) * scale
            ax.add_patch(Circle((0, 0), fb_r,
                                color='#FF6D00', alpha=alpha, zorder=9, lw=0))

        # 충격파 방사 링
        n_sw = 4
        for sw_idx in range(1, n_sw + 1):
            sw_r   = MAX_R * (sw_idx / (n_sw + 1)) * 0.90
            sw_a   = 0.18 - sw_idx * 0.03
            ax.add_patch(Circle((0, 0), sw_r, fill=False,
                                edgecolor='#E0F7FA', linewidth=0.9,
                                linestyle=':', alpha=sw_a, zorder=3))

        # 충전기 심볼 (작은 사각형)
        sq = MAX_R * 0.055
        ax.add_patch(FancyBboxPatch((-sq, -sq), sq*2, sq*2,
                                    boxstyle='round,pad=0.1',
                                    facecolor='#1565C0', edgecolor='#42A5F5',
                                    lw=1.3, zorder=10))
        ax.text(0, 0, 'H₂', ha='center', va='center',
                color='white', fontsize=7, fontweight='bold', zorder=11)

        # 반경 레이블
        for r, col, lbl in [
            (r_op_f, C_OVERP_F, f'사망\n{r_op_f:.0f}m'),
            (r_op_i, C_OVERP_I, f'부상\n{r_op_i:.0f}m'),
            (r_op_s, C_OVERP_S, f'구조\n{r_op_s:.0f}m'),
        ]:
            if 0 < r < MAX_R * 0.95:
                ax.text(r * 0.707 + MAX_R*0.01, r * 0.707 + MAX_R*0.01,
                        lbl, color=col, fontsize=6.5, ha='left', va='bottom',
                        bbox=dict(boxstyle='round,pad=0.15', fc=C_PANEL,
                                  ec=col, lw=0.7, alpha=0.88),
                        zorder=12)

        ax.set_title(f'{label}  누출', color=lc, fontsize=11.5,
                     fontweight='bold', pad=8)
        ax.text(0.5, 1.02, f'{freq:.2e} /yr',
                transform=ax.transAxes, ha='center', fontsize=8, color=C_MUTED)
        ax.set_xlabel('거리 (m)', fontsize=8.5)
        ax.set_ylabel('거리 (m)', fontsize=8.5)

        # 최대 반경 눈금 보조선
        for rg in [MAX_R*0.25, MAX_R*0.50, MAX_R*0.75]:
            ax.add_patch(Circle((0, 0), rg, fill=False,
                                edgecolor=C_GRID, linewidth=0.5,
                                linestyle='-', alpha=0.4, zorder=1))
            ax.text(rg, 0, f'{rg:.0f}m', color=C_MUTED, fontsize=6,
                    ha='left', va='bottom', alpha=0.7)

    # ── 하단 바차트: 열복사 vs 과압 반경 비교 ────────────────
    ax_bar = fig.add_subplot(gs[1, :])
    _dark_ax(ax_bar)

    x      = np.arange(5)
    labels = LEAK_LABELS
    BAR_W  = 0.115
    OFFSETS = [-2.5, -1.5, -0.5, 0.5, 1.5, 2.5]

    bar_data = [
        ('열복사 사망',  [tr.get('fatality', 0) for tr in thermal_radii], C_FATAL,   OFFSETS[0]),
        ('열복사 부상',  [tr.get('injury',   0) for tr in thermal_radii], C_INJURY,  OFFSETS[1]),
        ('열복사 통증',  [tr.get('pain',     0) for tr in thermal_radii], C_PAIN,    OFFSETS[2]),
        ('과압 사망',    [or_.get('fatality', 0) for or_ in overp_radii], C_OVERP_F, OFFSETS[3]),
        ('과압 부상',    [or_.get('injury',   0) for or_ in overp_radii], C_OVERP_I, OFFSETS[4]),
        ('과압 구조손상',[or_.get('struct',   0) for or_ in overp_radii], C_OVERP_S, OFFSETS[5]),
    ]

    for name, vals, col, off in bar_data:
        bars = ax_bar.bar(x + off * BAR_W, vals, BAR_W * 0.90,
                          color=col, alpha=0.82, label=name,
                          edgecolor=col, linewidth=0.5, zorder=4)
        for bar, v in zip(bars, vals):
            if v > 0:
                ax_bar.text(bar.get_x() + bar.get_width()/2,
                            bar.get_height() + MAX_R * 0.012,
                            f'{v:.0f}m', ha='center', va='bottom',
                            fontsize=6.5, color=col, zorder=5)

    ax_bar.set_xticks(x)
    ax_bar.set_xticklabels(labels, color=C_TEXT, fontsize=11)
    ax_bar.set_ylabel('위험 반경 (m)', fontsize=10, color=C_MUTED)
    ax_bar.set_title('누출 크기별 열복사 vs 과압 위험 반경 비교',
                     color=C_TEXT, fontsize=12, fontweight='bold', pad=8)
    ax_bar.set_ylim(0, MAX_R * 1.30)
    ax_bar.legend(loc='upper left', ncol=6, fontsize=9,
                  facecolor=C_PANEL, edgecolor=C_SPINE, labelcolor=C_TEXT,
                  framealpha=0.92)

    # 구분선 (열복사 / 과압)
    ax_bar.axvline(x=2.5, color=C_SPINE, lw=1.0, ls='--', alpha=0.5, zorder=3)
    ax_bar.text(0.38, 0.96, '← 열복사',
                transform=ax_bar.transAxes, color=C_INJURY,
                fontsize=9, ha='right', va='top', alpha=0.7)
    ax_bar.text(0.40, 0.96, '과압 →',
                transform=ax_bar.transAxes, color=C_OVERP_I,
                fontsize=9, ha='left', va='top', alpha=0.7)

    # ── 공통 범례 ────────────────────────────────────────────
    leg_items = [
        mpatches.Patch(fc=C_OVERP_F, alpha=0.6, ec=C_OVERP_F, lw=1.5,
                       label='과압 사망 구역 (≥16 kPa)'),
        mpatches.Patch(fc=C_OVERP_I, alpha=0.6, ec=C_OVERP_I, lw=1.5,
                       label='과압 부상 구역 (≥6.9 kPa)'),
        mpatches.Patch(fc=C_OVERP_S, alpha=0.6, ec=C_OVERP_S, lw=1.5,
                       label='과압 구조손상 구역 (≥2.0 kPa)'),
        Line2D([0],[0], color=C_FATAL,  lw=1.2, ls='--', label='열복사 사망 (≥37.5 kW/m²)'),
        Line2D([0],[0], color=C_INJURY, lw=1.2, ls='--', label='열복사 부상 (≥12.5 kW/m²)'),
        Line2D([0],[0], color=C_PAIN,   lw=1.2, ls='--', label='열복사 통증 (≥4.7 kW/m²)'),
        mpatches.Patch(fc='#FF6D00', alpha=0.5, ec='none', label='폭발 파이어볼'),
        Line2D([0],[0], color='#E0F7FA', lw=0.9, ls=':', alpha=0.6, label='충격파'),
    ]
    fig.legend(handles=leg_items, loc='lower center', ncol=4, fontsize=9.5,
               facecolor=C_PANEL, edgecolor=C_SPINE, labelcolor=C_TEXT,
               bbox_to_anchor=(0.5, 0.01), framealpha=0.95)

    out_path = os.path.join(output_dir, 'kr_explosion_comparison.png')
    fig.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'폭발 위험 구역 비교도 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# B-3. 폭발(과압) 위험 구역 시나리오  — 방호벽 포함 탑뷰
# ══════════════════════════════════════════════════════════════

def generate_blast_overpressure_scenario(thermal_radii, overp_radii, leak_freqs,
                                         output_dir, wall_params=None,
                                         pressure_label='350bar'):
    """누출 크기별 폭발(과압) 위험 구역 + 방호벽 위치 탑뷰 시나리오."""

    # ── 방호벽 파라미터 ─────────────────────────────────────
    if wall_params is not None:
        WX  = float(wall_params.get('x',         100.0))
        WW  = float(wall_params.get('width',     100.0))
        WT  = float(wall_params.get('thickness',   0.3))
    else:
        WX, WW, WT = 100.0, 100.0, 0.3
    WHT = max(WT / 2, 0.5)
    WY_MIN = -WW / 2
    WY_MAX =  WW / 2

    LEAK_LABELS  = ['0.01%', '0.10%', '1%', '10%', '100%']
    N = min(len(overp_radii), 5)
    if N == 0:
        log.warning('blast_overpressure_scenario: overp_radii 비어있음 → 건너뜀')
        import os as _os
        out_path = _os.path.join(output_dir, 'kr_blast_overpressure_scenario.png')
        fig, ax = plt.subplots(figsize=(8, 4), facecolor='#ECEFF1')
        _dark_ax(ax)
        ax.text(0.5, 0.5, '과압 반경 데이터 없음', transform=ax.transAxes,
                ha='center', va='center', fontsize=14, color=C_MUTED)
        fig.savefig(out_path, dpi=150, facecolor='#ECEFF1')
        plt.close(fig)
        return out_path

    # ── 최대 반경 (공통 스케일) ──────────────────────────────
    all_r = []
    for or_ in overp_radii[:N]:
        all_r += [or_.get('fatality', 0), or_.get('injury', 0), or_.get('struct', 0)]
    all_r = [v for v in all_r if v > 0]
    MAX_R = max(max(all_r) * 1.20 if all_r else 30.0, 30.0)

    # ── 그림 ────────────────────────────────────────────────
    # DPI=150: 22×14인치 → 3300×2100px  (Qt 4096px 이내)
    fig = plt.figure(figsize=(22, 14), dpi=150, facecolor='#ECEFF1')

    gs_main = gridspec.GridSpec(
        2, 1, figure=fig,
        height_ratios=[2.2, 1.0],
        hspace=0.38,
        left=0.04, right=0.97, top=0.90, bottom=0.07,
    )
    gs_top = gridspec.GridSpecFromSubplotSpec(
        1, N, subplot_spec=gs_main[0], wspace=0.28)
    gs_bot = gridspec.GridSpecFromSubplotSpec(
        1, 1, subplot_spec=gs_main[1])

    # ── 제목 ────────────────────────────────────────────────
    fig.text(0.5, 0.962,
             f'폭발(과압) 위험 구역 시나리오  ·  탑뷰  ·  {pressure_label} 수소 충전소',
             fontsize=15, fontweight='bold', color=C_TEXT, ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.935,
             f'방호벽 위치: 누출원 {WX:.0f}m  ·  폭 {WW:.0f}m  ·  두께 {WT:.2f}m  '
             f'  |  과압 기준: 사망 ≥83 kPa · 부상 ≥17 kPa · 구조손상 ≥6.9 kPa',
             fontsize=9, color=C_MUTED, ha='center', va='top')

    theta = np.linspace(0, 2 * np.pi, 360)

    # ── 상단: 누출 크기별 탑뷰 패널 (각 패널 독립 스케일) ──────
    for ci in range(N):
        ax = fig.add_subplot(gs_top[ci])
        _dark_ax(ax)

        or_ = overp_radii[ci]
        r_f = or_.get('fatality', 0.0)
        r_i = or_.get('injury',   0.0)
        r_s = or_.get('struct',   0.0)
        freq = leak_freqs[ci] if ci < len(leak_freqs) else 0.0

        # 패널별 뷰 범위: 해당 패널의 최대 반경 기준 (최소 20m 확보)
        panel_max = max(r_s, r_i, r_f, 0.0)
        VR = max(panel_max * 1.30, WX * 1.35, 20.0)
        ax.set_xlim(-VR, VR)
        ax.set_ylim(-VR, VR)
        ax.set_aspect('equal')

        # 폭발 파이어볼 중심 효과
        for glow_r, glow_a, glow_c in [
            (r_f * 0.18 if r_f > 0 else 3, 0.35, '#FFAB00'),
            (r_f * 0.10 if r_f > 0 else 2, 0.55, '#FF6F00'),
            (r_f * 0.05 if r_f > 0 else 1, 0.70, '#FFECB3'),
        ]:
            if glow_r > 0:
                ax.add_patch(Circle((0, 0), glow_r, color=glow_c,
                                    alpha=glow_a, zorder=5))

        # 과압 위험 구역 (구조손상 → 부상 → 사망 순), 각도 엇갈려 겹침 방지
        zone_data = [
            (r_s, C_OVERP_S, 0.18, '구조손상\n≥6.9 kPa',  2, 30),
            (r_i, C_OVERP_I, 0.28, '부상\n≥17 kPa',       3, 55),
            (r_f, C_OVERP_F, 0.40, '사망\n≥83 kPa',       4, 75),
        ]
        for r, col, alph, lbl, zord, ang_deg in zone_data:
            if r > 0:
                ax.add_patch(Circle((0, 0), r, color=col, alpha=alph, zorder=zord))
                ax.plot(r * np.cos(theta), r * np.sin(theta),
                        color=col, lw=1.6, alpha=0.85, zorder=zord + 1)
                # 반경 레이블 — 각도별로 엇갈려 배치
                ang_r = np.radians(ang_deg)
                lx_ = r * 0.68 * np.cos(ang_r)
                ly_ = r * 0.68 * np.sin(ang_r)
                ax.text(lx_, ly_, f'{r:.0f}m',
                        color=col, fontsize=7.5, fontweight='bold',
                        ha='center', va='center', zorder=10,
                        path_effects=[pe.withStroke(linewidth=2, foreground='white')])

        # ── H2 충전기 박스 (누출원) ────────────────────────────
        bw = min(VR * 0.14, 18.0)   # 박스 가로
        bh = min(VR * 0.18, 22.0)   # 박스 세로
        ax.add_patch(Rectangle((-bw / 2, -bh / 2), bw, bh,
                               color='#EEF2F7', alpha=0.95, zorder=14,
                               edgecolor='#2979FF', linewidth=1.8))
        # 충전기 아이콘 라벨
        ax.text(0, bh * 0.12, 'H₂',
                ha='center', va='center', fontsize=min(VR * 0.30, 14),
                color='#82B1FF', fontweight='bold', zorder=15,
                path_effects=[pe.withStroke(linewidth=2, foreground='white')])
        ax.text(0, -bh * 0.30, 'H2 충전기',
                ha='center', va='center', fontsize=min(max(5.5, VR * 0.14), 9),
                color='#2979FF', fontweight='bold', zorder=15)

        # KGS 5m 경계
        ax.add_patch(Circle((0, 0), 5, fill=False,
                            edgecolor=C_SAFE, linewidth=1.2, ls=':', alpha=0.7, zorder=11))

        # ── 방호벽 그리기 (뷰 범위 안에 있을 때만 표시) ──────
        wall_in_view = WX - WHT <= VR
        wall_safe = r_f <= 0 or WX > r_f
        wall_col  = C_SAFE if wall_safe else C_FATAL

        if wall_in_view:
            # 방호벽 사각형
            wy_draw_min = max(WY_MIN, -VR)
            wy_draw_max = min(WY_MAX,  VR)
            ax.add_patch(Rectangle(
                (WX - WHT, wy_draw_min), WHT * 2, wy_draw_max - wy_draw_min,
                color='#455A64', alpha=0.92, zorder=12,
                edgecolor='#90A4AE', linewidth=1.8))
            # 벽돌 패턴 선
            for ry in np.linspace(wy_draw_min, wy_draw_max, 6):
                ax.plot([WX - WHT, WX + WHT], [ry, ry],
                        color='#263238', lw=0.5, alpha=0.5, zorder=13)
            # "방호벽" 라벨
            ax.text(WX, wy_draw_max + VR * 0.05,
                    '방호벽', ha='center', fontsize=min(max(6, VR * 0.20), 9),
                    color='#546E7A', fontweight='bold', zorder=14,
                    path_effects=[pe.withStroke(linewidth=2, foreground='white')])
            # 안전/위험 판정
            ax.text(WX, wy_draw_min - VR * 0.08,
                    '✓ 안전' if wall_safe else '✗ 위험',
                    ha='center', fontsize=min(max(6.5, VR * 0.22), 9),
                    color=wall_col, fontweight='bold', zorder=14,
                    path_effects=[pe.withStroke(linewidth=2, foreground='white')])
            # 누출원 ↔ 방호벽 거리 화살표
            arr_y = -VR * 0.82
            ax.annotate('', xy=(WX - WHT, arr_y), xytext=(0, arr_y),
                        arrowprops=dict(arrowstyle='<->', color=C_MUTED,
                                        lw=1.0, mutation_scale=8),
                        zorder=10)
            ax.text(WX / 2, arr_y - VR * 0.06, f'{WX:.0f}m',
                    ha='center', fontsize=min(max(6.5, VR * 0.22), 9),
                    color=C_MUTED, zorder=10)
        else:
            # 방호벽이 뷰 밖 — 화살표만 우측 끝에 표시
            ax.annotate('', xy=(VR * 0.95, -VR * 0.82),
                        xytext=(VR * 0.70, -VR * 0.82),
                        arrowprops=dict(arrowstyle='->', color=C_MUTED,
                                        lw=1.0, mutation_scale=8),
                        zorder=10)
            ax.text(VR * 0.82, -VR * 0.90,
                    f'방호벽\n{WX:.0f}m →',
                    ha='center', fontsize=min(max(5.5, VR * 0.18), 9),
                    color=C_MUTED, zorder=10)

        # 축 설정
        ax.set_xlabel('거리 (m)', fontsize=7.5, color=C_MUTED, labelpad=2)
        ax.tick_params(labelsize=6.5, colors=C_MUTED)
        for spine in ax.spines.values():
            spine.set_color(C_SPINE)

        # 패널 제목
        lc = LEAK_PALETTE[ci] if ci < len(LEAK_PALETTE) else '#FFFFFF'
        ax.set_title(
            f'{LEAK_LABELS[ci]} 누출\n{freq:.2e} /yr',
            fontsize=9, color=lc, fontweight='bold', pad=4)

    # ── 하단: 누출 크기별 과압 반경 비교 바차트 ────────────
    ax_bar = fig.add_subplot(gs_bot[0])
    _dark_ax(ax_bar)

    x      = np.arange(N)
    width  = 0.22
    labels = LEAK_LABELS[:N]

    bar_data = [
        ('과압 사망 (≥83 kPa)',     [overp_radii[i].get('fatality', 0) for i in range(N)], C_OVERP_F, -width),
        ('과압 부상 (≥17 kPa)',     [overp_radii[i].get('injury',   0) for i in range(N)], C_OVERP_I,  0),
        ('과압 구조손상 (≥6.9 kPa)',[overp_radii[i].get('struct',   0) for i in range(N)], C_OVERP_S,  width),
    ]
    for name, vals, col, offset in bar_data:
        bars = ax_bar.bar(x + offset, vals, width * 0.88,
                          color=col, alpha=0.75, label=name,
                          edgecolor=col, linewidth=0.8)
        for bar_, val in zip(bars, vals):
            if val > 0:
                ax_bar.text(bar_.get_x() + bar_.get_width() / 2,
                            bar_.get_height() + 0.8,
                            f'{val:.0f}m', ha='center', va='bottom',
                            fontsize=7, color=col)

    max_r = max(max(overp_radii[i].get('struct', 0) for i in range(N)), 30)
    ax_bar.set_ylim(0, max_r * 1.5)

    # 방호벽 위치 기준선 (차트 범위 내일 때만 그림)
    if WX <= max_r * 1.5:
        ax_bar.axhline(WX, color='#90A4AE', lw=1.2, ls='--', alpha=0.8, zorder=5)
        ax_bar.text(N - 0.55, WX + 1.5, f'방호벽 위치 {WX:.0f}m',
                    fontsize=8, color='#90A4AE', va='bottom')

    ax_bar.set_xticks(x)
    ax_bar.set_xticklabels(labels, color=C_TEXT, fontsize=10)
    ax_bar.set_ylabel('위험 반경 (m)', fontsize=9, color=C_MUTED)
    ax_bar.set_title('누출 크기별 폭발 과압 위험 반경',
                     color=C_TEXT, fontsize=11, fontweight='bold', pad=6)
    ax_bar.tick_params(labelsize=8, colors=C_MUTED)
    for spine in ax_bar.spines.values():
        spine.set_color(C_SPINE)
    ax_bar.legend(loc='upper left', fontsize=8.5,
                  facecolor=C_PANEL, edgecolor=C_SPINE, labelcolor=C_TEXT,
                  framealpha=0.92, ncol=3)

    out_path = os.path.join(output_dir, 'kr_blast_overpressure_scenario.png')
    fig.savefig(out_path, bbox_inches='tight', dpi=150, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'폭발 과압 시나리오 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# C. 충전소 통합 평면도
# ══════════════════════════════════════════════════════════════

def generate_station_layout(thermal_radii, overp_radii, output_dir, pressure_label='350bar', station_params=None):
    if not thermal_radii or not overp_radii:
        log.warning('station_layout: thermal/overp_radii 비어있음 → 건너뜀')
        out_path = os.path.join(output_dir, 'kr_station_layout.png')
        fig, ax = plt.subplots(figsize=(8, 8), facecolor='#ECEFF1')
        _dark_ax(ax)
        ax.text(0.5, 0.5, '위험 반경 데이터 없음', transform=ax.transAxes,
                ha='center', va='center', fontsize=14, color=C_MUTED)
        fig.savefig(out_path, dpi=200, facecolor='#ECEFF1')
        plt.close(fig)
        return out_path
    tr  = thermal_radii[-1]
    or_ = overp_radii[-1]
    r_pain = tr.get('pain',     0)
    r_inj  = tr.get('injury',   0)
    r_fat  = tr.get('fatality', 0)
    r_os   = or_.get('struct',  0)
    r_oi   = or_.get('injury',  0)
    plot_lim = max(r_pain, 50.0) * 1.18

    # 배경 — 어두운 맵 스타일
    MAP_BG   = '#F5F7FA'
    ROAD_COL = '#B0BEC5'
    GRASS    = '#C8E6C9'
    SITE_COL = '#E3F2FD'

    fig, ax = plt.subplots(figsize=(16, 16), facecolor='#ECEFF1')
    ax.set_facecolor('#F5F7FA')
    ax.set_xlim(-plot_lim, plot_lim)
    ax.set_ylim(-plot_lim, plot_lim)
    ax.set_aspect('equal')

    # 도로 레이어
    road_w = plot_lim * 0.06
    ax.add_patch(Rectangle((-plot_lim, -road_w/2), plot_lim*2, road_w,
                           color=ROAD_COL, zorder=1))
    ax.add_patch(Rectangle((-road_w/2, -plot_lim), road_w, plot_lim*2,
                           color=ROAD_COL, zorder=1))
    # 도로 중앙선
    for y in np.arange(-plot_lim, plot_lim, 8):
        ax.plot([y, y + 4], [0, 0], color='#FFA000', lw=1.2, alpha=0.4, zorder=2)
        ax.plot([0, 0], [y, y + 4], color='#FFA000', lw=1.2, alpha=0.4, zorder=2)

    # 녹지 구역
    site = min(24.0, plot_lim * 0.17)
    for gx, gy, gw, gh in [
        (-plot_lim, road_w/2, plot_lim - site, plot_lim - road_w/2),
        (site,       road_w/2, plot_lim - site, plot_lim - road_w/2),
        (-plot_lim, -plot_lim, plot_lim - site, plot_lim - road_w/2),
        (site,      -plot_lim, plot_lim - site, plot_lim - road_w/2),
    ]:
        ax.add_patch(Rectangle((gx, gy), gw, gh,
                               color=GRASS, alpha=0.6, zorder=1))

    # 위험 구역 (글로우 원 + 테두리) — 배지 각도 엇갈려 겹침 방지
    for (r, color, alpha), badge_deg in zip(
            [(r_pain, C_PAIN, 0.10), (r_inj, C_INJURY, 0.14), (r_fat, C_FATAL, 0.18)],
            [35, 55, 75]):
        if r <= 0: continue
        for ga, gs_ in [(alpha*0.25, 1.25), (alpha*0.55, 1.08), (alpha, 1.0)]:
            ax.add_patch(Circle((0, 0), r * gs_, color=color, alpha=ga, zorder=3, lw=0))
        ax.add_patch(Circle((0, 0), r, fill=False,
                            edgecolor=color, linewidth=2.5, alpha=0.95, zorder=5))
        # 반경 라벨 — 구역별 각도 분산
        ang_r = np.radians(badge_deg)
        _badge(ax, r * 0.72 * np.cos(ang_r), r * 0.72 * np.sin(ang_r),
               f'{r:.0f}m', color, fontsize=9, zorder=6)

    # 과압 구역
    for r, color, lw_ in [(r_os, C_OVERP_S, 2.0), (r_oi, C_OVERP_I, 2.0)]:
        if r > 0:
            ax.add_patch(Circle((0, 0), r, fill=False, linestyle='--',
                                edgecolor=color, linewidth=lw_, alpha=0.8, zorder=4))

    # 충전소 부지
    ax.add_patch(Rectangle((-site, -site), site*2, site*2,
                           color=SITE_COL, alpha=0.85, zorder=6))
    ax.add_patch(Rectangle((-site, -site), site*2, site*2,
                           fill=False, edgecolor='#4A7FA5',
                           linewidth=2.5, zorder=7))
    ax.text(-site + 1.5, site - 2.5, '충전소 부지', color='#4A7FA5',
            fontsize=8.5, fontweight='bold', zorder=8)

    # 주차 구역
    pk_x, pk_y = site * 0.05, -site * 0.95
    pk_w, pk_h = site * 1.7, site * 0.42
    ax.add_patch(Rectangle((pk_x, pk_y), pk_w, pk_h,
                           color='#F7F9FC', alpha=0.9, zorder=7,
                           edgecolor='#2E4060', linewidth=1))
    for px in np.linspace(pk_x + pk_w/7, pk_x + pk_w - pk_w/7, 6):
        ax.plot([px, px], [pk_y, pk_y + pk_h],
                color='#3A5070', lw=0.8, alpha=0.7, zorder=8)
    ax.text(pk_x + pk_w/2, pk_y + pk_h/2, '주차장',
            ha='center', va='center', fontsize=8, color='#5D8AA8', zorder=9)

    # 압축기실
    cx_, cy_ = -site * 1.55, site * 0.22
    cw_, ch_ = site * 0.58, site * 0.42
    ax.add_patch(FancyBboxPatch((cx_, cy_), cw_, ch_,
                               boxstyle='round,pad=0.3',
                               facecolor='#7B1818', edgecolor='#E53935',
                               linewidth=2, zorder=8, alpha=0.9))
    ax.text(cx_ + cw_/2, cy_ + ch_/2, '압축기실',
            ha='center', va='center', fontsize=9, color='white',
            fontweight='bold', zorder=9)

    # 저장 용기 (탱크 3개)
    for i, (tx, ty) in enumerate([
        (-site*0.4, site*1.38), (0, site*1.38), (site*0.4, site*1.38)
    ]):
        r_t = site * 0.18
        # 탱크 몸통
        ax.add_patch(Ellipse((tx, ty), r_t*2, r_t*2,
                             color='#B45309', alpha=0.9, zorder=8))
        ax.add_patch(Rectangle((tx - r_t, ty - r_t*0.2),
                               r_t*2, r_t*0.45,
                               color='#92400E', alpha=0.85, zorder=7))
        # 탱크 광택
        ax.add_patch(Ellipse((tx - r_t*0.3, ty + r_t*0.25),
                             r_t*0.5, r_t*0.2,
                             color='white', alpha=0.15, zorder=9))
        ax.text(tx, ty, f'T{i+1}', ha='center', va='center',
                fontsize=8, color='white', fontweight='bold', zorder=10)
    ax.text(0, site * 1.68, '고압 저장 용기', ha='center',
            fontsize=10, color='#F59E0B', fontweight='bold', zorder=10)

    # 충전기 (글로우 효과)
    ds = max(2.8, site * 0.13)
    for ms_, al_ in [(55, 0.06), (38, 0.12), (25, 0.20)]:
        ax.plot(0, 0, 'o', color=C_PRIMARY, ms=ms_, alpha=al_, zorder=9)
    ax.add_patch(FancyBboxPatch((-ds, -ds), ds*2, ds*2,
                               boxstyle='round,pad=0.5',
                               facecolor='#1565C0', edgecolor='#42A5F5',
                               linewidth=2.5, zorder=10, alpha=0.95))
    ax.text(0, 0, 'H₂\n충전기', ha='center', va='center',
            fontsize=10, color='white', fontweight='bold', zorder=11)

    # 제어실
    rx_, ry_ = site * 0.48, site * 0.44
    rw_, rh_ = site * 0.72, site * 0.42
    ax.add_patch(FancyBboxPatch((rx_, ry_), rw_, rh_,
                               boxstyle='round,pad=0.3',
                               facecolor='#145A32', edgecolor='#27AE60',
                               linewidth=2, zorder=8, alpha=0.9))
    ax.text(rx_ + rw_/2, ry_ + rh_/2, '제어실',
            ha='center', va='center', fontsize=9, color='white',
            fontweight='bold', zorder=9)

    # KGS 5m 이격 경계 (글로우 링)
    for lw_, al_, r_ in [(10, 0.04, 5.6), (5, 0.10, 5.2), (2.5, 0.95, 5.0)]:
        ax.add_patch(Circle((0, 0), r_, fill=False,
                            edgecolor=C_SAFE, linewidth=lw_, alpha=al_, zorder=12))
    _badge(ax, 4.0, 3.8, 'KGS\n경계\n5m', C_SAFE, bg=MAP_BG, fontsize=8, zorder=13)

    # 제트화염 방향 (테이퍼드 선)
    flame_len = min(r_fat if r_fat > 0 else 80.0, plot_lim * 0.88)
    pts = np.linspace(ds + 1, flame_len, 60)
    widths = np.linspace(5.0, 0.6, 60)
    alphas = np.linspace(0.85, 0.05, 60)
    for i in range(len(pts) - 1):
        ax.plot([pts[i], pts[i+1]], [0, 0],
                color='#FF8F00', alpha=alphas[i],
                linewidth=widths[i], solid_capstyle='round', zorder=6)
    ax.annotate('', xy=(flame_len + 3, 0), xytext=(flame_len, 0),
                arrowprops=dict(arrowstyle='->', color='#FF8F00',
                                lw=2.5, mutation_scale=20), zorder=13)
    ax.text(flame_len * 0.52, flame_len * 0.055,
            f'제트화염 방향  {flame_len:.0f}m',
            color='#FFAB00', fontsize=10, fontweight='bold', zorder=12,
            path_effects=[pe.withStroke(linewidth=2, foreground=MAP_BG)])

    # 거리 치수 (세로 방향)
    for r, color, lbl in [
        (r_fat,  C_FATAL,  f'사망  {r_fat:.0f}m'),
        (r_inj,  C_INJURY, f'부상  {r_inj:.0f}m'),
        (r_pain, C_PAIN,   f'통증  {r_pain:.0f}m'),
    ]:
        if r > 0 and r <= plot_lim:
            ax.annotate('', xy=(0, -r), xytext=(0, -ds - 1),
                        arrowprops=dict(arrowstyle='<->', color=color,
                                        lw=1.2, mutation_scale=10), zorder=7)
            ax.text(-plot_lim * 0.04, -r, lbl, color=color,
                    fontsize=9, fontweight='bold', ha='right', va='center',
                    bbox=dict(boxstyle='round,pad=0.25', fc=MAP_BG,
                              ec=color, lw=1.0, alpha=0.9))

    # 북향 표시
    na_x = plot_lim * 0.87
    na_y = plot_lim * 0.82
    na_r = plot_lim * 0.038
    ax.add_patch(Circle((na_x, na_y), na_r * 1.3,
                        color='#F7F9FC', alpha=0.85, zorder=18,
                        edgecolor='#5D8AA8', linewidth=1.2))
    ax.annotate('', xy=(na_x, na_y + na_r),
                xytext=(na_x, na_y - na_r * 0.3),
                arrowprops=dict(arrowstyle='->', color='white',
                                lw=2.0, mutation_scale=14), zorder=19)
    ax.text(na_x, na_y + na_r * 1.6, 'N',
            color='white', fontsize=12, fontweight='bold',
            ha='center', va='center', zorder=20)

    # 축척 바
    sb_x = -plot_lim * 0.96
    sb_y = -plot_lim * 0.93
    sb_len = round(plot_lim * 0.28 / 10) * 10
    sb_h  = plot_lim * 0.012
    ax.add_patch(Rectangle((sb_x, sb_y), sb_len, sb_h,
                           color='white', alpha=0.85, zorder=18))
    ax.add_patch(Rectangle((sb_x + sb_len/2, sb_y), sb_len/2, sb_h,
                           color='#333', alpha=0.85, zorder=19))
    for xi, lbl in [(sb_x, '0'), (sb_x + sb_len/2, f'{int(sb_len//2)}m'),
                    (sb_x + sb_len, f'{int(sb_len)}m')]:
        ax.text(xi, sb_y - sb_h * 1.8, lbl,
                color='#AABBC8', fontsize=8, ha='center', zorder=19)

    # 그리드 & 축
    ax.grid(True, alpha=0.06, color='#3A5070', linewidth=0.6)
    ax.tick_params(colors='#607D8B', labelsize=9)
    for sp in ax.spines.values():
        sp.set_color('#1E3A5F'); sp.set_linewidth(1.5)
    ax.set_xlabel('거리 (m)', fontsize=11, color='#607D8B')
    ax.set_ylabel('거리 (m)', fontsize=11, color='#607D8B')
    ax.set_title(
        f'KGS FP216 {pressure_label}  수소 충전소 위험 구역 통합 평면도\n'
        '100% 누출 최악 시나리오 기준',
        fontsize=14, fontweight='bold', color=C_TEXT, pad=15,
        path_effects=[pe.withStroke(linewidth=2, foreground=MAP_BG)])

    # 범례
    leg_items = [
        mpatches.Patch(fc=C_FATAL,   alpha=0.55, ec=C_FATAL,   lw=1.5,
                       label=f'열복사 사망  {r_fat:.0f}m  (≥37.5 kW/m²)'),
        mpatches.Patch(fc=C_INJURY,  alpha=0.55, ec=C_INJURY,  lw=1.5,
                       label=f'열복사 부상  {r_inj:.0f}m  (≥12.5 kW/m²)'),
        mpatches.Patch(fc=C_PAIN,    alpha=0.55, ec=C_PAIN,    lw=1.5,
                       label=f'열복사 통증  {r_pain:.0f}m  (≥4.7 kW/m²)'),
        Line2D([0],[0], color=C_OVERP_S, lw=2.2, ls='--',
               label=f'과압 구조물손상  {r_os:.0f}m'),
        Line2D([0],[0], color=C_OVERP_I, lw=2.2, ls='--',
               label=f'과압 부상  {r_oi:.0f}m'),
        Line2D([0],[0], color=C_SAFE, lw=2.2,
               label='KGS 법적 이격 경계 5m'),
        mpatches.Patch(fc='#1565C0', alpha=0.9, label='충전기 (누출원)'),
        mpatches.Patch(fc='#92400E', alpha=0.9, label='고압 저장 용기'),
        mpatches.Patch(fc='#7B1818', alpha=0.9, label='압축기실'),
        mpatches.Patch(fc='#145A32', alpha=0.9, label='제어실'),
    ]
    ax.legend(handles=leg_items, loc='lower right', fontsize=9.5,
              framealpha=0.93, facecolor='#ECEFF1', edgecolor='#1E3A5F',
              labelcolor=C_TEXT, title='◆ 범례', title_fontsize=10.5,
              borderpad=0.8, labelspacing=0.6)

    plt.tight_layout()
    out_path = os.path.join(output_dir, 'kr_station_layout.png')
    fig.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='#ECEFF1')
    plt.close(fig)
    return out_path


# ══════════════════════════════════════════════════════════════
# 설비 구간별 위험 기여도 + KGS FP216/FP217 비교 (QRA-SDOF 연계)
# ══════════════════════════════════════════════════════════════

# 손상단계(kr_state, 영문) → 한글 라벨 / 색상
_KR_SEG_STAGE_KR = {
    'intact': '탄성(무손상)', 'cracked': '균열',
    'partial': '부분파괴', 'collapsed': '붕괴기준 초과', '-': '-',
}
_KR_SEG_STAGE_COLOR = {
    'intact': '#2e7d32', 'cracked': '#f59e0b',
    'partial': '#ef6c00', 'collapsed': '#d32f2f', '-': '#667085',
}

# GUI LeakSourceType 대응 — 4개 설비를 각각 독립 누출원으로 분석
# 제조식(FP216)=압축기 포함 4개, 저장식(FP217)=압축기 제외 3개
_KR_EQUIP_FP216 = [
    ('compressor', '압축기'),
    ('storage', '저장탱크'),
    ('dispenser', '디스펜서'),
    ('vehicle', '차량\n(충전)'),
]
_KR_EQUIP_FP217 = [
    ('storage', '저장탱크'),
    ('dispenser', '디스펜서'),
    ('vehicle', '차량\n(충전)'),
]


_KR_COMPONENT_FALLBACK_EQUIPMENT = {
    # Components absent from the original four-equipment partition are
    # assigned to the most closely related process equipment.  The mapping is
    # explicit so GUI totals are never silently ignored.
    'flange': 'storage',
    'exchanger': 'storage',
    'vaporizer': 'storage',
    'arm': 'dispenser',
    'extra1': 'compressor',
    'extra2': 'dispenser',
}


def _allocate_equipment_component_counts(aggregate_counts):
    """Partition station totals among equipment while preserving the total.

    The existing Korean reference partition supplies the allocation weights.
    Integer largest-remainder allocation keeps the GUI's station total exact
    and reproduces the original reference case exactly.
    """
    from hyram.qra.kr_segment_risk import EQUIPMENT_DEFINITIONS

    equipment_keys = [key for key, _label in _KR_EQUIP_FP216]
    allocations = {key: {} for key in equipment_keys}
    for category, raw_total in dict(aggregate_counts or {}).items():
        total = max(0, int(math.ceil(float(raw_total or 0))))
        weights = [
            int(EQUIPMENT_DEFINITIONS[key]['component_counts'].get(category, 0))
            for key in equipment_keys
        ]
        weight_total = sum(weights)
        if weight_total <= 0:
            target = _KR_COMPONENT_FALLBACK_EQUIPMENT.get(
                category, 'dispenser')
            for key in equipment_keys:
                allocations[key][category] = total if key == target else 0
            continue

        exact = [total * weight / weight_total for weight in weights]
        assigned = [int(math.floor(value)) for value in exact]
        remainder = total - sum(assigned)
        order = sorted(
            range(len(equipment_keys)),
            key=lambda idx: (exact[idx] - assigned[idx], -idx),
            reverse=True,
        )
        for idx in order[:remainder]:
            assigned[idx] += 1
        for key, value in zip(equipment_keys, assigned):
            allocations[key][category] = value
    return allocations


def _allocate_fault_tree_overrides(ft_overrides, equip_list, equipment_counts,
                                   component_frequencies, failure_override=None):
    """Allocate a station-level annual-frequency override by source weight."""
    if not ft_overrides:
        return None
    equipment_keys = [key for key, _label in equip_list]
    result = {key: [None] * len(ft_overrides) for key in equipment_keys}
    frequencies = component_frequencies or {}
    for leak_index, station_override in enumerate(ft_overrides):
        if station_override is None:
            continue
        weights = []
        for key in equipment_keys:
            weight = 0.0
            for category, quantity in equipment_counts[key].items():
                per_component = frequencies.get(category)
                if per_component is not None and leak_index < len(per_component):
                    weight += int(quantity) * float(per_component[leak_index])
            if (leak_index == len(ft_overrides) - 1 and key == 'vehicle'
                    and failure_override is not None):
                weight += float(getattr(failure_override, 'freq_failure', 0.0))
            weights.append(weight)
        weight_total = sum(weights)
        if weight_total <= 0.0:
            weights = [1.0] * len(equipment_keys)
            weight_total = float(len(equipment_keys))
        for key, weight in zip(equipment_keys, weights):
            result[key][leak_index] = float(station_override) * weight / weight_total
    return result


def _explosion_frequency(qra_results):
    """HyRAM+ 이벤트트리의 Explosion 종료상태 연간빈도를 합산한다."""
    total = 0.0
    for leak_result in qra_results.get('leak_results', []):
        for event_result in leak_result.get('result_dicts', []):
            if event_result.get('key') == 'expl' or event_result.get('label') == 'Explosion':
                total += float(event_result.get('events', 0.0) or 0.0)
                break
    return total


def _kr_run_equipment_set(equip_list, pressure_type, kgs_code, wall_x, wall_width,
                          wall_height, wall_sdof_spec, operating_inputs,
                          kgs_site=None, wall_installed=True):
    """각 설비를 독립 누출원으로 보고 QRA→방호벽 폭발하중→SDOF 손상단계 산출.

    방호벽은 GUI 입력대로 각 누출원(설비)으로부터 wall_x 거리에 위치한다.
    """
    from hyram.qra.kr_segment_risk import run_kr_segment_analysis
    half_w = max(wall_width, 2.0) / 2.0
    wx = max(wall_x, 1.0)
    site = dict(kgs_site or {})
    wall = dict(site.get('wall', {}))
    wall.update({'x': wx, 'y_min': -half_w, 'y_max': half_w, 'height': wall_height})
    # 방호벽 위치에 수신점을 직접 배치 → 과압을 벽에서 바로 읽음(거리보정 artifact 제거)
    wall_locs = [[wx, 0.0, 1.0]]
    component_totals = operating_inputs.get('component_counts')
    equipment_counts = (
        _allocate_equipment_component_counts(component_totals)
        if component_totals is not None else None
    )
    equipment_overrides = None
    if equipment_counts is not None:
        equipment_overrides = _allocate_fault_tree_overrides(
            operating_inputs.get('ft_overrides'), equip_list,
            equipment_counts, operating_inputs.get('component_frequencies'),
            operating_inputs.get('failure_set_override'))
    forwarded_inputs = {
        key: value for key, value in operating_inputs.items()
        if key not in ('component_counts', 'ft_overrides')
    }
    design = {
        'locations': wall_locs,
        'occupant_counts': [1],
        'occupant_hours': [2000],
        'kgs_code': kgs_code,
        'capacity_nm3': site.get('capacity_nm3'),
        'processing_capacity_nm3': site.get('processing_capacity_nm3'),
        'distances': dict(site.get('distances', {})),
        **forwarded_inputs,
    }
    out = []
    for key, label in equip_list:
        equipment_design = dict(design)
        if equipment_counts is not None:
            equipment_design['component_counts'] = equipment_counts[key]
        if equipment_overrides is not None:
            equipment_design['ft_overrides'] = equipment_overrides[key]
        res = run_kr_segment_analysis(
            segment_key=key, station_type=pressure_type,
            design_variables=equipment_design,
            wall=wall, use_sdof=True,
            wall_sdof_spec=wall_sdof_spec, verbose=False,
            calculate_structural_response=wall_installed)
        qra = res['hyRAM_results']
        leak_freqs = [lk['frequency'] for lk in qra['leak_results']]
        sdof = (res.get('structural_response') or {}).get('per_leak_sdof', [])
        last = sdof[-1] if sdof else {}
        stage_key = last.get('kr_state', '-')   # 영문: intact/cracked/partial/collapsed
        out.append({
            'key': key, 'label': label.replace('\n', ''), 'plot_label': label,
            'total_freq': float(sum(leak_freqs)),
            'explosion_freq': _explosion_frequency(qra),
            'incident_overp_kpa': float(last.get('overp_pa', 0.0)) / 1e3,
            'incident_impulse_kpa_ms': float(last.get('impulse_pas', 0.0)),
            'reflected_overp_kpa': float(last.get('face_overp_pa', 0.0)) / 1e3,
            'reflected_impulse_kpa_ms': float(last.get('face_impulse_pas', 0.0)),
            'displacement_mm': float(last.get('displacement_mm', 0.0)),
            'mu_max': float(last.get('ductility', 0.0)),
            'theta_max': float(last.get('theta_deg', 0.0)),
            'Ru_kpa': float(last.get('Ru_kpa', 0.0)),
            'boundary_condition': last.get(
                'boundary_condition', 'fixed_base_free_top_cantilever'),
            'stage': stage_key,
            'kr_state': _KR_SEG_STAGE_KR.get(stage_key, stage_key),
        })
    return out


def generate_kr_segment_analysis(output_dir, wall_params=None, pressure_label='350bar',
                                 rel_params=None, kgs_site=None):
    """설비별(압축기·저장탱크·디스펜서·차량) 위험 기여도 + 방호벽 손상 판정.

    각 설비를 독립 누출원으로 보고, QRA로 산정된 폭발하중을 방호벽 SDOF
    구조응답과 연계하여 설비별 기여도·최대 과압·연성비(손상단계)를 산출한다.
    방호벽은 GUI 입력(누출원으로부터 거리 wall_x, 폭·높이·두께)을 그대로 사용.
    반환: {'segment_contribution': path, 'fp_comparison': path}
    """
    wp = wall_params or {}
    pressure_type = '700bar' if str(pressure_label).startswith('700') else '350bar'
    kgs_site = dict(kgs_site or build_kgs_site_input(rel_params, wp))
    selected_code = str(kgs_site.get('kgs_code', 'FP216')).upper()
    wall_installed = bool(
        dict(kgs_site.get('wall', {})).get('installed', True))
    wall_sdof_spec = {
        'thickness_m': float(wp.get('thickness', 0.20)),
        'height_m':    float(wp.get('height', 2.0)),
        'fc_mpa':      float(wp.get('fc_mpa', wp.get('concrete_fc', 24.0))),
        'rho_pct':     float(wp.get('rebar_ratio', 0.1534)),
        'fy_mpa':      float(wp.get('rebar_fy_mpa', wp.get('rebar_fy', 400.0))),
    }
    wall_x = float(wp.get('x', 100.0))
    wall_w = float(wp.get('width', 100.0))
    wall_h = wall_sdof_spec['height_m']
    operating_inputs = {
        'rel_pres': _required_input(rel_params, 'rel_p', '설비별 위험기여도'),
        'rel_temp': _required_input(rel_params, 'rel_t', '설비별 위험기여도'),
        'pipe_inner_diam': _required_input(rel_params, 'pipe_d', '설비별 위험기여도'),
        'amb_temp': _required_input(rel_params, 'amb_t', '설비별 위험기여도'),
        'amb_pres': _required_input(rel_params, 'amb_p', '설비별 위험기여도'),
        'rel_species': rel_params.get('rel_species', 'h2'),
        'rel_phase': rel_params.get('rel_phase'),
        'rel_humid': _required_input(rel_params, 'rel_humid', '설비별 위험기여도'),
        'discharge_coeff': float(rel_params.get('discharge', 1.0)),
        'detection_credit': float(rel_params.get('detection_credit', 0.9)),
        'overp_method': rel_params.get('overp_method', 'bst'),
        'tnt_factor': float(rel_params.get('tnt_factor', 0.03)),
        'bst_flame_speed': float(rel_params.get('bst_flame_speed', 0.35)),
        'ign_probs': rel_params.get('ign_probs'),
        'probit_thermal_id': rel_params.get('probit_thermal_id', 'eise'),
        'exposure_time': float(rel_params.get('exposure_time', 30.0)),
        'probit_overp_id': rel_params.get('probit_overp_id', 'head'),
        'nozzle_model': rel_params.get('nozzle_model', 'yuce'),
        'rel_angle': float(rel_params.get('rel_angle', 0.0)),
        'mass_flow_rates': rel_params.get('mass_flow_rates'),
        'ft_overrides': rel_params.get('ft_overrides'),
        'component_counts': rel_params.get('component_counts'),
        'component_frequencies': rel_params.get('component_frequencies'),
        'failure_set_override': rel_params.get('failure_set_override'),
    }
    # 제조식(FP216)=압축기 포함 4설비, 저장식(FP217)=압축기 제외 3설비
    fp216 = _kr_run_equipment_set(
        _KR_EQUIP_FP216, pressure_type, 'FP216', wall_x, wall_w, wall_h,
        wall_sdof_spec, operating_inputs, {**kgs_site, 'kgs_code': 'FP216'},
        wall_installed=wall_installed)
    fp217 = _kr_run_equipment_set(
        _KR_EQUIP_FP217, pressure_type, 'FP217', wall_x, wall_w, wall_h,
        wall_sdof_spec, operating_inputs, {**kgs_site, 'kgs_code': 'FP217'},
        wall_installed=wall_installed)
    selected = fp217 if selected_code == 'FP217' else fp216
    Ru = selected[0]['Ru_kpa'] if selected else 29.9
    paths = {}
    paths['segment_contribution'] = _kr_plot_segment_contribution(
        selected, Ru, output_dir, wall_sdof_spec, wall_x, selected_code,
        wall_installed=wall_installed)
    paths['fp_comparison'] = _kr_plot_fp_comparison(
        fp216, fp217, Ru, output_dir, wall_installed=wall_installed)
    paths['equipment_structural_results'] = None
    paths['wall_structural_sensitivity'] = None
    paths['wall_structural_sensitivity_data'] = None
    if wall_installed:
        paths['equipment_structural_results'] = _kr_plot_equipment_structural_table(
            selected, output_dir, selected_code, wall_x)
    if wall_installed and selected:
        reference = max(selected, key=lambda item: item['explosion_freq'])
        sensitivity_path, sensitivity_data = _kr_structural_sensitivity(
            output_dir, reference, pressure_type, selected_code, wall_x,
            wall_w, wall_h, wall_sdof_spec, operating_inputs, kgs_site)
        paths['wall_structural_sensitivity'] = sensitivity_path
        paths['wall_structural_sensitivity_data'] = sensitivity_data
    paths['selected_code'] = selected_code
    paths['selected_data'] = selected
    paths['fp216_data'] = fp216
    paths['fp217_data'] = fp217
    return paths


def _kr_plot_segment_contribution(equipment, Ru, output_dir, spec, wall_x=100.0,
                                  kgs_code='FP216', wall_installed=True):
    """Plot frequency contributions and damage in physically separate panels."""
    _set_publication_rc()
    equipment = _ordered_equipment(equipment)
    labels = [_equipment_display_name(item['key']) for item in equipment]
    leak_freqs = [float(item['total_freq']) for item in equipment]
    explosion_freqs = [float(item['explosion_freq']) for item in equipment]
    leak_total = sum(leak_freqs) or 1.0
    explosion_total = sum(explosion_freqs) or 1.0
    leak_pct = [value / leak_total * 100.0 for value in leak_freqs]
    explosion_pct = [value / explosion_total * 100.0 for value in explosion_freqs]
    y = np.arange(len(labels), dtype=float)

    fig = plt.figure(figsize=(10.8, 4.3))
    layout = fig.add_gridspec(1, 2, width_ratios=[2.15, 1.0], wspace=0.28)
    risk_ax = fig.add_subplot(layout[0, 0])
    damage_ax = fig.add_subplot(layout[0, 1])

    risk_ax.hlines(y - 0.12, 0.0, leak_pct, colors='black', linewidth=0.8)
    risk_ax.hlines(y + 0.12, 0.0, explosion_pct, colors='#666666',
                   linewidth=0.8, linestyles='--')
    risk_ax.plot(leak_pct, y - 0.12, linestyle='None', marker='o',
                 markersize=5.2, markerfacecolor='black', markeredgecolor='black',
                 label='Leak frequency contribution')
    risk_ax.plot(explosion_pct, y + 0.12, linestyle='None', marker='s',
                 markersize=5.0, markerfacecolor='white', markeredgecolor='black',
                 label='Explosion frequency contribution')
    for ypos, leak_value, explosion_value in zip(y, leak_pct, explosion_pct):
        risk_ax.text(min(leak_value + 1.2, 103.5), ypos - 0.12,
                     f'{leak_value:.1f}%', va='center', ha='left', fontsize=7.7)
        risk_ax.text(min(explosion_value + 1.2, 103.5), ypos + 0.12,
                     f'{explosion_value:.1f}%', va='center', ha='left', fontsize=7.7)
    risk_ax.set_yticks(y)
    risk_ax.set_yticklabels(labels)
    risk_ax.invert_yaxis()
    risk_ax.set_xlabel('Contribution (%)')
    risk_ax.set_title('(a) Equipment risk contribution', fontsize=9.5,
                      fontweight='bold', pad=7)
    format_percentage_axis(risk_ax)
    apply_publication_style(risk_ax)
    risk_ax.legend(loc='lower right', frameon=False, fontsize=7.7)

    damage_ax.axis('off')
    damage_ax.set_title('(b) Barrier structural damage', fontsize=9.5,
                        fontweight='bold', pad=7)
    damage_rows = [
        [label, (str(item.get('kr_state', 'N/A')) if wall_installed else 'N/A')]
        for label, item in zip(labels, equipment)
    ]
    damage_table = damage_ax.table(
        cellText=damage_rows, colLabels=['Equipment', 'Damage state'],
        colWidths=[0.47, 0.53], cellLoc='center', colLoc='center',
        bbox=[0.0, 0.18, 1.0, 0.64])
    damage_table.set_fontsize(8.0)
    style_publication_table(damage_table)
    note = (
        f'KGS {kgs_code}; wall distance = {wall_x:g} m; '
        f't = {spec["thickness_m"]:.2f} m'
        if wall_installed else f'KGS {kgs_code}; barrier not installed')
    fig.text(0.5, 0.02, note, ha='center', va='bottom', fontsize=8.0)
    fig.subplots_adjust(left=0.12, right=0.99, top=0.90, bottom=0.15)
    return save_publication_figure(
        fig, output_dir, 'kr_segment_contribution.png')


def _kr_plot_equipment_structural_table(equipment, output_dir, kgs_code, wall_x):
    """설비별 100 % 누출의 반사하중과 공식 구조응답을 표로 제시한다."""
    _set_publication_rc()
    equipment = _ordered_equipment(equipment)
    columns = [
        'Equipment', 'Incident overpressure\n(kPa)',
        'Reflected overpressure\n(kPa)', 'Reflected impulse\n(kPa·ms)',
        'Maximum displacement\n(mm)', 'Rotation angle\n(°)', 'Damage state',
    ]
    rows = []
    for item in equipment:
        theta_text = '>5.00' if item['theta_max'] >= 5.0 else f"{item['theta_max']:.2f}"
        rows.append([
            _equipment_display_name(item['key']),
            f"{item['incident_overp_kpa']:.1f}",
            f"{item['reflected_overp_kpa']:.1f}",
            f"{item['reflected_impulse_kpa_ms']:.1f}",
            f"{item['displacement_mm']:.2f}", theta_text, item['kr_state'],
        ])

    fig_h = max(3.1, 1.55 + 0.55 * len(rows))
    fig, ax = plt.subplots(figsize=(11.7, fig_h))
    ax.axis('off')
    ax.text(0.0, 0.98,
            f'KGS {kgs_code}; full-bore release; wall distance = {wall_x:g} m; '
            'fixed-base/free-top cantilever',
            transform=ax.transAxes, ha='left', va='top', fontsize=8.5)
    table = ax.table(cellText=rows, colLabels=columns, cellLoc='center',
                     colLoc='center', loc='center', bbox=[0.0, 0.20, 1.0, 0.63],
                     colWidths=[0.12, 0.14, 0.14, 0.15, 0.14, 0.11, 0.20])
    table.set_fontsize(7.8)
    style_publication_table(
        table, result_col=6, statuses=[item['stage'] for item in equipment])
    ax.text(0.5, 0.055,
            'Display rounding only. Rotation angles exceeding the 5° collapse '
            'criterion are shown as >5.00°; internal values are unchanged.',
            transform=ax.transAxes, ha='center', va='bottom', fontsize=7.8)
    return save_publication_figure(
        fig, output_dir, 'kr_equipment_structural_results.png')


def _kr_structural_sensitivity(output_dir, reference_item, pressure_type,
                               kgs_code, wall_x, wall_width, wall_height,
                               wall_sdof_spec, operating_inputs, kgs_site):
    """이격거리·두께·철근비를 동일한 캔틸레버 SDOF 식으로 평가한다."""
    from hyram.qra.kr_segment_risk import (
        classify_wall_damage_sdof, run_kr_segment_analysis,
    )

    distance_values = sorted({5.0, 8.0, 10.0, 13.0, 15.0, 18.0,
                              20.0, 25.0, 30.0, float(wall_x)})
    half_w = max(float(wall_width), 2.0) / 2.0
    wall = dict((kgs_site or {}).get('wall', {}))
    wall.update({'x': float(wall_x), 'y_min': -half_w, 'y_max': half_w,
                 'height': float(wall_height)})
    distance_locations = [[value, 0.0, 1.0] for value in distance_values]
    # The sensitivity run represents the selected reference equipment, so use
    # the same equipment-level share of the GUI station totals as the main
    # structural-result run.  Passing the station total here would silently
    # give one equipment every component and every fault-tree override.
    component_totals = operating_inputs.get('component_counts')
    forwarded_inputs = {
        key: value for key, value in operating_inputs.items()
        if key not in ('component_counts', 'ft_overrides')
    }
    if component_totals is not None:
        equipment_counts = _allocate_equipment_component_counts(
            component_totals)
        reference_key = reference_item['key']
        forwarded_inputs['component_counts'] = equipment_counts[reference_key]
        equipment_list = (
            _KR_EQUIP_FP217 if str(kgs_code).upper() == 'FP217'
            else _KR_EQUIP_FP216
        )
        equipment_overrides = _allocate_fault_tree_overrides(
            operating_inputs.get('ft_overrides'), equipment_list,
            equipment_counts, operating_inputs.get('component_frequencies'),
            operating_inputs.get('failure_set_override'))
        if equipment_overrides is not None:
            forwarded_inputs['ft_overrides'] = equipment_overrides[reference_key]
    elif operating_inputs.get('ft_overrides') is not None:
        # Backward-compatible path for callers without GUI component totals.
        forwarded_inputs['ft_overrides'] = operating_inputs['ft_overrides']
    design = {
        'locations': distance_locations,
        'occupant_counts': [1] * len(distance_values),
        'occupant_hours': [2000] * len(distance_values),
        'kgs_code': kgs_code,
        'capacity_nm3': (kgs_site or {}).get('capacity_nm3'),
        'processing_capacity_nm3': (kgs_site or {}).get('processing_capacity_nm3'),
        'distances': dict((kgs_site or {}).get('distances', {})),
        **forwarded_inputs,
    }
    distance_result = run_kr_segment_analysis(
        segment_key=reference_item['key'], station_type=pressure_type,
        design_variables=design, wall=wall, use_sdof=True,
        wall_sdof_spec=wall_sdof_spec, verbose=False)
    qra = distance_result['hyRAM_results']
    overps = np.asarray(qra['position_overps'], dtype=float)
    impulses = np.asarray(qra['position_impulses'], dtype=float)

    def evaluate(incident_overp_pa, incident_impulse_pas, spec):
        result = classify_wall_damage_sdof(
            incident_overp_pa, incident_impulse_pas, wall_spec=spec,
            wall_height_m=wall_height, wall_width_m=wall_width)
        return {
            'theta_deg': float(result['theta_deg']),
            'displacement_mm': float(result['displacement_mm']),
            'stage': result['kr_state'],
            'stage_label': _KR_SEG_STAGE_KR.get(result['kr_state'], result['kr_state']),
            'reflected_overp_kpa': float(result['face_overp_pa']) / 1e3,
            'reflected_impulse_kpa_ms': float(result['face_impulse_pas']),
        }

    distance_cases = []
    for idx, value in enumerate(distance_values):
        case = evaluate(float(overps[idx, -1]), float(impulses[idx, -1]),
                        dict(wall_sdof_spec))
        distance_cases.append({'value': value, **case})

    base_overp_pa = reference_item['incident_overp_kpa'] * 1e3
    base_impulse_pas = reference_item['incident_impulse_kpa_ms']
    thickness_values = sorted({0.20, 0.25, 0.30, 0.35, 0.40,
                               float(wall_sdof_spec['thickness_m'])})
    thickness_cases = []
    for value in thickness_values:
        spec = dict(wall_sdof_spec, thickness_m=value)
        thickness_cases.append({'value': value,
                                **evaluate(base_overp_pa, base_impulse_pas, spec)})

    rho_values = sorted({0.1534, 0.30, 0.50, 0.75, 1.00,
                         float(wall_sdof_spec['rho_pct'])})
    rho_cases = []
    for value in rho_values:
        spec = dict(wall_sdof_spec, rho_pct=value)
        rho_cases.append({'value': value,
                          **evaluate(base_overp_pa, base_impulse_pas, spec)})

    _set_publication_rc()
    datasets = [
        ('(a) Distance sensitivity', 'Distance (m)', distance_cases, 1.0),
        ('(b) Wall thickness sensitivity', 'Wall thickness (mm)',
         thickness_cases, 1000.0),
        ('(c) Reinforcement-ratio sensitivity',
         'Reinforcement ratio, ρ (%)', rho_cases, 1.0),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(11.7, 4.1))
    for ax, (panel_title, xlabel, cases, x_scale) in zip(axes, datasets):
        xs = [float(case['value']) * x_scale for case in cases]
        theta_values = [float(case['theta_deg']) for case in cases]
        ax.plot(xs, theta_values, color='black', linewidth=1.0,
                linestyle='-', marker='o', markersize=4.3,
                markerfacecolor='white', markeredgecolor='black',
                label='Rotation angle')
        ax.axhline(2.0, color='#555555', linestyle='-.', linewidth=0.9,
                   label='Partial damage criterion (2°)')
        ax.axhline(5.0, color='black', linestyle='--', linewidth=0.9,
                   label='Collapse criterion (5°)')
        ax.set_title(panel_title, fontsize=9.3, fontweight='bold', pad=7)
        ax.set_xlabel(xlabel)
        ax.set_ylabel('Rotation angle, θ (°)')
        ax.margins(x=0.06, y=0.10)
        apply_publication_style(ax)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc='lower center', ncol=3, frameon=False,
               fontsize=7.6, bbox_to_anchor=(0.5, 0.01))
    fig.text(0.5, 0.985,
             f'{_equipment_display_name(reference_item["key"])} full-bore '
             f'release; KGS {kgs_code}; fixed-base/free-top cantilever',
             ha='center', va='top', fontsize=8.1)
    fig.subplots_adjust(left=0.075, right=0.99, top=0.88, bottom=0.24,
                        wspace=0.34)
    out = save_publication_figure(
        fig, output_dir, 'kr_wall_structural_sensitivity.png')
    return out, {
        'reference_equipment': reference_item['key'],
        'boundary_condition': 'fixed_base_free_top_cantilever',
        'distance': distance_cases,
        'thickness': thickness_cases,
        'rebar_ratio': rho_cases,
    }


def _kr_plot_fp_comparison(fp216, fp217, Ru, output_dir, wall_installed=True):
    """Compare four unlike quantities in four independent-axis panels."""
    _set_publication_rc()
    order = [key for key, _ in _PUBLICATION_EQUIPMENT_ORDER]
    segs = [label for _, label in _PUBLICATION_EQUIPMENT_ORDER]
    f216_map = {s['key']: s for s in fp216}
    f217_map = {s['key']: s for s in fp217}
    f216 = [f216_map.get(k, {}).get('total_freq', 0.0) for k in order]
    f217 = [f217_map.get(k, {}).get('total_freq', 0.0) for k in order]
    e216 = [f216_map.get(k, {}).get('explosion_freq', 0.0) for k in order]
    e217 = [f217_map.get(k, {}).get('explosion_freq', 0.0) for k in order]
    p216 = [f216_map.get(k, {}).get('reflected_overp_kpa', 0.0) for k in order]
    p217 = [f217_map.get(k, {}).get('reflected_overp_kpa', 0.0) for k in order]
    m216 = [f216_map.get(k, {}).get('theta_max', 0.0) for k in order]
    m217 = [f217_map.get(k, {}).get('theta_max', 0.0) for k in order]
    x = np.arange(len(order), dtype=float)
    width = 0.36
    fig, axes = plt.subplots(2, 2, figsize=(11.7, 7.1))

    def grouped_bars(ax, values216, values217):
        bars216 = ax.bar(x - width / 2, values216, width,
                         label='FP216 (manufacturing)', facecolor='black',
                         edgecolor='black', linewidth=0.7)
        bars217 = ax.bar(x + width / 2, values217, width,
                         label='FP217 (storage)', facecolor='white',
                         edgecolor='black', linewidth=0.7, hatch='////')
        ax.set_xticks(x)
        ax.set_xticklabels(segs, rotation=0)
        apply_publication_style(ax)
        return bars216, bars217

    def set_log_frequency_axis(ax, values):
        positive = [float(value) for value in values if float(value) > 0.0]
        if positive:
            ax.set_yscale('log')
            ax.set_ylim(min(positive) * 0.45, max(positive) * 2.8)
            format_scientific_axis(ax, logarithmic=True)

    ax = axes[0, 0]
    series_bars = grouped_bars(ax, f216, f217)
    set_log_frequency_axis(ax, f216 + f217)
    ax.set_title('(a) Leak frequency', fontsize=9.5, fontweight='bold', pad=7)
    ax.set_ylabel('Leak frequency (/yr)')

    ax = axes[0, 1]
    grouped_bars(ax, e216, e217)
    set_log_frequency_axis(ax, e216 + e217)
    ax.set_title('(b) Explosion frequency', fontsize=9.5,
                 fontweight='bold', pad=7)
    ax.set_ylabel('Explosion frequency (/yr)')

    ax = axes[1, 0]
    ax.set_title('(c) Reflected overpressure', fontsize=9.5,
                 fontweight='bold', pad=7)
    ax.set_ylabel('Reflected overpressure (kPa)')
    if wall_installed:
        grouped_bars(ax, p216, p217)
    else:
        ax.set_xticks(x)
        ax.set_xticklabels(segs)
        apply_publication_style(ax)
        ax.text(0.5, 0.5, 'N/A — barrier not installed', transform=ax.transAxes,
                ha='center', va='center', fontsize=9)

    ax = axes[1, 1]
    ax.set_title('(d) Rotation angle', fontsize=9.5, fontweight='bold', pad=7)
    ax.set_ylabel('Rotation angle (°)')
    if wall_installed:
        grouped_bars(ax, m216, m217)
        ax.axhline(2.0, color='#555555', linestyle='-.', linewidth=0.9,
                   label='Partial damage criterion (2°)')
        ax.axhline(5.0, color='black', linestyle='--', linewidth=0.9,
                   label='Collapse criterion (5°)')
    else:
        ax.set_xticks(x)
        ax.set_xticklabels(segs)
        apply_publication_style(ax)
        ax.text(0.5, 0.5, 'N/A — barrier not installed', transform=ax.transAxes,
                ha='center', va='center', fontsize=9)

    fig.legend([series_bars[0][0], series_bars[1][0]],
               ['FP216 (manufacturing)', 'FP217 (storage)'],
               loc='upper center', ncol=2, frameon=False, fontsize=7.8,
               bbox_to_anchor=(0.5, 0.995))
    if wall_installed:
        threshold_handles = [
            Line2D([0], [0], color='#555555', linestyle='-.', linewidth=0.9),
            Line2D([0], [0], color='black', linestyle='--', linewidth=0.9),
        ]
        fig.legend(threshold_handles,
                   ['Partial damage criterion (2°)', 'Collapse criterion (5°)'],
                   loc='lower center', ncol=2, frameon=False, fontsize=7.5,
                   bbox_to_anchor=(0.5, 0.002))
    fig.subplots_adjust(left=0.085, right=0.99, top=0.91, bottom=0.13,
                        hspace=0.36, wspace=0.28)
    return save_publication_figure(
        fig, output_dir, 'kr_fp216_fp217.png')


# ══════════════════════════════════════════════════════════════
# 통합 호출 함수
# ══════════════════════════════════════════════════════════════

def generate_all_kr_plots(analysis_dict, locations, output_dir, rel_params=None):
    paths = {}

    if rel_params is not None:
        h2_pres = rel_params.get('h2_pressure', 'bar350')
        pressure_label = '700bar' if h2_pres == 'bar700' else '350bar'
    else:
        pressure_label = '350bar'

    leak_results = analysis_dict.get('leak_results', [])
    pos_qrads    = np.array(analysis_dict.get('position_qrads', []))
    pos_overps   = np.array(analysis_dict.get('position_overps', []))
    loc_x        = np.array([loc[0] for loc in locations], dtype=float)

    thermal_radii, overp_radii, leak_freqs = [], [], []
    for i, lr in enumerate(leak_results):
        leak_freqs.append(lr.get('frequency', 0.0))
        if rel_params is not None:
            tr = _calc_thermal_radii_physics(rel_params, i)
        else:
            if pos_qrads.size > 0 and i < pos_qrads.shape[1]:
                qrad = pos_qrads[:, i]
                tr = {k: _find_radius(loc_x, qrad, v) for k, v in THERMAL_THRESHOLDS.items()}
            else:
                tr = {'fatality': 0.0, 'injury': 0.0, 'pain': 0.0}
        thermal_radii.append(tr)
        # 과압 반경: rel_params 있으면 누출원 기준 물리 계산, 없으면 작업자 위치 기반 폴백
        if rel_params is not None:
            or_ = _calc_overp_radii_physics(rel_params, i)
        else:
            or_ = _calc_overp_radii_qra(
                pos_overps if pos_overps.size > 0 else None, loc_x, i)
        overp_radii.append(or_)

    # 논문 방법론/검증 결과에 사용하지 않는 장식성 위험구역 이미지는
    # 결과 폴더에도 남지 않도록 생성 단계부터 건너뛴다.
    paths['concentric'] = None

    # 제트화염 비교도 — 결과 화면에서 제거됨 (생성 건너뜀)
    paths['flame_comparison'] = None

    # 폭발(과압) 위험 구역 비교도 — 결과 화면에서 제거됨 (생성 건너뜀)
    paths['explosion_comparison'] = None

    # 충전소 배치 파라미터 (GUI 입력값 → 시각화에 반영)
    station_params = None
    if rel_params is not None:
        station_params = {
            'station_storage_x':   rel_params.get('station_storage_x',   24.0),
            'station_dispenser_x': rel_params.get('station_dispenser_x', 48.0),
            'station_vehicle_x':   rel_params.get('station_vehicle_x',   62.0),
            'leak_source':         rel_params.get('leak_source',         'dispenser'),
        }

    # 통합 배치 위험영역 그림은 논문 재현 결과에서 사용하지 않는다.
    paths['station_layout'] = None

    # 화염 윤곽도 — 결과 화면에서 제거됨 (생성 건너뜀)
    paths['flame_contour'] = None

    wall_params = None
    if rel_params is not None:
        wall_params = {
            'x':             rel_params.get('wall_x',             100.0),
            'width':         rel_params.get('wall_width',         100.0),
            'height':        rel_params.get('wall_height',          2.0),
            'thickness':     rel_params.get('wall_thickness',      0.20),
            'concrete_fc':   rel_params.get('wall_concrete_fc',    24.0),
            'fc_mpa':        rel_params.get('wall_concrete_fc',    24.0),  # SDOF 호환
            'concrete_ft':   rel_params.get('wall_concrete_ft',    None),
            'concrete_fr':   rel_params.get('wall_concrete_fr',    None),
            'concrete_fv':   rel_params.get('wall_concrete_fv',    None),
            'mix_cement':    rel_params.get('wall_mix_cement',    350.0),
            'mix_water':     rel_params.get('wall_mix_water',     175.0),
            'mix_sand':      rel_params.get('wall_mix_sand',      700.0),
            'mix_gravel':    rel_params.get('wall_mix_gravel',   1050.0),
            'rebar_ratio':   rel_params.get('wall_rebar_ratio', 0.1534),
            'rebar_fy':      rel_params.get('wall_rebar_fy',     400.0),
            'rebar_fy_mpa':  rel_params.get('wall_rebar_fy',     400.0),  # SDOF 호환
        }

    # GUI에서 선택한 FP216/FP217과 입력한 이격거리·방호벽 제원을
    # 조항별 KGS 판정기에 전달한다.
    kgs_site = build_kgs_site_input(rel_params, wall_params)
    kgs_compliance = evaluate_kgs_compliance(
        kgs_site, kgs_code=kgs_site.get('kgs_code'))
    paths['kgs_compliance_data'] = kgs_compliance
    try:
        paths['kgs_compliance'] = generate_kgs_compliance_report(
            kgs_compliance, output_dir)
    except Exception as e:
        log.warning(f'KGS 조항별 판정표 생성 실패: {e}')
        paths['kgs_compliance'] = None

    # 누출크기별 과압 영향반경 대시보드는 결과 화면/폴더에서 제거한다.
    paths['blast_overpressure_scenario'] = None

    # 과압 임계값과 도식적 손상형상을 사용하던 구형 구조결과는 제거하였다.
    paths['blast_wall_destruction'] = None
    paths['blast_explosion_wall_scenario'] = None

    # BLEVE/탱크파열/밀폐공간 누적의 극한 시나리오 그림은 본 논문의
    # QRA-SDOF 검증 범위가 아니므로 생성하지 않는다.
    paths['extreme_explosion_scenarios'] = None

    # PLL 기여도 차트 — 결과 화면에서 제거됨 (생성 건너뜀)
    paths['pll_contribution'] = None

    # 안전 이격 거리 판정표 — 결과 화면에서 제거됨 (생성 건너뜀)
    paths['safety_distance_table'] = None

    # 분석 결과 해석 카드(PLL/FAR/AIR) — 결과 화면에서 제거됨 (생성 건너뜀)
    paths['interpretation'] = None

    paths['blast_wall_interpretation'] = None

    # 설비 구간별 위험 기여도 + KGS FP216/FP217 비교 (QRA-SDOF 연계)
    try:
        seg_paths = generate_kr_segment_analysis(
            output_dir, wall_params=wall_params, pressure_label=pressure_label,
            rel_params=rel_params, kgs_site=kgs_site)
        paths['segment_contribution'] = seg_paths.get('segment_contribution')
        paths['fp_comparison'] = seg_paths.get('fp_comparison')
        paths['equipment_structural_results'] = seg_paths.get(
            'equipment_structural_results')
        paths['wall_structural_sensitivity'] = seg_paths.get(
            'wall_structural_sensitivity')
        paths['wall_structural_sensitivity_data'] = seg_paths.get(
            'wall_structural_sensitivity_data')
        paths['equipment_contribution_data'] = {
            'selected_code': seg_paths.get('selected_code'),
            'selected': seg_paths.get('selected_data', []),
            'fp216': seg_paths.get('fp216_data', []),
            'fp217': seg_paths.get('fp217_data', []),
        }
    except Exception as e:
        import traceback
        log.warning(f'설비 구간별 분석 실패: {e}\n{traceback.format_exc()}')
        print(f'[KR-VIZ] 설비 구간별 분석 실패: {e}')
        paths['segment_contribution'] = None
        paths['fp_comparison'] = None
        paths['equipment_structural_results'] = None
        paths['wall_structural_sensitivity'] = None
        paths['wall_structural_sensitivity_data'] = None
        paths['equipment_contribution_data'] = None

    # SDOF 시간이력: 결과 화면에서 제거
    paths['sdof_time_history'] = None

    # 발표/보고서용 기본 출력 스타일: 장식적인 대시보드 대신 공학 보고서형 이미지로 덮어쓰기
    try:
        _replace_with_clean_report_style(
            paths, analysis_dict, thermal_radii, overp_radii, leak_freqs,
            output_dir, wall_params=wall_params, pressure_label=pressure_label,
            station_params=station_params)
    except Exception as e:
        import traceback
        log.warning(f'KR clean report style overwrite failed: {e}\n{traceback.format_exc()}')

    # 실행별 논문 이미지 보관은 qra_analyses가
    # ~/Desktop/HyRAM-KR 수정/결과 이미지 아래에 한 번만 수행한다.
    # 구형 ~/Desktop/hyram-kr/kr_visualizations 중복 저장은 호출하지 않는다.

    return paths


def _replace_with_clean_report_style(paths, analysis_dict, thermal_radii, overp_radii,
                                     leak_freqs, output_dir, wall_params=None,
                                     pressure_label='350bar', station_params=None):
    """Retained compatibility hook; no additional default images are emitted."""
    os.makedirs(output_dir, exist_ok=True)
    _set_clean_report_rc()

    # All five publication figures are saved by their dedicated generators.
    # Keeping this dictionary empty prevents legacy dashboard PNGs from being
    # reintroduced into the default result folder.
    clean_generators = {}

    for key, generator in clean_generators.items():
        try:
            paths[key] = generator()
        except Exception as e:
            log.warning(f'clean style image failed for {key}: {e}')


def _set_clean_report_rc():
    matplotlib.rcParams.update({
        'font.family': ['Malgun Gothic', 'DejaVu Sans'],
        'axes.unicode_minus': False,
        'figure.dpi': 180,
        'savefig.dpi': 260,
        'font.size': 9,
        'axes.facecolor': 'white',
        'figure.facecolor': 'white',
        'axes.edgecolor': '#9aa4af',
        'axes.linewidth': 0.9,
        'axes.grid': True,
        'grid.color': '#d7dde3',
        'grid.linewidth': 0.55,
        'grid.alpha': 0.70,
        'xtick.color': '#667085',
        'ytick.color': '#667085',
        'text.color': '#1f2933',
    })


_CL_INK = '#1f2933'
_CL_MUTED = '#667085'
_CL_GRID = '#d7dde3'
_CL_WALL = '#4b5563'
_CL_SAFE = '#2e7d32'
_CL_WARN = '#f59e0b'
_CL_RISK = '#d32f2f'
_CL_ORANGE = '#ef6c00'
_CL_BLUE = '#2563eb'
_CL_STEEL = '#607d8b'

_KR_IMAGE_FILENAMES = {
    'kr_concentric_zones.png': '01_열복사_과압_위험구역.png',
    'kr_station_layout.png': '02_충전소_배치와_위험영역.png',
    'kr_blast_overpressure_scenario.png': '03_누출크기별_과압영향반경.png',
    'kr_extreme_explosion_scenarios.png': '06_극한폭발_시나리오_비교.png',
    'kr_extreme_fire_scenarios.png':      '06b_극한화재_시나리오_비교.png',
    'kr_interpretation.png': '08_KGS_KOSHA_적합성_요약.png',
    'kr_flame_comparison.png': '열복사_시나리오_비교.png',
    'kr_explosion_comparison.png': '폭발_시나리오_비교.png',
    'kr_flame_contour.png': '열복사_등고선.png',
    'kr_pll_contribution.png': 'PLL_기여도.png',
    'kr_safety_distance_table.png': '안전거리_요약표.png',
    'kr_equipment_structural_results.png': '설비별_캔틸레버_구조응답표.png',
    'kr_wall_structural_sensitivity.png': '방호벽_이격거리_두께_철근비_민감도.png',
}


def _clean_save(fig, output_dir, filename):
    filename = _KR_IMAGE_FILENAMES.get(filename, filename)
    out_path = os.path.join(output_dir, filename)
    fig.savefig(out_path, bbox_inches='tight', facecolor='white')
    plt.close(fig)
    return out_path


def _clean_max_radius(radii, key='pain', default=30.0):
    vals = []
    for item in radii or []:
        if isinstance(item, dict):
            vals.extend(float(v or 0.0) for v in item.values())
    return max(vals + [default])


def _clean_axes(ax, title, xlim=(-10, 80), ylim=(-35, 35)):
    ax.set_title(title, fontweight='bold', color=_CL_INK, pad=10)
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_aspect('equal', adjustable='box')
    ax.set_xlabel('Distance from release point (m)', color=_CL_MUTED)
    ax.set_ylabel('Lateral distance (m)', color=_CL_MUTED)
    ax.grid(True)
    for spine in ax.spines.values():
        spine.set_color('#9aa4af')


def _draw_clean_station(ax, show_labels=True, station_params=None, x_span=None):
    """충전소 구성요소를 ax에 그림. x_span을 넘기면 박스·라벨이 플롯 규격에 맞게 자동 스케일됨.

    station_params keys (모두 압축기=0m 기준):
        station_storage_x   : 저장탱크 위치 (기본 24m)
        station_dispenser_x : 디스펜서 위치 (기본 48m)
        station_vehicle_x   : 차량 위치    (기본 62m)
    x_span : 플롯 x 전체 범위(m). None이면 기본값 사용.
    """
    sp = station_params or {}
    x_storage   = float(sp.get('station_storage_x',   24.0))
    x_dispenser = float(sp.get('station_dispenser_x', 48.0))
    x_vehicle   = float(sp.get('station_vehicle_x',   62.0))

    parts = [
        ('Compressor', 0),
        ('Storage',    x_storage),
        ('Dispenser',  x_dispenser),
        ('Vehicle',    x_vehicle),
    ]

    # ── 실제 컴포넌트 간격 계산 ──────────────────────────────────────
    xs_raw      = [x for _, x in parts]
    all_gaps    = [abs(xs_raw[i + 1] - xs_raw[i]) for i in range(len(xs_raw) - 1)]
    nz_gaps     = [g for g in all_gaps if g > 0.01]        # 같은 위치 제외
    actual_min_gap = min(nz_gaps) if nz_gaps else 24.0

    # ── 플롯 범위 기반 자동 스케일링 ────────────────────────────────
    span      = x_span if x_span is not None else 95.0
    # 박스 반폭: 실제 간격의 38% AND span의 3.2% 중 작은 값 (겹침 방지)
    box       = min(actual_min_gap * 0.38, span * 0.032, 3.5)
    box       = max(box, 0.5)
    arrow_min = max(0.2, box * 0.22)                       # 화살표 여백
    y_off     = box + max(3.0, span * 0.058)               # 라벨 y 오프셋
    # 라벨 최소 x 간격: 3-subplot 최악 케이스 폰트폭 기준 (span의 약 18%)
    min_lbl_gap = max(span * 0.18, box * 4.5, 9.0)

    # ── 박스 그리기 ──────────────────────────────────────────────────
    for _, x in parts:
        ax.add_patch(Rectangle((x - box, -box), box * 2, box * 2,
                               facecolor='#f3f4f6', edgecolor=_CL_INK,
                               linewidth=1.0, zorder=4))

    # ── 연결 화살표: 인접 박스 사이 (다른 위치일 때만) ────────────────
    for (_, xa), (_, xb) in zip(parts, parts[1:]):
        if abs(xb - xa) < 0.1:
            continue
        x_start, x_end = xa + box, xb - box
        if x_end > x_start + arrow_min:
            ax.plot([x_start, x_end], [0, 0], color=_CL_INK, linewidth=1.3, zorder=3)
            ax.annotate('', xy=(x_end - arrow_min, 0), xytext=(x_start + arrow_min, 0),
                        arrowprops=dict(arrowstyle='-|>', color=_CL_INK, lw=1.0))

    if not show_labels:
        return

    # ── 라벨: 겹침 방지 스프레드 + 리더 라인 ────────────────────────
    xs     = [x for _, x in parts]
    lbl_xs = list(xs)

    # 짝수(위: Compressor/Dispenser), 홀수(아래: Storage/Vehicle) 행별 간격 확보
    for group in [(0, 2), (1, 3)]:
        ordered = sorted(group, key=lambda i: lbl_xs[i])
        for k in range(1, len(ordered)):
            pi, ci = ordered[k - 1], ordered[k]
            if lbl_xs[ci] - lbl_xs[pi] < min_lbl_gap:
                lbl_xs[ci] = lbl_xs[pi] + min_lbl_gap

    for i, (label, x_box) in enumerate(parts):
        sign  = 1 if i % 2 == 0 else -1
        y_txt = sign * y_off
        x_lbl = lbl_xs[i]
        va    = 'bottom' if sign > 0 else 'top'

        if abs(x_lbl - x_box) < 0.3:
            ax.text(x_lbl, y_txt, label, ha='center', va=va,
                    fontsize=7.5, color=_CL_INK, zorder=5)
        else:
            ax.annotate(
                label,
                xy=(x_box, sign * box),
                xytext=(x_lbl, y_txt),
                ha='center', va=va,
                fontsize=7.5, color=_CL_INK,
                arrowprops=dict(arrowstyle='-', color='#94a3b8', lw=0.7),
                zorder=5,
            )


def _clean_concentric_zones(thermal_radii, overp_radii, leak_freqs, output_dir, pressure_label, station_params=None):
    show_idxs = [0, 2, 4]
    plot_limit = 72.0
    for idx in show_idxs:
        if idx < len(thermal_radii):
            plot_limit = max(plot_limit, max(float(v or 0.0) for v in thermal_radii[idx].values()) * 1.08)
        if idx < len(overp_radii):
            plot_limit = max(plot_limit, max(float(v or 0.0) for v in overp_radii[idx].values()) * 1.08)
    plot_limit = min(max(plot_limit, 72.0), 120.0)
    fig, axes = plt.subplots(1, 3, figsize=(14.2, 5.2), sharex=True, sharey=True)
    for ax, idx in zip(axes, show_idxs):
        _clean_axes(ax, f'{LEAK_LABELS[idx]} leak', xlim=(-plot_limit, plot_limit), ylim=(-plot_limit, plot_limit))
        _draw_clean_station(ax, show_labels=False, station_params=station_params, x_span=plot_limit * 2)
        ax.axhline(0, color='#cbd5e1', lw=0.7, zorder=1)
        ax.axvline(0, color='#cbd5e1', lw=0.7, zorder=1)
        tr = thermal_radii[idx] if idx < len(thermal_radii) else {}
        op = overp_radii[idx] if idx < len(overp_radii) else {}
        for key, color, label in [
            ('pain', '#fbbf24', 'Thermal pain'),
            ('injury', '#fb923c', 'Thermal injury'),
            ('fatality', '#ef4444', 'Thermal fatality'),
        ]:
            r = float(tr.get(key, 0.0) or 0.0)
            if r > 0:
                ax.add_patch(Circle((0, 0), r, fill=False, edgecolor=color, lw=1.5, alpha=0.90))
        for key, color in [('struct', '#64748b'), ('injury', '#475569'), ('fatality', '#111827')]:
            r = float(op.get(key, 0.0) or 0.0)
            if r > 0:
                ax.add_patch(Circle((0, 0), r, fill=False, edgecolor=color, lw=1.2, ls='--', alpha=0.85))
        freq = leak_freqs[idx] if leak_freqs and idx < len(leak_freqs) else 0.0
        ax.text(0.02, 0.95, f'Frequency {freq:.2e}/yr',
                transform=ax.transAxes, fontsize=8, color=_CL_MUTED, va='top')
        ax.plot(0, 0, marker='x', markersize=7, markeredgewidth=2.0,
                color='#d32f2f', zorder=8)
        ax.text(0, plot_limit * 0.08, 'Release point',
                ha='center', va='bottom', fontsize=7.2, color=_CL_MUTED,
                bbox=dict(boxstyle='round,pad=0.16', fc='white', ec='#d0d5dd', lw=0.6),
                zorder=9)
    handles = [
        Line2D([0], [0], color='#ef4444', lw=1.5, label='Thermal contours'),
        Line2D([0], [0], color='#475569', lw=1.2, ls='--', label='Overpressure contours'),
        Line2D([0], [0], color=_CL_INK, lw=1.2, label='Station process line'),
    ]
    fig.legend(handles=handles, loc='lower center', ncol=3, frameon=False, fontsize=8)
    fig.suptitle(f'Thermal and Overpressure Contours ({pressure_label})',
                 fontsize=14, fontweight='bold', color=_CL_INK)
    return _clean_save(fig, output_dir, 'kr_concentric_zones.png')


def _clean_station_layout(thermal_radii, overp_radii, output_dir, pressure_label, wall_params=None, station_params=None):
    sp           = station_params or {}
    x_storage    = float(sp.get('station_storage_x',   24.0))
    x_dispenser  = float(sp.get('station_dispenser_x', 48.0))
    x_vehicle    = float(sp.get('station_vehicle_x',   62.0))
    leak_src     = str(sp.get('leak_source', 'dispenser'))
    _LEAK_SRC_MAP = {
        'compressor': (0.0,         '압축기\n(Compressor)'),
        'storage':    (x_storage,   '저장탱크\n(Storage)'),
        'dispenser':  (x_dispenser, '누출원\n(Dispenser)'),
        'vehicle':    (x_vehicle,   '차량\n(Vehicle)'),
    }
    origin_x, origin_label = _LEAK_SRC_MAP.get(leak_src, (x_dispenser, '누출원\n(Dispenser)'))
    max_r        = max(_clean_max_radius(thermal_radii), 70.0)
    x_right      = max(x_vehicle * 1.3 + 12.0, origin_x + max_r + 18.0)
    x_left       = min(-15.0, origin_x - max_r - 10.0)
    x_span       = x_right - x_left
    fig, ax = plt.subplots(figsize=(9.2, 7.2))
    _clean_axes(ax, f'Station Layout and Hazard Envelopes ({pressure_label})',
                xlim=(x_left, x_right), ylim=(-max_r * 0.72, max_r * 0.72))
    _draw_clean_station(ax, station_params=station_params, x_span=x_span)
    idx = min(4, len(thermal_radii)-1) if thermal_radii else 0
    tr = thermal_radii[idx] if thermal_radii else {}
    for key, color, lw in [('pain', '#fbbf24', 1.2), ('injury', '#fb923c', 1.35), ('fatality', '#ef4444', 1.6)]:
        r = float(tr.get(key, 0.0) or 0.0)
        if r > 0:
            ax.add_patch(Circle((origin_x, 0), r, fill=False, edgecolor=color, lw=lw))
    # 누출원 마커 (X 표시만)
    ax.plot(origin_x, 0, marker='x', markersize=9,
            markeredgewidth=2.2, color='#d32f2f', zorder=9)
    wall_x = (wall_params or {}).get('x', 100.0)
    wall_w = (wall_params or {}).get('width', 100.0)
    wall_h = (wall_params or {}).get('height', 3.0)
    ax.add_patch(Rectangle((wall_x - 0.5, -wall_w/2), 1.0, wall_w,
                           facecolor=_CL_WALL, edgecolor=_CL_INK, lw=0.8, alpha=0.8))
    ax.text(wall_x + 2, 0, f'Blast wall\\nH={wall_h:.1f}m', fontsize=8, color=_CL_INK, va='center')
    ax.legend(handles=[
        Line2D([0], [0], color='#ef4444', lw=1.5, label='Fatality threshold'),
        Line2D([0], [0], color='#fb923c', lw=1.4, label='Injury threshold'),
        Line2D([0], [0], color='#fbbf24', lw=1.2, label='Pain threshold'),
        mpatches.Patch(fc=_CL_WALL, label='Blast wall'),
    ], loc='upper right', frameon=True, edgecolor='#d0d5dd', fontsize=8)
    return _clean_save(fig, output_dir, 'kr_station_layout.png')


def _clean_overpressure_summary(overp_radii, leak_freqs, output_dir, pressure_label):
    fig, ax = plt.subplots(figsize=(10.5, 5.2))
    labels = LEAK_LABELS[:len(overp_radii)]
    struct = [float(r.get('struct', 0.0) or 0.0) for r in overp_radii]
    injury = [float(r.get('injury', 0.0) or 0.0) for r in overp_radii]
    fatal = [float(r.get('fatality', 0.0) or 0.0) for r in overp_radii]
    x = np.arange(len(labels))
    width = 0.24
    ax.bar(x-width, struct, width, color='#94a3b8', edgecolor=_CL_INK, lw=0.4, label='6.9 kPa structural')
    ax.bar(x, injury, width, color='#fb923c', edgecolor=_CL_INK, lw=0.4, label='17 kPa injury')
    ax.bar(x+width, fatal, width, color='#ef4444', edgecolor=_CL_INK, lw=0.4, label='83 kPa fatality')
    ax.set_title(f'Overpressure Effect Radius by Leak Size ({pressure_label})', fontweight='bold')
    ax.set_ylabel('Effect radius (m)')
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.grid(True, axis='y')
    ax.legend(frameon=True, edgecolor='#d0d5dd', fontsize=8)
    return _clean_save(fig, output_dir, 'kr_blast_overpressure_scenario.png')


def _clean_wall_damage_states(output_dir, wall_params=None, overp_radii=None, pressure_label='350bar'):
    """방호벽 손상 단계 판정표 — 4단계 수치 테이블."""
    worst = (overp_radii or [{}])[-1] if overp_radii else {}
    struct_r = float(worst.get('struct', 0.0) or 0.0)
    wall_x = float((wall_params or {}).get('x', 30.0) or 30.0)
    wall_width = float((wall_params or {}).get('width', 100.0) or 100.0)
    wall_thickness = float((wall_params or {}).get('thickness', 0.30) or 0.30)
    wall_overp_kpa = 0.0
    if struct_r > 0 and wall_x > 0:
        wall_overp_kpa = 6.9 * (struct_r / wall_x) ** 2

    if wall_overp_kpa >= 83.0:
        active_idx = 3
    elif wall_overp_kpa >= 17.0:
        active_idx = 2
    elif wall_overp_kpa >= 6.9:
        active_idx = 1
    else:
        active_idx = 0

    STAGES = [
        {'stage': '1단계  Intact',        'color': _CL_SAFE,
         'overp_range': '< 6.9 kPa',    'desc': '방호벽 무손상 — 구조적 무결성 유지',
         'action': '추가 조치 불필요',   'shield': '100%'},
        {'stage': '2단계  Cracked',       'color': _CL_WARN,
         'overp_range': '6.9 – 17 kPa', 'desc': '표면 균열 발생 — 방호 기능 부분 유지',
         'action': '정기 점검 강화 권고','shield': '75%'},
        {'stage': '3단계  Partial Failure','color': _CL_ORANGE,
         'overp_range': '17 – 83 kPa',  'desc': '부분 파손 — 방호 기능 크게 저하',
         'action': '즉시 보수, 접근 제한','shield': '30%'},
        {'stage': '4단계  Collapsed',     'color': _CL_RISK,
         'overp_range': '>= 83 kPa',    'desc': '완전 붕괴 — 방호 기능 상실',
         'action': '즉각 대피, 설비 재설계','shield': '0%'},
    ]

    fig, ax = plt.subplots(figsize=(13, 5.5))
    fig.patch.set_facecolor('#ECEFF1')
    ax.set_facecolor('#ECEFF1')
    ax.axis('off')
    ax.set_title(f'방호벽 손상 단계 판정표  ({pressure_label})  '
                 f'|  거리 {wall_x:.0f}m  ·  폭 {wall_width:.0f}m  ·  두께 {wall_thickness:.2f}m',
                 fontsize=12, fontweight='bold', color=_CL_INK, pad=12)

    headers = ['단계', '과압 범위', '설명', '대응 조치', '차폐율', '현재 과압']
    col_x   = [0.01, 0.14, 0.28, 0.54, 0.74, 0.86]
    col_w   = [0.13, 0.14, 0.26, 0.20, 0.12, 0.13]

    # 헤더 행
    y_hdr = 0.88
    for hdr, cx, cw in zip(headers, col_x, col_w):
        ax.add_patch(Rectangle((cx, y_hdr - 0.045), cw - 0.004, 0.09,
                                transform=ax.transAxes,
                                facecolor='#37474F', edgecolor='none'))
        ax.text(cx + (cw - 0.004) / 2, y_hdr, hdr,
                transform=ax.transAxes, ha='center', va='center',
                fontsize=9, fontweight='bold', color='white')

    # 데이터 행
    for i, s in enumerate(STAGES):
        is_active = (i == active_idx)
        y = 0.70 - i * 0.175
        bg = s['color'] + '44' if is_active else s['color'] + '18'
        border_lw = 2.5 if is_active else 0.5
        vals = [
            s['stage'], s['overp_range'], s['desc'],
            s['action'], s['shield'],
            f'{wall_overp_kpa:.1f} kPa' if is_active else '—',
        ]
        for cx, cw in zip(col_x, col_w):
            ax.add_patch(Rectangle((cx, y - 0.075), cw - 0.004, 0.15,
                                    transform=ax.transAxes,
                                    facecolor=bg, edgecolor=s['color'],
                                    linewidth=border_lw))
        for val, cx, cw in zip(vals, col_x, col_w):
            ax.text(cx + (cw - 0.004) / 2, y,
                    val, transform=ax.transAxes,
                    ha='center', va='center', fontsize=8,
                    color=s['color'] if is_active else _CL_INK,
                    fontweight='bold' if is_active else 'normal')
        if is_active:
            ax.text(0.997, y, '◀ 현재',
                    transform=ax.transAxes, ha='right', va='center',
                    fontsize=9, color=s['color'], fontweight='bold')

    ax.text(0.5, 0.02,
            f'* 현재 방호벽 과압: {wall_overp_kpa:.1f} kPa  →  {STAGES[active_idx]["stage"]} 판정',
            transform=ax.transAxes, ha='center', fontsize=9,
            color=STAGES[active_idx]['color'], fontweight='bold')

    fig.tight_layout()
    return _clean_save(fig, output_dir, 'kr_blast_wall_destruction.png')


def _clean_wall_scenario_grid(output_dir, wall_params=None, overp_radii=None, pressure_label='350bar', station_params=None):
    worst = (overp_radii or [{}])[-1] if overp_radii else {}
    scenario_radii = [
        (float(worst.get('struct', 0.0) or 0.0), '#94a3b8', '6.9 kPa structural'),
        (float(worst.get('injury', 0.0) or 0.0), '#fb923c', '17 kPa injury'),
        (float(worst.get('fatality', 0.0) or 0.0), '#ef4444', '83 kPa fatality'),
    ]
    max_r = max([r for r, _, _ in scenario_radii] + [60.0])
    wall_x = float((wall_params or {}).get('x', 100.0) or 100.0)
    wall_w = float((wall_params or {}).get('width', 100.0) or 100.0)
    x_max = max(120.0, max_r * 1.15, wall_x + 20.0)
    y_lim = max(45.0, min(wall_w * 0.55, max_r * 0.70))
    fig, ax = plt.subplots(figsize=(10.5, 5.8))
    _clean_axes(ax, f'Blast Wall Overpressure Scenario ({pressure_label})',
                xlim=(-10, x_max), ylim=(-y_lim, y_lim))
    _draw_clean_station(ax, station_params=station_params, x_span=x_max + 10.0)
    ax.add_patch(Rectangle((wall_x - 0.6, -wall_w/2), 1.2, wall_w,
                           facecolor=_CL_WALL, edgecolor=_CL_INK, lw=0.8, alpha=0.82))
    for r, c, label in scenario_radii:
        if r > 0:
            ax.add_patch(Circle((0, 0), r, fill=False, edgecolor=c, linewidth=1.4))
            ax.text(min(r/math.sqrt(2), x_max-12), min(r/math.sqrt(2), y_lim-4),
                    f'{label}\nR={r:.1f}m', fontsize=7.5, color=c, ha='center')
    ax.text(wall_x + 3, 0, 'Blast wall', va='center', fontsize=8,
            bbox=dict(boxstyle='square,pad=0.25', fc='white', ec=_CL_WALL, lw=0.8))
    ax.text(0.02, 0.96, 'Radii derived from current QRA/physics overpressure thresholds',
            transform=ax.transAxes, fontsize=7.5, color=_CL_MUTED, va='top')
    return _clean_save(fig, output_dir, 'kr_blast_explosion_wall_scenario.png')


def _clean_extreme_scenarios(output_dir, wall_params=None, pressure_label='350bar', overp_radii=None, station_params=None):
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5), sharex=True, sharey=True)
    radii = overp_radii or []
    r0d01 = float((radii[0] if len(radii) > 0 else {}).get('fatality', 0.0) or 0.0)
    r10   = float((radii[3] if len(radii) > 3 else {}).get('fatality', 0.0) or 0.0)
    r100  = float((radii[4] if len(radii) > 4 else {}).get('fatality', 0.0) or 0.0)
    if r0d01 <= 0:
        r0d01 = float((radii[0] if len(radii) > 0 else {}).get('injury', 8.0) or 8.0) * 0.65
    if r10  <= 0:
        r10  = float((radii[3] if len(radii) > 3 else {}).get('injury', 22.0) or 22.0) * 0.75
    if r100 <= 0:
        r100 = float((radii[4] if len(radii) > 4 else {}).get('injury', 42.0) or 42.0) * 0.85
    scenarios = [('0.01% leak', r0d01, '#fbbf24'), ('10% leak', r10, '#fb923c'), ('100% leak', r100, '#ef4444')]
    max_r = max([r for _, r, _ in scenarios] + [12.0])

    # ── 누출원 위치: GUI에서 선택한 구성요소 ───────────────────────────
    sp           = station_params or {}
    x_storage    = float(sp.get('station_storage_x',   24.0))
    x_dispenser  = float(sp.get('station_dispenser_x', 48.0))
    x_vehicle    = float(sp.get('station_vehicle_x',   62.0))
    leak_src     = str(sp.get('leak_source', 'dispenser'))

    _LEAK_SRC_MAP = {
        'compressor': (0.0,         '압축기\n(Compressor)'),
        'storage':    (x_storage,   '저장탱크\n(Storage)'),
        'dispenser':  (x_dispenser, '누출원\n(Dispenser)'),
        'vehicle':    (x_vehicle,   '차량\n(Vehicle)'),
    }
    origin_x, origin_label = _LEAK_SRC_MAP.get(leak_src, (x_dispenser, '누출원\n(Dispenser)'))

    # ── x축 범위: 누출원 기준 위험반경 + 충전소 전체 수용 ────────────
    x_right = max(x_vehicle * 1.35 + max(8.0, x_vehicle * 0.15),
                  origin_x + max_r * 1.30,
                  40.0)
    x_left  = min(-10.0, origin_x - max_r * 1.30)
    x_span  = x_right - x_left
    lim_y   = max(max_r * 1.15, x_span * 0.28, 20.0)

    for ax, (title, radius, color) in zip(axes, scenarios):
        _clean_axes(ax, title, xlim=(x_left, x_right), ylim=(-lim_y, lim_y))
        ax.set_xlabel('')
        ax.set_ylabel('')
        _draw_clean_station(ax, station_params=station_params, x_span=x_span)

        # 위험반경 원 — 선택된 누출원 중심
        ax.add_patch(Circle((origin_x, 0), radius,
                            fill=False, edgecolor=color, linewidth=1.8))

        # 누출원 마커 (X 표시만)
        ax.plot(origin_x, 0, marker='x', markersize=8,
                markeredgewidth=2.2, color='#d32f2f', zorder=9)

        ax.text(0.04, 0.96, f'Envelope radius ≈ {radius:.0f} m',
                transform=ax.transAxes, fontsize=8, color=_CL_MUTED, va='top')

    fig.suptitle(f'Extreme Explosion Scenario Comparison ({pressure_label})',
                 fontsize=14, fontweight='bold', color=_CL_INK)
    return _clean_save(fig, output_dir, 'kr_extreme_explosion_scenarios.png')


def _clean_extreme_fire_scenarios(output_dir, pressure_label='350bar',
                                  thermal_radii=None, station_params=None):
    """화재(열복사) 극한 시나리오 비교 — 10% / 100% / BLEVE fireball 3패널.
    폭발 차트(_clean_extreme_scenarios)와 동일한 스타일 — 원형 아웃라인만 사용.
    """
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5), sharex=True, sharey=True)
    radii = thermal_radii or []

    tr10   = radii[3] if len(radii) > 3 else {}
    tr100  = radii[4] if len(radii) > 4 else {}
    # 탱크 BLEVE 파이어볼: 100% 열복사 반경 × 압력 보정 계수
    factor = 1.55 if str(pressure_label).startswith('700') else 1.35
    tr_bleve = {k: float(tr100.get(k, 0.0) or 0.0) * factor
                for k in ('pain', 'injury', 'fatality')}

    # 각 패널: (제목, 열복사 반경 dict)
    scenarios = [
        ('10% leak',      tr10),
        ('100% leak',     tr100),
        ('Tank fireball', tr_bleve),
    ]

    # 구역별 원 색상 (폭발 차트 팔레트와 유사)
    zone_styles = [
        ('pain',     '#fbbf24', 1.4),   # 통증 — 노랑
        ('injury',   '#fb923c', 1.8),   # 부상 — 주황
        ('fatality', '#ef4444', 2.2),   # 사망 — 빨강
    ]

    # x축 범위 계산 (폭발 차트와 동일 로직)
    max_r = max(max((float(v or 0) for v in tr_bleve.values()), default=0), 15.0)

    sp          = station_params or {}
    x_storage   = float(sp.get('station_storage_x',   24.0))
    x_dispenser = float(sp.get('station_dispenser_x', 48.0))
    x_vehicle   = float(sp.get('station_vehicle_x',   62.0))
    leak_src    = str(sp.get('leak_source', 'dispenser'))
    _SRC = {'compressor': 0.0, 'storage': x_storage,
            'dispenser': x_dispenser, 'vehicle': x_vehicle}
    origin_x = _SRC.get(leak_src, x_dispenser)

    x_right = max(x_vehicle * 1.35 + max(8.0, x_vehicle * 0.15),
                  origin_x + max_r * 1.30, 40.0)
    x_left  = min(-10.0, origin_x - max_r * 1.30)
    x_span  = x_right - x_left
    lim_y   = max(max_r * 1.15, x_span * 0.28, 20.0)

    for ax, (title, tr) in zip(axes, scenarios):
        _clean_axes(ax, title, xlim=(x_left, x_right), ylim=(-lim_y, lim_y))
        ax.set_xlabel('')
        ax.set_ylabel('')
        _draw_clean_station(ax, station_params=station_params, x_span=x_span)

        # 구역별 원 아웃라인 (채우기 없음 — 폭발 차트와 동일 스타일)
        any_data = False
        for zone_key, zone_color, lw in zone_styles:
            r = float(tr.get(zone_key, 0.0) or 0.0)
            if r > 0:
                any_data = True
                ax.add_patch(Circle((origin_x, 0), r,
                                    fill=False, edgecolor=zone_color, linewidth=lw))

        if not any_data:
            ax.text(0.5, 0.5, '데이터 없음',
                    transform=ax.transAxes, ha='center', va='center',
                    fontsize=10, color=_CL_MUTED)

        # 누출원 X 마커
        ax.plot(origin_x, 0, marker='x', markersize=8,
                markeredgewidth=2.2, color='#d32f2f', zorder=9)

        # 좌상단 — 가장 외각(pain) 반경 표기
        r_pain = float(tr.get('pain', 0.0) or 0.0)
        ax.text(0.04, 0.96, f'Pain radius ≈ {r_pain:.0f} m',
                transform=ax.transAxes, fontsize=8, color=_CL_MUTED, va='top')

    fig.suptitle(f'Extreme Fire Scenario Comparison ({pressure_label})',
                 fontsize=14, fontweight='bold', color=_CL_INK)
    return _clean_save(fig, output_dir, 'kr_extreme_fire_scenarios.png')


def _clean_interpretation_card(analysis_dict, output_dir, pressure_label):
    pll = float(analysis_dict.get('total_pll', 0.0) or 0.0)
    far = float(analysis_dict.get('far', 0.0) or 0.0)
    air = float(analysis_dict.get('air', 0.0) or 0.0)
    metrics = [
        ('PLL', pll, 1e-5, '/yr',
         '연간 개인 사망 위험도\n(Potential Loss of Life)\nKGS FP216 기준: 1×10⁻⁵/yr'),
        ('FAR', far, 1.0, '',
         '치명적 사고율\n(Fatal Accident Rate)\n허용 기준: 1.0'),
        ('AIR', air, 1e-4, '/yr',
         '평균 개인 위험도\n(Average Individual Risk)\n허용 기준: 1×10⁻⁴/yr'),
    ]

    # 누출 크기별 PLL 기여도
    leak_results = analysis_dict.get('leak_results', []) or []
    pll_by_leak = [float(lr.get('pll', 0.0) or 0.0) for lr in leak_results]
    pll_total = pll if pll > 0 else (sum(pll_by_leak) or 1e-99)
    pll_shares = [v / pll_total * 100 for v in pll_by_leak]

    fig, (ax, ax2) = plt.subplots(1, 2, figsize=(14, 5.2),
                                   gridspec_kw={'width_ratios': [1.1, 1]})
    fig.patch.set_facecolor('#ECEFF1')
    ax.set_facecolor('#ECEFF1')
    ax2.set_facecolor('#ECEFF1')
    ax.axis('off')
    ax.set_title(f'KGS / KOSHA Compliance Summary ({pressure_label})',
                 fontsize=13, fontweight='bold', color=_CL_INK, pad=12)

    x0s = [0.04, 0.36, 0.68]
    for x0, (name, val, limit, unit, desc) in zip(x0s, metrics):
        ok = val <= limit
        color = _CL_SAFE if ok else _CL_RISK
        ax.add_patch(FancyBboxPatch((x0, 0.32), 0.27, 0.54,
                                    transform=ax.transAxes,
                                    boxstyle='round,pad=0.01',
                                    facecolor='white', edgecolor=color, linewidth=1.6))
        ax.text(x0+0.135, 0.76, name, transform=ax.transAxes, ha='center',
                fontsize=13, fontweight='bold', color=_CL_INK)
        ax.text(x0+0.135, 0.61, f'{val:.2e} {unit}', transform=ax.transAxes,
                ha='center', fontsize=11, color=_CL_INK)
        ax.text(x0+0.135, 0.50, f'기준: {limit:.0e}', transform=ax.transAxes,
                ha='center', fontsize=8, color=_CL_MUTED)
        ax.text(x0+0.135, 0.40, 'PASS' if ok else 'REVIEW', transform=ax.transAxes,
                ha='center', fontsize=10, fontweight='bold', color=color)
        # 의미 설명
        ax.text(x0+0.135, 0.22, desc, transform=ax.transAxes,
                ha='center', fontsize=7, color=_CL_MUTED, va='top', linespacing=1.5)

    # 우측: 누출 크기별 PLL 기여도 바 차트
    ax2.axis('off')
    ax2.set_title('누출 크기별 PLL 기여도 분석',
                  fontsize=11, fontweight='bold', color=_CL_INK, pad=8)
    bar_colors = ['#a5d6a7', '#81c784', '#e6ac4b', '#ef6c00', '#b71c1c']
    y_positions = [0.82, 0.66, 0.50, 0.34, 0.18]
    max_share = max(pll_shares) if any(s > 0 for s in pll_shares) else 1.0
    for i, (lbl, share, color) in enumerate(zip(LEAK_LABELS, pll_shares, bar_colors)):
        y = y_positions[i]
        bar_w = 0.72 * share / max_share if max_share > 0 else 0
        ax2.add_patch(Rectangle((0.12, y - 0.055), bar_w, 0.10,
                                 transform=ax2.transAxes,
                                 facecolor=color, alpha=0.75, edgecolor='none'))
        ax2.text(0.09, y, lbl, transform=ax2.transAxes,
                 ha='right', va='center', fontsize=9, color=_CL_INK)
        ax2.text(0.12 + bar_w + 0.01, y, f'{share:.1f}%',
                 transform=ax2.transAxes, ha='left', va='center',
                 fontsize=9, fontweight='bold', color=_CL_INK)
    ax2.text(0.5, 0.04, f'총 PLL 기여도 합계: {sum(pll_shares):.1f}%  (각 누출 크기별 위험 기여율)',
             transform=ax2.transAxes, ha='center', fontsize=8, color=_CL_MUTED,
             bbox=dict(boxstyle='round', facecolor='white', edgecolor='#90A4AE', lw=0.8))

    fig.tight_layout()
    return _clean_save(fig, output_dir, 'kr_interpretation.png')


def _clean_wall_interpretation(thermal_radii, overp_radii, wall_params, output_dir, pressure_label):
    wall_x = (wall_params or {}).get('x', 100.0)
    wall_h = (wall_params or {}).get('height', 3.0)
    worst = (overp_radii or [{}])[-1] if overp_radii else {}
    struct_r = float(worst.get('struct', 0.0) or 0.0)
    wall_overp_kpa = 6.9 * (struct_r / wall_x) ** 2 if struct_r > 0 and wall_x > 0 else 0.0
    if wall_overp_kpa >= 83.0:
        damage_state = 'Collapsed'
    elif wall_overp_kpa >= 17.0:
        damage_state = 'Partial failure'
    elif wall_overp_kpa >= 6.9:
        damage_state = 'Cracked'
    else:
        damage_state = 'Intact'
    fig, ax = plt.subplots(figsize=(11, 5.0))
    ax.axis('off')
    ax.set_title(f'Blast Wall Assessment Summary ({pressure_label})',
                 fontsize=14, fontweight='bold', color=_CL_INK, pad=12)
    rows = [
        ('Wall location', f'{wall_x:.1f} m'),
        ('Wall height', f'{wall_h:.1f} m'),
        ('Wall overpressure', f'{wall_overp_kpa:.2f} kPa'),
        ('Predicted damage', damage_state),
        ('Damage logic', 'Intact / cracked / partial / collapsed'),
        ('QRA coupling', 'Apply state-specific thermal and overpressure shielding'),
        ('Risk metrics', 'Recalculate PLL / FAR / AIR after shielding'),
    ]
    y0 = 0.86
    for i, (k, v) in enumerate(rows):
        y = y0 - i * 0.105
        ax.add_patch(Rectangle((0.08, y-0.045), 0.30, 0.09, transform=ax.transAxes,
                               facecolor='#f7f9fb', edgecolor='#d0d5dd', lw=0.8))
        ax.add_patch(Rectangle((0.38, y-0.045), 0.54, 0.09, transform=ax.transAxes,
                               facecolor='white', edgecolor='#d0d5dd', lw=0.8))
        ax.text(0.10, y, k, transform=ax.transAxes, va='center', fontsize=9, color=_CL_MUTED)
        ax.text(0.40, y, v, transform=ax.transAxes, va='center', fontsize=9, color=_CL_INK, fontweight='bold')
    return _clean_save(fig, output_dir, 'kr_blast_wall_interpretation.png')


def _clean_sdof_response(wall_params, overp_radii, output_dir, pressure_label):
    is_700 = str(pressure_label).lower().startswith('700')
    pressure_factor = 1.55 if is_700 else 1.0
    wall = wall_params or {}
    wall_height = float(wall.get('height', 3.0) or 3.0)
    wall_thickness = float(wall.get('thickness', 0.3) or 0.3)
    fc_mpa = float(wall.get('fc_mpa', 25.0) or 25.0)

    stiffness_factor = (
        (max(wall_thickness, 0.12) / 0.30) ** 1.45
        * (max(fc_mpa, 18.0) / 25.0) ** 0.35
        * (max(wall_height, 2.0) / 3.0) ** -0.65
    )
    capacity_scale = max(stiffness_factor, 0.35)

    scenario_defs = [
        {
            'label': '10% leak',
            'base_peak': 0.32,
            'pulse_ms': 34,
            'color': '#2563eb',
        },
        {
            'label': '100% leak',
            'base_peak': 0.58,
            'pulse_ms': 48,
            'color': '#f59e0b',
        },
        {
            'label': 'Tank rupture',
            'base_peak': 0.88,
            'pulse_ms': 22,
            'color': '#dc2626',
        },
    ]

    fig = plt.figure(figsize=(11.8, 5.9), facecolor='white')
    gs = fig.add_gridspec(1, 2, width_ratios=[3.0, 1.05], wspace=0.18)
    ax = fig.add_subplot(gs[0, 0])
    info = fig.add_subplot(gs[0, 1])
    info.axis('off')

    t_ms = np.linspace(0, 300, 500)
    peaks = []
    for item in scenario_defs:
        peak = item['base_peak'] * pressure_factor / capacity_scale
        if item['label'] == 'Tank rupture' and is_700:
            peak *= 1.12
        omega = np.pi / item['pulse_ms']
        decay = 0.0105 + (0.002 if item['label'] == 'Tank rupture' else 0.0)
        response = peak * np.exp(-decay * t_ms) * np.sin(omega * t_ms)

        if peak > 1.0:
            # ⑥ 초과 케이스: 회색 점선으로 표시 (참고용)
            ax.plot(t_ms, response, color='#bdbdbd', lw=1.2, ls=':',
                    alpha=0.55, label=f'{item["label"]} (초과)')
            idx_peak = int(np.argmax(response))
            ax.text(t_ms[idx_peak], peak + 0.04,
                    f'{item["label"]}\n초과 ({peak:.2f}×)',
                    fontsize=7, color='#9e9e9e', ha='center', va='bottom')
        else:
            ax.plot(t_ms, response, color=item['color'], lw=2.0, label=item['label'])
            # ⑤ 여유 % 표시
            margin_pct = (1.0 - peak) / 1.0 * 100
            idx_peak = int(np.argmax(response))
            ax.annotate(
                f'여유 {margin_pct:.0f}%',
                xy=(t_ms[idx_peak], peak),
                xytext=(t_ms[idx_peak] + 28, peak + 0.09),
                fontsize=7.5, color=item['color'], fontweight='bold',
                arrowprops=dict(arrowstyle='->', color=item['color'], lw=0.9),
            )
        peaks.append((item['label'], peak, item['color']))

    ax.axhline(1.0, color='#b91c1c', ls='--', lw=1.35, label='Capacity reference')
    ax.axhline(0.0, color='#94a3b8', lw=0.8)
    ax.set_xlim(0, 300)
    ax.set_ylim(-0.55, max(1.35, max(p[1] for p in peaks) * 1.12))
    ax.set_title(f'SDOF Wall Response Screening ({pressure_label})',
                 fontsize=14, fontweight='bold', color=_CL_INK, pad=10)
    ax.set_xlabel('Time (ms)')
    ax.set_ylabel('Normalized response / capacity')
    ax.grid(True, color='#dbe2ea', linewidth=0.8, alpha=0.85)
    ax.legend(frameon=True, edgecolor='#d0d5dd', fontsize=8, loc='lower left')
    for spine in ax.spines.values():
        spine.set_color('#94a3b8')
        spine.set_linewidth(0.8)

    max_label, max_peak, max_color = max(peaks, key=lambda x: x[1])
    if max_peak >= 1.25:
        state, state_color = 'CAPACITY EXCEEDED', '#b91c1c'
    elif max_peak >= 1.0:
        state, state_color = 'NEAR / ABOVE LIMIT', '#ea580c'
    elif max_peak >= 0.70:
        state, state_color = 'CRACKING REVIEW', '#ca8a04'
    else:
        state, state_color = 'ELASTIC RANGE', '#15803d'

    info.set_title('Engineering readout', fontsize=11, fontweight='bold',
                   color=_CL_INK, loc='left', pad=8)
    rows = [
        ('Pressure case', pressure_label),
        ('Wall height', f'{wall_height:.1f} m'),
        ('Wall thickness', f'{wall_thickness:.2f} m'),
        ('Concrete fc', f'{fc_mpa:.0f} MPa'),
        ('Pressure factor', f'{pressure_factor:.2f}x'),
        ('Peak scenario', max_label),
        ('Peak demand/cap.', f'{max_peak:.2f}'),
        ('Screening state', state),
    ]
    y = 0.88
    for key, val in rows:
        info.text(0.00, y, key, transform=info.transAxes,
                  fontsize=8.2, color=_CL_MUTED, va='top')
        info.text(0.98, y, val, transform=info.transAxes,
                  fontsize=8.3, color=state_color if key == 'Screening state' else _CL_INK,
                  va='top', ha='right', fontweight='bold')
        info.plot([0.0, 1.0], [y-0.035, y-0.035], transform=info.transAxes,
                  color='#e5e7eb', lw=0.7)
        y -= 0.095

    y -= 0.02
    info.text(0.00, y, 'Scenario peaks', transform=info.transAxes,
              fontsize=9.2, color=_CL_INK, fontweight='bold')
    y -= 0.08
    for label, peak, color in peaks:
        info.add_patch(Rectangle((0.00, y-0.01), min(0.92, peak/1.5), 0.025,
                                 transform=info.transAxes, facecolor=color,
                                 edgecolor='none', alpha=0.85))
        info.text(0.00, y+0.035, label, transform=info.transAxes,
                  fontsize=7.7, color=_CL_MUTED)
        info.text(0.98, y+0.035, f'{peak:.2f}', transform=info.transAxes,
                  fontsize=7.7, color=_CL_INK, ha='right', fontweight='bold')
        y -= 0.095

    fig.text(0.055, 0.015,
             'Normalized screening response uses pressure-dependent demand and wall stiffness scaling; final structural design requires detailed RC verification.',
             fontsize=7.5, color=_CL_MUTED)
    return _clean_save(fig, output_dir, 'kr_sdof_time_history.png')


def _clean_wall_thickness_sensitivity(wall_params, overp_radii, output_dir, pressure_label='350bar'):
    """⑧ 방호벽 두께 변화에 따른 SDOF 응답 민감도 차트."""
    is_700 = str(pressure_label).lower().startswith('700')
    pressure_factor = 1.55 if is_700 else 1.0
    wall = wall_params or {}
    wall_height = float(wall.get('height', 3.0) or 3.0)
    fc_mpa      = float(wall.get('fc_mpa', 25.0) or 25.0)
    current_t   = float(wall.get('thickness', 0.30) or 0.30)

    thicknesses = [0.15, 0.20, 0.25, 0.30, 0.35, 0.40]
    t_ms = np.linspace(0, 300, 500)
    base_peak = 0.58 * pressure_factor  # 100% 누출 기준

    def _sdof_peak(t):
        sf = (max(t, 0.12) / 0.30) ** 1.45 * (max(fc_mpa, 18.0) / 25.0) ** 0.35 \
             * (max(wall_height, 2.0) / 3.0) ** -0.65
        return base_peak / max(sf, 0.35)

    def _response(t):
        peak = _sdof_peak(t)
        omega = np.pi / 48
        return peak * np.exp(-0.0105 * t_ms) * np.sin(omega * t_ms), peak

    fig, (ax_l, ax_r) = plt.subplots(1, 2, figsize=(13, 5.2))
    fig.patch.set_facecolor('#ECEFF1')
    fig.suptitle(f'방호벽 두께 변화에 따른 SDOF 응답 민감도  ({pressure_label})',
                 fontsize=13, fontweight='bold', color=_CL_INK)

    colors = plt.cm.Blues(np.linspace(0.35, 0.9, len(thicknesses)))

    # 왼쪽: 두께별 시간이력
    ax_l.set_facecolor('#F7F9FC')
    ax_l.axhline(1.0, color=_CL_RISK, ls='--', lw=1.35, label='허용 한계')
    ax_l.axhline(0.0, color='#94a3b8', lw=0.6)
    for t_val, color in zip(thicknesses, colors):
        r, peak = _response(t_val)
        lw = 2.2 if abs(t_val - current_t) < 0.001 else 1.4
        ls = '-' if abs(t_val - current_t) < 0.001 else '-'
        label = f'{int(t_val*100)}cm' + (' ◀현재' if abs(t_val - current_t) < 0.001 else '')
        ax_l.plot(t_ms, r, color=color, lw=lw, ls=ls, label=label)
    ax_l.set_title('두께별 SDOF 응답 (100% 누출)', fontsize=11, color=_CL_INK)
    ax_l.set_xlabel('Time (ms)')
    ax_l.set_ylabel('Normalized Response')
    ax_l.legend(fontsize=8, title='두께', loc='upper right')
    ax_l.grid(True, color='#dbe2ea', linewidth=0.7, alpha=0.8)
    for spine in ax_l.spines.values():
        spine.set_color('#94a3b8'); spine.set_linewidth(0.8)

    # 오른쪽: 두께 vs 피크 bar
    ax_r.set_facecolor('#F7F9FC')
    peaks_list = [_sdof_peak(t) for t in thicknesses]
    bar_colors = [_CL_RISK if p > 1.0 else _CL_SAFE for p in peaks_list]
    xlbls = [f'{int(t*100)}cm' for t in thicknesses]
    bars = ax_r.bar(xlbls, peaks_list, color=bar_colors, alpha=0.82,
                    edgecolor='white', linewidth=0.9)
    ax_r.axhline(1.0, color=_CL_RISK, ls='--', lw=1.5, label='허용 한계')
    for bar, peak, t_val in zip(bars, peaks_list, thicknesses):
        margin = (1.0 - peak) * 100
        lbl = f'+{margin:.0f}%' if margin >= 0 else f'{margin:.0f}%'
        color_t = _CL_SAFE if margin >= 0 else _CL_RISK
        ax_r.text(bar.get_x() + bar.get_width()/2, peak + 0.01,
                  lbl, ha='center', fontsize=9, fontweight='bold', color=color_t)
        if abs(t_val - current_t) < 0.001:
            ax_r.text(bar.get_x() + bar.get_width()/2, -0.07,
                      '현재', ha='center', fontsize=8, color=_CL_MUTED,
                      transform=ax_r.get_xaxis_transform())
    ax_r.set_title('두께 vs 응답 피크 / 안전 여유', fontsize=11, color=_CL_INK)
    ax_r.set_xlabel('방호벽 두께')
    ax_r.set_ylabel('최대 응답 (Normalized)')
    ax_r.legend(fontsize=9)
    ax_r.grid(True, axis='y', color='#dbe2ea', linewidth=0.7, alpha=0.8)
    ax_r.text(0.5, 0.02, '초록 = 안전 여유 있음  |  빨강 = 허용 한계 초과',
              transform=ax_r.transAxes, ha='center', fontsize=8, color=_CL_MUTED)
    for spine in ax_r.spines.values():
        spine.set_color('#94a3b8'); spine.set_linewidth(0.8)

    fig.tight_layout()
    return _clean_save(fig, output_dir, 'kr_wall_thickness_sensitivity.png')


def _autosave_to_desktop(paths: dict, pressure_label: str):
    """생성된 KR 분석 이미지를 kr_visualizations 폴더에 자동 복사.

    우선순위:
      1) 로컬 바탕화면: ~/Desktop/hyram-kr/kr_visualizations
      2) OneDrive 바탕화면: ~/OneDrive/Desktop/hyram-kr/kr_visualizations
    두 경로 모두 존재하면 둘 다 저장.
    """
    import shutil, datetime

    home = os.path.expanduser('~')
    # 저장 가능한 경로 목록 (존재 여부와 무관하게 생성 시도)
    candidate_dirs = [
        os.path.join(home, 'Desktop',         'hyram-kr', 'kr_visualizations'),
        os.path.join(home, 'OneDrive', 'Desktop', 'hyram-kr', 'kr_visualizations'),
    ]

    # Only save images that are displayed in the UI results page
    DISPLAYED_KEYS = {
        'segment_contribution', 'fp_comparison',
        'kgs_compliance', 'equipment_structural_results',
        'wall_structural_sensitivity',
    }

    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')

    for viz_base in candidate_dirs:
        try:
            dest = os.path.join(viz_base, f'{ts}_{pressure_label}')
            os.makedirs(dest, exist_ok=True)

            saved = []
            for key, src in paths.items():
                if key not in DISPLAYED_KEYS:
                    continue
                if src and os.path.isfile(src):
                    fname = os.path.basename(src)
                    shutil.copy2(src, os.path.join(dest, fname))
                    saved.append(fname)
                    stem, _ = os.path.splitext(src)
                    for extension in _publication_vector_formats():
                        vector_src = f'{stem}.{extension}'
                        if os.path.isfile(vector_src):
                            vector_name = os.path.basename(vector_src)
                            shutil.copy2(vector_src, os.path.join(dest, vector_name))
                            saved.append(vector_name)

            if saved:
                log.info(f'[자동 저장] → {dest}  ({len(saved)}개 저장됨)')
            else:
                log.warning(f'[자동 저장] 복사할 이미지가 없습니다. ({viz_base})')
        except Exception as e:
            log.warning(f'[자동 저장] 실패 (무시): {e}  경로={viz_base}')


# ══════════════════════════════════════════════════════════════
# D. 방호벽 붕괴 시나리오  (전면 리디자인)
# ══════════════════════════════════════════════════════════════

def generate_blast_wall_destruction(thermal_radii, output_dir, wall_params=None, rel_params=None):
    if wall_params is not None:
        WX  = float(wall_params.get('x',           100.0))
        WW  = float(wall_params.get('width',       100.0))
        WH  = float(wall_params.get('height',        3.0))
        WT  = float(wall_params.get('thickness',     0.3))
        _fc = float(wall_params.get('concrete_fc',  25.0))
        _ft = wall_params.get('concrete_ft',  None)
        _fr = wall_params.get('concrete_fr',  None)
        _fv = wall_params.get('concrete_fv',  None)
        _ft = float(_ft) if _ft is not None else None
        _fr = float(_fr) if _fr is not None else None
        _fv = float(_fv) if _fv is not None else None
        _cement      = float(wall_params.get('mix_cement',   350.0))
        _water       = float(wall_params.get('mix_water',    175.0))
        _sand        = float(wall_params.get('mix_sand',     700.0))
        _gravel      = float(wall_params.get('mix_gravel',  1050.0))
        _rebar_ratio = float(wall_params.get('rebar_ratio',   0.0))
        _rebar_fy    = float(wall_params.get('rebar_fy',    400.0))
    else:
        WX, WW, WH, WT = 100.0, 100.0, 3.0, 0.3
        _fc, _ft, _fr, _fv = 25.0, None, None, None
        _cement, _water, _sand, _gravel = 350.0, 175.0, 700.0, 1050.0
        _rebar_ratio, _rebar_fy = 0.0, 400.0
    WHT = max(WT / 2, 0.5)  # 반두께 (최소 0.5m 확보 — 시각적 인식)
    WY_MIN = -WW / 2
    WY_MAX =  WW / 2

    # ── 누출 크기별 실제 열복사 반경 매핑 ──────────────────────
    # thermal_radii 인덱스: [0.01%, 0.1%, 1%, 10%, 100%] = [0,1,2,3,4]
    # Stage1=1%(idx2), Stage2=10%(idx3), Stage3=100%(idx4)
    def _tr(idx):
        tr = thermal_radii[idx] if (thermal_radii and idx < len(thermal_radii)) else {}
        return {
            'fatal':  max(tr.get('fatality', 1.0), 1.0),
            'injury': max(tr.get('injury',   1.0), 1.0),
            'pain':   max(tr.get('pain',     1.0), 1.0),
        }

    radii_1pct   = _tr(2)
    radii_10pct  = _tr(3)
    radii_100pct = _tr(4)

    # ── 벽 위치 실제 과압 계산 (rel_params 있을 때만) ───────────
    def _overp(leak_idx, fallback):
        if rel_params is not None:
            v = _calc_overp_at_wall(rel_params, leak_idx, WX)
            return v if v > 0 else fallback
        return fallback

    overp_1pct   = _overp(2, 1.0)
    overp_10pct  = _overp(3, 3.2)
    overp_100pct = _overp(4, 28.5)

    # ── Stage별 그리드 범위 자동 계산 ──────────────────────────
    def _auto_gr(radii_dict, show_wall=True, padding=1.4):
        max_r = max(radii_dict.values(), default=1.0)
        base  = max(max_r * padding, WX * 1.35 if show_wall else max_r * padding)
        half_w = abs(WY_MAX) + 20
        return int(math.ceil(max(base, half_w) / 10)) * 10

    # ── 콘크리트 강도 기준 (Johansen yield-line theory + 전단검토) ─
    fc_mpa = _fc
    _clim  = _compute_concrete_limits(
        WT, WH, fc_mpa=fc_mpa,
        ft_mpa=_ft, fr_mpa=_fr, fv_mpa=_fv,
        cement_kg=_cement, water_kg=_water,
        sand_kg=_sand, gravel_kg=_gravel,
    )
    CRACK_KPA   = _clim['crack']
    PARTIAL_KPA = _clim['partial']
    FULL_KPA    = _clim['full']
    _fail_mode  = _clim['failure_mode']
    _ft_use     = _clim['ft']      # None 가능
    _fr_kpa_use = _clim['fr_kpa']
    _fv_use     = _clim['fv']      # None 가능
    _fr_src     = _clim['fr_src']
    _fc_mix     = _clim['fc_mix']
    _wc_ratio   = _clim['wc_ratio']
    _rho_conc   = _clim['rho_concrete']

    def _sfmt(v, unit=''):
        return f'{v:.2f}{unit}' if v is not None else '미입력'

    load_1   = overp_1pct   / CRACK_KPA
    load_10  = overp_10pct  / CRACK_KPA
    load_100 = overp_100pct / PARTIAL_KPA

    # ── BLEVE (Stage 4) — 먼저 계산해야 overp_bleve 를 SDOF에 쓸 수 있음 ──
    _rp = rel_params
    _bleve_radii, overp_bleve, _m_h2, _r_fb = _compute_bleve_physics(
        rel_pres_pa = _required_input(_rp, 'rel_p', 'BLEVE 해석'),
        amb_pres_pa = _required_input(_rp, 'amb_p', 'BLEVE 해석'),
        rel_temp_k  = _required_input(_rp, 'rel_t', 'BLEVE 해석'),
        tank_vol_m3 = float(_rp.get('tank_vol',        0.7)),
        wall_x      = WX,
    )
    radii_bleve = _bleve_radii

    # ── ① 철근 보강 RC 극한 저항 압력 ───────────────────────────
    _p_rc = _compute_rc_capacity(WT, WH, fc_mpa, _rebar_ratio, _rebar_fy)

    # RC 유효 임계치 — 철근 보강 시 시나리오 패널 임계치 상향
    if _p_rc is not None and _p_rc > PARTIAL_KPA:
        PARTIAL_KPA_EFF = _p_rc * 0.67   # 부분파괴 ≈ RC 극한의 67%
        FULL_KPA_EFF    = _p_rc
        _rc_label       = f'RC(ρ={_rebar_ratio:.1f}%,fy={_rebar_fy:.0f})'
    else:
        PARTIAL_KPA_EFF = PARTIAL_KPA
        FULL_KPA_EFF    = FULL_KPA
        _rc_label       = '무근 콘크리트'

    # ── ② SDOF 동적 응답 — 누출 크기별 전체 계산 ─────────────────
    _sdof_1     = _compute_sdof(WT, WH, fc_mpa, max(overp_1pct,   0.01), _rebar_ratio)
    _sdof_10    = _compute_sdof(WT, WH, fc_mpa, max(overp_10pct,  0.01), _rebar_ratio)
    _sdof_100   = _compute_sdof(WT, WH, fc_mpa, max(overp_100pct, 0.01), _rebar_ratio)
    _sdof_bleve = _compute_sdof(WT, WH, fc_mpa, max(overp_bleve,  0.1),  _rebar_ratio)

    def _sdof_line(s, cap_kpa):
        """SDOF 요약 한 줄 텍스트 (Newmark-β EPP)."""
        verdict = '위험' if s['demand_kpa'] > cap_kpa else '안전'
        return (f"SDOF(Newmark-β): Tn={s['Tn']*1000:.1f}ms  DLF={s['DLF']:.2f}"
                f"({s['regime']})  등가 {s['demand_kpa']:.2f} kPa [{verdict}]"
                f"  μ={s['ductility']:.3f}  θ={s['theta_deg']:.4f}°  {s['kr_state']}")

    # ── ③ 차폐 효과 (방호벽 뒤 50m 지점 기준) ───────────────────
    _shield = _compute_shielding(WX, WH, behind_x=WX + 50.0)

    # 벽 상태별 물리 기반 차폐 스케일 인수 (시각화용)
    # = 위험 반경이 벽 뒤로 얼마나 '침투'하는지 비율 (1.0=완전침투, 0=완전차단)
    _sf_intact  = max(0.03, 1.0 - _shield['thermal_block'])           # 온전: 95% 차폐
    _sf_crack   = max(0.06, 1.0 - _shield['thermal_block'] * 0.70)    # 균열: 70% 효율
    _sf_partial = max(0.12, 1.0 - _shield['thermal_block'] * 0.45)    # 부분파괴: 45% 효율

    # 안전 거리 최적화 파생 값
    _behind_ref  = WX + 50.0
    _h_needed_50 = max(0.0, 1.8 * WX / _behind_ref)   # 뒤 50m 완전 차폐 최소 벽 높이

    # ── ④ 안전 이격 거리 권장 ────────────────────────────────────
    _safe = _compute_safe_distances(
        fatal_r      = radii_100pct['fatal'],
        injury_r     = radii_100pct['injury'],
        pain_r       = radii_100pct['pain'],
        crack_kpa    = CRACK_KPA,
        partial_kpa  = PARTIAL_KPA_EFF,
        wall_x       = WX,
        overp_at_wall= overp_100pct,
    )
    _d_gap = _safe['d_thermal_min'] - WX   # 현재 위치 대비 권장 거리 차이

    SCENARIOS = [
        {
            'title':      '① 정상 운영 — 방호벽 온전',
            'subtitle':   f'소규모 누출 (1% 오리피스) · 과압 {overp_1pct:.2f} kPa',
            'overp_kPa':  overp_1pct,
            'radii':      radii_1pct,
            'gr':         _auto_gr(radii_1pct, show_wall=True),
            'wall_state': 'intact',
            'bg':         '#F7F9FC',
            'accent':     C_SAFE,
            'reasons': [
                f'과압 하중: {overp_1pct:.2f} kPa',
                (f"f'c={fc_mpa:.0f} MPa · fr={_fr_kpa_use/1000:.2f}({_fr_src}) · 지배: {'전단' if _fail_mode=='shear' else '휨'}"),
                f'피로 한계(균열): {CRACK_KPA:.1f} kPa  W/C={_wc_ratio:.2f}  f\'c_배합={_fc_mix:.1f} MPa',
                f'하중비: {overp_1pct/CRACK_KPA:.2f}  ({_rc_label})',
                _sdof_line(_sdof_1, CRACK_KPA),
                '판정: 구조 이상 없음 (KGS FP216)',
            ],
            'reason_color':  '#1B5E20',
            'reason_bg':     'white',
            'reason_border': '#2E7D32',
            'status_text':   'OK  구조 안전',
            'status_color':  '#00E676',
            'status_bg':     'white',
        },
        {
            'title':      '② 균열 시작 — 반복 하중 누적',
            'subtitle':   f'중규모 누출 반복 (10% 오리피스) · 과압 {overp_10pct:.2f} kPa',
            'overp_kPa':  overp_10pct,
            'radii':      radii_10pct,
            'gr':         _auto_gr(radii_10pct, show_wall=True),
            'wall_state': 'cracked',
            'bg':         '#FFFDE7',
            'accent':     C_PAIN,
            'reasons': [
                f'과압 하중: {overp_10pct:.2f} kPa (반복)',
                f'균열 한계: {CRACK_KPA:.1f} kPa  부분파괴 한계({_rc_label}): {PARTIAL_KPA_EFF:.1f} kPa',
                (f"fr={_fr_kpa_use/1000:.2f} MPa ({_fr_src}) · fv={_sfmt(_fv_use,' MPa')} · 지배: {'전단' if _fail_mode=='shear' else '휨'}"),
                '표면 온도 > 300°C → 열응력 가중 · 반복 피로',
                _sdof_line(_sdof_10, PARTIAL_KPA_EFF),
                '판정: 표면 균열, 점검 권고',
            ],
            'reason_color':  '#E65100',
            'reason_bg':     'white',
            'reason_border': '#F57F17',
            'status_text':   '!  균열 경보',
            'status_color':  '#FFD600',
            'status_bg':     'white',
        },
        {
            'title':      '③ 부분 파괴 — 과압 한계 초과',
            'subtitle':   f'대형 누출 + 지연 점화 (DDT) · 과압 {overp_100pct:.1f} kPa',
            'overp_kPa':  overp_100pct,
            'radii':      radii_100pct,
            'gr':         _auto_gr(radii_100pct, show_wall=True),
            'wall_state': 'partial',
            'bg':         '#FFF3E0',
            'accent':     C_INJURY,
            'reasons': [
                f'과압 하중: {overp_100pct:.1f} kPa (BST 모델)',
                f'항복 한계({_rc_label}): {PARTIAL_KPA_EFF:.1f} kPa  전파괴: {FULL_KPA_EFF:.0f} kPa',
                (f"fr={_fr_kpa_use/1000:.2f}({_fr_src}) · fv={_sfmt(_fv_use)} MPa"
                 f" · 배합밀도={_rho_conc:.0f} kg/m³"),
                f'하중비: {overp_100pct/PARTIAL_KPA_EFF:.2f}  W/C={_wc_ratio:.2f}',
                _sdof_line(_sdof_100, PARTIAL_KPA_EFF),
                '판정: 상단 1/3 파괴, 차폐 효율 저하',
            ],
            'reason_color':  '#BF360C',
            'reason_bg':     'white',
            'reason_border': '#E64A19',
            'status_text':   'FAIL  부분 붕괴',
            'status_color':  C_INJURY,
            'status_bg':     'white',
        },
        {
            'title':      '④ 완전 붕괴 — 탱크 파열 (BLEVE)',
            'subtitle':   (f'Roberts fireball r={_r_fb:.1f}m · '
                           f'BLEVE 과압 {overp_bleve:.1f} kPa (TNT 당량법)'),
            'overp_kPa':  overp_bleve,
            'radii':      radii_bleve,
            'gr':         _auto_gr(radii_bleve, show_wall=False),
            'wall_state': 'destroyed',
            'bg':         '#FFEBEE',
            'accent':     C_FATAL,
            'reasons': [
                f'H2 질량: {_m_h2:.1f} kg · 화구 반경: {_r_fb:.1f} m (Roberts)',
                f'BLEVE 과압({WX:.0f}m): {overp_bleve:.1f} kPa (Brode)',
                f'구조 한계({_rc_label}): {FULL_KPA_EFF:.0f} kPa (yield-line)',
                _sdof_line(_sdof_bleve, FULL_KPA_EFF),
                '판정: 파편+화구 복합 피해 → 전파괴',
            ],
            'reason_color':  '#7F1D1D',
            'reason_bg':     '#FFEBEE',
            'reason_border': '#C62828',
            'status_text':   'FAIL  완전 붕괴',
            'status_color':  C_FATAL,
            'status_bg':     '#FFEBEE',
        },
    ]

    # ── 벽 그리기 함수 ───────────────────────────────────────

    def _brick_lines(ax, wx0, wy0, w, h, col='#263238', stagger=True):
        """벽돌 패턴 라인."""
        brick_h = max(h / 8, 3)
        brick_w = 12
        for row_i, ry in enumerate(np.arange(wy0, wy0 + h, brick_h)):
            offset = (brick_w / 2) if (row_i % 2 == 1 and stagger) else 0
            ax.plot([wx0, wx0 + w], [ry, ry], color=col, lw=0.5, alpha=0.4, zorder=12)
            for bx in np.arange(wx0 - offset, wx0 + w + brick_w, brick_w):
                if wx0 <= bx <= wx0 + w:
                    ax.plot([bx, bx], [ry, min(ry + brick_h, wy0 + h)],
                            color=col, lw=0.4, alpha=0.3, zorder=12)

    def _draw_wall_intact(ax):
        wall = Rectangle((WX - WHT, WY_MIN), WHT * 2, WY_MAX - WY_MIN,
                         color='#37474F', alpha=0.95, zorder=10,
                         edgecolor='#546E7A', linewidth=1.5)
        ax.add_patch(wall)
        _brick_lines(ax, WX - WHT, WY_MIN, WHT * 2, WY_MAX - WY_MIN)
        # 하이라이트 (광택)
        ax.add_patch(Rectangle((WX - WHT + 0.2, WY_MIN + 2), max(0.3, WHT * 0.4), (WY_MAX - WY_MIN) - 4,
                               color='white', alpha=0.08, zorder=11))

    def _draw_wall_cracked(ax):
        wall = Rectangle((WX - WHT, WY_MIN), WHT * 2, WY_MAX - WY_MIN,
                         color='#37474F', alpha=0.90, zorder=10,
                         edgecolor='#546E7A', linewidth=1.5)
        ax.add_patch(wall)
        _brick_lines(ax, WX - WHT, WY_MIN, WHT * 2, WY_MAX - WY_MIN)
        # 균열 (스파이더웹 패턴)
        rng = np.random.default_rng(42)
        crack_centers = [(-25, 'orange'), (5, 'yellow'), (30, 'orange')]
        for cy_c, c_col in crack_centers:
            n_arms = rng.integers(5, 9)
            for arm in range(n_arms):
                angle = arm * (2 * np.pi / n_arms) + rng.uniform(-0.3, 0.3)
                length = rng.uniform(5, 16)
                pts_x = [WX + rng.uniform(-1, 1)]
                pts_y = [cy_c + rng.uniform(-2, 2)]
                for seg in range(4):
                    angle += rng.uniform(-0.4, 0.4)
                    step = length / 4
                    pts_x.append(pts_x[-1] + step * np.cos(angle))
                    pts_y.append(pts_y[-1] + step * np.sin(angle))
                ax.plot(pts_x, pts_y, color=c_col, lw=1.2, alpha=0.85,
                        zorder=13, solid_capstyle='round')
            # 균열 발광
            ax.add_patch(Circle((WX, cy_c), 4, color=c_col, alpha=0.08, zorder=11))
        ax.text(WX, WY_MIN - 10, '⚠ 균열 발생',
                ha='center', fontsize=9, color='#FFD600', fontweight='bold', zorder=14)

    def _draw_wall_partial(ax):
        rng = np.random.default_rng(7)
        mid = WY_MIN + (WY_MAX - WY_MIN) * 2 / 3
        # 하단 남은 부분
        bottom = Rectangle((WX - WHT, WY_MIN), WHT * 2, mid - WY_MIN,
                            color='#455A64', alpha=0.88, zorder=10,
                            edgecolor='#78909C', linewidth=1.5)
        ax.add_patch(bottom)
        _brick_lines(ax, WX - WHT, WY_MIN, WHT * 2, mid - WY_MIN)
        # 파쇄된 상단 (들쭉날쭉 윤곽)
        jagged_x = [WX - WHT]
        jagged_y = [mid]
        for _ in range(12):
            jagged_x.append(jagged_x[-1] + rng.uniform(0.2, max(0.6, WHT / 5)))
            jagged_y.append(mid + rng.uniform(-4, 4))
        jagged_x.append(WX + WHT)
        jagged_y.append(mid)
        ax.fill(jagged_x, jagged_y, color='#455A64', alpha=0.88, zorder=11)
        ax.plot(jagged_x, jagged_y, color='#B0BEC5', lw=1.2, alpha=0.9, zorder=12)
        # 잔해 (날아가는 파편)
        for _ in range(18):
            dx = rng.uniform(WX + 3, WX + 45)
            dy = rng.uniform(mid, WY_MAX + 25)
            dw, dh = rng.uniform(1.5, 7), rng.uniform(1.0, 4)
            angle = rng.uniform(-60, 60)
            gray  = rng.uniform(0.28, 0.52)
            debris = Rectangle((dx - dw/2, dy - dh/2), dw, dh,
                               color=(gray, gray, gray),
                               alpha=rng.uniform(0.5, 0.9), zorder=9)
            t = matplotlib.transforms.Affine2D().rotate_deg_around(dx, dy, angle) + ax.transData
            debris.set_transform(t)
            ax.add_patch(debris)
        # 먼지 구름
        for dc_x, dc_y, dc_r, dc_a in [
            (WX + 12, mid + 8, 12, 0.12), (WX + 5, mid + 18, 8, 0.09),
            (WX + 20, mid + 5, 10, 0.10),
        ]:
            ax.add_patch(Ellipse((dc_x, dc_y), dc_r * 2, dc_r,
                                 color='#B0BEC5', alpha=dc_a, zorder=8))
        ax.text(WX, WY_MAX + 14, '상단 파괴',
                ha='center', fontsize=9.5, color=C_INJURY, fontweight='bold', zorder=15)

    def _draw_wall_destroyed(ax):
        rng = np.random.default_rng(99)
        # 폭발 충격파 링
        for sw_r, sw_a, sw_c in [
            (GR * 0.65, 0.04, 'white'),
            (GR * 0.45, 0.07, '#FFCC02'),
            (GR * 0.28, 0.10, '#FF6F00'),
            (GR * 0.15, 0.14, '#FF1744'),
        ]:
            ax.add_patch(Circle((WX, 0), sw_r, fill=False,
                                edgecolor=sw_c, linewidth=2.0,
                                alpha=sw_a, linestyle=':', zorder=5))
        # 화염 코어
        for r_f, col_f, al_f in [
            (22, '#FF6F00', 0.40), (14, '#FF3D00', 0.55),
            (8,  '#FFAB00', 0.65), (4,  '#FFFFAA', 0.75),
        ]:
            ax.add_patch(Circle((WX, 0), r_f, color=col_f, alpha=al_f, zorder=6))
        # 파편 (광범위 분산)
        for _ in range(30):
            dx = WX + rng.uniform(-50, 60)
            dy = rng.uniform(WY_MIN - 25, WY_MAX + 25)
            dw = rng.uniform(1.5, 8); dh = rng.uniform(1.0, 4.5)
            angle = rng.uniform(0, 360)
            gray  = rng.uniform(0.28, 0.58)
            debris = Rectangle((dx - dw/2, dy - dh/2), dw, dh,
                               color=(gray, gray * 0.8, gray * 0.7),
                               alpha=rng.uniform(0.45, 0.88), zorder=8)
            t = matplotlib.transforms.Affine2D().rotate_deg_around(dx, dy, angle) + ax.transData
            debris.set_transform(t)
            ax.add_patch(debris)
        # 연기 구름
        for sc_x, sc_y, sc_rx, sc_ry, sc_a in [
            (WX, WY_MAX + 22, 20, 10, 0.18),
            (WX - 8, WY_MAX + 35, 15, 8,  0.13),
            (WX + 10, WY_MAX + 40, 12, 7, 0.10),
        ]:
            ax.add_patch(Ellipse((sc_x, sc_y), sc_rx * 2, sc_ry * 2,
                                 color='#37474F', alpha=sc_a, zorder=7))
        ax.text(WX, WY_MAX + 18, '방호벽 붕괴',
                ha='center', fontsize=10, color=C_FATAL, fontweight='bold',
                zorder=15,
                path_effects=[pe.withStroke(linewidth=2, foreground='white')])

    def _pressure_bar(ax, overp_kPa, accent):
        """과압 게이지 바."""
        bx, by = 0.70, 0.03
        bw, bh = 0.28, 0.16
        # 배경 박스
        ax.add_patch(FancyBboxPatch((bx, by), bw, bh,
                                    boxstyle='round,pad=0.01',
                                    transform=ax.transAxes,
                                    facecolor='#F0F4F8', edgecolor=accent,
                                    linewidth=1.2, zorder=20, alpha=0.96))
        ax.text(bx + bw/2, by + bh - 0.025,
                f'과압 하중  {overp_kPa:.1f} kPa',
                transform=ax.transAxes, ha='center', va='top',
                fontsize=8, color=C_PRIMARY, fontweight='bold', zorder=22)
        # 바 배경
        bar_x, bar_y = bx + 0.025, by + 0.04
        bar_w, bar_h = bw - 0.05, 0.045
        ax.add_patch(Rectangle((bar_x, bar_y), bar_w, bar_h,
                               transform=ax.transAxes,
                               facecolor='#F7F9FC', edgecolor='#EEF2F7',
                               lw=0.8, zorder=21))
        # 채우기
        max_p = max(FULL_KPA * 1.5, overp_kPa * 1.1, 10.0)
        fill  = min(overp_kPa / max_p, 1.0)
        fc = ('#00E676' if overp_kPa < CRACK_KPA else
              '#FFD600' if overp_kPa < PARTIAL_KPA else
              '#FF6D00' if overp_kPa < FULL_KPA else '#FF1744')
        ax.add_patch(Rectangle((bar_x, bar_y), bar_w * fill, bar_h,
                               transform=ax.transAxes,
                               facecolor=fc, alpha=0.9, zorder=22))
        # 임계선 (yield-line 계산값)
        for lim, lc_ in [(CRACK_KPA, '#00E676'),
                         (PARTIAL_KPA, '#FFD600'),
                         (FULL_KPA, '#FF1744')]:
            lx_ = bar_x + bar_w * min(lim / max_p, 1.0)
            ax.add_patch(Rectangle((lx_ - 0.003, bar_y - 0.006),
                                   0.006, bar_h + 0.012,
                                   transform=ax.transAxes,
                                   facecolor=lc_, alpha=0.95, zorder=23))
        ax.text(bx + 0.01, by + 0.015,
                (f'균열:{CRACK_KPA:.1f} / 부분:{PARTIAL_KPA:.0f} / 전파:{FULL_KPA:.0f} kPa'
                 f' | {"전단" if _fail_mode=="shear" else "휨"} 지배'),
                transform=ax.transAxes, ha='left', va='bottom',
                fontsize=5.5, color='#78909C', zorder=23)

    # ── 그림 생성 ─────────────────────────────────────────────
    # DPI=150: 26×22인치 → 3900×3300 픽셀 (Qt 최대 텍스처 4096px 이내)
    fig = plt.figure(figsize=(26, 28), dpi=150)
    fig.patch.set_facecolor('#ECEFF1')

    # 단계 진행 바 (상단)
    fig.text(0.5, 0.978,
             '콘크리트 방호벽 붕괴 시나리오  —  단계별 파괴 진행 및 원인 분석',
             fontsize=16, fontweight='bold', color=C_TEXT, ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.957,
             (f'방호벽: {WX:.0f}m 위치  |  폭 {abs(WY_MAX-WY_MIN):.0f}m  |  '
              f'높이 {WH:.1f}m  |  두께 {WT:.2f}m  |  '
              f"f'c={fc_mpa:.0f} MPa  ft={_sfmt(_ft_use,' MPa')}  fr={_fr_kpa_use/1000:.2f} MPa({_fr_src})  fv={_sfmt(_fv_use,' MPa')}  "
              f"W/C={_wc_ratio:.2f}  배합={_rho_conc:.0f} kg/m³  지배: {'전단' if _fail_mode=='shear' else '휨'}파괴"),
             fontsize=8.5, color=C_MUTED, ha='center', va='top')

    # 단계 인디케이터 (숫자 원)
    stage_colors = [C_SAFE, C_PAIN, C_INJURY, C_FATAL]
    for si, (sc_c, slbl) in enumerate(zip(stage_colors, ['안전', '균열', '부분', '붕괴'])):
        sx = 0.13 + si * 0.25
        fig.text(sx, 0.940, f'● 단계 {si+1}', fontsize=9, color=sc_c,
                 ha='center', fontweight='bold',
                 path_effects=[pe.withStroke(linewidth=1, foreground='white')])
        fig.text(sx, 0.928, slbl, fontsize=8, color=sc_c, ha='center', alpha=0.8)
        if si < 3:
            fig.text(sx + 0.125, 0.934, '──▶', fontsize=9,
                     color='#EEF2F7', ha='center')

    # GridSpec: 2행 시나리오 + 1행 요약 패널
    gs = gridspec.GridSpec(3, 2, figure=fig, hspace=0.38, wspace=0.22,
                           left=0.04, right=0.97, top=0.920, bottom=0.03,
                           height_ratios=[1, 1, 0.42])
    theta = np.linspace(0, 2 * np.pi, 300)
    ZONE_COLORS = [C_FATAL, C_INJURY, C_PAIN]
    ZONE_ALPHAS = [0.55, 0.42, 0.28]
    ZONE_KEYS   = ['fatal', 'injury', 'pain']

    for idx, sc in enumerate(SCENARIOS):
        row, col = divmod(idx, 2)
        ax = fig.add_subplot(gs[row, col])
        ax.set_facecolor(sc['bg'])

        radii  = sc['radii']
        wstate = sc['wall_state']
        accent = sc['accent']
        GR     = sc['gr']

        # 배경 그리드
        ax.grid(True, alpha=0.10, color='#1E2D40', linewidth=0.7)
        for sp in ax.spines.values():
            sp.set_color('#1E3050'); sp.set_linewidth(1.5)

        # 열복사 구역 (방호벽 효과 반영)
        for level, color, alpha in zip(ZONE_KEYS, ZONE_COLORS, ZONE_ALPHAS):
            r  = radii[level]
            xs = r * np.cos(theta)
            ys = r * np.sin(theta)
            if wstate == 'intact':
                xs_p = np.where(xs > WX, WX + (xs - WX) * _sf_intact,  xs)
            elif wstate == 'cracked':
                xs_p = np.where(xs > WX, WX + (xs - WX) * _sf_crack,   xs)
            elif wstate == 'partial':
                xs_p = np.where(xs > WX, WX + (xs - WX) * _sf_partial, xs)
            else:
                xs_p = xs
            ax.fill(xs_p, ys, color=color, alpha=alpha * 0.8, zorder=2)
            ax.plot(r * np.cos(theta), r * np.sin(theta),
                    '--', color=color, lw=1.0, alpha=0.35, zorder=3)
            ax.plot(xs_p, ys, '-', color=color, lw=1.8, alpha=0.85, zorder=4)

        # 보호 구역 + 차폐 감쇠 표시 (방호벽 뒤)
        if wstate in ('intact', 'cracked'):
            sc_col  = C_SAFE if wstate == 'intact' else C_PAIN
            sc_alph = 0.10 if wstate == 'intact' else 0.06
            ax.fill_betweenx([WY_MIN, WY_MAX], WX + WHT, WX + GR * 0.5,
                             alpha=sc_alph, color=sc_col, zorder=1)
            ax.text(WX + GR * 0.22, 0, '보호 구역', ha='center', va='center',
                    color=sc_col, fontsize=8, alpha=0.6, rotation=0)
            # 차폐 감쇠 표시 (열복사 차단율)
            _eff_pct = int(_shield['thermal_block'] * (0.95 if wstate == 'intact' else 0.70) * 100)
            ax.text(WX + GR * 0.22, -GR * 0.15,
                    f'차폐 -{_eff_pct}%\n열복사 잔류 {100-_eff_pct}%',
                    ha='center', va='center', color=sc_col,
                    fontsize=7.5, alpha=0.90, rotation=0,
                    bbox=dict(boxstyle='round,pad=0.3', facecolor='#E8F5E9',
                              edgecolor=sc_col, linewidth=0.8, alpha=0.92),
                    zorder=5)
        elif wstate == 'partial':
            # 부분 파괴: 차폐 효율 저하 표시
            _eff_pct_p = int(_shield['thermal_block'] * 0.45 * 100)
            ax.text(WX + GR * 0.18, 0,
                    f'차폐 -{_eff_pct_p}%\n(부분파괴)',
                    ha='center', va='center', color=C_INJURY,
                    fontsize=7.5, alpha=0.90, rotation=0,
                    bbox=dict(boxstyle='round,pad=0.3', facecolor='#FFF3E0',
                              edgecolor=C_INJURY, linewidth=0.8, alpha=0.92),
                    zorder=5)

        # 방호벽 그리기
        if wstate == 'intact':
            _draw_wall_intact(ax)
        elif wstate == 'cracked':
            _draw_wall_cracked(ax)
        elif wstate == 'partial':
            _draw_wall_partial(ax)
        else:
            _draw_wall_destroyed(ax)

        # 누출원 (글로우)
        for ms_, al_ in [(30, 0.10), (18, 0.22), (10, 0.45)]:
            ax.plot(0, 0, 'o', color=C_PRIMARY, ms=ms_, alpha=al_, zorder=14)
        ax.plot(0, 0, 's', color=C_PRIMARY, ms=10, zorder=15,
                markeredgecolor='#82B1FF', markeredgewidth=2.0)
        ax.text(-6, 12, 'H₂\n충전기', ha='right', fontsize=8.5,
                color='#82B1FF', fontweight='bold', zorder=15)

        # 제트 방향 화살표
        jl = radii['fatal'] * 0.85
        ax.annotate('', xy=(jl, 0), xytext=(4, 0),
                    arrowprops=dict(arrowstyle='->', color='#FF8F00',
                                    lw=2.8, mutation_scale=18), zorder=14)
        ax.text(jl * 0.42, 8, 'H₂ 제트화염', fontsize=8.5,
                color='#FFAB00', fontweight='bold', zorder=15,
                path_effects=[pe.withStroke(linewidth=1.5, foreground='white')])

        # KGS 5m 경계
        ax.axvline(x=5, color='#4A7FA5', ls=':', lw=1.5, alpha=0.7, zorder=5)
        ax.text(7, GR * 0.78, 'KGS\n5m', fontsize=7.5, color='#4A7FA5',
                bbox=dict(fc=sc['bg'], alpha=0.8, ec='#4A7FA5',
                          boxstyle='round', lw=0.8), zorder=6)

        # 거리 표시 (WX까지)
        ax.annotate('', xy=(WX, -GR * 0.80), xytext=(0, -GR * 0.80),
                    arrowprops=dict(arrowstyle='<->', color=accent,
                                    lw=1.2, mutation_scale=10))
        ax.text(WX / 2, -GR * 0.86, f'{WX:.0f}m', ha='center',
                fontsize=8.5, color=accent, fontweight='bold')

        # 과압 게이지
        _pressure_bar(ax, sc['overp_kPa'], accent)

        # 원인 분석 박스
        reason_txt = '\n'.join(f'  {r}' for r in sc['reasons'])
        ax.text(0.02, 0.25, reason_txt,
                transform=ax.transAxes, ha='left', va='bottom',
                fontsize=7, color=sc['reason_color'],
                bbox=dict(boxstyle='round,pad=0.55',
                          facecolor=sc['reason_bg'],
                          edgecolor=sc['reason_border'],
                          linewidth=1.8, alpha=0.95),
                zorder=30,
                path_effects=[pe.withStroke(linewidth=0.5,
                                            foreground=sc['reason_bg'])])

        # 상태 뱃지
        ax.text(0.99, 0.99, sc['status_text'],
                transform=ax.transAxes, ha='right', va='top',
                fontsize=12, fontweight='bold', color=sc['status_color'],
                bbox=dict(boxstyle='round,pad=0.45',
                          facecolor=sc['status_bg'],
                          edgecolor=sc['status_color'],
                          linewidth=2.5, alpha=0.97),
                zorder=30)

        ax.set_xlim(-GR, GR)
        ax.set_ylim(-GR, GR)
        ax.set_aspect('equal')
        ax.set_title(sc['title'], fontsize=12, fontweight='bold',
                     color=accent, pad=22)
        ax.text(0.5, 1.030, sc['subtitle'],
                transform=ax.transAxes, ha='center', fontsize=8.5,
                color=C_MUTED, style='italic')
        ax.set_xlabel('거리 (m)', fontsize=9, color=C_MUTED)
        ax.set_ylabel('거리 (m)', fontsize=9, color=C_MUTED)
        ax.tick_params(colors=C_MUTED, labelsize=8)

    # 하단 범례
    leg_items = [
        mpatches.Patch(fc=C_FATAL,   alpha=0.60, ec=C_FATAL,   lw=1.5,
                       label='사망 구역 (≥37.5 kW/m²)'),
        mpatches.Patch(fc=C_INJURY,  alpha=0.55, ec=C_INJURY,  lw=1.5,
                       label='부상 구역 (≥12.5 kW/m²)'),
        mpatches.Patch(fc=C_PAIN,    alpha=0.45, ec=C_PAIN,    lw=1.5,
                       label='통증 구역 (≥4.7 kW/m²)'),
        mpatches.Patch(fc=C_SAFE,    alpha=0.30, ec=C_SAFE,    lw=1.5,
                       label='방호 구역 (차단 유효)'),
        mpatches.Patch(fc='#37474F', alpha=0.90, label='방호벽 (온전)'),
        mpatches.Patch(fc='#607D8B', alpha=0.80, label='방호벽 잔해 (붕괴)'),
        Line2D([0],[0], color=C_INJURY, lw=2, ls='--',
               label='원래 위험 경계 (방호 전)'),
        Line2D([0],[0], color='#FF8F00', lw=2.5,
               label='H₂ 제트 방향'),
    ]
    # ── 범례 (3행 요약 패널 위에 배치) ─────────────────────────
    fig.legend(handles=leg_items, loc='lower center', ncol=8,
               fontsize=8.5, facecolor='#ECEFF1', edgecolor=C_SPINE,
               labelcolor=C_TEXT, bbox_to_anchor=(0.5, 0.245),
               framealpha=0.96, borderpad=0.7)

    # ══════════════════════════════════════════════════════════
    # 3행 요약 패널 (종합 안전 분석)
    # ══════════════════════════════════════════════════════════
    ax_sum = fig.add_subplot(gs[2, :])
    ax_sum.set_facecolor('#FAFAFA')
    for sp in ax_sum.spines.values():
        sp.set_edgecolor(C_SPINE)
        sp.set_linewidth(1.2)
    ax_sum.set_xticks([]); ax_sum.set_yticks([])

    ax_sum.text(0.5, 0.95, '■  종합 구조 안전 분석 요약',
                transform=ax_sum.transAxes, ha='center', va='top',
                fontsize=11, fontweight='bold', color=C_PRIMARY)

    # 4개 블록 배치
    blocks = [
        # (x_left, 타이틀, 내용 리스트, 색상)
        (0.01, '① 철근 보강 RC 극한 저항',
         [f"무근 임계: 균열 {CRACK_KPA:.1f} / 부분 {PARTIAL_KPA:.1f} / 전파 {FULL_KPA:.0f} kPa",
          f"철근비 ρ={_rebar_ratio:.2f}%  fy={_rebar_fy:.0f} MPa ({_rc_label})",
          (f"RC 극한 저항: {_p_rc:.1f} kPa  → 유효 임계: 부분 {PARTIAL_KPA_EFF:.1f} / 전파 {FULL_KPA_EFF:.0f} kPa"
           if _p_rc else "무근 — RC 보강 미적용 (ρ=0)  → 철근비 > 0 입력 시 활성화"),
          (f"안전여유: ×{_p_rc/PARTIAL_KPA:.1f} (무근 대비 {(_p_rc/PARTIAL_KPA - 1)*100:.0f}% 향상)"
           if _p_rc else "시나리오 패널에 무근 임계치 적용 중")],
         '#1565C0'),
        (0.26, '② SDOF 동적 응답 (100% 누출, Newmark-β EPP)',
         [f"Ec={_sdof_100['Ec_mpa']:.0f} MPa  Tn={_sdof_100['Tn']*1000:.1f} ms  "
          f"fn={_sdof_100['fn']:.1f} Hz  Ru={_sdof_100['Ru_kpa']:.1f} kPa",
          f"td≈{_sdof_100['td']*1000:.0f} ms  td/Tn={_sdof_100['ratio']:.2f}  →  {_sdof_100['regime']}하중",
          f"DLF={_sdof_100['DLF']:.2f}  동적 등가 압력={_sdof_100['demand_kpa']:.2f} kPa  "
          f"최대변위={_sdof_100['delta_max_mm']:.3f} mm",
          f"연성비 μ={_sdof_100['ductility']:.3f}  회전각 θ={_sdof_100['theta_deg']:.4f}°  "
          f"→  {_sdof_100['kr_state']}"],
         '#4A148C'),
        (0.51, '③ 방호벽 차폐 효과 (뒤 50m)',
         [f"방호벽 그림자 높이: {_shield['shadow_h']:.1f} m (보호대상 1.8m 기준)",
          f"열복사 차단율: {_shield['thermal_block']*100:.0f}%  "
          f"→ 뒤 50m 잔류 복사열 {(1-_shield['thermal_block'])*100:.0f}%",
          f"과압 투과율: {_shield['blast_attn']*100:.0f}%  "
          f"→ 뒤 50m 잔류 과압 ≈ {overp_100pct*_shield['blast_attn']:.2f} kPa",
          ('완전 차폐 영역 확보' if _shield['thermal_block'] > 0.9 else '부분 차폐 — 높이 증가 권고')],
         '#1B5E20'),
        (0.76, '④ 안전 이격 거리 최적화',
         [f"열복사 치사 반경: {_safe['d_fatal_r']:.1f} m  (부상: {_safe['d_injury_r']:.1f} m)",
          (f"현재 {WX:.0f}m → 권장 최소 {_safe['d_thermal_min']:.0f}m"
           + (f"  (+{_d_gap:.0f}m 이격 필요)" if _d_gap > 0 else "  (현 위치 충분)")),
          f"구조 안전 여부: {'안전' if _safe['d_struct_ok'] else '과압 위험'}  ({_rc_label})",
          f"현 위치 유지 시 최소 벽 높이: {_h_needed_50:.1f}m (뒤 50m 기준)",
          f"종합 판정: {_safe['status']}"],
         '#B71C1C'),
    ]

    block_bgs = {'#1565C0': '#E3F2FD', '#4A148C': '#F3E5F5',
                 '#1B5E20': '#E8F5E9', '#B71C1C': '#FFEBEE'}

    for bx, btitle, blines, bc in blocks:
        # 배경 박스
        bg_rect = plt.Rectangle((bx, 0.02), 0.238, 0.90,
                                 transform=ax_sum.transAxes,
                                 facecolor=block_bgs[bc], edgecolor=bc,
                                 linewidth=1.8, zorder=1)
        ax_sum.add_patch(bg_rect)
        # 타이틀 배경 바
        ax_sum.add_patch(plt.Rectangle((bx, 0.80), 0.238, 0.12,
                                       transform=ax_sum.transAxes,
                                       facecolor=bc, alpha=0.18, zorder=1))
        # 타이틀
        ax_sum.text(bx + 0.119, 0.875, btitle,
                    transform=ax_sum.transAxes, ha='center', va='center',
                    fontsize=8.5, fontweight='bold', color=bc, zorder=2)
        # 구분선
        ax_sum.plot([bx + 0.006, bx + 0.232], [0.79, 0.79],
                    transform=ax_sum.transAxes,
                    color=bc, lw=0.8, alpha=0.4, zorder=2)
        # 내용 줄 (줄 간격 0.14 로 조정)
        for li, line in enumerate(blines):
            ax_sum.text(bx + 0.010, 0.74 - li * 0.155, line,
                        transform=ax_sum.transAxes, ha='left', va='top',
                        fontsize=7.8, color=C_TEXT, zorder=2)

    out_path = os.path.join(output_dir, 'kr_blast_wall_destruction.png')
    plt.savefig(out_path, bbox_inches='tight', dpi=150, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'방호벽 붕괴 시나리오 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# D-2. 폭발 과압 기반 방호벽 붕괴 시나리오
# ══════════════════════════════════════════════════════════════

def generate_blast_explosion_wall_scenario(overp_radii, output_dir,
                                           wall_params=None,
                                           pressure_label='350bar'):
    """폭발 과압 기준 콘크리트 방호벽 붕괴 4단계 시나리오.

    - generate_blast_wall_destruction() 의 폭발 과압 버전
    - 열복사(kW/m²) 대신 폭발 과압(kPa) 기준으로 위험 구역 표시
    - 4개 패널 = 누출 크기 4단계 (0.1%, 1%, 10%, 100%)
    - 방호벽 손상 상태: WX vs overp 반경 비교로 동적 결정
    """

    # ── 방호벽 파라미터 ─────────────────────────────────────
    if wall_params is not None:
        WX  = float(wall_params.get('x',         100.0))
        WW  = float(wall_params.get('width',     100.0))
        WH  = float(wall_params.get('height',      3.0))
        WT  = float(wall_params.get('thickness',   0.3))
    else:
        WX, WW, WH, WT = 100.0, 100.0, 3.0, 0.3
    # 물리 두께 (최소 0.5m), 시각적으로는 WX 기준 비례 보정
    WHT    = max(WT / 2, WX * 0.022)   # WX=100m → WHT≈2.2m (시각적 최소치)
    WY_MIN = -WW / 2
    WY_MAX =  WW / 2

    # ── 4개 패널 = 누출 크기 인덱스 1~4 (0.1%~100%) ────────
    PANEL_LEAK_IDX  = [1, 2, 3, 4]
    PANEL_LEAK_LBLS = ['0.10%', '1%', '10%', '100%']

    # 실제 overp_radii 배열에서 패널별 반경 추출
    panel_radii = []
    for idx in PANEL_LEAK_IDX:
        if idx < len(overp_radii):
            panel_radii.append(overp_radii[idx])
        else:
            panel_radii.append({'fatality': 0.0, 'injury': 0.0, 'struct': 0.0})

    # ── 뷰 범위: 방호벽 위치·최대 과압 반경 기반 ───────────
    all_r = []
    for r in panel_radii:
        all_r += [r.get('fatality', 0), r.get('injury', 0), r.get('struct', 0)]
    max_overp_r = max(all_r) if all_r else 0.0
    _half_wall  = abs(WY_MAX) + 20
    GR = int(math.ceil(max(80.0, WX * 1.35, max_overp_r * 1.30, _half_wall) / 10) * 10)

    # ── 방호벽 손상 상태 결정 ────────────────────────────────
    def _wall_state(r):
        """WX vs 과압 반경 → 손상 상태 문자열."""
        f_r = r.get('fatality', 0.0)
        i_r = r.get('injury',   0.0)
        s_r = r.get('struct',   0.0)
        if WX <= f_r:  return 'destroyed'   # 방호벽이 사망 반경 안 → 완전 붕괴
        if WX <= i_r:  return 'partial'     # 부상 반경 안 → 부분 파괴
        if WX <= s_r:  return 'cracked'     # 구조 반경 안 → 균열
        return 'intact'                      # 모든 위험 반경 밖 → 온전

    # ── 내부 벽 그리기 함수 (4방향: 동·서·남·북) ──────────────
    def _brick_lines(ax, wx0, wy0, w, h, col='#263238'):
        brick_h = max(h / 8, 3)
        brick_w = max(w / 8, 3)
        for row_i, ry in enumerate(np.arange(wy0, wy0 + h, brick_h)):
            offset = (brick_w / 2) if (row_i % 2 == 1) else 0
            ax.plot([wx0, wx0 + w], [ry, ry], color=col, lw=0.5, alpha=0.4, zorder=12)
            for bx in np.arange(wx0 - offset, wx0 + w + brick_w, brick_w):
                if wx0 <= bx <= wx0 + w:
                    ax.plot([bx, bx], [ry, min(ry + brick_h, wy0 + h)],
                            color=col, lw=0.4, alpha=0.3, zorder=12)

    # 4방향 벽 위치 정의: (x0, y0, width, height, direction_label, label_x, label_y)
    # 방향 라벨은 벽 바깥쪽으로 충분히 이격 (안쪽 구역 라벨과 겹침 방지)
    def _wall_rects():
        """4개 벽의 Rectangle 파라미터 반환."""
        hw  = WY_MAX - WY_MIN   # 벽 폭
        off = max(WHT + 8, WX * 0.10)   # 라벨 이격거리 (최소 8m, WX 비례)
        return [
            (WX  - WHT, WY_MIN,  WHT * 2, hw,     '동(E)', WX  + off,   WY_MAX * 0.85),
            (-WX - WHT, WY_MIN,  WHT * 2, hw,     '서(W)', -WX - off,   WY_MIN * 0.85),
            (WY_MIN,    WX - WHT, hw,     WHT * 2, '북(N)', WY_MAX * 0.85, WX  + off),
            (WY_MIN,   -WX - WHT, hw,     WHT * 2, '남(S)', WY_MIN * 0.85, -WX - off),
        ]

    def _place_debris(ax, dx, dy, rng_):
        """파편 조각 하나 배치."""
        dw  = rng_.uniform(1.5, 7)
        dh  = rng_.uniform(1.0, 4)
        ang = rng_.uniform(0, 360)
        g   = rng_.uniform(0.28, 0.55)
        d   = Rectangle((dx - dw / 2, dy - dh / 2), dw, dh,
                         color=(g, g * 0.85, g * 0.75),
                         alpha=rng_.uniform(0.45, 0.88), zorder=9)
        t = matplotlib.transforms.Affine2D().rotate_deg_around(dx, dy, ang) + ax.transData
        d.set_transform(t)
        ax.add_patch(d)

    def _draw_wall_intact(ax):
        """4방향 온전한 방호벽."""
        for x0, y0, ww, hh, lbl, lx, ly in _wall_rects():
            ax.add_patch(Rectangle((x0, y0), ww, hh,
                                    color='#37474F', alpha=0.95, zorder=10,
                                    edgecolor='#546E7A', linewidth=1.5))
            _brick_lines(ax, x0, y0, ww, hh)
            ax.add_patch(Rectangle((x0 + 0.2, y0 + 1),
                                    max(0.3, ww * 0.2), hh - 2,
                                    color='white', alpha=0.07, zorder=11))
            ax.text(lx, ly, lbl, ha='center', va='center',
                    fontsize=7.5, color='#90A4AE', fontweight='bold', zorder=14)

    def _draw_wall_cracked(ax):
        """4방향 균열 방호벽."""
        rng = np.random.default_rng(42)
        for x0, y0, ww, hh, lbl, lx, ly in _wall_rects():
            ax.add_patch(Rectangle((x0, y0), ww, hh,
                                    color='#37474F', alpha=0.90, zorder=10,
                                    edgecolor='#546E7A', linewidth=1.5))
            _brick_lines(ax, x0, y0, ww, hh)
            # 균열 방사형 패턴 (벽 중앙 기준)
            cx = x0 + ww / 2
            cy = y0 + hh / 2
            for _ in range(rng.integers(4, 7)):
                angle = rng.uniform(0, 2 * np.pi)
                length = rng.uniform(4, min(14, max(ww, hh) * 0.4))
                pts_x, pts_y = [cx + rng.uniform(-1, 1)], [cy + rng.uniform(-1, 1)]
                for _ in range(4):
                    angle += rng.uniform(-0.4, 0.4)
                    pts_x.append(pts_x[-1] + (length / 4) * np.cos(angle))
                    pts_y.append(pts_y[-1] + (length / 4) * np.sin(angle))
                ax.plot(pts_x, pts_y, color='orange', lw=1.0, alpha=0.85,
                        zorder=13, solid_capstyle='round')
            ax.text(lx, ly, lbl, ha='center', va='center',
                    fontsize=7.5, color='#FFD600', fontweight='bold', zorder=14)
        ax.text(0, 0, '⚠ 균열 발생', ha='center', va='center',
                fontsize=8.5, color='#E65100', fontweight='bold', zorder=20,
                bbox=dict(boxstyle='round,pad=0.3', fc='#FFFDE7',
                          ec='#F57F17', lw=1.5, alpha=0.95))

    def _draw_wall_partial(ax):
        """4방향 부분 파괴 방호벽 (각 벽 2/3 잔존, 1/3 파괴)."""
        rng = np.random.default_rng(7)
        for x0, y0, ww, hh, lbl, lx, ly in _wall_rects():
            # 수직벽(동/서): 아래 2/3 잔존 → hh 기준
            # 수평벽(북/남): 왼쪽 2/3 잔존 → ww 기준
            if hh > ww:   # 수직벽 (동/서)
                h_rem = hh * 2 / 3
                ax.add_patch(Rectangle((x0, y0), ww, h_rem,
                                        color='#455A64', alpha=0.88, zorder=10,
                                        edgecolor='#78909C', linewidth=1.5))
                _brick_lines(ax, x0, y0, ww, h_rem)
                # 파쇄면 (불규칙 상단 경계)
                jx = [x0]
                jy = [y0 + h_rem]
                for _ in range(10):
                    jx.append(jx[-1] + rng.uniform(0.15, max(0.4, ww / 8)))
                    jy.append(y0 + h_rem + rng.uniform(-4, 4))
                jx.append(x0 + ww); jy.append(y0 + h_rem)
                ax.fill(jx, jy, color='#455A64', alpha=0.85, zorder=11)
                ax.plot(jx, jy, color='#B0BEC5', lw=1.0, alpha=0.9, zorder=12)
                # 파편 (벽 바깥 방향으로)
                cx = x0 + ww / 2
                out_dir = 1 if cx > 0 else -1
                for _ in range(8):
                    _place_debris(ax, cx + out_dir * rng.uniform(3, 35),
                                  y0 + h_rem + rng.uniform(2, 30), rng)
            else:          # 수평벽 (북/남)
                w_rem = ww * 2 / 3
                ax.add_patch(Rectangle((x0, y0), w_rem, hh,
                                        color='#455A64', alpha=0.88, zorder=10,
                                        edgecolor='#78909C', linewidth=1.5))
                _brick_lines(ax, x0, y0, w_rem, hh)
                # 파쇄면 (불규칙 오른쪽 경계)
                jx = [x0 + w_rem]
                jy = [y0]
                for _ in range(10):
                    jx.append(x0 + w_rem + rng.uniform(-4, 4))
                    jy.append(jy[-1] + rng.uniform(0.15, max(0.4, hh / 8)))
                jx.append(x0 + w_rem); jy.append(y0 + hh)
                ax.fill(jx, jy, color='#455A64', alpha=0.85, zorder=11)
                ax.plot(jx, jy, color='#B0BEC5', lw=1.0, alpha=0.9, zorder=12)
                # 파편 (벽 바깥 방향으로)
                cy = y0 + hh / 2
                out_dir = 1 if cy > 0 else -1
                for _ in range(8):
                    _place_debris(ax, x0 + w_rem + rng.uniform(2, 30),
                                  cy + out_dir * rng.uniform(3, 35), rng)
            ax.text(lx, ly, lbl, ha='center', va='center',
                    fontsize=7.5, color=C_INJURY, fontweight='bold', zorder=14)
        ax.text(0, 0, '부분 파괴', ha='center', va='center',
                fontsize=9, color=C_INJURY, fontweight='bold', zorder=20,
                bbox=dict(boxstyle='round,pad=0.3', fc='#FFF3E0',
                          ec=C_INJURY, lw=1.5, alpha=0.95))

    def _draw_wall_destroyed(ax):
        """4방향 완전 붕괴 방호벽."""
        rng = np.random.default_rng(99)
        # 충격파 링 (폭발 중심=0,0 기준)
        for sw_r, sw_a, sw_c in [
            (GR * 0.65, 0.05, 'white'),
            (GR * 0.45, 0.08, '#FFCC02'),
            (GR * 0.28, 0.12, '#FF6F00'),
            (GR * 0.15, 0.16, '#FF1744'),
        ]:
            ax.add_patch(Circle((0, 0), sw_r, fill=False,
                                edgecolor=sw_c, linewidth=2.2,
                                alpha=sw_a, linestyle=':', zorder=5))
        # 화염 코어
        for r_f, col_f, al_f in [
            (22, '#FF6F00', 0.40), (14, '#FF3D00', 0.55),
            (8,  '#FFAB00', 0.65), (4,  '#FFFFAA', 0.75),
        ]:
            ax.add_patch(Circle((0, 0), r_f, color=col_f, alpha=al_f, zorder=6))
        # 4방향 파편 (각 벽 위치 기준)
        for pc_x, pc_y in [(WX, 0), (-WX, 0), (0, WX), (0, -WX)]:
            for _ in range(9):
                _place_debris(ax,
                              pc_x + rng.uniform(-35, 35),
                              pc_y + rng.uniform(-35, 35), rng)
        # 연기 구름 (4방향)
        for sc_x, sc_y in [(WX, WY_MAX * 0.3), (-WX, WY_MAX * 0.3),
                           (0, WX + 15),        (0, -WX - 15)]:
            if abs(sc_x) < GR * 0.9 and abs(sc_y) < GR * 0.9:
                ax.add_patch(Ellipse((sc_x, sc_y), 20, 10,
                                     color='#37474F', alpha=0.15, zorder=7))
        ax.text(0, 0, '전체 붕괴', ha='center', va='center',
                fontsize=11, color=C_FATAL, fontweight='bold',
                zorder=20,
                path_effects=[pe.withStroke(linewidth=2, foreground='white')],
                bbox=dict(boxstyle='round,pad=0.3', fc='#FFEBEE',
                          ec=C_FATAL, lw=2, alpha=0.88))

    # ── 과압 게이지 바 ───────────────────────────────────────
    def _pressure_bar_overp(ax, r, accent):
        """방호벽 위치 과압 게이지 바."""
        # 방호벽 위치(WX)에서의 실제 과압 레벨 추정
        f_r = r.get('fatality', 0.0)
        i_r = r.get('injury',   0.0)
        s_r = r.get('struct',   0.0)
        if WX <= f_r:
            overp_kPa = OVERP_THRESHOLDS['fatality'] / 1000
        elif WX <= i_r:
            overp_kPa = OVERP_THRESHOLDS['injury'] / 1000
        elif WX <= s_r:
            overp_kPa = OVERP_THRESHOLDS['struct'] / 1000
        else:
            # WX가 모든 위험 반경 밖이면 대략적으로 감쇠 추정 (struct/2)
            overp_kPa = max(OVERP_THRESHOLDS['struct'] / 1000 * 0.3, 0.5)

        bx, by = 0.70, 0.03
        bw, bh = 0.28, 0.16
        ax.add_patch(FancyBboxPatch((bx, by), bw, bh,
                                    boxstyle='round,pad=0.01',
                                    transform=ax.transAxes,
                                    facecolor='#F0F4F8', edgecolor=C_SPINE,
                                    linewidth=1.2, zorder=20, alpha=0.96))
        ax.text(bx + bw / 2, by + bh - 0.025,
                f'방호벽 과압  {overp_kPa:.1f} kPa',
                transform=ax.transAxes, ha='center', va='top',
                fontsize=8, color=C_PRIMARY, fontweight='bold', zorder=22)
        bar_x, bar_y = bx + 0.025, by + 0.04
        bar_w, bar_h = bw - 0.05, 0.045
        ax.add_patch(Rectangle((bar_x, bar_y), bar_w, bar_h,
                                transform=ax.transAxes,
                                facecolor='#F7F9FC', edgecolor='#EEF2F7',
                                lw=0.8, zorder=21))
        max_p = 100.0
        fill  = min(overp_kPa / max_p, 1.0)
        fc = '#00E676' if overp_kPa < 6.9 else (
             '#FFD600' if overp_kPa < 17 else (
             '#FF6D00' if overp_kPa < 83 else '#FF1744'))
        ax.add_patch(Rectangle((bar_x, bar_y), bar_w * fill, bar_h,
                                transform=ax.transAxes,
                                facecolor=fc, alpha=0.9, zorder=22))
        for lim, lc_ in [(6.9, '#40C4FF'), (17, '#FFD600'), (83, '#FF1744')]:
            lx_ = bar_x + bar_w * (lim / max_p)
            ax.add_patch(Rectangle((lx_ - 0.003, bar_y - 0.006),
                                   0.006, bar_h + 0.012,
                                   transform=ax.transAxes,
                                   facecolor=lc_, alpha=0.95, zorder=23))
        ax.text(bx + 0.01, by + 0.015,
                '● 구조: 6.9  ● 부상: 17  ● 사망: 83 kPa',
                transform=ax.transAxes, ha='left', va='bottom',
                fontsize=5.5, color='#78909C', zorder=23)

    # ── 패널별 시나리오 메타 ─────────────────────────────────
    PANEL_META = [
        {
            'title':   '① 소규모 누출 — 방호벽 온전',
            'bg':      '#F7F9FC',
            'accent':  C_SAFE,
            'reasons': [
                f'누출 크기: 0.10% 오리피스',
                f'방호벽 위치: 누출원 {WX:.0f}m',
                f'구조 손상 임계 과압: 6.9 kPa',
                '판정: 방호벽 손상 없음 (온전)',
            ],
            'reason_color': '#1B5E20', 'reason_bg': 'white', 'reason_border': '#2E7D32',
            'status_text': 'OK  구조 안전', 'status_color': '#00E676', 'status_bg': 'white',
        },
        {
            'title':   '② 중규모 누출 — 균열 시작',
            'bg':      '#FFFDE7',
            'accent':  C_PAIN,
            'reasons': [
                f'누출 크기: 1% 오리피스',
                f'방호벽 위치: 누출원 {WX:.0f}m',
                '구조 과압 임계(6.9 kPa) 도달',
                '판정: 표면 균열 발생, 교체 권고',
            ],
            'reason_color': '#E65100', 'reason_bg': 'white', 'reason_border': '#F57F17',
            'status_text': '!  균열 경보', 'status_color': '#FFD600', 'status_bg': 'white',
        },
        {
            'title':   '③ 대형 누출 — 부분 파괴',
            'bg':      '#FFF3E0',
            'accent':  C_INJURY,
            'reasons': [
                f'누출 크기: 10% 오리피스',
                '부상 과압 임계(17 kPa) 초과',
                '비보강 콘크리트 피로 파괴',
                '판정: 상단 1/3 파괴, 차폐 50% 저하',
            ],
            'reason_color': '#BF360C', 'reason_bg': 'white', 'reason_border': '#E64A19',
            'status_text': 'FAIL  부분 붕괴', 'status_color': C_INJURY, 'status_bg': 'white',
        },
        {
            'title':   '④ 완전 누출 — 방호벽 붕괴',
            'bg':      '#FFEBEE',
            'accent':  C_FATAL,
            'reasons': [
                '누출 크기: 100% 오리피스 (완전 파열)',
                '사망 과압 임계(83 kPa) 초과',
                '폭연→폭굉 전이(DDT) 가능',
                '판정: 방호벽 완전 붕괴, 보호 기능 상실',
            ],
            'reason_color': '#7F1D1D', 'reason_bg': '#FFEBEE', 'reason_border': '#C62828',
            'status_text': 'FAIL  완전 붕괴', 'status_color': C_FATAL, 'status_bg': '#FFEBEE',
        },
    ]

    # ── 그림 생성 ─────────────────────────────────────────────
    fig = plt.figure(figsize=(26, 22), dpi=150)
    fig.patch.set_facecolor('#ECEFF1')

    fig.text(0.5, 0.975,
             '폭발 과압 기반  콘크리트 방호벽 붕괴 시나리오  —  4방향(동·서·남·북) · 4단계',
             fontsize=15, fontweight='bold', color=C_TEXT, ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.952,
             f'방호벽 4방향 배치: 누출원에서 각 {WX:.0f}m  ·  폭 {abs(WY_MAX-WY_MIN):.0f}m  ·'
             f'  높이 {WH:.1f}m  ·  두께 {WT:.2f}m  ·  KGS FP216 기준 {pressure_label}',
             fontsize=10, color=C_MUTED, ha='center', va='top')

    # 단계 인디케이터
    stage_colors = [C_SAFE, C_PAIN, C_INJURY, C_FATAL]
    stage_labels  = ['안전', '균열', '부분 파괴', '완전 붕괴']
    for si, (sc_, slbl) in enumerate(zip(stage_colors, stage_labels)):
        sx = 0.13 + si * 0.25
        fig.text(sx, 0.935, f'● 단계 {si+1}', fontsize=9, color=sc_,
                 ha='center', fontweight='bold',
                 path_effects=[pe.withStroke(linewidth=1, foreground='white')])
        fig.text(sx, 0.922, slbl, fontsize=8, color=sc_, ha='center', alpha=0.8)
        if si < 3:
            fig.text(sx + 0.125, 0.928, '──▶', fontsize=9, color='#EEF2F7', ha='center')

    gs = gridspec.GridSpec(2, 2, figure=fig, hspace=0.40, wspace=0.22,
                           left=0.04, right=0.97, top=0.91, bottom=0.05)

    theta = np.linspace(0, 2 * np.pi, 300)

    ZONE_KEYS   = ['struct',   'injury',   'fatality']
    ZONE_COLORS = [C_OVERP_S,  C_OVERP_I,  C_OVERP_F]
    ZONE_ALPHAS = [0.22,        0.32,        0.45]
    ZONE_LBLS   = ['구조 손상\n≥6.9 kPa', '부상\n≥17 kPa', '사망\n≥83 kPa']

    for idx, (r, meta, leak_lbl) in enumerate(
            zip(panel_radii, PANEL_META, PANEL_LEAK_LBLS)):

        row, col = divmod(idx, 2)
        ax = fig.add_subplot(gs[row, col])
        ax.set_facecolor(meta['bg'])
        ax.grid(True, alpha=0.10, color='#1E2D40', linewidth=0.7)
        for sp in ax.spines.values():
            sp.set_color('#1E3050'); sp.set_linewidth(1.5)

        wstate = _wall_state(r)
        accent = meta['accent']

        # ── 패널 뷰 범위 (루프 초반에 계산) ─────────────────────
        max_r_p = max(r.get('struct', 0), r.get('injury', 0),
                      r.get('fatality', 0), 2.0)
        VR = max(WX * 1.30, max_r_p * 1.3, abs(WY_MAX) + 20)
        VR = int(math.ceil(VR / 10) * 10)

        # ── 폭발 과압 위험 구역 (방사형, 글로우 포함) ────────
        # 구역별 라벨 각도: 서로 다른 방향으로 분산하여 겹침 방지
        ZONE_ANGLES = [155, 135, 112]   # struct / injury / fatality (° 단위)
        for zone_idx, (zone_key, color, alpha, zone_lbl) in enumerate(zip(
                ZONE_KEYS, ZONE_COLORS, ZONE_ALPHAS, ZONE_LBLS)):
            rad = r.get(zone_key, 0.0)
            if rad <= 0:
                continue
            xs = rad * np.cos(theta)
            ys = rad * np.sin(theta)
            # ── 4방향 방호벽 차단 효과 ──
            sf = {'intact': 0.04, 'cracked': 0.15, 'partial': 0.55}.get(wstate, 1.0)
            xs_p = xs.astype(float).copy()
            ys_p = ys.astype(float).copy()
            if sf < 1.0:
                m = xs_p > WX;   xs_p[m] = WX  + (xs_p[m] - WX)  * sf
                m = xs_p < -WX;  xs_p[m] = -WX + (xs_p[m] + WX)  * sf
                m = ys_p > WX;   ys_p[m] = WX  + (ys_p[m] - WX)  * sf
                m = ys_p < -WX;  ys_p[m] = -WX + (ys_p[m] + WX)  * sf
            _glow(ax, 0, 0, rad, color, zorder=2)
            ax.fill(xs_p, ys_p, color=color, alpha=alpha, zorder=3)
            ax.plot(xs, ys, '--', color=color, lw=1.0, alpha=0.30, zorder=4)
            ax.plot(xs_p, ys_p, '-', color=color, lw=2.0, alpha=0.85, zorder=5)
            # 반경 라벨 — 구역별 고정 각도로 분산 배치
            ang = np.radians(ZONE_ANGLES[zone_idx])
            # 라벨 위치: 반경이 작으면 원 밖으로 내보내고, 크면 원 안쪽 68%
            min_lbl_r = VR * 0.12   # 충전기 박스 밖으로 나갈 최소 거리
            lbl_r = max(rad * 1.15, min_lbl_r) if rad < VR * 0.18 else rad * 0.68
            lx = lbl_r * np.cos(ang)
            ly = lbl_r * np.sin(ang)
            if abs(lx) < GR * 0.88 and abs(ly) < GR * 0.88:
                _badge(ax, lx, ly,
                       f'{zone_lbl}\n{rad:.1f}m',
                       color, fontsize=6.5, zorder=9)

        # ── 충격파 링 (시각적 장식) ──────────────────────────
        max_r_vis = r.get('struct', r.get('injury', r.get('fatality', GR * 0.3)))
        if max_r_vis > 0:
            for sw_mult, sw_alpha in [(1.15, 0.06), (1.35, 0.04), (1.55, 0.025)]:
                ax.add_patch(Circle((0, 0), max_r_vis * sw_mult, fill=False,
                                    edgecolor='white', linewidth=1.5,
                                    alpha=sw_alpha, linestyle=':', zorder=2))

        # ── 보호 구역 (4방향 방호벽 뒤) ──────────────────────
        if wstate in ('intact', 'cracked'):
            sc_col  = C_SAFE if wstate == 'intact' else C_PAIN
            sc_alph = 0.10 if wstate == 'intact' else 0.06
            lim = VR * 0.96
            # 라벨은 방호벽 바깥 중간 지점에 배치 (벽 방향 라벨과 겹치지 않도록
            # WY_MIN/WY_MAX 범위 밖인 동·서·남·북 모서리 방향으로 이동)
            lbl_d  = min(WX + (VR - WX) * 0.60, lim * 0.90)
            lbl_off = abs(WY_MAX) * 0.55   # 중앙에서 벗어나 방향 라벨 회피
            # 동(E)
            ax.fill_betweenx([WY_MIN, WY_MAX], WX + WHT, lim,
                             alpha=sc_alph, color=sc_col, zorder=1)
            ax.text(lbl_d, lbl_off, '보호구역', ha='center', va='center',
                    color=sc_col, fontsize=6.0, alpha=0.60, zorder=2)
            # 서(W)
            ax.fill_betweenx([WY_MIN, WY_MAX], -lim, -WX - WHT,
                             alpha=sc_alph, color=sc_col, zorder=1)
            ax.text(-lbl_d, -lbl_off, '보호구역', ha='center', va='center',
                    color=sc_col, fontsize=6.0, alpha=0.60, zorder=2)
            # 북(N)
            ax.fill_between([WY_MIN, WY_MAX], WX + WHT, lim,
                            alpha=sc_alph, color=sc_col, zorder=1)
            ax.text(lbl_off, lbl_d, '보호구역', ha='center', va='center',
                    color=sc_col, fontsize=6.0, alpha=0.60, zorder=2)
            # 남(S)
            ax.fill_between([WY_MIN, WY_MAX], -lim, -WX - WHT,
                            alpha=sc_alph, color=sc_col, zorder=1)
            ax.text(-lbl_off, -lbl_d, '보호구역', ha='center', va='center',
                    color=sc_col, fontsize=6.0, alpha=0.60, zorder=2)

        # ── 방호벽 그리기 ────────────────────────────────────
        if wstate == 'intact':
            _draw_wall_intact(ax)
        elif wstate == 'cracked':
            _draw_wall_cracked(ax)
        elif wstate == 'partial':
            _draw_wall_partial(ax)
        else:
            _draw_wall_destroyed(ax)

        # ── H2 충전기 박스 (누출원) ──────────────────────────
        bw_ = VR * 0.10
        bh_ = VR * 0.13
        ax.add_patch(Rectangle((-bw_ / 2, -bh_ / 2), bw_, bh_,
                                color='#EEF2F7', alpha=0.95, zorder=14,
                                edgecolor='#2979FF', linewidth=1.8))
        ax.text(0, bh_ * 0.12, 'H₂', ha='center', va='center',
                fontsize=VR * 0.22, color='#82B1FF', fontweight='bold', zorder=15)
        ax.text(0, -bh_ * 0.28, 'H2 충전기', ha='center', va='center',
                fontsize=max(5.5, VR * 0.10), color='#90CAF9',
                fontweight='bold', zorder=15)

        # ── KGS 5m 안전 경계 (원형) — 우하단 45° 방향으로 라벨 배치 ──
        ax.add_patch(Circle((0, 0), 5, fill=False,
                            edgecolor='#4A7FA5', lw=1.5, ls=':', alpha=0.75, zorder=5))
        # 45° 방향(우하단)에 라벨: 구역 배지(135° 방향)와 반대 방향
        _kgs_r = max(VR * 0.10, 6.0)
        ax.text(_kgs_r * 0.70, -_kgs_r * 0.70, 'KGS 5m',
                fontsize=6.0, color='#4A7FA5', ha='center', va='center',
                bbox=dict(fc=meta['bg'], alpha=0.78, ec='#4A7FA5',
                          boxstyle='round,pad=0.3', lw=0.7), zorder=6)

        # ── 거리 화살표 (동/북 방향, VR 기준) ────────────────
        # 동(E): x축 — 하단 15% 영역 (원인 박스와 분리)
        ax.annotate('', xy=(WX, -VR * 0.78), xytext=(0, -VR * 0.78),
                    arrowprops=dict(arrowstyle='<->', color=accent,
                                    lw=1.2, mutation_scale=10))
        ax.text(WX / 2, -VR * 0.84, f'동/서 {WX:.0f}m',
                ha='center', fontsize=7.5, color=accent, fontweight='bold', zorder=25)
        # 북(N): y축 — 우측 여백으로 이동 (원인 박스가 좌하단에 있으므로)
        ax.annotate('', xy=(VR * 0.82, WX), xytext=(VR * 0.82, 0),
                    arrowprops=dict(arrowstyle='<->', color=accent,
                                    lw=1.0, mutation_scale=8))
        ax.text(VR * 0.91, WX / 2, f'남/북\n{WX:.0f}m',
                ha='center', fontsize=6.5, color=accent, fontweight='bold',
                rotation=90, zorder=25)

        # ── 과압 게이지 바 ───────────────────────────────────
        _pressure_bar_overp(ax, r, accent)

        # ── 원인 분석 박스 — 좌하단 고정 (거리 화살표와 겹치지 않도록) ──
        reason_txt = '\n'.join(f'  {s}' for s in meta['reasons'])
        ax.text(0.02, 0.02, reason_txt,
                transform=ax.transAxes, ha='left', va='bottom',
                fontsize=7, color=meta['reason_color'],
                bbox=dict(boxstyle='round,pad=0.50',
                          facecolor=meta['reason_bg'],
                          edgecolor=meta['reason_border'],
                          linewidth=1.8, alpha=0.96),
                zorder=30,
                path_effects=[pe.withStroke(linewidth=0.5,
                                            foreground=meta['reason_bg'])])

        # ── 상태 뱃지 ─────────────────────────────────────────
        ax.text(0.99, 0.99, meta['status_text'],
                transform=ax.transAxes, ha='right', va='top',
                fontsize=12, fontweight='bold', color=meta['status_color'],
                bbox=dict(boxstyle='round,pad=0.45',
                          facecolor=meta['status_bg'],
                          edgecolor=meta['status_color'],
                          linewidth=2.5, alpha=0.97),
                zorder=30)

        ax.set_xlim(-VR, VR)
        ax.set_ylim(-VR, VR)
        ax.set_aspect('equal')
        ax.set_title(meta['title'], fontsize=12, fontweight='bold',
                     color=accent, pad=22)
        ax.text(0.5, 1.030,
                f'누출 크기 {leak_lbl}  ·  방호벽 상태: {wstate}',
                transform=ax.transAxes, ha='center', fontsize=8.5,
                color=C_MUTED, style='italic')
        ax.set_xlabel('거리 (m)', fontsize=9, color=C_MUTED)
        ax.set_ylabel('거리 (m)', fontsize=9, color=C_MUTED)
        ax.tick_params(colors=C_MUTED, labelsize=8)

    # ── 하단 범례 ─────────────────────────────────────────────
    leg_items = [
        mpatches.Patch(fc=C_OVERP_F, alpha=0.55, ec=C_OVERP_F, lw=1.5,
                       label=f'사망 구역 (≥{OVERP_THRESHOLDS["fatality"]/1000:.0f} kPa)'),
        mpatches.Patch(fc=C_OVERP_I, alpha=0.45, ec=C_OVERP_I, lw=1.5,
                       label=f'부상 구역 (≥{OVERP_THRESHOLDS["injury"]/1000:.0f} kPa)'),
        mpatches.Patch(fc=C_OVERP_S, alpha=0.35, ec=C_OVERP_S, lw=1.5,
                       label=f'구조 손상 구역 (≥{OVERP_THRESHOLDS["struct"]/1000:.1f} kPa)'),
        mpatches.Patch(fc=C_SAFE,    alpha=0.30, ec=C_SAFE,    lw=1.5,
                       label='방호 구역 (차단 유효)'),
        mpatches.Patch(fc='#37474F', alpha=0.90, label='방호벽 (온전)'),
        mpatches.Patch(fc='#607D8B', alpha=0.80, label='방호벽 잔해 (붕괴)'),
        Line2D([0], [0], color='white', lw=1.5, ls=':',
               label='충격파 링'),
        Line2D([0], [0], color=C_OVERP_F, lw=2, ls='--',
               label='원래 위험 경계 (방호 전)'),
    ]
    fig.legend(handles=leg_items, loc='lower center', ncol=8,
               fontsize=9, facecolor='#ECEFF1', edgecolor=C_SPINE,
               labelcolor=C_TEXT, bbox_to_anchor=(0.5, 0.005),
               framealpha=0.96, borderpad=0.7)

    out_path = os.path.join(output_dir, 'kr_blast_explosion_wall_scenario.png')
    plt.savefig(out_path, bbox_inches='tight', dpi=150, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'폭발 방호벽 붕괴 시나리오 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# D-2. 극한 폭발 시나리오 (차량BLEVE / 저장탱크 파열 / 밀폐공간 누적)
# ══════════════════════════════════════════════════════════════

def generate_extreme_explosion_scenarios(output_dir, wall_params=None,
                                         pressure_label='350bar', rel_params=None,
                                         station_params=None):
    """차량 탱크 BLEVE · 저장 탱크 파열 · 밀폐 공간 누적 폭발 3종 시각화.

    HyRAM TNT 당량법 + 4방향 방호벽 차단 효과.
    과압 기준: 사망 ≥83 kPa · 부상 ≥17 kPa · 구조손상 ≥6.9 kPa

    rel_params가 전달되면 실제 충전소 입력값(압력·배관 지름)에서
    시나리오별 H2 질량을 자동 산출한다. 없으면 표준 기본값 사용.
    """
    from matplotlib.patches import Ellipse as _Ellipse
    from matplotlib.lines import Line2D

    # ── 실제 충전소 입력값 기반 시나리오 질량 계산 ──────────
    def _compute_scenario_masses():
        """rel_params에서 실제 압력·배관 지름 기반으로 H2 질량을 계산."""
        try:
            import hyram.phys as _phys
            p  = _required_input(rel_params, 'rel_p', '극한 폭발 시나리오')
            t  = _required_input(rel_params, 'rel_t', '극한 폭발 시나리오')
            ap = _required_input(rel_params, 'amb_p', '극한 폭발 시나리오')
            at = _required_input(rel_params, 'amb_t', '극한 폭발 시나리오')
            pd = _required_input(rel_params, 'pipe_d', '극한 폭발 시나리오')
            cd = float(rel_params.get('discharge', 1.0))

            # 방출 유체 밀도 (실제 압력·온도 기반 실기체)
            rel_fluid = _phys.Fluid(species='H2', T=t, P=p)
            rho = rel_fluid.rho        # kg/m³

            # ① 차량 탱크 BLEVE — 350/700bar Type-IV 탱크 35L 기준
            V_car = 0.035              # m³ (35L)
            m_bleve = rho * V_car

            # ② 충전소 버퍼 뱅크 파열 — 합산 500L 기준
            V_buf = 0.500              # m³ (500L)
            m_storage = rho * V_buf

            # ③ 밀폐 공간 누적 폭발 — 100% 전체 배관 누출 × 5분 누적
            amb_fluid = _phys.Fluid(species='H2', T=at, P=ap)
            orif_full = _phys.Orifice(pd, Cd=cd)
            jet_full  = _phys.Jet(rel_fluid, orif_full, amb_fluid,
                                   verbose=False, suppressWarnings=True)
            mdot      = jet_full.mass_flow_rate     # kg/s
            acc_time  = 300.0                       # 5분 (300초) 누적 가정
            m_confined = mdot * acc_time

            return {
                'bleve':   {'m_h2': max(m_bleve,    0.5),  'rho': rho, 'vol_L': V_car * 1000, 'mdot': None},
                'storage': {'m_h2': max(m_storage,  1.0),  'rho': rho, 'vol_L': V_buf * 1000, 'mdot': None},
                'confined':{'m_h2': max(m_confined, 0.5),  'rho': rho, 'vol_L': None, 'mdot': mdot},
            }
        except Exception as _e:
            log.warning(f'극한 시나리오 질량 계산 실패, 기본값 사용: {_e}')
            return None   # → 아래에서 기본값으로 대체

    # rel_params가 있으면 실제값 계산, 없거나 실패하면 KGS 표준 기본값
    _sc_m = _compute_scenario_masses() if rel_params is not None else None
    _DEFAULT = {
        'bleve':   {'m_h2': 5.0,  'rho': None, 'vol_L': 35.0,  'mdot': None},
        'storage': {'m_h2': 50.0, 'rho': None, 'vol_L': 500.0, 'mdot': None},
        'confined':{'m_h2': 15.0, 'rho': None, 'vol_L': None,  'mdot': None},
    }
    sc_m = _sc_m if _sc_m is not None else _DEFAULT

    # ── 방호벽 파라미터 ─────────────────────────────────────
    if wall_params is not None:
        WX  = float(wall_params.get('x',         100.0))
        WW  = float(wall_params.get('width',     100.0))
        WH  = float(wall_params.get('height',      3.0))
        WT  = float(wall_params.get('thickness',   0.3))
    else:
        WX, WW, WH, WT = 100.0, 100.0, 3.0, 0.3
    WHT    = max(WT / 2, WX * 0.022)
    WY_MIN = -WW / 2
    WY_MAX =  WW / 2

    # ── TNT 당량법으로 과압 반경 계산 ───────────────────────
    H2_HOC   = 120e6        # J/kg  (수소 연소열)
    BLAST_TNT = 4.68e6      # J/kg  (TNT 에너지)
    P0       = 101325.0     # Pa

    def _tnt_radii(m_h2_kg, eta):
        """HyRAM Kingery-Bulmash 보간으로 과압 반경 계산."""
        try:
            import hyram.phys as _phys
            w_tnt = eta * m_h2_kg * H2_HOC / BLAST_TNT
            # Jet 객체는 TNT 방법의 형식 요건 — 실제 rel_params 값 사용
            _rp   = rel_params
            _amb  = _phys.Fluid(species='H2',
                                T=_required_input(_rp, 'amb_t', 'TNT 등가 시나리오'),
                                P=_required_input(_rp, 'amb_p', 'TNT 등가 시나리오'))
            _rel  = _phys.Fluid(species='H2',
                                T=_required_input(_rp, 'rel_t', 'TNT 등가 시나리오'),
                                P=_required_input(_rp, 'rel_p', 'TNT 등가 시나리오'))
            _orif = _phys.Orifice(_required_input(_rp, 'pipe_d', 'TNT 등가 시나리오'),
                                  Cd=float(_rp.get('discharge', 1.0)))
            _jet  = _phys.Jet(_rel, _orif, _amb,
                              verbose=False, suppressWarnings=True)
            from hyram.phys._unconfined_overpressure import TNT_method as _TNT
            _tnt = _TNT(_jet, equivalence_factor=eta)
            _tnt.equiv_TNT_mass = w_tnt          # 직접 세팅
            dists = np.concatenate([
                np.linspace(0.5,  60.0, 300),
                np.linspace(60.0, 600.0, 400),
            ])
            locs = [[float(d), 0.0, 0.0] for d in dists]
            ops  = np.array(_tnt.calc_overpressure(locs))
            result = {'w_tnt': w_tnt}
            for k, th in [('fatality', 83000), ('injury', 17000), ('struct', 6900)]:
                mask = ops >= th
                result[k] = float(dists[mask][-1]) if mask.any() else 0.0
            return result
        except Exception as e:
            log.warning(f'극한 시나리오 과압 계산 실패: {e}')
            return {'w_tnt': 0, 'fatality': 0, 'injury': 0, 'struct': 0}

    # ── 3개 극한 시나리오 정의 (실제 충전소 입력값 기반) ────
    _m_b  = sc_m['bleve']['m_h2']
    _m_s  = sc_m['storage']['m_h2']
    _m_c  = sc_m['confined']['m_h2']
    _rho  = sc_m['bleve']['rho']           # kg/m³ (None이면 미계산)
    _mdot = sc_m['confined']['mdot']       # kg/s  (None이면 미계산)

    _rho_str  = f', ρ={_rho:.1f} kg/m³' if _rho else ''
    _mdot_str = f', 유량={_mdot:.3f} kg/s' if _mdot else ''

    SCENARIOS = [
        {
            'id':      'bleve',
            'title':   '① 차량 탱크 과열 (BLEVE)',
            'subtitle': f'{pressure_label} Type-IV 탱크 화재 과열 → 물리 파열',
            'icon':    '🚗💥',
            'accent':  '#E65100',
            'bg':      '#FFF8E1',
            'status_text':  'BLEVE',
            'status_color': '#E65100',
            'status_bg':    '#FFF3E0',
            'm_h2':    _m_b,
            'eta':     0.10,
            'reasons': [
                f'수소 질량: {_m_b:.2f} kg  ({pressure_label}, 탱크 35L{_rho_str})',
                'TNT 당량 계수: 10%  (BLEVE, CCPS 압력용기 파열)',
                '열 방사 + 파열 충격파 복합 하중',
                '화구(Fireball) 지름 ≈ 10m, 지속 ~2초',
            ],
            'reason_color': '#BF360C', 'reason_bg': '#FFF8E1', 'reason_border': '#E65100',
        },
        {
            'id':      'storage',
            'title':   '② 충전소 저장 탱크 파열',
            'subtitle': f'{pressure_label} 버퍼 뱅크 피로 균열 → 급격 파열',
            'icon':    '🛢️💥',
            'accent':  '#6A1B9A',
            'bg':      '#F3E5F5',
            'status_text':  '저장탱크 파열',
            'status_color': '#6A1B9A',
            'status_bg':    '#EDE7F6',
            'm_h2':    _m_s,
            'eta':     0.05,
            'reasons': [
                f'수소 질량: {_m_s:.2f} kg  ({pressure_label}, 버퍼 뱅크 500L{_rho_str})',
                'TNT 당량 계수: 5%  (비폐쇄, CCPS 기본값)',
                '급격한 압력 해제 → 충격파 + 비산 파편',
                '충전소 정기 점검 주기 관리 필수',
            ],
            'reason_color': '#4A148C', 'reason_bg': '#F3E5F5', 'reason_border': '#6A1B9A',
        },
        {
            'id':      'confined',
            'title':   '③ 밀폐 공간 누적 폭발',
            'subtitle': f'배관 100% 누출 × 5분 누적 → 지연 점화 (폭연)',
            'icon':    '🏠💥',
            'accent':  '#C62828',
            'bg':      '#FFEBEE',
            'status_text':  '밀폐폭발',
            'status_color': '#C62828',
            'status_bg':    '#FFCDD2',
            'm_h2':    _m_c,
            'eta':     0.25,
            'reasons': [
                f'수소 질량: {_m_c:.2f} kg  (100% 누출 × 300s{_mdot_str})',
                'TNT 당량 계수: 25%  (밀폐 폭연, BST 고속 화염)',
                '환기 불량 시 LFL~UFL 구름 급격 성장',
                '가장 큰 과압 — 반드시 방폭 환기 설비 필요',
            ],
            'reason_color': '#B71C1C', 'reason_bg': '#FFEBEE', 'reason_border': '#C62828',
        },
    ]

    # 과압 반경 계산
    for sc in SCENARIOS:
        r = _tnt_radii(sc['m_h2'], sc['eta'])
        sc['radii']  = r
        sc['w_tnt']  = r['w_tnt']
        sc['f_r']    = r['fatality']
        sc['i_r']    = r['injury']
        sc['s_r']    = r['struct']

    # 배관 100% 누출 (비교 기준) — rel_params 있으면 실제 배관 기준 질량 사용
    if rel_params is not None:
        try:
            import hyram.phys as _phys2
            _p2  = _required_input(rel_params, 'rel_p', '밀폐공간 시나리오')
            _t2  = _required_input(rel_params, 'rel_t', '밀폐공간 시나리오')
            _ap2 = _required_input(rel_params, 'amb_p', '밀폐공간 시나리오')
            _at2 = _required_input(rel_params, 'amb_t', '밀폐공간 시나리오')
            _pd2 = _required_input(rel_params, 'pipe_d', '밀폐공간 시나리오')
            _cd2 = float(rel_params.get('discharge', 1.0))
            _rf2 = _phys2.Fluid(species='H2', T=_t2, P=_p2)
            _af2 = _phys2.Fluid(species='H2', T=_at2, P=_ap2)
            _oj2 = _phys2.Orifice(_pd2, Cd=_cd2)
            _jt2 = _phys2.Jet(_rf2, _oj2, _af2, verbose=False, suppressWarnings=True)
            _m_base = _jt2.mass_flow_rate * 300.0  # 5분 누출량 (비교 기준)
        except Exception:
            _m_base = 1.023
    else:
        _m_base = 1.023
    r_base = _tnt_radii(max(_m_base, 0.01), 0.03)

    # ── 방호벽 손상 상태 판정 ────────────────────────────────
    def _wstate(sc):
        if WX <= sc['f_r']:  return 'destroyed'
        if WX <= sc['i_r']:  return 'partial'
        if WX <= sc['s_r']:  return 'cracked'
        return 'intact'

    for sc in SCENARIOS:
        sc['wstate'] = _wstate(sc)

    # ── 뷰 범위 ─────────────────────────────────────────────
    all_r = [sc['s_r'] for sc in SCENARIOS] + [WX]
    GR = int(math.ceil(max(WX * 1.35, max(all_r) * 1.25, abs(WY_MAX) + 20) / 10) * 10)

    # ── 그림 구성 ────────────────────────────────────────────
    fig = plt.figure(figsize=(26, 20), dpi=150)
    fig.patch.set_facecolor('#ECEFF1')

    fig.text(0.5, 0.978,
             f'극한 폭발 시나리오  —  차량 BLEVE · 저장탱크 파열 · 밀폐공간 누적',
             fontsize=16, fontweight='bold', color=C_TEXT, ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.954,
             f'4방향 방호벽 ({WX:.0f}m)  ·  폭 {WW:.0f}m  ·  높이 {WH:.1f}m  ·  두께 {WT:.2f}m  ·  {pressure_label} 수소 충전소',
             fontsize=10, color=C_MUTED, ha='center', va='top')

    gs = gridspec.GridSpec(
        2, 3, figure=fig,
        height_ratios=[2.5, 1.0],
        hspace=0.42, wspace=0.22,
        left=0.04, right=0.97, top=0.93, bottom=0.05,
    )

    theta = np.linspace(0, 2 * np.pi, 360)

    # ─────────────────────────────────────────────────────────
    # 상단 3개 패널
    # ─────────────────────────────────────────────────────────
    for ci, sc in enumerate(SCENARIOS):
        ax = fig.add_subplot(gs[0, ci])
        ax.set_facecolor(sc['bg'])
        ax.grid(True, alpha=0.35, color=C_GRID, linewidth=0.6)
        for sp in ax.spines.values():
            sp.set_color(sc['accent']); sp.set_linewidth(1.5)

        wstate  = sc['wstate']
        accent  = sc['accent']
        f_r, i_r, s_r = sc['f_r'], sc['i_r'], sc['s_r']

        # 패널별 뷰 범위
        max_r_p = max(s_r, 2.0)
        VR = max(WX * 1.30, max_r_p * 1.25, abs(WY_MAX) + 20)
        VR = int(math.ceil(VR / 10) * 10)

        # ── 4방향 방호벽 보호 구역 ─────────────────────────
        if wstate in ('intact', 'cracked'):
            sc_col  = C_SAFE if wstate == 'intact' else C_PAIN
            sc_alph = 0.09
            lim     = VR * 0.96
            lbl_d   = min(WX + (VR - WX) * 0.50, lim * 0.87)
            for _fill_args in [
                {'x1': WX + WHT, 'x2': lim,      'y': [WY_MIN, WY_MAX], 'horiz': False},
                {'x1': -lim,     'x2': -WX - WHT, 'y': [WY_MIN, WY_MAX], 'horiz': False},
                {'x1': WX + WHT, 'x2': lim,      'y': [WY_MIN, WY_MAX], 'horiz': True},
                {'x1': -lim,     'x2': -WX - WHT, 'y': [WY_MIN, WY_MAX], 'horiz': True},
            ]:
                if _fill_args['horiz']:
                    ax.fill_between(_fill_args['y'], _fill_args['x1'], _fill_args['x2'],
                                    alpha=sc_alph, color=sc_col, zorder=1)
                else:
                    ax.fill_betweenx(_fill_args['y'], _fill_args['x1'], _fill_args['x2'],
                                     alpha=sc_alph, color=sc_col, zorder=1)
            for lx_, ly_ in [(lbl_d, 0), (-lbl_d, 0), (0, lbl_d), (0, -lbl_d)]:
                ax.text(lx_, ly_, '보호\n구역', ha='center', va='center',
                        color=sc_col, fontsize=6, alpha=0.65, zorder=2)

        # ── 과압 구역 (글로우 + 채우기) ────────────────────
        shield_factors = {'intact': 0.04, 'cracked': 0.15,
                          'partial': 0.55, 'destroyed': 1.0}
        sf = shield_factors[wstate]
        zone_data = [
            (s_r, C_OVERP_S, 0.20, f'구조손상\n{s_r:.1f}m',  30),
            (i_r, C_OVERP_I, 0.30, f'부상\n{i_r:.1f}m',      55),
            (f_r, C_OVERP_F, 0.45, f'사망\n{f_r:.1f}m',      75),
        ]
        for rad, color, alpha, lbl, badge_deg in zone_data:
            if rad <= 0:
                continue
            xs = rad * np.cos(theta)
            ys = rad * np.sin(theta)
            xs_p = xs.astype(float).copy()
            ys_p = ys.astype(float).copy()
            if sf < 1.0:
                m = xs_p > WX;  xs_p[m] = WX  + (xs_p[m] - WX)  * sf
                m = xs_p < -WX; xs_p[m] = -WX + (xs_p[m] + WX)  * sf
                m = ys_p > WX;  ys_p[m] = WX  + (ys_p[m] - WX)  * sf
                m = ys_p < -WX; ys_p[m] = -WX + (ys_p[m] + WX)  * sf
            _glow(ax, 0, 0, rad, color, zorder=2)
            ax.fill(xs_p, ys_p, color=color, alpha=alpha, zorder=3)
            ax.plot(xs, ys,   '--', color=color, lw=0.9, alpha=0.28, zorder=4)
            ax.plot(xs_p, ys_p, '-', color=color, lw=1.8, alpha=0.85, zorder=5)
            # 반경 라벨 — 구역별 각도 분산 (겹침 방지)
            ang_ = np.radians(badge_deg)
            lx_ = rad * 0.65 * np.cos(ang_)
            ly_ = rad * 0.65 * np.sin(ang_)
            if abs(lx_) < VR * 0.88 and abs(ly_) < VR * 0.88:
                _badge(ax, lx_, ly_, lbl, color, fontsize=6.5, zorder=9)

        # ── 충격파 장식 링 ──────────────────────────────────
        if s_r > 0:
            for mult, alph in [(1.12, 0.06), (1.30, 0.04), (1.50, 0.025)]:
                ax.add_patch(Circle((0, 0), s_r * mult, fill=False,
                                    edgecolor='white', lw=1.4,
                                    alpha=alph, ls=':', zorder=2))

        # ── 4방향 방호벽 그리기 ─────────────────────────────
        hw   = WY_MAX - WY_MIN
        WALLS_4 = [
            (WX - WHT,   WY_MIN,  WHT * 2, hw),     # 동(E)
            (-WX - WHT,  WY_MIN,  WHT * 2, hw),     # 서(W)
            (WY_MIN,     WX - WHT, hw,   WHT * 2),  # 북(N)
            (WY_MIN,    -WX - WHT, hw,   WHT * 2),  # 남(S)
        ]
        W_DIRS = [('동', WX + WHT + 5, 0),
                  ('서', -WX - WHT - 5, 0),
                  ('북', 0, WX + WHT + 5),
                  ('남', 0, -WX - WHT - 5)]

        rng_w = np.random.default_rng(42 + ci)
        for (x0, y0, ww, hh), (dlbl, dlx, dly) in zip(WALLS_4, W_DIRS):
            if wstate == 'intact':
                w_col, w_alph, w_ec = '#37474F', 0.95, '#546E7A'
                ax.add_patch(Rectangle((x0, y0), ww, hh,
                                        color=w_col, alpha=w_alph, zorder=10,
                                        edgecolor=w_ec, linewidth=1.5))
            elif wstate == 'cracked':
                ax.add_patch(Rectangle((x0, y0), ww, hh,
                                        color='#37474F', alpha=0.90, zorder=10,
                                        edgecolor='#546E7A', linewidth=1.5))
                # 균열선
                for _ in range(4):
                    cx_ = x0 + ww / 2 + rng_w.uniform(-ww * 0.3, ww * 0.3)
                    cy_ = y0 + hh / 2 + rng_w.uniform(-hh * 0.3, hh * 0.3)
                    ang_ = rng_w.uniform(0, 2 * np.pi)
                    ln  = rng_w.uniform(3, min(10, max(ww, hh) * 0.35))
                    ax.plot([cx_, cx_ + ln * np.cos(ang_)],
                            [cy_, cy_ + ln * np.sin(ang_)],
                            color='orange', lw=0.9, alpha=0.85, zorder=13)
            elif wstate == 'partial':
                # 아래/왼쪽 2/3 잔존
                if hh > ww:
                    h_rem = hh * 2 / 3
                    ax.add_patch(Rectangle((x0, y0), ww, h_rem,
                                            color='#455A64', alpha=0.88, zorder=10,
                                            edgecolor='#78909C', linewidth=1.2))
                else:
                    w_rem = ww * 2 / 3
                    ax.add_patch(Rectangle((x0, y0), w_rem, hh,
                                            color='#455A64', alpha=0.88, zorder=10,
                                            edgecolor='#78909C', linewidth=1.2))
                # 파편 3개
                for _ in range(3):
                    px_ = x0 + ww / 2 + rng_w.uniform(-25, 25)
                    py_ = y0 + hh / 2 + rng_w.uniform(-25, 25)
                    pw_ = rng_w.uniform(2, 6); ph_ = rng_w.uniform(1, 3.5)
                    pa_ = rng_w.uniform(0, 360); pg_ = rng_w.uniform(0.3, 0.6)
                    deb = Rectangle((px_ - pw_ / 2, py_ - ph_ / 2), pw_, ph_,
                                    color=(pg_, pg_, pg_), alpha=0.75, zorder=9)
                    t_  = matplotlib.transforms.Affine2D().rotate_deg_around(
                        px_, py_, pa_) + ax.transData
                    deb.set_transform(t_)
                    ax.add_patch(deb)
            else:  # destroyed
                # 잔해만
                for _ in range(5):
                    px_ = x0 + ww / 2 + rng_w.uniform(-35, 35)
                    py_ = y0 + hh / 2 + rng_w.uniform(-35, 35)
                    pw_ = rng_w.uniform(1.5, 7); ph_ = rng_w.uniform(1, 4)
                    pa_ = rng_w.uniform(0, 360); pg_ = rng_w.uniform(0.25, 0.55)
                    deb = Rectangle((px_ - pw_ / 2, py_ - ph_ / 2), pw_, ph_,
                                    color=(pg_, pg_ * 0.8, pg_ * 0.7),
                                    alpha=0.80, zorder=8)
                    t_  = matplotlib.transforms.Affine2D().rotate_deg_around(
                        px_, py_, pa_) + ax.transData
                    deb.set_transform(t_)
                    ax.add_patch(deb)

            ax.text(dlx, dly, dlbl, ha='center', va='center',
                    fontsize=7, color='#90A4AE', fontweight='bold', zorder=14)

        # 방호벽 손상 상태 중앙 텍스트
        if wstate == 'cracked':
            ax.text(0, 0, '⚠ 균열', ha='center', va='center', fontsize=9,
                    color='#E65100', fontweight='bold', zorder=20,
                    bbox=dict(boxstyle='round,pad=0.3', fc='#FFFDE7',
                              ec='#F57F17', lw=1.5, alpha=0.95))
        elif wstate == 'partial':
            ax.text(0, 0, '부분 파괴', ha='center', va='center', fontsize=9,
                    color=C_INJURY, fontweight='bold', zorder=20,
                    bbox=dict(boxstyle='round,pad=0.3', fc='#FFF3E0',
                              ec=C_INJURY, lw=1.5, alpha=0.95))
        elif wstate == 'destroyed':
            # 화염 코어
            for r_f_, c_f_, a_f_ in [(20,'#FF6F00',0.4),(12,'#FF3D00',0.55),(6,'#FFFFAA',0.7)]:
                ax.add_patch(Circle((0, 0), r_f_, color=c_f_, alpha=a_f_, zorder=6))
            ax.text(0, 0, '붕괴!', ha='center', va='center', fontsize=11,
                    color=C_FATAL, fontweight='bold', zorder=20,
                    bbox=dict(boxstyle='round,pad=0.3', fc='#FFEBEE',
                              ec=C_FATAL, lw=2, alpha=0.90))

        # ── H2 충전기 박스 ──────────────────────────────────
        bw_ = min(VR * 0.10, 14.0); bh_ = min(VR * 0.13, 18.0)
        ax.add_patch(Rectangle((-bw_ / 2, -bh_ / 2), bw_, bh_,
                                color='#EEF2F7', alpha=0.95, zorder=14,
                                edgecolor='#2979FF', linewidth=1.8))
        ax.text(0, bh_ * 0.10, 'H₂', ha='center', va='center',
                fontsize=min(VR * 0.22, 13), color='#82B1FF', fontweight='bold', zorder=15)
        ax.text(0, -bh_ * 0.28, 'H2 충전소', ha='center', va='center',
                fontsize=min(max(5, VR * 0.09), 8), color='#2979FF',
                fontweight='bold', zorder=15)

        # ── KGS 5m 원형 경계 ────────────────────────────────
        ax.add_patch(Circle((0, 0), 5, fill=False,
                            edgecolor='#4A7FA5', lw=1.3, ls=':', alpha=0.7, zorder=5))

        # ── 방호벽 거리 화살표 ──────────────────────────────
        ax.annotate('', xy=(WX, -VR * 0.82), xytext=(0, -VR * 0.82),
                    arrowprops=dict(arrowstyle='<->', color=accent,
                                    lw=1.1, mutation_scale=9))
        ax.text(WX / 2, -VR * 0.89, f'{WX:.0f}m',
                ha='center', fontsize=7.5, color=accent, fontweight='bold')

        # ── 정보 박스 ───────────────────────────────────────
        info_lines = [
            f'H₂ 질량: {sc["m_h2"]:.0f} kg',
            f'TNT 당량: {sc["eta"]*100:.0f}%  →  {sc["w_tnt"]:.1f} kg TNT',
        ] + sc['reasons']
        ax.text(0.02, 0.02, '\n'.join(f'  {s}' for s in info_lines),
                transform=ax.transAxes, ha='left', va='bottom',
                fontsize=6.8, color=sc['reason_color'],
                bbox=dict(boxstyle='round,pad=0.5',
                          facecolor=sc['reason_bg'],
                          edgecolor=sc['reason_border'],
                          linewidth=1.5, alpha=0.94),
                zorder=30)

        # ── 방호벽 상태 배지 ────────────────────────────────
        wstate_kor = {'intact':'✓ 구조 안전', 'cracked':'⚠ 균열 경보',
                      'partial':'FAIL 부분 붕괴', 'destroyed':'FAIL 완전 붕괴'}
        wstate_col = {'intact':C_SAFE, 'cracked':C_PAIN,
                      'partial':C_INJURY, 'destroyed':C_FATAL}
        ax.text(0.99, 0.99, wstate_kor[wstate],
                transform=ax.transAxes, ha='right', va='top',
                fontsize=11, fontweight='bold', color=wstate_col[wstate],
                bbox=dict(boxstyle='round,pad=0.42', facecolor=sc['bg'],
                          edgecolor=wstate_col[wstate], linewidth=2.3, alpha=0.97),
                zorder=30)

        # ── 시나리오 배지 ────────────────────────────────────
        ax.text(0.01, 0.99, sc['status_text'],
                transform=ax.transAxes, ha='left', va='top',
                fontsize=9, fontweight='bold', color=sc['status_color'],
                bbox=dict(boxstyle='round,pad=0.32', facecolor=sc['status_bg'],
                          edgecolor=sc['status_color'], linewidth=1.5, alpha=0.93),
                zorder=30)

        ax.set_xlim(-VR, VR); ax.set_ylim(-VR, VR)
        ax.set_aspect('equal')
        ax.set_title(sc['title'], fontsize=11.5, fontweight='bold',
                     color=accent, pad=18)
        ax.text(0.5, 1.025, sc['subtitle'],
                transform=ax.transAxes, ha='center', fontsize=8,
                color=C_MUTED, style='italic')
        ax.set_xlabel('거리 (m)', fontsize=8.5, color=C_MUTED)
        ax.set_ylabel('거리 (m)', fontsize=8.5, color=C_MUTED)
        ax.tick_params(colors=C_MUTED, labelsize=8)

    # ─────────────────────────────────────────────────────────
    # 하단: 시나리오별 비교 바차트 (3개 패널 병합)
    # ─────────────────────────────────────────────────────────
    ax_bar = fig.add_subplot(gs[1, :])
    ax_bar.set_facecolor(C_PANEL)
    ax_bar.grid(axis='y', alpha=0.15, color=C_GRID)
    for sp in ax_bar.spines.values():
        sp.set_color(C_SPINE)

    # 기준 시나리오 포함 4개 비교
    comp_scenarios = [
        ('배관\n100% 누출', r_base, '#607D8B'),
    ] + [(sc['title'].split('—')[0].strip().replace('① ','').replace('② ','').replace('③ ',''),
          sc['radii'], sc['accent']) for sc in SCENARIOS]

    n_comp = len(comp_scenarios)
    x_pos  = np.arange(n_comp)
    width  = 0.22

    bar_configs = [
        ('사망 ≥83 kPa',    'fatality', C_OVERP_F, -width),
        ('부상 ≥17 kPa',    'injury',   C_OVERP_I,  0),
        ('구조손상 ≥6.9 kPa','struct',   C_OVERP_S,  width),
    ]
    for lbl, key, col, offset in bar_configs:
        vals = [r[key] for _, r, _ in comp_scenarios]
        bars = ax_bar.bar(x_pos + offset, vals, width * 0.88,
                          color=col, alpha=0.78, label=lbl,
                          edgecolor=col, linewidth=0.8)
        for bar_, v in zip(bars, vals):
            if v > 0:
                ax_bar.text(bar_.get_x() + bar_.get_width() / 2,
                            v + 0.8, f'{v:.0f}m',
                            ha='center', va='bottom', fontsize=7.5, color=col)

    # 방호벽 위치 기준선
    ax_bar.axhline(WX, color='#90A4AE', lw=1.5, ls='--', alpha=0.85, zorder=5)
    ax_bar.text(n_comp - 0.45, WX + 1.5,
                f'방호벽 위치 {WX:.0f}m',
                fontsize=8.5, color='#90A4AE', va='bottom')

    max_val = max(sc['s_r'] for sc in SCENARIOS)
    ax_bar.set_ylim(0, max(max_val * 1.35, WX * 1.15))
    ax_bar.set_xticks(x_pos)
    ax_bar.set_xticklabels(
        [name for name, _, _ in comp_scenarios],
        color=C_TEXT, fontsize=9.5, fontweight='bold')
    ax_bar.set_ylabel('위험 반경 (m)', fontsize=10, color=C_MUTED)
    ax_bar.set_title('시나리오별 폭발 과압 위험 반경 비교  (배관 누출 기준 → 극한 시나리오)',
                     color=C_TEXT, fontsize=11, fontweight='bold', pad=8)
    ax_bar.tick_params(labelsize=8.5, colors=C_MUTED)
    ax_bar.legend(loc='upper left', fontsize=9, facecolor=C_PANEL,
                  edgecolor=C_SPINE, labelcolor=C_TEXT, framealpha=0.92, ncol=3)

    # ── 전체 범례 ─────────────────────────────────────────────
    leg_items = [
        mpatches.Patch(fc=C_OVERP_F, alpha=0.55, ec=C_OVERP_F, lw=1.5,
                       label='사망 구역 (≥83 kPa)'),
        mpatches.Patch(fc=C_OVERP_I, alpha=0.45, ec=C_OVERP_I, lw=1.5,
                       label='부상 구역 (≥17 kPa)'),
        mpatches.Patch(fc=C_OVERP_S, alpha=0.35, ec=C_OVERP_S, lw=1.5,
                       label='구조 손상 구역 (≥6.9 kPa)'),
        mpatches.Patch(fc=C_SAFE,    alpha=0.30, ec=C_SAFE,    lw=1.5,
                       label='방호 구역 (4방향 차단)'),
        mpatches.Patch(fc='#37474F', alpha=0.90, label='방호벽 (온전)'),
        mpatches.Patch(fc='#455A64', alpha=0.85, label='방호벽 (부분 손상)'),
        Line2D([0], [0], color=C_SPINE,   lw=1.5, ls=':',  label='충격파 링'),
        Line2D([0], [0], color=C_OVERP_F, lw=1.8, ls='--', label='원래 위험 경계 (방호 전)'),
    ]
    fig.legend(handles=leg_items, loc='lower center', ncol=8,
               fontsize=8.5, facecolor='#ECEFF1', edgecolor=C_SPINE,
               labelcolor=C_TEXT, bbox_to_anchor=(0.5, 0.003),
               framealpha=0.96, borderpad=0.7)

    out_path = os.path.join(output_dir, 'kr_extreme_explosion_scenarios.png')
    plt.savefig(out_path, bbox_inches='tight', dpi=150, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'극한 폭발 시나리오 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# E. 내부 동심원도 플롯
# ══════════════════════════════════════════════════════════════

def _plot_concentric(thermal_radii, overp_radii, leak_freqs,
                     locations, loc_x, output_dir, pressure_label='350bar'):
    """동심원도 v2 — 다크 테마 + 글로우."""
    n_leaks = len(thermal_radii)
    OCC_COL = ['#00E5FF', '#E040FB', '#69F0AE', '#FFD740',
               '#FF6E40', '#40C4FF', '#EA80FC', '#B9F6CA']

    fig = plt.figure(figsize=(24, 17), facecolor='#ECEFF1')
    fig.text(0.5, 0.978,
             f'KGS FP216  위험 구역 동심원도  ·  {pressure_label} 수소 충전소',
             fontsize=17, fontweight='bold', color=C_TEXT, ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.953,
             '누출 크기 5단계  ·  열복사(실선)  +  과압(점선)  ·  KGS FP216 기준',
             fontsize=10, color=C_MUTED, ha='center', va='top')

    gs = gridspec.GridSpec(2, 3, figure=fig, hspace=0.38, wspace=0.22,
                           left=0.04, right=0.97, top=0.935, bottom=0.06)

    ZONE_INFO = [
        ('pain',     C_PAIN,   '통증', '≥4.7 kW/m²'),
        ('injury',   C_INJURY, '부상', '≥12.5 kW/m²'),
        ('fatality', C_FATAL,  '사망', '≥37.5 kW/m²'),
    ]

    for idx in range(5):
        row, col = divmod(idx, 3)
        ax = fig.add_subplot(gs[row, col])
        _dark_ax(ax)

        if idx >= n_leaks:
            ax.axis('off'); continue

        tr  = thermal_radii[idx]
        or_ = overp_radii[idx]

        all_radii  = [tr.get('pain', 0), tr.get('injury', 0), tr.get('fatality', 0),
                      or_.get('struct', 0), or_.get('injury', 0), or_.get('fatality', 0)]
        max_hazard = max(all_radii)
        max_loc    = float(np.max(loc_x)) if len(loc_x) > 0 else 10.0
        max_r      = max(max_hazard * 1.35, max_loc * 2.2, 15.0)

        ax.set_aspect('equal')
        ax.set_xlim(-max_r, max_r)
        ax.set_ylim(-max_r * 0.55, max_r)

        # 열복사 구역 (글로우 + 선명한 테두리) — 각도 엇갈려 라벨 겹침 방지
        ZONE_ANGLES = [38, 58, 75]  # 통증·부상·사망 각각 다른 각도
        for (zone_key, color, lbl_kr, thresh_str), badge_ang in zip(ZONE_INFO, ZONE_ANGLES):
            r = tr.get(zone_key, 0)
            if r <= 0: continue
            _glow(ax, 0, 0, r, color, zorder=2)
            _ring(ax, r, color, lw=2.2, ls='-', alpha=1.0, zorder=5)
            # 반경 라벨 — 구역별 각도 분산
            ang = np.radians(badge_ang)
            lx, ly = r * 0.68 * np.cos(ang), r * 0.68 * np.sin(ang)
            _badge(ax, lx, ly,
                   f'{lbl_kr}  {r:.0f}m',
                   color, fontsize=7.5, zorder=9)

        # 과압 구역 (점선) — 오른쪽 수평선에 라벨 부착
        for zone_key, color, lw_, ov_ang in [
            ('struct',   C_OVERP_S, 1.8, 20),
            ('injury',   C_OVERP_I, 1.8, 340),
            ('fatality', C_OVERP_F, 2.2, 305),
        ]:
            r = or_.get(zone_key, 0)
            if r <= 0: continue
            _ring(ax, r, color, lw=lw_, ls='--', alpha=0.85, zorder=4)
            if r < max_r * 0.92:
                ang_r = np.radians(ov_ang)
                ax.text(r * 0.75 * np.cos(ang_r), r * 0.75 * np.sin(ang_r),
                        f'{r:.0f}m', color=color, fontsize=6.5, ha='center',
                        va='center', zorder=9,
                        path_effects=[pe.withStroke(linewidth=2, foreground='white')])

        # 누출원 (글로우 마커)
        for ms_, al_ in [(38, 0.07), (24, 0.15), (14, 0.32)]:
            ax.plot(0, 0, 'o', color=C_PRIMARY, ms=ms_, alpha=al_, zorder=12)
        ax.plot(0, 0, 's', color=C_PRIMARY, ms=9, zorder=13,
                markeredgecolor='#82B1FF', markeredgewidth=1.5)
        ax.text(-max_r * 0.06, max_r * 0.08, '충전기',
                color='#82B1FF', fontsize=8.5, fontweight='bold',
                ha='right', zorder=14)

        # 재실자
        y_offs = [30, -38, 30, -38, 30, -38, 30, -38]
        for j, loc in enumerate(locations):
            c  = OCC_COL[j % len(OCC_COL)]
            yo = y_offs[j % len(y_offs)]
            ax.plot(loc[0], 0, 'o', color=c, ms=18, alpha=0.15, zorder=10)
            ax.plot(loc[0], 0, 'o', color=c, ms=8, zorder=11,
                    markeredgecolor='white', markeredgewidth=1.0)
            ax.annotate(f'{loc[0]:.0f}m', xy=(loc[0], 0),
                        xytext=(0, yo), textcoords='offset points',
                        fontsize=8.5, color=c, fontweight='bold', ha='center',
                        arrowprops=dict(arrowstyle='-', color=c, lw=0.7, alpha=0.5),
                        bbox=dict(boxstyle='round,pad=0.22', fc=C_PANEL,
                                  ec=c, lw=0.8, alpha=0.90), zorder=12)

        # KGS 경계
        bd = KR_SAFETY_DISTANCES.get('dispenser_to_boundary', 8.0)
        if bd <= max_r:
            ax.axvline(x=bd, color=C_SAFE, ls=':', lw=1.6, alpha=0.80, zorder=6)
            ax.text(bd + max_r * 0.03, max_r * 0.80,
                    f'KGS\n{bd}m', color=C_SAFE, fontsize=7.5, fontweight='bold',
                    ha='left',
                    bbox=dict(boxstyle='round,pad=0.2', fc=C_PANEL,
                              ec=C_SAFE, lw=0.9, alpha=0.90))

        lc   = LEAK_PALETTE[idx]
        freq = leak_freqs[idx] if idx < len(leak_freqs) else 0.0
        ax.set_title(f'{LEAK_LABELS[idx]} 누출',
                     fontsize=12, fontweight='bold', color=lc, pad=10)
        ax.text(0.5, 1.025, f'빈도  {freq:.2e} /yr',
                transform=ax.transAxes, ha='center', fontsize=8.5, color=C_MUTED)
        ax.set_xlabel('거리 (m)', fontsize=9)
        ax.set_ylabel('거리 (m)', fontsize=9)

    # 범례 패널 (우하단)
    ax_leg = fig.add_subplot(gs[1, 2])
    ax_leg.set_facecolor(C_PANEL)
    ax_leg.axis('off')
    for sp in ax_leg.spines.values():
        sp.set_color(C_SPINE); sp.set_linewidth(1.3)

    leg_items = [
        mpatches.Patch(fc=C_FATAL,   alpha=0.50, ec='#FF6B6B', lw=1.8,
                       label='열복사 사망  ≥ 37.5 kW/m²'),
        mpatches.Patch(fc=C_INJURY,  alpha=0.50, ec='#FFB74D', lw=1.8,
                       label='열복사 부상  ≥ 12.5 kW/m²'),
        mpatches.Patch(fc=C_PAIN,    alpha=0.50, ec='#FFF176', lw=1.8,
                       label='열복사 통증  ≥ 4.7 kW/m²'),
        mpatches.Patch(fc='none',    alpha=0,    label=''),
        Line2D([0],[0], color=C_OVERP_F, lw=2.2, ls='--',
               label='과압 사망  ≥ 83 kPa'),
        Line2D([0],[0], color=C_OVERP_I, lw=2.0, ls='--',
               label='과압 부상  ≥ 17 kPa'),
        Line2D([0],[0], color=C_OVERP_S, lw=1.8, ls='--',
               label='구조물손상  ≥ 6.9 kPa'),
        mpatches.Patch(fc='none',    alpha=0,    label=''),
        Line2D([0],[0], color=C_PRIMARY, lw=0, marker='s', ms=9,
               markerfacecolor=C_PRIMARY, label='충전기 (누출원)'),
        Line2D([0],[0], color=OCC_COL[0], lw=0, marker='o', ms=9,
               markerfacecolor=OCC_COL[0], label='재실자 위치'),
        Line2D([0],[0], color=C_SAFE, lw=1.8, ls=':',
               label='KGS 이격 경계'),
    ]
    ax_leg.legend(handles=leg_items, loc='center', fontsize=10,
                  labelcolor=C_TEXT, frameon=False,
                  title='◆  범례', title_fontsize=11.5)

    out_path = os.path.join(output_dir, 'kr_concentric_zones.png')
    fig.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='#ECEFF1')
    plt.close(fig)
    return out_path


# ══════════════════════════════════════════════════════════════
# F. HyRAM 화염 컨투어
# ══════════════════════════════════════════════════════════════

def _generate_flame_contour(rel_params, output_dir):
    from hyram.phys import api as phys_api
    pipe_d = rel_params['pipe_d']
    amb = phys_api.create_fluid(
        species=rel_params['rel_species'],
        temp=rel_params['amb_t'], pres=rel_params['amb_p'])
    rel = phys_api.create_fluid(
        species=rel_params['rel_species'],
        temp=rel_params['rel_t'], pres=rel_params['rel_p'],
        phase=rel_params.get('rel_phase', None))
    out_path = os.path.join(output_dir, 'kr_flame_contour.png')
    phys_api.jet_flame_analysis(
        amb_fluid=amb, rel_fluid=rel, orif_diam=pipe_d,
        dis_coeff=rel_params.get('discharge', 1.0),
        rel_humid=_required_input(rel_params, 'rel_humid', '화염 분포 해석'),
        nozzle_key=rel_params.get('nozzle', 'yuce'),
        create_temp_plot=True,
        temp_plot_filename=out_path,
        temp_plot_title='100% 누출 - 제트화염 온도 분포 (K)',
        create_flux_plot=False, analyze_flux=False,
        output_dir=output_dir, verbose=False)
    return out_path if os.path.exists(out_path) else None


# ══════════════════════════════════════════════════════════════
# G. PLL 기여도 차트
# ══════════════════════════════════════════════════════════════

def generate_pll_contribution_chart(analysis_dict, output_dir):
    leak_results = analysis_dict.get('leak_results', [])
    if not leak_results:
        return None

    _LEAK_LABELS  = ['0.01%', '0.1%', '1%', '10%', '100%']
    _LEAK_COLORS  = ['#42A5F5', '#26C6DA', '#66BB6A', '#FFA726', '#EF5350']
    pll_by_leak   = [lr.get('pll', 0.0) or 0.0 for lr in leak_results]
    pll_jet   = sum(lr.get('pll_jet_fire',   0.0) or 0.0 for lr in leak_results)
    pll_exp   = sum(lr.get('pll_explosion',  0.0) or 0.0 for lr in leak_results)
    pll_total = analysis_dict.get('total_pll', sum(pll_by_leak))
    pll_other = max(pll_total - pll_jet - pll_exp, 0.0)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 7.5))
    fig.patch.set_facecolor(C_BG)
    fig.text(0.5, 0.96, '누출 시나리오별 PLL 기여도 분석',
             fontsize=14, fontweight='bold', color=C_TEXT, ha='center')

    for ax in (ax1, ax2):
        ax.set_facecolor(C_PANEL)

    valid = [(v, l, c) for v, l, c in zip(pll_by_leak, _LEAK_LABELS, _LEAK_COLORS) if v > 0]
    if valid:
        vals, lbls, cols = zip(*valid)
        weds, txts, atxts = ax1.pie(
            vals, labels=lbls, colors=cols,
            autopct=lambda p: f'{p:.1f}%' if p > 1 else '',
            startangle=140, pctdistance=0.76,
            wedgeprops=dict(edgecolor=C_BG, linewidth=2.0))
        for at in atxts: at.set_fontsize(10); at.set_fontweight('bold'); at.set_color(C_TEXT)
        for t  in txts:  t.set_fontsize(11); t.set_color(C_TEXT)
    ax1.set_title('누출 크기별 PLL 기여도', fontsize=12, fontweight='bold',
                  color=C_TEXT, pad=14)
    ax1.text(0, 0, f'총 PLL\n{pll_total:.2e}', ha='center', va='center',
             fontsize=10, fontweight='bold', color=C_TEXT)

    sc_vals  = [pll_jet, pll_exp, pll_other]
    sc_lbls  = ['제트화염', '폭발', '기타/무점화']
    sc_cols  = ['#FF7043', '#AB47BC', '#78909C']
    valid2 = [(v, l, c) for v, l, c in zip(sc_vals, sc_lbls, sc_cols) if v > 0]
    if valid2:
        v2, l2, c2 = zip(*valid2)
        weds2, txts2, atxts2 = ax2.pie(
            v2, labels=l2, colors=c2,
            autopct=lambda p: f'{p:.1f}%' if p > 1 else '',
            startangle=140, pctdistance=0.73,
            wedgeprops=dict(edgecolor=C_BG, linewidth=2.0))
        for at in atxts2: at.set_fontsize(10); at.set_fontweight('bold'); at.set_color(C_TEXT)
        for t  in txts2:  t.set_fontsize(11); t.set_color(C_TEXT)
    ax2.set_title('시나리오 유형별 PLL 기여도', fontsize=12, fontweight='bold',
                  color=C_TEXT, pad=14)

    plt.tight_layout(rect=[0, 0, 1, 0.93])
    out_path = os.path.join(output_dir, 'kr_pll_contribution.png')
    plt.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'PLL 기여도 차트 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# H. KGS 안전 이격 거리 판정표  (전면 리디자인)
# ══════════════════════════════════════════════════════════════

def generate_safety_distance_table(thermal_radii, overp_radii, pressure_label, output_dir):
    KGS_MIN = {
        'thermal_fatal':  8.0, 'thermal_injury': 5.0, 'thermal_pain':   5.0,
        'overp_fatal':    5.0, 'overp_injury':   5.0,
    }
    tr  = thermal_radii[-1] if thermal_radii else {}
    or_ = overp_radii[-1]   if overp_radii   else {}

    rows = [
        ('열복사 사망 구역', '≥ 37.5 kW/m²', tr.get('fatality',  0.0),
         KGS_MIN['thermal_fatal'],   C_FATAL),
        ('열복사 부상 구역', '≥ 12.5 kW/m²', tr.get('injury',    0.0),
         KGS_MIN['thermal_injury'],  C_INJURY),
        ('열복사 통증 구역', '≥ 4.7 kW/m²',  tr.get('pain',      0.0),
         KGS_MIN['thermal_pain'],    C_PAIN),
        ('과압 사망 구역',   '≥ 16 kPa',      or_.get('fatality', 0.0),
         KGS_MIN['overp_fatal'],     C_OVERP_F),
        ('과압 부상 구역',   '≥ 6.9 kPa',     or_.get('injury',   0.0),
         KGS_MIN['overp_injury'],    C_OVERP_I),
    ]

    fig = plt.figure(figsize=(16, 7.5), facecolor='white')
    ax  = fig.add_axes([0, 0, 1, 1])
    ax.axis('off')
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)

    # ── 헤더 (그라데이션 느낌 → 겹쳐쌓기) ─────────────────────
    n_grad = 20
    for gi in range(n_grad):
        y0    = 0.865 + gi * (0.135 / n_grad)
        frac  = gi / n_grad
        blue  = (0.08 + 0.06 * frac, 0.23 + 0.18 * frac, 0.62 + 0.15 * frac)
        ax.add_patch(Rectangle((0, y0), 1.0, 0.135 / n_grad,
                               transform=ax.transAxes, facecolor=blue,
                               alpha=0.97, zorder=5))

    ax.text(0.5, 0.940,
            'KGS FP216  안전 이격 거리 자동 판정표',
            transform=ax.transAxes, ha='center', va='center',
            fontsize=18, fontweight='bold', color='white', zorder=8)
    ax.text(0.5, 0.898,
            f'{pressure_label}  수소 충전소  ·  100% 누출 최악 시나리오 기준  ·  HyRAM 물리 API',
            transform=ax.transAxes, ha='center', va='center',
            fontsize=10, color='#BBDEFB', zorder=8)

    # ── 컬럼 헤더 ──────────────────────────────────────────────
    COLS = ['위험 구역', '기준 하중', '계산 반경 (m)',
            'KGS 최소 (m)', '준수율', '판정']
    COL_X = [0.015, 0.205, 0.360, 0.500, 0.640, 0.870]
    COL_W = [0.185, 0.150, 0.135, 0.135, 0.225, 0.115]
    COL_H = 0.068
    SUB_Y = 0.797

    for lbl, cx, cw in zip(COLS, COL_X, COL_W):
        ax.add_patch(Rectangle((cx, SUB_Y), cw - 0.006, COL_H,
                               transform=ax.transAxes,
                               facecolor='#0D47A1', edgecolor='#1565C0',
                               lw=1.0, zorder=6))
        ax.text(cx + (cw - 0.006)/2, SUB_Y + COL_H/2, lbl,
                transform=ax.transAxes, ha='center', va='center',
                fontsize=10, fontweight='bold', color='#E3F2FD', zorder=7)

    # ── 데이터 행 ───────────────────────────────────────────────
    ROW_H = 0.112
    for ri, (name, criterion, calc_r, kgs_min, zone_color) in enumerate(rows):
        y0  = SUB_Y - (ri + 1) * ROW_H
        ok  = (calc_r <= kgs_min) if calc_r > 0 else True
        rbg = '#F7FAFF' if ri % 2 == 0 else '#FAFCFF'

        ax.add_patch(Rectangle((0.015, y0), 0.970, ROW_H - 0.006,
                               transform=ax.transAxes,
                               facecolor=rbg, edgecolor='#263238',
                               lw=0.6, zorder=5))
        # 왼쪽 컬러 바
        ax.add_patch(Rectangle((0.015, y0), 0.007, ROW_H - 0.006,
                               transform=ax.transAxes,
                               facecolor=zone_color, alpha=0.9, zorder=6))

        mid_y = y0 + (ROW_H - 0.006) / 2
        values = [name, criterion,
                  f'{calc_r:.1f}' if calc_r > 0 else '—',
                  f'{kgs_min:.1f}',
                  None,   # 준수율 → 별도
                  'OK 적합' if ok else 'X 초과']

        for ci, (col, cx, cw, val) in enumerate(zip(COLS, COL_X, COL_W, values)):
            if col == '준수율':
                # 미니 진행 바
                bx  = cx + 0.012
                bw  = cw - 0.025
                bh  = 0.030
                by  = mid_y - bh/2 - 0.008

                # 배경 트랙
                ax.add_patch(FancyBboxPatch((bx, by), bw, bh,
                                            boxstyle='round,pad=0.005',
                                            transform=ax.transAxes,
                                            facecolor='#E0E0E0',
                                            edgecolor='#BDBDBD', lw=0.6, zorder=7))
                if calc_r > 0:
                    ratio = calc_r / kgs_min
                    fill  = min(ratio, 2.0) / 2.0
                    fc_   = '#43A047' if ok else '#E53935'
                    ax.add_patch(FancyBboxPatch((bx, by), bw * fill, bh,
                                                boxstyle='round,pad=0.005',
                                                transform=ax.transAxes,
                                                facecolor=fc_, alpha=0.88, zorder=8))
                    # KGS 기준선 (50% = 1x)
                    kgs_x = bx + bw * 0.5
                    ax.plot([kgs_x, kgs_x], [by - 0.004, by + bh + 0.004],
                            transform=ax.transAxes,
                            color='#212121', lw=1.8, zorder=9)
                    ax.text(kgs_x, by - 0.012, 'KGS',
                            transform=ax.transAxes, ha='center', va='top',
                            fontsize=6, color='#424242', zorder=9)
                    # 비율 텍스트
                    ax.text(cx + cw/2, by + bh + 0.015,
                            f'{ratio:.2f}×',
                            transform=ax.transAxes, ha='center', va='bottom',
                            fontsize=9, fontweight='bold',
                            color='#1B5E20' if ok else '#B71C1C', zorder=9)

            elif col == '판정':
                s_color = '#2E7D32' if ok else '#C62828'
                s_bg    = '#E8F5E9' if ok else '#FFEBEE'
                ax.add_patch(FancyBboxPatch(
                    (cx + 0.012, y0 + 0.018), cw - 0.028, ROW_H - 0.044,
                    boxstyle='round,pad=0.01',
                    transform=ax.transAxes,
                    facecolor=s_bg, edgecolor=s_color, lw=2.0, zorder=7))
                ax.text(cx + (cw - 0.016)/2, mid_y - 0.005, val,
                        transform=ax.transAxes, ha='center', va='center',
                        fontsize=10.5, fontweight='bold', color=s_color, zorder=8)

            else:
                fc_   = '#0D47A1' if ci == 0 else '#1A237E' if ci == 2 else '#263238'
                fw_   = 'bold'    if ci in (0, 2, 3) else 'normal'
                fs_   = 9.5       if ci in (0,) else 10 if ci in (2, 3) else 9.5
                ax.text(cx + (cw - 0.006)/2, mid_y, val,
                        transform=ax.transAxes, ha='center', va='center',
                        fontsize=fs_, fontweight=fw_, color=fc_, zorder=6)

    # ── 종합 판정 ───────────────────────────────────────────────
    all_ok   = all(r[2] <= r[3] for r in rows if r[2] > 0)
    sum_txt  = ('[OK]  모든 위험 구역이 KGS FP216 이격 거리 기준 충족'
                if all_ok else
                '[X]  일부 위험 구역이 KGS FP216 이격 거리 기준 초과 — 위치 재검토 필요')
    sc_bg    = '#E8F5E9' if all_ok else '#FFEBEE'
    sc_ec    = '#2E7D32' if all_ok else '#C62828'
    sc_fc    = '#1B5E20' if all_ok else '#B71C1C'
    bot_y    = SUB_Y - (len(rows) + 1.55) * ROW_H

    ax.add_patch(FancyBboxPatch((0.08, bot_y - 0.008), 0.84, 0.072,
                               boxstyle='round,pad=0.01',
                               transform=ax.transAxes,
                               facecolor=sc_bg, edgecolor=sc_ec, lw=2.8, zorder=8))
    ax.text(0.5, bot_y + 0.028, sum_txt,
            transform=ax.transAxes, ha='center', va='center',
            fontsize=12, fontweight='bold', color=sc_fc, zorder=9)

    # ── 하단 주석 ───────────────────────────────────────────────
    ax.text(0.015, bot_y - 0.042,
            '※ 계산 반경: HyRAM 물리 API 기반  '
            '/  KGS 최소 이격: FP216 부속서 기준  '
            '/  준수율 = 계산 반경 ÷ KGS 최소 이격 (1× 초과 시 위험)',
            transform=ax.transAxes, fontsize=8, color='#607D8B', style='italic')

    out_path = os.path.join(output_dir, 'kr_safety_distance_table.png')
    plt.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='white')
    plt.close(fig)
    log.info(f'안전거리 판정표 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# G. 분석 결과 해석 카드  (다크 테마 v3)
# ══════════════════════════════════════════════════════════════

def generate_kr_interpretation_card(analysis_dict, pressure_label, output_dir):
    """PLL / FAR / AIR — 다크 대시보드 스타일 해석 카드."""

    pll_val = analysis_dict.get('total_pll', None)
    far_val = analysis_dict.get('far',       None)
    air_val = analysis_dict.get('air',       None)

    PLL_LIM = 1e-5;  FAR_LIM = 1.0;  AIR_LIM = 1e-4

    def _lvl(v, g, y):
        if v is None: return 'na'
        return 'ok' if v <= g else ('warn' if v <= y else 'bad')

    pll_lvl = _lvl(pll_val, PLL_LIM, PLL_LIM * 10)
    far_lvl = _lvl(far_val, FAR_LIM, FAR_LIM * 10)
    air_lvl = _lvl(air_val, AIR_LIM, AIR_LIM * 10)

    # 다크 팔레트
    LC = {'ok': '#00E676', 'warn': '#FF6D00', 'bad': '#FF1744', 'na': '#78909C'}
    DK = {'ok': '#003318', 'warn': '#2D1500', 'bad': '#2D0007', 'na': '#1C2529'}
    LB = {'ok': 'PASS', 'warn': 'WARN', 'bad': 'FAIL', 'na': 'N/A'}

    def _fmt(v): return f'{v:.3e}' if v is not None else 'N/A'

    msgs = {
        'pll': {
            'ok':   f'연간 개인 사망 위험도 {_fmt(pll_val)}/년 — KGS FP216 허용 기준(1×10⁻⁵/년) 충족',
            'warn': f'연간 개인 사망 위험도 {_fmt(pll_val)}/년 — 허용 기준 근접, 위험 저감 조치 검토 권고',
            'bad':  f'연간 개인 사망 위험도 {_fmt(pll_val)}/년 — KGS FP216 허용 기준 초과, 즉각 개선 필요',
            'na':   '계산값 없음',
        },
        'far': {
            'ok':   f'치사 사고율 {_fmt(far_val)} — 1억 인시 당 사망자 수 허용 기준(1.0) 충족',
            'warn': f'치사 사고율 {_fmt(far_val)} — 허용 기준(1.0) 초과, 위험 저감 대책 권고',
            'bad':  f'치사 사고율 {_fmt(far_val)} — 허용 기준을 크게 초과, 설계 전면 재검토 필요',
            'na':   '계산값 없음',
        },
        'air': {
            'ok':   f'평균 개인 위험도 {_fmt(air_val)}/년 — 허용 기준(1×10⁻⁴/년) 충족',
            'warn': f'평균 개인 위험도 {_fmt(air_val)}/년 — 기준 근접, 점유 시간 단축 또는 방호 조치 권고',
            'bad':  f'평균 개인 위험도 {_fmt(air_val)}/년 — 허용 기준 초과, 방호 조치 강화 시급',
            'na':   '계산값 없음',
        },
    }

    levels = [pll_lvl, far_lvl, air_lvl]
    if   any(l == 'bad'  for l in levels): overall = 'bad'
    elif any(l == 'warn' for l in levels): overall = 'warn'
    elif all(l == 'ok'   for l in levels): overall = 'ok'
    else:                                   overall = 'warn'

    OL_TXT = {'ok': 'LOW RISK', 'warn': 'MEDIUM RISK', 'bad': 'HIGH RISK'}
    OL_KR  = {'ok': '저위험', 'warn': '중위험', 'bad': '고위험'}

    if overall == 'ok':
        opinion = ('모든 위험 지표(PLL · FAR · AIR)가 KGS FP216 및 KOSHA 허용 기준을 충족합니다.\n'
                   '현재 충전소 설계·배치·운영은 법적 허용 범위 내에 있으며,\n'
                   '정기 점검과 감지 시스템 유지 관리를 통해 현 안전 수준을 유지하십시오.')
    elif overall == 'warn':
        opinion = ('일부 위험 지표가 허용 기준에 근접하거나 초과하고 있습니다.\n'
                   '방호벽 강화, 이격 거리 확대, 가스 감지 신뢰도 향상 등 위험 저감 대책을 검토하고,\n'
                   '개선 조치 시행 후 재분석을 통해 기준 충족 여부를 반드시 확인하십시오.')
    else:
        opinion = ('복수의 위험 지표가 KGS FP216 기준을 초과합니다.\n'
                   '즉각적인 위험 저감 조치 및 충전소 설계·배치의 전면 재검토가 필요합니다.\n'
                   '전문 안전 엔지니어와 협의하여 방호벽·이격 거리·구성품 신뢰도를 재설계하십시오.')

    # ── 레이아웃 ─────────────────────────────────────────────
    FW, FH = 24, 13
    fig = plt.figure(figsize=(FW, FH), facecolor='#ECEFF1')
    ax  = fig.add_axes([0, 0, 1, 1])
    ax.axis('off')
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.set_facecolor(C_BG)

    # 배경 그리드 패턴
    for gx in np.linspace(0, 1, 22):
        ax.axvline(gx, color=C_GRID, lw=0.4, alpha=0.35, zorder=0)
    for gy in np.linspace(0, 1, 14):
        ax.axhline(gy, color=C_GRID, lw=0.4, alpha=0.35, zorder=0)

    # ── 헤더 패널 ─────────────────────────────────────────────
    ax.add_patch(Rectangle((0, 0.880), 1.0, 0.120,
                            transform=ax.transAxes, facecolor=C_PANEL, zorder=3))
    ax.plot([0, 1], [0.880, 0.880], transform=ax.transAxes,
            color=C_PRIMARY, lw=2.5, alpha=0.9, zorder=4)

    ax.text(0.500, 0.950, 'KGS FP216  정량적 위험성 평가  —  분석 결과 해석',
            transform=ax.transAxes, ha='center', va='center',
            fontsize=22, fontweight='bold', color=C_TEXT, zorder=5,
            path_effects=[pe.withStroke(linewidth=4, foreground='white')])
    ax.text(0.500, 0.906, f'{pressure_label}  수소 충전소  ·  HyRAM 기반 QRA 분석',
            transform=ax.transAxes, ha='center', va='center',
            fontsize=11, color=C_MUTED, zorder=5)

    # ── 지표 3개 패널 ─────────────────────────────────────────
    METRICS = [
        ('PLL', '개인 사망 위험도', '≤ 1×10⁻⁵ /년',
         _fmt(pll_val), pll_lvl, msgs['pll'][pll_lvl]),
        ('FAR', '치사 사고율',     '≤ 1.0  사망/억 인시',
         _fmt(far_val), far_lvl, msgs['far'][far_lvl]),
        ('AIR', '평균 개인 위험도','≤ 1×10⁻⁴ /년',
         _fmt(air_val), air_lvl, msgs['air'][air_lvl]),
    ]

    PW   = 0.215   # 패널 폭
    PH   = 0.700   # 패널 높이
    PY   = 0.130   # 패널 하단 Y
    PGAP = 0.020
    PX0  = 0.022

    for pi, (abbr, name, crit, val_str, lvl, msg) in enumerate(METRICS):
        px = PX0 + pi * (PW + PGAP)
        col = LC[lvl]; dk = DK[lvl]

        # 패널 배경
        ax.add_patch(FancyBboxPatch((px, PY), PW, PH,
                                    boxstyle='round,pad=0.010',
                                    transform=ax.transAxes,
                                    facecolor=C_PANEL, edgecolor=col,
                                    lw=2.0, alpha=0.95, zorder=4))

        # 상단 컬러 바
        ax.add_patch(Rectangle((px, PY + PH - 0.010), PW, 0.010,
                                transform=ax.transAxes,
                                facecolor=col, zorder=5))

        # 글로우 효과 (패널 테두리)
        for gscale, galpha in [(1.008, 0.06), (1.005, 0.12), (1.002, 0.20)]:
            ax.add_patch(FancyBboxPatch(
                (px - PW*(gscale-1)/2, PY - PH*(gscale-1)/2),
                PW*gscale, PH*gscale,
                boxstyle='round,pad=0.010',
                transform=ax.transAxes,
                facecolor='none', edgecolor=col,
                lw=2.5, alpha=galpha, zorder=3))

        # 약어 레이블
        ax.text(px + PW/2, PY + PH*0.84, abbr,
                transform=ax.transAxes, ha='center', va='center',
                fontsize=32, fontweight='bold', color=col, zorder=6,
                path_effects=[pe.withStroke(linewidth=5, foreground='white')])

        # 지표 이름
        ax.text(px + PW/2, PY + PH*0.73, name,
                transform=ax.transAxes, ha='center', va='center',
                fontsize=9.5, color=C_MUTED, zorder=6)

        # 구분선
        ax.plot([px + 0.012, px + PW - 0.012],
                [PY + PH*0.695, PY + PH*0.695],
                transform=ax.transAxes, color=C_SPINE, lw=0.8, zorder=6)

        # 수치 값 (대형, 글로우)
        ax.text(px + PW/2, PY + PH*0.545, val_str,
                transform=ax.transAxes, ha='center', va='center',
                fontsize=26, fontweight='bold', color='white', zorder=6,
                fontfamily='DejaVu Sans',
                path_effects=[pe.withStroke(linewidth=6, foreground=dk)])

        # 허용 기준
        ax.text(px + PW/2, PY + PH*0.435, f'허용  {crit}',
                transform=ax.transAxes, ha='center', va='center',
                fontsize=8.5, color=C_MUTED, zorder=6)

        # 구분선
        ax.plot([px + 0.012, px + PW - 0.012],
                [PY + PH*0.400, PY + PH*0.400],
                transform=ax.transAxes, color=C_SPINE, lw=0.8, zorder=6)

        # 판정 뱃지 (배경 + 글로우)
        bx = px + PW*0.15; bw = PW*0.70; bh = 0.058
        by = PY + PH*0.295
        ax.add_patch(FancyBboxPatch((bx, by), bw, bh,
                                    boxstyle='round,pad=0.008',
                                    transform=ax.transAxes,
                                    facecolor=dk, edgecolor=col,
                                    lw=2.2, zorder=6))
        for ga in [0.07, 0.14]:
            ax.add_patch(FancyBboxPatch((bx - 0.003, by - 0.003),
                                        bw + 0.006, bh + 0.006,
                                        boxstyle='round,pad=0.010',
                                        transform=ax.transAxes,
                                        facecolor='none', edgecolor=col,
                                        lw=3.0, alpha=ga, zorder=5))
        ax.text(bx + bw/2, by + bh/2, LB[lvl],
                transform=ax.transAxes, ha='center', va='center',
                fontsize=15, fontweight='bold', color=col, zorder=7,
                path_effects=[pe.withStroke(linewidth=3, foreground=dk)])

        # 한줄 설명
        ax.text(px + PW/2, PY + PH*0.13, msg,
                transform=ax.transAxes, ha='center', va='center',
                fontsize=8.0, color='#90A4AE', zorder=6,
                multialignment='center', wrap=False,
                style='italic')

    # ── 오른쪽 종합 패널 ──────────────────────────────────────
    RX = PX0 + 3*(PW + PGAP); RW = 1.0 - RX - 0.022

    ocol = LC[overall]; odk = DK[overall]

    ax.add_patch(FancyBboxPatch((RX, PY), RW, PH,
                                boxstyle='round,pad=0.010',
                                transform=ax.transAxes,
                                facecolor=C_PANEL, edgecolor=ocol,
                                lw=2.5, zorder=4))
    ax.add_patch(Rectangle((RX, PY + PH - 0.010), RW, 0.010,
                            transform=ax.transAxes, facecolor=ocol, zorder=5))
    for ga, gs in [(0.06, 1.008), (0.13, 1.004)]:
        ax.add_patch(FancyBboxPatch(
            (RX - RW*(gs-1)/2, PY - PH*(gs-1)/2),
            RW*gs, PH*gs,
            boxstyle='round,pad=0.010',
            transform=ax.transAxes,
            facecolor='none', edgecolor=ocol,
            lw=3.0, alpha=ga, zorder=3))

    ax.text(RX + RW/2, PY + PH*0.87, '종합 위험 등급',
            transform=ax.transAxes, ha='center', va='center',
            fontsize=12, color=C_MUTED, zorder=6)

    ax.plot([RX + 0.010, RX + RW - 0.010],
            [PY + PH*0.830, PY + PH*0.830],
            transform=ax.transAxes, color=C_SPINE, lw=0.8, zorder=6)

    ax.text(RX + RW/2, PY + PH*0.720,
            OL_TXT[overall],
            transform=ax.transAxes, ha='center', va='center',
            fontsize=20, fontweight='bold', color=ocol, zorder=6,
            path_effects=[pe.withStroke(linewidth=5, foreground='white')])
    ax.text(RX + RW/2, PY + PH*0.640,
            OL_KR[overall],
            transform=ax.transAxes, ha='center', va='center',
            fontsize=16, fontweight='bold', color=ocol, zorder=6,
            alpha=0.80)

    ax.plot([RX + 0.010, RX + RW - 0.010],
            [PY + PH*0.600, PY + PH*0.600],
            transform=ax.transAxes, color=C_SPINE, lw=0.8, zorder=6)

    # 미니 지표 요약
    mini = [
        (f'PLL  {_fmt(pll_val)}', pll_lvl),
        (f'FAR  {_fmt(far_val)}', far_lvl),
        (f'AIR  {_fmt(air_val)}', air_lvl),
    ]
    for mi, (mtxt, mlvl) in enumerate(mini):
        my = PY + PH*0.535 - mi * 0.095
        mc = LC[mlvl]
        # 작은 글로우 닷
        for ga, gr in [(0.12, 0.014), (0.25, 0.010), (0.70, 0.007)]:
            ax.add_patch(Circle((RX + 0.030, my + 0.012), gr,
                                transform=ax.transAxes, color=mc,
                                alpha=ga, zorder=6))
        ax.text(RX + 0.052, my + 0.012, mtxt,
                transform=ax.transAxes, ha='left', va='center',
                fontsize=10, color=C_TEXT, zorder=7,
                fontfamily='DejaVu Sans')

    ax.plot([RX + 0.010, RX + RW - 0.010],
            [PY + PH*0.245, PY + PH*0.245],
            transform=ax.transAxes, color=C_SPINE, lw=0.8, zorder=6)

    # 종합 의견 (패널 안)
    ax.text(RX + RW/2, PY + PH*0.100,
            opinion,
            transform=ax.transAxes, ha='center', va='center',
            fontsize=8.0, color='#90A4AE', zorder=6,
            multialignment='center', linespacing=1.6, style='italic')

    # ── 하단 바 ────────────────────────────────────────────────
    ax.add_patch(Rectangle((0, 0), 1.0, 0.048,
                            transform=ax.transAxes, facecolor=C_PANEL, zorder=3))
    ax.plot([0, 1], [0.048, 0.048], transform=ax.transAxes,
            color=C_SPINE, lw=1.0, alpha=0.6, zorder=4)
    ax.text(0.500, 0.024,
            '※ PLL(개인사망위험도) · FAR(치사사고율) · AIR(평균개인위험도)  |  '
            'KGS FP216 · KOSHA GUIDE P-168  |  HyRAM QRA 분석',
            transform=ax.transAxes, ha='center', va='center',
            fontsize=8.5, color=C_MUTED, zorder=5)

    out_path = os.path.join(output_dir, 'kr_interpretation.png')
    plt.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'분석 해석 카드 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# H. 방호벽 분석 결과 해석 카드  (다크 테마 v3)
# ══════════════════════════════════════════════════════════════

def generate_kr_blast_wall_interpretation(thermal_radii, overp_radii,
                                           wall_params, pressure_label, output_dir):
    """방호벽 위치 vs 위험 반경 — 다크 대시보드 스타일 해석 카드."""

    if wall_params is not None:
        WX  = float(wall_params.get('x',         100.0))
        WW  = float(wall_params.get('width',     100.0))
        WH  = float(wall_params.get('height',      3.0))
        WT  = float(wall_params.get('thickness',   0.3))
    else:
        WX, WW, WH, WT = 100.0, 100.0, 3.0, 0.3

    tr  = thermal_radii[-1] if thermal_radii else {}
    or_ = overp_radii[-1]   if overp_radii   else {}

    r_th_f = tr.get('fatality', 0.0);  r_th_i = tr.get('injury', 0.0)
    r_th_p = tr.get('pain',     0.0)
    r_op_f = or_.get('fatality', 0.0); r_op_i = or_.get('injury', 0.0)
    r_op_s = or_.get('struct',   0.0)

    in_th_f = r_th_f > 0 and WX <= r_th_f
    in_th_i = r_th_i > 0 and WX <= r_th_i
    in_th_p = r_th_p > 0 and WX <= r_th_p
    in_op_f = r_op_f > 0 and WX <= r_op_f
    in_op_i = r_op_i > 0 and WX <= r_op_i
    in_op_s = r_op_s > 0 and WX <= r_op_s

    if   in_th_f or in_op_f: stage = 4
    elif in_th_i or in_op_i: stage = 3
    elif in_th_p or in_op_s: stage = 2
    else:                     stage = 1

    SCOL  = [C_SAFE, C_PAIN, C_INJURY, C_FATAL]
    SDK   = ['#E8F5E9', '#FFF3E0', '#FFEBEE', '#FFEBEE']
    STITLE= ['1단계  —  구조 안전', '2단계  —  균열 경보',
             '3단계  —  부분 파괴', '4단계  —  완전 붕괴']
    SVERD = ['SAFE  구조 이상 없음', 'WARN  균열 가능',
             'FAIL  부분 붕괴', 'FAIL  완전 붕괴']
    SDESC = [
        '방호벽이 모든 위험 구역 밖에 위치합니다.\n열복사·과압 하중 모두 허용 범위 이내입니다.',
        '방호벽이 통증·구조 손상 구역 내에 위치합니다.\n반복 과압에 의한 표면 균열이 예상됩니다.',
        '방호벽이 부상 구역 내에 위치합니다.\n대형 누출·폭발 시 상부 파괴가 예상됩니다.',
        '방호벽이 사망 구역 내에 위치합니다.\nBLEVE 시나리오에서 방호 기능이 완전 상실됩니다.',
    ]
    scol  = SCOL[stage-1];  sdk = SDK[stage-1]
    stit  = STITLE[stage-1]; sverd = SVERD[stage-1]; sdesc = SDESC[stage-1]

    safe_r = max(r_th_f, r_op_f, r_th_i, r_op_i, r_th_p, r_op_s, 0.0)

    if stage == 1:
        opinion = (f'방호벽(위치 {WX:.1f}m · 높이 {WH:.1f}m · 폭 {WW:.1f}m · 두께 {WT:.2f}m)이 모든 위험 구역 밖에 위치합니다.\n'
                   'KGS FP216 방호벽 설치 목적에 적합합니다. 정기 점검으로 현 수준을 유지하십시오.')
    elif stage == 2:
        opinion = (f'방호벽(위치 {WX:.1f}m)이 통증·구조 손상 구역 내에 있어 균열이 우려됩니다.\n'
                   f'최소 {safe_r:.1f}m 이상 이전하거나 철근 보강으로 피로 한계를 높이십시오.')
    elif stage == 3:
        opinion = (f'방호벽(위치 {WX:.1f}m)이 부상 구역 내에 있어 대형 누출 시 부분 파괴가 예상됩니다.\n'
                   f'최소 {safe_r:.1f}m 이상으로 이전하거나 고강도 방폭 설계를 즉시 적용하십시오.')
    else:
        opinion = (f'방호벽(위치 {WX:.1f}m)이 사망 구역 내에 있어 방호 기능이 완전 상실됩니다.\n'
                   f'즉시 {safe_r:.1f}m 이상으로 이전하고 전문가와 협의하여 고압 방폭 설계를 적용하십시오.')

    # ── 레이아웃 ─────────────────────────────────────────────
    FW, FH = 24, 14
    fig = plt.figure(figsize=(FW, FH), facecolor='#ECEFF1')
    gs  = gridspec.GridSpec(1, 2, figure=fig,
                            left=0.022, right=0.978,
                            top=0.870, bottom=0.120,
                            wspace=0.028, width_ratios=[1.55, 1.0])

    ax_left  = fig.add_subplot(gs[0, 0])
    ax_right = fig.add_subplot(gs[0, 1])
    fig.patch.set_facecolor(C_BG)

    for axx in [ax_left, ax_right]:
        axx.set_facecolor(C_PANEL)
        axx.axis('off')

    # 배경 그리드
    main_ax = fig.add_axes([0, 0, 1, 1])
    main_ax.set_facecolor(C_BG); main_ax.axis('off')
    main_ax.set_xlim(0, 1); main_ax.set_ylim(0, 1)
    for gx in np.linspace(0, 1, 26):
        main_ax.axvline(gx, color=C_GRID, lw=0.4, alpha=0.30, zorder=0)
    for gy in np.linspace(0, 1, 16):
        main_ax.axhline(gy, color=C_GRID, lw=0.4, alpha=0.30, zorder=0)

    # ── 헤더 ─────────────────────────────────────────────────
    main_ax.add_patch(Rectangle((0, 0.878), 1.0, 0.122,
                                transform=main_ax.transAxes,
                                facecolor=C_PANEL, zorder=3))
    main_ax.plot([0, 1], [0.878, 0.878], transform=main_ax.transAxes,
                 color=scol, lw=2.8, alpha=0.85, zorder=4)

    main_ax.text(0.500, 0.950,
                 '방호벽 분석 결과 해석  —  위치 vs 위험 구역 비교 판정',
                 transform=main_ax.transAxes, ha='center', va='center',
                 fontsize=22, fontweight='bold', color=C_TEXT, zorder=5,
                 path_effects=[pe.withStroke(linewidth=4, foreground='white')])
    main_ax.text(0.500, 0.906,
                 f'{pressure_label}  수소 충전소  ·  100% 누출 최악 시나리오  ·  HyRAM QRA 분석',
                 transform=main_ax.transAxes, ha='center', va='center',
                 fontsize=11, color=C_MUTED, zorder=5)

    # 방호벽 사양 배너
    main_ax.add_patch(FancyBboxPatch((0.022, 0.838), 0.956, 0.036,
                                     boxstyle='round,pad=0.006',
                                     transform=main_ax.transAxes,
                                     facecolor='#F7F9FC', edgecolor=C_PRIMARY,
                                     lw=1.5, alpha=0.95, zorder=4))
    main_ax.text(0.500, 0.857,
                 f'방호벽 위치: {WX:.1f} m   |   너비: {WW:.1f} m   |   높이: {WH:.1f} m   |   두께: {WT:.2f} m   |   기준: 100% 완전 누출',
                 transform=main_ax.transAxes, ha='center', va='center',
                 fontsize=11, fontweight='bold', color=C_PRIMARY, zorder=5)

    # ── 왼쪽: 위험 구역 6행 ───────────────────────────────────
    ROWS = [
        ('열복사  사망 구역  (≥37.5 kW/m²)', r_th_f, C_FATAL),
        ('열복사  부상 구역  (≥12.5 kW/m²)', r_th_i, C_INJURY),
        ('열복사  통증 구역  (≥4.7 kW/m²)',  r_th_p, C_PAIN),
        ('과압    사망 구역  (≥16 kPa)',      r_op_f, C_OVERP_F),
        ('과압    부상 구역  (≥6.9 kPa)',     r_op_i, C_OVERP_I),
        ('과압    구조 손상  (≥2.0 kPa)',     r_op_s, C_OVERP_S),
    ]

    ax_left.set_xlim(0, 1); ax_left.set_ylim(0, 1)

    RH = 1.0 / 6
    for ri, (label, radius, col) in enumerate(ROWS):
        ry = 1.0 - (ri + 1) * RH
        inside = radius > 0 and WX <= radius

        # 행 배경
        rbg = '#EEF2F7' if ri % 2 == 0 else C_PANEL
        ax_left.add_patch(Rectangle((0, ry), 1.0, RH,
                                     facecolor=rbg, zorder=2))
        # 왼쪽 컬러 스트라이프 (글로우)
        for ga, gw_off in [(0.08, 0.018), (0.18, 0.012), (0.55, 0.007)]:
            ax_left.add_patch(Rectangle((0, ry), gw_off, RH,
                                         facecolor=col, alpha=ga, zorder=3))
        ax_left.add_patch(Rectangle((0, ry), 0.006, RH,
                                     facecolor=col, zorder=4))

        # 구분선
        ax_left.axhline(ry, color=C_SPINE, lw=0.6, alpha=0.5, zorder=3)

        # 레이블
        ax_left.text(0.030, ry + RH*0.52, label,
                      ha='left', va='center', fontsize=11,
                      fontweight='bold', color=C_TEXT, zorder=5)

        # 반경 값
        rad_txt = f'{radius:.1f} m' if radius > 0 else '—'
        ax_left.text(0.600, ry + RH*0.52, rad_txt,
                      ha='center', va='center', fontsize=12,
                      fontweight='bold', color=col, zorder=5,
                      fontfamily='DejaVu Sans')

        # 판정 뱃지
        if radius == 0:
            jt, jc, jdk = '미계산', C_MUTED, C_PANEL
        elif inside:
            jt, jc, jdk = 'FAIL', C_FATAL, '#FFEBEE'
        else:
            jt, jc, jdk = 'OK', C_SAFE, '#E8F5E9'

        bx = 0.758; bw = 0.200; bh = RH * 0.62; by = ry + RH*0.19
        ax_left.add_patch(FancyBboxPatch((bx, by), bw, bh,
                                          boxstyle='round,pad=0.008',
                                          facecolor=jdk, edgecolor=jc,
                                          lw=2.0, zorder=5))
        for ga in [0.08, 0.16]:
            ax_left.add_patch(FancyBboxPatch((bx-0.004, by-0.003*RH*6),
                                              bw+0.008, bh+0.006*RH*6,
                                              boxstyle='round,pad=0.010',
                                              facecolor='none', edgecolor=jc,
                                              lw=2.5, alpha=ga, zorder=4))
        ax_left.text(bx + bw/2, by + bh/2, jt,
                      ha='center', va='center', fontsize=11,
                      fontweight='bold', color=jc, zorder=6)

    # 헤더 행
    ax_left.add_patch(Rectangle((0, 1.0 - 0.001), 1.0, 0.001,
                                  facecolor=scol, zorder=5))

    # ── 오른쪽: 피해 단계 패널 ────────────────────────────────
    ax_right.set_xlim(0, 1); ax_right.set_ylim(0, 1)

    # 테두리 글로우
    for ga, gs_val in [(0.06, 0.015), (0.14, 0.008)]:
        ax_right.add_patch(FancyBboxPatch((-gs_val, -gs_val),
                                           1+2*gs_val, 1+2*gs_val,
                                           boxstyle='round,pad=0.010',
                                           facecolor='none', edgecolor=scol,
                                           lw=4.0, alpha=ga, zorder=3,
                                           clip_on=False))

    ax_right.text(0.500, 0.945, '구조 피해 단계',
                   ha='center', va='center', fontsize=13,
                   color=C_MUTED, zorder=6)
    ax_right.plot([0.05, 0.95], [0.910, 0.910],
                   color=C_SPINE, lw=0.8, zorder=5)

    # STAGE 번호 (대형 + 글로우)
    ax_right.text(0.500, 0.760, f'STAGE',
                   ha='center', va='center', fontsize=20,
                   fontweight='bold', color=C_MUTED, zorder=6)
    ax_right.text(0.500, 0.660, str(stage),
                   ha='center', va='center', fontsize=80,
                   fontweight='bold', color=scol, zorder=6,
                   path_effects=[pe.withStroke(linewidth=12, foreground='white')])

    ax_right.plot([0.05, 0.95], [0.560, 0.560],
                   color=C_SPINE, lw=0.8, zorder=5)

    # 단계 제목
    ax_right.text(0.500, 0.500, stit,
                   ha='center', va='center', fontsize=12,
                   fontweight='bold', color=scol, zorder=6)

    # 판정 뱃지
    ax_right.add_patch(FancyBboxPatch((0.060, 0.395), 0.880, 0.075,
                                       boxstyle='round,pad=0.010',
                                       facecolor=sdk, edgecolor=scol,
                                       lw=2.5, alpha=0.95, zorder=6))
    for ga in [0.08, 0.16]:
        ax_right.add_patch(FancyBboxPatch((0.054, 0.388), 0.892, 0.089,
                                           boxstyle='round,pad=0.012',
                                           facecolor='none', edgecolor=scol,
                                           lw=3.0, alpha=ga, zorder=5))
    ax_right.text(0.500, 0.433, sverd,
                   ha='center', va='center', fontsize=15,
                   fontweight='bold', color=scol, zorder=7,
                   path_effects=[pe.withStroke(linewidth=3, foreground='white')])

    # 설명
    ax_right.text(0.500, 0.290, sdesc,
                   ha='center', va='center', fontsize=10,
                   color=C_MUTED, zorder=6,
                   multialignment='center', linespacing=1.7)

    ax_right.plot([0.05, 0.95], [0.195, 0.195],
                   color=C_SPINE, lw=0.8, zorder=5)

    # 단계 게이지
    GCOLS = [SCOL[0], SCOL[1], SCOL[2], SCOL[3]]
    for gi in range(4):
        gx = 0.050 + gi * 0.230; gw = 0.200
        is_cur = (gi + 1 == stage)
        gc = GCOLS[gi]
        ax_right.add_patch(FancyBboxPatch((gx, 0.100), gw, 0.060,
                                           boxstyle='round,pad=0.005',
                                           facecolor=gc if is_cur else C_PANEL,
                                           edgecolor=gc,
                                           lw=2.0 if is_cur else 0.8,
                                           alpha=0.95 if is_cur else 0.35,
                                           zorder=6))
        if is_cur:
            for ga in [0.06, 0.14]:
                ax_right.add_patch(FancyBboxPatch((gx-0.006, 0.094),
                                                   gw+0.012, 0.072,
                                                   boxstyle='round,pad=0.006',
                                                   facecolor='none', edgecolor=gc,
                                                   lw=3.0, alpha=ga, zorder=5))
        ax_right.text(gx + gw/2, 0.130, str(gi+1),
                       ha='center', va='center', fontsize=12,
                       fontweight='bold',
                       color='white' if is_cur else '#546E7A', zorder=7)

    # ── 종합 의견 (하단 바) ────────────────────────────────────
    main_ax.add_patch(Rectangle((0, 0), 1.0, 0.114,
                                 transform=main_ax.transAxes,
                                 facecolor=C_PANEL, zorder=3))
    main_ax.plot([0, 1], [0.114, 0.114], transform=main_ax.transAxes,
                 color=C_SPINE, lw=0.8, alpha=0.6, zorder=4)
    main_ax.plot([0, 1], [0.048, 0.048], transform=main_ax.transAxes,
                 color=C_SPINE, lw=0.6, alpha=0.4, zorder=4)

    main_ax.text(0.022, 0.100, '[  방호벽 배치 종합 의견  ]',
                 transform=main_ax.transAxes, ha='left', va='center',
                 fontsize=10.5, fontweight='bold', color=scol, zorder=5)
    main_ax.text(0.022, 0.070, opinion,
                 transform=main_ax.transAxes, ha='left', va='center',
                 fontsize=10, color=C_TEXT, zorder=5, linespacing=1.7)
    main_ax.text(0.500, 0.022,
                 '※ 위험 반경: HyRAM 물리 API  |  피해 단계: KGS FP216 · KOSHA P-168 · ASCE 7  |  100% 누출 최악 시나리오',
                 transform=main_ax.transAxes, ha='center', va='center',
                 fontsize=8.5, color=C_MUTED, zorder=5)

    out_path = os.path.join(output_dir, 'kr_blast_wall_interpretation.png')
    plt.savefig(out_path, bbox_inches='tight', dpi=400, facecolor='#ECEFF1')
    plt.close(fig)
    log.info(f'방호벽 해석 카드 저장: {out_path}')
    return out_path


# ══════════════════════════════════════════════════════════════
# H. SDOF 시간이력 동적응답 — 제트화염 & 폭발 하중
# ══════════════════════════════════════════════════════════════

def _draw_rc_section_damage(ax, state, accent_col, h_m, t_m, rho_r_pct):
    """RC 방호벽 단면 (측면도) 손상 상태 그리기.

    ax : 정규화 좌표 (0~1) × (0~1), axis('off') 상태로 전달
    state : 'elastic' | 'cracked' | 'yielded' | 'failed'
    """
    rng = np.random.default_rng(99)
    mg  = 0.10          # 여백
    W   = 1.0 - 2*mg    # 단면 폭 (두께 방향)
    H   = 1.0 - 2*mg    # 단면 높이 (벽 높이 방향)
    cov = W * 0.10       # 피복 두께

    # ── 콘크리트 본체 ──────────────────────────────────────
    c_shade = {'elastic': '#B0BEC5', 'cracked': '#90A4AE',
               'yielded': '#78909C', 'failed':  '#546E7A'}[state]

    ax.add_patch(Rectangle((mg, mg), W, H,
                            facecolor=c_shade, edgecolor='#37474F',
                            linewidth=2.0, zorder=2, alpha=0.85))

    # 콘크리트 해칭 (사선 패턴)
    for yi in np.linspace(mg + H*0.07, mg + H*0.93, 10):
        ax.plot([mg + W*0.04, mg + W*0.96], [yi, yi],
                color='#CFD8DC', lw=0.5, alpha=0.6, zorder=3)

    # ── 압축대 (상단 1/3) — 항복 이상 강조 ─────────────────
    if state in ('yielded', 'failed'):
        ax.add_patch(Rectangle((mg, mg + H*0.60), W, H*0.40,
                                facecolor='#FF8F00', alpha=0.20, zorder=3))
        ax.text(mg + W*0.5, mg + H*0.80, '압축대',
                ha='center', va='center', fontsize=7, color='#E65100',
                fontweight='bold', zorder=5)

    # ── 철근 (세로 바) ──────────────────────────────────────
    n_bar = max(2, min(5, int(rho_r_pct * 2 + 2)))
    bar_xs = np.linspace(mg + cov, mg + W - cov, n_bar)
    bar_col = ('#F57F17' if state in ('yielded', 'failed') else '#1565C0')

    for bx in bar_xs:
        if state == 'failed':
            # 구불구불한 좌굴 철근
            pts_y = np.linspace(mg + cov*0.5, mg + H - cov*0.5, 12)
            pts_x = [bx + rng.uniform(-0.018, 0.018) for _ in pts_y]
            ax.plot(pts_x, pts_y, color=bar_col, lw=2.0, alpha=0.80,
                    zorder=5, solid_capstyle='round')
        else:
            ax.add_patch(Rectangle((bx - 0.010, mg + cov*0.5),
                                    0.020, H - cov,
                                    facecolor=bar_col, edgecolor='white',
                                    linewidth=0.6, zorder=4, alpha=0.92))

    # ── 띠철근 (수평) ──────────────────────────────────────
    for yi in np.linspace(mg + H*0.15, mg + H*0.85, 4):
        ax.plot([mg + cov*0.6, mg + W - cov*0.6], [yi, yi],
                color=bar_col, lw=1.2, alpha=0.55, zorder=4)

    # ── 지지 조건 (하단 핀 + 롤러) ─────────────────────────
    for sx, sym in [(mg + W*0.25, 'pin'), (mg + W*0.75, 'roller')]:
        if sym == 'pin':
            tri_x = [sx - 0.035, sx + 0.035, sx, sx - 0.035]
            tri_y = [mg - 0.05,  mg - 0.05,  mg, mg - 0.05]
            ax.fill(tri_x, tri_y, color='#37474F', zorder=6)
        else:
            ax.add_patch(Circle((sx, mg - 0.03), 0.022,
                                 facecolor='#37474F', zorder=6))
    ax.plot([mg - 0.02, mg + W + 0.02], [mg - 0.065, mg - 0.065],
            color='#37474F', lw=2.5, zorder=6)

    # ── 하중 화살표 (상단) ──────────────────────────────────
    if state != 'failed':
        for ai in range(3):
            ax_x = mg + W * (ai + 0.5) / 3
            ax.annotate('', xy=(ax_x, mg + H),
                        xytext=(ax_x, mg + H + 0.07),
                        arrowprops=dict(arrowstyle='->', color=accent_col,
                                        lw=1.8, mutation_scale=9),
                        zorder=7)
        ax.text(mg + W*0.5, mg + H + 0.09, '하중',
                ha='center', va='bottom', fontsize=7.5, color=accent_col,
                fontweight='bold')
    else:
        ax.text(mg + W*0.5, mg + H + 0.06, '✕ 하중 초과',
                ha='center', va='bottom', fontsize=7.5, color=accent_col,
                fontweight='bold')

    # ── 상태별 균열/파괴 패턴 ───────────────────────────────
    if state == 'cracked':
        # 인장측(우측) 미세 휨균열
        for _ in range(7):
            yc = mg + rng.uniform(0.08, 0.92) * H
            x0 = mg + W          # 인장측 경계
            xn = mg + W * rng.uniform(0.55, 0.80)
            ax.plot([x0, xn],
                    [yc, yc + rng.uniform(-0.025, 0.025)],
                    color='#E53935', lw=0.9, alpha=0.85, zorder=6)

    elif state == 'yielded':
        # 주균열 (인장→중립축 돌파)
        for _ in range(4):
            yc  = mg + rng.uniform(0.10, 0.90) * H
            pts_x, pts_y = [mg + W], [yc]
            for _ in range(5):
                pts_x.append(pts_x[-1] + rng.uniform(-0.13, -0.025))
                pts_y.append(pts_y[-1] + rng.uniform(-0.030, 0.030))
            ax.plot(pts_x, pts_y, color='#C62828', lw=1.6, alpha=0.90, zorder=6)
        # 압축측 스폴링 표시
        spall_x = [mg, mg + W*0.10, mg + W*0.12, mg, mg]
        spall_y = [mg + H*0.35, mg + H*0.35, mg + H*0.65, mg + H*0.65, mg + H*0.35]
        ax.fill(spall_x, spall_y, color='#FF8F00', alpha=0.35, zorder=5)

    elif state == 'failed':
        # 완전 파괴 — 방사형 균열 + 대각선 붕괴선
        for _ in range(10):
            cx = mg + rng.uniform(0.1, 0.9) * W
            cy = mg + rng.uniform(0.1, 0.9) * H
            ang = rng.uniform(0, 2 * math.pi)
            ln  = rng.uniform(0.05, 0.18)
            ax.plot([cx, cx + ln*math.cos(ang)],
                    [cy, cy + ln*math.sin(ang)],
                    color='#B71C1C', lw=1.8, alpha=0.80, zorder=6)
        # 대각 붕괴선
        for x0, y0, x1, y1 in [
            (mg, mg, mg+W, mg+H),
            (mg, mg+H, mg+W, mg),
        ]:
            ax.plot([x0, x1], [y0, y1], color='#C62828',
                    lw=2.2, ls='--', alpha=0.45, zorder=7)
        ax.text(0.5, 0.5, 'FAIL',
                ha='center', va='center', fontsize=20, fontweight='bold',
                color='#B71C1C', alpha=0.28, transform=ax.transAxes, zorder=8)

    # ── 변위 화살표 (우측) ──────────────────────────────────
    defl = {'elastic': 0.0, 'cracked': 0.045,
            'yielded': 0.12, 'failed': 0.25}[state]
    if defl > 0:
        ax.annotate('',
                    xy  =(mg + W + 0.04 + defl, mg + H * 0.5),
                    xytext=(mg + W + 0.04,        mg + H * 0.5),
                    arrowprops=dict(arrowstyle='->', color=accent_col,
                                    lw=2.2, mutation_scale=11),
                    zorder=7)
        ax.text(mg + W + 0.05 + defl / 2, mg + H * 0.5 + 0.05,
                'δ', ha='center', va='bottom', fontsize=11,
                color=accent_col, fontweight='bold', zorder=7)

    # ── 치수 표기 (좌측) ────────────────────────────────────
    ax.annotate('', xy=(mg - 0.06, mg), xytext=(mg - 0.06, mg + H),
                arrowprops=dict(arrowstyle='<->', color=C_MUTED,
                                lw=1.0, mutation_scale=7))
    ax.text(mg - 0.08, mg + H*0.5,
            f'h={h_m:.1f}m', ha='right', va='center',
            fontsize=7.5, color=C_MUTED, rotation=90)
    ax.annotate('', xy=(mg, mg - 0.10), xytext=(mg + W, mg - 0.10),
                arrowprops=dict(arrowstyle='<->', color=C_MUTED,
                                lw=1.0, mutation_scale=7))
    ax.text(mg + W*0.5, mg - 0.13,
            f't={t_m:.2f}m', ha='center', va='top',
            fontsize=7.5, color=C_MUTED)


def generate_sdof_time_history_response(wall_params, overp_radii, thermal_radii,
                                         output_dir, pressure_label='350bar'):
    """제트화염 및 폭발 하중에 따른 RC 구조물 SDOF 시간이력 동적응답 시각화.

    상단 행: 4종 하중 파형 — 제트화염 q(t), 소규모폭발, 대규모폭발, BLEVE
    중단 행: RC 변위 응답 z(t) × 3 + DLF 충격 스펙트럼
    하단 행: RC 단면 손상 4단계 (탄성/균열/항복/파괴)

    물리 모델:
      - Newmark-β 수치적분 (β=0.25, γ=0.5, 무조건 안정)
      - 등가 1DOF: m_eff = 0.45·ρconcrete·V,  k_eff = 384EI/(5L⁴)
      - 감쇠비 ξ = 5%  (RC 표준)
      - 균열 단면 유효 강성: Ie = (Ig + Icr) / 2  (Branson)
    """
    # ── 방호벽 구조 물성 ──────────────────────────────────────
    if wall_params:
        WH   = float(wall_params.get('height',        3.0))
        WT   = float(wall_params.get('thickness',     0.3))
        fc   = float(wall_params.get('fc_mpa',       25.0))
        rho_r= float(wall_params.get('rebar_ratio',   0.0))
        fy   = float(wall_params.get('rebar_fy_mpa', 400.0))
    else:
        WH, WT, fc, rho_r, fy = 3.0, 0.3, 25.0, 0.0, 400.0

    # 콘크리트 탄성계수 (ACI 318): Ec = 4700√fc [MPa] → Pa 변환
    Ec     = 4700.0 * math.sqrt(fc) * 1e6    # Pa  (1 MPa = 1e6 Pa)
    rho_c  = 2400.0                            # kg/m³
    b, L, h = 1.0, WH, WT                     # 단위폭, 높이, 두께

    # 단면 2차 모멘트
    Ig   = b * h**3 / 12.0                    # 비균열 단면
    Icr  = Ig * max(0.35, 0.30 + 0.08*rho_r) # 균열 단면 근사
    Ie   = 0.5 * (Ig + Icr)                   # 유효 (Branson)
    EI   = Ec * Ie                             # N·m²

    # SDOF 등가 물성 (1방향 슬래브, 단순지지)
    m_eff   = 0.45 * rho_c * b * h * L        # kg/m (등가 모달 질량)
    k_N     = 384.0 * EI / (5.0 * L**4)       # N/m  (등가 강성)
    omega_n = math.sqrt(k_N / m_eff)           # rad/s
    Tn      = 2.0 * math.pi / omega_n          # s
    fn      = 1.0 / Tn                         # Hz
    xi      = 0.05
    c_d     = 2.0 * xi * math.sqrt(k_N * m_eff)  # N·s/m

    # ── 손상 임계 변위 ────────────────────────────────────────
    fr    = 0.62 * math.sqrt(fc) * 1e6        # Pa 파괴계수
    Mcr   = fr * Ig / (h / 2.0)               # N·m/m 균열 모멘트
    q_cr  = 8.0 * Mcr / (b * L**2) / 1e3     # kPa 균열 하중
    q_y   = q_cr * (2.8 + rho_r * 0.6)       # kPa 항복 하중 (근사)

    delta_cr   = q_cr * 1e3 * 5*L**4 / (384*EI) * 1000   # mm
    delta_y    = q_y  * 1e3 * 5*L**4 / (384*EI) * 1000   # mm
    delta_u    = delta_y * 3.2                             # mm 극한
    delta_fail = delta_y * 5.8                             # mm 파괴

    # ── Newmark-β 수치적분 ─────────────────────────────────────
    def _newmark(P0_kpa, td_s, n_periods=9):
        """삼각형 과압 펄스 → Newmark-β SDOF 응답.
        반환: t[s], P_arr[kPa], z_arr[mm]
        """
        T_tot = td_s + Tn * n_periods
        dt    = min(Tn / 200.0, td_s / 40.0 if td_s > 1e-9 else Tn / 200.0)
        t_arr = np.arange(0.0, T_tot, dt)
        # 모달 참여계수 0.64 (단순지지 1모드)
        F0    = P0_kpa * 1e3 * b * L * 0.64
        Fa    = np.where(t_arr <= td_s, F0 * (1.0 - t_arr / td_s), 0.0)

        n = len(t_arr)
        u  = np.zeros(n); v  = np.zeros(n); a  = np.zeros(n)
        a[0] = (Fa[0] - c_d*v[0] - k_N*u[0]) / m_eff
        bm, gm = 0.25, 0.5

        for i in range(n - 1):
            up = u[i] + dt*v[i] + dt**2*(0.5 - bm)*a[i]
            vp = v[i] + dt*(1.0 - gm)*a[i]
            an = (Fa[i+1] - c_d*vp - k_N*up) / \
                 (m_eff + gm*c_d*dt + bm*k_N*dt**2)
            u[i+1] = up + bm * dt**2 * an
            v[i+1] = vp + gm * dt   * an
            a[i+1] = an

        P_out = np.where(t_arr <= td_s, P0_kpa*(1.0 - t_arr/td_s), 0.0)
        return t_arr, P_out, u * 1000.0  # t[s], P[kPa], z[mm]

    # ── 하중 파라미터 ─────────────────────────────────────────
    P0_10  = max((overp_radii[-2].get('fatality', 25.0)
                  if len(overp_radii) >= 2 else 25.0), 1.0)
    P0_100 = max((overp_radii[-1].get('fatality', 83.0)
                  if overp_radii else 83.0), 5.0)
    P0_blv = P0_100 * 3.2     # BLEVE 과압 (100% 대비 3.2배)

    # 지속시간 (Tn 비례 설정 — 누출 규모별)
    td_10  = Tn * 0.38    # 소규모: 동적 영역
    td_100 = Tn * 0.62    # 대규모: 동적→준정적 전이
    td_blv = Tn * 0.072   # BLEVE: 충격 영역 (impulsive)

    # ── 각 시나리오 응답 계산 ─────────────────────────────────
    t10,  P10,  z10  = _newmark(P0_10,  td_10)
    t100, P100, z100 = _newmark(P0_100, td_100)
    t_blv,P_blv,z_blv= _newmark(P0_blv, td_blv)

    # ── 제트화염 하중 파형 (실측 기반) ───────────────────────
    T_q   = 45.0
    t_q   = np.linspace(0.0, T_q, 900)
    _ramp = 5.0; _sust = 30.0
    q_arr = np.where(t_q <= _ramp,
                     37.5 * t_q / _ramp,
            np.where(t_q <= _ramp + _sust,
                     37.5,
                     37.5 * np.exp(-(t_q - _ramp - _sust) / 3.5)))
    # 열복사 → 등가 준정적 구조 하중 (α=0.22 kPa·m²/kW)
    alpha_th = 0.22
    z_q_mm   = q_arr * alpha_th * 1e3 * b * L * 0.64 / k_N * 1000.0  # mm

    # ── DLF 스펙트럼 (삼각형 펄스, Newmark-β 계산) ───────────
    def _dlf_for(tdtn_val):
        td_   = tdtn_val * Tn
        dt_   = Tn / 300.0
        T_    = td_ + Tn * 8.0
        t_    = np.arange(0.0, T_, dt_)
        F_    = np.where(t_ <= td_, 1.0 - t_/td_, 0.0)
        n_    = len(t_)
        u_    = np.zeros(n_); v_ = np.zeros(n_); a_ = np.zeros(n_)
        bm_, gm_ = 0.25, 0.5
        for ii in range(n_ - 1):
            up_ = u_[ii]+dt_*v_[ii]+dt_**2*(0.5-bm_)*a_[ii]
            vp_ = v_[ii]+dt_*(1.0-gm_)*a_[ii]
            an_ = (F_[ii+1] - k_N*up_) / (m_eff + bm_*k_N*dt_**2)
            u_[ii+1] = up_ + bm_*dt_**2*an_
            v_[ii+1] = vp_ + gm_*dt_*an_
            a_[ii+1] = an_
        u_st = 1.0 / k_N    # 단위 하중 정적 변위
        return float(np.max(np.abs(u_))) / u_st if u_st > 0 else 0.0

    tdtn_pts = np.logspace(-2, 1.3, 70)
    dlf_pts  = np.array([_dlf_for(r) for r in tdtn_pts])
    dlf_pts  = np.clip(dlf_pts, 0.0, 2.05)

    tdtn_10  = td_10  / Tn
    tdtn_100 = td_100 / Tn
    tdtn_blv = td_blv / Tn
    dlf_10   = float(np.interp(math.log10(tdtn_10),
                               np.log10(tdtn_pts), dlf_pts))
    dlf_100  = float(np.interp(math.log10(tdtn_100),
                               np.log10(tdtn_pts), dlf_pts))
    dlf_blv  = float(np.interp(math.log10(tdtn_blv),
                               np.log10(tdtn_pts), dlf_pts))

    # ── 그림 구성 ──────────────────────────────────────────────
    fig = plt.figure(figsize=(28, 22), facecolor=C_BG)
    fig.text(0.5, 0.978,
             'RC 방호벽 — 제트화염 및 폭발 하중 시간이력 동적응답 분석',
             fontsize=17, fontweight='bold', color=C_TEXT,
             ha='center', va='top',
             path_effects=[pe.withStroke(linewidth=3, foreground='white')])
    fig.text(0.5, 0.956,
             f'{pressure_label} 수소 충전소  ·  Newmark-β (β=0.25, γ=0.5)  ·  ξ=5%  ·  '
             f'fc={fc:.0f} MPa  ·  h={WT:.2f}m  ·  L={WH:.1f}m  ·  '
             f'Tn={Tn*1000:.1f} ms  ·  fn={fn:.1f} Hz',
             fontsize=9.5, color=C_MUTED, ha='center', va='top')

    gs = gridspec.GridSpec(
        3, 5, figure=fig,
        height_ratios=[1.55, 1.80, 2.10],
        hspace=0.46, wspace=0.28,
        left=0.05, right=0.97,
        top=0.940, bottom=0.04,
    )

    # ══════════════════════════════════════════════════════════
    # 행 0: 4종 하중 파형
    # ══════════════════════════════════════════════════════════
    LOAD_SPECS = [
        # (title,  t_arr,    P_arr,  x_unit, col,      td_val, desc)
        ('제트화염\nq(t)',
         t_q,  q_arr, '초 (s)', C_FATAL,  None,   '지속 열복사 하중'),
        (f'소규모 폭발  P(t)\n10% 누출  P₀={P0_10:.0f} kPa',
         t10*1e3,  P10,  'ms', C_INJURY, td_10*1e3, '삼각형 과압 펄스'),
        (f'대규모 폭발  P(t)\n100% 누출  P₀={P0_100:.0f} kPa',
         t100*1e3, P100, 'ms', C_OVERP_F,td_100*1e3,'삼각형 과압 펄스'),
        (f'BLEVE  P(t)\n차량 탱크 파열  P₀={P0_blv:.0f} kPa',
         t_blv*1e3,P_blv,'ms', C_PAIN,   td_blv*1e3,'극단 충격 펄스'),
    ]

    for ci, (ttl, t_arr, P_arr, xu, col, td_ms, desc) in enumerate(LOAD_SPECS):
        ax = fig.add_subplot(gs[0, ci])
        _dark_ax(ax)

        # 뷰 범위
        if ci == 0:                          # 화염: 전체 45s
            T_show = T_q
        else:                               # 폭발: 펄스 × 4 정도
            T_show = min(t_arr[-1], td_ms * 5.0)
        mask = t_arr <= T_show
        t_s, P_s = t_arr[mask], P_arr[mask]

        ax.fill_between(t_s, P_s, alpha=0.18, color=col, zorder=2)
        ax.plot(t_s, P_s, color=col, lw=2.2, zorder=4)
        ax.set_xlim(-T_show * 0.04, T_show * 1.05)

        if ci == 0:
            # 화염 구역 레이블
            ax.axhline(37.5, ls=':', lw=1.2, color=C_FATAL,  alpha=0.55)
            ax.axhline(12.5, ls=':', lw=1.0, color=C_INJURY, alpha=0.45)
            ax.axhline(4.7,  ls=':', lw=0.9, color=C_PAIN,   alpha=0.40)
            for val, lbl, dc in [(37.5,'사망 37.5 kW/m²',C_FATAL),
                                  (12.5,'부상 12.5 kW/m²',C_INJURY),
                                  (4.7, '통증 4.7 kW/m²', C_PAIN)]:
                ax.text(T_q * 0.98, val + 0.8, lbl,
                        color=dc, fontsize=7, ha='right', va='bottom')
            ax.set_ylabel('열복사 플럭스 (kW/m²)', fontsize=8.5)
            ax.set_ylim(0, 47)
            # 상태 레이블
            for tx, lbl in [(2.5,'점화'), (17.5,'정상상태'), (38.5,'소멸')]:
                ax.text(tx, 20, lbl, ha='center', va='center',
                        fontsize=8, color=col, alpha=0.7, style='italic')
        else:
            # td 마커
            max_P = float(np.max(P_s))
            ax.annotate('',
                        xy=(td_ms, max_P * 0.06),
                        xytext=(td_ms, max_P * 0.55),
                        arrowprops=dict(arrowstyle='->', color=C_MUTED,
                                        lw=1.2, mutation_scale=8))
            ax.text(td_ms * 1.04, max_P * 0.30,
                    f'td\n{td_ms:.1f}ms',
                    color=C_MUTED, fontsize=8, va='center')
            ax.set_ylabel('과압 (kPa)', fontsize=8.5)

        ax.set_xlabel(f'시간 ({xu})', fontsize=8.5)
        ax.set_title(ttl, color=col, fontsize=10, fontweight='bold', pad=6)
        ax.text(0.98, 0.96, desc, transform=ax.transAxes,
                ha='right', va='top', fontsize=7.5, color=C_MUTED,
                style='italic')
        # 하중 유형 배지
        regime = ('준정적' if ci == 0 else
                  ('동적'   if ci in (1, 2) else '충격'))
        regime_col = (C_SAFE if regime == '준정적' else
                      C_INJURY if regime == '동적' else '#FF6D00')
        ax.text(0.02, 0.96, regime, transform=ax.transAxes,
                ha='left', va='top', fontsize=8.5, fontweight='bold',
                color=regime_col,
                bbox=dict(boxstyle='round,pad=0.3', fc=C_PANEL,
                          ec=regime_col, lw=1.0, alpha=0.92))

    # ── 행 0 col 4: 구조 물성 요약 패널 ─────────────────────
    ax_prop = fig.add_subplot(gs[0, 4])
    ax_prop.set_facecolor(C_PANEL)
    ax_prop.axis('off')
    ax_prop.add_patch(Rectangle((0, 0.88), 1, 0.12,
                                 facecolor=C_PRIMARY, alpha=0.12,
                                 transform=ax_prop.transAxes))
    ax_prop.text(0.5, 0.94, '■ RC 방호벽 SDOF 물성',
                 ha='center', va='center', fontsize=9.5, fontweight='bold',
                 color=C_PRIMARY, transform=ax_prop.transAxes)
    props_lines = [
        ('콘크리트 강도',  f'fc = {fc:.0f} MPa'),
        ('탄성계수',       f'Ec = {Ec/1e9:.1f} GPa'),
        ('벽 높이 / 두께', f'{WH:.1f} m / {WT:.2f} m'),
        ('철근비 / fy',   f'ρ={rho_r:.1f}%  fy={fy:.0f} MPa'),
        ('고유주기  Tn',   f'{Tn*1000:.1f} ms'),
        ('고유진동수 fn',  f'{fn:.1f} Hz'),
        ('감쇠비  ξ',      '5%  (RC 표준)'),
        ('등가질량 m_eff', f'{m_eff:.1f} kg/m'),
        ('등가강성 k',     f'{k_N/1e3:.1f} kN/m'),
        ('균열 변위 δcr',  f'{delta_cr:.2f} mm'),
        ('항복 변위 δy',   f'{delta_y:.2f} mm'),
        ('극한 변위 δu',   f'{delta_u:.2f} mm'),
    ]
    for ri, (lbl, val) in enumerate(props_lines):
        y_ = 0.82 - ri * 0.068
        bg = '#EEF2F7' if ri % 2 == 0 else C_PANEL
        ax_prop.add_patch(Rectangle((0, y_ - 0.022), 1.0, 0.060,
                                     facecolor=bg, transform=ax_prop.transAxes))
        ax_prop.text(0.04, y_ + 0.012, lbl, ha='left', va='center',
                     fontsize=7.5, color=C_MUTED, transform=ax_prop.transAxes)
        ax_prop.text(0.96, y_ + 0.012, val, ha='right', va='center',
                     fontsize=7.8, fontweight='bold', color=C_TEXT,
                     transform=ax_prop.transAxes)
    for sp in ax_prop.spines.values():
        sp.set_visible(True); sp.set_color(C_PRIMARY); sp.set_alpha(0.4)

    # ══════════════════════════════════════════════════════════
    # 행 1: z(t) 응답 × 4 + DLF 스펙트럼
    # ══════════════════════════════════════════════════════════
    RESP_SPECS = [
        ('제트화염 — RC 준정적 응답',
         t_q,      z_q_mm,  '초 (s)', C_FATAL),
        (f'소규모 폭발 — RC 동적 응답\n10% 누출 (P₀={P0_10:.0f} kPa)',
         t10*1e3,  z10,     'ms',     C_INJURY),
        (f'대규모 폭발 — RC 동적 응답\n100% 누출 (P₀={P0_100:.0f} kPa)',
         t100*1e3, z100,    'ms',     C_OVERP_F),
        (f'BLEVE — RC 동적 응답\n차량 탱크 파열 (P₀={P0_blv:.0f} kPa)',
         t_blv*1e3,z_blv,   'ms',     C_PAIN),
    ]

    # 손상 임계선 공통 설정
    DAMAGE_LINES = [
        (delta_cr,   C_SAFE,   f'균열  δcr={delta_cr:.1f}mm'),
        (delta_y,    C_PAIN,   f'항복  δy={delta_y:.1f}mm'),
        (delta_u,    C_INJURY, f'극한  δu={delta_u:.1f}mm'),
        (delta_fail, C_FATAL,  f'파괴  δf={delta_fail:.1f}mm'),
    ]
    ZONE_FILLS = [
        (0,          delta_cr,   C_SAFE,   '탄성'),
        (delta_cr,   delta_y,    C_PAIN,   '균열'),
        (delta_y,    delta_u,    C_INJURY, '항복'),
        (delta_u,    delta_fail, C_FATAL,  '파괴'),
    ]

    for ci, (ttl, t_arr, z_arr, xu, col) in enumerate(RESP_SPECS):
        ax = fig.add_subplot(gs[1, ci])
        _dark_ax(ax)

        z_peak   = float(np.max(np.abs(z_arr)))
        # y축 범위: 응답이 잘 보이도록, 도달한 손상 구역까지만 표시
        if z_peak < delta_cr:
            z_show = delta_y * 0.9           # 균열 구역까지만
        elif z_peak < delta_y:
            z_show = delta_u * 0.85          # 항복 구역까지
        else:
            z_show = max(z_peak * 1.35, delta_u * 1.1)
        z_show = max(z_show, z_peak * 1.4, 0.5)

        # 손상 구역 배경 채우기
        t0, t1 = float(t_arr[0]), float(t_arr[-1])
        for zlo, zhi, zc, _ in ZONE_FILLS:
            zhi_eff = min(zhi, z_show)
            if zhi_eff > zlo:
                ax.fill_between([t0, t1], [zlo]*2, [zhi_eff]*2,
                                alpha=0.07, color=zc, zorder=1)

        # 손상 임계선
        for dv, dc, dl in DAMAGE_LINES:
            if dv < z_show * 0.98:
                ax.axhline(dv, color=dc, ls='--', lw=1.1, alpha=0.80, zorder=3)
                ax.text(t0 + (t1-t0)*0.01, dv * 1.04, dl,
                        color=dc, fontsize=7, va='bottom', zorder=4)

        # 구역 레이블 (우측)
        for zlo, zhi, zc, zlbl in ZONE_FILLS:
            mid = (zlo + min(zhi, z_show)) * 0.5
            if mid < z_show * 0.97 and mid > 0:
                ax.text(t1 * 0.97, mid, zlbl,
                        ha='right', va='center', fontsize=7.5,
                        fontweight='bold', color=zc, alpha=0.70, zorder=4)

        # 응답 곡선
        ax.plot(t_arr, z_arr, color=col, lw=2.2, zorder=5)

        # 최대 변위 마커
        i_max = int(np.argmax(np.abs(z_arr)))
        z_max = z_arr[i_max]
        ax.plot(t_arr[i_max], z_max, 'o', color=col, ms=9, zorder=6,
                markeredgecolor='white', markeredgewidth=1.5)
        ax.annotate(f'최대\n{z_max:.2f} mm',
                    xy=(t_arr[i_max], z_max),
                    xytext=(12, 14), textcoords='offset points',
                    fontsize=8.5, color=col, fontweight='bold',
                    arrowprops=dict(arrowstyle='->', color=col,
                                    lw=1.1, mutation_scale=8),
                    bbox=dict(boxstyle='round,pad=0.32', fc=C_PANEL,
                              ec=col, lw=0.9, alpha=0.93), zorder=7)

        ax.set_ylim(0, z_show)
        ax.set_xlabel(f'시간 ({xu})', fontsize=8.5)
        ax.set_ylabel('변위  z  (mm)', fontsize=8.5)
        ax.set_title(ttl, color=col, fontsize=9.5, fontweight='bold', pad=6)

    # ── DLF 스펙트럼 (gs[1, 4]) ───────────────────────────────
    ax_dlf = fig.add_subplot(gs[1, 4])
    _dark_ax(ax_dlf)

    # 영역 채우기
    mask_imp = tdtn_pts < 0.10
    mask_dyn = (tdtn_pts >= 0.10) & (tdtn_pts <= 2.0)
    mask_qs  = tdtn_pts > 2.0
    ax_dlf.fill_between(tdtn_pts[mask_imp], dlf_pts[mask_imp],
                        alpha=0.14, color='#FF6D00', label='충격 영역')
    ax_dlf.fill_between(tdtn_pts[mask_dyn], dlf_pts[mask_dyn],
                        alpha=0.10, color=C_OVERP_I, label='동적 영역')
    ax_dlf.fill_between(tdtn_pts[mask_qs],  dlf_pts[mask_qs],
                        alpha=0.10, color=C_SAFE,   label='준정적 영역')

    ax_dlf.semilogx(tdtn_pts, dlf_pts,
                    color=C_PRIMARY, lw=2.5, zorder=5, label='DLF 곡선 (삼각형 펄스)')
    ax_dlf.axhline(2.0, color=C_SPINE, ls=':', lw=1.2, alpha=0.55, zorder=3)
    ax_dlf.axhline(1.0, color=C_SPINE, ls=':',  lw=0.9, alpha=0.40, zorder=3)
    ax_dlf.text(1.5e1, 2.05, 'DLF = 2  (준정적 한계)',
                color=C_MUTED, fontsize=7.5, va='bottom')
    ax_dlf.text(1.5e1, 1.05, 'DLF = 1',
                color=C_MUTED, fontsize=7.5, va='bottom')

    # 구역 레이블
    for x_txt, y_txt, lbl, dc in [
        (0.013, 0.5,  '충격\n영역', '#E65100'),
        (0.35,  1.7,  '동적\n영역', C_OVERP_I),
        (6.0,   1.1,  '준정적\n영역', C_SAFE),
    ]:
        ax_dlf.text(x_txt, y_txt, lbl, ha='center', va='center',
                    fontsize=8, color=dc, fontweight='bold',
                    alpha=0.65, style='italic')

    # 시나리오 마커
    for tdtn, dlf_v, lbl, mc in [
        (tdtn_blv, dlf_blv,
         f'BLEVE\ntd/Tn={tdtn_blv:.3f}\nDLF={dlf_blv:.2f}', '#FF6D00'),
        (tdtn_10,  dlf_10,
         f'10% 누출\ntd/Tn={tdtn_10:.2f}\nDLF={dlf_10:.2f}', C_INJURY),
        (tdtn_100, dlf_100,
         f'100% 누출\ntd/Tn={tdtn_100:.2f}\nDLF={dlf_100:.2f}', C_OVERP_F),
    ]:
        ax_dlf.plot(tdtn, dlf_v, 'o', color=mc, ms=11, zorder=7,
                    markeredgecolor='white', markeredgewidth=1.8)
        ax_dlf.annotate(lbl, xy=(tdtn, dlf_v),
                        xytext=(10, 10), textcoords='offset points',
                        fontsize=8, color=mc, fontweight='bold',
                        bbox=dict(boxstyle='round,pad=0.32', fc=C_PANEL,
                                  ec=mc, lw=0.8, alpha=0.93),
                        zorder=8)

    ax_dlf.set_xlabel('td / Tn  (지속시간 / 고유주기)', fontsize=9)
    ax_dlf.set_ylabel('최대 DLF  (동적증폭계수)', fontsize=9)
    ax_dlf.set_title('충격 스펙트럼 — 삼각형 펄스 DLF',
                     color=C_TEXT, fontsize=10, fontweight='bold', pad=6)
    ax_dlf.set_ylim(0, 2.4)
    ax_dlf.legend(loc='upper left', fontsize=7.5,
                  facecolor=C_PANEL, edgecolor=C_SPINE,
                  labelcolor=C_TEXT, framealpha=0.92, ncol=1)
    ax_dlf.text(0.98, 0.04,
                f'Tn={Tn*1000:.1f}ms · fn={fn:.1f}Hz · ξ=5%',
                transform=ax_dlf.transAxes, ha='right', va='bottom',
                fontsize=8, color=C_MUTED)

    # ══════════════════════════════════════════════════════════
    # 행 2: RC 단면 손상 4단계
    # ══════════════════════════════════════════════════════════
    RC_STATES = [
        ('① 탄성 상태',
         '균열 없음  |  완전 탄성 거동\n하중 제거 시 완전 회복',
         C_SAFE,   'elastic',  0.0),
        ('② 균열 발생',
         '인장측 미세 휨균열\n강성 저하 · 내구성 영향',
         C_PAIN,   'cracked',  delta_cr),
        ('③ 철근 항복',
         '주균열 전파 · 철근 항복\n소성힌지 형성 · 영구변형',
         C_INJURY, 'yielded',  delta_y),
        ('④ 구조 파괴',
         '완전 붕괴 · 방호 기능 상실\n즉각적 위험 — 긴급 대피',
         C_FATAL,  'failed',   delta_fail),
    ]

    for ci, (title, desc, col, state, dref) in enumerate(RC_STATES):
        ax = fig.add_subplot(gs[2, ci])
        ax.set_facecolor(C_PANEL)
        ax.set_xlim(-0.18, 1.22)   # 좌우 여백 — 화살표 공간 확보
        ax.set_ylim(-0.18, 1.12)
        ax.axis('off')

        # 제목 배경 바
        ax.add_patch(Rectangle((0, 0.895), 1.0, 0.105,
                                facecolor=col, alpha=0.14,
                                transform=ax.transAxes, zorder=1))
        ax.add_patch(Rectangle((0, 0.895), 0.005, 0.105,
                                facecolor=col, alpha=0.90,
                                transform=ax.transAxes, zorder=2))

        ax.text(0.5, 0.950, title, ha='center', va='center',
                fontsize=11, fontweight='bold', color=col,
                transform=ax.transAxes, zorder=3)
        if dref > 0:
            ax.text(0.5, 0.918, f'δ ≈ {dref:.1f} mm',
                    ha='center', va='center', fontsize=8.5,
                    color=col, transform=ax.transAxes, zorder=3)

        # RC 단면 그리기
        _draw_rc_section_damage(ax, state, col, WH, WT, rho_r)

        # 설명 텍스트 (하단)
        ax.text(0.5, 0.040, desc, ha='center', va='bottom',
                fontsize=8.5, color=C_MUTED, transform=ax.transAxes,
                multialignment='center', linespacing=1.55, zorder=3)

        # 외곽선
        for sp in ['top', 'bottom', 'left', 'right']:
            ax.spines[sp].set_visible(True)
            ax.spines[sp].set_color(col)
            ax.spines[sp].set_linewidth(1.4)
            ax.spines[sp].set_alpha(0.6)

    # ── 행 2 col 4: 동적 손상 판정 요약 패널 ────────────────
    ax_sum2 = fig.add_subplot(gs[2, 4])
    ax_sum2.set_facecolor(C_PANEL)
    ax_sum2.axis('off')

    # 각 시나리오 최대 변위 → 손상 단계 판정
    def _damage_stage(z_max_mm):
        if z_max_mm < delta_cr:   return '탄성',  C_SAFE,   '①'
        if z_max_mm < delta_y:    return '균열',  C_PAIN,   '②'
        if z_max_mm < delta_u:    return '항복',  C_INJURY, '③'
        return                           '파괴',  C_FATAL,  '④'

    scenarios_verdict = [
        ('제트화염',     float(np.max(z_q_mm))),
        ('10% 폭발',    float(np.max(np.abs(z10)))),
        ('100% 폭발',   float(np.max(np.abs(z100)))),
        ('BLEVE',       float(np.max(np.abs(z_blv)))),
    ]

    ax_sum2.add_patch(Rectangle((0, 0.88), 1, 0.12,
                                 facecolor='#E8EAF6', transform=ax_sum2.transAxes))
    ax_sum2.text(0.5, 0.94, '▶ 동적 손상 판정',
                 ha='center', va='center', fontsize=9.5, fontweight='bold',
                 color=C_PRIMARY, transform=ax_sum2.transAxes)

    for ri, (sc_name, z_max) in enumerate(scenarios_verdict):
        stage_lbl, stage_col, stage_num = _damage_stage(z_max)
        y_ = 0.80 - ri * 0.175
        bg = '#EEF2F7' if ri % 2 == 0 else C_PANEL
        ax_sum2.add_patch(Rectangle((0, y_ - 0.04), 1.0, 0.15,
                                     facecolor=bg, transform=ax_sum2.transAxes))
        # 시나리오 이름
        ax_sum2.text(0.04, y_ + 0.04, sc_name,
                     ha='left', va='center', fontsize=8, color=C_MUTED,
                     transform=ax_sum2.transAxes)
        # 최대 변위
        ax_sum2.text(0.04, y_ - 0.015, f'δmax = {z_max:.2f} mm',
                     ha='left', va='center', fontsize=7.5, color=C_TEXT,
                     fontweight='bold', transform=ax_sum2.transAxes)
        # 손상 단계 배지
        ax_sum2.add_patch(FancyBboxPatch((0.62, y_ - 0.025), 0.34, 0.115,
                                          boxstyle='round,pad=0.010',
                                          facecolor=stage_col, alpha=0.18,
                                          edgecolor=stage_col, lw=1.5,
                                          transform=ax_sum2.transAxes))
        ax_sum2.text(0.79, y_ + 0.035, stage_num,
                     ha='center', va='center', fontsize=11, fontweight='bold',
                     color=stage_col, transform=ax_sum2.transAxes)
        ax_sum2.text(0.79, y_ - 0.012, stage_lbl,
                     ha='center', va='center', fontsize=8, fontweight='bold',
                     color=stage_col, transform=ax_sum2.transAxes)

    # 기준 표기
    ax_sum2.text(0.5, 0.025,
                 'KGS FP216 · ASCE 59-22\nUFC 3-340-02',
                 ha='center', va='bottom', fontsize=7.5, color=C_MUTED,
                 multialignment='center', transform=ax_sum2.transAxes,
                 linespacing=1.5)
    for sp in ax_sum2.spines.values():
        sp.set_visible(True); sp.set_color(C_PRIMARY); sp.set_alpha(0.4)

    # ── 하단 물성 정보 배너 ───────────────────────────────────
    fig.text(0.5, 0.013,
             f'구조 물성: fc={fc:.0f}MPa · Ec={Ec/1e9:.1f}GPa · ρ철근={rho_r:.1f}% · fy={fy:.0f}MPa · '
             f'Tn={Tn*1000:.1f}ms · δcr={delta_cr:.1f}mm · δy={delta_y:.1f}mm · δu={delta_u:.1f}mm  '
             '|  Newmark-β (β=0.25, γ=0.5)  |  KGS FP216 · ASCE 59-22 · UFC 3-340-02',
             fontsize=8.0, color=C_MUTED, ha='center', va='bottom')

    out_path = os.path.join(output_dir, 'kr_sdof_time_history.png')
    fig.savefig(out_path, bbox_inches='tight', dpi=200, facecolor=C_BG)
    plt.close(fig)
    log.info(f'SDOF 시간이력 동적응답 저장: {out_path}')
    return out_path
