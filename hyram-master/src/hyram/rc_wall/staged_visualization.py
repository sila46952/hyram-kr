"""Publish completed numerical stages without claiming a final M7 result."""
import json
from pathlib import Path
import numpy as np
from .plot_window import response_viewport


def export_completed_stages(directory, m5, m6=None):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    audit = {}

    def save(fig, name):
        path = directory/name
        temporary = path.with_suffix('.tmp.png')
        fig.tight_layout()
        fig.savefig(temporary, dpi=150)
        plt.close(fig)
        temporary.replace(path)
        paths.append(str(path.resolve()))

    ultimate_status = getattr(m5, 'ultimate_status', None)
    if ultimate_status == 'ESTABLISHED':
        plotted = m5.resistance_backbone()
        curve_scope = 'FINITE_SWEEP_RESPONSE_BACKBONE_WITH_PHYSICAL_LIMIT_METADATA'
        title = 'M5 section response with established physical-limit metadata — M7 pending'
    else:
        plotted = m5.diagnostic_scan_backbone()
        curve_scope = 'FINITE_SWEEP_DIAGNOSTIC_NOT_PHYSICAL_ULTIMATE'
        title = 'M5 finite-sweep diagnostic only — physical ultimate not established'
    fig, ax = plt.subplots(figsize=(8, 4))
    for direction in ('positive', 'negative'):
        k = np.asarray(getattr(plotted, direction+'_curvature_1_per_m'))
        moment = np.asarray(getattr(plotted, direction+'_moment_Nm'))
        ax.plot(k, moment/1000, label=direction)
    ax.set(xlabel='Curvature [1/m]', ylabel='Moment [kN m]',
           title=title)
    ax.legend(); ax.grid(alpha=.25)
    save(fig, 'stage_M5_moment_curvature.png')
    if m6 is not None:
        t = np.asarray(m6.time_s)*1000
        u = np.asarray(m6.displacement_m)
        if not m6.post_pulse_peak_captured:
            raise ValueError('FREE_RESPONSE_PEAK_NOT_CAPTURED')
        for name, values, unit in (
            ('displacement', u*1000, 'Top displacement [mm]'),
            ('rotation', np.degrees(np.arctan(u/m6.wall_height_m)), 'Chord rotation [deg]')):
            j = int(np.argmax(np.abs(values)))
            fig, ax = plt.subplots(figsize=(8, 4))
            ax.plot(t, values)
            ax.scatter(t[j], values[j], label=f'Full-history max abs={abs(values[j]):.7g}; t={t[j]:.7g} ms')
            ax.axvline(m6.pressure_end_time_s*1000, linestyle=':', label='Load cutoff')
            ax.set(xlabel='Time [ms], including free response', ylabel=unit,
                   title='M6 converged response — material assessment / M7 pending')
            ax.legend(); ax.grid(alpha=.25)
            response_viewport(ax, t[-1])
            audit[name] = {'maximum_absolute': float(abs(values[j])), 'peak_time_ms': float(t[j])}
            save(fig, f'stage_M6_{name}.png')
    audit['m5'] = {
        'ultimate_status': ultimate_status,
        'curve_scope': curve_scope,
        'M_peak_scan_Nm': getattr(m5, 'M_peak_scan_Nm', None),
        'kappa_peak_scan_1_per_m': getattr(
            m5, 'kappa_peak_scan_1_per_m', None),
    }
    payload = {'status': 'RUNNING', 'completed_stage': 'M6' if m6 is not None else 'M5',
               'visualization_files': paths, 'figure_values': audit}
    temporary = directory/'staged_summary.json.tmp'
    temporary.write_text(json.dumps(payload, indent=2), encoding='utf-8')
    temporary.replace(directory/'staged_summary.json')
    return payload
