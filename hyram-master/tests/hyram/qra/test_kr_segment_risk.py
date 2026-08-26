import unittest
from unittest import mock

import numpy as np

from hyram.qra.kr_scenarios import (
    ASSUMPTION_LEVELS,
    STANDARD_SCENARIOS,
    default_sensitivity_values,
    find_scenario_compliant_design,
    get_standard_scenario,
    run_sensitivity_analysis,
    run_standard_scenario,
)
from hyram.qra.kr_segment_risk import (
    EQUIPMENT_DEFINITIONS,
    SEGMENT_DEFINITIONS,
    WALL_DAMAGE_STATES,
    diagnose_segment_result,
    design_objective_value,
    find_kgs_compliant_design,
    run_kr_segment_analysis,
)
from hyram.qra.defaults.kr_h2_station_defaults import (
    KR_350BAR_REL_PRES_PA,
    KR_350BAR_REL_TEMP_K,
    KR_700BAR_REL_PRES_PA,
    KR_700BAR_REL_TEMP_K,
    get_kr_350bar_defaults,
    get_kr_700bar_defaults,
)


SITE_INPUTS = {
    'pipe_inner_diam': 0.012,
    'rel_humid': 0.60,
}


class TestKrStandardScenarios(unittest.TestCase):

    def test_pressure_grade_defaults_do_not_set_pipe_or_humidity(self):
        defaults_350 = get_kr_350bar_defaults()
        defaults_700 = get_kr_700bar_defaults()

        self.assertEqual(KR_350BAR_REL_PRES_PA, 45.0e6)
        self.assertEqual(KR_700BAR_REL_PRES_PA, 87.5e6)
        self.assertEqual(KR_350BAR_REL_TEMP_K, 233.15)
        self.assertEqual(KR_700BAR_REL_TEMP_K, 233.15)
        self.assertIsNone(defaults_350['pipe_inner_diam'])
        self.assertIsNone(defaults_700['pipe_inner_diam'])
        self.assertIsNone(defaults_350['rel_humid'])
        self.assertIsNone(defaults_700['rel_humid'])

    def test_equipment_definitions_do_not_apply_hidden_operating_factors(self):
        for definition in [*SEGMENT_DEFINITIONS.values(), *EQUIPMENT_DEFINITIONS.values()]:
            self.assertNotIn('pressure_factor', definition)
            self.assertNotIn('pipe_diam_factor', definition)

    def test_pipe_sensitivity_requires_user_values(self):
        with self.assertRaises(ValueError):
            default_sensitivity_values('pipe_inner_diam')

    def test_all_standard_scenarios_build(self):
        for scenario_name in STANDARD_SCENARIOS:
            scenario = get_standard_scenario(scenario_name, 'nominal')
            self.assertIn('station_type', scenario)
            self.assertIn('design_variables_by_segment', scenario)
            self.assertEqual(len(scenario['design_variables_by_segment']), 3)

    def test_assumption_levels_change_inputs(self):
        conservative = get_standard_scenario('350bar_bus_nominal', 'conservative')
        nominal = get_standard_scenario('350bar_bus_nominal', 'nominal')
        relaxed = get_standard_scenario('350bar_bus_nominal', 'relaxed')

        cons_loc = conservative['design_variables_by_segment']['compressor_to_storage']['locations'][0][0]
        nom_loc = nominal['design_variables_by_segment']['compressor_to_storage']['locations'][0][0]
        relaxed_loc = relaxed['design_variables_by_segment']['compressor_to_storage']['locations'][0][0]

        self.assertLess(cons_loc, nom_loc)
        self.assertGreater(relaxed_loc, nom_loc)
        self.assertEqual(set(ASSUMPTION_LEVELS), {'conservative', 'nominal', 'relaxed'})


