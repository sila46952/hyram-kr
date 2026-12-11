"""
Copyright 2015-2025 National Technology & Engineering Solutions of Sandia, LLC (NTESS).
Under the terms of Contract DE-NA0003525 with NTESS, the U.S. Government retains certain rights in this software.

You should have received a copy of the GNU General Public License along with HyRAM+.
If not, see https://www.gnu.org/licenses/.

"""
import logging
import warnings
from copy import deepcopy
import numpy as np

from hyram.qra.defaults import get_leak_frequency_set_for_species
from hyram.qra.defaults.station_defaults import (
    AMB_TEMP_K, REL_HUMIDITY,
    REL_TEMP_350BAR_K, REL_PRES_350BAR_PA,
    REL_TEMP_700BAR_K, REL_PRES_700BAR_PA,
    STATION_OPS,
)
from hyram.qra.defaults.component_counts import (
    get_hyram_kr_h2_component_counts,
)
from hyramgui.hygu.models.fields import ChoiceField, BoolField, IntField, StringField, NumField, NumListField, FieldBase

from hyramgui import app_settings
from hyramgui.hygu.models.models import ModelBase
from hyramgui.hygu.utils.helpers import hround, InputStatus, ValidationResponse
from hyramgui.hygu.utils.units_of_measurement import (Distance, SmallDistance, Temperature, Fractional, MassFlow, Angle,
                                                 UNIT_TYPES_DICT, UNIT_TYPES_LIST)
from hyram.phys import api as phys
from hyram.utilities.custom_warnings import PhysicsWarning

from .enums import (FuelMixType, NozzleType, PhaseType, LeakSizeType, OverpressureType, MachSpeed,
                    ThermalProbitModel, OverpressureProbitModel, FailureDistribution, H2PressureType,
                    LeakSourceType)
from .fields import LognormField, DistributionField
from .qra_fixed_inputs import PIPE_INNER_DIAMETER_M
from hyram.rc_wall.input_limits import QRA_WALL_BOUNDS, validate_qra_wall_inputs
from hyram.rc_wall.m2 import DEFAULT_SHAPE_RATIO_R
from .units import Pressure, Time, Area, Volume, Density, Mass
from .species import species_dict, hydrogen, methane, propane, nitrogen, co2, ethane, nbutane, isobutane, npentane, isopentane, nhexane, blend

log = logging.getLogger(app_settings.APPNAME)

# Add custom unit options before defaults
global UNIT_TYPES_DICT
global UNIT_TYPES_LIST
for elem in [Pressure, Time, Area, Volume, Density, Mass]:
    UNIT_TYPES_DICT[elem.label] = elem
    UNIT_TYPES_LIST.insert(0, elem)


