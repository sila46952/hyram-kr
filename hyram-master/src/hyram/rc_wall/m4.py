"""M4 nonlinear RC material laws in SI units.

The module deliberately contains no built-in DIF coefficients.  A project-
validated DIF provider must be supplied and receives the actual material
strain rate for every evaluation.
"""

from dataclasses import asdict, dataclass, field
import math
from typing import Protocol, runtime_checkable

from .sources import source_records


M4_MODEL_VERSION = "M4 RC nonlinear material 2.1"
TENSION_POSITIVE_SIGN_CONVENTION = "TENSION_POSITIVE"


class _ConfigRequired(Exception):
    def __init__(self, message, code="CONFIG_REQUIRED"):
        super().__init__(message)
        self.code = code


@runtime_checkable
class DIFProvider(Protocol):
    """Contract for externally configured, validated rate-effect functions."""

    model_version: str

    def concrete_compression_dif(self, strain_rate_s_inv: float) -> float: ...
    def concrete_tension_dif(self, strain_rate_s_inv: float) -> float: ...
    def steel_yield_dif(self, strain_rate_s_inv: float) -> float: ...
    def steel_ultimate_dif(self, strain_rate_s_inv: float) -> float: ...


@dataclass(frozen=True)
class StrainRateIndependentDIFProvider:
    """Explicit quasi-static mode; it never masquerades as a rate model."""

    model_version: str = "strain-rate-independent-1.0"
    rate_dependent: bool = False

    def concrete_compression_dif(self, strain_rate_s_inv):
        _finite(strain_rate_s_inv, "strain_rate_s_inv")
        return 1.0

    def concrete_tension_dif(self, strain_rate_s_inv):
        _finite(strain_rate_s_inv, "strain_rate_s_inv")
        return 1.0

    def steel_yield_dif(self, strain_rate_s_inv):
        _finite(strain_rate_s_inv, "strain_rate_s_inv")
        return 1.0

    def steel_ultimate_dif(self, strain_rate_s_inv):
        _finite(strain_rate_s_inv, "strain_rate_s_inv")
        return 1.0


@dataclass(frozen=True)
class MalvarSteelDIFProvider:
    """Malvar (1998) steel DIF with externally supplied concrete DIF laws.

    Concrete rate laws are not silently inferred because the candidate fixed
    exponents in the project brief are not a material-independent relation.
    """

    steel_yield_strength_pa: float
    concrete_compression_provider: object | None = None
    concrete_tension_provider: object | None = None
    model_version: str = "Malvar-1998-steel-DIF-1.0"
    rate_dependent: bool = True

    def _alpha_y(self):
        fy_mpa = _positive(
            self.steel_yield_strength_pa, "steel_yield_strength_pa") / 1e6
        return 0.074 - 0.040 * fy_mpa / 414.0

    def _alpha_u(self):
        fy_mpa = _positive(
            self.steel_yield_strength_pa, "steel_yield_strength_pa") / 1e6
        return 0.019 - 0.009 * fy_mpa / 414.0

    @staticmethod
    def _effective_rate(strain_rate_s_inv):
        # The published relation is normalized at the quasi-static reference
        # rate 1e-4 /s.  Slower rates remain quasi-static (DIF=1), rather than
        # producing an unphysical reduction factor below unity.
        return max(abs(_finite(strain_rate_s_inv, "strain_rate_s_inv")), 1e-4)

    def steel_yield_dif(self, strain_rate_s_inv):
        return (self._effective_rate(strain_rate_s_inv) / 1e-4) ** self._alpha_y()

    def steel_ultimate_dif(self, strain_rate_s_inv):
        return (self._effective_rate(strain_rate_s_inv) / 1e-4) ** self._alpha_u()

    def concrete_compression_dif(self, strain_rate_s_inv):
        method = getattr(
            self.concrete_compression_provider, "concrete_compression_dif", None)
        if not callable(method):
            raise ValueError("verified concrete compression DIF is not configured")
        return method(strain_rate_s_inv)

    def concrete_tension_dif(self, strain_rate_s_inv):
        method = getattr(
            self.concrete_tension_provider, "concrete_tension_dif", None)
        if not callable(method):
            raise ValueError("verified concrete tension DIF is not configured")
        return method(strain_rate_s_inv)


