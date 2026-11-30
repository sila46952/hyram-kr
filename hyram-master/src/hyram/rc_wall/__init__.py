"""Independent HyRAM-KR(1) calculation package."""

from .m1 import BSTDataset, HyRAMPointResult, M1Result, evaluate_m1
from .m2 import DEFAULT_SHAPE_RATIO_R, M2Result, generate_duvall, generate_from_m1
from .hyram_adapter import (
    HyRAMBSTPointEvaluator,
    bst_dataset_from_hyram_model,
    evaluate_m1_from_hyram_bst_model,
    evaluate_m1_distance_sweep_from_hyram_bst_model,
)
from .pipeline import (
    RCWallPipelineResult,
    run_full_pipeline_from_hyram_bst_model,
    run_load_chain_from_hyram_bst_model,
)
from .m4 import (
    ConcreteParameters, MalvarSteelDIFProvider, MaterialModel,
    MaterialResponse, SteelParameters, StrainRateIndependentDIFProvider,
)
from .m5 import (
    M5_RESULT_VERSION, M5Result, M5SolverConfig, RCSection, ReinforcementLayer,
    ResistanceBackbone, SectionStateProvider, build_rectangular_rc_section,
    generate_moment_curvature,
)
from .m6 import (
    CallableMassDistribution, M6Result, M6SolverConfig,
    evaluate_from_m3_m5, evaluate_m6,
)
from .m7 import (
    M7Configuration, M7Result, evaluate_m7,
    pdc_2025_conventional_each_face_no_shear_database,
)
from .autoconfig import (
    AutoConfigResult, SupplementalPhysicalInput, WallDesignInput,
    derive_wall_configuration,
)
from .integration import (
    ConvergenceAudit, StructuralPipelineResult, adaptive_m5,
    run_m4_m7_pipeline,
)
from .sources import (
    SOURCE_REGISTRY, SOURCE_REGISTRY_VERSION, SourceCategory, SourceRecord,
)

__all__ = [
    "BSTDataset", "HyRAMPointResult", "M1Result", "evaluate_m1",
    "DEFAULT_SHAPE_RATIO_R", "M2Result", "generate_duvall", "generate_from_m1",
    "HyRAMBSTPointEvaluator", "bst_dataset_from_hyram_model",
    "evaluate_m1_from_hyram_bst_model",
    "evaluate_m1_distance_sweep_from_hyram_bst_model", "RCWallPipelineResult",
    "run_load_chain_from_hyram_bst_model",
    "run_full_pipeline_from_hyram_bst_model",
    "ConcreteParameters", "MalvarSteelDIFProvider", "MaterialModel",
    "MaterialResponse", "SteelParameters",
    "StrainRateIndependentDIFProvider", "M5_RESULT_VERSION", "M5Result", "M5SolverConfig",
    "RCSection", "ReinforcementLayer", "ResistanceBackbone",
    "SectionStateProvider", "build_rectangular_rc_section",
    "generate_moment_curvature", "CallableMassDistribution", "M6Result",
    "M6SolverConfig", "evaluate_from_m3_m5", "evaluate_m6",
    "M7Configuration", "M7Result", "evaluate_m7",
    "pdc_2025_conventional_each_face_no_shear_database",
    "AutoConfigResult", "SupplementalPhysicalInput", "WallDesignInput",
    "derive_wall_configuration", "ConvergenceAudit",
    "StructuralPipelineResult", "adaptive_m5", "run_m4_m7_pipeline",
    "SOURCE_REGISTRY", "SOURCE_REGISTRY_VERSION", "SourceCategory",
    "SourceRecord",
]

