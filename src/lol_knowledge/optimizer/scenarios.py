"""Game-state branches and skillshot reliability of a build (INT-04).

Two questions that a single optimal build cannot answer:

* **Game state.** A build that is optimal at even gold and level may not be the
  optimal pivot when the champion is ahead or behind. :func:`evaluate_game_state_branches`
  runs the deterministic optimizer once per declared parametric branch
  (``ahead`` / ``even`` / ``behind``), each with an explicit level delta and gold
  delta over the base scenario, and reports the best legal build, its exact
  :class:`fractions.Fraction` score and the concrete item difference against
  ``even``.
* **Reliability.** A rotation that deletes a target only when every skillshot
  lands is fragile. :func:`evaluate_reliability` compares the ideal rotation with
  an explicit failure scenario where the declared slots miss, and reports the
  exact expected score for a declared hit probability together with the exact
  relative drop between the ideal and the failure case.

Everything is ``Calculado`` under assumptions written into ``notes``: the
branches are declared parametric scenarios, not measured game states, and a
"miss" removes every cast step of the declared slots from the rotation. All
arithmetic is exact ``Fraction``; ``float`` never enters a decision.
"""

from __future__ import annotations

import copy
from collections.abc import Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..damage import format_number
from ..errors import StatsError
from ..stats import ChampionData, Label, weakest
from .models import BuildResult, OptimizeConstraints
from .search import _BuildEvaluator, optimize_build

BRANCH_NAMES: tuple[str, ...] = ("ahead", "even", "behind")
EVEN_BRANCH = "even"

MIN_LEVEL = 1
MAX_LEVEL = 18

#: Default declared deltas of each parametric branch over the base scenario.
DEFAULT_AHEAD_LEVEL_DELTA = 2
DEFAULT_AHEAD_GOLD_DELTA = 1500
DEFAULT_BEHIND_LEVEL_DELTA = -2
DEFAULT_BEHIND_GOLD_DELTA = -1500

BRANCH_ASSUMPTION = (
    "assumption: ahead/even/behind are declared parametric scenarios, not measured game "
    "states; each branch applies its level delta to the base level and its gold delta to "
    "the base budget and runs the same deterministic search"
)
RELIABILITY_ASSUMPTION = (
    "assumption: a missed slot removes every cast step of that slot from the rotation; "
    "basic attacks, item actives and every other slot are unaffected"
)
EXPECTED_VALUE_FORMULA = (
    "expected_score = hit_probability * ideal_score + (1 - hit_probability) * failure_score"
)
DROP_RATIO_FORMULA = "drop_ratio = (ideal_score - failure_score) / ideal_score"


def _require_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    return value


def _clamp_level(level: int) -> int:
    return min(MAX_LEVEL, max(MIN_LEVEL, level))


def _clamp_budget(budget: int) -> int:
    return max(0, budget)


def _canonical(items: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted((str(item_id) for item_id in items), key=int))


def _coerce_probability(name: str, value: Any) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, Fraction)):
        raise ValueError(f"{name} must be an int or a Fraction within [0, 1], got {value!r}")
    probability = Fraction(value)
    if probability < 0 or probability > 1:
        raise ValueError(f"{name} must be within [0, 1], got {probability}")
    return probability


def _normalize_miss_slots(miss_slots: Sequence[str]) -> tuple[str, ...]:
    slots = tuple(str(slot).strip() for slot in miss_slots)
    if not slots:
        raise ValueError("miss_slots must declare at least one ability slot")
    if any(not slot for slot in slots):
        raise ValueError(f"miss_slots must not contain empty slots, got {miss_slots!r}")
    return tuple(dict.fromkeys(slots))


