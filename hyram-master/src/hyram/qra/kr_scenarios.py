"""
국내 수소충전소 표준 시나리오 및 민감도 분석.

실제 충전소 자료가 없을 때도 보수/일반/완화 가정으로 구간별 QRA를
수행할 수 있도록 설계 변수 프리셋을 제공합니다.

값의 성격:
- KGS/KOSHA 기준값: kr_defaults.py에서 관리
- HyRAM 물리/사고 모델: HyRAM+ 원본 모델 사용
- 아래 프리셋: 실제 현장자료가 없는 경우의 국내형 가정 시나리오
"""

from copy import deepcopy

from hyram.qra.kr_segment_risk import (
    diagnose_all_segments,
    find_kgs_compliant_design,
    run_all_kr_segments,
)


STANDARD_SCENARIOS = {
    '350bar_bus_nominal': {
        'label': '350bar 버스/상용차 충전소 일반형',
        'station_type': '350bar',
        'wall': {'x': 5.0, 'y_min': -50.0, 'y_max': 50.0, 'height': 3.0},
        'design_variables_by_segment': {
            'compressor_to_storage': {
                'locations': [[6.0, 0.0, 1.0], [12.0, 0.0, 1.0], [25.0, 0.0, 1.0]],
                'occupant_counts': [2, 3, 5],
                'occupant_hours': [2000, 500, 200],
            },
            'storage_to_dispenser': {
                'locations': [[5.0, 0.0, 1.0], [10.0, 0.0, 1.0], [20.0, 0.0, 1.0]],
                'occupant_counts': [2, 3, 5],
                'occupant_hours': [2000, 500, 200],
            },
            'dispenser_to_vehicle': {
                'locations': [[3.0, 0.0, 1.0], [5.0, 0.0, 1.0], [12.0, 0.0, 1.0]],
                'occupant_counts': [3, 2, 5],
                'occupant_hours': [500, 2000, 200],
            },
        },
    },
    '700bar_passenger_nominal': {
        'label': '700bar 승용차 충전소 일반형',
        'station_type': '700bar',
        'wall': {'x': 5.0, 'y_min': -50.0, 'y_max': 50.0, 'height': 3.0},
        'design_variables_by_segment': {
            'compressor_to_storage': {
                'occupant_counts': [2, 2, 4],
                'occupant_hours': [2000, 400, 150],
            },
            'storage_to_dispenser': {
                'occupant_counts': [2, 3, 4],
                'occupant_hours': [2000, 400, 150],
            },
            'dispenser_to_vehicle': {
                'occupant_counts': [2, 2, 4],
                'occupant_hours': [350, 2000, 150],
            },
        },
    },
    'urban_compact': {
        'label': '도심형 소형 충전소',
        'station_type': '700bar',
        'wall': {'x': 4.0, 'y_min': -35.0, 'y_max': 35.0, 'height': 3.5},
        'design_variables_by_segment': {
            'compressor_to_storage': {
                'locations': [[5.0, 0.0, 1.0], [8.0, 0.0, 1.0], [15.0, 0.0, 1.0]],
                'occupant_counts': [2, 5, 20],
                'occupant_hours': [2000, 600, 500],
            },
            'storage_to_dispenser': {
                'locations': [[4.0, 0.0, 1.0], [7.0, 0.0, 1.0], [12.0, 0.0, 1.0]],
                'occupant_counts': [2, 5, 20],
                'occupant_hours': [2000, 600, 500],
            },
            'dispenser_to_vehicle': {
                'locations': [[3.0, 0.0, 1.0], [4.5, 0.0, 1.0], [10.0, 0.0, 1.0]],
                'occupant_counts': [4, 2, 20],
                'occupant_hours': [600, 2000, 500],
            },
        },
    },
    'highway_service': {
        'label': '고속도로 휴게소형 충전소',
        'station_type': '700bar',
        'wall': {'x': 7.0, 'y_min': -70.0, 'y_max': 70.0, 'height': 3.0},
        'design_variables_by_segment': {
            'compressor_to_storage': {
                'locations': [[8.0, 0.0, 1.0], [18.0, 0.0, 1.0], [35.0, 0.0, 1.0]],
                'occupant_counts': [2, 8, 15],
                'occupant_hours': [2000, 500, 250],
            },
            'storage_to_dispenser': {
                'locations': [[7.0, 0.0, 1.0], [15.0, 0.0, 1.0], [30.0, 0.0, 1.0]],
                'occupant_counts': [2, 8, 15],
                'occupant_hours': [2000, 500, 250],
            },
            'dispenser_to_vehicle': {
                'locations': [[3.0, 0.0, 1.0], [6.0, 0.0, 1.0], [20.0, 0.0, 1.0]],
                'occupant_counts': [5, 2, 15],
                'occupant_hours': [450, 2000, 250],
            },
        },
    },
}


