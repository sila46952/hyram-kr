"""High-level RC-wall configuration with explicit unresolved-input states.

Only geometry, published equations, and documented numerical policies are
automated.  Physically non-unique quantities remain visible requirements.
"""

from dataclasses import asdict, dataclass, field
import math

from .m4 import (
    ConcreteParameters, MaterialModel, SteelParameters,
    StrainRateIndependentDIFProvider,
)
from .m5 import (
    M5SolverConfig, ReinforcementLayer, build_rectangular_rc_section,
)
from .m6 import CallableMassDistribution
from .sources import source_records


AUTOCONFIG_VERSION = "rc-wall-autoconfig-1.0"
D13_NOMINAL_AREA_M2 = 126.7e-6
D13_NOMINAL_DIAMETER_M = 0.013


class AutoConfigError(ValueError):
    pass


def _positive(value, name):
    if isinstance(value, bool):
        raise AutoConfigError(f"{name} must be finite and positive")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise AutoConfigError(f"{name} must be finite and positive") from exc
    if not math.isfinite(result) or result <= 0.0:
        raise AutoConfigError(f"{name} must be finite and positive")
    return result


def _positive_integer(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise AutoConfigError(f"{name} must be a positive integer")
    return value


@dataclass(frozen=True)
class WallDesignInput:
    support: str = "FIXED_FREE_CANTILEVER"
    height_m: float = 2.0
    thickness_m: float = 0.20
    analysis_width_m: float = 1.0
    width_mode: str = "UNIT_STRIP"
    concrete_fck_pa: float = 30.0e6
    clear_cover_m: float = 0.040
    steel_grade: str = "SD400"
    steel_fy_pa: float = 400.0e6
    bar_designation: str = "D13"
    bar_spacing_m: float = 0.300
    reinforcement_arrangement: str = "BOTH_FACES"


@dataclass(frozen=True)
class SupplementalPhysicalInput:
    """Non-unique physical/model choices that cannot be inferred safely."""

    localization_length_m: float | None = None
    steel_fu_pa: float | None = None
    steel_epsilon_fr: float | None = None
    steel_epsilon_u_reference: float | None = None
    steel_hardening_modulus_pa: float | None = None
    concrete_density_kg_m3: float | None = None
    damping_ratio: float | None = None
    rate_mode: str | None = None
    concrete_ultimate_strain: float | None = None
    concrete_ultimate_strain_source_id: str | None = None
    expected_steel_yield_strength_pa: float | None = None
    expected_concrete_strength_pa: float | None = None
    expected_strength_source_id: str | None = None
    pdc_reinforcement_category: str | None = None
    shear_reinforcement_ratio: float | None = None
    critical_DT_section_m: float | None = None
    critical_DS_section_m: float | None = None
    net_tension_state: bool | None = None


@dataclass(frozen=True)
class AutoConfigResult:
    status: str
    values: dict = field(default_factory=dict)
    required_inputs: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = AUTOCONFIG_VERSION
    source_records: tuple = field(default_factory=tuple)

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class ZeroFiberStrainRateProvider:
    """Explicit strain-rate-independent section-analysis provider."""

    model_version: str = "zero-fiber-strain-rate-1.0"
    rate_dependent: bool = False

    def strain_rate_s_inv(self, **kwargs):
        del kwargs
        return 0.0


def _validate_design(design):
    if not isinstance(design, WallDesignInput):
        raise AutoConfigError("design must be WallDesignInput")
    if design.support != "FIXED_FREE_CANTILEVER":
        raise AutoConfigError("only FIXED_FREE_CANTILEVER is supported")
    if design.width_mode not in ("UNIT_STRIP", "FULL_WIDTH"):
        raise AutoConfigError("width_mode must be UNIT_STRIP or FULL_WIDTH")
    H = _positive(design.height_m, "height_m")
    t = _positive(design.thickness_m, "thickness_m")
    B = _positive(design.analysis_width_m, "analysis_width_m")
    if design.width_mode == "UNIT_STRIP" and not math.isclose(B, 1.0):
        raise AutoConfigError("UNIT_STRIP requires analysis_width_m=1.0")
    fck = _positive(design.concrete_fck_pa, "concrete_fck_pa")
    cover = _positive(design.clear_cover_m, "clear_cover_m")
    fy = _positive(design.steel_fy_pa, "steel_fy_pa")
    spacing = _positive(design.bar_spacing_m, "bar_spacing_m")
    if design.steel_grade != "SD400":
        raise AutoConfigError("current verified base configuration is SD400")
    if design.bar_designation != "D13":
        raise AutoConfigError("current verified nominal bar table supports D13")
    if design.reinforcement_arrangement != "BOTH_FACES":
        raise AutoConfigError("current wall model requires BOTH_FACES")
    if cover + D13_NOMINAL_DIAMETER_M / 2.0 >= t / 2.0:
        raise AutoConfigError("cover and bar diameter do not fit the section")
    return H, t, B, fck, cover, fy, spacing


def derive_wall_configuration(design=WallDesignInput(),
                              supplemental=SupplementalPhysicalInput(),
                              *, concrete_fiber_count=40,
                              curvature_intervals=200, concrete_profile='LEGACY'):
    """Derive everything uniquely supported and report every remaining gap."""
    try:
        H, t, B, fck, cover, fy, spacing = _validate_design(design)
        fiber_count = _positive_integer(
            concrete_fiber_count, "concrete_fiber_count")
        interval_count = _positive_integer(
            curvature_intervals, "curvature_intervals")
        fck_mpa = fck / 1e6
        # PRIMARY_LITERATURE: Mander et al. (1988), Eq. (7).
        E_c = 5000.0 * math.sqrt(fck_mpa) * 1e6
        f_cc = fck  # unconfined base: confined peak equals unconfined peak
        epsilon_cc = 0.002
        E_sec = f_cc / epsilon_cc
        # STANDARD: fib Model Code 2010, Eq. (5.1-1), (5.1-3a), (5.1-9).
        f_cm_mpa = fck_mpa + 8.0
        f_t = 0.30 * fck_mpa ** (2.0 / 3.0) * 1e6
        G_f = 73.0 * f_cm_mpa ** 0.18  # N/m
        concrete_metadata = None
        law = 'MANDER'
        if concrete_profile == 'MC2010':
            from .concrete_mc2010 import properties
            concrete_metadata = properties(fck_mpa)
            E_c, f_cc, epsilon_cc = (concrete_metadata.Eci_pa,
                concrete_metadata.fcm_pa, concrete_metadata.epsilon_peak)
            E_sec = f_cc/epsilon_cc
            f_t, G_f = concrete_metadata.fctm_pa, concrete_metadata.Gf_N_per_m
            law = 'SARGIN'
        elif concrete_profile != 'LEGACY':
            raise AutoConfigError('unsupported concrete profile')
        concrete = ConcreteParameters(
            E_c_pa=E_c, f_cc_pa=f_cc, epsilon_cc=epsilon_cc,
            E_sec_pa=E_sec, f_t_pa=f_t, G_f_N_per_m=G_f,
            compression_law=law, source_keys=(
                'FIB_SARGIN' if law == 'SARGIN' else 'MANDER_COMPRESSION',
                'FIB_FCTM', 'FIB_GF'))

        E_s = 200.0e9
        epsilon_y = fy / E_s
        bars_per_width = B / spacing
        steel_area_each_face = D13_NOMINAL_AREA_M2 * bars_per_width
        layer_offset = t / 2.0 - cover - D13_NOMINAL_DIAMETER_M / 2.0
        effective_depth = t - cover - D13_NOMINAL_DIAMETER_M / 2.0
        values = {
            "design": design,
            "E_c_pa": E_c,
            "f_cm_pa": f_cm_mpa * 1e6,
            "f_t_pa": f_t,
            "G_f_N_per_m": G_f,
            "f_cc_pa": f_cc,
            "epsilon_cc": epsilon_cc,
            "E_sec_pa": E_sec,
            "E_s_pa": E_s,
            "steel_yield_strain": epsilon_y,
            "nominal_bar_area_m2": D13_NOMINAL_AREA_M2,
            "steel_area_each_face_m2": steel_area_each_face,
            "steel_layer_coordinates_m": (-layer_offset, layer_offset),
            "effective_depth_m": effective_depth,
            "concrete_parameters": concrete,
        }
        required = []
        if concrete_metadata is not None:
            values['concrete_model'] = concrete_metadata.to_dict()

        if (supplemental.concrete_ultimate_strain is None
                or not supplemental.concrete_ultimate_strain_source_id):
            required.append("CONCRETE_ULTIMATE_STRAIN_SOURCE_REQUIRED")
            epsilon_cu = None
        else:
            epsilon_cu = _positive(
                supplemental.concrete_ultimate_strain,
                "concrete_ultimate_strain")
            values.update(
                concrete_ultimate_strain=epsilon_cu,
                concrete_ultimate_strain_source_id=(
                    supplemental.concrete_ultimate_strain_source_id))

        if supplemental.rate_mode is None:
            required.append("RATE_MODEL_REQUIRED")
        elif supplemental.rate_mode == "STRAIN_RATE_INDEPENDENT":
            dif_provider = StrainRateIndependentDIFProvider()
            rate_provider = ZeroFiberStrainRateProvider()
            values.update(
                dif_provider=dif_provider, strain_rate_provider=rate_provider,
                material_model=MaterialModel(dif_provider))
        else:
            required.append("RATE_COUPLING_NOT_AVAILABLE")

        fu = supplemental.steel_fu_pa
        epsilon_fr = supplemental.steel_epsilon_fr
        if fu is None:
            required.append("STEEL_POST_YIELD_PROPERTIES_REQUIRED")
        else:
            fu = _positive(fu, "steel_fu_pa")
            if fu < fy:
                raise AutoConfigError(
                    "steel fu must be greater than or equal to fy")
            if epsilon_fr is None:
                required.append(
                    "STEEL_RUPTURE_STRAIN_REQUIRED_FOR_RUPTURE_ASSESSMENT")
            else:
                epsilon_fr = _positive(epsilon_fr, "steel_epsilon_fr")
                if epsilon_fr <= epsilon_y:
                    raise AutoConfigError(
                        "steel epsilon_fr must exceed epsilon_y")
            E_h = supplemental.steel_hardening_modulus_pa
            if E_h is None:
                epsilon_u_ref = supplemental.steel_epsilon_u_reference
                if epsilon_u_ref is None:
                    required.append("STEEL_HARDENING_MAPPING_REQUIRED")
                else:
                    epsilon_u_ref = _positive(
                        epsilon_u_ref, "steel_epsilon_u_reference")
                    if epsilon_u_ref <= epsilon_y:
                        raise AutoConfigError(
                            "steel_epsilon_u_reference must exceed epsilon_y")
                    E_h = (fu - fy) / (epsilon_u_ref - epsilon_y)
            else:
                E_h = _positive(E_h, "steel_hardening_modulus_pa")
            if E_h is not None:
                steel = SteelParameters(
                    E_s_pa=E_s, f_y_pa=fy, f_u_pa=fu, E_h_pa=E_h,
                    epsilon_su=epsilon_fr)
                values.update(steel_parameters=steel,
                              steel_hardening_modulus_pa=E_h)

        l_reg = supplemental.localization_length_m
        if l_reg is None:
            required.append("LOCALIZATION_LENGTH_REQUIRED")
        else:
            l_reg = _positive(l_reg, "localization_length_m")
            values["localization_length_m"] = l_reg

        if ("steel_parameters" in values and l_reg is not None
                and "material_model" in values and epsilon_cu is not None):
            steel = values["steel_parameters"]
            layers = (
                ReinforcementLayer("BACK_FACE", -layer_offset,
                                   steel_area_each_face, steel),
                ReinforcementLayer("FRONT_FACE", layer_offset,
                                   steel_area_each_face, steel),
            )
            section = build_rectangular_rc_section(
                thickness_m=t, analysis_width_m=B,
                concrete_fiber_count=fiber_count,
                concrete_parameters=concrete, reinforcement_layers=layers,
                concrete_characteristic_lengths_m=(l_reg,) * fiber_count,
                width_mode=design.width_mode)
            kappa_max = 2.0 * epsilon_cu / t
            axial_scale = fck * B * t
            m5_config = M5SolverConfig(
                positive_curvature_max_1_per_m=kappa_max,
                negative_curvature_max_abs_1_per_m=kappa_max,
                curvature_step_1_per_m=kappa_max / interval_count,
                epsilon_0_lower=None, epsilon_0_upper=None,
                axial_force_tolerance_N=max(1e-3, axial_scale * 1e-8),
                max_root_iterations=60,
                config_version="M5-auto-numerical-1.0",
                concrete_ultimate_strain=epsilon_cu)
            values.update(section=section, m5_config=m5_config)

        density = supplemental.concrete_density_kg_m3
        if density is None:
            required.append("CONCRETE_DENSITY_REQUIRED")
        else:
            density = _positive(density, "concrete_density_kg_m3")
            mass_per_height = density * t * B
            values["mass_distribution"] = CallableMassDistribution(
                function=lambda z, value=mass_per_height: value,
                analysis_width_m=B, width_mode=design.width_mode,
                model_version="uniform-wall-mass-from-config-1.0")
            values["concrete_density_kg_m3"] = density

        if supplemental.damping_ratio is None:
            required.append("DAMPING_RATIO_REQUIRED")
        else:
            zeta = float(supplemental.damping_ratio)
            if not math.isfinite(zeta) or zeta < 0.0:
                raise AutoConfigError("damping_ratio must be finite and nonnegative")
            values["damping_ratio"] = zeta

        for code, value in (
                ("EXPECTED_STRENGTH_REQUIRED",
                 supplemental.expected_steel_yield_strength_pa),
                ("EXPECTED_STRENGTH_REQUIRED",
                 supplemental.expected_concrete_strength_pa),
                ("PDC_REINFORCEMENT_CATEGORY_REQUIRED",
                 supplemental.pdc_reinforcement_category),
                ("SHEAR_REINFORCEMENT_RATIO_REQUIRED",
                 supplemental.shear_reinforcement_ratio),
                ("SHEAR_CRITICAL_SECTION_REQUIRED",
                 supplemental.critical_DT_section_m),
                ("SHEAR_CRITICAL_SECTION_REQUIRED",
                 supplemental.critical_DS_section_m),
                ("NET_TENSION_STATE_REQUIRED",
                 supplemental.net_tension_state)):
            if value is None and code not in required:
                required.append(code)
        if not supplemental.expected_strength_source_id:
            if "EXPECTED_STRENGTH_REQUIRED" not in required:
                required.append("EXPECTED_STRENGTH_REQUIRED")

        values["supplemental"] = supplemental
        return AutoConfigResult(
            status="OK" if not required else "PARTIAL", values=values,
            required_inputs=tuple(required),
            source_records=source_records(
                *(('FIB_SARGIN',) if law == 'SARGIN' else ('MANDER_COMPRESSION', 'MANDER_EC')),
                "FIB_FCM", "FIB_FCTM",
                "FIB_GF", "M5_FIBER_CONVERGENCE",
                "M5_CURVATURE_CONVERGENCE"))
    except AutoConfigError as exc:
        return AutoConfigResult(
            status="FAIL", error_code="INVALID_INPUT", warnings=(str(exc),))
