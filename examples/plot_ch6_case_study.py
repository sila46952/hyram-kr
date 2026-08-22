from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results"
DATA = json.loads((OUT / "chapter6_case_study_results.json").read_text(encoding="utf-8"))

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 9,
        "axes.titlesize": 10,
        "axes.labelsize": 9,
        "xtick.labelsize": 8,
        "ytick.labelsize": 8,
        "legend.fontsize": 8,
        "axes.linewidth": 0.8,
        "figure.dpi": 160,
        "savefig.dpi": 600,
    }
)

BLUE = "#2F6690"
ORANGE = "#D97706"
GREEN = "#4C956C"
RED = "#B23A48"
GRAY = "#6B7280"


def finish(fig: plt.Figure, name: str) -> None:
    fig.savefig(OUT / name, dpi=600, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# Figure 5: equipment contribution to total leak and explosion frequencies.
freq = DATA["equipment_frequency_700bar"]
keys = ["compressor", "storage", "dispenser", "vehicle"]
labels = ["Compressor", "Storage", "Dispenser", "Vehicle"]
leak = [freq[k]["leak_contribution_pct"] for k in keys]
expl = [freq[k]["explosion_contribution_pct"] for k in keys]
x = np.arange(len(keys))
w = 0.34

fig, ax = plt.subplots(figsize=(6.5, 3.7))
b1 = ax.bar(x - w / 2, leak, w, color=BLUE, label="Leak frequency")
b2 = ax.bar(x + w / 2, expl, w, color=ORANGE, label="Explosion frequency")
ax.set_ylabel("Contribution to station total (%)")
ax.set_xticks(x, labels)
ax.set_ylim(0, 96)
ax.grid(axis="y", color="#D1D5DB", linewidth=0.6, alpha=0.8)
ax.set_axisbelow(True)
ax.legend(frameon=False, ncol=2, loc="upper right")
for bars in (b1, b2):
    for bar in bars:
        value = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            value + 1.2,
            f"{value:.1f}",
            ha="center",
            va="bottom",
            fontsize=8,
        )
fig.tight_layout()
finish(fig, "fig5_equipment_frequency_contributions_en_600dpi.png")


# Figure 6: leak-size-dependent loading and structural classification.
struct = DATA["equipment_structural_700bar"]["compressor"]
leak_size = np.array([row["leak_size_pct"] for row in struct])
incident = np.array([row["incident_overpressure_kpa"] for row in struct])
reflected = np.array([row["reflected_overpressure_kpa"] for row in struct])
rotation = np.array([row["rotation_deg"] for row in struct])
censored_rotation = np.minimum(rotation, 5.0)
states = [row["damage_key"] for row in struct]
state_labels = {
    "intact": "No damage",
    "cracked": "Cracking",
    "partial": "Partial failure",
    "collapsed": "Collapse criterion exceeded",
}

fig, axes = plt.subplots(1, 2, figsize=(8.2, 3.7))
ax = axes[0]
ax.plot(leak_size, incident, "o-", color=BLUE, linewidth=1.6, label="Incident")
ax.plot(leak_size, reflected, "s-", color=ORANGE, linewidth=1.6, label="Reflected")
ax.set_xscale("log")
ax.set_yscale("log")
ax.set_xlabel("Leak area (% of pipe flow area)")
ax.set_ylabel("Peak overpressure (kPa)")
ax.set_title("(a) Overpressure")
ax.grid(True, which="both", color="#D1D5DB", linewidth=0.5, alpha=0.8)
ax.legend(frameon=False)

ax = axes[1]
ax.axhspan(0, 2, color=GREEN, alpha=0.10)
ax.axhspan(2, 5, color=ORANGE, alpha=0.10)
ax.axhline(2, color=ORANGE, linestyle="-.", linewidth=1.1, label="Partial-failure boundary (2°)")
ax.axhline(5, color=RED, linestyle="-", linewidth=1.2, label="Collapse boundary (5°)")
for i, (size, value, raw, state) in enumerate(zip(leak_size, censored_rotation, rotation, states)):
    marker = "^" if raw >= 5.0 else "o"
    color = RED if raw >= 5.0 else BLUE
    ax.plot(size, value, marker=marker, color=color, markersize=6)
    label = "≥5°" if raw >= 5.0 else f"{value:.3f}°"
    ax.annotate(label, (size, value), xytext=(0, 7), textcoords="offset points", ha="center", fontsize=7)
ax.plot(leak_size, censored_rotation, color=BLUE, linewidth=1.2, alpha=0.8)
ax.set_xscale("log")
ax.set_xlabel("Leak area (% of pipe flow area)")
ax.set_ylabel("Reported support rotation (°)")
ax.set_ylim(0, 5.7)
ax.set_title("(b) Damage classification")
ax.grid(True, which="both", color="#D1D5DB", linewidth=0.5, alpha=0.8)
ax.legend(frameon=False, loc="upper left", fontsize=7)
fig.tight_layout()
finish(fig, "fig6_leak_size_load_and_damage_en_600dpi.png")


