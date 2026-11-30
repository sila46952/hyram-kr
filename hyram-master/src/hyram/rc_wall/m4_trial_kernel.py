"""Optional compiled evaluation of the existing fixed-DIF M4 trial laws.

No fast-math/reassociation; final public states still come from canonical M4.
Unsupported material/rate providers always use the original implementation.
"""
import math
import numpy as np
try:
    from numba import njit
except ImportError:
    njit = None


def _kernel(parameters, y, area, epsilon, curvature):
    stress = np.empty(len(y))
    tangent = np.empty(len(y))
    n = 0.0
    m = 0.0
    for i in range(len(y)):
        p = parameters[i]
        strain = epsilon + curvature*y[i]
        if p[0] == 0:
            ec, fc, ecc, esec, ft, gf, length, sargin = p[1:9]
            if strain >= 0.0:
                ecr = ft/ec
                if strain <= ecr:
                    s = ec*strain
                    t = ec
                else:
                    w = length*(strain-ecr)
                    wc = 2.0*gf/ft
                    if w < wc:
                        s = ft*(1.0-w/wc)
                        t = (-ft/wc)*length
                    else:
                        s = 0.0
                        t = 0.0
            else:
                x = -strain/ecc
                if sargin == 1.0:
                    k = ec/esec
                    if x >= k:
                        s = 0.0
                        t = 0.0
                    else:
                        denominator = 1.0+(k-2.0)*x
                        numerator = k*x-x*x
                        s = -(fc*numerator/denominator)
                        t = fc/ecc*((k-2.0*x)*denominator-
                                    numerator*(k-2.0))/denominator**2
                else:
                    r = ec/(ec-esec)
                    power = x**r
                    denominator = r-1.0+power
                    s = -(fc*(x*r)/denominator)
                    t = fc*r*(r-1.0)*(1.0-power)/(ecc*denominator**2)
        else:
            es, fy, fu, eh = p[1:5]
            ey = fy/es
            absolute = abs(strain)
            if absolute <= ey:
                s = es*strain
                t = es
            else:
                magnitude = fy+eh*(absolute-ey)
                if magnitude >= fu:
                    magnitude = fu
                    t = 0.0
                else:
                    t = eh
                s = math.copysign(magnitude,strain)
        stress[i] = s
        tangent[i] = t
        force = s*area[i]
        n += force
        m += force*y[i]
    return n,m,stress,tangent


compiled = njit(cache=True, fastmath=False)(_kernel) if njit is not None else None
_prepared = {}


def prepared(section, model, rate):
    from .m4 import MaterialModel, ConcreteParameters, SteelParameters, _concrete_values, _steel_values
    from .m4 import StrainRateIndependentDIFProvider
    from .ufc_fixed_dif import UFCFarBendingDIF
    from .autoconfig import ZeroFiberStrainRateProvider
    if (compiled is None or type(model) is not MaterialModel or
        type(model.dif_provider) not in (StrainRateIndependentDIFProvider,UFCFarBendingDIF) or
        type(rate) is not ZeroFiberStrainRateProvider):
        return None
    key = (id(section), id(model.dif_provider))
    cached = _prepared.get(key)
    if cached is not None and cached[0] is section and cached[1] is model.dif_provider:
        return cached[2]
    rows = []
    dif = model.dif_provider
    for f in section.fibers:
        if type(f.material_parameters) is ConcreteParameters and f.material_type == 'CONCRETE':
            ec,fc,ecc,esec,ft,gf = _concrete_values(f.material_parameters)
            if f.characteristic_length_m is None or f.characteristic_length_m <= 0:
                return None
            rows.append((0.,ec,fc*dif.concrete_compression_dif(0.),ecc,esec,
                         ft*dif.concrete_tension_dif(0.),gf,
                         f.characteristic_length_m,
                         float(f.material_parameters.compression_law == 'SARGIN')))
        elif type(f.material_parameters) is SteelParameters and f.material_type == 'STEEL':
            es,fy,fu,eh,su = _steel_values(f.material_parameters)
            # The compiled trial kernel only evaluates stress and tangent; it
            # cannot carry the explicit unknown-rupture state.  Keep sections
            # without a tensile rupture limit on the canonical M4 path.
            if su is None:
                return None
            fy *= dif.steel_yield_dif(0.)
            fu *= dif.steel_ultimate_dif(0.)
            if fu < fy:
                return None
            rows.append((1.,es,fy,fu,eh,su,0.,0.,0.))
        else:
            return None
    data = (np.asarray(rows), np.asarray([f.y_m for f in section.fibers]),
            np.asarray([f.area_m2 for f in section.fibers]))
    if not all(np.isfinite(a).all() for a in data):
        return None
    if len(_prepared) >= 16:
        _prepared.clear()
    _prepared[key] = (section,model.dif_provider,data)
    return data
