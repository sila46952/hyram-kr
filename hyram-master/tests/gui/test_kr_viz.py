from pathlib import Path
import unittest

from hyramgui.models.kr_viz import (
    _explosion_frequency,
    _load_wall_response,
    build_kgs_site_input,
)


class TestKrVisualizationInputs(unittest.TestCase):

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


if __name__ == '__main__':
    unittest.main()
