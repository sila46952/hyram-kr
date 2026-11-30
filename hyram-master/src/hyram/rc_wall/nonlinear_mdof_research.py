"""Research cantilever FE using the existing M5 section envelope.

Independent Hermite displacement/rotation DOFs, consistent mass, signed load,
Newmark average acceleration and residual-controlled Newton with line search.
No fixed global shape. No cyclic damage, shear, slip or geometric nonlinearity.
Local post-peak softening may localize: mesh convergence must be demonstrated,
especially for curvature. This module is NOT a validated GUI replacement.
"""
from dataclasses import dataclass
import numpy as np
from scipy.linalg import solve, eigh

VERSION='research-M5-envelope-Hermite-MDOF-0.2'

class Envelope:
    def __init__(self,curvature,moment):
        self.k=np.asarray(curvature,float);self.m=np.asarray(moment,float)
        if (self.k.ndim!=1 or len(self.k)<3 or self.k.shape!=self.m.shape
            or not np.isfinite(self.k).all() or not np.isfinite(self.m).all()
            or np.any(np.diff(self.k)<=0) or not self.k[0]<0<self.k[-1]):
            raise ValueError('Invalid signed section envelope')
        self.slope=np.diff(self.m)/np.diff(self.k)
        self.integral=np.r_[0.,np.cumsum((self.m[1:]+self.m[:-1])*np.diff(self.k)/2)]
        self.zero_energy=float(self.energy(np.array([0.]))[0])
        if abs(float(self.evaluate(np.array([0.]))[0][0]))>1e-8:
            raise ValueError('Envelope must pass through zero')

    @classmethod
    def from_m5(cls,backbone):
        return cls(tuple(backbone.negative_curvature_1_per_m[:-1])+tuple(backbone.positive_curvature_1_per_m),
                   tuple(backbone.negative_moment_Nm[:-1])+tuple(backbone.positive_moment_Nm))

    def indices(self,k):
        if not np.isfinite(k).all() or np.any(k<self.k[0]) or np.any(k>self.k[-1]):
            raise ValueError('SECTION_ENVELOPE_RANGE_EXCEEDED')
        return np.clip(np.searchsorted(self.k,k,side='right')-1,0,len(self.slope)-1)

    def evaluate(self,k):
        i=self.indices(k)
        return self.m[i]+self.slope[i]*(k-self.k[i]),self.slope[i]

    def energy(self,k):
        i=self.indices(k);dk=k-self.k[i]
        return self.integral[i]+self.m[i]*dk+.5*self.slope[i]*dk**2-getattr(self,'zero_energy',0.)

