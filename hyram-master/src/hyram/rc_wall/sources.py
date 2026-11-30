"""Traceable source registry for the HyRAM-KR RC-wall modules.

The registry intentionally separates published requirements and primary
constitutive models from derived equations, numerical controls, and project
assumptions.  A registry entry is evidence metadata; it is not itself an
authorization to apply a model outside the stated applicability.
"""

from dataclasses import asdict, dataclass
from enum import Enum


class SourceCategory(str, Enum):
    STANDARD = "STANDARD"
    PRIMARY_LITERATURE = "PRIMARY_LITERATURE"
    DERIVED = "DERIVED"
    NUMERICAL = "NUMERICAL"
    PROJECT_ASSUMPTION = "PROJECT_ASSUMPTION"


@dataclass(frozen=True)
class SourceRecord:
    category: SourceCategory
    source_id: str
    equation_or_table: str
    page: str
    units: str
    applicability: str
    notes: str = ""

    def to_dict(self):
        value = asdict(self)
        value["category"] = self.category.value
        return value


SOURCE_REGISTRY_VERSION = "rc-wall-sources-2026-09-06"


SOURCE_REGISTRY = {
    'FIB_SARGIN': SourceRecord(SourceCategory.STANDARD, 'fib-Model-Code-2010',
        'Eq.5.1-26; Table5.1-8; Eq.5.1-21', 'MC2010 concrete material properties (fib official implementation)',
        'Pa; dimensionless strain', 'Normal-weight concrete C12-C120; monotonic compression',
        'Mean fcm=fck+8 MPa; k=Eci/(fcm/eps_c1), alpha_E=1. '
        'Beyond eps_clim is numerical continuation only, not certified residual capacity.'),
    "STEEL_BILINEAR_PROJECT": SourceRecord(
        SourceCategory.PROJECT_ASSUMPTION, "RC-wall-bilinear-contract",
        "elastic + equivalent hardening + cap", "project specification",
        "Pa, dimensionless strain", "Monotonic envelope, no cyclic plasticity.",
        "Not the Malvar DIF law. Research inputs traced separately."),
    "MANDER_COMPRESSION": SourceRecord(
        SourceCategory.PRIMARY_LITERATURE,
        "Mander-Priestley-Park-1988-JSE-114-8-1804",
        "Eq. (3), (6), (8)", "pp. 1807-1808",
        "stress MPa; strain dimensionless",
        "Monotonic concrete compression; unconfined use sets f_cc=f_co.",
        "Popovics-form envelope. epsilon_cc is peak strain, not epsilon_cu.",
    ),
    "MANDER_EC": SourceRecord(
        SourceCategory.PRIMARY_LITERATURE,
        "Mander-Priestley-Park-1988-JSE-114-8-1804",
        "Eq. (7)", "p. 1808", "f_c MPa; E_c MPa",
        "Concrete tangent modulus used with the cited envelope.",
        "E_c=5000*sqrt(f'_co) MPa; computed, never hard-coded.",
    ),
    "FIB_FCTM": SourceRecord(
        SourceCategory.STANDARD, "fib-Model-Code-2010",
        "Eq. (5.1-3a/b)", "Section 5.1.2", "MPa",
        "Normal-weight concrete; select branch at f_ck=50 MPa.",
        "f_ctm=0.30*f_ck^(2/3) up to 50; otherwise 2.12*ln(1+0.1*f_cm).",
    ),
    "FIB_FCM": SourceRecord(
        SourceCategory.STANDARD, "fib-Model-Code-2010",
        "Eq. (5.1-1)", "Section 5.1.2", "MPa",
        "Normal-weight concrete.", "f_cm=f_ck+8 MPa.",
    ),
    "FIB_GF": SourceRecord(
        SourceCategory.STANDARD, "fib-Model-Code-2010",
        "Eq. (5.1-9)", "Section 5.1.5.2", "N/m",
        "Normal-weight concrete when test data are unavailable.",
        "G_F=73*f_cm^0.18 N/m, with f_cm in MPa.",
    ),
    "HILLERBORG_CRACK_OPENING": SourceRecord(
        SourceCategory.PRIMARY_LITERATURE,
        "Hillerborg-Modeer-Petersson-1976-CCR-6-773",
        "fictitious-crack fracture-energy concept", "pp. 773-782",
        "stress Pa; opening m; G_F N/m",
        "Mode-I concrete fracture represented by stress versus crack opening.",
        "Localization length is not a concrete material constant.",
    ),
    "CRACK_BAND_REGULARIZATION": SourceRecord(
        SourceCategory.PRIMARY_LITERATURE,
        "Bazant-Oh-1983-Materials-and-Structures-16-155",
        "crack-band energy regularization", "pp. 155-177",
        "band width m",
        "Smeared cracking with a justified localization-band width.",
        "Fiber thickness is not silently substituted for localization length.",
    ),
    "LINEAR_SOFTENING_WC": SourceRecord(
        SourceCategory.DERIVED, "HyRAM-KR-derived-linear-softening",
        "G_F=int_0^wc f_t(1-w/wc)dw", "derivation",
        "G_F N/m; f_t Pa; w_c m",
        "Linear stress-crack-opening softening.", "w_c=2*G_F/f_t.",
    ),
    "MALVAR_STEEL_DIF": SourceRecord(
        SourceCategory.PRIMARY_LITERATURE,
        "Malvar-1998-ACI-Materials-Journal-95-5-609",
        "coded equation attribution; primary full text not verified", "article pp. 609-616", "strain rate 1/s; f_y MPa",
        "Reinforcing bars covered by Malvar's reviewed database.",
        "DIF=(rate/1e-4)^alpha; alpha_y=0.074-0.040*f_y/414; "
        "alpha_u=0.019-0.009*f_y/414. Not used by the DIF=1 research profile.",
    ),
    "PDC_RI": SourceRecord(
        SourceCategory.STANDARD, "PDC-TR-06-08-2025-04-23",
        "Eq. (4-3)", "pp. 13-14", "%",
        "Solid RC components governed by fundamental flexural response.",
        "Expected strengths including SIF; DIF explicitly excluded.",
    ),
    "PDC_RC_ROTATION": SourceRecord(
        SourceCategory.STANDARD, "PDC-TR-06-08-2025-04-23",
        "Table 4-1", "p. 15", "degree",
        "Solid RC, conventional longitudinal bars at each face, no shear "
        "reinforcement, with table notes satisfied.",
        "RI is entered as percent numeric value.",
    ),
    "UFC_DIAGONAL_TENSION": SourceRecord(
        SourceCategory.STANDARD, "UFC-3-340-02-2008-archive",
        "Eq. (4-23b)", "printed1079 / PDF1155", "psi in source; MPa-converted in code",
        "Type-I RC section, unreinforced web, flexure-only case.",
        "SI coefficients are rounded unit conversions of 1.9, 2500, 3.5; consolidated C2 text not verified.",
    ),
    "UFC_DIRECT_SHEAR": SourceRecord(
        SourceCategory.STANDARD, "UFC-3-340-02-2008-archive",
        "Eq. (4-30)", "printed1083 / PDF1159", "psi in source; Pa in code",
        "Concrete slab direct shear with rotation/support/net-tension rules.",
        "Concrete contribution is zero for theta>2 deg or net tension.",
    ),
    "NEWMARK_AVERAGE_ACCELERATION": SourceRecord(
        SourceCategory.PRIMARY_LITERATURE,
        "Newmark-1959-ASCE-85-EM3-67",
        "constant-average-acceleration specialization", "pp. 67-94",
        "SI-consistent equation of motion",
        "Single-degree-of-freedom time integration.",
        "beta=1/4 and gamma=1/2.",
    ),
    "M5_FIBER_CONVERGENCE": SourceRecord(
        SourceCategory.NUMERICAL, "HyRAM-KR-numerical-policy-1",
        "N,2N refinement; e_Q<=1%", "project validation plan", "%",
        "Numerical section-integration verification only.",
        "Not a structural design criterion.",
    ),
    "M5_CURVATURE_CONVERGENCE": SourceRecord(
        SourceCategory.NUMERICAL, "HyRAM-KR-numerical-policy-1",
        "N_kappa,2N_kappa refinement; e_Q<=1%",
        "project validation plan", "%",
        "Numerical M-kappa search verification only.",
        "Initial kappa scale 2*epsilon_cu/t is not a physical limit.",
    ),
    "M6_TIME_STEP_CONVERGENCE": SourceRecord(
        SourceCategory.NUMERICAL, "HyRAM-KR-numerical-policy-1",
        "dt<=min(t_r/20,T_n/100); dt halving <=2%",
        "project implementation specification", "s and %",
        "Numerical SDOF integration verification only.",
        "Not a design-code requirement.",
    ),
    "CANTILEVER_SHAPE": SourceRecord(
        SourceCategory.PROJECT_ASSUMPTION, "HyRAM-KR-cantilever-mode-1",
        "phi=z^2(6H^2-4Hz+z^2)/(3H^4)", "project model",
        "dimensionless", "Fixed-free wall represented by first assumed shape.",
        "Normalized by phi(H)=1.",
    ),
}


def source_records(*keys):
    """Return immutable registry records, raising on unknown audit keys."""
    return tuple(SOURCE_REGISTRY[key] for key in keys)


def registry_as_dict():
    return {key: value.to_dict() for key, value in SOURCE_REGISTRY.items()}
