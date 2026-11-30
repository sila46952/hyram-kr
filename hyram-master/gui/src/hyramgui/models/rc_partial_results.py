"""Expose only atomically published stages from the same calculation directory."""
import json
from pathlib import Path


def with_completed_stages(result):
    result = dict(result)
    if result.get('status') == 'PASS' or not result.get('summary_path'):
        return result
    directory = Path(result['summary_path']).resolve().parent
    try:
        staged = json.loads((directory/'staged_summary.json').read_text(encoding='utf-8'))
        stage = staged.get('completed_stage')
        if stage not in ('M5', 'M6'):
            return result
        allowed = {'stage_M5_moment_curvature.png'}
        if stage == 'M6':
            allowed.update(('stage_M6_displacement.png', 'stage_M6_rotation.png'))
        paths = []
        for value in staged.get('visualization_files', []):
            path = Path(value).resolve()
            if path.parent == directory and path.name in allowed and path.is_file():
                paths.append(str(path))
        result['visualization_files'] = paths
        if paths:
            result['completed_stage'] = stage
            result['partial_graphs_available'] = True
        # Never copy staged status=RUNNING over a terminal state.
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return result
