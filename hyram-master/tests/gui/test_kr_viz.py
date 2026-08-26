from pathlib import Path
import copy
import inspect
import os
import tempfile
import unittest
from unittest import mock

from PIL import Image

from hyramgui.models import kr_viz
from hyramgui.models.kr_viz import (
    _allocate_equipment_component_counts,
    _allocate_fault_tree_overrides,
    _explosion_frequency,
    _load_wall_response,
    build_kgs_site_input,
    generate_kr_segment_analysis,
)


class TestKrVisualizationInputs(unittest.TestCase):

    def test_gui_component_totals_are_partitioned_without_changing_totals(self):
        totals = {
            'compressor': 1, 'vessel': 1, 'valve': 7,
            'instrument': 3, 'joint': 35, 'hose': 1, 'pipe': 5,
            'filter': 1, 'flange': 0, 'exchanger': 0,
            'vaporizer': 0, 'arm': 0, 'extra1': 0, 'extra2': 0,
        }
        allocated = _allocate_equipment_component_counts(totals)

        self.assertEqual(
            allocated['compressor'],
            {'compressor': 1, 'vessel': 0, 'valve': 2,
             'instrument': 1, 'joint': 10, 'hose': 0, 'pipe': 1,
             'filter': 1, 'flange': 0, 'exchanger': 0,
             'vaporizer': 0, 'arm': 0, 'extra1': 0, 'extra2': 0})
        for category, total in totals.items():
            self.assertEqual(
                sum(values[category] for values in allocated.values()), total)

        doubled = _allocate_equipment_component_counts(
            {**totals, 'valve': 14, 'compressor': 0})
        self.assertEqual(
            [doubled[key]['valve'] for key in
             ('compressor', 'storage', 'dispenser', 'vehicle')],
            [4, 4, 4, 2])
        self.assertTrue(all(
            values['compressor'] == 0 for values in doubled.values()))

    def test_station_frequency_override_is_partitioned_without_duplication(self):
        counts = _allocate_equipment_component_counts({
            'compressor': 1, 'vessel': 1, 'valve': 7,
            'instrument': 3, 'joint': 35, 'hose': 1, 'pipe': 5,
            'filter': 1,
        })
        frequencies = {
            category: [float(index + 1)] * 5
            for index, category in enumerate(counts['compressor'])
        }
        station_values = [None, 0.01, None, 0.02, 0.03]
        allocated = _allocate_fault_tree_overrides(
            station_values,
            [('compressor', ''), ('storage', ''),
             ('dispenser', ''), ('vehicle', '')],
            counts, frequencies)

        for leak_index, station_value in enumerate(station_values):
            values = [row[leak_index] for row in allocated.values()]
            if station_value is None:
                self.assertTrue(all(value is None for value in values))
            else:
                self.assertAlmostEqual(sum(values), station_value)

    def test_sensitivity_uses_reference_equipment_share_of_gui_totals(self):
        totals = {
            'compressor': 1, 'vessel': 1, 'valve': 7,
            'instrument': 3, 'joint': 35, 'hose': 1, 'pipe': 5,
            'filter': 1,
        }
        counts = _allocate_equipment_component_counts(totals)
        frequencies = {
            category: [1.0e-6] * 5 for category in totals
        }
        station_overrides = [None, None, None, None, 4.0e-5]
        expected_overrides = _allocate_fault_tree_overrides(
            station_overrides,
            kr_viz._KR_EQUIP_FP216,
            counts,
            frequencies,
        )
        qra_result = {
            'hyRAM_results': {
                'position_overps': [[1000.0] * 5 for _ in range(10)],
                'position_impulses': [[10.0] * 5 for _ in range(10)],
            }
        }
        sdof_result = {
            'theta_deg': 1.0,
            'displacement_mm': 2.0,
            'kr_state': 'intact',
            'face_overp_pa': 3000.0,
            'face_impulse_pas': 20.0,
        }
        reference = {
            'key': 'compressor',
            'incident_overp_kpa': 1.0,
            'incident_impulse_kpa_ms': 0.01,
        }
        operating_inputs = {
            'component_counts': totals,
            'component_frequencies': frequencies,
            'ft_overrides': station_overrides,
        }
        wall_spec = {
            'thickness_m': 0.20,
            'rho_pct': 0.1534,
        }

        with tempfile.TemporaryDirectory() as output_dir, \
             mock.patch(
                 'hyram.qra.kr_segment_risk.run_kr_segment_analysis',
                 return_value=qra_result) as run_analysis, \
             mock.patch(
                 'hyram.qra.kr_segment_risk.classify_wall_damage_sdof',
                 return_value=sdof_result), \
             mock.patch.object(
                 kr_viz, 'save_publication_figure',
                 return_value=str(Path(output_dir) /
                                  'kr_wall_structural_sensitivity.png')):
            kr_viz._kr_structural_sensitivity(
                output_dir, reference, '700bar', 'FP216',
                13.0, 4.0, 2.0, wall_spec, operating_inputs, {})

        design = run_analysis.call_args.kwargs['design_variables']
        self.assertEqual(design['component_counts'], counts['compressor'])
        self.assertEqual(
            design['ft_overrides'], expected_overrides['compressor'])

    def test_obsolete_dashboard_images_are_not_generated(self):
        source = inspect.getsource(kr_viz.generate_all_kr_plots)
        obsolete_generators = (
            '_plot_concentric(',
            'generate_station_layout(',
            'generate_blast_overpressure_scenario(',
            'generate_extreme_explosion_scenarios(',
        )
        for generator in obsolete_generators:
            self.assertNotIn(generator, source)
        self.assertNotIn('_autosave_to_desktop(', source)
        clean_source = inspect.getsource(kr_viz._replace_with_clean_report_style)
        self.assertNotIn('_clean_extreme_fire_scenarios(', clean_source)

    def test_publication_png_is_saved_at_600_dpi_without_default_vectors(self):
        with tempfile.TemporaryDirectory() as output_dir, \
             mock.patch.dict(os.environ, {}, clear=True):
            fig, ax = kr_viz.plt.subplots(figsize=(2.0, 1.0))
            ax.plot([0, 1], [0, 1])
            path = kr_viz.save_publication_figure(
                fig, output_dir, 'publication_test.png')
            with Image.open(path) as image:
                dpi = image.info.get('dpi')
            self.assertAlmostEqual(dpi[0], 600.0, delta=0.1)
            self.assertAlmostEqual(dpi[1], 600.0, delta=0.1)
            self.assertFalse(Path(path).with_suffix('.svg').exists())
            self.assertFalse(Path(path).with_suffix('.pdf').exists())

    def test_fp_comparison_uses_four_independent_physical_axes(self):
        base = {
            'total_freq': 1.0e-2,
            'explosion_freq': 1.0e-5,
            'reflected_overp_kpa': 500.0,
            'theta_max': 7.25,
        }
        fp216 = [dict(base, key=key) for key in (
            'compressor', 'storage', 'dispenser', 'vehicle')]
        fp217 = [dict(base, key=key) for key in (
            'storage', 'dispenser', 'vehicle')]
        captured = {}

        def capture(fig, output_dir, filename):
            captured['fig'] = fig
            captured['filename'] = filename
            return str(Path(output_dir) / filename)

        with tempfile.TemporaryDirectory() as output_dir, \
             mock.patch.object(kr_viz, 'save_publication_figure', capture):
            kr_viz._kr_plot_fp_comparison(
                fp216, fp217, 1.0, output_dir, wall_installed=True)
        fig = captured['fig']
        try:
            self.assertEqual(len(fig.axes), 4)
            self.assertEqual(
                [ax.get_ylabel() for ax in fig.axes],
                ['Leak frequency (/yr)', 'Explosion frequency (/yr)',
                 'Reflected overpressure (kPa)', 'Rotation angle (°)'])
            self.assertEqual(captured['filename'], 'kr_fp216_fp217.png')
            self.assertGreater(fig.axes[3].get_ylim()[1], 7.25)
        finally:
            kr_viz.plt.close(fig)

    def test_segment_contribution_separates_risk_and_damage_panels(self):
        equipment = []
        for index, key in enumerate(
                ('vehicle', 'dispenser', 'storage', 'compressor'), start=1):
            equipment.append({
                'key': key,
                'total_freq': float(index),
                'explosion_freq': float(index) / 10.0,
                'kr_state': '붕괴기준 초과',
            })
        original = copy.deepcopy(equipment)
        captured = {}

        def capture(fig, output_dir, filename):
            captured['fig'] = fig
            captured['filename'] = filename
            return str(Path(output_dir) / filename)

        with tempfile.TemporaryDirectory() as output_dir, \
             mock.patch.object(kr_viz, 'save_publication_figure', capture):
            kr_viz._kr_plot_segment_contribution(
                equipment, 1.0, output_dir,
                {'thickness_m': 0.20}, wall_x=13.0,
                kgs_code='FP216', wall_installed=True)
        fig = captured['fig']
        try:
            self.assertEqual(len(fig.axes), 2)
            self.assertEqual(fig.axes[0].get_xlabel(), 'Contribution (%)')
            self.assertEqual(
                fig.axes[1].get_title(), '(b) Barrier structural damage')
            self.assertEqual(
                [tick.get_text() for tick in fig.axes[0].get_yticklabels()],
                ['Compressor', 'Storage tank', 'Dispenser', 'Vehicle'])
            self.assertEqual(equipment, original)
            self.assertEqual(
                captured['filename'], 'kr_segment_contribution.png')
        finally:
            kr_viz.plt.close(fig)

    def test_modified_project_wall_response_is_loaded(self):
        expected = Path(__file__).resolve().parents[2].parent / 'wall_response.py'
        self.assertEqual(
            Path(_load_wall_response().__file__).resolve(), expected.resolve())

    def test_build_kgs_site_uses_selected_supply_code_and_wall_details(self):
        params = {
            'kgs_code': 'fp217',
            'kgs_capacity_nm3': 20000,
            'kgs_dist_business_boundary': 5.0,
            'kgs_dist_storage_dispenser': 7.0,
            'kgs_wall_installed': True,
            'kgs_wall_sightline_blocked': True,
            'kgs_rebar_diameter_mm': 10.0,
            'kgs_rebar_spacing_h': 0.30,
            'kgs_rebar_spacing_v': 0.30,
            'kgs_foundation_height': 0.58,
            'kgs_backfill_depth': 0.50,
            'kgs_foundation_thickness': 0.24,
        }
        site = build_kgs_site_input(params, {'height': 2.0, 'thickness': 0.20})

        self.assertEqual(site['kgs_code'], 'FP217')
        self.assertEqual(site['distances']['business_boundary'], 5.0)
        self.assertTrue(site['wall']['required'])
        self.assertEqual(site['wall']['type'], 'reinforced_concrete')
        self.assertEqual(site['wall']['rebar_diameter_mm'], 10.0)

    def test_explosion_frequency_sums_hyram_event_results(self):
        qra_results = {
            'leak_results': [
                {'result_dicts': [
                    {'key': 'jetf', 'events': 1.0e-4},
                    {'key': 'expl', 'events': 2.0e-5},
                ]},
                {'result_dicts': [
                    {'key': 'expl', 'events': 3.0e-5},
                ]},
            ]
        }
        self.assertAlmostEqual(_explosion_frequency(qra_results), 5.0e-5)

    def test_selected_bst_mach_reaches_equipment_structural_analysis(self):
        rel_params = {
            'rel_p': 87.5e6,
            'rel_t': 233.15,
            'pipe_d': 0.012,
            'amb_t': 288.15,
            'amb_p': 101325.0,
            'rel_humid': 0.65,
            'discharge': 1.0,
            'bst_flame_speed': 5.2,
            'detection_credit': 0.93,
            'overp_method': 'tnt',
            'tnt_factor': 0.07,
            'ign_probs': {
                'flow_thresholds': [0.125, 6.25],
                'immed_ign_probs': [0.01, 0.02, 0.03],
                'delayed_ign_probs': [0.04, 0.05, 0.06],
            },
            'probit_thermal_id': 'eise',
            'exposure_time': 45.0,
            'probit_overp_id': 'head',
            'nozzle_model': 'yuce',
            'component_counts': {'compressor': 2},
        }
        wall_params = {
            'x': 13.0,
            'width': 4.0,
            'height': 2.0,
            'thickness': 0.20,
            'fc_mpa': 24.0,
            'rebar_ratio': 0.1534,
            'rebar_fy_mpa': 400.0,
        }
        equipment_result = [{'Ru_kpa': 8.73, 'explosion_freq': 1.0}]

        with mock.patch(
                'hyramgui.models.kr_viz._kr_run_equipment_set',
                return_value=equipment_result) as run_equipment, \
             mock.patch(
                'hyramgui.models.kr_viz._kr_plot_segment_contribution',
                return_value=None), \
             mock.patch(
                'hyramgui.models.kr_viz._kr_plot_fp_comparison',
                return_value=None), \
             mock.patch(
                'hyramgui.models.kr_viz._kr_plot_equipment_structural_table',
                return_value=None), \
             mock.patch(
                'hyramgui.models.kr_viz._kr_structural_sensitivity',
                return_value=(None, None)):
            generate_kr_segment_analysis(
                output_dir='.',
                wall_params=wall_params,
                pressure_label='700bar',
                rel_params=rel_params,
                kgs_site={'kgs_code': 'FP216'},
            )

        self.assertEqual(run_equipment.call_count, 2)
        for call in run_equipment.call_args_list:
            operating_inputs = call.args[7]
            self.assertEqual(operating_inputs['bst_flame_speed'], 5.2)
            self.assertEqual(operating_inputs['detection_credit'], 0.93)
            self.assertEqual(operating_inputs['overp_method'], 'tnt')
            self.assertEqual(operating_inputs['tnt_factor'], 0.07)
            self.assertEqual(
                operating_inputs['ign_probs'], rel_params['ign_probs'])
            self.assertEqual(
                operating_inputs['component_counts'], {'compressor': 2})

    def test_uninstalled_wall_skips_structural_outputs(self):
        rel_params = {
            'rel_p': 87.5e6,
            'rel_t': 233.15,
            'pipe_d': 0.012,
            'amb_t': 288.15,
            'amb_p': 101325.0,
            'rel_humid': 0.65,
            'discharge': 1.0,
            'bst_flame_speed': 5.2,
        }
        equipment_result = [{'Ru_kpa': 0.0, 'explosion_freq': 1.0}]

        with mock.patch(
                'hyramgui.models.kr_viz._kr_run_equipment_set',
                return_value=equipment_result) as run_equipment, \
             mock.patch(
                'hyramgui.models.kr_viz._kr_plot_segment_contribution',
                return_value='frequency.png') as plot_contribution, \
             mock.patch(
                'hyramgui.models.kr_viz._kr_plot_fp_comparison',
                return_value='comparison.png') as plot_comparison, \
             mock.patch(
                'hyramgui.models.kr_viz._kr_plot_equipment_structural_table') \
                as plot_structural_table, \
             mock.patch(
                'hyramgui.models.kr_viz._kr_structural_sensitivity') \
                as plot_sensitivity:
            paths = generate_kr_segment_analysis(
                output_dir='.',
                wall_params={'x': 12.0},
                pressure_label='700bar',
                rel_params=rel_params,
                kgs_site={
                    'kgs_code': 'FP216',
                    'wall': {'installed': False},
                },
            )

        for call in run_equipment.call_args_list:
            self.assertFalse(call.kwargs['wall_installed'])
        self.assertFalse(plot_contribution.call_args.kwargs['wall_installed'])
        self.assertFalse(plot_comparison.call_args.kwargs['wall_installed'])
        plot_structural_table.assert_not_called()
        plot_sensitivity.assert_not_called()
        self.assertIsNone(paths['equipment_structural_results'])
        self.assertIsNone(paths['wall_structural_sensitivity'])
        self.assertIsNone(paths['wall_structural_sensitivity_data'])


if __name__ == '__main__':
    unittest.main()
