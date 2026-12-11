"""External HyRAM+ BST -> M1 result processing -> M2 -> M3 load.

M5 calls M4 for section stresses; M3 load and M5 M-kappa-based resistance
meet in M6. M7 evaluates response limits, not a new dynamic solution.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

from .hyram_adapter import evaluate_m1_from_hyram_bst_model
from .hyram_adapter import evaluate_m1_distance_sweep_from_hyram_bst_model
from .m2 import generate_from_m1
from .m3 import evaluate_from_m2
from .m5 import M5_RESULT_VERSION, SectionStateProvider, generate_moment_curvature
from .m6 import evaluate_from_m3_m5
from .m7 import evaluate_m7


PIPELINE_MODEL_VERSION = "HyRAM-KR M1-M7 pipeline 1.1"


def write_load_history_plot(result, output_dir, filename_prefix="rc_wall"):
    """Write the M2 incident/M3 reflected pressure history for the result view."""
    if result.status != "OK" or result.m2 is None or result.m3 is None:
        return None
    if output_dir is None:
        return None
    import matplotlib.pyplot as plt

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{filename_prefix}_pressure_time_history.png"
    fig, ax = plt.subplots(figsize=(8.5, 4.8), constrained_layout=True)
    time = result.m2.time_s
    ax.plot(time, [value / 1000.0 for value in result.m2.incident_pressure_pa],
            label="Incident pressure $p_i(t)$", color="#1479c9", linewidth=2.0)
    ax.plot(time, [value / 1000.0 for value in result.m3.reflected_pressure_pa],
            label="Reflected wall pressure $p_r(t)$", color="#d95f02", linewidth=2.0)
    ax.set_xlabel("Local pulse time (s), not blast arrival time")
    ax.set_ylabel("Pressure (kPa)")
    ax.set_title(f"Wall pressure-time history (d={result.m1.evaluation_distance_m:g} m)")
    ax.grid(True, alpha=0.25)
    ax.legend()
    fig.savefig(path, dpi=160)
    plt.close(fig)
    return str(path)


def write_distance_sweep_plot(sweep_results, output_dir, filename_prefix="rc_wall"):
    """Write graph 1: HyRAM+ BST incident peak/impulse versus distance."""
    if not sweep_results or output_dir is None:
        return None
    if any(getattr(item, "status", None) != "OK" for item in sweep_results):
        return None
    import matplotlib.pyplot as plt

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    path = output / f"{filename_prefix}_pressure_impulse_distance.png"
    distance = [item.evaluation_distance_m for item in sweep_results]
    pressure = [item.incident_peak_pa / 1000.0 for item in sweep_results]
    impulse = [item.positive_impulse_pa_s for item in sweep_results]
    fig, axes = plt.subplots(2, 1, figsize=(8.5, 6.0), sharex=True,
                             constrained_layout=True)
    axes[0].plot(distance, pressure, marker="o", color="#1479c9",
                 linewidth=2.0, label="Incident peak pressure")
    axes[0].set_ylabel("Pso (kPa)")
    axes[0].grid(True, alpha=0.25)
    axes[0].legend()
    axes[1].plot(distance, impulse, marker="o", color="#d95f02",
                 linewidth=2.0, label="Positive impulse")
    axes[1].set_xlabel("Distance from explosion origin, z (m)")
    axes[1].set_ylabel("I+ (Pa s)")
    axes[1].grid(True, alpha=0.25)
    axes[1].legend()
    fig.suptitle("HyRAM+ BST free-field incident load versus distance")
    fig.savefig(path, dpi=160)
    plt.close(fig)
    return str(path)


@dataclass(frozen=True)
class RCWallPipelineResult:
    status: str
    completed_stage: str | None = None
    m1: object | None = None
    m1_distance_sweep: object | None = None
    m2: object | None = None
    m3: object | None = None
    m5: object | None = None
    m6: object | None = None
    m7: object | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)
    error_code: str | None = None
    model_version: str = PIPELINE_MODEL_VERSION

    def to_dict(self):
        def convert(value):
            if value is None:
                return None
            method = getattr(value, "to_dict", None)
            return method() if callable(method) else value
        result = asdict(self)
        for key in ("m1", "m2", "m3", "m5", "m6", "m7"):
            result[key] = convert(getattr(self, key))
        result["m1_distance_sweep"] = (
            [convert(item) for item in self.m1_distance_sweep]
            if self.m1_distance_sweep is not None else None)
        return result


def _failed(stage, result, **completed):
    return RCWallPipelineResult(
        status=getattr(result, "status", "INVALID_INPUT"),
        completed_stage=stage,
        warnings=tuple(getattr(result, "warnings", ()) or ()),
        error_code=getattr(result, "error_code", None),
        **completed,
    )


def run_load_chain_from_hyram_bst_model(*, bst_model, wall_distance_m,
                                        wall_width_m, wall_height_m,
                                        shape_ratio_r, m2_time_step_s,
                                        direction=(1.0, 0.0, 0.0),
                                        distance_sweep_m=None,
                                        fixed_duvall_amplitude=False):
    """Run the directly connected HyRAM+ BST -> M1 -> M2 -> M3 chain."""
    m1 = evaluate_m1_from_hyram_bst_model(
        bst_model, wall_distance_m=wall_distance_m, direction=direction)
    if m1.status != "OK":
        return _failed("M1", m1, m1=m1)
    m2 = generate_from_m1(
        m1, shape_ratio_r=shape_ratio_r, time_step_s=m2_time_step_s,
        fixed_duvall_amplitude=fixed_duvall_amplitude)
    if m2.status != "OK":
        return _failed("M2", m2, m1=m1, m2=m2)
    m3 = evaluate_from_m2(
        m2, ambient_pressure_pa=m1.ambient_pressure_pa,
        wall_width_m=wall_width_m, wall_height_m=wall_height_m)
    if m3.status != "OK":
        return _failed("M3", m3, m1=m1, m2=m2, m3=m3)
    sweep = None
    if distance_sweep_m is not None:
        sweep = evaluate_m1_distance_sweep_from_hyram_bst_model(
            bst_model, distance_sweep_m, direction=direction)
    return RCWallPipelineResult(
        status="OK", completed_stage="M3", m1=m1, m2=m2, m3=m3,
        m1_distance_sweep=sweep)


def run_full_pipeline_from_hyram_bst_model(
        *, bst_model, wall_distance_m, wall_width_m, wall_height_m,
        shape_ratio_r, m2_time_step_s, section, material_model,
        strain_rate_provider, m5_config, mass_distribution, damping_ratio,
        m6_config, m7_config, pdc_database, damage_policy,
        direction=(1.0, 0.0, 0.0), N_target_N=0.0,
        initial_displacement_m=0.0, initial_velocity_m_s=0.0):
    """Run one configured case without inventing any material or policy value."""
    load = run_load_chain_from_hyram_bst_model(
        bst_model=bst_model, wall_distance_m=wall_distance_m,
        wall_width_m=wall_width_m, wall_height_m=wall_height_m,
        shape_ratio_r=shape_ratio_r, m2_time_step_s=m2_time_step_s,
        direction=direction)
    if load.status != "OK":
        return load

    m5 = generate_moment_curvature(
        section=section, material_model=material_model,
        strain_rate_provider=strain_rate_provider, config=m5_config,
        N_target_N=N_target_N)
    if m5.status != "OK":
        return _failed("M5", m5, m1=load.m1, m2=load.m2,
                       m3=load.m3, m5=m5)
    if getattr(m5, "result_version", None) != M5_RESULT_VERSION:
        return RCWallPipelineResult(
            status="PARTIAL", completed_stage="M5", m1=load.m1,
            m2=load.m2, m3=load.m3, m5=m5,
            warnings=("M5 result contract is absent or obsolete",),
            error_code="M5_RESULT_CONTRACT_MISMATCH")
    if getattr(m5, "ultimate_status", None) != "ESTABLISHED":
        return RCWallPipelineResult(
            status="PARTIAL", completed_stage="M5", m1=load.m1,
            m2=load.m2, m3=load.m3, m5=m5,
            warnings=("M5 physical ultimate is not established in both directions",),
            error_code="M5_PHYSICAL_LIMIT_NOT_ESTABLISHED")

    state_provider = SectionStateProvider(
        section=section, material_model=material_model,
        strain_rate_provider=strain_rate_provider, config=m5_config,
        N_target_N=N_target_N)
    m6 = evaluate_from_m3_m5(
        m3_result=load.m3, m5_result=m5,
        damping_ratio=damping_ratio, t_r_s=load.m2.peak_time_s,
        config=m6_config, mass_distribution=mass_distribution,
        section_state_provider=state_provider,
        initial_displacement_m=initial_displacement_m,
        initial_velocity_m_s=initial_velocity_m_s)
    if m6.status != "OK":
        return _failed("M6", m6, m1=load.m1, m2=load.m2,
                       m3=load.m3, m5=m5, m6=m6)

    m7 = evaluate_m7(
        m5_result=m5, m6_result=m6, config=m7_config,
        pdc_database=pdc_database, damage_policy=damage_policy,
        m3_result=load.m3)
    if m7.status != "OK":
        return _failed("M7", m7, m1=load.m1, m2=load.m2,
                       m3=load.m3, m5=m5, m6=m6, m7=m7)
    return RCWallPipelineResult(
        status="OK", completed_stage="M7", m1=load.m1, m2=load.m2,
        m3=load.m3, m5=m5, m6=m6, m7=m7)
