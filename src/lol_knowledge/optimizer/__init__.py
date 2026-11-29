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

__all__ = [
    "OBJECTIVES",
    "BuildResult",
    "CandidateItem",
    "CombatProfile",
    "GoldCheckpointResult",
    "InferredProfile",
    "OptimizeConstraints",
    "OptimizeOutcome",
    "PurchaseStep",
    "SearchStats",
    "VALID_PROFILES",
    "default_champion_rotation",
    "format_text",
    "infer_combat_profile",
    "load_candidate_pool",
    "optimize_build",
    "to_dict",
]