@dataclass(frozen=True)
class BranchOutcome:
    """One declared parametric game-state branch of the build optimizer (INT-04).

    ``best_build`` is the best legal build of the branch across verified and
    pending candidates; ``best_verified`` is the best verified-only build and is
    never promoted from a pending one. ``added_items`` and ``removed_items`` are
    the canonical item difference against the ``even`` branch.
    """

    name: str
    level_delta: int
    gold_delta: int
    level: int
    budget: int
    best_build: BuildResult | None
    best_verified: BuildResult | None
    added_items: tuple[str, ...] = ()
    removed_items: tuple[str, ...] = ()
    states_evaluated: int = 0
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.name not in BRANCH_NAMES:
            raise ValueError(f"branch name must be one of {BRANCH_NAMES}, got {self.name!r}")
        if not MIN_LEVEL <= self.level <= MAX_LEVEL:
            raise ValueError(f"branch level must be within [{MIN_LEVEL}, {MAX_LEVEL}]")
        if self.budget < 0:
            raise ValueError(f"branch budget must be >= 0, got {self.budget}")

    @property
    def score(self) -> Fraction | None:
        """Exact score of the best legal build, or ``None`` when none is affordable."""
        return None if self.best_build is None else self.best_build.score

    @property
    def items(self) -> tuple[str, ...]:
        """Canonical item ids of the best legal build."""
        return () if self.best_build is None else self.best_build.items

    @property
    def total_gold(self) -> int:
        """Gold of the best legal build, or ``0`` when none is affordable."""
        return 0 if self.best_build is None else self.best_build.total_gold

    @property
    def verified(self) -> bool:
        """Whether the best legal build is backed only by verifiable data."""
        return self.best_build is not None and self.best_build.verified


@dataclass(frozen=True)
class GameStateReport:
    """Best build pivot of the ahead/even/behind branches (INT-04)."""

    champion: str
    objective: str
    base_level: int
    base_budget: int
    branches: tuple[BranchOutcome, ...]
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        names = tuple(branch.name for branch in self.branches)
        if names != BRANCH_NAMES:
            raise ValueError(f"branches must be exactly {BRANCH_NAMES} in that order, got {names}")

    def branch(self, name: str) -> BranchOutcome:
        """Return the branch named ``name``."""
        for branch in self.branches:
            if branch.name == name:
                return branch
        raise KeyError(f"unknown branch {name!r}; expected one of {BRANCH_NAMES}")

    @property
    def ahead(self) -> BranchOutcome:
        return self.branch("ahead")

    @property
    def even(self) -> BranchOutcome:
        return self.branch("even")

    @property
    def behind(self) -> BranchOutcome:
        return self.branch("behind")

    @property
    def best_tilt(self) -> str | None:
        """Name of the branch with the highest exact score, or ``None`` if empty."""
        scored = [branch for branch in self.branches if branch.score is not None]
        if not scored:
            return None
        return max(scored, key=lambda branch: branch.score or Fraction(0)).name


@dataclass(frozen=True)
class ReliabilityScenario:
    """One build measured under the ideal and the declared miss rotation (INT-04)."""

    items: tuple[str, ...]
    item_names: tuple[str, ...]
    ideal_score: Fraction
    failure_score: Fraction
    expected_score: Fraction
    drop_ratio: Fraction | None
    label: Label
    missed_slots: tuple[str, ...]
    notes: tuple[str, ...] = ()

    @property
    def verified(self) -> bool:
        return self.label is not Label.PENDING


@dataclass(frozen=True)
class ReliabilityReport:
    """Reliability of one build or a candidate comparison (INT-04).

    ``label`` is the weakest label of every evaluated scenario, so a pending
    input never hides behind a verified one. ``best`` is the candidate with the
    highest exact expected score; ``most_fragile`` is the candidate with the
    largest exact ``drop_ratio``.
    """

    miss_slots: tuple[str, ...]
    hit_probability: Fraction
    failure_probability: Fraction
    scenarios: tuple[ReliabilityScenario, ...]
    best: ReliabilityScenario | None
    most_fragile: ReliabilityScenario | None
    label: Label
    notes: tuple[str, ...] = ()

    @property
    def verified(self) -> bool:
        return self.label is not Label.PENDING


def _branch_budget(base_budget: int, gold_delta: int) -> tuple[int, tuple[str, ...]]:
    raw = base_budget + gold_delta
    budget = _clamp_budget(raw)
    notes: list[str] = []
    if budget != raw:
        notes.append(f"budget clamp: base {base_budget} + delta {gold_delta} = {raw} -> {budget}")
    return budget, tuple(notes)


def _branch_level(base_level: int, level_delta: int) -> tuple[int, tuple[str, ...]]:
    raw = base_level + level_delta
    level = _clamp_level(raw)
    notes: list[str] = []
    if level != raw:
        notes.append(f"level clamp: base {base_level} + delta {level_delta} = {raw} -> {level}")
    return level, tuple(notes)


