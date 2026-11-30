"""User-supplied HyRAM+ / RC-wall scenario inputs.

These are input values transcribed from the supplied scenario sheet.  They are
not HyRAM-KR defaults and the flammable-mass value is retained for audit only;
the calculation always reads the mass produced by the in-memory HyRAM+ BST
model.
"""

SCENARIO_MODEL_VERSION = "user-supplied-H2-BST-RC-wall 1.0"

FUEL_SPECIES = "H2"
STORAGE_PRESSURE_PA = 87.5e6
RELEASE_TEMPERATURE_K = 233.15
AMBIENT_PRESSURE_PA = 101325.0
AMBIENT_TEMPERATURE_K = 288.0
DISCHARGE_COEFFICIENT = 1.0
RELEASE_ANGLE_RAD = 0.0
BST_MACH_FLAME_SPEED = 5.2
LEAK_DIAMETER_M = 4.78e-3

# Reference value printed on the supplied sheet.  It is never injected into
# M1; HyRAM+ ``BST_method.flammable_mass`` remains the source of truth.
REFERENCE_FLAMMABLE_MASS_KG = 0.757

WALL_DISTANCE_M = None  # explicitly user-selected for each run
WALL_HEIGHT_M = 2.0
WALL_THICKNESS_M = 0.20
ANALYSIS_WIDTH_M = 1.0
CONCRETE_COMPRESSIVE_STRENGTH_PA = 30.0e6
CONCRETE_COVER_M = 0.040
STEEL_GRADE = "SD400"
STEEL_YIELD_STRENGTH_PA = 400.0e6
REBAR_LAYOUT = "D13@300, front/back"
