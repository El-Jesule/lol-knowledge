"""Build optimizer: deterministic pruned search over legal builds (OPT-01..OPT-03)."""

from .identity import (
    VALID_PROFILES,
    CombatProfile,
    InferredProfile,
    infer_combat_profile,
)
from .models import (
    OBJECTIVES,
    BuildResult,
    CandidateItem,
    GoldCheckpointResult,
    OptimizeConstraints,
    OptimizeOutcome,
    PurchaseStep,
    SearchStats,
)
from .report import format_text, to_dict
from .search import default_champion_rotation, load_candidate_pool, optimize_build
from .thresholds import (
    EnemyCcLoad,
    ThresholdEvaluation,
    ThresholdOutcome,
    ThresholdSpec,
    effective_cc_seconds,
    evaluate_threshold,
    rank_evaluations,
    search_threshold,
    threshold_rank_key,
    to_build_result,
)

__all__ = [
    "OBJECTIVES",
    "BuildResult",
    "CandidateItem",
    "CombatProfile",
    "EnemyCcLoad",
    "GoldCheckpointResult",
    "InferredProfile",
    "OptimizeConstraints",
    "OptimizeOutcome",
    "PurchaseStep",
    "SearchStats",
    "ThresholdEvaluation",
    "ThresholdOutcome",
    "ThresholdSpec",
    "VALID_PROFILES",
    "default_champion_rotation",
    "effective_cc_seconds",
    "evaluate_threshold",
    "format_text",
    "infer_combat_profile",
    "load_candidate_pool",
    "optimize_build",
    "rank_evaluations",
    "search_threshold",
    "threshold_rank_key",
    "to_build_result",
    "to_dict",
]