def _run_branch(
    root: Path,
    champion: ChampionData,
    objective: str,
    constraints: OptimizeConstraints,
    *,
    name: str,
    base_level: int,
    base_budget: int,
    level_delta: int,
    gold_delta: int,
    search_kwargs: dict[str, Any],
) -> BranchOutcome:
    level, level_notes = _branch_level(base_level, level_delta)
    budget, budget_notes = _branch_budget(base_budget, gold_delta)
    outcome = optimize_build(
        root,
        champion,
        level,
        objective,
        constraints=replace(constraints, budget=budget),
        **search_kwargs,
    )
    best = outcome.all_builds[0] if outcome.all_builds else None
    best_verified = outcome.verified_builds[0] if outcome.verified_builds else None
    notes = [
        f"{name}: level {level} (delta {level_delta}), budget {budget} gold (delta {gold_delta})",
        *level_notes,
        *budget_notes,
        f"search evaluated {outcome.stats.states_evaluated} states and reported "
        f"{len(outcome.all_builds)} ranked builds",
    ]
    if best is None:
        notes.append(f"{name}: no legal build fits the branch budget")
    return BranchOutcome(
        name=name,
        level_delta=level_delta,
        gold_delta=gold_delta,
        level=level,
        budget=budget,
        best_build=best,
        best_verified=best_verified,
        states_evaluated=outcome.stats.states_evaluated,
        notes=tuple(notes),
    )


def evaluate_game_state_branches(
    root: Path,
    champion: ChampionData,
    base_level: int,
    objective: str,
    *,
    constraints: OptimizeConstraints | None = None,
    ahead_level_delta: int = DEFAULT_AHEAD_LEVEL_DELTA,
    ahead_gold_delta: int = DEFAULT_AHEAD_GOLD_DELTA,
    behind_level_delta: int = DEFAULT_BEHIND_LEVEL_DELTA,
    behind_gold_delta: int = DEFAULT_BEHIND_GOLD_DELTA,
    **search_kwargs: Any,
) -> GameStateReport:
    """Run the ahead/even/behind pivots and diff their best builds (INT-04).

    ``constraints.budget`` is the base budget every branch adjusts by its gold
    delta; an explicit base budget is required because a gold delta without a
    reference is not a scenario. ``search_kwargs`` are forwarded verbatim to
    :func:`~lol_knowledge.optimizer.search.optimize_build` (``derived``, ``kit``,
    ``ranks``, ``target``, ``steps`` and so on).

    Each branch level is clamped to ``[1, 18]`` and each branch budget to
    ``>= 0``; the exact clamp is reported in the branch notes instead of being
    silently applied.
    """
    cfg = constraints or OptimizeConstraints()
    _require_int("base_level", base_level)
    _require_int("ahead_level_delta", ahead_level_delta)
    _require_int("ahead_gold_delta", ahead_gold_delta)
    _require_int("behind_level_delta", behind_level_delta)
    _require_int("behind_gold_delta", behind_gold_delta)
    if not MIN_LEVEL <= base_level <= MAX_LEVEL:
        raise ValueError(f"base_level must be within [{MIN_LEVEL}, {MAX_LEVEL}], got {base_level}")
    if cfg.budget is None:
        raise ValueError(
            "game-state branches require an explicit base budget (constraints.budget): "
            "a gold delta has no reference without it"
        )
    _require_int("constraints.budget", cfg.budget)
    if cfg.budget < 0:
        raise ValueError(f"constraints.budget must be >= 0, got {cfg.budget}")

    deltas = {
        "ahead": (ahead_level_delta, ahead_gold_delta),
        "even": (0, 0),
        "behind": (behind_level_delta, behind_gold_delta),
    }
    # ``even`` is evaluated first because every diff is measured against it.
    evaluation_order = ("even", "ahead", "behind")
    outcomes = {
        name: _run_branch(
            root,
            champion,
            objective,
            cfg,
            name=name,
            base_level=base_level,
            base_budget=cfg.budget,
            level_delta=deltas[name][0],
            gold_delta=deltas[name][1],
            search_kwargs=search_kwargs,
        )
        for name in evaluation_order
    }

    even_items = set(outcomes[EVEN_BRANCH].items)
    branches: list[BranchOutcome] = []
    for name in BRANCH_NAMES:
        outcome = outcomes[name]
        branch_items = set(outcome.items)
        added = tuple(sorted(branch_items - even_items, key=int))
        removed = tuple(sorted(even_items - branch_items, key=int))
        notes = list(outcome.notes)
        notes.append(
            "item diff against even: "
            f"added {list(added) or 'none'}, removed {list(removed) or 'none'}"
        )
        branches.append(
            replace(outcome, added_items=added, removed_items=removed, notes=tuple(notes))
        )

    report_notes = [
        BRANCH_ASSUMPTION,
        "level deltas are clamped to [1, 18] and gold deltas clamp the branch budget at >= 0",
        "the item diff compares the canonical item ids of each branch's best legal build "
        "against the even branch's best legal build",
    ]
    missing = [branch.name for branch in branches if branch.best_build is None]
    if missing:
        report_notes.append(
            "no legal build fits the declared budget in branch(es): " + ", ".join(missing)
        )
    return GameStateReport(
        champion=champion.id,
        objective=objective,
        base_level=base_level,
        base_budget=cfg.budget,
        branches=tuple(branches),
        notes=tuple(report_notes),
    )


