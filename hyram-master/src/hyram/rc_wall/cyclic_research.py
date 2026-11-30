"""Opt-in experimental cyclic fiber/SDOF branch; not the QRA default.

Compression: existing Popovics/Mander envelope + Karsan-Jirsa unloading
intercept (1969, as documented in OpenSees Concrete04).
Tension: existing Gf-linear envelope + secant unloading to the origin.
Steel: 1D linear kinematic plasticity, matched initial/post-yield slopes.
This combination is a PROJECT HYBRID, not Concrete04 or Steel02. No
confinement, bond-slip, rate effect, crushing drop or fracture law is added.
Ultimate limits are audited rather than silently inventing post-failure laws.
"""
from dataclasses import dataclass
import math
import numpy as np
from .m5 import cantilever_phi_dd
from .m6 import _advance, _NonConvergence, generalized_force_N, equivalent_mass_kg

SOURCES = {
    'compression_unloading': 'https://opensees.github.io/OpenSeesDocumentation/user/manual/material/uniaxialMaterials/Concrete04.html',
    'steel_kinematic': 'https://opensees.github.io/OpenSeesDocumentation/user/manual/material/uniaxialMaterials/Steel01.html',
    'scope': 'experimental hybrid; linear tension envelope retained, no wall-test calibration',
}


