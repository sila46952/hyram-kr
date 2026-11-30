"""Run structural work outside the QRA process; never send huge arrays to Qt."""
import json
import subprocess
import sys
from pathlib import Path
from uuid import uuid4
from .rc_execution import request_cancel, publish, terminal


def resumable(result):
    from .rc_worker_health import worker_alive
    if result.get('status') not in ('FAIL', 'CANCELED', 'INTERRUPTED', 'PARTIAL', 'BUSY'):
        return False
    directory = Path(result.get('summary_path', '')).parent
    if worker_alive(result.get('worker_pid')) is not False:
        return False
    return all((directory/name).is_file() for name in
               ('request.json', 'response_checkpoint.pkl', 'checkpoint_request.sha256'))


def resume_structural_bridge(result):
    from .rc_execution import WorkerLock
    if not resumable(result):
        raise ValueError('No stopped, resumable structural checkpoint')
    directory = Path(result['summary_path']).parent
    gate = WorkerLock(directory/'resume.lock')
    if not gate.acquire():
        raise ValueError('Resume already being requested')
    try:
        from .rc_worker_health import worker_alive
        attempt = directory/'resume_attempt.json'
        if attempt.exists() and worker_alive(json.loads(attempt.read_text())['pid']) is not False:
            raise ValueError('Resume worker is already active')
        from .rc_wall_worker import request_signature
        request = directory/'request.json'
        if (directory/'checkpoint_request.sha256').read_text() != request_signature(json.loads(request.read_text(encoding='utf-8'))):
            raise ValueError('Resume input mismatch')
        # Keep previous terminal/cancel records, never delete calculation data.
        for name in ('structural_summary.json', 'cancel.requested'):
            path = directory/name
            if path.exists():
                path.rename(directory/(name+'.previous-'+uuid4().hex))
        with (directory/'execution.log').open('a', encoding='utf-8') as log:
            process = subprocess.Popen([sys.executable, '-m', 'hyramgui.models.rc_wall_worker',
                str(request), '--resume'], stdout=log, stderr=subprocess.STDOUT,
                start_new_session=(sys.platform != 'win32'),
                creationflags=(getattr(subprocess, 'CREATE_NO_WINDOW', 0)|getattr(subprocess, 'DETACHED_PROCESS', 0)))
        attempt.write_text(json.dumps({'pid': process.pid}))
        return dict(status='RUNNING', worker_pid=process.pid, cancellation_protocol=1,
                    summary_path=str(directory/'structural_summary.json'),
                    log_path=str(directory/'execution.log'), visualization_files=[])
    finally:
        gate.close()


def run_structural_bridge(*, wall_loads, params, output_dir,
                          analysis_id=None, status_dict=None):
    # Preserve the established first-run layout. Never reuse a directory on
    # a rerun: stale summaries and cancellation markers belong to that run.
    directory = Path(output_dir)/'rc_structural'
    try:
        directory.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        directory = directory/uuid4().hex
        directory.mkdir()
    cases = wall_loads.get('cases') or []
    load = cases[0].get('rc_wall_load') if cases else None
    if not load or load.get('status') != 'OK':
        return dict(status='CONFIG_REQUIRED',
                    error_code=(load.get('error_code') if load else None)
                               or wall_loads.get('error_code') or 'M3_NOT_READY',
                    visualization_files=[])
    request = directory/'request.json'
    request_params={k: params[k] for k in (
        'wall_x','wall_width','wall_height','wall_thickness','wall_concrete_fc')}
    request_params['wall_damping_percent']=params.get('wall_damping_percent',0.0)
    request.write_text(json.dumps(dict(params=request_params,
        load=load), default=str), encoding='utf-8')
    if status_dict is not None and analysis_id is not None:
        # Register before checking the flag: cancellation on either side of
        # this handoff is observed (even if it precedes process creation).
        status_dict[f'rc_structure:{analysis_id}'] = str(directory)
        if status_dict.get(analysis_id) is False:
            request_cancel(directory)
            result = terminal('CANCELED', 'USER_CANCELED')
            publish(directory, result)
            return dict(result, summary_path=str(directory/'structural_summary.json'))
    # Return M1-M3 to QRA immediately. M4-M7 is deliberately detached from
    # the QRA result latency and publishes one atomic summary when complete.
    log_path = directory/'execution.log'
    log = log_path.open('w', encoding='utf-8')
    try:
        process = subprocess.Popen(
            [sys.executable, '-m', 'hyramgui.models.rc_wall_worker', str(request)],
            stdout=log, stderr=subprocess.STDOUT,
            start_new_session=(sys.platform != 'win32'),
            creationflags=(getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                           | getattr(subprocess, 'DETACHED_PROCESS', 0)))
    finally:
        log.close()
    return dict(status='RUNNING', error_code=None, visualization_files=[],
                cancellation_protocol=1,
                worker_pid=process.pid,
                summary_path=str(directory/'structural_summary.json'),
                log_path=str(log_path))