class TestKrSegmentRiskIntegration(unittest.TestCase):

    def test_gui_qra_settings_are_forwarded_to_equipment_analysis(self):
        leak_frequencies = {
            category: [1.0e-6] * 5
            for category in ('hose', 'valve', 'joint', 'pipe')
        }
        failure_override = object()
        design = {
            **SITE_INPUTS,
            'locations': [[13.0, 0.0, 1.0]],
            'occupant_counts': [1],
            'occupant_hours': [100],
            'component_counts': {
                'hose': 2, 'valve': 3, 'joint': 4, 'pipe': 5,
            },
            'component_frequencies': leak_frequencies,
            'failure_set_override': failure_override,
            'detection_credit': 0.97,
            'overp_method': 'tnt',
            'tnt_factor': 0.08,
            'bst_flame_speed': 4.0,
            'ign_probs': {
                'flow_thresholds': [0.5],
                'immed_ign_probs': [0.1, 0.2],
                'delayed_ign_probs': [0.3, 0.4],
            },
            'probit_thermal_id': 'eise',
            'exposure_time': 42.0,
            'probit_overp_id': 'head',
            'nozzle_model': 'yuce',
            'rel_angle': 0.25,
        }
        fake_results = {
            'position_qrads': np.zeros((1, 5)),
            'position_overps': np.zeros((1, 5)),
            'position_impulses': np.zeros((1, 5)),
            'leak_results': [
                {'frequency': 0.0, 'result_dicts': []} for _ in range(5)
            ],
        }

        with mock.patch(
                'hyram.qra.kr_segment_risk.analysis.conduct_analysis',
                return_value=fake_results) as conduct:
            run_kr_segment_analysis(
                'vehicle', station_type='700bar', design_variables=design,
                calculate_structural_response=False, verbose=False)

        kwargs = conduct.call_args.kwargs
        self.assertIs(kwargs['failure_set'], failure_override)
        self.assertEqual(kwargs['detection_credit'], 0.97)
        self.assertEqual(kwargs['overp_method'], 'tnt')
        self.assertEqual(kwargs['tnt_factor'], 0.08)
        self.assertEqual(kwargs['bst_flame_speed'], 4.0)
        self.assertEqual(kwargs['ign_probs'], design['ign_probs'])
        self.assertEqual(kwargs['exposure_time'], 42.0)
        self.assertEqual(kwargs['rel_angle'], 0.25)
        self.assertEqual(
            {component.category: component.quantity
             for component in kwargs['component_set']},
            design['component_counts'])
        self.assertTrue(all(
            component.leak_freqs == [1.0e-6] * 5
            for component in kwargs['component_set']))

    def test_segment_analysis_returns_cantilever_structural_response(self):
        result = run_kr_segment_analysis(
            'compressor_to_storage',
            station_type='350bar',
            design_variables=SITE_INPUTS,
            create_plots=False,
            verbose=False,
        )

        self.assertIn('base_metrics', result)
        self.assertIn('provenance', result)
        self.assertIn('kgs_traceable_compliance', result)
        self.assertIn('structural_response', result)
        self.assertNotIn('automatic_wall_damage_state', result)
        self.assertNotIn('wall_damage_states', result)
        structural = result['structural_response']
        self.assertEqual(structural['method'], 'newmark_beta_sdof_cantilever')
        self.assertEqual(
            structural['boundary_condition'],
            'fixed_base_free_top_cantilever')
        self.assertEqual(len(structural['per_leak_sdof']), 5)
        self.assertTrue(all(
            row['boundary_condition'] == 'fixed_base_free_top_cantilever'
            for row in structural['per_leak_sdof']))

        diagnostic = diagnose_segment_result(result)
        self.assertIn(diagnostic['dominant_metric'], ['pll', 'far', 'air'])
        self.assertIn('dominant_location', diagnostic)
        self.assertIn('dominant_leak', diagnostic)

    def test_legacy_static_damage_path_is_rejected(self):
        with self.assertRaises(ValueError):
            run_kr_segment_analysis(
                'compressor_to_storage',
                station_type='350bar',
                design_variables=SITE_INPUTS,
                use_sdof=False,
                create_plots=False,
                verbose=False,
            )

    def test_wall_structural_response_can_be_skipped(self):
        result = run_kr_segment_analysis(
            'compressor_to_storage',
            station_type='350bar',
            design_variables=SITE_INPUTS,
            calculate_structural_response=False,
            create_plots=False,
            verbose=False,
        )

        self.assertIsNone(result['structural_response'])

    def test_standard_scenario_includes_diagnostics(self):
        result = run_standard_scenario(
            '350bar_bus_nominal',
            'nominal',
            operating_inputs=SITE_INPUTS,
            wall_states=['intact', 'collapsed'],
            create_plots=False,
            verbose=False,
        )

        self.assertEqual(len(result['summary']), 3)
        self.assertEqual(len(result['diagnostics']), 3)
        for diagnostic in result['diagnostics'].values():
            self.assertIn('metric_ratios', diagnostic)
            self.assertIn('location_risks', diagnostic)

    def test_sensitivity_analysis_changes_wall_height(self):
        cases = run_sensitivity_analysis(
            '350bar_bus_nominal',
            'nominal',
            variable='wall_height',
            values=[2.0, 4.0],
            wall_states=['intact'],
            operating_inputs=SITE_INPUTS,
        )

        self.assertEqual(len(cases), 2)
        self.assertEqual(cases[0]['value'], 2.0)
        self.assertEqual(cases[1]['value'], 4.0)
        self.assertEqual(set(cases[0]['summary']), set(cases[1]['summary']))

    def test_wall_damage_states_are_ordered_by_shielding(self):
        self.assertGreater(
            WALL_DAMAGE_STATES['intact']['thermal_shield'],
            WALL_DAMAGE_STATES['cracked']['thermal_shield'],
        )
        self.assertGreater(
            WALL_DAMAGE_STATES['cracked']['thermal_shield'],
            WALL_DAMAGE_STATES['partial']['thermal_shield'],
        )
        self.assertGreater(
            WALL_DAMAGE_STATES['partial']['thermal_shield'],
            WALL_DAMAGE_STATES['collapsed']['thermal_shield'],
        )

    def test_constraint_design_search_returns_selection(self):
        result = find_kgs_compliant_design(
            'dispenser_to_vehicle',
            station_type='350bar',
            base_design_variables={
                **SITE_INPUTS,
                'locations': [[30.0, 0.0, 1.0]],
                'occupant_counts': [1],
                'occupant_hours': [20],
            },
            candidate_space={
                'wall_height': [3.0],
                'wall_x': [5.0],
                'detection_credit': [0.99],
                'failure_probability_factor': [0.25],
                'distance_factor': [1.5],
            },
        )
        self.assertEqual(result['evaluated_count'], 1)
        self.assertIn('selected', result)
        self.assertIn('metrics', result['selected'])
        self.assertIn('optimization_problem', result)
        self.assertIn('objective', result['selected'])
        self.assertIn('constraints', result['selected'])

    def test_objective_cost_proxy_increases_with_wall_length(self):
        design = {'detection_credit': 0.90, 'failure_probability_factor': 1.0}
        short_wall = {'height': 3.0, 'length': 10.0, 'thickness': 0.20}
        long_wall = {'height': 3.0, 'length': 30.0, 'thickness': 0.20}

        short_objective = design_objective_value({}, design, short_wall)
        long_objective = design_objective_value({}, design, long_wall)

        self.assertLess(short_objective['total'], long_objective['total'])

    def test_scenario_constraint_search_wrapper(self):
        result = find_scenario_compliant_design(
            '350bar_bus_nominal',
            'nominal',
            segment_key='dispenser_to_vehicle',
            candidate_space={
                'wall_height': [3.0],
                'wall_x': [5.0],
                'detection_credit': [0.90],
                'failure_probability_factor': [1.0],
                'distance_factor': [1.0],
            },
            operating_inputs=SITE_INPUTS,
        )
        self.assertEqual(result['evaluated_count'], 1)
        self.assertIn('feasible_found', result)


if __name__ == '__main__':
    unittest.main()