ASSUMPTION_LEVELS = {
    'conservative': {
        'label': '보수 조건',
        'distance_factor': 0.75,
        'occupant_count_factor': 1.5,
        'occupant_hours_factor': 1.5,
        'detection_credit': 0.85,
        'failure_probability_factor': 1.25,
        'wall_height_factor': 0.85,
    },
    'nominal': {
        'label': '일반 조건',
        'distance_factor': 1.0,
        'occupant_count_factor': 1.0,
        'occupant_hours_factor': 1.0,
        'detection_credit': 0.90,
        'failure_probability_factor': 1.0,
        'wall_height_factor': 1.0,
    },
    'relaxed': {
        'label': '완화 조건',
        'distance_factor': 1.35,
        'occupant_count_factor': 0.7,
        'occupant_hours_factor': 0.7,
        'detection_credit': 0.97,
        'failure_probability_factor': 0.75,
        'wall_height_factor': 1.2,
    },
}


def get_standard_scenario(name='350bar_bus_nominal', assumption_level='nominal'):
    if name not in STANDARD_SCENARIOS:
        raise ValueError(f"지원하지 않는 시나리오입니다: {name}")
    if assumption_level not in ASSUMPTION_LEVELS:
        raise ValueError(f"지원하지 않는 가정 수준입니다: {assumption_level}")

    scenario = deepcopy(STANDARD_SCENARIOS[name])
    assumption = ASSUMPTION_LEVELS[assumption_level]
    scenario['assumption_level'] = assumption_level
    scenario['assumption_label'] = assumption['label']

    scenario['wall']['height'] *= assumption['wall_height_factor']

    for segment_design in scenario['design_variables_by_segment'].values():
        if 'locations' in segment_design:
            segment_design['locations'] = [
                [loc[0] * assumption['distance_factor'], loc[1], loc[2]]
                for loc in segment_design['locations']
            ]
        if 'occupant_counts' in segment_design:
            segment_design['occupant_counts'] = [
                max(1, int(round(v * assumption['occupant_count_factor'])))
                for v in segment_design['occupant_counts']
            ]
        if 'occupant_hours' in segment_design:
            segment_design['occupant_hours'] = [
                max(1, v * assumption['occupant_hours_factor'])
                for v in segment_design['occupant_hours']
            ]
        segment_design['detection_credit'] = assumption['detection_credit']
        segment_design['failure_probability_factor'] = assumption['failure_probability_factor']

    return scenario


def apply_operating_inputs(scenario, operating_inputs):
    """사용자가 지정한 배관 및 환경조건을 모든 설비 구간에 적용한다."""
    operating_inputs = dict(operating_inputs or {})
    missing = [
        key for key in ('pipe_inner_diam', 'rel_humid')
        if operating_inputs.get(key) is None
    ]
    if missing:
        raise ValueError(
            '표준 시나리오 실행에는 사용자 입력값이 필요합니다: '
            + ', '.join(missing)
        )
    for design in scenario['design_variables_by_segment'].values():
        design.update(operating_inputs)
    return scenario


def run_standard_scenario(name='350bar_bus_nominal', assumption_level='nominal',
                          wall_states=None, create_plots=False, verbose=False,
                          operating_inputs=None):
    scenario = get_standard_scenario(name, assumption_level)
    apply_operating_inputs(scenario, operating_inputs)
    results = run_all_kr_segments(
        station_type=scenario['station_type'],
        design_variables_by_segment=scenario['design_variables_by_segment'],
        wall=scenario['wall'],
        wall_states=wall_states,
        create_plots=create_plots,
        verbose=verbose,
    )
    return {
        'scenario': scenario,
        'segments': results,
        'summary': summarize_segment_results(results),
        'diagnostics': diagnose_all_segments(results),
    }


