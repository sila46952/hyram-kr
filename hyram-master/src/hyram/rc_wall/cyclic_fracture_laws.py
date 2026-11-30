"""Explicit crack-band laws for ASDConcrete1D; research assumptions, not fitted.

Tensile complete-fracture work = Gt/lch. Compressive post-peak inelastic
work = Gc/lch. Residual stress is zero: no infinite-energy residual plateau.
Gc = 2*Gt*(fc/ft)^2 is the official ASD cyclic example's estimate, not a
measured property of these specimens. Plastic fraction 0.7 is an explicit
hybrid-model assumption and must be included in sensitivity studies.
"""
import numpy as np

def concrete_laws(c,lch,gc_factor=1.,plastic_fraction=.7):
    E,fc,ft,ep,Gt=[c[k] for k in ['E_c_pa','f_cc_pa','f_t_pa','epsilon_cc','G_f_N_per_m']]
    if not all(np.isfinite([E,fc,ft,ep,Gt,lch,gc_factor,plastic_fraction])) or min(E,fc,ft,ep,Gt,lch,gc_factor)<=0 or not 0<=plastic_fraction<=1:
        raise ValueError('Invalid fracture law input')
    if E*ep<=fc:raise ValueError('Compressive peak incompatible with initial modulus')
    Gc=gc_factor*2*Gt*(fc/ft)**2
    et=ft/E;etu=2*Gt/(lch*ft)
    if etu<=et:raise ValueError('Element crack band too large for tensile energy')
    Te=np.array([0.,et,.25*(etu-et)+et,.75*(etu-et)+et,etu,etu*1.01])
    Ts=np.array([0.,ft,.75*ft,.25*ft,0.,0.])
    # Sargin ascending branch, retaining the specified modulus and peak.
    ee=np.linspace(0,ep,21); x=ee/ep;k=E*ep/fc
    ss=fc*(k*x-x*x)/(1+(k-2)*x)
    # Post-peak inelastic strain span; elastic release subtracted explicitly.
    end=ep-fc/E+2*Gc/(lch*fc)
    if end<=ep:raise ValueError('Element crack band too large for compressive energy')
    Ce=np.r_[ee,ep+.5*(end-ep),end,end*1.01]
    Cs=np.r_[ss,.5*fc,0.,0.]
    def damage(e,s):
        inelastic=np.maximum(e-s/E,0.)
        p=plastic_fraction*inelastic
        d=1-np.divide(s,E*(e-p),out=np.ones_like(s),where=e>0)
        d=np.maximum.accumulate(np.clip(d,0.,1.))
        return d
    return dict(Te=Te,Ts=Ts,Td=damage(Te,Ts),Ce=Ce,Cs=Cs,Cd=damage(Ce,Cs),
        Gt=Gt,Gc=Gc,lch=lch,plastic_fraction=plastic_fraction)

def add_concrete(ops,tag,c,lch,numerical_tangent=False,**kw):
    law=concrete_laws(c,lch,**kw)
    args=[]
    for key in ['Te','Ts','Td','Ce','Cs','Cd']:args += ['-'+key,*law[key]]
    # The engine's finite-difference tangent at virgin zero strain interacts
    # with its stress floor. Use its default secant iteration matrix instead;
    # stress integration remains implicit, with equilibrium checked by Newton.
    ops.uniaxialMaterial('ASDConcrete1D',tag,c['E_c_pa'],*args,
        *(['-tangent'] if numerical_tangent else []))
    return law
