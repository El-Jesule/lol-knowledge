"""Data structures for the build optimizer (OPT-01, OPT-02, OPT-03)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import TYPE_CHECKING, Any

from ..stats import ItemData, Label

if TYPE_CHECKING:
    from .curve import BackSmoothness, PowerCurveScore
    from .scenarios import GameStateReport, ReliabilityReport
    from .thresholds import ThresholdOutcome, ThresholdSpec

OBJECTIVES = frozenset(
    {
        "rotation_damage",
        "dps",
        "effective_health_physical",
        "effective_health_magic",
        "effective_health_mixed",
        "time_to_die",
        "healing",
        "duel",
        "move_speed",
        "ability_haste",
        "shield_and_heal_output",
    }
)

ROTATION_OBJECTIVES = frozenset({"rotation_damage", "dps", "healing"})
EHP_OBJECTIVES = frozenset(
    {"effective_health_physical", "effective_health_magic", "effective_health_mixed"}
)
DEFENSE_OBJECTIVES = frozenset({"time_to_die"})
DUEL_OBJECTIVES = frozenset({"duel"})
STAT_OBJECTIVES = frozenset({"move_speed", "ability_haste", "shield_and_heal_output"})
TIERS = frozenset({"completed", "all"})
SCENARIOS = frozenset({"ahead", "even", "behind"})


@dataclass(frozen=True)
class OptimizeConstraints:
    """User constraints on candidate builds (OPT-01)."""

    budget: int | None = None
    slots: int = 6
    required_items: tuple[str, ...] = ()
    forbidden_items: tuple[str, ...] = ()
    require_boots: bool = False
    tier: str = "completed"
    only_verified: bool = False
    top: int = 5
    beam_width: int = 12
    pool_limit: int = 16
    damage_mix_physical: Fraction = Fraction(1, 2)
    use_item_actives: bool = False
    elixir: str | None = None
    ornn_upgrade: bool = False
    purchase_curve: bool = False
    gold_checkpoints: tuple[int, ...] = ()
    crit_mode: str = "expected"
    profile: str = "auto"
    min_stats: Mapping[str, Fraction] = field(default_factory=dict)
    max_stats: Mapping[str, Fraction] = field(default_factory=dict)
    secondary_objective: str | None = None
    pareto_with_identity: bool = False
    jobs: int | str = "auto"
    threshold_spec: ThresholdSpec | None = None
    optimize_curve: bool = False
    curve_weights: tuple[Fraction, ...] = ()
    min_cycles: Fraction | None = None
    scenario: str | None = None
    miss_slots: tuple[str, ...] = ()
    skillshot_reliability: Fraction | None = None

    def __post_init__(self) -> None:
        if self.jobs != "auto":
            if isinstance(self.jobs, bool) or not isinstance(self.jobs, int):
                raise ValueError(f"jobs must be 'auto' or an int >= 1, got {self.jobs!r}")
            if self.jobs < 1:
                raise ValueError(f"jobs must be >= 1, got {self.jobs}")
        self._validate_threshold()
        if self.min_cycles is not None and self.min_cycles < 0:
            raise ValueError(f"min_cycles must be >= 0, got {self.min_cycles}")
        if self.scenario is not None and self.scenario not in SCENARIOS:
            raise ValueError(f"scenario must be one of {sorted(SCENARIOS)}, got {self.scenario!r}")
        if self.skillshot_reliability is not None:
            if not Fraction(0) <= self.skillshot_reliability <= Fraction(1):
                raise ValueError(
                    f"skillshot_reliability must be within [0, 1], got {self.skillshot_reliability}"
                )
            if not self.miss_slots:
                raise ValueError(
                    "skillshot_reliability requires declared miss_slots: the probability "
                    "describes how often those slots land"
                )
        for index, weight in enumerate(self.curve_weights):
            if weight < 0:
                raise ValueError(f"curve weight {index} must be >= 0, got {weight}")
        if self.curve_weights and not any(weight > 0 for weight in self.curve_weights):
            raise ValueError("at least one curve weight must be positive")

    def _validate_threshold(self) -> None:
        """Check the threshold spec type without importing it at module load."""
        if self.threshold_spec is None:
            return
        from .thresholds import ThresholdSpec

        if not isinstance(self.threshold_spec, ThresholdSpec):
            raise ValueError(
                f"threshold_spec must be a ThresholdSpec, got {type(self.threshold_spec)!r}"
            )


@dataclass(frozen=True)
class CandidateItem:
    """One purchasable item pre-indexed for fast legality and budget pruning."""

    item: ItemData
    gold: int
    is_boots: bool
    is_completed: bool
    verified_clean: bool
    has_spellblade: bool
    groups: tuple[str, ...]
    required_champion: str | None = None
    slot_pinned: bool = False


@dataclass(frozen=True)
class SearchStats:
    """Measured pruning and timing metrics of one optimizer run (OPT-02)."""

    candidate_pool_size: int
    verified_pool_size: int
    states_evaluated: int
    pruned_illegal: int
    pruned_budget: int
    pruned_beam: int
    elapsed_ms: float
    strategy: str


@dataclass(frozen=True)
class BuildResult:
    """One evaluated legal build, its exact score and weakest-input label (OPT-03)."""

    items: tuple[str, ...]
    item_names: tuple[str, ...]
    total_gold: int
    score: Fraction
    secondary_score: Fraction
    label: Label
    metrics: Mapping[str, Any] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    ornn_upgraded_item: str | None = None
    elixir: str | None = None

    @property
    def verified(self) -> bool:
        return self.label is not Label.PENDING


@dataclass(frozen=True)
class PurchaseStep:
    """One incremental step in a build's step-by-step purchase curve (OPT-04)."""

    order: int
    item_id: str
    item_name: str
    item_gold: int
    cumulative_gold: int
    items_so_far: tuple[str, ...]
    score: Fraction
    delta_score: Fraction
    score_per_1000g: Fraction
    label: Label
    metrics: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GoldCheckpointResult:
    """Best legal build affordable within one gold budget checkpoint (OPT-04)."""

    gold_budget: int
    build: BuildResult | None


@dataclass(frozen=True)
class OptimizeOutcome:
    """Complete deterministic output separating verified and pending builds (OPT-03)."""

    objective: str
    champion: str
    level: int
    patch: str
    constraints: OptimizeConstraints
    verified_builds: tuple[BuildResult, ...]
    pending_builds: tuple[BuildResult, ...]
    all_builds: tuple[BuildResult, ...]
    stats: SearchStats
    label: Label
    notes: tuple[str, ...] = ()
    purchase_curve: tuple[PurchaseStep, ...] = ()
    gold_checkpoints: tuple[GoldCheckpointResult, ...] = ()
    auto_steps: tuple[str, ...] = ()
    pareto_builds: tuple[BuildResult, ...] = ()
    verified_pareto: tuple[BuildResult, ...] = ()
    pending_pareto: tuple[BuildResult, ...] = ()
    threshold: ThresholdOutcome | None = None
    curve_scores: tuple[PowerCurveScore, ...] = ()
    back_smoothness: BackSmoothness | None = None
    reliability: ReliabilityReport | None = None
    game_state: GameStateReport | None = None