# Figure 7: loading-input sensitivity based on reflected peak overpressure.
pressure = DATA["pressure_comparison"]
distance = DATA["distance_sensitivity_700bar"]
mach = DATA["mach_sensitivity_700bar"]
pipe = DATA["pipe_sensitivity_700bar"]

fig, axes = plt.subplots(2, 2, figsize=(8.2, 6.1))
ax = axes[0, 0]
px = [row["pressure_grade"].replace("bar", " bar") for row in pressure]
py = [row["reflected_overpressure_kpa"] for row in pressure]
bars = ax.bar(px, py, color=[BLUE, ORANGE], width=0.58)
ax.set_ylabel("Reflected overpressure (kPa)")
ax.set_title("(a) Nominal pressure grade")
ax.grid(axis="y", color="#D1D5DB", linewidth=0.5, alpha=0.8)
ax.set_axisbelow(True)
for bar, value in zip(bars, py):
    ax.text(bar.get_x() + bar.get_width() / 2, value * 1.02, f"{value:,.0f}", ha="center", va="bottom", fontsize=8)

ax = axes[0, 1]
dx = [row["distance_m"] for row in distance]
dy = [row["reflected_overpressure_kpa"] for row in distance]
ax.plot(dx, dy, "o-", color=BLUE, linewidth=1.6)
ax.axvline(13, color=GRAY, linestyle="--", linewidth=1.0, label="Reference: 13 m")
ax.set_yscale("log")
ax.set_xlabel("Leak-to-wall distance (m)")
ax.set_ylabel("Reflected overpressure (kPa)")
ax.set_title("(b) Distance")
ax.grid(True, which="both", color="#D1D5DB", linewidth=0.5, alpha=0.8)
ax.legend(frameon=False)

ax = axes[1, 0]
mx = [row["flame_mach_number"] for row in mach]
my = [row["reflected_overpressure_kpa"] for row in mach]
ax.plot(mx, my, "o-", color=ORANGE, linewidth=1.6)
ax.set_yscale("log")
ax.set_xlabel("Flame Mach number")
ax.set_ylabel("Reflected overpressure (kPa)")
ax.set_title("(c) Flame propagation rate")
ax.grid(True, which="both", color="#D1D5DB", linewidth=0.5, alpha=0.8)

ax = axes[1, 1]
ix = [row["pipe_inner_diameter_mm"] for row in pipe]
iy = [row["reflected_overpressure_kpa"] for row in pipe]
ax.plot(ix, iy, "s-", color=GREEN, linewidth=1.6)
ax.set_yscale("log")
ax.set_xlabel("Pipe inner diameter (mm)")
ax.set_ylabel("Reflected overpressure (kPa)")
ax.set_title("(d) Pipe inner diameter")
ax.grid(True, which="both", color="#D1D5DB", linewidth=0.5, alpha=0.8)

fig.tight_layout()
finish(fig, "fig7_loading_input_sensitivity_en_600dpi.png")


# Figure 8: structural-input sensitivity based on ultimate resistance.
thickness = DATA["thickness_sensitivity_700bar"]
rebar = DATA["rebar_sensitivity_700bar"]
fig, axes = plt.subplots(1, 2, figsize=(8.2, 3.7))
ax = axes[0]
tx = [row["wall_thickness_m"] for row in thickness]
ty = [row["ultimate_resistance_kpa"] for row in thickness]
ax.plot(tx, ty, "o-", color=BLUE, linewidth=1.7)
ax.set_xlabel("Wall thickness (m)")
ax.set_ylabel("Ultimate resistance (kPa)")
ax.set_title("(a) Wall thickness")
ax.grid(True, color="#D1D5DB", linewidth=0.5, alpha=0.8)

ax = axes[1]
rx = [row["tensile_rebar_ratio_pct"] for row in rebar]
ry = [row["ultimate_resistance_kpa"] for row in rebar]
ax.plot(rx, ry, "s-", color=ORANGE, linewidth=1.7)
ax.set_xlabel("Tensile reinforcement ratio (%)")
ax.set_ylabel("Ultimate resistance (kPa)")
ax.set_title("(b) Tensile reinforcement ratio")
ax.grid(True, color="#D1D5DB", linewidth=0.5, alpha=0.8)

fig.tight_layout()
finish(fig, "fig8_wall_parameter_sensitivity_en_600dpi.png")

for path in sorted(OUT.glob("fig*_en_600dpi.png")):
    print(path)