@dataclass(frozen=True)
class ConcreteParameters:
    """Explicit concrete inputs; M4 derives none of these values."""

    E_c_pa: float
    f_cc_pa: float
    epsilon_cc: float
    E_sec_pa: float
    f_t_pa: float
    G_f_N_per_m: float
    source_keys: tuple[str, ...] = (
        "MANDER_COMPRESSION", "FIB_FCTM", "FIB_GF")
    compression_law: str = 'MANDER'


@dataclass(frozen=True)
class SteelParameters:
    E_s_pa: float
    f_y_pa: float
    f_u_pa: float
    E_h_pa: float
    # A tensile fracture strain is not required to evaluate the stress
    # envelope.  ``None`` means that rupture is not evaluable; it must never
    # be replaced by a numerical sentinel or inferred from peak-strength data.
    epsilon_su: float | None = None
    source_keys: tuple[str, ...] = ("MALVAR_STEEL_DIF",)


@dataclass(frozen=True)
class MaterialResponse:
    status: str
    stress_pa: float | None = None
    strain: float | None = None
    strain_rate_s_inv: float | None = None
    material_type: str | None = None
    tangent_modulus_pa: float | None = None
    opening_tangent_pa_per_m: float | None = None
    dif_values: dict[str, float] = field(default_factory=dict)
    dynamic_strength_pa: float | None = None
    dynamic_yield_strength_pa: float | None = None
    dynamic_ultimate_strength_pa: float | None = None
    cracking_strain: float | None = None
    crack_opening_m: float | None = None
    critical_crack_opening_m: float | None = None
    cracked: bool = False
    softening: bool = False
    ruptured: bool = False
    sign_convention: str = TENSION_POSITIVE_SIGN_CONVENTION
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = M4_MODEL_VERSION
    dif_model_version: str | None = None
    source_records: tuple = field(default_factory=tuple)
    # Appended to preserve the positional signature of the public dataclass.
    rupture_evaluable: bool = False

    def to_dict(self):
        return asdict(self)


def _finite(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be finite")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be finite") from exc
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def _positive(value, name):
    number = _finite(value, name)
    if number <= 0.0:
        raise ValueError(f"{name} must be positive")
    return number


def _nonnegative(value, name):
    number = _finite(value, name)
    if number < 0.0:
        raise ValueError(f"{name} must be nonnegative")
    return number


def _dif(provider, method_name, strain_rate_s_inv):
    if provider is None:
        raise _ConfigRequired("validated DIF provider is required",
                              "SOURCE_REQUIRED")
    version = getattr(provider, "model_version", None)
    if not isinstance(version, str) or not version.strip():
        raise _ConfigRequired("DIF provider must declare model_version",
                              "SOURCE_REQUIRED")
    method = getattr(provider, method_name, None)
    if not callable(method):
        raise _ConfigRequired(f"DIF provider does not implement {method_name}",
                              "SOURCE_REQUIRED")
    try:
        value = method(strain_rate_s_inv)
        return _positive(value, method_name), version
    except (TypeError, ValueError, OverflowError) as exc:
        raise _ConfigRequired(f"invalid {method_name} result: {exc}",
                              "SOURCE_REQUIRED") from exc


_VALIDATED_PARAMETER_CACHE = {}


def _remember_parameters(parameters, values, raw_values):
    # Only frozen parameter objects with immutable built-in numeric fields.
    # Cache validation, not stress, strain-rate, DIF, or material response.
    if type(parameters) in (ConcreteParameters, SteelParameters) and all(type(value) in (float, int) for value in raw_values):
        if len(_VALIDATED_PARAMETER_CACHE) >= 128:
            _VALIDATED_PARAMETER_CACHE.pop(next(iter(_VALIDATED_PARAMETER_CACHE)))
        _VALIDATED_PARAMETER_CACHE[id(parameters)] = (parameters, values)
    return values


