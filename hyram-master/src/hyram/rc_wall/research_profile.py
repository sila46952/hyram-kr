"""Opt-in literature-based research assumptions, never as-built defaults.

The user authorized a literature-based research model on 2026-09-06.
This profile is explicitly strain-rate independent. It does NOT certify a
Korean built wall or claim validation of time-varying DIF coupling.
"""
from .autoconfig import WallDesignInput, SupplementalPhysicalInput, derive_wall_configuration


PROFILE_VERSION = "literature-research-static-strength-2026-09-06-v1"


def research_wall_configuration(*, localization_scale=1.0,
                                concrete_fiber_count=40, curvature_intervals=200,
                                design=None, concrete_profile='LEGACY'):
    design = WallDesignInput() if design is None else design
    if concrete_profile == 'LEGACY' and design.concrete_fck_pa > 50e6:
        raise ValueError("Research crushing-strain profile requires fck <= 50 MPa")
    if concrete_profile == 'MC2010':
        from .concrete_mc2010 import properties
        concrete = properties(design.concrete_fck_pa/1e6)
        ultimate = concrete.epsilon_limit
        ultimate_source = 'fib-MC2010-Table5.1-8-eps_clim-Sargin'
    else:
        ultimate, ultimate_source = .0035, 'fib-MC2010-Table7.2-1+research-envelope-limit'
    base = derive_wall_configuration(design, concrete_profile=concrete_profile).values
    ey = base["steel_yield_strain"]
    # Ko & Lee (2021), Table 1 SD400 proposed normalized parameters.
    # Applying normalized factors to nominal fy=400 MPa is a PROJECT_ASSUMPTION;
    # do not label these values the measured means (510/625.25 MPa).
    fu = 1.23*design.steel_fy_pa
    epsilon_u_reference = 45*ey
    epsilon_fr = 63*ey
    # Wide-spaced reinforcement crack-spacing proxy: EN1992-1-1 7.3.4(4).
    # s=300 mm exceeds 5(c+phi/2)=232.5 mm. x=t/2 is an initial
    # symmetric uncracked reference axis, not an evolving cracked neutral axis.
    # Equating this spacing proxy to longitudinal regularization length is
    # PROJECT_ASSUMPTION and requires separate sensitivity runs.
    localization = 1.3*(design.thickness_m-design.thickness_m/2)*localization_scale
    supplemental = SupplementalPhysicalInput(
        localization_length_m=localization,
        steel_fu_pa=fu, steel_epsilon_fr=epsilon_fr,
        steel_epsilon_u_reference=epsilon_u_reference,
        # UFC 3-340-02 2008 section 4-14.1: normal concrete 150 lb/ft^3.
        concrete_density_kg_m3=150*0.45359237/(0.3048**3),
        # Explicit undamped reference: no assumed viscous energy loss.
        damping_ratio=0.0, rate_mode="STRAIN_RATE_INDEPENDENT",
        # LEGACY: parabolic-rectangular nominal limit as a Mander criterion.
        # MC2010: use the Sargin eps_clim from Table5.1-8, shared by M5/M7.
        concrete_ultimate_strain=ultimate,
        concrete_ultimate_strain_source_id=ultimate_source,
        expected_steel_yield_strength_pa=510e6,
        expected_concrete_strength_pa=base["f_cm_pa"],
        expected_strength_source_id="Ko-Lee-2021-Table1+fib-MC2010-Eq5.1-1;research-transfer",
        pdc_reinforcement_category="CONVENTIONAL_EACH_FACE_NO_SHEAR",
        # UFC rho is tension longitudinal reinforcement ratio, not stirrup rho.
        shear_reinforcement_ratio=base["steel_area_each_face_m2"]/(
            design.analysis_width_m*base["effective_depth_m"]),
        # Explicit conservative base-face research checks, not an inferred
        # anchorage/detailing-specific mandatory critical-section rule.
        critical_DT_section_m=0.0, critical_DS_section_m=0.0,
        net_tension_state=False)
    return derive_wall_configuration(design, supplemental,
        concrete_fiber_count=concrete_fiber_count, curvature_intervals=curvature_intervals,
        concrete_profile=concrete_profile)


RESEARCH_ASSUMPTIONS = {
    "profile_version": PROFILE_VERSION,
    "scope": "research calculation; not as-built certification",
    "steel": "Ko-Lee Table1 normalized ratios mapped to nominal fy; equivalent bilinear",
    "localization": "wide-spacing proxy with initial x=t/2; lreg is not a material property",
    "rate": "DIF=1 deliberately; fully coupled dynamic DIF NOT SUPPORTED",
    "damping": "zero viscous damping reference; no hysteretic unloading model",
    "expected_strength": "510MPa steel experimental population; fib fcm used as concrete proxy",
    "shear_sections": "base-face checks selected; no anchorage/detailing certification",
    "sources": [
        "https://www.jkci.or.kr/jkci/XmlViewer/f411349",
        "https://fib-international.github.io/structuralcodes/api/codes/mc2010/material_concrete.html",
        "https://fib-international.github.io/structuralcodes/api/codes/ec2_2004/cracks.html",
        "https://eurocodes.jrc.ec.europa.eu/sites/default/files/2022-06/Bridge_Design-Eurocodes-Worked_examples.pdf",
        "https://www.wbdg.org/FFC/DOD/UFC/ARCHIVES/ufc_3_340_02.pdf",
    ],
}
