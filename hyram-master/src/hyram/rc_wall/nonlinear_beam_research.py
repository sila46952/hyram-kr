"""Unvalidated spatial beam diagnostic using a supplied M-kappa envelope.

This is NOT the GUI wall solver and does not return safety/damage classes.
Small-displacement Euler-Bernoulli elements, consistent mass, two-point
section quadrature and Newmark average acceleration are used. The envelope
is single-valued: unloading retraces it (no plastic dissipation). Softening
has no longitudinal regularization. Both mesh and time refinement are needed.
"""
from dataclasses import dataclass
import numpy as np
from scipy.linalg import eigh


@dataclass(frozen=True)
class MomentTable:
    curvature: np.ndarray
    moment: np.ndarray

    def __post_init__(self):
        k = np.array(self.curvature, dtype=float, copy=True)
        m = np.array(self.moment, dtype=float, copy=True)
        if (k.ndim != 1 or k.size < 3 or k.shape != m.shape
                or not np.isfinite(k).all() or not np.isfinite(m).all()
                or not np.all(np.diff(k) > 0) or not k[0] < 0 < k[-1]):
            raise ValueError('Ordered finite signed section table required')
        if abs(np.interp(0., k, m)) > 1e-8:
            raise ValueError('The unloaded section must have zero moment')
        k.setflags(write=False); m.setflags(write=False)
        object.__setattr__(self, 'curvature', k)
        object.__setattr__(self, 'moment', m)

    def evaluate(self, k):
        k = np.asarray(k, dtype=float)
        if not np.isfinite(k).all() or np.any(k < self.curvature[0]) or np.any(k > self.curvature[-1]):
            raise ValueError('SECTION_TABLE_DOMAIN_EXCEEDED')
        j = np.clip(np.searchsorted(self.curvature, k, side='right')-1, 0, len(self.curvature)-2)
        slope = np.diff(self.moment)[j] / np.diff(self.curvature)[j]
        return self.moment[j] + slope*(k-self.curvature[j]), slope


def shape(s, length):
    return np.array([1-3*s*s+2*s**3, length*(s-2*s*s+s**3),
                     3*s*s-2*s**3, length*(-s*s+s**3)])


def curvature_shape(s, length):
    return np.array([(-6+12*s)/length**2, (-4+6*s)/length,
                     (6-12*s)/length**2, (-2+6*s)/length])