@dataclass
class Beam:
    height: float
    width: float
    line_mass: float
    elements: int
    envelope: Envelope
    quadrature: int=3

    def __post_init__(self):
        if (not np.isfinite([self.height,self.width,self.line_mass]).all()
            or min(self.height,self.width,self.line_mass)<=0
            or isinstance(self.elements,bool) or not isinstance(self.elements,int)
            or self.elements<2 or self.elements%2 or self.quadrature not in (2,3,4)):
            raise ValueError('Positive geometry/mass; even element count; 2-4 Gauss points required')
        n=self.elements;L=self.height/n;nd=2*(n+1)
        M=np.zeros((nd,nd));F=np.zeros(nd);B=[];weights=[];coords=[]
        mass=self.line_mass*L/420*np.array([[156,22*L,54,-13*L],[22*L,4*L*L,13*L,-3*L*L],
             [54,13*L,156,-22*L],[-13*L,-3*L*L,-22*L,4*L*L]])
        for e in range(n):
            ids=np.arange(2*e,2*e+4);M[np.ix_(ids,ids)]+=mass
            F[ids]+=self.width*np.array([L/2,L*L/12,L/2,-L*L/12])
            for xi,w in zip(*np.polynomial.legendre.leggauss(self.quadrature)):
                s=(xi+1)/2;row=np.zeros(nd)
                row[ids]=np.array([-6+12*s,L*(-4+6*s),6-12*s,L*(-2+6*s)])/L**2
                B.append(row);weights.append(w*L/2);coords.append((e+s)*L)
        self.M=M[2:,2:];self.F=F[2:];self.B=np.array(B)[:,2:]
        self.weights=np.array(weights);self.z=np.array(coords)
        self.K0=self.response(np.zeros(nd-2))[1]
        eig=eigh(self.K0,self.M,eigvals_only=True)
        if eig[0]<=0:raise ValueError('Nonpositive initial stiffness')
        self.period=2*np.pi/np.sqrt(eig[0])
        # Rotational residuals have moment units: divide by H before comparison.
        self.residual_scale=np.tile([1.,1/self.height],n)

    def response(self,u):
        curvature=self.B@u;moment,tangent=self.envelope.evaluate(curvature)
        force=self.B.T@(self.weights*moment)
        stiffness=self.B.T@((self.weights*tangent)[:,None]*self.B)
        return force,stiffness,curvature

    def static_linear(self,pressure):
        return solve(self.K0,self.F*pressure,assume_a='pos')

    def integrate(self,time,pressure,dt,*,tolerance_N=1e-4,max_iterations=35,max_subdivisions=8,
                  energy_tolerance=.005):
        time=np.asarray(time,float);pressure=np.asarray(pressure,float)
        if (time.ndim!=1 or len(time)<2 or time.shape!=pressure.shape
            or not np.isfinite(time).all() or not np.isfinite(pressure).all()
            or np.any(np.diff(time)<=0) or not np.isfinite(dt) or dt<=0
            or not np.isfinite(tolerance_N) or tolerance_N<=0
            or not np.isfinite(energy_tolerance) or energy_tolerance<=0):
            raise ValueError('Invalid load or numerical policy')
        if dt>self.period/50:raise ValueError('Time step exceeds T1/50')
        u=np.zeros(len(self.F));v=u.copy();a=solve(self.M,self.F*pressure[0],assume_a='pos')
        t=float(time[0]);ts=[t];us=[u.copy()];vs=[v.copy()];acc=[a.copy()]
        residuals=[0.];work=[0.];energies=[0.];maxk=[0.];retries=0
        trial_error='NEWTON_FAILURE'
        def trial(t,u,v,a,h):
            nonlocal trial_error
            trial_error='NEWTON_FAILURE'
            up=u+h*v+.25*h*h*a;vp=v+.5*h*a;q=up.copy()
            external=self.F*np.interp(t+h,time,pressure)
            def evaluate(q):
                internal,K,k=self.response(q);aa=4*(q-up)/h**2
                res=external-internal-self.M@aa
                return res,K,aa,k
            for iteration in range(max_iterations):
                try:res,K,aa,k=evaluate(q)
                except ValueError:
                    trial_error='SECTION_ENVELOPE_RANGE_EXCEEDED'
                    if iteration==0:q=u.copy();continue
                    return None
                norm=max(abs(res*self.residual_scale))
                if norm<=tolerance_N:
                    return q,vp+.5*h*aa,aa,float(norm),float(max(abs(k)))
                try:delta=solve(K+4/h**2*self.M,res,assume_a='sym')
                except Exception:return None
                accepted=False
                for factor in (1.,.5,.25,.125,.0625,.03125,.015625):
                    candidate=q+factor*delta
                    try:newnorm=max(abs(evaluate(candidate)[0]*self.residual_scale))
                    except ValueError:
                        trial_error='SECTION_ENVELOPE_RANGE_EXCEEDED'
                        continue
                    if newnorm<norm:q=candidate;accepted=True;break
                if not accepted:return None
            return None
        failure=None;energy_rejections=0;peak_work=0.
        while t<time[-1]-1e-13:
            h=min(dt,float(time[-1]-t));out=None
            for depth in range(max_subdivisions+1):
                out=trial(t,u,v,a,h)
                failure=trial_error if out is None else None
                if out is not None:
                    un,vn,an,res,k=out
                    f0=self.F*np.interp(t,time,pressure);f1=self.F*np.interp(t+h,time,pressure)
                    candidate_work=work[-1]+float(.5*(f0+f1)@(un-u))
                    candidate_energy=.5*float(vn@self.M@vn)+float(self.weights@self.envelope.energy(self.B@un))
                    scale=max(peak_work,abs(candidate_work),1e-12)
                    if abs(candidate_energy-candidate_work)<=energy_tolerance*scale:break
                    energy_rejections+=1;out=None;failure='ENERGY_BALANCE_LIMIT'
                retries+=1;h*=.5
            if out is None:
                if failure is None:failure='NEWTON_FAILURE'
                break
            failure=None
            un,vn,an,res,k=out
            f0=self.F*np.interp(t,time,pressure);f1=self.F*np.interp(t+h,time,pressure)
            work.append(work[-1]+float(.5*(f0+f1)@(un-u)))
            peak_work=max(peak_work,abs(work[-1]))
            energy=.5*float(vn@self.M@vn)+float(self.weights@self.envelope.energy(self.B@un))
            energies.append(energy);t+=h;u,v,a=un,vn,an
            ts.append(t);us.append(u.copy());vs.append(v.copy());acc.append(a.copy());residuals.append(res);maxk.append(k)
        U=np.c_[np.zeros((len(us),2)),np.array(us)]
        W=np.array(work);E=np.array(energies)
        metrics=dict(status='COMPLETED' if failure is None else 'PARTIAL',error=failure,model_version=VERSION,
            elements=self.elements,dt=dt,quadrature=self.quadrature,period_s=float(self.period),
            last_time_s=t,requested_end_s=float(time[-1]),steps=len(ts)-1,retries=retries,
            energy_rejections=energy_rejections,energy_tolerance=energy_tolerance,
            top_positive_mm=float(max(U[:,-2])*1000),mid_positive_mm=float(max(U[:,self.elements])*1000),
            top_abs_mm=float(max(abs(U[:,-2]))*1000),mid_abs_mm=float(max(abs(U[:,self.elements]))*1000),
            max_curvature_1_m=max(maxk),max_scaled_equilibrium_residual_N=max(residuals),
            energy_balance_relative_error=float(max(abs(E-W))/max(max(abs(W)),1e-12)),
            integrated_safety_status='NOT_VALIDATED',
            limitations=['M5 monotonic envelope; conservative unloading, no hysteretic damage',
                        'Euler-Bernoulli small deflection; no shear, bond slip or support flexibility',
                        'Local softening: displacement and curvature mesh convergence required separately'])
        return dict(time=np.array(ts),dof=U,velocity=np.array(vs),acceleration=np.array(acc),
                    work=W,energy=E,metrics=metrics)
