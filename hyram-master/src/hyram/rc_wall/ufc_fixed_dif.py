"""Versioned FAR bending factors, not a time-varying strain-rate model.

Source: UFC 3-340-02 (5 December 2008), Table 4-1, printed p.1068.
FAR is an explicitly selected design assumption, not inferred from metres.
The table does not supply a concrete tensile material factor: retain TDIF=1.
Shear factors are deliberately NOT exported through this flexural provider.
"""
from dataclasses import dataclass
import math

SOURCE_URL='https://www.wbdg.org/FFC/DOD/UFC/ARCHIVES/ufc_3_340_02.pdf'


@dataclass(frozen=True)
class UFCFarBendingDIF:
    model_version: str='UFC-2008-Table4-1-FAR-BENDING-v1'
    rate_dependent: bool=False

    def _value(self,rate,factor):
        if not math.isfinite(rate):raise ValueError('nonfinite material strain rate')
        return factor

    def steel_yield_dif(self,strain_rate_s_inv):return self._value(strain_rate_s_inv,1.17)
    def steel_ultimate_dif(self,strain_rate_s_inv):return self._value(strain_rate_s_inv,1.05)
    def concrete_compression_dif(self,strain_rate_s_inv):return self._value(strain_rate_s_inv,1.19)
    def concrete_tension_dif(self,strain_rate_s_inv):return self._value(strain_rate_s_inv,1.0)
