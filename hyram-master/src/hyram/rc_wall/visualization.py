"""Final figures from successful calculation objects; no synthetic histories."""
from pathlib import Path
import json
import math

import numpy as np
from .reporting import branch_critical_summary, response_extrema
from .history_storage import all_finite
from .plot_window import response_viewport


def export_final_figures(*, pipeline_result, m3_result, material_limits,
                         output_directory, calculation_label=None,
                         load_result=None, integration_segments=None):
    """Export actual individual results and dashboard, or refuse incomplete runs.

    material_limits is the exact M7Configuration used for this calculation.
    Steel follows a fixed critical fiber; concrete shows compression envelope.
    load_result optionally supplies the actual M1 sweep and M2 objects.
    integration_segments must be supplied to export the M5->M6 backbone.
    """
    m5, m6, m7 = pipeline_result.m5, pipeline_result.m6, pipeline_result.m7
    if (pipeline_result.status != "PASS" or any(
            x is None or x.status != "OK" for x in (m3_result, m5, m6, m7))):
        raise ValueError("END_TO_END_NOT_COMPLETE")
    audit = getattr(pipeline_result, "response_convergence", None)
    if audit is None or audit.status != "PASS":
        raise ValueError("RESPONSE_CONVERGENCE_NOT_VERIFIED")
    if (not m6.can_run_m7 or not m6.post_pulse_peak_captured
            or m6.free_response_end_time_s <= m6.pressure_end_time_s):
        raise ValueError("FREE_RESPONSE_PEAK_NOT_CAPTURED")
    time = np.asarray(m6.time_s, dtype=float)
    u = np.asarray(m6.displacement_m, dtype=float)
    summary = getattr(m6, "material_assessment_summary", None)
    strains = (None if summary is not None else
               np.asarray(m6.material_strain, dtype=float))
    if (time.ndim != 1 or len(time) < 3 or u.shape != time.shape
            or np.any(np.diff(time) <= 0) or not np.isfinite(u).all()
            or not np.isfinite(time).all()):
        raise ValueError("INVALID_CALCULATION_HISTORY")
    if summary is None and (not all_finite(strains)
            or strains.shape != (len(time), len(m6.section_z_m),
                                  len(m6.material_fiber_ids))):
        raise ValueError("INVALID_CALCULATION_HISTORY")
    peak_index = int(np.argmax(np.abs(u)))
    if not math.isclose(abs(u[peak_index]), m6.u_max_m, rel_tol=1e-10, abs_tol=1e-14):
        raise ValueError("MAXIMUM_RESPONSE_INCONSISTENT")
    theta = np.arctan(u / m6.wall_height_m)
    if not math.isclose(float(np.max(np.abs(theta))), m7.chord_rotation_rad,
                        rel_tol=1e-10, abs_tol=1e-14):
        raise ValueError("ROTATION_RESULT_INCONSISTENT")
    steel = [i for i, kind in enumerate(m6.material_types) if kind == "STEEL"]
    concrete = [i for i, kind in enumerate(m6.material_types) if kind == "CONCRETE"]
    if not steel or not concrete:
        raise ValueError("MATERIAL_HISTORY_REQUIRED")
    # Validate limits before writing any output.
    for i in steel:
        fid = m6.material_fiber_ids[i]
        for limits in (material_limits.steel_yield_strain_by_fiber,
                       material_limits.steel_rupture_strain_by_fiber):
            if not math.isfinite(limits[fid]) or limits[fid] <= 0:
                raise ValueError("MATERIAL_LIMIT_REQUIRED")
    if not material_limits.concrete_ultimate_strain:
        raise ValueError("MATERIAL_LIMIT_REQUIRED")
    if not getattr(m7, "critical_steel_yield", None) or not getattr(m7, "critical_concrete_crushing", None):
        raise ValueError("CRITICAL_MATERIAL_LOCATION_REQUIRED")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.family"] = ["Malgun Gothic", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    time_ms = time * 1000

    def draw(ax, panel):
        if panel == 0:
            p = np.asarray(m3_result.wall_pressure_pa)/1e6
            t_ms = np.asarray(m3_result.time_s)*1000
            j = int(np.argmax(p))
            ax.plot(t_ms, p, color="crimson", label="벽면 반사압력")
            ax.scatter(t_ms[j], p[j], color="crimson")
            ax.annotate(f"최대 {p[j]:.5g} MPa\n피크 시간 {t_ms[j]:.4g} ms",
                        (t_ms[j], p[j]), xytext=(12, -5), textcoords="offset points")
            ax.set(xlabel="국부 펄스 시간 [ms]", ylabel="벽면 압력 [MPa]")
        elif panel == 1:
            # Preserve the M6 interpolation sweep and mark physical limits
            # explicitly; continuation beyond a limit is demand diagnostic,
            # not a post-failure/collapse model.
            response_backbone = m5.resistance_backbone()
            for prefix in ("positive", "negative"):
                ax.plot(getattr(response_backbone, prefix+"_curvature_1_per_m"),
                        np.asarray(getattr(response_backbone, prefix+"_moment_Nm"))/1e3,
                        label=prefix)
                # Never combine legacy cross-direction critical scalars.
                events = branch_critical_summary(m5)[prefix]
                sign = "+" if prefix == "positive" else "−"
                for label in ("cr", "y", "u"):
                    k = events["kappa_"+label+"_1_per_m"]
                    moment = events["M_"+label+"_Nm"]
                    if k is not None and moment is not None:
                        ax.scatter([k], [moment/1e3],
                                   label=f"M{label}{sign}={moment/1e3:.4g} kN m; κ={k:.4g}")
                k_limit = events["kappa_physical_limit_1_per_m"]
                m_limit = events["M_physical_limit_Nm"]
                if k_limit is not None and m_limit is not None:
                    ax.scatter([k_limit], [m_limit/1e3], marker="x",
                               label=f"physical limit{sign}; κ={k_limit:.4g}")
            ax.set(xlabel="Curvature [1/m]", ylabel="Moment [kN m]")
            ax.legend(fontsize=7)
        elif panel == 2:
            ax.plot(time_ms, u*1e3, color="crimson")
            ax.scatter(time_ms[peak_index], u[peak_index]*1e3,
                       label=f"max |u|={m6.u_max_m*1e3:.6g} mm (t={time_ms[peak_index]:.5g} ms)")
            for label, j in (("max signed u", int(np.argmax(u))), ("min signed u", int(np.argmin(u)))):
                ax.scatter(time_ms[j], u[j]*1000,
                           label=f"{label}={u[j]*1000:.5g} mm; t={time_ms[j]:.5g} ms", marker="x")
            ax.axvline(m6.pressure_end_time_s*1000, linestyle=":", label="하중 수치 절단 시점")
            ax.set(xlabel="시간 [ms] (자유응답 포함)", ylabel="변위 [mm]")
            ax.legend(fontsize=7)
        elif panel == 3:
            # Steel is a fixed fiber; concrete is the spatial compression envelope.
            sy = m7.critical_steel_yield
            sr = getattr(m7, "critical_steel_rupture", None) or sy
            cc = m7.critical_concrete_crushing
            sf = m6.material_fiber_ids.index(sy["fiber_id"])
            sz = m6.section_z_m.index(sy["section_z_m"])
            fid = m6.material_fiber_ids[sf]
            from .material_history_view import (
                concrete_compression_history,
                critical_steel_strain_history)
            steel_trace = critical_steel_strain_history(m6, sy)*1000
            rupture_trace = critical_steel_strain_history(m6, sr)*1000
            concrete_trace = concrete_compression_history(m6)[0]*1000
            ax.plot(time_ms, steel_trace, color="blue", label=f"철근 {fid}, z={m6.section_z_m[sz]:g} m")
            if (sr["fiber_id"], sr["section_z_m"]) != (sy["fiber_id"], sy["section_z_m"]):
                ax.plot(time_ms, rupture_trace, "--", color="darkorange",
                        label=f"파단 검토 철근 {sr['fiber_id']}, z={sr['section_z_m']:g} m")
            ax.plot(time_ms, concrete_trace, "--", color="crimson", label="콘크리트 전체 위치의 압축 envelope")
            ey = material_limits.steel_yield_strain_by_fiber[fid]*1000
            ecu = material_limits.concrete_ultimate_strain*1000
            er = material_limits.steel_rupture_strain_by_fiber[sr["fiber_id"]]*1000
            ax.axhline(ey, color="black", linestyle="--", label=f"철근 인장 항복 {ey:.5g}")
            ax.axhline(-ey, color="black", linestyle=":", label="철근 압축 항복")
            ax.axhline(-ecu, color="crimson", linestyle=":", label=f"콘크리트 압축 한계 {-ecu:.5g}")
            extent = max(float(np.max(np.abs(steel_trace))),
                         float(np.max(np.abs(rupture_trace))),
                         float(np.max(np.abs(concrete_trace))), ey, ecu)
            if er <= extent*1.2:
                ax.axhline(er, color="darkorange", linestyle=":",
                           label=f"철근 인장 파단 한계 +{er:.5g}")
            else:
                ax.text(.02, .98, f"철근 인장 파단 한계: +{er:.5g} ×10⁻³ (표시 범위 밖)",
                        transform=ax.transAxes, va="top", fontsize=8)
            ax.set(xlabel="시간 [ms]", ylabel="변형률 [×10⁻³]", ylim=(-extent*1.3, extent*1.3))
            ax.legend(fontsize=6)
        elif panel == 4:
            ax.plot(time_ms, np.degrees(theta), color="darkgreen")
            j = int(np.argmax(np.abs(theta)))
            ax.scatter(time_ms[j], np.degrees(theta[j]),
                       label=f"max |theta|={m7.chord_rotation_deg:.6g} deg")
            ax.set(xlabel="시간 [ms]", ylabel="Chord/response 회전각 [deg]")
            ax.legend(fontsize=7)
        else:
            fields = ("status", "damage_label", "governing_mode",
                      "steel_yield", "steel_yield_utilization",
                      "steel_rupture", "steel_rupture_utilization",
                      "concrete_crushing", "concrete_crushing_utilization",
                      "diagonal_tension_failure", "U_DT", "direct_shear_failure", "U_DS", "ductility_mu")
            labels = {"status": "계산 상태", "damage_label": "PDC 회전각 구간 (조건부)",
                      "governing_mode": "구간 결정 기준", "steel_yield": "철근 항복",
                      "steel_rupture": "철근 파단", "concrete_crushing": "콘크리트 압괴",
                      "diagonal_tension_failure": "사인장 전단 한계 초과",
                      "direct_shear_failure": "직접전단 한계 초과",
                      "ductility_mu": "연성비 (진단값)"}
            ax.axis("off")
            def display(value):
                if isinstance(value, bool):
                    return "한계 도달" if value else "한계 미도달"
                return f"{value:.6g}" if isinstance(value, float) else str(value)
            ax.table(cellText=[[labels.get(key, key), display(getattr(m7, key))] for key in fields],
                     colLabels=["M7 result", "Calculated value"], loc="center")
        ax.set_title(titles[panel])
        if panel in (2,3,4):
            response_viewport(ax,time_ms[-1])
        if panel != 5:
            ax.grid(alpha=.25)

    titles = ("M3 벽면 반사압력 시간이력", "M5 RC 단면 모멘트–곡률", "M6 벽체 변위응답",
              "M6 주요 재료 변형률 시간이력", "M6/M7 응답 회전각", "M7 판정 요약")
    names = ("m3_wall_pressure", "m5_moment_curvature", "m6_displacement",
             "material_strains", "response_rotation", "m7_summary")
    directory = Path(output_directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, name in enumerate(names):
        fig, ax = plt.subplots(figsize=(10, 6), constrained_layout=True)
        try:
            draw(ax, i)
            if calculation_label:
                fig.suptitle(calculation_label, fontsize=9)
            path = directory / (name+".png")
            fig.savefig(path, dpi=180)
            paths.append(str(path.resolve()))
        finally:
            plt.close(fig)
    # Keep verification plots above; final dashboard contains only M3/M6/M7.
    from .result_dashboard import export_dashboard
    paths.extend(export_dashboard(m3_result, m6, m7, material_limits,
                                  directory, calculation_label))

    if integration_segments is not None:
        # Static backbone queries M5 M-kappa. Chronological path is NOT hysteresis.
        backbone = m5.resistance_backbone()
        sample_u = np.linspace(float(np.min(u)), float(np.max(u)), 401)
        sample_r = [backbone.generalized_resistance_N(displacement_m=float(value),
                    height_m=m6.wall_height_m, integration_segments=integration_segments) for value in sample_u]
        for name, x, y, title in (
            ("result_M6_resistance_backbone", sample_u, sample_r,
             "M5→M6 R(u): M–κ integration (response displacement range)"),
            ("result_M6_response_path", u, m6.resistance_N,
             "M6 chronological (u(t), R(t)); not a hysteresis model")):
            fig, ax = plt.subplots(figsize=(10, 6), constrained_layout=True)
            try:
                ax.plot(np.asarray(x)*1000, np.asarray(y)/1000)
                ax.set(xlabel="Generalized displacement [mm]", ylabel="Generalized resistance [kN]", title=title)
                ax.grid(alpha=.25)
                path = directory / (name + ".png")
                fig.savefig(path, dpi=180)
                paths.append(str(path.resolve()))
            finally:
                plt.close(fig)
    if load_result is not None:
        if load_result.status != "OK" or load_result.m2.status != "OK":
            raise ValueError("LOAD_RESULT_NOT_COMPLETE")
        if list(load_result.m3.time_s) != list(m3_result.time_s) or list(load_result.m3.wall_pressure_pa) != list(m3_result.wall_pressure_pa):
            raise ValueError("LOAD_RESULT_MISMATCH")
        fig, ax = plt.subplots(figsize=(10, 6), constrained_layout=True)
        try:
            ax.plot(np.asarray(load_result.m2.time_s)*1000,
                    np.asarray(load_result.m2.incident_pressure_pa)/1000)
            ax.set(xlabel="Local pulse time [ms], not arrival time", ylabel="Incident pressure [kPa]",
                   title="M2 Duvall history from M1 peak / positive impulse")
            ax.grid(alpha=.25)
            path = directory / "result_M2_incident_pressure.png"
            fig.savefig(path, dpi=180)
            paths.append(str(path.resolve()))
        finally:
            plt.close(fig)
        from .pipeline import write_distance_sweep_plot
        path = write_distance_sweep_plot(load_result.m1_distance_sweep, directory, "result_M1")
        if path:
            paths.append(str(Path(path).resolve()))
    manifest = {"status": "COMPLETE", "png_files": paths,
                "layout": "individual_figures_and_dashboard",
                "calculation_label": calculation_label,
                "directional_critical_summary": branch_critical_summary(m5),
                "response_extrema": response_extrema(m6),
                "backbone_integration_segments": integration_segments,
                "backbone_plot_scope": "M5 M-kappa queried over actual response displacement range",
                "load_figures_provided": load_result is not None,
                "u_max_m": m6.u_max_m, "pressure_end_time_s": m6.pressure_end_time_s,
                "free_response_end_time_s": m6.free_response_end_time_s,
                "material_state_axes": list(m6.material_state_axes),
                "model_versions": [x.model_version for x in (m3_result, m5, m6, m7)],
                "limits_config_version": material_limits.config_version}
    (directory / "calculation_manifest.json").write_text(
        json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8")
    return tuple(paths)