class CyclicFiberResistance:
    """Independent history at every height/fiber; trial never commits.

    Section N=0 is solved for each trial curvature, then M is integrated
    through virtual work. R is R(u, committed history), not a static backbone.
    Gauss points and independent boundary audit sections share the same rules.
    """
    rate_dependent = False
    model_version = 'experimental-KJ-linear-tension-kinematic-1'

    def __init__(self, section, *, height, segments, axial_tolerance, axial_iterations):
        if not (height>0 and segments>=1 and axial_tolerance>0 and axial_iterations>=1):
            raise ValueError('invalid cyclic solver configuration')
        self.section=section; self.height=height; self.segments=segments
        self.tol=axial_tolerance; self.maxiter=axial_iterations
        nodes, weights=np.polynomial.legendre.leggauss(3)
        zw=[(0.,0.),(height,0.)]
        for j in range(segments):
            for n,w in zip(nodes,weights):
                zw.append(((j+.5+n/2)*height/segments,w*height/(2*segments)))
        zw.sort(); self.z=np.array([v[0] for v in zw]); self.weights=np.array([v[1] for v in zw])
        self.phidd=np.array([cantilever_phi_dd(z,height) for z in self.z])
        self.y=np.array([f.y_m for f in section.fibers]); self.area=np.array([f.area_m2 for f in section.fibers])
        self.concrete=np.array([f.material_type=='CONCRETE' for f in section.fibers]); self.steel=~self.concrete
        if not self.concrete.any() or not self.steel.any():raise ValueError('RC section required')
        cp=[f.material_parameters for f in section.fibers if f.material_type=='CONCRETE']
        sp=[f.material_parameters for f in section.fibers if f.material_type=='STEEL']
        if any(p!=cp[0] for p in cp) or any(p!=sp[0] for p in sp):
            raise ValueError('experimental branch requires uniform material per type')
        self.cp=cp[0]; self.sp=sp[0]
        self.length=np.array([f.characteristic_length_m for f in section.fibers if f.material_type=='CONCRETE'],dtype=float)
        if not np.isfinite(self.length).all() or np.any(self.length<=0):raise ValueError('explicit l_ch required')
        if not 0<=self.sp.E_h_pa<self.sp.E_s_pa:raise ValueError('invalid kinematic hardening slope')
        self.Hkin=self.sp.E_s_pa*self.sp.E_h_pa/(self.sp.E_s_pa-self.sp.E_h_pa)
        shape=(len(self.z),len(section.fibers))
        self.committed={k:np.zeros(shape) for k in ('p','q','emin','emax')}
        self.e0=np.zeros(len(self.z)); self.trial=None; self.cache_u=None
        self.commit_count=0

    def material_trial(self, strain):
        """Vectorized immutable trial evaluation from the last accepted state."""
        if not np.isfinite(strain).all():raise ValueError('nonfinite strain')
        state={k:v.copy() for k,v in self.committed.items()}
        stress=np.zeros_like(strain); tangent=np.zeros_like(strain)
        s=self.steel; p=self.sp
        elastic=p.E_s_pa*(strain[:,s]-state['p'][:,s])
        relative=elastic-self.Hkin*state['p'][:,s]
        increment=np.maximum(np.abs(relative)-p.f_y_pa,0)/(p.E_s_pa+self.Hkin)
        stress[:,s]=elastic-p.E_s_pa*increment*np.sign(relative)
        tangent[:,s]=np.where(increment>0,p.E_h_pa,p.E_s_pa)
        state['p'][:,s]+=increment*np.sign(relative)
        state['q'][:,s]+=increment
        c=self.concrete; p=self.cp; e=strain[:,c]
        emin=np.minimum(state['emin'][:,c],np.minimum(e,0.))
        emax=np.maximum(state['emax'][:,c],np.maximum(e,0.))
        r=p.E_c_pa/(p.E_c_pa-p.E_sec_pa)
        def compression(epsilon):
            x=-epsilon/p.epsilon_cc; power=x**r; den=r-1+power
            return (-p.f_cc_pa*x*r/den,
                    p.f_cc_pa*r*(r-1)*(1-power)/(p.epsilon_cc*den**2))
        sigmin,_=compression(emin)
        eta=-emin/p.epsilon_cc
        ratio=np.where(eta<2,.145*eta**2+.13*eta,.707*(eta-2)+.834)
        intercept=-ratio*p.epsilon_cc
        span=emin-intercept
        slope=np.full_like(span,p.E_c_pa)
        np.divide(sigmin,span,out=slope,where=span<0)
        slope=np.minimum(slope,p.E_c_pa)
        intercept=np.where(slope>0,emin-np.divide(sigmin,slope,out=np.zeros_like(slope),where=slope>0),0)
        sigcomp=np.minimum(slope*(e-intercept),0)
        tancomp=np.where(e<intercept,slope,0)
        new_compression=(e<=self.committed['emin'][:,c]) & (e<0)
        se,te=compression(np.minimum(e,0))
        sigcomp=np.where(new_compression,se,sigcomp);tancomp=np.where(new_compression,te,tancomp)
        ecr=p.f_t_pa/p.E_c_pa; wc=2*p.G_f_N_per_m/p.f_t_pa
        envelope=np.where(emax<=ecr,p.E_c_pa*emax,
            np.maximum(p.f_t_pa*(1-self.length*(emax-ecr)/wc),0))
        secant=np.full_like(emax,p.E_c_pa)
        np.divide(envelope,emax,out=secant,where=emax>0)
        sigten=secant*e; tanten=secant.copy()
        new_tension=(e>=self.committed['emax'][:,c]) & (e>ecr)
        tanten=np.where(new_tension,np.where(envelope>0,-p.f_t_pa*self.length/wc,0),tanten)
        stress[:,c]=np.where(e<0,sigcomp,sigten)
        tangent[:,c]=np.where(e<0,tancomp,tanten)
        state['emin'][:,c]=emin;state['emax'][:,c]=emax
        if not np.isfinite(stress).all() or not np.isfinite(tangent).all():raise ValueError('nonfinite material response')
        return stress,tangent,state

    def query(self,u):
        if self.cache_u==u and self.trial is not None:return self.trial
        curvature=u*self.phidd
        center=self.e0.copy()
        span=np.maximum(1e-5,np.abs(curvature)*self.section.thickness_m+np.max(np.abs(self.committed['p']),axis=1))
        def evaluate(e0):
            e=e0[:,None]+curvature[:,None]*self.y
            stress,tangent,state=self.material_trial(e)
            return (stress@self.area,stress,tangent,state,e)
        lo=center-span;hi=center+span
        for _ in range(32):
            flo=evaluate(lo)[0];fhi=evaluate(hi)[0]
            bad=flo*fhi>0
            if not bad.any():break
            span[bad]*=2;lo[bad]=center[bad]-span[bad];hi[bad]=center[bad]+span[bad]
        else:raise _NonConvergence('CYCLIC_SECTION_BRACKET_FAILURE')
        e0=np.clip(center,lo,hi)
        for _ in range(self.maxiter):
            force,stress,tangent,state,strain=evaluate(e0)
            done=np.abs(force)<=self.tol
            if done.all():break
            left=flo*force<=0
            hi=np.where(~done & left,e0,hi)
            lo=np.where(~done & ~left,e0,lo)
            flo=np.where(~done & ~left,force,flo)
            d=tangent@self.area
            candidate=e0-np.divide(force,d,out=np.zeros_like(d),where=d!=0)
            valid=(candidate>lo)&(candidate<hi)&(d!=0)
            e0=np.where(done,e0,np.where(valid,candidate,(lo+hi)/2))
        else:raise _NonConvergence('CYCLIC_SECTION_NON_CONVERGENCE')
        moment=stress@(self.area*self.y)
        a=tangent@self.area;b=tangent@(self.area*self.y)
        stiffness=tangent@(self.area*self.y**2)-np.divide(b*b,a,out=np.zeros_like(a),where=a!=0)
        result=dict(R=float(np.dot(self.weights*self.phidd,moment)),
            K=float(np.dot(self.weights*self.phidd**2,stiffness)),
            state=state,e0=e0,strain=strain,stress=stress,moment=moment,
            residual=float(np.max(np.abs(force))))
        self.cache_u=u;self.trial=result
        return result

    def generalized_resistance_N(self,*,displacement_m,height_m,integration_segments):
        if height_m!=self.height or integration_segments!=self.segments:raise ValueError('geometry mismatch')
        return self.query(displacement_m)['R']

    def generalized_tangent_N_per_m(self,*,displacement_m,height_m,integration_segments):
        return self.query(displacement_m)['K']

    def commit(self,u):
        trial=self.query(u)
        self.committed={k:v.copy() for k,v in trial['state'].items()}
        self.e0=trial['e0'].copy();self.commit_count+=1
        self.revert()
        return trial

    def revert(self):
        self.trial=None;self.cache_u=None


