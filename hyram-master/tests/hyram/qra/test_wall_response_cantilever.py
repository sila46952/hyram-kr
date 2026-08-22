import math
from pathlib import Path
import unittest

from hyram.qra.kr_segment_risk import _load_wall_response


wr = _load_wall_response()


class TestCantileverWallResponse(unittest.TestCase):

    def test_modified_project_wall_response_is_loaded(self):
        expected = Path(__file__).resolve().parents[4] / 'wall_response.py'
        self.assertEqual(Path(wr.__file__).resolve(), expected.resolve())

    def setUp(self):
        self.wall = wr.WallSDOF(
            thickness_m=0.20,
            height_m=2.0,
            fc_mpa=24.0,
            rho_pct=0.30,
            fy_mpa=400.0,
        )

    def test_boundary_condition_and_klm_are_fixed(self):
        summary = self.wall.summary()
        self.assertEqual(
            summary['boundary_condition'],
            'fixed_base_free_top_cantilever')
        self.assertAlmostEqual(summary['klm'], 0.65)

    def test_cantilever_stiffness_and_resistance_equations(self):
        expected_k = 8.0 * self.wall.EI / self.wall.height_m ** 4
        self.assertAlmostEqual(self.wall.k_area, expected_k)

        t = self.wall.thickness_m
        d = max(t - self.wall.cover_m, 0.03)
        fc = self.wall.fc_mpa
        rho = self.wall.rho_pct / 100.0
        mn = (rho * self.wall.fy_mpa * 1e6 * d ** 2
              * (1.0 - 0.59 * rho * self.wall.fy_mpa / fc))
        p_flex = 2.0 * mn / self.wall.height_m ** 2
        vc = 0.17 * math.sqrt(fc) * 1e6 * d
        p_shear = vc / self.wall.height_m
        self.assertAlmostEqual(self.wall.Ru_pa, min(p_flex, p_shear))

    def test_pdc_average_effective_moment_of_inertia(self):
        t = self.wall.thickness_m
        d = max(t - self.wall.cover_m, 0.03)
        rho = self.wall.rho_pct / 100.0
        ig = t ** 3 / 12.0
        n_as = (self.wall.Es_pa / self.wall.Ec_pa) * rho * d
        c = math.sqrt(n_as ** 2 + 2.0 * n_as * d) - n_as
        ic = c ** 3 / 3.0 + n_as * (d - c) ** 2
        ie = 0.5 * (ig + ic)

        self.assertAlmostEqual(self.wall.Ig_m3, ig)
        self.assertAlmostEqual(self.wall.Ic_m3, ic)
        self.assertAlmostEqual(self.wall.Ie_m3, ie)
        self.assertEqual(
            self.wall.summary()['inertia_method'],
            'PDC_average_(Ig+Ic)/2')
        self.assertGreater(self.wall.Ie_m3, 0.5 * ig)
        self.assertLess(self.wall.Ie_m3, ig)

    def test_newmark_rotation_uses_cantilever_chord(self):
        result = wr.newmark_epp(
            0.5 * self.wall.Ru_pa,
            0.5 * self.wall.Tn_s,
            self.wall,
            n_steps=2000,
        )
        expected = math.degrees(math.atan(
            (result['x_max_mm'] / 1000.0) / self.wall.height_m))
        self.assertAlmostEqual(result['theta_deg'], expected, places=10)

    def test_four_damage_classes(self):
        self.wall.gov = 'flexure'
        self.assertEqual(
            wr.classify_damage({'ductility': 0.9, 'theta_deg': 0.2}, self.wall)[0],
            'elastic')
        self.assertEqual(
            wr.classify_damage({'ductility': 1.1, 'theta_deg': 1.9}, self.wall)[0],
            'light')
        self.assertEqual(
            wr.classify_damage({'ductility': 1.1, 'theta_deg': 2.0}, self.wall)[0],
            'heavy')
        self.assertEqual(
            wr.classify_damage({'ductility': 1.1, 'theta_deg': 5.0}, self.wall)[0],
            'collapse')


if __name__ == '__main__':
    unittest.main()
