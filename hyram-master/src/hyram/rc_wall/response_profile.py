"""QRA fixed UFC FAR DIF with explicitly selected zero viscous damping."""
from dataclasses import replace
from .research_profile import research_wall_configuration, RESEARCH_ASSUMPTIONS
from .m4 import MaterialModel
from .ufc_fixed_dif import UFCFarBendingDIF

VERSION = 'QRA-MC2010-SARGIN-UFC2008-FAR-v4'
DAMPING_RATIO = 0.0
SOURCE = 'User-selected zero viscous damping; not a UFC-prescribed damping value'
ASSUMPTIONS = dict(RESEARCH_ASSUMPTIONS, profile_version=VERSION,
    concrete='fib MC2010 C12-C120, Sargin with estimated mean fcm; alpha_E=1; not measured material calibration',
    strength_extension='High-strength blast response, fixed DIF and shear checks are research extrapolation assumptions, not experimental validation',
    rate='UFC2008 Table4-1 FAR bending fixed DIF: fy=1.17, fu=1.05, fc=1.19; tensile concrete=1 unchanged; FAR selected, not distance-inferred',
    damping='0% critical viscous damping; '+SOURCE+'; no hysteretic unloading model')


def qra_response_configuration(design):
    original = research_wall_configuration(design=design, concrete_profile='MC2010')
    values = dict(original.values)
    values['damping_ratio'] = DAMPING_RATIO
    values['supplemental'] = replace(values['supplemental'], damping_ratio=DAMPING_RATIO,
        rate_mode='UFC_FAR_FIXED_DIF')
    provider=UFCFarBendingDIF()
    values['dif_provider']=provider
    values['material_model']=MaterialModel(provider)
    # M7 yielding uses the same dynamic yield strain as M4/M5. Static
    # design/material inputs are retained for RI and separate shear checks.
    values['steel_yield_strain']=(provider.steel_yield_dif(0.)*
        values['steel_parameters'].f_y_pa/values['steel_parameters'].E_s_pa)
    values['dif_configuration_version']=provider.model_version
    return replace(original, values=values)