class Beam:
    """Boundary conditions are explicit fixed DOF indices, not guessed."""
    def __init__(self, nodes, fixed_dofs, line_mass, width, table, load_patch=None):
        self.nodes = np.asarray(nodes, float)
        if (self.nodes.ndim != 1 or len(self.nodes)<3 or not np.isfinite(self.nodes).all()
                or not np.all(np.diff(self.nodes)>0) or not np.isfinite(line_mass)
                or line_mass<=0 or not np.isfinite(width) or width<=0):
            raise ValueError('Invalid beam geometry, mass or width')
        nd = 2*len(self.nodes)
        fixed = np.asarray(fixed_dofs)
        if (fixed.ndim != 1 or len(fixed)<2 or not np.issubdtype(fixed.dtype, np.integer)
                or np.any(fixed<0) or np.any(fixed>=nd) or len(set(fixed))!=len(fixed)):
            raise ValueError('Invalid constrained DOFs')
        self.free = np.setdiff1d(np.arange(nd), fixed)
        self.table = table
        mass = np.zeros((nd,nd)); force = np.zeros(nd); rows=[]; weights=[]; points=[]
        a,b = load_patch if load_patch is not None else (self.nodes[0],self.nodes[-1])
        if not self.nodes[0] <= a < b <= self.nodes[-1]:
            raise ValueError('Invalid pressure patch')
        for e,L in enumerate(np.diff(self.nodes)):
            ids=np.arange(2*e,2*e+4)
            mass[np.ix_(ids,ids)] += line_mass*L/420*np.array([
                [156,22*L,54,-13*L],[22*L,4*L*L,13*L,-3*L*L],
                [54,13*L,156,-22*L],[-13*L,-3*L*L,-22*L,4*L*L]])
            for xi in [-1/np.sqrt(3),1/np.sqrt(3)]:
                s=(xi+1)/2; row=np.zeros(nd); row[ids]=curvature_shape(s,L)
                rows.append(row); weights.append(L/2); points.append(self.nodes[e]+s*L)
            lo=max(a,self.nodes[e]); hi=min(b,self.nodes[e+1])
            if hi>lo:
                for xi,w in zip(*np.polynomial.legendre.leggauss(4)):
                    z=(lo+hi)/2+xi*(hi-lo)/2
                    force[ids] += width*w*(hi-lo)/2*shape((z-self.nodes[e])/L,L)
        self.mass=mass[np.ix_(self.free,self.free)]
        self.force=force[self.free]
        self.B=np.asarray(rows)[:,self.free]; self.weights=np.asarray(weights)
        self.section_z=np.asarray(points)
        _,K=self.internal(np.zeros(len(self.free)))
        eig=eigh(K,self.mass,eigvals_only=True)
        if eig[0]<=0: raise ValueError('Unstable initial beam/boundary conditions')
        self.first_period=2*np.pi/np.sqrt(eig[0])

    def internal(self,q):
        m,t=self.table.evaluate(self.B@q)
        return self.B.T@(self.weights*m), (self.B.T*(self.weights*t))@self.B

    def sample_matrix(self,locations,curvature=False):
        rows=[]
        for z in locations:
            if not self.nodes[0]<=z<=self.nodes[-1]: raise ValueError('Sample outside beam')
            e=min(np.searchsorted(self.nodes,z,side='right')-1,len(self.nodes)-2)
            L=self.nodes[e+1]-self.nodes[e]; s=(z-self.nodes[e])/L
            row=np.zeros(2*len(self.nodes))
            row[2*e:2*e+4]=(curvature_shape if curvature else shape)(s,L)
            rows.append(row[self.free])
        return np.asarray(rows)

    def solve(self,time,pressure,max_iterations=50,tolerance_N=1e-5):
        t=np.asarray(time,float); p=np.asarray(pressure,float)
        if (t.ndim!=1 or len(t)<2 or t.shape!=p.shape or not np.isfinite(t).all()
                or not np.isfinite(p).all() or not np.all(np.diff(t)>0)):
            raise ValueError('Finite ordered matching load history required')
        n=len(self.free); q=np.zeros(n); v=q.copy()
        acc=np.linalg.solve(self.mass,self.force*p[0])
        hist=np.zeros((len(t),n)); maxres=0.; iterations=0
        def failure(message, i):
            error=RuntimeError(message)
            error.partial=dict(time=t[:i].copy(),displacement=hist[:i].copy(),
                               section_curvature=hist[:i]@self.B.T,
                               first_period_s=self.first_period)
            return error
        for i,dt in enumerate(np.diff(t),1):
            predictor=q+dt*v+dt*dt/4*acc
            # The last converged state is in the table domain; an extrapolated
            # displacement predictor need not be. Newton handles the motion.
            qnew=q.copy()
            A=4/dt**2*self.mass; f=self.force*p[i]
            for j in range(max_iterations):
                r,K=self.internal(qnew)
                residual=A@(qnew-predictor)+r-f
                res=float(np.max(np.abs(residual)))
                if res<=tolerance_N+1e-10*np.max(np.abs(f)): break
                delta=np.linalg.solve(A+K,residual)
                # A full Newton step can leave the section table during an
                # iteration even if the equilibrium solution is in range.
                # Backtrack on equilibrium residual; never clamp curvature.
                for scale in 2.**-np.arange(18):
                    trial=qnew-scale*delta
                    try:
                        rt,_=self.internal(trial)
                    except ValueError:
                        continue
                    trial_res=float(np.max(np.abs(A@(trial-predictor)+rt-f)))
                    if trial_res<res:
                        qnew=trial
                        break
                else:
                    raise failure(f'NEWTON_LINE_SEARCH_FAILED step={i} time={t[i]:.9g} residual={res:.9g}',i)
            else:
                raise failure(f'NEWTON_NOT_CONVERGED step={i} time={t[i]:.9g} residual={res}',i)
            anew=4/dt**2*(qnew-predictor)
            v += dt/2*(acc+anew); acc=anew; q=qnew
            hist[i]=q; maxres=max(maxres,res); iterations=max(iterations,j+1)
        return dict(time=t,displacement=hist,section_curvature=hist@self.B.T,
                    max_residual_N=maxres,max_iterations=iterations,first_period_s=self.first_period)
