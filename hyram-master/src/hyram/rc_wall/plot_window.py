"""Presentation viewport only; never trim arrays used by analysis or extrema."""


def response_viewport(ax, end_time_ms):
    ax.set_xlim(0.0, 60.0)
    ax.set_xlabel(f'Time [ms] — view 0–60 ms\nExtrema / assessment: full history (0–{end_time_ms:.5g} ms)')