def _concrete_values(parameters):
    if not isinstance(parameters, ConcreteParameters):
        raise ValueError("concrete material requires ConcreteParameters")
    cached = _VALIDATED_PARAMETER_CACHE.get(id(parameters))
    if cached is not None and cached[0] is parameters:
        return cached[1]
    E_c = _positive(parameters.E_c_pa, "E_c_pa")
    f_cc = _positive(parameters.f_cc_pa, "f_cc_pa")
    epsilon_cc = _positive(parameters.epsilon_cc, "epsilon_cc")
    E_sec = _positive(parameters.E_sec_pa, "E_sec_pa")
    f_t = _positive(parameters.f_t_pa, "f_t_pa")
    G_f = _positive(parameters.G_f_N_per_m, "G_f_N_per_m")
    if E_sec >= E_c:
        raise ValueError("E_sec_pa must be less than E_c_pa")
    if parameters.compression_law not in ('MANDER', 'SARGIN'):
        raise ValueError('unsupported concrete compression law')
    return _remember_parameters(parameters, (E_c, f_cc, epsilon_cc, E_sec, f_t, G_f),
        (parameters.E_c_pa, parameters.f_cc_pa, parameters.epsilon_cc,
         parameters.E_sec_pa, parameters.f_t_pa, parameters.G_f_N_per_m))


def _steel_values(parameters):
    if not isinstance(parameters, SteelParameters):
        raise ValueError("steel material requires SteelParameters")
    cached = _VALIDATED_PARAMETER_CACHE.get(id(parameters))
    if cached is not None and cached[0] is parameters:
        return cached[1]
    E_s = _positive(parameters.E_s_pa, "E_s_pa")
    f_y = _positive(parameters.f_y_pa, "f_y_pa")
    f_u = _positive(parameters.f_u_pa, "f_u_pa")
    E_h = _nonnegative(parameters.E_h_pa, "E_h_pa")
    epsilon_su = (None if parameters.epsilon_su is None else
                  _positive(parameters.epsilon_su, "epsilon_su"))
    if f_u < f_y:
        raise ValueError("f_u_pa must be greater than or equal to f_y_pa")
    return _remember_parameters(parameters, (E_s, f_y, f_u, E_h, epsilon_su),
        (parameters.E_s_pa, parameters.f_y_pa, parameters.f_u_pa,
         parameters.E_h_pa, parameters.epsilon_su))


