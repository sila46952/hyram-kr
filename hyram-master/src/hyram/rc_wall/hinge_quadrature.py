"""Positive-weight Radau hinge rule with physical (metre) weights."""
import numpy as np

def hinge_rule(length,hinge_length):
    if not np.isfinite([length,hinge_length]).all() or not 0<4*hinge_length<length:
        raise ValueError('Require 0 < 4 Lp < L')
    a=4*hinge_length;remaining=length-a
    x=np.r_[0.,8*hinge_length/3,(a+length)/2-remaining/(2*np.sqrt(3)),(a+length)/2+remaining/(2*np.sqrt(3))]
    w=np.r_[hinge_length,3*hinge_length,remaining/2,remaining/2]
    return x,w
