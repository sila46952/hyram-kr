import unittest

from hyram.qra.kgs_compliance import (
    FAIL,
    NA,
    PASS,
    evaluate_kgs_compliance,
    evaluate_qra_acceptance,
)


class TestKgsCompliance(unittest.TestCase):

    def test_distance_rules_are_traceable(self):
        site = {
            'kgs_code': 'FP216',
            'capacity_nm3': 20000,
            'distances': {
                'protected_facility_class1': 21.0,
                'protected_facility_class2': 13.0,
            },
        }
        result = evaluate_kgs_compliance(site)
        rules = {rule['rule_id']: rule for rule in result['rules']}

        class1 = rules['KGS-FP216-2.1.1.1-PROTECTED-CLASS1']
        class2 = rules['KGS-FP216-2.1.1.1-PROTECTED-CLASS2']

        self.assertEqual(class1['status'], PASS)
        self.assertEqual(class1['evidence'], 'distances.protected_facility_class1')
        self.assertEqual(class2['status'], FAIL)
        self.assertEqual(result['summary']['fail_count'], 1)

    def test_pressure_rating_does_not_select_fp216_or_fp217(self):
        result = evaluate_kgs_compliance({}, station_type='700bar')

        self.assertEqual(result['kgs_code'], 'KGS-UNSPECIFIED')
        self.assertTrue(
            any(rule['rule_id'].startswith('KGS-KGS-UNSPECIFIED')
                for rule in result['rules'])
        )

    def test_missing_inputs_are_not_applicable_not_passed(self):
        result = evaluate_kgs_compliance({}, kgs_code='FP217')
        self.assertTrue(any(rule['status'] == NA for rule in result['rules']))
        self.assertEqual(result['summary']['fail_count'], 0)
        self.assertIsNone(result['summary']['overall_ok'])
        self.assertEqual(result['summary']['overall_status'], 'INCOMPLETE')

    def test_road_wall_exception_requires_installed_wall(self):
        site = {
            'kgs_code': 'FP216',
            'distances': {'dispenser_to_road_boundary': 3.0},
            'wall': {'installed': False, 'road_boundary_exception': True},
        }
        result = evaluate_kgs_compliance(site)
        rules = {rule['rule_id']: rule for rule in result['rules']}
        self.assertEqual(rules['KGS-FP216-2.1.5-ROAD-BOUNDARY']['status'], FAIL)

    def test_qra_acceptance_layer(self):
        rules = evaluate_qra_acceptance({
            'pll': 5e-5,
            'far': 2.0,
            'air': 5e-7,
        })
        statuses = {rule.rule_id: rule.status for rule in rules}
        self.assertEqual(statuses['KGS-KOSHA-QRA-PLL'], PASS)
        self.assertEqual(statuses['KGS-KOSHA-QRA-FAR'], FAIL)
        self.assertEqual(statuses['KGS-KOSHA-QRA-AIR'], PASS)

    def test_reinforced_concrete_wall_official_rules(self):
        site = {
            'kgs_code': 'FP216',
            'wall': {
                'required': True,
                'installed': True,
                'type': 'reinforced_concrete',
                'height': 3.0,
                'thickness': 0.19,
                'rebar_diameter_mm': 10.0,
                'horizontal_rebar_spacing': 0.3,
                'vertical_rebar_spacing': 0.25,
                'foundation_height': 0.58,
                'backfill_depth': 0.5,
                'foundation_thickness': 0.24,
                'sightline_blocked': True,
            },
        }
        result = evaluate_kgs_compliance(site)
        rules = {rule['rule_id']: rule for rule in result['rules']}

        self.assertEqual(rules['KGS-FP216-2.7.2-2.2.1-RC-HEIGHT']['status'], PASS)
        self.assertEqual(rules['KGS-FP216-2.7.2-2.2.1-RC-THICKNESS']['status'], FAIL)
        self.assertEqual(rules['KGS-FP216-2.7.2-2.2.1-RC-REBAR-DIAMETER']['status'], PASS)

    def test_business_boundary_wall_exception(self):
        site = {
            'kgs_code': 'FP217',
            'distances': {
                'business_boundary': 5.0,
                'storage_to_dispenser': 7.0,
            },
            'wall': {
                'required': True,
                'installed': True,
                'type': 'engineered_equivalent',
                'professional_design_confirmed': True,
            },
        }
        result = evaluate_kgs_compliance(site)
        rules = {rule['rule_id']: rule for rule in result['rules']}

        self.assertEqual(rules['KGS-FP217-2.1.4-BUSINESS-BOUNDARY']['status'], PASS)
        self.assertEqual(rules['KGS-FP217-2.1.1.4-STORAGE-DISPENSER']['status'], PASS)
        self.assertEqual(
            rules['KGS-FP217-2.7.2-1.2-ENGINEERED-EQUIVALENT']['status'],
            PASS,
        )


if __name__ == '__main__':
    unittest.main()