class MaterialModel:
    """Fiber-level strain/rate-to-stress interface used later by M5."""

    def __init__(self, dif_provider=None):
        self.dif_provider = dif_provider

    @property
    def rate_dependent(self):
        return bool(getattr(self.dif_provider, "rate_dependent", True))

    def evaluate_concrete_tension_opening(self, *, crack_opening_m,
                                          strain_rate_s_inv,
                                          material_parameters):
        """Canonical tensile softening law sigma(w), independent of a mesh.

        Mapping strain to crack opening is intentionally outside this method.
        """
        try:
            w = _nonnegative(crack_opening_m, "crack_opening_m")
            rate = _finite(strain_rate_s_inv, "strain_rate_s_inv")
            E_c, _, _, _, f_t, G_f = _concrete_values(material_parameters)
            del E_c
            tdif, version = _dif(
                self.dif_provider, "concrete_tension_dif", rate)
            f_t_d = tdif * f_t
            w_c = 2.0 * G_f / f_t_d
            if w < w_c:
                stress = f_t_d * (1.0 - w / w_c)
                tangent = -f_t_d / w_c
            else:
                stress = 0.0
                tangent = 0.0
            return MaterialResponse(
                status="OK", stress_pa=stress, strain_rate_s_inv=rate,
                material_type="CONCRETE_TENSION_CRACK_OPENING",
                opening_tangent_pa_per_m=tangent,
                dif_values={"TDIF": tdif},
                dynamic_strength_pa=f_t_d, crack_opening_m=w,
                critical_crack_opening_m=w_c, cracked=True,
                softening=0.0 < w < w_c, dif_model_version=version,
                source_records=source_records(
                    "HILLERBORG_CRACK_OPENING", "FIB_GF",
                    "LINEAR_SOFTENING_WC"))
        except _ConfigRequired as exc:
            return MaterialResponse(
                status="CONFIG_REQUIRED", error_code=exc.code,
                warnings=(str(exc),))
        except (ValueError, ArithmeticError, OverflowError) as exc:
            return MaterialResponse(
                status="INVALID_INPUT", error_code="INVALID_INPUT",
                warnings=(str(exc),))

    def evaluate_fiber(self, *, material_type, strain, strain_rate_s_inv,
                       material_parameters, characteristic_length_m=None):
        """Evaluate one concrete or steel fiber without section operations."""
        response_type = str(material_type).upper()
        try:
            epsilon = _finite(strain, "strain")
            rate = _finite(strain_rate_s_inv, "strain_rate_s_inv")
            if response_type == "CONCRETE":
                return self._concrete(epsilon, rate, material_parameters,
                                      characteristic_length_m)
            if response_type == "STEEL":
                return self._steel(epsilon, rate, material_parameters)
            raise ValueError("material_type must be CONCRETE or STEEL")
        except _ConfigRequired as exc:
            return MaterialResponse(
                status="CONFIG_REQUIRED", strain=_safe_finite(strain),
                strain_rate_s_inv=_safe_finite(strain_rate_s_inv),
                material_type=response_type, error_code=exc.code,
                warnings=(str(exc),))
        except ValueError as exc:
            return MaterialResponse(
                status="INVALID_INPUT", strain=_safe_finite(strain),
                strain_rate_s_inv=_safe_finite(strain_rate_s_inv),
                material_type=response_type, error_code="INVALID_INPUT",
                warnings=(str(exc),))
        except (ArithmeticError, OverflowError) as exc:
            return MaterialResponse(
                status="NUMERICAL_FAILURE", strain=_safe_finite(strain),
                strain_rate_s_inv=_safe_finite(strain_rate_s_inv),
                material_type=response_type,
                error_code="MATERIAL_CALCULATION_FAILED", warnings=(str(exc),))

    def _concrete(self, strain, rate, parameters, characteristic_length_m):
        E_c, f_cc, epsilon_cc, E_sec, f_t, G_f = _concrete_values(parameters)
        if strain >= 0.0:
            l_ch = _positive(characteristic_length_m,
                             "characteristic_length_m") if characteristic_length_m is not None else None
            if l_ch is None:
                raise _ConfigRequired(
                    "characteristic_length_m must be supplied by M5 for concrete tension",
                    "LOCALIZATION_LENGTH_REQUIRED")
            tdif, version = _dif(self.dif_provider, "concrete_tension_dif", rate)
            f_t_d = tdif * f_t
            epsilon_cr = f_t_d / E_c
            w_c = 2.0 * G_f / f_t_d
            if strain <= epsilon_cr:
                stress = E_c * strain
                tangent = E_c
                w = 0.0
                cracked = strain >= epsilon_cr
                softening = False
            else:
                w = l_ch * (strain - epsilon_cr)
                cracked = True
                opening_response = self.evaluate_concrete_tension_opening(
                    crack_opening_m=w, strain_rate_s_inv=rate,
                    material_parameters=parameters)
                if opening_response.status != "OK":
                    if opening_response.status == "CONFIG_REQUIRED":
                        raise _ConfigRequired(
                            "; ".join(opening_response.warnings),
                            opening_response.error_code or "CONFIG_REQUIRED")
                    raise ValueError("crack-opening tension law failed")
                stress = opening_response.stress_pa
                tangent = opening_response.opening_tangent_pa_per_m * l_ch
                softening = opening_response.softening
            return MaterialResponse(
                status="OK", stress_pa=stress, strain=strain,
                strain_rate_s_inv=rate, material_type="CONCRETE_TENSION",
                tangent_modulus_pa=tangent, dif_values={"TDIF": tdif},
                dynamic_strength_pa=f_t_d, cracking_strain=epsilon_cr,
                crack_opening_m=w, critical_crack_opening_m=w_c,
                cracked=cracked, softening=softening,
                dif_model_version=version,
                source_records=source_records(
                    "HILLERBORG_CRACK_OPENING", "CRACK_BAND_REGULARIZATION",
                    "FIB_GF", "LINEAR_SOFTENING_WC"))

        cdif, version = _dif(self.dif_provider, "concrete_compression_dif", rate)
        f_cc_d = cdif * f_cc
        epsilon_c = -strain
        x = epsilon_c / epsilon_cc
        if parameters.compression_law == 'SARGIN':
            k = E_c / E_sec
            # Eq. 5.1-26: k=Eci/(fcm/eps_c1). Do not mix rounded table k
            # with an independently computed initial tangent.
            # Beyond the first zero, use zero stress only as a numerical
            # continuation for M5 bracketing. M5/M7 enforce eps_clim earlier.
            if x >= k:
                magnitude, tangent = 0.0, 0.0
            else:
                denominator = 1.0 + (k-2.0)*x
                numerator = k*x-x*x
                magnitude = f_cc_d*numerator/denominator
                tangent = f_cc_d/epsilon_cc*((k-2*x)*denominator-
                    numerator*(k-2))/denominator**2
            return MaterialResponse(status='OK', stress_pa=-magnitude, strain=strain,
                strain_rate_s_inv=rate, material_type='CONCRETE_COMPRESSION',
                tangent_modulus_pa=tangent, dif_values={'CDIF': cdif},
                dynamic_strength_pa=f_cc_d, dif_model_version=version,
                source_records=source_records('FIB_SARGIN'))
        r_m = E_c / (E_c - E_sec)
        x_power = x ** r_m
        denominator = r_m - 1.0 + x_power
        stress_magnitude = f_cc_d * (x * r_m) / denominator
        tangent = (f_cc_d * r_m * (r_m - 1.0) * (1.0 - x_power)
                   / (epsilon_cc * denominator**2))
        stress = -stress_magnitude
        if not math.isfinite(stress) or not math.isfinite(tangent):
            raise ArithmeticError("non-finite Mander-type response")
        return MaterialResponse(
            status="OK", stress_pa=stress, strain=strain,
            strain_rate_s_inv=rate, material_type="CONCRETE_COMPRESSION",
            tangent_modulus_pa=tangent, dif_values={"CDIF": cdif},
            dynamic_strength_pa=f_cc_d, dif_model_version=version,
            source_records=source_records("MANDER_COMPRESSION"))

    def _steel(self, strain, rate, parameters):
        E_s, f_y, f_u, E_h, epsilon_su = _steel_values(parameters)
        dif_y, version_y = _dif(self.dif_provider, "steel_yield_dif", rate)
        dif_u, version_u = _dif(self.dif_provider, "steel_ultimate_dif", rate)
        if version_y != version_u:
            raise _ConfigRequired("steel DIF provider version is inconsistent")
        f_y_d = dif_y * f_y
        f_u_d = dif_u * f_u
        if f_u_d < f_y_d:
            raise _ConfigRequired(
                "dynamic ultimate strength is below dynamic yield strength",
                "DYNAMIC_STEEL_ENVELOPE_INVALID")
        epsilon_y_d = f_y_d / E_s
        absolute_strain = abs(strain)
        if absolute_strain <= epsilon_y_d:
            stress = E_s * strain
            tangent = E_s
        else:
            magnitude = f_y_d + E_h * (absolute_strain - epsilon_y_d)
            if magnitude >= f_u_d:
                magnitude = f_u_d
                tangent = 0.0
            else:
                tangent = E_h
            stress = math.copysign(magnitude, strain)
        return MaterialResponse(
            status="OK", stress_pa=stress, strain=strain,
            strain_rate_s_inv=rate, material_type="STEEL",
            tangent_modulus_pa=tangent,
            dif_values={"DIF_y": dif_y, "DIF_u": dif_u},
            dynamic_strength_pa=f_y_d,
            dynamic_yield_strength_pa=f_y_d,
            dynamic_ultimate_strength_pa=f_u_d,
            # epsilon_su is a tensile fracture limit.  Compression-bar
            # buckling/fracture requires a separate model and is not inferred
            # from the tensile coupon value.
            ruptured=(epsilon_su is not None and strain >= epsilon_su),
            rupture_evaluable=epsilon_su is not None,
            dif_model_version=version_y,
            source_records=source_records("STEEL_BILINEAR_PROJECT", *(
                ("MALVAR_STEEL_DIF",) if isinstance(
                    self.dif_provider, MalvarSteelDIFProvider) else ())))


def _safe_finite(value):
    try:
        return _finite(value, "value")
    except ValueError:
        return None
