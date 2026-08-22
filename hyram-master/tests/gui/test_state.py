"""
Copyright 2015-2025 National Technology & Engineering Solutions of Sandia, LLC (NTESS).
Under the terms of Contract DE-NA0003525 with NTESS, the U.S. Government retains certain rights in this software.

You should have received a copy of the GNU General Public License along with HyRAM+.
If not, see https://www.gnu.org/licenses/.
"""
import unittest

from hyramgui.models import models
from hyramgui.models.enums import FuelMixType, H2PressureType, KgsCodeType
from hyramgui import app_settings


VERBOSE = False


class StateTestCase(unittest.TestCase):
    def setUp(self):
        app_settings.init()

    def test_initial_values(self):
        state = models.State()
        self.assertEqual(state.fuel_mix.value, FuelMixType.h2)
        self.assertEqual(state.conc_h2.value, 100)
        self.assertEqual(state.conc_ch4.value, 0)
        self.assertEqual(state.conc_pro.value, 0)

    def test_h2_pressure_selection_preserves_manual_inputs(self):
        state = models.State()
        self.assertTrue(state.pipe_d.is_null)
        self.assertAlmostEqual(state.humidity.value, 0.89)
        self.assertAlmostEqual(state.rel_p.value, 45.0)
        self.assertAlmostEqual(state.rel_t.value, 233.15)

        state.pipe_d.value = 0.4724
        state.n_valves.value = 99
        state.h2_pressure.set_from_model(H2PressureType.bar700)
        state._apply_h2_pressure()

        self.assertAlmostEqual(state.rel_p.value, 87.5)
        self.assertAlmostEqual(state.rel_t.value, 233.15)
        self.assertAlmostEqual(state.pipe_d.value, 0.4724)
        self.assertEqual(state.n_valves.value, 99)

    def test_kgs_code_is_independent_of_pressure_grade(self):
        state = models.State()
        state.kgs_code.set_from_model(KgsCodeType.fp217)
        state.h2_pressure.set_from_model(H2PressureType.bar700)
        state._apply_h2_pressure()

        self.assertEqual(state.kgs_code.value, KgsCodeType.fp217)
        self.assertEqual(state.h2_pressure.value, H2PressureType.bar700)

    def test_cantilever_wall_defaults_and_restore(self):
        state = models.State()
        self.assertAlmostEqual(state.wall_height.value, 2.0)
        self.assertAlmostEqual(state.wall_thickness.value, 0.20)
        self.assertAlmostEqual(state.wall_concrete_fc.value, 24.0)
        self.assertAlmostEqual(state.wall_rebar_ratio.value, 0.1534)

        state.wall_height.value = 2.4
        state.wall_thickness.value = 0.28
        state.wall_concrete_fc.value = 30.0
        state.wall_rebar_ratio.value = 0.45
        restored = models.State()
        restored._from_dict(state.to_dict())

        self.assertAlmostEqual(restored.wall_height.value, 2.4)
        self.assertAlmostEqual(restored.wall_thickness.value, 0.28)
        self.assertAlmostEqual(restored.wall_concrete_fc.value, 30.0)
        self.assertAlmostEqual(restored.wall_rebar_ratio.value, 0.45)

    def test_legacy_save_without_kgs_fields_loads_with_defaults(self):
        state = models.State()
        saved = state.to_dict()
        for key in list(saved):
            if key.startswith('kgs_'):
                del saved[key]

        restored = models.State()
        restored._from_dict(saved)

        self.assertEqual(restored.kgs_code.value, KgsCodeType.fp216)
        self.assertTrue(restored.kgs_wall_installed.value)


class StateSpeciesTestCase(unittest.TestCase):
    def setUp(self):
        app_settings.init()

    def test_species_output_h2(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.h2)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 1)
        self.assertTrue('hydrogen' in species_dict)
        self.assertEqual(species_dict['hydrogen'], 100)

    def test_species_output_ch4(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.ch4)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 1)
        self.assertTrue('methane' in species_dict)
        self.assertEqual(species_dict['methane'], 100)

    def test_species_output_c3h8(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.c3h8)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 1)
        self.assertTrue('propane' in species_dict)
        self.assertEqual(species_dict['propane'], 100)

    def test_species_output_manual_mix(self):
        state = models.State()
        state.conc_h2.value = 25
        state.conc_ch4.value = 25
        state.conc_pro.value = 50
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 3)
        self.assertTrue('hydrogen' in species_dict)
        self.assertEqual(species_dict['hydrogen'], 25)
        self.assertTrue('methane' in species_dict)
        self.assertEqual(species_dict['methane'], 25)
        self.assertTrue('propane' in species_dict)
        self.assertEqual(species_dict['propane'], 50)

    def test_species_output_nist1(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.nist1)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 10)
        self.assertTrue('hydrogen' not in species_dict)
        self.assertTrue('propane' in species_dict)
        self.assertEqual(species_dict['methane'], 96.521)

    def test_species_output_nist2(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.nist2)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 10)
        self.assertTrue('hydrogen' not in species_dict)
        self.assertTrue('propane' in species_dict)
        self.assertEqual(species_dict['methane'], 90.673)

    def test_species_output_rg2(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.rg2)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 9)
        self.assertTrue('hydrogen' not in species_dict)
        self.assertTrue('propane' in species_dict)
        self.assertEqual(species_dict['methane'], 85.905)

    def test_species_output_gu1(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.gu1)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 7)
        self.assertTrue('hydrogen' not in species_dict)
        self.assertTrue('propane' in species_dict)
        self.assertEqual(species_dict['methane'], 81.441)

    def test_species_output_gu2(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.gu2)
        species_dict = state._get_conc_dict()

        self.assertEqual(len(species_dict), 7)
        self.assertTrue('hydrogen' not in species_dict)
        self.assertTrue('propane' in species_dict)
        self.assertEqual(species_dict['methane'], 81.212)

    def test_species_change_conc_to_100_h2(self):
        """Updates h2 concentration but doesn't clear others"""
        state = models.State()
        state.set_fuel_mix(FuelMixType.gu2)
        state.conc_h2.value = 100

        species_dict = state._get_conc_dict()
        self.assertEqual(len(species_dict), 8)
        self.assertTrue('hydrogen' in species_dict)
        self.assertEqual(species_dict['hydrogen'], 100)
        self.assertEqual(state.conc_h2.value, 100)
        self.assertEqual(state.conc_ch4.value, 81.212)

    def test_species_change_conc_to_50_ch4(self):
        state = models.State()
        state.set_fuel_mix(FuelMixType.nist1)
        state.conc_ch4.value = 50

        species_dict = state._get_conc_dict()
        self.assertEqual(len(species_dict), 10)
        self.assertTrue('hydrogen' not in species_dict)
        self.assertEqual(species_dict['methane'], 50)
        self.assertEqual(state.conc_ch4.value, 50)
        self.assertEqual(state.conc_h2.value, 0)
        self.assertEqual(state.conc_pro.value, 0.46)
