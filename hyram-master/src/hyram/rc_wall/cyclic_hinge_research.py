"""Opt-in cyclic fiber/force-beam research model. NOT validated for safety.

Concrete plastic-damage, Steel02 and fixed base quadrature weight. All other
sections can also crack/yield. Input ``c`` is the explicit SI case dictionary
preserved in fixed_hinge_2026_10_10/campaign_distributed.py and its source data.
OpenSees owns global mutable state: run each analysis in an isolated process.
The GUI and the default SDOF calculation do not import or select this model.
"""
import time
import numpy as np
try:
    import openseespy.opensees as ops
except (ImportError, OSError):
    ops = None
from .cyclic_fracture_laws import add_concrete
from .hinge_quadrature import hinge_rule

def N(s,L):return np.array([1-3*s*s+2*s**3,L*(s-2*s*s+s**3),3*s*s-2*s**3,L*(-s*s+s**3)])

def run_cyclic_hinge(c,ne,dt,nf=80,gc_factor=1.,plastic_fraction=.7,end=None,elastic=False,numerical_tangent=False,hinge_length=.05,hinge_element_length=.5,max_subdivisions=7,section_observer=None,upper_characteristic_length=None):
    """Run the research candidate; defaults retain the original response.

    ``section_observer`` receives copies of time, position, quadrature weight,
    material length, axial strain, curvature, steel strains and concrete
    extreme-fiber strains at every committed step. It cannot change state.
    ``upper_characteristic_length`` is a causal diagnostic override outside
    the first element. It breaks equality between crack-band length and
    quadrature weight and is NOT a mesh-objective regularization fix.
    ``ne`` counts the upper subdivisions; the base element is additional.
    """
    if ops is None:
        raise RuntimeError('This research model requires a compatible OpenSeesPy runtime; default GUI analysis is unaffected.')
    if not isinstance(max_subdivisions,int) or not 0<=max_subdivisions<=20:
        raise ValueError('max_subdivisions must be an integer between 0 and 20')
    if ne<4 or ne%4 or nf<8 or dt<=0:raise ValueError('Require ne multiple of 4, nf>=8 and positive dt')
    if c['support']!='cantilever':raise ValueError('Fixed-base hinge candidate supports cantilevers only')
    if section_observer is not None and not callable(section_observer):raise ValueError('section_observer must be callable')
    if upper_characteristic_length is not None and (not np.isfinite(upper_characteristic_length) or upper_characteristic_length<=0):raise ValueError('upper_characteristic_length must be positive')
    if not 0<4*hinge_length<hinge_element_length<c['height']:raise ValueError('Require 0 < 4 Lp < first element length < H')
    ops.wipe();ops.model('basic','-ndm',2,'-ndf',3)
    H=c['height'];b=c['width'];th=c['thickness']
    if c['support']=='simple_overhang':
        nodes=np.r_[0.,np.linspace(.15,2.15,ne+1),2.3];supports=[1,ne+1];patch=(1.,1.3);obs=[ne//2+1,ne//4+1]
    else:
        nodes=np.unique(np.r_[0.,np.linspace(hinge_element_length,H,ne+1),H/2]);supports=[0];patch=(0.,H);obs=[len(nodes)-1,int(np.argmin(abs(nodes-H/2)))]
    for i,x in enumerate(nodes):ops.node(i+1,float(x),0.)
    if len(supports)==1:ops.fix(1,1,1,1)
    else:
        ops.fix(supports[0]+1,1,1,0);ops.fix(supports[1]+1,0,1,0)
    sp=c['steel'];steel_tag=90001
    if elastic:ops.uniaxialMaterial('Elastic',steel_tag,sp['E_s_pa'])
    else:ops.uniaxialMaterial('Steel02',steel_tag,sp['f_y_pa'],sp['E_s_pa'],sp['E_h_pa']/sp['E_s_pa'],20.,.925,.15)
    ops.geomTransf('Linear',1)
    force=np.zeros((len(nodes),3)); ys=-th/2+(np.arange(nf)+.5)*th/nf
    # OpenSees FiberSection uses the area centroid of ALL registered fibers,
    # including the gross-concrete-plus-steel convention used in this model.
    # Section axial strain is measured there, not at the concrete mid-depth.
    ybar=sum(l['y']*l['area'] for l in c['layers'])/(b*th+sum(l['area'] for l in c['layers']))
    mass=np.zeros((3*len(nodes),3*len(nodes)))
    section_weights=[];section_points=[];section_positions=[];material_lengths=[]
    for i,L in enumerate(np.diff(nodes)):
        tag=i+1
        if i==0:locations,weights=hinge_rule(L,hinge_length)
        else:
            locations=L/2*(1+np.array([-1.,1.])/np.sqrt(3))
            weights=np.full(2,L/2)
        sections=[]
        for g,lch in enumerate(weights):
            sec=100+10*i+g
            material_length=lch if i==0 or upper_characteristic_length is None else upper_characteristic_length
            if elastic:ops.uniaxialMaterial('Elastic',sec,c['concrete']['E_c_pa'])
            else:add_concrete(ops,sec,c['concrete'],material_length,gc_factor=gc_factor,plastic_fraction=plastic_fraction,numerical_tangent=numerical_tangent)
            material_lengths.append(float(material_length));section_positions.append(float(nodes[i]+locations[g]))
            ops.section('Fiber',sec)
            for y in ys:ops.fiber(float(y),0.,b*th/nf,sec)
            for layer in c['layers']:ops.fiber(layer['y'],0.,layer['area'],steel_tag)
            sections.append(sec)
        ops.beamIntegration('UserDefined',tag,len(sections),*sections,*(locations/L),*(weights/L))
        ops.element('forceBeamColumn',tag,tag,tag+1,1,tag,'-iter',50,1e-10)
        # Zero-stiffness companion supplies ONLY the consistent mass matrix.
        # This keeps the old consistent inertia formulation; tested separately.
        ops.element('elasticBeamColumn',10000+tag,tag,tag+1,b*th,0.,b*th**3/12,1,'-mass',c['line_mass'],'-cMass')
        weights=ops.eleResponse(tag,'integrationWeights')
        section_weights.extend(weights);section_points.append(len(weights))
        axial=np.array([3*i,3*(i+1)])
        flex=np.array([3*i+1,3*i+2,3*i+4,3*i+5])
        mass[np.ix_(axial,axial)]+=c['line_mass']*L/6*np.array([[2.,1.],[1.,2.]])
        mass[np.ix_(flex,flex)]+=c['line_mass']*L/420*np.array([
            [156,22*L,54,-13*L],[22*L,4*L*L,13*L,-3*L*L],
            [54,13*L,156,-22*L],[-13*L,-3*L*L,-22*L,4*L*L]])
        lo=max(patch[0],nodes[i]);hi=min(patch[1],nodes[i+1])
        if hi>lo:
            fe=np.zeros(4)
            for xi,w in zip(*np.polynomial.legendre.leggauss(4)):
                z=(lo+hi)/2+xi*(hi-lo)/2;fe+=b*w*(hi-lo)/2*N((z-nodes[i])/L,L)
            force[i,1:]+=fe[:2];force[i+1,1:]+=fe[2:]
    section_weights=np.asarray(section_weights)
    if not np.isclose(section_weights[0],hinge_length):raise RuntimeError('Hinge quadrature length mismatch')
    if not np.isclose(sum(section_weights),H):raise RuntimeError('Integration weights do not span wall')
    p=np.array(c['pressure']);end=c['end'] if end is None else end
    # Explicit zero tail only for GUI pulses; measured cases keep their window.
    if p[-1,0]<end:p=np.vstack([p,[p[-1,0]+1e-9,0.],[end,0.]])
    if not np.isfinite(p).all() or np.any(np.diff(p[:,0])<=0):raise ValueError('Invalid pressure history')
    ops.timeSeries('Path',1,'-time',*p[:,0],'-values',*p[:,1],'-useLast')
    ops.pattern('Plain',1,1)
    for i,f in enumerate(force):ops.load(i+1,*f)
    eig=ops.eigen('-fullGenLapack',1)[0];period=2*np.pi/np.sqrt(eig)
    ops.constraints('Transformation');ops.numberer('RCM');ops.system('BandGeneral')
    ops.test('NormDispIncr',1e-10,40,0);ops.algorithm('Newton')
    ops.integrator('Newmark',.5,.25);ops.analysis('Transient');ops.setTime(float(p[0,0]))
    fixed=([0,1,2] if len(supports)==1 else [3*supports[0],3*supports[0]+1,3*supports[1]+1])
    free=np.setdiff1d(np.arange(len(mass)),fixed)
    acceleration=np.zeros(len(mass))
    acceleration[free]=np.linalg.solve(mass[np.ix_(free,free)],force.ravel()[free]*p[0,1])
    for i in range(len(nodes)):
        for d in range(3):ops.setNodeAccel(i+1,d+1,float(acceleration[3*i+d]),'-commit')
    rows=[];retry_count=0;failure=None;started=time.perf_counter()
    previous=None;external_work=0.;internal_work=0.;energy_error=0.;energy_scale=0.
    residual_force=0.;residual_moment=0.
    def sample():
        nonlocal previous,external_work,internal_work,energy_error,energy_scale,residual_force,residual_moment
        e0=[];k=[];section_forces=[]
        for e in range(len(nodes)-1):
            for g in range(1,section_points[e]+1):
                sd=ops.eleResponse(e+1,'section',g,'deformation');e0.append(sd[0]);k.append(sd[1])
                section_forces.append(ops.eleResponse(e+1,'section',g,'force'))
        e0=np.array(e0);k=np.array(k)
        es=e0[:,None]-k[:,None]*(np.array([r['y'] for r in c['layers']])-ybar)
        ec=e0[:,None]-k[:,None]*(np.array([ys[0],ys[-1]])-ybar)
        if section_observer is not None:
            section_observer(float(ops.getTime()),np.asarray(section_positions),section_weights.copy(),np.asarray(material_lengths),e0.copy(),k.copy(),es.copy(),ec.copy())
        strain=np.c_[e0,k];stress=np.array(section_forces)
        u=np.array([ops.nodeDisp(i+1) for i in range(len(nodes))]).ravel()
        velocity=np.array([ops.nodeVel(i+1) for i in range(len(nodes))]).ravel()
        load=force.ravel()*np.interp(ops.getTime(),p[:,0],p[:,1])
        kinetic=.5*velocity@mass@velocity
        if previous is not None:
            old_u,old_load,old_strain,old_stress=previous
            external_work+=.5*(load+old_load)@(u-old_u)
            internal_work+=np.sum(.5*(stress+old_stress)*(strain-old_strain)*section_weights[:,None])
        error=external_work-internal_work-kinetic
        energy_error=max(energy_error,abs(error));energy_scale=max(energy_scale,abs(external_work),abs(internal_work)+kinetic)
        previous=(u,load,strain,stress)
        ops.reactions('-dynamic')
        reactions=np.array([ops.nodeReaction(i+1) for i in range(len(nodes))]).ravel()
        fidx=free[free%3!=2];midx=free[free%3==2]
        residual_force=max(residual_force,max(abs(reactions[fidx]),default=0.))
        residual_moment=max(residual_moment,max(abs(reactions[midx]),default=0.))
        # Integrated absolute steel strain and curvature remain labelled
        # kinematic measures, never inferred crack width or gauge strain.
        rows.append([ops.getTime(),u[3*obs[0]+1],u[3*obs[1]+1],
            np.max(np.abs(es)),np.min(ec),np.max(np.abs(k)),
            float(section_weights@np.max(np.abs(es),axis=1)),
            float(section_weights@np.abs(k)),external_work,internal_work,kinetic,error,float(np.max(abs(es[0]))),float(np.min(ec[0])),float(np.max(abs(es[1:]))),float(np.min(ec[1:]))])
    sample()
    def advance(step,depth=0):
        nonlocal retry_count
        if ops.analyze(1,float(step))==0:
            sample()
            return True
        if depth>=max_subdivisions:return False
        retry_count+=1
        return advance(step/2,depth+1) and advance(step/2,depth+1)
    while ops.getTime()<end-1e-12:
        step=min(dt,end-ops.getTime())
        if not advance(step):failure='NONCONVERGENCE';break
    a=np.array(rows);j=int(np.argmax(a[:,1]));hits=np.flatnonzero(a[:,4]<-.0035)
    metrics=dict(case=c['case'],elements=ne,dt=dt,fibers=nf,gc_factor=gc_factor,plastic_fraction=plastic_fraction,
        status='COMPLETED' if failure is None else failure,model='OpenSees-fixed-base-Radau-distributed-cyclic-v2-research',hinge_length_m=hinge_length,hinge_element_length_m=hinge_element_length,actual_elements=len(nodes)-1,section_weight_at_base_m=float(section_weights[0]),engine_version=ops.version(),
        peak_positive_mm=float(a[j,1]*1000),peak_time_s=float(a[j,0]),max_abs_displacement_mm=float(max(abs(a[:,1]))*1000),
        max_steel_strain=float(max(a[:,3])),min_concrete_strain=float(min(a[:,4])),
        base_max_steel_strain=float(max(a[:,12])),base_min_concrete_strain=float(min(a[:,13])),upper_max_steel_strain=float(max(a[:,14])),upper_min_concrete_strain=float(min(a[:,15])),
        steel_strain_at_displacement_peak=float(a[j,3]),concrete_strain_at_displacement_peak=float(a[j,4]),
        first_compression_diagnostic_limit_s=float(a[hits[0],0]) if len(hits) else None,
        last_time_s=float(a[-1,0]),first_period_s=float(period),adaptive_subdivisions=retry_count,
        elapsed_seconds=time.perf_counter()-started,elastic_control=elastic,numerical_tangent=numerical_tangent,
        peak_is_full_record=failure is None,maximum_subdivision_depth=max_subdivisions,
        peak_error_pct=None if failure is not None or c['target_mm'] is None else float((a[j,1]*1000/c['target_mm']-1)*100),
        integrated_safety_status='NOT_VALIDATED',
        maximum_free_force_residual_N=float(residual_force),maximum_free_moment_residual_Nm=float(residual_moment),
        maximum_energy_balance_error_J=float(energy_error),energy_reference_J=float(energy_scale),
        energy_balance_relative_error=float(energy_error/max(energy_scale,1e-30)),
        energy_definition='trapezoidal external work minus trapezoidal section internal work minus consistent-mass kinetic energy; internal work includes stored and dissipated energy',
        initial_acceleration_policy='M_free*a0=P(t0), committed before first Newmark step',
        upper_characteristic_length_override_m=upper_characteristic_length,
        characteristic_length_policy='integration_weight' if upper_characteristic_length is None else 'DIAGNOSTIC_FIXED_UPPER_LENGTH_NOT_ENERGY_OBJECTIVE',
        section_reference_axis_y_m=float(ybar),
        warnings=['Base localization length is an unmeasured sensitivity parameter','All sections can crack and yield; localization outside base still requires mesh checks','Gc and plastic-damage partition are unmeasured assumptions','No shear/bond-slip/contact/fracture/buckling model',
            *(['Fixed upper material length is diagnostic only; crack-band energy objectivity is not established'] if upper_characteristic_length is not None else []),
            'Strain 0.0035 is an audit marker, not specimen-specific proof of crushing','Section extrema are not matched gauge observations'])
    ops.wipe();return a,metrics

