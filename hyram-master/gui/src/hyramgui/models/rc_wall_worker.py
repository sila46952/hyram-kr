"""QRA subprocess adapter: unchanged RC modules, actual UI input, compact output."""
import json
import math
import os
import pickle
import sys
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

from hyram.rc_wall.autoconfig import WallDesignInput
from hyram.rc_wall.research_profile import research_wall_configuration, RESEARCH_ASSUMPTIONS
from hyram.rc_wall.response_profile import qra_response_configuration, ASSUMPTIONS
from hyram.rc_wall.integration import run_m4_m7_pipeline, complete_material_assessment
from hyram.rc_wall.reporting import branch_critical_summary, response_extrema, cracking_threshold_summary
from hyram.rc_wall.applicability import structural_applicability


def request_signature(request):
    import hashlib
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode())
    # Refuse checkpoints produced by a different structural implementation.
    import hyram.rc_wall.integration as implementation
    for path in sorted(Path(implementation.__file__).parent.glob('*.py')):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def configuration_from_qra(params):
    from hyram.rc_wall.input_limits import validate_qra_structural_wall_inputs
    validate_qra_structural_wall_inputs(params)
    width = float(params['wall_width'])
    design = WallDesignInput(
        height_m=float(params['wall_height']), thickness_m=float(params['wall_thickness']),
        analysis_width_m=width, width_mode='UNIT_STRIP' if width == 1.0 else 'FULL_WIDTH',
        concrete_fck_pa=float(params['wall_concrete_fc'])*1e6)
    percent=float(params.get('wall_damping_percent',0.0))
    if not math.isfinite(percent) or percent<0:
        raise ValueError('INVALID_INPUT: damping percent must be finite and nonnegative')
    auto=qra_response_configuration(design)
    values=dict(auto.values)
    values['damping_ratio']=percent/100.0
    values['supplemental']=replace(values['supplemental'],damping_ratio=percent/100.0)
    return replace(auto,values=values)


def calculate(request, directory, resume=False):
    load = request['load']
    if load.get('status') != 'OK' or not load.get('m3') or not load.get('m2'):
        return dict(status='CONFIG_REQUIRED', error_code='M3_NOT_READY', visualization_files=[])
    auto = configuration_from_qra(request['params'])
    m3 = SimpleNamespace(**load['m3'])
    binding = directory/'checkpoint_request.sha256'
    signature = request_signature(request)
    if resume:
        if not binding.exists() or binding.read_text() != signature:
            raise ValueError('Resume input mismatch: use the original saved request')
        with (directory/'response_checkpoint.pkl').open('rb') as stream:
            saved_m3, m5, convergence, m6, audit = pickle.load(stream)
        if vars(saved_m3) != vars(m3):
            raise ValueError('Resume load mismatch')
        print('Resuming converged M6 checkpoint and committed material batches', flush=True)
        result = complete_material_assessment(m3_result=saved_m3, m5_result=m5,
            convergence=convergence, m6_result=m6, response_audit=audit,
            autoconfig=auto, output_directory=directory,
            material_history_workers=min(8, os.cpu_count() or 1))
        return summarize(result, auto, directory)
    binding.write_text(signature)
    # Same numerical policy as the completed research cases; no sample results/cache.
    result = run_m4_m7_pipeline(
        m3_result=m3, m2_peak_time_s=load['m2']['peak_time_s'], autoconfig=auto,
        fiber_counts=(40,80,160,320,640,1280), curvature_intervals=(200,400,800,1600),
        curvature_range_scale=2.0, output_directory=directory,
        defer_material_assessment=True, progress=lambda s: print(s, flush=True))
    if result.error_code == 'MATERIAL_ASSESSMENT_DEFERRED':
        result = complete_material_assessment(
            m3_result=m3, m5_result=result.m5, convergence=result.convergence,
            m6_result=result.m6, response_audit=result.response_convergence,
            autoconfig=auto, output_directory=directory,
            material_history_workers=min(8, os.cpu_count() or 1))
    return summarize(result, auto, directory)


def summarize(result, auto, directory):
    with (directory/'structural_objects.pkl').open('wb') as stream:
        pickle.dump(result, stream)
    m7 = result.m7.to_dict() if result.m7 else None
    if m7 is not None:
        m7.pop('shear_history_N', None)
    return dict(status=result.status, error_code=result.error_code,
                warnings=list(result.warnings), m7=m7,
                concrete_model=auto.values.get('concrete_model'),
                u_max_m=result.m6.u_max_m if result.m6 else None,
                damping_ratio=result.m6.damping_ratio if result.m6 else None,
                response_extrema=response_extrema(result.m6) if result.m6 else {},
                directional_critical_summary=branch_critical_summary(result.m5) if result.m5 else {},
                cracking_assessment=cracking_threshold_summary(result.m5, result.m6),
                applicability_assessment=structural_applicability(result),
                convergence=asdict(result.convergence) if result.convergence else None,
                response_convergence=asdict(result.response_convergence) if result.response_convergence else None,
                visualization_files=list(result.visualization_files),
                design=asdict(auto.values['design']), assumptions=dict(ASSUMPTIONS,
                    concrete_model=auto.values.get('concrete_model'),
                    damping=f"QRA input: {auto.values['damping_ratio']*100:g}% critical viscous damping; no hysteretic unloading model"))


def main():
    path = Path(sys.argv[1]).resolve()
    from .rc_execution import run_managed
    run_managed(path.parent, lambda: calculate(
        json.loads(path.read_text(encoding='utf-8')), path.parent, resume='--resume' in sys.argv))


if __name__ == '__main__':
    main()
