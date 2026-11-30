"""Presentation only: actual M3/M6/M7 objects and versioned limits."""
import json
from pathlib import Path
import numpy as np
from .plot_window import response_viewport
from .material_history_view import (
    concrete_compression_history, critical_steel_strain_history)
from .m7 import pdc_2025_conventional_each_face_no_shear_database, damage_level_from_thresholds

def export_dashboard(m3, m6, m7, limits, directory, label=None):
    import matplotlib.pyplot as plt
    t=np.asarray(m6.time_s)*1000; u=np.asarray(m6.displacement_m)*1000
    pt=np.asarray(m3.time_s)*1000; p=np.asarray(m3.wall_pressure_pa)/1e6
    sy=m7.critical_steel_yield; sr=getattr(m7,'critical_steel_rupture',None) or sy; cc=m7.critical_concrete_crushing
    s=critical_steel_strain_history(m6,sy)
    r=critical_steel_strain_history(m6,sr)
    c, concrete_z, concrete_fiber=concrete_compression_history(m6); fid=sy['fiber_id']; rfid=sr['fiber_id']
    ey=limits.steel_yield_strain_by_fiber[fid]; er=limits.steel_rupture_strain_by_fiber[rfid]; ec=limits.concrete_ultimate_strain
    theta=np.degrees(np.arctan(np.asarray(m6.displacement_m)/m6.wall_height_m))
    db=pdc_2025_conventional_each_face_no_shear_database()
    if db.version!=m7.PDC_database_version: raise ValueError('PDC_DATABASE_VERSION_MISMATCH')
    boundaries=db.thresholds_for(m7.RI_percent).rotation_thresholds
    band=damage_level_from_thresholds(float(max(abs(theta))),boundaries,db.boundary_rule)
    if band!=m7.pdc_rotation_damage: raise ValueError('PDC_BAND_MISMATCH')
    fields=('steel_yield_utilization','steel_rupture_utilization','concrete_crushing_utilization','U_DT','U_DS')
    util=np.array([getattr(m7,k) for k in fields])
    if np.isnan(util).any() or (util<0).any():raise ValueError('INVALID_UTILIZATION')
    checks={}
    def check(name,actual,reference):
        if not np.isclose(actual,reference,rtol=1e-10,atol=1e-14):raise ValueError(name+'_MISMATCH')
        checks[name]={'figure_value':float(actual),'object_value':float(reference),'difference':float(actual-reference)}
    check('u_abs_max_m',max(abs(u))/1000,m6.u_max_m)
    check('steel_abs_strain',max(abs(s)),abs(sy['strain']))
    check('steel_max_tensile_strain',max(r),sr['strain'])
    check('concrete_min_strain',min(c),min(0.0,cc['strain']))
    check('rotation_deg',max(abs(theta)),m7.chord_rotation_deg)
    check('steel_yield_ratio',max(abs(s))/ey,m7.steel_yield_utilization)
    check('steel_rupture_ratio',max(0.,max(r))/er,m7.steel_rupture_utilization)
    check('concrete_ratio',max(0.,-min(c))/ec,m7.concrete_crushing_utilization)
    for k,v in zip(fields,util):check(k,v,getattr(m7,k))
    ip=int(np.argmax(p)); iu=int(np.argmax(abs(u))); js=int(np.argmax(abs(s))); jc=int(np.argmin(c))
    check('pressure_peak_pa',p[ip]*1e6,max(m3.wall_pressure_pa))
    check('pressure_peak_time_s',pt[ip]/1000,m3.time_s[ip])
    check('u_abs_peak_time_s',t[iu]/1000,m6.time_s[iu])
    names=('M3_wall_pressure','M6_displacement','M6_steel_strain','M6_concrete_strain','M6_rotation','M7_limit_utilization')
    titles=('① M3 벽면 반사압력','② M6 방호벽 상단 횡변위','③ M6 철근 변형률','④ M6 콘크리트 변형률','⑤ M6/M7 response/chord rotation','⑥ M7 손상한계 이용률')
    end=m6.pressure_end_time_s*1000
    def draw(ax,i):
        if i==0:
            ax.plot(pt,p,color='crimson');ax.scatter(pt[ip],p[ip],color='crimson')
            ax.text(.98,.95,f'최대 {p[ip]:.6g} MPa\nt={pt[ip]:.6g} ms',transform=ax.transAxes,ha='right',va='top')
            ax.axvline(end,ls=':',color='black',label=f'하중 기록 종료 {end:.5g} ms')
            ax.set(xlabel='시간 [ms]',ylabel='벽면 반사압력 [MPa]');ax.legend(fontsize=8,loc='center right')
        elif i==1:
            ax.plot(t,u,color='crimson')
            for text,j in (('최대 양의',int(np.argmax(u))),('최대 음의',int(np.argmin(u))),('최대 절대',iu)):
                value=abs(u[j]) if text=='최대 절대' else u[j]
                ax.scatter(t[j],u[j],label=f'{text}: {value:.6g} mm, t={t[j]:.6g} ms',s=22)
            ax.axvline(end,ls=':',color='black',label=f'하중 종료 {end:.5g} ms')
            ax.set(xlabel='시간 [ms] — free-response 포함',ylabel='상단 횡변위 [mm]');ax.legend(fontsize=7,loc='lower right')
        elif i in (2,3):
            steel=i==2; data=s if steel else c; j=js if steel else jc
            critical=sy if steel else cc
            trace_label=(f"{critical['fiber_id']}, z={critical['section_z_m']:g} m"
                         if steel else '전체 z·콘크리트 fiber의 시간별 압축 최솟값')
            ax.plot(t,data*1000,color='royalblue' if steel else 'crimson',label=trace_label)
            ax.scatter(t[j],data[j]*1000,s=20,label=f"{'max |εs|' if steel else 'min εc'}={abs(data[j]) if steel else data[j]:.6g}")
            if steel:
                if (sr['fiber_id'],sr['section_z_m']) != (sy['fiber_id'],sy['section_z_m']):
                    ax.plot(t,r*1000,'--',color='darkorange',label=f"파단 검토 {rfid}, z={sr['section_z_m']:g} m")
                for sign in (-1,1):
                    ax.axhline(sign*ey*1000,ls='--',color='black',lw=.8,label=f'항복 ±{ey:.6g}' if sign==1 else None)
                ax.axhline(er*1000,ls='--',color='darkorange',lw=.8,label=f'인장 파단 +{er:.6g}')
                ax.text(.02,.97,f'항복 한계 도달: {m7.steel_yield} / 파단 한계 도달: {m7.steel_rupture}',transform=ax.transAxes,va='top',fontsize=8)
                # The inset magnifies actual traces, not smoothed data.
                inset=ax.inset_axes([.57,.55,.40,.30]);inset.plot(t,s*1000,color='royalblue',lw=.7)
                if (sr['fiber_id'],sr['section_z_m']) != (sy['fiber_id'],sy['section_z_m']):
                    inset.plot(t,r*1000,'--',color='darkorange',lw=.7)
                inset.axhline(ey*1000,ls='--',color='black',lw=.6);inset.axhline(-ey*1000,ls='--',color='black',lw=.6)
                inset.set_title('실제 응답 확대 [×10⁻³]',fontsize=7);inset.tick_params(labelsize=6)
                inset.set_xlim(0,60)
            else:
                ax.axhline(-ec*1000,ls='--',color='black',label=f'압축 한계 −{ec:.6g}')
                ax.text(.02,.97,f'압괴 한계 도달/초과: {m7.concrete_crushing}\n공간 envelope: 시간에 따라 지배 fiber가 바뀔 수 있음',transform=ax.transAxes,va='top',fontsize=8)
            ax.set(xlabel='시간 [ms]',ylabel='변형률 [×10⁻³]');ax.legend(fontsize=7,loc='lower right')
        elif i==4:
            ax.plot(t,theta,color='darkgreen',label=f'max |θ|={max(abs(theta)):.6g}°')
            for b in boundaries:
                ax.axhline(b,ls='--',lw=.7,label=f'PDC 경계 ±{b:.5g}°');ax.axhline(-b,ls='--',lw=.7,color='gray')
            ax.set(xlabel='시간 [ms]',ylabel='Response/chord rotation [deg]')
            ax.text(.02,.97,f'조건부 PDC 구간: {m7.damage_label}',transform=ax.transAxes,va='top',fontsize=9)
            ax.legend(fontsize=7,loc='lower right')
        else:
            display=np.where(np.isfinite(util),util,max(1.,max(util[np.isfinite(util)],default=1.))*1.2)
            ax.barh(range(5),display,color=['crimson' if v>=1 else 'seagreen' for v in util])
            ax.set_yticks(range(5),['Steel yield','Steel rupture','Concrete crushing','Diagonal tension','Direct shear']);ax.invert_yaxis()
            ax.axvline(1,color='black',ls='--',label='U=1 한계 도달');ax.set_xlim(0,max(1.2,max(display)*1.65))
            for j,v in enumerate(util):ax.text(display[j]+.03,j,f'{v:.6g} — '+('초과' if v>1 else '도달' if v==1 else '미초과'),va='center',fontsize=8)
            ax.set_xlabel('U = demand / limit');ax.legend(fontsize=8,loc='lower right')
        if i in (1,2,3,4):
            response_viewport(ax,t[-1])
        ax.set_title(titles[i],loc='left',fontsize=12);ax.grid(alpha=.2)
    directory=Path(directory); paths=[]
    footer=('Conditional PDC assessment — not design certification | '
            'U=1: 개별 한계 도달 | 손상 진전·붕괴 예측 아님')
    for i,name in enumerate(names):
        fig,ax=plt.subplots(figsize=(11,6),layout='constrained');draw(ax,i)
        fig.suptitle(label or f'damping ratio={m6.damping_ratio:g}',fontsize=9);fig.supxlabel(footer,fontsize=8)
        path=directory/f'result_{name}.png';fig.savefig(path,dpi=170);plt.close(fig);paths.append(str(path.resolve()))
    fig,axs=plt.subplots(3,2,figsize=(17,16),layout='constrained')
    for i,ax in enumerate(axs.flat):draw(ax,i)
    fig.suptitle('HyRAM-KR — 폭발하중 → 동적응답 → 재료응답 → 손상한계\n'+(label or f'damping ratio={m6.damping_ratio:g}'),fontsize=12)
    fig.supxlabel(footer,fontsize=9);path=directory/'result_dashboard.png';fig.savefig(path,dpi=160);plt.close(fig);paths.append(str(path.resolve()))
    (directory/'dashboard_value_audit.json').write_text(json.dumps({'checks':checks,'PDC_boundaries_deg':list(boundaries),'PDC_band':band,'PDC_label':m7.damage_label,'database_version':db.version,'display_rounding_only':True},indent=2,allow_nan=False),encoding='utf-8')
    return paths