@dataclass(frozen=True)
class CyclicSolverConfig:
    dt: float
    end_time: float
    segments: int
    axial_tolerance: float
    axial_iterations: int
    abs_tolerance: float
    rel_tolerance: float
    newton_iterations: int
    minimum_dt: float
    retries: int
    reduction: float


def run_cyclic(*,section,m3,mass_distribution,damping_ratio,t_r,config):
    """Reuse existing Newmark kernel with transactional state commits."""
    cfg=config;H=m3.wall_height_m;B=m3.wall_width_m
    if not all(math.isfinite(x) for x in (cfg.dt,cfg.end_time,cfg.reduction,cfg.minimum_dt,
            damping_ratio,t_r,cfg.abs_tolerance,cfg.rel_tolerance)):
        raise ValueError('nonfinite cyclic configuration')
    if cfg.dt<=0 or cfg.end_time<=0 or not 0<cfg.reduction<1 or cfg.minimum_dt<=0 or damping_ratio<0:
        raise ValueError('invalid cyclic configuration')
    if cfg.minimum_dt>cfg.dt or cfg.retries<0 or cfg.abs_tolerance<=0 or cfg.rel_tolerance<0 or cfg.newton_iterations<1 or t_r<=0:
        raise ValueError('invalid convergence configuration')
    spring=CyclicFiberResistance(section,height=H,segments=cfg.segments,
        axial_tolerance=cfg.axial_tolerance,axial_iterations=cfg.axial_iterations)
    if (mass_distribution.analysis_width_m!=B or section.analysis_width_m!=B
            or mass_distribution.width_mode!=section.width_mode):raise ValueError('WIDTH_MISMATCH')
    mass=equivalent_mass_kg(mass_distribution,H,cfg.segments)
    k0=spring.query(0)['K']
    if not math.isfinite(k0) or k0<=0 or mass<=0:raise ValueError('invalid mass or initial stiffness')
    period=2*math.pi*math.sqrt(mass/k0)
    if cfg.dt>min(t_r/20,period/100)*(1+1e-12):raise ValueError('TIME_STEP_TOO_LARGE')
    damping=2*damping_ratio*math.sqrt(k0*mass)
    load_t=np.asarray(m3.time_s);load_p=np.asarray(m3.wall_pressure_pa)
    if (len(load_p)!=len(load_t) or len(load_t)<2 or not np.isfinite(load_p).all()
            or not np.isfinite(load_t).all() or not np.all(np.diff(load_t)>0)
            or np.any(load_p<0) or cfg.end_time<=load_t[0]):raise ValueError('invalid load')
    factor=generalized_force_N(1.,H,B,cfg.segments)
    force=lambda t:float(np.interp(t,load_t,load_p,left=0,right=0)*factor)
    t=float(load_t[0]);u=v=0.;a=force(t)/mass
    first=spring.commit(0.)
    records=[(t,u,v,a,0.,force(t),0.)]; strains=[first['strain']];stresses=[first['stress']];moments=[first['moment']]
    max_n=first['residual'];retry_count=0;max_iterations=0
    while t<cfg.end_time:
        target=min(t+cfg.dt,cfg.end_time)
        pending=[(target,0)]
        while pending:
            end,retry=pending.pop(0);step=end-t
            try:
                answer=_advance(time_next=end,step=step,force_next=force(end),state=(u,v,a),
                    mass=mass,damping=damping,backbone=spring,height=H,segments=cfg.segments,
                    tangent_difference=1e-9,abs_tolerance=cfg.abs_tolerance,
                    rel_tolerance=cfg.rel_tolerance,max_iterations=cfg.newton_iterations)
            except _NonConvergence:
                spring.revert()
                if retry>=cfg.retries or step*cfg.reduction<cfg.minimum_dt:raise
                split=t+step*cfg.reduction
                pending[0:0]=[(split,retry+1),(end,retry+1)];retry_count+=1
                continue
            u,v,a,R,it,res,_=answer
            state=spring.commit(u);max_n=max(max_n,state['residual']);max_iterations=max(max_iterations,it)
            t=end;records.append((t,u,v,a,R,force(t),res))
            strains.append(state['strain']);stresses.append(state['stress']);moments.append(state['moment'])
    return dict(history=np.array(records),strain=np.array(strains),stress=np.array(stresses),
        moment=np.array(moments),z=spring.z,fiber_ids=[f.fiber_id for f in section.fibers],
        material_types=[f.material_type for f in section.fibers],mass=mass,k0=k0,Tn=period,
        damping_ratio=damping_ratio,max_axial_residual=max_n,retries=retry_count,
        max_newton_iterations=max_iterations,commit_count=spring.commit_count,
        steel_plastic_work=float(np.sum(spring.committed['q'][:,spring.steel]*spring.sp.f_y_pa*
            spring.area[spring.steel]*spring.weights[:,None])),sources=SOURCES)