class State(ModelBase):
    """Representation of analysis parameter data.

    Attributes
    ----------
    pipe_diam : IntField
        Pipe outer diameter.
    seed : IntField
        Random seed.

    Notes
    -----
    Same state object can back multiple analysis form types.

    """
    pipe_diam: IntField
    seed: IntField

    # intermediate calculations
    _intermed_in_progress: bool = False

    # signal controller for conc_change update -> leak freq updates on field change
    _sync_conc_and_freqs: bool = True

    # automatically update fuel-specific parameters when relevant fields change
    _sync_fuel_params: bool = True

    etk_blowdown_plot: str = ""

    # plume results
    plume_plot: str
    plume_out_flow: float
    plume_contour_dicts: list

    # jet flame data/results
    jet_flame_points: list
    jet_flux_plot: str
    jet_temp_plot: str
    jet_mass_flow: float = None
    jet_srad: float = None
    jet_visible_len: float = None
    jet_radiant_frac: float = None
    jet_flux_data: [dict] = []

    # UO data/results
    uo_points: list
    uo_results: dict

    # Accumulation results
    acc_pressure_plot: str = ""
    acc_flam_plot: str = ""
    acc_layer_plot: str = ""
    acc_traj_plot: str = ""
    acc_flow_plot: str = ""
    acc_data_dicts: list = []
    acc_max_overp: float = -1
    acc_overp_t: float = -1

    occupant_data: list
    ignition_data: list

    # QRA results
    qra_results: dict = {}

    # _is_silent = False  # whether to trigger change events

    def __init__(self):
        """Initializes parameter values and history tracking. """
        super().__init__()

        rint = np.random.randint(10**(7-1), 10**7-1 + 1)
        self.seed = IntField('무작위 시드', slug='seed', value=rint)

        # Neither concentrations nor fuel_mix take precedence. e.g. user might select fuel mix directly, or might adjust conc in table.
        # Their values should correspond to one another and only be set by shared_state interaction or save/load.
        self.fuel_mix = ChoiceField('연료', slug='fuel', choices=FuelMixType, value=FuelMixType.h2)
        self.conc_h2 = NumField(hydrogen.name, slug=hydrogen.key, unit=Fractional.p, value=100, min_value=0, max_value=100)
        self.conc_ch4 = NumField(methane.name, slug=methane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_pro = NumField(propane.name, slug=propane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_n2 = NumField(nitrogen.name, slug=nitrogen.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_co2 = NumField(co2.name,slug=co2.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_eth = NumField(ethane.name, slug=ethane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_nbu = NumField(nbutane.name, slug=nbutane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_isb = NumField(isobutane.name, slug=isobutane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_npe = NumField(npentane.name, slug=npentane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_isp = NumField(isopentane.name, slug=isopentane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)
        self.conc_nhx = NumField(nhexane.name, slug=nhexane.key, unit=Fractional.p, value=0, min_value=0, max_value=100)

        self.fuels = [self.conc_h2, self.conc_ch4, self.conc_pro, self.conc_n2, self.conc_co2, self.conc_eth,
                      self.conc_nbu, self.conc_isb, self.conc_npe, self.conc_isp, self.conc_nhx]

        self.nozzle = ChoiceField('노즐 모델', slug='nozzle', choices=NozzleType, value=NozzleType.yuc)
        self.rel_phase = ChoiceField('유체 상태', slug='fluid_phase', choices=PhaseType, value=PhaseType.fluid)
        # Keep the persisted key stable across UI-label translations.  Older
        # HyRAM files already use this key.
        self.rel_p_abs = BoolField(
            '절대 압력 여부', slug='fluid_pressure_is_absolute', value=True)
        self.h2_pressure = ChoiceField('공칭충전압력', slug='h2_pressure', choices=H2PressureType, value=H2PressureType.bar700)
        self.rel_t = NumField('수소 온도', slug='rel_t', unit=Temperature.k, value=REL_TEMP_700BAR_K, min_value=-np.inf)
        self.rel_p = NumField('해석 압력', slug='rel_p', unit=Pressure.mpa, value=REL_PRES_700BAR_PA / 1e6)

        self.amb_p = NumField('대기압', slug='amb_p', unit=Pressure.mpa, value=0.101325)
        self.amb_t = NumField('부지 주변온도', slug='amb_t', unit=Temperature.k, value=AMB_TEMP_K, min_value=-np.inf)
        self.discharge = NumField('방출 계수', slug='discharge', value=1, min_value=0, max_value=1)

        self.leak_d = NumField('Leak diameter', slug='leak_d', unit=SmallDistance.mm, value=4.78)
        self.rel_angle = NumField('Release angle', slug='rel_angle', unit=Angle.deg, value=0)

        self.plume_plot_title = StringField('Plot title', slug='plume_plot_title', value="Mole Fraction of Leak")
        self.mole_contours = NumListField('Mole fraction contours', slug='mole_contours', value=[0.04])
        self.plume_mass_flow = NumField('Fluid mass flow rate (unchoked)', slug='plume_mass_flow', unit=MassFlow.kgs,
                                        value=None)
        self.plume_auto_limits = BoolField('Automatically set plot limits', slug='plume_auto_limits', value=True)
        self.plume_xmin = NumField('Minimum X value', slug='plume_xmin', unit=Distance.m, value=-2.5, min_value=-np.inf)
        self.plume_xmax = NumField('Maximum X value', slug='plume_xmax', unit=Distance.m, value=2.5, min_value=-np.inf)
        self.plume_ymin = NumField('Minimum Y value', slug='plume_ymin', unit=Distance.m, value=0, min_value=-np.inf)
        self.plume_ymax = NumField('Maximum Y value', slug='plume_ymax', unit=Distance.m, value=10, min_value=-np.inf)
        self.plume_mole_min = NumField('Mole fraction minimum', slug='plume_mole_min', value=0, unit=Fractional.fr)
        self.plume_mole_max = NumField('Mole fraction maximum', slug='plume_mole_max', value=0.1, unit=Fractional.fr)

        # Accumulation
        self.is_blowdown = BoolField('Release type', slug='is_blowdown', value=True)
        self.rel_h = NumField('Release height', slug='rel_h', unit=Distance.m, value=0)
        self.enclosure_h = NumField('Enclosure height', slug='enclosure_h', unit=Distance.m, value=2.72)
        self.floor_ceil_a = NumField('Floor/ceiling area', slug='floor_ceil_a', unit=Area.m2, value=16.72216)
        self.rel_wall_dist = NumField('Distance from release to wall', slug='rel_wall_dist', unit=Distance.m, value=2.1255)
        self.ceil_xarea = NumField('Vent 1 (ceiling ) cross-sectional area', slug='ceil_xarea', unit=Area.m2, value=0.090792)
        self.ceil_h = NumField('Vent 1 (ceiling) height from floor', slug='ceil_h', unit=Distance.m, value=2.42)
        self.floor_xarea = NumField('Vent 2 (floor) cross-sectional area', slug='floor_xarea', unit=Area.m2, value=0.00762)
        self.floor_h = NumField('Vent 2 (floor) height from floor', slug='floor_h', unit=Distance.m, value=0.044)
        self.tank_v = NumField('Tank volume', slug='tank_v', unit=Volume.m3, value=0.00363)
        self.vent_flow = NumField('Vent volumetric flow rate', slug='vent_flow', value=0)
        self.out_ts = NumListField('Output pressures at these times', slug='out_ts', unit=Time.sec,
                                   value=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26,
                                          27, 28, 29, 29.5])
        self.t_max = NumField('Maximum time', slug='t_max', unit=Time.sec, value=30.0)
        self.do_p_lines = BoolField('Draw horizontal lines at specified pressures', slug='do_p_lines', value=False)
        self.line_ps = NumListField('Pressures to mark', slug='line_ps', unit=Pressure.kpa, value=[13.8, 15, 55.2])

        self.do_p_ts = BoolField('Mark specified pressure/time intersections', slug='do_p_ts', value=False)
        self.pair_ts = NumListField('Times', slug='pair_ts', unit=Time.sec, value=[1, 15, 20])
        self.pair_ps = NumListField('Pressures', slug='pair_ps', unit=Pressure.kpa, value=[13.8, 15, 55.2])

        # === FLAME Inputs ===
        self.flame_contours = NumListField('Contour levels (kW/m<sup>2</sup>)', slug='flame_contours', value=[1.577, 4.732, 25.237])
        self.flame_auto_limits = BoolField('Automatically set plot limits', slug='flame_auto_limits', value=True)
        self.heat_xmin = NumField('Heat flux X min', slug='heat_xmin', unit=Distance.m, value=-5, min_value=-np.inf)
        self.heat_xmax = NumField('Heat flux X max', slug='heat_xmax', unit=Distance.m, value=15, min_value=-np.inf)
        self.heat_ymin = NumField('Heat flux Y min', slug='heat_ymin', unit=Distance.m, value=-10, min_value=-np.inf)
        self.heat_ymax = NumField('Heat flux Y max', slug='heat_ymax', unit=Distance.m, value=10, min_value=-np.inf)
        self.heat_zmin = NumField('Heat flux Z min', slug='heat_zmin', unit=Distance.m, value=-10, min_value=-np.inf)
        self.heat_zmax = NumField('Heat flux Z max', slug='heat_zmax', unit=Distance.m, value=10, min_value=-np.inf)
        self.temp_xmin = NumField('Temperature X min', slug='temp_xmin', unit=Distance.m, value=-5, min_value=-np.inf)
        self.temp_xmax = NumField('Temperature X max', slug='temp_xmax', unit=Distance.m, value=15, min_value=-np.inf)
        self.temp_ymin = NumField('Temperature Y min', slug='temp_ymin', unit=Distance.m, value=-10, min_value=-np.inf)
        self.temp_ymax = NumField('Temperature Y max', slug='temp_ymax', unit=Distance.m, value=10, min_value=-np.inf)

        self.jet_flame_points = [
            (0.01, 1, 0.01),
            (0.5, 1, 0.5),
            (1, 1, 0.5),
            (2, 2, 1),
            (2.5, 1, 1),
            (5, 2, 1),
            (10, 2, 0.5),
            (15, 2, 0.5),
            (25, 2, 1),
            (40, 2, 2),
        ]

        # === Unconfined Overpressure Inputs ===
        self.uo_overp_contours = NumListField('Overpressure contours', slug='uo_overp_contours', value=[7, 13.7, 20.7])
        self.uo_impulse_contours = NumListField('Impulse contours', slug='uo_impulse_contours', value=[0.13, 0.18, 0.27])
        self.uo_auto_limits = BoolField('Automatically set plot limits', slug='uo_auto_limits', value=True)
        self.uo_overp_xmin = NumField('Overpressure X min', slug='uo_overp_xmin', unit=Distance.m, value=-35, min_value=-np.inf)
        self.uo_overp_xmax = NumField('Overpressure X max', slug='uo_overp_xmax', unit=Distance.m, value=35, min_value=-np.inf)
        self.uo_overp_ymin = NumField('Overpressure Y min', slug='uo_overp_ymin', unit=Distance.m, value=0, min_value=-np.inf)
        self.uo_overp_ymax = NumField('Overpressure Y max', slug='uo_overp_ymax', unit=Distance.m, value=35, min_value=-np.inf)
        self.uo_overp_zmin = NumField('Overpressure Z min', slug='uo_overp_zmin', unit=Distance.m, value=-35, min_value=-np.inf)
        self.uo_overp_zmax = NumField('Overpressure Z max', slug='uo_overp_zmax', unit=Distance.m, value=35, min_value=-np.inf)
        self.uo_impulse_xmin = NumField('Impulse X min', slug='uo_impulse_xmin', unit=Distance.m, value=-2, min_value=-np.inf)
        self.uo_impulse_xmax = NumField('Impulse X max', slug='uo_impulse_xmax', unit=Distance.m, value=4.5, min_value=-np.inf)
        self.uo_impulse_ymin = NumField('Impulse Y min', slug='uo_impulse_ymin', unit=Distance.m, value=0, min_value=-np.inf)
        self.uo_impulse_ymax = NumField('Impulse Y max', slug='uo_impulse_ymax', unit=Distance.m, value=3, min_value=-np.inf)
        self.uo_impulse_zmin = NumField('Impulse Z min', slug='uo_impulse_zmin', unit=Distance.m, value=-3, min_value=-np.inf)
        self.uo_impulse_zmax = NumField('Impulse Z max', slug='uo_impulse_zmax', unit=Distance.m, value=3, min_value=-np.inf)

        self.uo_points = [
            (1, 0, 1),
            (2, 0, 2),
        ]

        # === ETK Inputs ===
        self.etk_t = NumField('Temperature', slug='etk_t', unit=Temperature.k, value=298)
        self.etk_p = NumField('Pressure (absolute)', slug='etk_p', unit=Pressure.pa, value=110_000)
        self.etk_d = NumField('Density', slug='etk_d', unit=Density.kgpm3, value=None)
        self.etk_v = NumField('Volume', slug='etk_v', unit=Volume.l, value=None)
        self.etk_m = NumField('Mass', slug='etk_m', unit=Mass.kg, value=None)
        self.etk_p_amb = NumField('Ambient pressure', slug='etk_p_amb', unit=Pressure.pa, value=101_325)
        self.etk_orif_d = NumField('Orifice diameter', slug='etk_orif_d', unit=Distance.mm, value=10)
        self.etk_discharge = NumField('Discharge coefficient', slug='etk_discharge', value=1)
        self.etk_is_blowdown = BoolField('Release type', slug='etk_is_blowdown', value=True)
        self.etk_flow = NumField('Mass flow rate (kg/s)', slug='etk_flow', unit=MassFlow.kgs, value=None)  # returned if flow calc is steady
        self.etk_t_empty = NumField('Time to empty (s)', slug='etk_t_empty', unit=Time.sec, value=None)  # if flow calc is blowdown
        self.etk_blowdown_plot = ""


        # === QRA parameters ===
        _kc = get_hyram_kr_h2_component_counts()
        self.n_compressors = IntField('# Compressors', slug='n_compressors', value=_kc['compressor'])
        self.n_vessels = IntField('# Vessels', slug='n_vessels', value=_kc['vessel'])
        self.n_valves = IntField('# Valves', slug='n_valves', value=_kc['valve'])
        self.n_instruments = IntField('# Instruments', slug='n_instruments', value=_kc['instrument'])
        self.n_joints = IntField('# Joints', slug='n_joints', value=_kc['joint'])
        self.n_hoses = IntField('# Hoses', slug='n_hoses', value=_kc['hose'])
        self.n_filters = IntField('# Filters', slug='n_filters', value=_kc['filter'])
        self.n_flanges = IntField('# Flanges', slug='n_flanges', value=0)
        self.n_exchangers = IntField('# Heat exchangers', slug='n_exchangers', value=0)
        self.n_vaporizers = IntField('# Vaporizers', slug='n_vaporizers', value=0)
        self.n_arms = IntField('# Loading arms', slug='n_arms', value=0)
        self.n_extra1 = IntField('# Extra component 1', slug='n_extra1', value=0)
        self.n_extra2 = IntField('# Extra component 2', slug='n_extra2', value=0)

        self.pipe_l = NumField('배관 길이', slug='pipe_l', unit=Distance.m, value=_kc['pipe'])
        self.pipe_d = NumField('배관 내경', slug='pipe_d', unit=SmallDistance.mm, value=PIPE_INNER_DIAMETER_M * 1000)
        self.pipe_od = NumField('Pipe outer diameter', slug='pipe_od', unit=SmallDistance.inch, value=None)   # value=0.375)
        self.pipe_thick = NumField('Pipe wall thickness', slug='pipe_thick', unit=SmallDistance.inch, value=None)  # value=0.065)
        self.pipe_d.changed += self.refresh_pipe_diams

        self.humidity = NumField('부지 상대습도 (사용자 입력)', slug='humid', value=REL_HUMIDITY, min_value=0, max_value=1.0)

        # 충전소 구성요소 배치 거리 (압축기=0m 기준)
        self.station_storage_x   = NumField('저장탱크 위치 (압축기로부터)',  slug='station_storage_x',   unit=Distance.m, value=24.0, min_value=1.0)
        self.station_dispenser_x = NumField('디스펜서 위치 (압축기로부터)', slug='station_dispenser_x', unit=Distance.m, value=48.0, min_value=1.0)
        self.station_vehicle_x   = NumField('차량 위치 (압축기로부터)',      slug='station_vehicle_x',   unit=Distance.m, value=62.0, min_value=1.0)
        self.leak_source         = ChoiceField('누출 발생 지점', slug='leak_source',
                                               choices=LeakSourceType, value=LeakSourceType.dispenser)

        self.wall_x = NumField('방호벽 거리 (누출원으로부터)', slug='wall_x', unit=Distance.m, value=100.0, min_value=1.0)
        self.wall_width = NumField('구조해석폭 B', slug='wall_width', unit=Distance.m, value=1.0, min_value=1.0)
        self.wall_length = NumField('실제 방호벽 길이 L (배치도)', slug='wall_length', unit=Distance.m,
            value=None, min_value=0.0, max_value=np.inf,
            tooltip='실제 좌우 전체 길이. 구조해석폭 B와 별개이며 차폐효과 계산에는 사용하지 않습니다. 미입력 시 위치 기호만 표시합니다.')
        self.wall_height = NumField('방호벽 높이', slug='wall_height', unit=Distance.m, value=2.0, min_value=0.5)
        self.wall_thickness = NumField('방호벽 두께', slug='wall_thickness', unit=Distance.m, value=0.20, min_value=0.1)
        self.wall_concrete_fc = NumField("콘크리트 설계 기준 강도 f'c (MPa)", slug='wall_concrete_fc', value=30.0,
            min_value=0.0, max_value=np.inf,
            tooltip='사용자 지정 강도. 자동 재료모델: 12–120 MPa (fib MC2010). 범위 밖은 별도 모델 검증 필요.')
        self.wall_damping_percent = NumField('감쇠비 (%)', slug='wall_damping_percent', value=0.0, min_value=0.0)
        self.wall_concrete_ft = NumField("인장강도 ft (MPa)", slug='wall_concrete_ft', value=None, min_value=0.0, max_value=10.0)
        self.wall_concrete_fr = NumField("휨강도 fr (MPa)", slug='wall_concrete_fr', value=None, min_value=0.0, max_value=15.0)
        self.wall_concrete_fv = NumField("전단강도 fv (MPa)", slug='wall_concrete_fv', value=None, min_value=0.0, max_value=10.0)
        self.wall_mix_cement  = NumField("배합 — 시멘트 (kg/m³)", slug='wall_mix_cement',  value=350.0, min_value=150.0, max_value=650.0)
        self.wall_mix_water   = NumField("배합 — 물 (kg/m³)",     slug='wall_mix_water',   value=175.0, min_value=100.0, max_value=280.0)
        self.wall_mix_sand    = NumField("배합 — 모래/잔골재 (kg/m³)", slug='wall_mix_sand', value=700.0, min_value=300.0, max_value=1200.0)
        self.wall_mix_gravel  = NumField("배합 — 자갈/굵은골재 (kg/m³)", slug='wall_mix_gravel', value=1050.0, min_value=400.0, max_value=1500.0)
        self.wall_rebar_ratio = NumField("철근비 ρ (%, 0=무근)", slug='wall_rebar_ratio', value=0.1534, min_value=0.0, max_value=3.0)
        self.wall_rebar_fy    = NumField("철근 항복강도 fy (MPa)", slug='wall_rebar_fy',   value=400.0, min_value=200.0, max_value=600.0)

        # The QRA wall block is the single user-facing source for the
        # independent RC-wall M1-M3 load chain.  The numerical M2 controls
        # live here as advanced analysis settings, not on the UO form.
        self.wall_analysis_enabled = BoolField(
            'RC 방호벽 M1~M7 해석', slug='wall_analysis_enabled', value=False)
        self.wall_distance_sweep = NumListField(
            'M1 거리 스윕', slug='wall_distance_sweep',
            value=[5, 10, 15, 20, 25, 30])
        self.wall_m2_shape_ratio = NumField(
            'M2 Duvall 형상비 r', slug='wall_m2_shape_ratio',
            value=DEFAULT_SHAPE_RATIO_R, min_value=1.0000001)
        self.wall_duvall_fixed_amplitude = BoolField(
            '듀발 계수 P₀ 고정', slug='wall_duvall_fixed_amplitude', value=False)
        self.wall_m2_time_step = NumField(
            'M2 시간이력 간격 dt', slug='wall_m2_time_step',
            unit=Time.sec, value=0.0001, min_value=0.0)

        self.n_vehicles = IntField('차량 수', slug='n_vehicles', value=STATION_OPS['num_vehicles'])
        self.n_fuelings = NumField('1일 차량당 충전 횟수', slug='n_fuelings', value=STATION_OPS['daily_fuelings'])
        self.n_vehicle_days = NumField('차량 운행 일수', slug='n_vehicle_days', value=STATION_OPS['vehicle_days'])

        self.mass_flow_leak = ChoiceField('누출 크기', slug='mass_flow_leak', choices=LeakSizeType, value=LeakSizeType.ld01)
        self.mass_flow = NumField('누출 질량유량', slug='mass_flow', unit=MassFlow.kgs, value=None)  # if unchoked

        self.facility_l = NumField('시설 길이 (x축)', slug='facility_l', unit=Distance.m, value=20)
        self.facility_w = NumField('시설 폭 (z축)', slug='facility_w', unit=Distance.m, value=12)
        self.exclusion = NumField('제외 반경', slug='exclusion', unit=Distance.m, value=0.01)

        self.override_d01 = NumField('0.01% 누출 연간 빈도 (재정의)', slug='override_d01', value=None)
        self.override_d1 = NumField('0.10% 누출 연간 빈도 (재정의)', slug='override_d1', value=None)
        self.override_1 = NumField('1% 누출 연간 빈도 (재정의)', slug='override_1', value=None)
        self.override_10 = NumField('10% 누출 연간 빈도 (재정의)', slug='override_10', value=None)
        self.override_100 = NumField('100% 누출 연간 빈도 (재정의)', slug='override_100', value=None)
        self.override_fail = NumField('100% 누출 연간 빈도 - 사고 및 차단 고장 (재정의)',
                                      slug='override_fail', value=None)
        self.detection = NumField('가스 감지 신뢰도', slug='detection', value=0.9,
                                  min_value = 0, max_value = 1)

        self.compressor_d01 = LognormField(label="0.01%", slug='compressor_d01')
        self.compressor_d1 = LognormField(label="0.1%", slug='compressor_d1')
        self.compressor_1 = LognormField(label="1%", slug='compressor_1')
        self.compressor_10 = LognormField(label="10%", slug='compressor_10')
        self.compressor_100 = LognormField(label="100%", slug='compressor_100')

        self.vessel_d01 = LognormField(label="0.01%", slug='vessel_d01')
        self.vessel_d1 = LognormField(label="0.1%", slug='vessel_d1')
        self.vessel_1 = LognormField(label="1%", slug='vessel_1')
        self.vessel_10 = LognormField(label="10%", slug='vessel_10')
        self.vessel_100 = LognormField(label="100%", slug='vessel_100')

        self.filter_d01 = LognormField(label="0.01%", slug='filter_d01')
        self.filter_d1 = LognormField(label="0.1%", slug='filter_d1')
        self.filter_1 = LognormField(label="1%", slug='filter_1')
        self.filter_10 = LognormField(label="10%", slug='filter_10')
        self.filter_100 = LognormField(label="100%", slug='filter_100')

        self.flange_d01 = LognormField(label="0.01%", slug='flange_d01')
        self.flange_d1 = LognormField(label="0.1%", slug='flange_d1')
        self.flange_1 = LognormField(label="1%", slug='flange_1')
        self.flange_10 = LognormField(label="10%", slug='flange_10')
        self.flange_100 = LognormField(label="100%", slug='flange_100')

        self.hose_d01 = LognormField(label="0.01%", slug='hose_d01')
        self.hose_d1 = LognormField(label="0.1%", slug='hose_d1')
        self.hose_1 = LognormField(label="1%", slug='hose_1')
        self.hose_10 = LognormField(label="10%", slug='hose_10')
        self.hose_100 = LognormField(label="100%", slug='hose_100')

        self.joint_d01 = LognormField(label="0.01%", slug='joint_d01')
        self.joint_d1 = LognormField(label="0.1%", slug='joint_d1')
        self.joint_1 = LognormField(label="1%", slug='joint_1')
        self.joint_10 = LognormField(label="10%", slug='joint_10')
        self.joint_100 = LognormField(label="100%", slug='joint_100')

        self.pipe_d01 = LognormField(label="0.01%", slug='pipe_d01')
        self.pipe_d1 = LognormField(label="0.1%", slug='pipe_d1')
        self.pipe_1 = LognormField(label="1%", slug='pipe_1')
        self.pipe_10 = LognormField(label="10%", slug='pipe_10')
        self.pipe_100 = LognormField(label="100%", slug='pipe_100')

        self.valve_d01 = LognormField(label="0.01%", slug='valve_d01')
        self.valve_d1 = LognormField(label="0.1%", slug='valve_d1')
        self.valve_1 = LognormField(label="1%", slug='valve_1')
        self.valve_10 = LognormField(label="10%", slug='valve_10')
        self.valve_100 = LognormField(label="100%", slug='valve_100')

        self.instrument_d01 = LognormField(label="0.01%", slug='instrument_d01')
        self.instrument_d1 = LognormField(label="0.1%", slug='instrument_d1')
        self.instrument_1 = LognormField(label="1%", slug='instrument_1')
        self.instrument_10 = LognormField(label="10%", slug='instrument_10')
        self.instrument_100 = LognormField(label="100%", slug='instrument_100')

        self.exchanger_d01 = LognormField(label="0.01%", slug='exchanger_d01')
        self.exchanger_d1 = LognormField(label="0.1%", slug='exchanger_d1')
        self.exchanger_1 = LognormField(label="1%", slug='exchanger_1')
        self.exchanger_10 = LognormField(label="10%", slug='exchanger_10')
        self.exchanger_100 = LognormField(label="100%", slug='exchanger_100')

        self.vaporizer_d01 = LognormField(label="0.01%", slug='vaporizer_d01')
        self.vaporizer_d1 = LognormField(label="0.1%", slug='vaporizer_d1')
        self.vaporizer_1 = LognormField(label="1%", slug='vaporizer_1')
        self.vaporizer_10 = LognormField(label="10%", slug='vaporizer_10')
        self.vaporizer_100 = LognormField(label="100%", slug='vaporizer_100')

        self.arm_d01 = LognormField(label="0.01%", slug='arm_d01')
        self.arm_d1 = LognormField(label="0.1%", slug='arm_d1')
        self.arm_1 = LognormField(label="1%", slug='arm_1')
        self.arm_10 = LognormField(label="10%", slug='arm_10')
        self.arm_100 = LognormField(label="100%", slug='arm_100')

        self.extra1_d01 = LognormField(label="0.01%", slug='extra1_d01')
        self.extra1_d1 = LognormField(label="0.1%", slug='extra1_d1')
        self.extra1_1 = LognormField(label="1%", slug='extra1_1')
        self.extra1_10 = LognormField(label="10%", slug='extra1_10')
        self.extra1_100 = LognormField(label="100%", slug='extra1_100')

        self.extra2_d01 = LognormField(label="0.01%", slug='extra2_d01')
        self.extra2_d1 = LognormField(label="0.1%", slug='extra2_d1')
        self.extra2_1 = LognormField(label="1%", slug='extra2_1')
        self.extra2_10 = LognormField(label="10%", slug='extra2_10')
        self.extra2_100 = LognormField(label="100%", slug='extra2_100')

        # Order must match component_data.py dicts in QRA backend
        self.compressor_leak_freqs = [self.compressor_d01, self.compressor_d1, self.compressor_1, self.compressor_10, self.compressor_100]
        self.vessel_leak_freqs = [self.vessel_d01, self.vessel_d1, self.vessel_1, self.vessel_10, self.vessel_100]
        self.filter_leak_freqs = [self.filter_d01, self.filter_d1, self.filter_1, self.filter_10, self.filter_100]
        self.flange_leak_freqs = [self.flange_d01, self.flange_d1, self.flange_1, self.flange_10, self.flange_100]
        self.hose_leak_freqs = [self.hose_d01, self.hose_d1, self.hose_1, self.hose_10, self.hose_100]
        self.joint_leak_freqs = [self.joint_d01, self.joint_d1, self.joint_1, self.joint_10, self.joint_100]
        self.pipe_leak_freqs = [self.pipe_d01, self.pipe_d1, self.pipe_1, self.pipe_10, self.pipe_100]
        self.valve_leak_freqs = [self.valve_d01, self.valve_d1, self.valve_1, self.valve_10, self.valve_100]
        self.instrument_leak_freqs = [self.instrument_d01, self.instrument_d1, self.instrument_1, self.instrument_10, self.instrument_100]
        self.exchanger_leak_freqs = [self.exchanger_d01, self.exchanger_d1, self.exchanger_1, self.exchanger_10, self.exchanger_100]
        self.vaporizer_leak_freqs = [self.vaporizer_d01, self.vaporizer_d1, self.vaporizer_1, self.vaporizer_10, self.vaporizer_100]
        self.arm_leak_freqs = [self.arm_d01, self.arm_d1, self.arm_1, self.arm_10, self.arm_100]
        self.extra1_leak_freqs = [self.extra1_d01, self.extra1_d1, self.extra1_1, self.extra1_10, self.extra1_100]
        self.extra2_leak_freqs = [self.extra2_d01, self.extra2_d1, self.extra2_1, self.extra2_10, self.extra2_100]
        self.component_leak_sets = [self.compressor_leak_freqs,
                                    self.vessel_leak_freqs,
                                    self.filter_leak_freqs,
                                    self.flange_leak_freqs,
                                    self.hose_leak_freqs,
                                    self.joint_leak_freqs,
                                    self.pipe_leak_freqs,
                                    self.valve_leak_freqs,
                                    self.instrument_leak_freqs,
                                    self.exchanger_leak_freqs,
                                    self.vaporizer_leak_freqs,
                                    self.arm_leak_freqs,
                                    self.extra1_leak_freqs,
                                    self.extra2_leak_freqs]

        self.fail_nozzle_po = DistributionField("노즐 (팝오프 고장)", "팝오프", slug="nozzle_po",
                                                distr=FailureDistribution.beta, pa=0.5, pb=610415.5)
        self.fail_nozzle_ftc = DistributionField("노즐 (닫힘 실패)", "닫힘 실패", slug="nozzle_ftc",
                                                 distr=FailureDistribution.ev, pa=0.002, pb=0)
        self.fail_mvalve_ftc = DistributionField("수동 밸브 (닫힘 실패)", "닫힘 실패", slug="mvalve_ftc",
                                                 distr=FailureDistribution.ev, pa=0.001, pb=0)
        self.fail_svalve_ftc = DistributionField("솔레노이드 밸브 (닫힘 실패)", "닫힘 실패", slug="svalve_ftc",
                                                 distr=FailureDistribution.ev, pa=0.002, pb=0)
        self.fail_svalve_ccf = DistributionField("솔레노이드 밸브 (공통원인 고장)", "공통원인 고장", slug="svalve_ccf",
                                                 distr=FailureDistribution.ev, pa=0.000128, pb=0)
        self.fail_pvalve_fto = DistributionField("압력 릴리프 밸브 (열림 실패)", "열림 실패", slug="pvalve_fto",
                                                 distr=FailureDistribution.ln, pa=-11.74, pb=0.67)
        self.fail_coupling_ftc = DistributionField("브레이크어웨이 커플링 (닫힘 실패)", "닫힘 실패", slug="coupling_ftc",
                                                   distr=FailureDistribution.beta, pa=0.5, pb=5031)
        self.acc_fuel_overp = DistributionField("충전 중 과압", "", slug="acc_fuel_overp",
                                                distr=FailureDistribution.beta, pa=3.5, pb=310289.5)
        self.acc_driveoff = DistributionField("차량 출발 사고 (드라이브오프)", "", slug="acc_driveoff",
                                              distr=FailureDistribution.beta, pa=31.5, pb=610384.5)

        self.overp_method = ChoiceField('과압 계산 방법', slug='overp_method', choices=OverpressureType,
                                               value=OverpressureType.bst)
        self.mach_speed = ChoiceField('마하 화염 속도', slug='mach_speed', choices=MachSpeed, value=MachSpeed.s5d2)
        self.tnt_factor = NumField('TNT 등가 계수', slug='tnt_factor', value=0.03)
        self.thermal_probit = ChoiceField('열복사 프로빗 모델', slug='thermal_probit', choices=ThermalProbitModel,
                                          value=ThermalProbitModel.eis)
        self.exposure_time = NumField('열복사 노출 시간', slug='exposure_t', unit=Time.sec, value=30)
        self.overp_probit = ChoiceField('과압 프로빗 모델', slug='overp_probit', choices=OverpressureProbitModel,
                                        value=OverpressureProbitModel.hea)

        # keys must match UI (see OccupantField.qml)
        self.occupant_data = [
            {
                'occupants': 9,
                'descrip': 'Station workers',
                'hours': 2000,
                'units': 0,  # index corresponding to [meter, inch, ft, yard]. Convert to meters in analysis.
                'xd': 1,
                'xa': 1,
                'xb': 20,
                'yd': 2,
                'ya': 0,
                'yb': 0,
                'zd': 1,
                'za': 1,
                'zb': 12,
            }
        ]

        self.ignition_data = [
            {
                'min': None,
                'max': 0.125,
                'immed': 0.008,
                'delay': 0.004,
            },
            {
                'min': 0.125,
                'max': 6.25,
                'immed': 0.053,
                'delay': 0.027,
            },
            {
                'min': 6.25,
                'max': None,
                'immed': 0.23,
                'delay': 0.12,
            },
        ]

        # store list of parameters for easy iteration; manually skip excluded params
        self.fields = []
        for attr, value in self.__dict__.items():
            if issubclass(type(value), FieldBase):
                if value.slug == "output_directory":
                    continue
                self.fields.append(value)

        # Update fuel mix when user changes a concentration
        for field in self.fuels:
            field.changed += lambda fld: self.handle_conc_change(fld)

        # Update component data when phase changed (fuel changes handle this elsewhere)
        self.rel_phase.changed += lambda x: self.set_fuel_specific_parameters()
        # 충전 압력 변경 시 rel_p/rel_t만 자동 업데이트
        self.h2_pressure.changed += lambda x: self._apply_h2_pressure()

        self.set_fuel_specific_parameters()
        super().post_init()

    def _get_rel_pressure(self):
        """ Get actual release pressure depending on whether gauge or absolute. """
        rel_p = self.rel_p.value
        rel_is_abs = self.rel_p_abs.value
        if not rel_is_abs:
            rel_p += self.amb_p.value
        return rel_p

    def _get_rel_pressure_raw(self):
        """ Get actual raw release pressure depending on whether gauge or absolute. """
        rel_p = self.rel_p.value_raw
        rel_is_abs = self.rel_p_abs.value
        if not rel_is_abs:
            rel_p += self.amb_p.value_raw
        return rel_p


    # ==============================
    # ==== PARAMETER VALIDATION ====
    def _restore_wall_inputs(self, data: dict):
        # Old files can contain obsolete strength entry limits. Preserve the
        # user value for explicit material-domain validation;
        # never silently substitute the previous/default value on load.
        limits = {key: (spec[1], spec[2]) for key, spec in QRA_WALL_BOUNDS.items()}
        limits.update(wall_m2_shape_ratio=(1.0000001, np.inf),
                      wall_m2_time_step=(0.0, np.inf))
        limits['wall_concrete_fc'] = (0.0, np.inf)  # Free entry; preflight explains model support.
        for key, (lower, upper) in limits.items():
            field = getattr(self, key)
            field._min_value, field._max_value = lower, upper
            raw = data[key]['value']
            # NumField setters reject out-of-range values; importing must
            # retain them so the user sees and corrects the offending input.
            field._value = None if raw is None else float(raw)
            field.changed_by_model.notify(field)
        self.wall_distance_sweep._value = deepcopy(data['wall_distance_sweep']['value'])
        self.wall_distance_sweep.changed_by_model.notify(self.wall_distance_sweep)

    def check_valid(self) -> ValidationResponse:
        """Validates parameter values in form-wide manner. For example, validation of a parameter which depends on another parameter
        is done here.

        Notes
        -----
        QRA validity is checked by QRA form and not here.
        Checks for errors first, then warnings, so most serious is shown first.

        Returns : ValidationResponse
        """
        shared_state_resp = self.check_valid_shared_state()
        if shared_state_resp.status != InputStatus.GOOD:
            return shared_state_resp

        return ValidationResponse(InputStatus.GOOD, '')

    def check_valid_shared_state(self) -> ValidationResponse:
        """Checks validity of state parameters.

        Notes
        -----
        Use HTML-style or markdown for text formatting and not RichText, as it will break dynamic width calculation in QML.

        """
        conc_sum = self._get_species_conc_sum()
        if conc_sum < 100 or conc_sum > 100:
            return ValidationResponse(InputStatus.WARN, 'Fuel concentrations must sum to 100%')

        # verify release pressure is valid
        if self.is_saturated:
            rel_p = self.rel_p.value_raw / 1e6
            amb_p = self.amb_p.value_raw / 1e6

            rel_is_abs = self.rel_p_abs.value
            if not rel_is_abs:
                rel_p += amb_p

            if self.fuel_mix.value in [FuelMixType.h2, FuelMixType.c3h8, FuelMixType.ch4]:
                p_crit = species_dict[self.fuel_mix.value].p_crit
            else:
                p_crit = 0

            if rel_p <= amb_p or rel_p > p_crit:
                return ValidationResponse(InputStatus.ERROR, f'Saturated release pressure must be between ambient pressure '
                                                             f'and critical pressure ({p_crit} MPa)')

        return ValidationResponse(InputStatus.GOOD, '')

    def check_valid_qra(self) -> ValidationResponse:
        """Checks validity of state parameters. """
        # can't use bauwens overpressure method with head impact or structural collapse
        if (self.overp_method.value == OverpressureType.bau and self.overp_probit.value in [OverpressureProbitModel.hea,
                                                                                            OverpressureProbitModel.col]):
            return ValidationResponse(InputStatus.ERROR,
                                      '<i>Bauwens</i> overpressure method does not produce impulse values and cannot be used '
                                      'with <i>head impact</i> or <i>structural collapse</i> overpressure probit models')

        if self.fuel_mix.value != FuelMixType.h2:
            return ValidationResponse(InputStatus.WARN,
                                      'Default data for dispenser failures were generated for high-pressure gaseous hydrogen '
                                      'systems and may not be appropriate for the selected fuel')

        if self.pipe_d.is_null and (self.pipe_od.is_null or self.pipe_thick.is_null):
            return ValidationResponse(InputStatus.ERROR,
                                      'Enter pipe inner diameter or outer diameter and thickness')

        if self.humidity.is_null:
            return ValidationResponse(InputStatus.ERROR,
                                      'Enter site relative humidity')

        if self.wall_analysis_enabled.value:
            if not self.wall_length.is_null and (
                    not np.isfinite(self.wall_length.value_raw) or self.wall_length.value_raw <= 0):
                return ValidationResponse(InputStatus.ERROR, '실제 방호벽 길이는 양수로 입력하거나 비워두세요')
            if self.fuel_mix.value != FuelMixType.h2:
                return ValidationResponse(
                    InputStatus.ERROR,
                    'RC 방호벽 M1~M7 해석은 수소(H2)만 지원합니다')
            if self.overp_method.value != OverpressureType.bst:
                return ValidationResponse(
                    InputStatus.ERROR,
                    'RC 방호벽 M1~M3 하중 연결은 BST 과압 방법에서만 사용할 수 있습니다')
            for field, label in (
                    (self.wall_x, '방호벽 거리'),
                    (self.wall_width, '방호벽 폭'),
                    (self.wall_height, '방호벽 높이'),
                    (self.wall_thickness, '방호벽 두께'),
                    (self.wall_concrete_fc, '콘크리트 설계 기준 강도'),
                    (self.wall_damping_percent, '감쇠비'),
                    (self.wall_distance_sweep, 'M1 거리 스윕'),
                    (self.wall_m2_shape_ratio, 'M2 형상비 r'),
                    (self.wall_m2_time_step, 'M2 시간이력 간격 dt')):
                if field.value is None or (isinstance(field.value, (list, tuple)) and not field.value):
                    return ValidationResponse(InputStatus.ERROR, f'{label}을 입력하세요')
            try:
                keys = (*QRA_WALL_BOUNDS, 'wall_m2_shape_ratio',
                        'wall_m2_time_step', 'wall_distance_sweep')
                validate_qra_wall_inputs({key: getattr(self, key).value_raw for key in keys},
                                        load_controls=True)
            except ValueError as exc:
                return ValidationResponse(InputStatus.ERROR, str(exc))

        return ValidationResponse(InputStatus.GOOD, '')

    def check_valid_accum(self) -> ValidationResponse:
        last_t = float(self.out_ts.value[-1])
        if len(self.out_ts.value) > 0 and self.t_max.value < last_t:
            return ValidationResponse(InputStatus.ERROR,
                                      'Enter maximum time greater than output times')
        return ValidationResponse(InputStatus.GOOD, '')

    def refresh_pipe_diams(self, _):
        if not self.pipe_d.is_null:
            self.pipe_od.value = None
            self.pipe_thick.value = None

    def get_diff(self) -> list:
        """Returns fields which changed in last history tracking. """
        curr = self.to_dict()
        if self._redo_history:
            # was an undo
            prev = self._redo_history[-1]
        elif len(self._history) > 1:
            prev = self._history[-2]
        else:
            return []

        diff_keys = []
        for key in curr.keys():
            c1 = curr.get(key)
            p1 = prev.get(key)
            if c1 != p1:
                diff_keys.append(key)
        return diff_keys

    def _handle_full_refresh(self, study_type: ChoiceField):
        """Refresh form and available parameters when analysis sample type changes. """
        self._refresh_intermediate_params()
        self._record_state_change()

    def _refresh_intermediate_params(self) -> None:
        """ Updates intermediate parameters via pool. """
        if self._intermed_in_progress:
            return
        self._intermed_in_progress = True
        params = self.get_prepped_param_dict()

        # results = _calc_intermediate_params(params, study_type)
        # fill in values

        self._intermed_in_progress = False

    # ===================
    # ==== JET FLAME ====
    def set_jet_flame_point_data(self, idx: int, data: list) -> None:
        self.jet_flame_points[idx] = deepcopy(data)
        self._handle_param_change()

    def add_jet_flame_point(self):
        self.jet_flame_points.append((0,0,0))
        self._handle_param_change()

    def remove_jet_flame_point(self, index: int):
        """Removes jet_flame flow rate threshold specified by index into jet_flame list.
        """
        removed_data = self.jet_flame_points.pop(index)
        self._handle_param_change()

    # =======================
    # ==== UNCONF. OVERP ====
    def set_uo_point_data(self, idx: int, data: list) -> None:
        self.uo_points[idx] = deepcopy(data)
        self._handle_param_change()

    def add_uo_point(self):
        self.uo_points.append((0, 0, 0))
        self._handle_param_change()

    def remove_uo_point(self, index: int):
        """Removes uo flow rate threshold specified by index into uo list.
        """
        removed_data = self.uo_points.pop(index)
        self._handle_param_change()

    # =======================
    # ==== QRA FUNCTIONS ====
    def set_occupant_data(self, data: dict):
        self.occupant_data = data
        self._handle_param_change()

    def set_ignition_data(self, idx: int, data: dict) -> None:
        self.ignition_data[idx] = deepcopy(data)
        self._handle_param_change()

    def get_ignition_thresholds(self):
        result = [elem['max'] for elem in self.ignition_data if elem['max'] is not None]
        return result

    def add_ignition(self, threshold: float):
        thresholds = self.get_ignition_thresholds()
        if threshold in thresholds:
            return
        first = self.ignition_data[0]
        last = self.ignition_data[-1]

        if threshold < first['max']:
            first['min'] = threshold
            self.ignition_data.insert(0, {'min': None, 'max': threshold, 'immed': 0, 'delay': 0})

        elif threshold > last['min']:
            # insert at end of list
            last['max'] = threshold
            self.ignition_data.append({'min': threshold, 'max': None, 'immed': 0, 'delay': 0})

        else:
            # creates new row and updates old one. New row inserted before modified one.
            idx = 1
            new_min = 0
            for i in range(1, len(self.ignition_data) - 1):  # skip first and last
                elem = self.ignition_data[i]
                if elem['min'] < threshold < elem['max']:
                    idx = i
                    new_min = elem['min']
                    elem['min'] = threshold
                    break
            self.ignition_data.insert(idx, {'min': new_min, 'max': threshold, 'immed': 0, 'delay': 0})

        self._handle_param_change()

    def remove_ignition(self, index: int):
        """Removes ignition flow rate threshold specified by index into ignition list. Always refers to max rate of that entry.
        Last row is never removed.
        """
        removed_data = self.ignition_data.pop(index)
        # removed_rate = removed_data['max']
        next_row = self.ignition_data[index]
        if index > 0:
            # not the first row
            prev_row = self.ignition_data[index - 1]
            next_row['min'] = prev_row['max']
        else:
            next_row['min'] = None
        self._handle_param_change()

    # ==============
    # FUEL FUNCTIONS
    def is_unchoked(self):
        choked_flow_ratio = 0
        eps = 1e-5
        for fuel in self.fuels:
            if fuel.value > eps:
                species_data = species_dict[fuel.slug]
                choked_flow_ratio += (fuel.value / 100.) * species_data.choked_flow  # convert from percentage

        amb_p = self.amb_p.value_raw
        rel_p = self._get_rel_pressure_raw()

        return np.abs(choked_flow_ratio) > eps and rel_p < choked_flow_ratio * amb_p

    def handle_conc_change(self, _: NumField):
        """Adjusts concentration and changes fuel_mix param to match.

        Notes
        -----
        Expensive! Called on each field change.
        """
        if not self._sync_conc_and_freqs:
            return

        conc_dict = self._get_conc_dict()
        keys = list(conc_dict.keys())
        # changes still processing
        if len(keys) == 0:
            return

        key = keys[0]

        # TODO: add func to match named blends
        if len(conc_dict) > 1:
            self.fuel_mix.set_from_model(FuelMixType.man)
        elif key == self.conc_h2.label.lower():
            self.fuel_mix.set_from_model(FuelMixType.h2)
        elif key == self.conc_ch4.label.lower():
            self.fuel_mix.set_from_model(FuelMixType.ch4)
        elif key == self.conc_pro.label.lower():
            self.fuel_mix.set_from_model(FuelMixType.c3h8)
        else:
            self.fuel_mix.set_from_model(FuelMixType.man)

        # NOTE: we may not want to automatically reset component counts here if user set custom values?
        self.set_fuel_specific_parameters()

    def _apply_h2_pressure(self):
        """공칭충전압력 선택에 따라 해석압력과 수소온도만 업데이트."""
        if self.fuel_mix.value != FuelMixType.h2:
            return
        if self.h2_pressure.value == H2PressureType.bar700:
            self.rel_p.value = REL_PRES_700BAR_PA / 1e6
            self.rel_t.value = REL_TEMP_700BAR_K
        else:
            self.rel_p.value = REL_PRES_350BAR_PA / 1e6
            self.rel_t.value = REL_TEMP_350BAR_K

    def set_fuel_specific_parameters(self):
        """Resets component counts, leak frequencies, ignition data, probit to match selected fuel and phase.
        Refer to Component_Count_Defaults.pdf (from issue #209).

        """
        if not self._sync_fuel_params:
            return

        recording_state = self._record_changes
        # Do one state save at end, otherwise will fill up with leak freq calculation adjustments
        self._record_changes = False

        species = self.fuel_mix.value
        phase = self.rel_phase.value

        def _set_counts(n_compressors=0, n_vessels=0, n_valves=0, n_instruments=0, n_joints=0, n_hoses=0, n_filters=0,
                        pipe_l=0, n_flanges=0, n_exchangers=0, n_vaporizers=0, n_arms=0, n_extra1=0, n_extra2=0):
            self.pipe_l.value = pipe_l  # assume same unit
            self.n_compressors.value = n_compressors
            self.n_vessels.value = n_vessels
            self.n_valves.value = n_valves
            self.n_instruments.value = n_instruments
            self.n_joints.value = n_joints
            self.n_hoses.value = n_hoses
            self.n_filters.value = n_filters
            self.n_flanges.value = n_flanges
            self.n_exchangers.value = n_exchangers
            self.n_vaporizers.value = n_vaporizers
            self.n_arms.value = n_arms
            self.n_extra1.value = n_extra1
            self.n_extra2.value = n_extra2

        if species == FuelMixType.h2 and phase in [PhaseType.sliq, PhaseType.svap]:
            counts = get_hyram_kr_h2_component_counts(phase)
            _set_counts(n_compressors=counts['compressor'], n_vessels=counts['vessel'],
                        n_valves=counts['valve'], n_instruments=counts['instrument'],
                        n_joints=counts['joint'], n_hoses=counts['hose'],
                        n_filters=counts['filter'], pipe_l=counts['pipe'],
                        n_flanges=0, n_exchangers=0, n_vaporizers=0, n_arms=0,
                        n_extra1=0, n_extra2=0)

        elif species == FuelMixType.ch4:
            if phase == PhaseType.fluid:
                _set_counts(n_compressors=1, n_vessels=2, n_valves=7, n_instruments=5, n_joints=43, n_hoses=1, n_filters=3,
                            pipe_l=30, n_flanges=0, n_exchangers=1, n_vaporizers=0, n_arms=0, n_extra1=0, n_extra2=0)
            else:
                _set_counts(n_compressors=0, n_vessels=1, n_valves=44, n_instruments=0, n_joints=0, n_hoses=1, n_filters=0,
                            pipe_l=30, n_flanges=8, n_exchangers=1, n_vaporizers=0, n_arms=0, n_extra1=0, n_extra2=0)

        elif species == FuelMixType.c3h8:
            _set_counts(n_compressors=1, n_vessels=1, n_valves=44, n_instruments=0, n_joints=0, n_hoses=1, n_filters=2,
                        pipe_l=30, n_flanges=8, n_exchangers=0, n_vaporizers=0, n_arms=0, n_extra1=0, n_extra2=0)

        else:
            counts = get_hyram_kr_h2_component_counts()
            _set_counts(n_compressors=counts['compressor'], n_vessels=counts['vessel'],
                        n_valves=counts['valve'], n_instruments=counts['instrument'],
                        n_joints=counts['joint'], n_hoses=counts['hose'],
                        n_filters=counts['filter'], pipe_l=counts['pipe'],
                        n_flanges=0, n_exchangers=0, n_vaporizers=0, n_arms=0, n_extra1=0, n_extra2=0)

        # update thermal harm probit
        if species == FuelMixType.h2:
            self.thermal_probit.value = ThermalProbitModel.eis
        else:
            self.thermal_probit.value = ThermalProbitModel.tsa


        if species in [FuelMixType.ch4, FuelMixType.c3h8]:
            self.ignition_data = [{'min': None, 'max': 1, 'immed': 0.007, 'delay': 0.003,},
                                  {'min': 1, 'max': 50, 'immed': 0.047, 'delay': 0.023,},
                                  {'min': 50, 'max': None, 'immed': 0.20, 'delay': 0.10,}]

        else:
            self.ignition_data = [{'min': None, 'max': 0.125, 'immed': 0.008, 'delay': 0.004,},
                                  {'min': 0.125, 'max': 6.25, 'immed': 0.053, 'delay': 0.027,},
                                  {'min': 6.25, 'max': None, 'immed': 0.23, 'delay': 0.12,}]


        # NOTE: how to handle blends?
        if species in [FuelMixType.h2, FuelMixType.ch4, FuelMixType.c3h8]:
            leak_data = get_leak_frequency_set_for_species(species, phase)
            for data_list, field_list in zip(leak_data.values(), self.component_leak_sets):
                for leak_data, field in zip(data_list, field_list):
                    field.mu = leak_data[0]
                    field.sigma = leak_data[1]

        self._record_changes = recording_state
        self._handle_param_change()

    def get_fuel_param(self, label):
        for fuel in self.fuels:
            if fuel.label == label:
                return fuel

    def _clear_concs(self):
        for fuel in self.fuels:
            if fuel.value > 0:
                fuel.set_from_model(0)

    def allocate_remaining_conc(self, fuel_label):
        """Allocates remaining amount to specified fuel parameter, if total is below 100%. """
        conc_sum = self._get_species_conc_sum()
        rem = (100 - conc_sum) / 100.  # convert to raw [0,1]
        if rem > 0:
            fuel_param = self.get_fuel_param(fuel_label)
            rem += fuel_param.value_raw
            fuel_param.set_from_model(rem)
            fuel_param.changed.notify(fuel_param)

    def set_fuel_mix(self, mix: str):
        """Sets species concentrations according to user-selected mix option. Note that blend (manual) just clears all. """
        self._clear_concs()

        if mix == FuelMixType.h2:
            self.conc_h2.set_from_model(1)
        elif mix == FuelMixType.ch4:
            self.conc_ch4.set_from_model(1)
        elif mix == FuelMixType.c3h8:
            self.conc_pro.set_from_model(1)

        elif mix == FuelMixType.nist1:
            self.conc_ch4.set_from_model(0.96521)
            self.conc_pro.set_from_model(0.0046)
            self.conc_n2.set_from_model(0.0026)
            self.conc_co2.set_from_model(0.00596)
            self.conc_eth.set_from_model(0.01819)
            self.conc_nbu.set_from_model(0.00101)
            self.conc_isb.set_from_model(0.00098)
            self.conc_npe.set_from_model(0.00032)
            self.conc_isp.set_from_model(0.00047)
            self.conc_nhx.set_from_model(0.00066)

        elif mix == FuelMixType.nist2:
            self.conc_ch4.set_from_model(0.90673)
            self.conc_pro.set_from_model(0.00828)
            self.conc_n2.set_from_model(0.03128)
            self.conc_co2.set_from_model(0.00468)
            self.conc_eth.set_from_model(0.04528)
            self.conc_nbu.set_from_model(0.00156)
            self.conc_isb.set_from_model(0.00104)
            self.conc_npe.set_from_model(0.00044)
            self.conc_isp.set_from_model(0.00032)
            self.conc_nhx.set_from_model(0.00039)

        elif mix == FuelMixType.rg2:
            self.conc_ch4.set_from_model(0.85905)
            self.conc_pro.set_from_model(0.02302)
            self.conc_n2.set_from_model(0.01007)
            self.conc_co2.set_from_model(0.01495)
            self.conc_eth.set_from_model(0.08492)
            self.conc_nbu.set_from_model(0.00351)
            self.conc_isb.set_from_model(0.00349)
            self.conc_npe.set_from_model(0.00048)
            self.conc_isp.set_from_model(0.00051)

        elif mix == FuelMixType.gu1:
            self.conc_ch4.set_from_model(0.81441)
            self.conc_pro.set_from_model(0.00605)
            self.conc_n2.set_from_model(0.13465)
            self.conc_co2.set_from_model(0.00985)
            self.conc_eth.set_from_model(0.033)
            self.conc_nbu.set_from_model(0.00104)
            self.conc_isb.set_from_model(0.001)

        elif mix == FuelMixType.gu2:
            self.conc_ch4.set_from_model(0.81212)
            self.conc_pro.set_from_model(0.00895)
            self.conc_n2.set_from_model(0.05702)
            self.conc_co2.set_from_model(0.07585)
            self.conc_eth.set_from_model(0.04303)
            self.conc_nbu.set_from_model(0.00152)
            self.conc_isb.set_from_model(0.00151)

        self.set_fuel_specific_parameters()
        self.fuel_mix.changed.notify(self.conc_h2)

    # ================
    # Instant analyses
    def compute_tpd(self):
        species = self.fuel_mix.value
        phase = self.rel_phase.value
        temp = None if self.etk_t.is_null else self.etk_t.value_raw
        pres = None if self.etk_p.is_null else self.etk_p.value_raw
        dens = None if self.etk_d.is_null else self.etk_d.value_raw

        try:
            v1, v2 = phys.compute_thermo_param(species, phase, temp, pres, dens)
        except ValueError as err:
            results = dict(status=-1, error=err, message='Error during analysis - verify inputs are within acceptable range')
            return results
        except Exception as err:
            results = dict(status=-1, error=err, message="Error during analysis - check log for details")
            return results

        if self.is_saturated:
            if pres is None:
                self.etk_p.set_from_model(v1)
            else:
                self.etk_d.set_from_model(v1)
            self.etk_t.set_from_model(v2)

        else:
            if temp is None:
                self.etk_t.set_from_model(v1)
            elif pres is None:
                self.etk_p.set_from_model(v1)
            else:
                self.etk_d.set_from_model(v1)
        return {'status': 1}

    def compute_tank_mass(self):
        species = self.fuel_mix.value
        phase = self.rel_phase.value
        temp = None if self.etk_t.is_null else self.etk_t.value_raw
        pres = None if self.etk_p.is_null else self.etk_p.value_raw
        vol = None if self.etk_v.is_null else self.etk_v.value_raw
        mass = None if self.etk_m.is_null else self.etk_m.value_raw

        try:
            v1, v2 = phys.compute_tank_mass_param(species, phase=phase, temp=temp, pres=pres, vol=vol, mass=mass)
        except ValueError as err:
            results = dict(status=-1, error=err, message='Error during analysis - verify inputs are within acceptable range')
            return results
        except Exception as err:
            results = dict(status=-1, error=err, message="Error during analysis - check log for details")
            return results

        if self.is_saturated:
            if pres is None:
                self.etk_p.set_from_model(v1)
            elif vol is None:
                self.etk_v.set_from_model(v1)
            else:
                self.etk_m.set_from_model(v1)
            self.etk_t.set_from_model(v2)

        else:
            if temp is None:
                self.etk_t.set_from_model(v1)
            elif pres is None:
                self.etk_p.set_from_model(v1)
            elif vol is None:
                self.etk_v.set_from_model(v1)
            else:
                self.etk_m.set_from_model(v1)
        return {'status': 1}

    def compute_mass_flow_blowdown(self):
        species = self.fuel_mix.value
        phase = self.rel_phase.value
        rel_t = self.etk_t.value_raw
        rel_p = self.etk_p.value_raw
        amb_p = self.etk_p_amb.value_raw
        orif_d = self.etk_orif_d.value_raw
        discharge = self.etk_discharge.value_raw
        is_blowdown = self.etk_is_blowdown.value
        vol = self.etk_v.value_raw if is_blowdown else None
        output_dir = self.session_dir.value

        if phase == 'fluid':
            phase = None
        else:
            rel_t = None

        rel_fluid = phys.create_fluid(species, rel_t, rel_p, density=None, phase=phase)

        try:
            results = phys.compute_mass_flow(rel_fluid,
                                             orif_diam=orif_d,
                                             amb_pres=amb_p,
                                             is_steady=not is_blowdown,
                                             tank_vol=vol,
                                             dis_coeff=discharge,
                                             output_dir=output_dir,
                                             create_plot=is_blowdown)
            results['status'] = 1
        except Exception as err:
            results = dict(status=-1, error=err, message="Error during analysis - check log for details")
            return results

        if not is_blowdown:
            flow = results['rates'][0]
            self.etk_flow.value = flow
        else:
            t_empty = results['time_to_empty']
            self.etk_blowdown_plot = results['plot']
            self.etk_t_empty.value = t_empty

        return results

    def get_prepped_param_dict(self):
        """Returns dict of parameters prepared for analysis submission. """
        dct = super().get_prepped_param_dict()
        dct |= {
            'jet_flame_points': deepcopy(self.jet_flame_points),
            'uo_points': deepcopy(self.uo_points),
            'occupant_data': deepcopy(self.occupant_data),
            'ignition_data': deepcopy(self.ignition_data),
            'species_dict': self._get_prepped_conc_dict_for_backend(),
        }
        # Account for whether gauge or absolute input
        dct['rel_p'] = self._get_rel_pressure_raw()

        return dct

    def to_dict(self) -> dict:
        """Returns representation of this state as dict of parameter dicts. """
        result = super().to_dict()
        result |= {
            'jet_flame_points': deepcopy(self.jet_flame_points),
            'uo_points': deepcopy(self.uo_points),
            'occupant_data': deepcopy(self.occupant_data),
            'ignition_data': deepcopy(self.ignition_data),
        }
        return result

    def _from_dict(self, data: dict):
        """Overwrites state analysis parameter data from dict containing all parameters.

        Parameters
        ----------
        data : dict
            Analysis parameter data with keys matching internal snake_case naming.

        """
        # Verify all parameters present. Must account for new/revised params.
        # Files produced before the Korean station/wall extension do not have
        # these fields.  Supply only those known extension defaults; missing
        # legacy/core fields must still fail in ModelBase so truncated files
        # are never silently accepted.
        data = deepcopy(data)
        defaults = self.to_dict()
        # A short-lived HyRAM-KR build derived this key from the translated
        # label.  Accept that spelling, but normalize it immediately so the
        # next save uses the stable upstream key.
        translated_abs_pressure_key = '절대_압력_여부'
        if ('fluid_pressure_is_absolute' not in data
                and translated_abs_pressure_key in data):
            data['fluid_pressure_is_absolute'] = data.pop(translated_abs_pressure_key)
        if 'fluid_pressure_is_absolute' in data:
            data['fluid_pressure_is_absolute']['slug'] = 'fluid_pressure_is_absolute'

        extension_keys = {
            'station_storage_x', 'station_dispenser_x', 'station_vehicle_x',
            'leak_source',
            'wall_x', 'wall_width', 'wall_length', 'wall_height',
            'wall_thickness', 'wall_concrete_fc', 'wall_damping_percent',
            'wall_concrete_ft', 'wall_concrete_fr', 'wall_concrete_fv',
            'wall_mix_cement', 'wall_mix_water', 'wall_mix_sand',
            'wall_mix_gravel', 'wall_rebar_ratio', 'wall_rebar_fy',
            'wall_analysis_enabled', 'wall_distance_sweep',
            'wall_m2_time_step',
        }
        if 'h2_pressure' not in data:
            pressure = data.get('rel_p', {}).get('value')
            pressure_choice = H2PressureType.bar700
            if pressure is not None:
                pressure_choice = min(
                    ((REL_PRES_350BAR_PA, H2PressureType.bar350),
                     (REL_PRES_700BAR_PA, H2PressureType.bar700)),
                    key=lambda item: abs(float(pressure) - item[0]),
                )[1]
            data['h2_pressure'] = deepcopy(defaults['h2_pressure'])
            data['h2_pressure']['value'] = pressure_choice
        for key in extension_keys:
            if key not in data:
                data[key] = deepcopy(defaults[key])
        # Old projects use the reference Duvall shape and conserve the BST peak.
        data.setdefault('wall_m2_shape_ratio',
                        defaults['wall_m2_shape_ratio'] | {'value': DEFAULT_SHAPE_RATIO_R})
        data.setdefault('wall_duvall_fixed_amplitude',
                        defaults['wall_duvall_fixed_amplitude'] | {'value': False})

        old_sync_conc_val = self._sync_conc_and_freqs
        self._sync_conc_and_freqs = False

        old_sync_fuel_val = self._sync_fuel_params
        self._sync_fuel_params = False

        if 'analysis_name' not in data:
            data['analysis_name'] = self.analysis_name.to_dict()

        self.jet_flame_points = deepcopy(data['jet_flame_points'])
        self.uo_points = deepcopy(data['uo_points'])
        self.occupant_data = deepcopy(data['occupant_data'])
        self.ignition_data = deepcopy(data['ignition_data'])

        super()._from_dict(data)
        self._restore_wall_inputs(data)

        # do the update manually
        self._sync_conc_and_freqs = old_sync_conc_val
        self.handle_conc_change(self.override_d01)

        # Restore this AFTER the conc_change call, otherwise it will overwrite any custom component counts
        self._sync_fuel_params = old_sync_fuel_val

    def _get_conc_dict(self) -> dict:
        """Dict of fluid full names with concentrations summing to 100."""
        eps = 0.00001
        result = {}  # only include species with >0 concentration

        for fuel in self.fuels:
            if fuel.value > eps:
                result[fuel.label.lower()] = fuel.value

        return result

    def _get_prepped_conc_dict_for_backend(self) -> dict:
        """Dict of fluid slug names with concentrations summing to 1."""
        eps = 0.00001
        result = {}  # only include species with >0 concentration

        for fuel in self.fuels:
            if fuel.value > eps:
                result[fuel.slug.lower()] = fuel.value_raw  # as decimal
        return result

    def _get_species_conc_sum(self) -> float:
        eps = 0.00001
        sum = 0
        for fuel in self.fuels:
            if fuel.value > eps:
                sum += fuel.value
        return round(sum, 3)

    def _handle_param_change(self):
        self._refresh_intermediate_params()
        super()._handle_param_change()

    def load_demo_file_data(self, label=''):
        """Loads sample data from specified demo file. """
        if label == '':
            demo_file = self._demo_dir.joinpath('h2_defaults.hrm')
        elif label == 'demo1':
            demo_file = self._demo_dir.joinpath('demo1.hrm')
        else:
            demo_file = self._demo_dir.joinpath('demo2.hrm')
        self.load_data_from_file(demo_file)

    @property
    def is_saturated(self):
        return self.rel_phase.value != 'fluid'
