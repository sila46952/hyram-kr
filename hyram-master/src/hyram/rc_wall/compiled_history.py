"""Array storage path for the verified built-in fixed-DIF section only."""
import numpy as np
from .m4_trial_kernel import prepared, compiled


def section_histories(backbone, provider, displacements, height, segments, axial):
    from .m5 import (SectionStateProvider, _validate_section, _validate_config,
                     _linear_query, _solve_section_point_impl, cantilever_phi_dd)
    if type(provider) is not SectionStateProvider:
        return None
    data = prepared(provider.section, provider.material_model, provider.strain_rate_provider)
    if data is None:
        return None
    _validate_section(provider.section)
    _,_,_,lower,upper,tolerance,iterations,_,expansions,half_width = _validate_config(provider.config)
    fibers = provider.section.fibers
    z = tuple(height*i/segments for i in range(segments+1))
    shape = (len(displacements),len(z),len(fibers))
    curvature = np.empty(shape[:2]); moment = np.empty(shape[:2])
    strains = np.empty(shape); stresses = np.empty(shape)
    rates = np.zeros(shape)
    cracked = np.zeros(shape,dtype=bool)
    yielded = np.zeros(shape,dtype=bool)
    ruptured = np.zeros(shape,dtype=bool)
    parameters,y,area = data
    steel = parameters[:,0] == 1.
    concrete = ~steel
    for ti,u in enumerate(displacements):
        for zi,coordinate in enumerate(z):
            k = u*cantilever_phi_dd(coordinate,height)
            accelerated = bool(provider.equilibrium_seed_points) and not provider.rate_dependent
            center = _linear_query(provider._seed_curvatures,provider._seed_strains,k,
                                   _validated=True) if accelerated else 0.
            point = _solve_section_point_impl(provider.section,provider.material_model,
                provider.strain_rate_provider,k,axial,lower,upper,tolerance,iterations,
                center=center,max_bracket_expansions=expansions,
                initial_half_width=half_width,use_material_tangent=accelerated)
            n,m,s,t = compiled(*data,point.epsilon_0,k)
            if abs(n-axial) > tolerance:
                raise ValueError('compiled section axial equilibrium residual exceeded tolerance')
            e = point.epsilon_0+k*y
            curvature[ti,zi] = k
            moment[ti,zi] = backbone.moment_Nm(k)
            strains[ti,zi] = e
            stresses[ti,zi] = s
            cracked[ti,zi,concrete] = e[concrete] >= parameters[concrete,5]/parameters[concrete,1]
            yielded[ti,zi,steel] = np.abs(e[steel]) >= parameters[steel,2]/parameters[steel,1]
            # The stored epsilon_su is a tensile coupon fracture limit.  A
            # compression-bar limit would require a separate buckling model.
            ruptured[ti,zi,steel] = e[steel] >= parameters[steel,5]
    return (z,curvature,moment,strains,stresses,rates,cracked,yielded,ruptured,
            tuple(f.fiber_id for f in fibers),tuple(f.material_type for f in fibers),
            tuple(f.y_m for f in fibers),tuple(f.area_m2 for f in fibers),provider.model_version)