def _evaluator_with_steps(evaluator: _BuildEvaluator, steps: Sequence[Any]) -> _BuildEvaluator:
    """Shallow copy of a build evaluator with a different rotation (INT-04).

    The copy shares every exact configuration of the source evaluator (champion,
    level, pool, runes, target, timeline, constraints) and only replaces the
    rotation and its derived caches: the source evaluator stays untouched.
    """
    clone = copy.copy(evaluator)
    clone.steps = tuple(steps)
    clone.cache = {}
    clone.evaluations = 0
    clone.has_ultimate = any(step.slot == "R" for step in clone.steps)
    return clone


def _reliability_rank_key(
    scenario: ReliabilityScenario,
) -> tuple[Any, ...]:
    """Deterministic ordering key for candidate builds: higher is better."""
    drop = scenario.drop_ratio if scenario.drop_ratio is not None else Fraction(0)
    return (
        scenario.expected_score,
        -drop,
        tuple(-int(item_id) for item_id in sorted(scenario.items, key=int)),
    )


def evaluate_reliability(
    evaluator: _BuildEvaluator,
    candidates: Sequence[Sequence[str]],
    *,
    miss_slots: Sequence[str],
    hit_probability: Fraction | int = Fraction(1),
) -> ReliabilityReport:
    """Compare the ideal and miss rotations of one or more builds (INT-04).

    ``evaluator`` must be a rotation evaluator (it carries the champion kit, the
    target and the declared steps). ``candidates`` holds the item-id sequences to
    compare; a single build is ``(item_ids,)``. ``miss_slots`` names the ability
    slots that explicitly miss; every cast step of those slots is removed from
    the failure rotation. ``hit_probability`` is the exact probability that the
    declared slots land, so ``1`` reproduces the ideal score and ``0`` the full
    failure score.

    The failure case never invents damage: if the declared slots do not appear in
    the evaluated rotation, or the evaluator cannot score the build, a
    :class:`~lol_knowledge.errors.StatsError` is raised instead of reporting a
    plausible reliability.
    """
    if not isinstance(evaluator, _BuildEvaluator):
        raise StatsError(
            f"reliability requires a rotation _BuildEvaluator, got {type(evaluator)!r}"
        )
    slots = _normalize_miss_slots(miss_slots)
    probability = _coerce_probability("hit_probability", hit_probability)
    failure_probability = 1 - probability
    ordered_candidates = tuple(
        dict.fromkeys(tuple(str(item_id) for item_id in candidate) for candidate in candidates)
    )
    if not ordered_candidates:
        raise ValueError("candidates must contain at least one build")

    evaluated_slots = {
        str(step.slot) for step in evaluator.steps if getattr(step, "slot", None) is not None
    }
    missed = tuple(slot for slot in slots if slot in evaluated_slots)
    if not missed:
        raise StatsError(
            f"none of the declared miss slots {slots} appear in the evaluated rotation "
            f"(slots present: {sorted(evaluated_slots) or 'none'}); a miss scenario would be "
            "meaningless"
        )
    ignored = tuple(slot for slot in slots if slot not in evaluated_slots)
    missed_set = set(missed)
    remaining_steps = tuple(
        step for step in evaluator.steps if str(getattr(step, "slot", None)) not in missed_set
    )
    failure_evaluator = (
        _evaluator_with_steps(evaluator, remaining_steps) if remaining_steps else None
    )

    scenarios: list[ReliabilityScenario] = []
    for item_ids in ordered_candidates:
        ideal = evaluator.evaluate(item_ids)
        if ideal is None:
            raise StatsError(f"the evaluator rejected the candidate build {item_ids}")
        if failure_evaluator is None:
            failure_score = Fraction(0)
            failure_label = ideal.label
            failure_note = (
                "the declared misses remove every cast step, so the failure rotation deals "
                "no rotation damage by construction"
            )
        else:
            failure = failure_evaluator.evaluate(item_ids)
            if failure is None:
                raise StatsError(
                    f"the evaluator rejected the failure rotation for candidate {item_ids}"
                )
            failure_score = failure.score
            failure_label = failure.label
            failure_note = (
                f"failure rotation keeps {len(remaining_steps)} of {len(evaluator.steps)} steps"
            )
        expected = probability * ideal.score + failure_probability * failure_score
        drop_ratio = None if ideal.score == 0 else (ideal.score - failure_score) / ideal.score
        notes = [
            f"ideal_score {format_number(ideal.score)}, failure_score "
            f"{format_number(failure_score)}, expected_score {format_number(expected)}",
            EXPECTED_VALUE_FORMULA,
            DROP_RATIO_FORMULA,
            failure_note,
        ]
        if drop_ratio is None:
            notes.append(
                "drop_ratio is undefined because the ideal rotation deals zero damage; "
                "the failure case is reported next to it instead"
            )
        if ignored:
            notes.append(
                "declared miss slots absent from the rotation (ignored): " + ", ".join(ignored)
            )
        scenarios.append(
            ReliabilityScenario(
                items=ideal.items,
                item_names=ideal.item_names,
                ideal_score=ideal.score,
                failure_score=failure_score,
                expected_score=expected,
                drop_ratio=drop_ratio,
                label=weakest((ideal.label, failure_label)),
                missed_slots=missed,
                notes=tuple(notes),
            )
        )

    ranked = tuple(sorted(scenarios, key=_reliability_rank_key, reverse=True))
    most_fragile = max(
        scenarios,
        key=lambda scenario: (
            scenario.drop_ratio if scenario.drop_ratio is not None else Fraction(0)
        ),
    )
    notes = [
        RELIABILITY_ASSUMPTION,
        EXPECTED_VALUE_FORMULA,
        DROP_RATIO_FORMULA,
        f"hit_probability {probability} ({format_number(probability * 100)}%) means the "
        f"declared slot(s) {list(missed)} land that often",
        "the label is the weakest label of the ideal and failure evaluations, so a pending "
        "input is never hidden by a verified one",
    ]
    return ReliabilityReport(
        miss_slots=missed,
        hit_probability=probability,
        failure_probability=failure_probability,
        scenarios=ranked,
        best=ranked[0] if ranked else None,
        most_fragile=most_fragile,
        label=weakest(tuple(scenario.label for scenario in scenarios)),
        notes=tuple(notes),
    )


__all__ = [
    "BRANCH_ASSUMPTION",
    "BRANCH_NAMES",
    "DEFAULT_AHEAD_GOLD_DELTA",
    "DEFAULT_AHEAD_LEVEL_DELTA",
    "DEFAULT_BEHIND_GOLD_DELTA",
    "DEFAULT_BEHIND_LEVEL_DELTA",
    "DROP_RATIO_FORMULA",
    "EVEN_BRANCH",
    "EXPECTED_VALUE_FORMULA",
    "MAX_LEVEL",
    "MIN_LEVEL",
    "RELIABILITY_ASSUMPTION",
    "BranchOutcome",
    "GameStateReport",
    "ReliabilityReport",
    "ReliabilityScenario",
    "evaluate_game_state_branches",
    "evaluate_reliability",
]