def summarize_segment_results(results):
    summary = {}
    for key, result in results.items():
        base = result['base_metrics']
        summary[key] = {
            'label': result['segment_label'],
            'pll': base['pll'],
            'far': base['far'],
            'air': base['air'],
            'overall_ok': base['compliance']['overall_ok'],
        }
    return summary


def run_assumption_sweep(name='350bar_bus_nominal', wall_states=None,
                         operating_inputs=None):
    return {
        level: run_standard_scenario(
            name, level, wall_states=wall_states,
            operating_inputs=operating_inputs)
        for level in ASSUMPTION_LEVELS
    }


def run_sensitivity_analysis(name='350bar_bus_nominal',
                             assumption_level='nominal',
                             variable='wall_height',
                             values=None,
                             segment_key=None,
                             wall_states=None,
                             operating_inputs=None):
    """
    단일 설계 변수 민감도 분석을 수행합니다.

    variable:
        - wall_height
        - wall_x
        - detection_credit
        - failure_probability_factor
        - pipe_inner_diam
        - distance_factor
    """
    if values is None:
        values = default_sensitivity_values(variable)

    outputs = []
    for value in values:
        scenario = get_standard_scenario(name, assumption_level)
        apply_operating_inputs(scenario, operating_inputs)
        apply_sensitivity_value(scenario, variable, value, segment_key)
        results = run_all_kr_segments(
            station_type=scenario['station_type'],
            design_variables_by_segment=scenario['design_variables_by_segment'],
            wall=scenario['wall'],
            wall_states=wall_states,
            create_plots=False,
            verbose=False,
        )
        outputs.append({
            'variable': variable,
            'value': value,
            'segment_key': segment_key,
            'summary': summarize_segment_results(results),
            'segments': results,
        })
    return outputs


def find_scenario_compliant_design(name='350bar_bus_nominal',
                                   assumption_level='nominal',
                                   segment_key='dispenser_to_vehicle',
                                   candidate_space=None,
                                   operating_inputs=None):
    scenario = get_standard_scenario(name, assumption_level)
    apply_operating_inputs(scenario, operating_inputs)
    return find_kgs_compliant_design(
        segment_key=segment_key,
        station_type=scenario['station_type'],
        base_design_variables=scenario['design_variables_by_segment'].get(segment_key),
        base_wall=scenario['wall'],
        candidate_space=candidate_space,
        wall_state='auto',
    )


def default_sensitivity_values(variable):
    if variable == 'pipe_inner_diam':
        raise ValueError(
            '배관 내경 민감도 분석에는 설계자료에 근거한 values를 직접 입력해야 합니다.'
        )
    defaults = {
        'wall_height': [2.0, 3.0, 4.0, 5.0],
        'wall_x': [3.0, 5.0, 7.0, 10.0],
        'detection_credit': [0.85, 0.90, 0.95, 0.99],
        'failure_probability_factor': [1.25, 1.0, 0.75, 0.5],
        'distance_factor': [0.75, 1.0, 1.25, 1.5],
    }
    if variable not in defaults:
        raise ValueError(f"지원하지 않는 민감도 변수입니다: {variable}")
    return defaults[variable]


def apply_sensitivity_value(scenario, variable, value, segment_key=None):
    target_keys = [segment_key] if segment_key else list(scenario['design_variables_by_segment'])

    if variable == 'wall_height':
        scenario['wall']['height'] = value
        return
    if variable == 'wall_x':
        scenario['wall']['x'] = value
        return

    for key in target_keys:
        design = scenario['design_variables_by_segment'][key]
        if variable in ['detection_credit', 'failure_probability_factor', 'pipe_inner_diam']:
            design[variable] = value
        elif variable == 'distance_factor':
            design['locations'] = [
                [loc[0] * value, loc[1], loc[2]]
                for loc in design.get('locations', [])
            ]
        else:
            raise ValueError(f"지원하지 않는 민감도 변수입니다: {variable}")
