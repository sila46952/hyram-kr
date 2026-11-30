"""Generic station defaults used by the HyRAM QRA user interface.

These values are editable scenario defaults, not regulatory criteria.
"""

AMB_TEMP_K = 288.0
AMB_PRESSURE_PA = 101325.0
REL_HUMIDITY = 0.89

REL_PRES_700BAR_PA = 87.5e6
REL_TEMP_700BAR_K = 233.15
REL_PRES_350BAR_PA = 45.0e6
REL_TEMP_350BAR_K = 233.15

DEFAULT_LEAK_SIZES = [0.01, 0.10, 1.0, 10.0, 100.0]

STATION_OPS = {
    'num_vehicles': 100,
    'daily_fuelings': 2,
    'vehicle_days': 250,
    'occupant_hours': 2000,
    'detection_credit': 0.9,
    'num_dispensers': 2,
}


def get_700bar_defaults(pipe_inner_diam=None, rel_humid=None):
    """Return editable generic 700-bar scenario defaults."""
    return {
        'rel_species': 'h2',
        'rel_temp': REL_TEMP_700BAR_K,
        'rel_pres': REL_PRES_700BAR_PA,
        'amb_temp': AMB_TEMP_K,
        'amb_pres': AMB_PRESSURE_PA,
        'rel_humid': rel_humid,
        'pipe_inner_diam': pipe_inner_diam,
        'rel_phase': None,
        'discharge_coeff': 1.0,
        'detection_credit': STATION_OPS['detection_credit'],
        'occupant_hours': STATION_OPS['occupant_hours'],
        'nozzle_model': 'yuce',
        'overp_method': 'bst',
        'tnt_factor': 0.03,
        'bst_flame_speed': 5.2,
        'probit_thermal_id': 'eise',
        'exposure_time': 30,
        'probit_overp_id': 'head',
        'leak_sizes': DEFAULT_LEAK_SIZES,
    }


def get_350bar_defaults(pipe_inner_diam=None, rel_humid=None):
    """Return editable generic 350-bar scenario defaults."""
    defaults = get_700bar_defaults(pipe_inner_diam, rel_humid)
    defaults.update({'rel_temp': REL_TEMP_350BAR_K, 'rel_pres': REL_PRES_350BAR_PA})
    return defaults
