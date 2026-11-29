"""Tests for the game-state branches and skillshot reliability (INT-04)."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from lol_knowledge.errors import StatsError
from lol_knowledge.kit import load_kit
from lol_knowledge.objects.legality import load_item_groups
from lol_knowledge.optimizer import OptimizeConstraints
from lol_knowledge.optimizer.scenarios import (
    BRANCH_NAMES,
    evaluate_game_state_branches,
    evaluate_reliability,
)
from lol_knowledge.optimizer.search import _BuildEvaluator, load_candidate_pool
from lol_knowledge.rotation import CritBase, parse_steps
from lol_knowledge.scenario import Target
from lol_knowledge.stats import Label, load_champion, load_issues, load_records

ROOT = Path(__file__).resolve().parents[1]
RECORDS = load_records(ROOT)
ISSUES = load_issues(ROOT)
GROUPS = load_item_groups(ROOT)
CRIT_BASE = CritBase(Fraction(2), Label.DERIVED, "patch 26.1")
AHRI_RANKS = {"Q": 5, "W": 3, "E": 1, "R": 2}
AHRI_STEPS = "E Q.both W.all"


def _target() -> Target:
    return Target(
        armor=Fraction(60),
        magic_resist=Fraction(60),
        stats={"max_health": Fraction(2000), "current_health": Fraction(2000)},
        label=Label.OFFICIAL,
        description="champion 2000hp 60ar 60mr",
        kind="champion",
    )


def _ahri_evaluator(*, steps: str = AHRI_STEPS) -> _BuildEvaluator:
    champion = load_champion(ROOT, "Ahri")
    kit = load_kit(ROOT, "Ahri")
    assert kit is not None
    return _BuildEvaluator(
        objective="rotation_damage",
        champion=champion,
        level=11,
        pool=load_candidate_pool(ROOT, GROUPS, champion_id=champion.id),
        item_groups=GROUPS,
        issues=ISSUES,
        derived=RECORDS,
        assumptions={},
        inputs={},
        kit=kit,
        ranks=AHRI_RANKS,
        target=_target(),
        steps=parse_steps(steps),
        crit_base=CRIT_BASE,
        holder_range="ranged",
        timeline=False,
        target_count=1,
        incoming_hits=(),
        incoming_hits_for_sheet=None,
        runes=(),
        shards=(),
        rune_data=None,
        constraints=OptimizeConstraints(slots=1, jobs=1),
    )


def _darius_constraints(*, budget: int, slots: int = 2) -> OptimizeConstraints:
    return OptimizeConstraints(
        slots=slots,
        budget=budget,
        top=3,
        beam_width=8,
        pool_limit=12,
        only_verified=False,
        jobs=1,
    )


def test_branches_apply_the_declared_deltas_and_diff_against_even() -> None:
    champion = load_champion(ROOT, "Darius")
    report = evaluate_game_state_branches(
        ROOT,
        champion,
        16,
        "ability_haste",
        constraints=_darius_constraints(budget=4000),
        derived=RECORDS,
    )

    assert tuple(branch.name for branch in report.branches) == BRANCH_NAMES
    assert report.champion == "Darius"
    assert report.objective == "ability_haste"
    assert report.base_level == 16
    assert report.base_budget == 4000

    ahead = report.ahead
    even = report.even
    behind = report.behind
    assert (ahead.level_delta, ahead.gold_delta, ahead.level, ahead.budget) == (2, 1500, 18, 5500)
    assert (even.level_delta, even.gold_delta, even.level, even.budget) == (0, 0, 16, 4000)
    assert (behind.level_delta, behind.gold_delta, behind.level, behind.budget) == (
        -2,
        -1500,
        14,
        2500,
    )

    # Exact, deterministic scores of the best legal build of each branch.
    assert ahead.score == Fraction(45)
    assert even.score == Fraction(45)
    assert behind.score == Fraction(35)
    assert ahead.items == ("3171", "4628")
    assert even.items == ("3171", "4628")
    assert behind.items == ("3171", "3177")

    # Concrete item pivots against the even branch, canonical ids only.
    assert even.added_items == ()
    assert even.removed_items == ()
    assert ahead.added_items == ()
    assert ahead.removed_items == ()
    assert behind.added_items == ("3177",)
    assert behind.removed_items == ("4628",)
    assert set(behind.items) - set(even.items) == set(behind.added_items)
    assert set(even.items) - set(behind.items) == set(behind.removed_items)

    assert report.best_tilt == "ahead"
    assert all(branch.best_verified is not None for branch in report.branches)
    assert all(branch.best_build is not None and branch.verified for branch in report.branches)
    joined = " ".join(report.notes)
    assert "assumption" in joined
    assert "clamped" in joined


def test_branch_level_and_budget_clamp_safely_at_the_limits() -> None:
    champion = load_champion(ROOT, "Darius")

    # Upper level clamp: 18 + 5 -> 18, with the exact clamp reported.
    upper = evaluate_game_state_branches(
        ROOT,
        champion,
        18,
        "ability_haste",
        constraints=_darius_constraints(budget=3000, slots=1),
        derived=RECORDS,
        ahead_level_delta=5,
        ahead_gold_delta=500,
        behind_level_delta=-1,
        behind_gold_delta=-500,
    )
    assert upper.ahead.level == 18
    assert upper.ahead.budget == 3500
    assert upper.behind.level == 17
    assert upper.behind.budget == 2500
    assert any("level clamp: base 18 + delta 5 = 23 -> 18" in note for note in upper.ahead.notes)
    assert upper.ahead.score is not None and upper.even.score is not None

    # Lower level clamp and the gold floor: 1 - 2 -> 1, 1000 - 1500 -> 0.
    lower = evaluate_game_state_branches(
        ROOT,
        champion,
        1,
        "ability_haste",
        constraints=_darius_constraints(budget=1000),
        derived=RECORDS,
    )
    assert lower.ahead.level == 3
    assert lower.ahead.budget == 2500
    assert lower.ahead.score == Fraction(35)
    assert lower.even.level == 1
    assert lower.even.budget == 1000
    assert lower.even.score == Fraction(20)
    assert lower.behind.level == 1
    assert lower.behind.budget == 0
    assert lower.behind.score == Fraction(0)
    assert lower.behind.items == ()
    assert any("level clamp: base 1 + delta -2 = -1 -> 1" in note for note in lower.behind.notes)
    assert any(
        "budget clamp: base 1000 + delta -1500 = -500 -> 0" in note for note in lower.behind.notes
    )
    assert lower.behind.best_verified is not None
    assert "no legal build" not in " ".join(lower.behind.notes)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"constraints": OptimizeConstraints(slots=2)}, "explicit base budget"),
        ({"constraints": OptimizeConstraints(slots=2, budget=-1)}, "must be >= 0"),
        ({"constraints": OptimizeConstraints(slots=2, budget=4000), "base_level": 0}, "base_level"),
        (
            {"constraints": OptimizeConstraints(slots=2, budget=4000), "base_level": 19},
            "base_level",
        ),
        (
            {
                "constraints": OptimizeConstraints(slots=2, budget=4000),
                "ahead_level_delta": 1.5,
            },
            "ahead_level_delta",
        ),
        (
            {
                "constraints": OptimizeConstraints(slots=2, budget=4000),
                "behind_gold_delta": "1500",
            },
            "behind_gold_delta",
        ),
    ],
)
def test_branch_inputs_are_validated(kwargs: dict[str, Any], message: str) -> None:
    champion = load_champion(ROOT, "Darius")
    arguments: dict[str, Any] = {"constraints": OptimizeConstraints(slots=2, budget=4000)}
    arguments.update(kwargs)
    level = arguments.pop("base_level", 11)
    constraints = arguments.pop("constraints")
    with pytest.raises(ValueError, match=message):
        evaluate_game_state_branches(
            ROOT,
            champion,
            level,
            "ability_haste",
            constraints=constraints,
            derived=RECORDS,
            **arguments,
        )


def test_skillshot_miss_reports_exact_expected_value_and_drop_ratio() -> None:
    evaluator = _ahri_evaluator()
    build = ("6655",)

    ideal = evaluator.evaluate(build)
    assert ideal is not None
    assert ideal.score == Fraction(2555, 4)

    report = evaluate_reliability(
        evaluator,
        [build],
        miss_slots=("Q",),
        hit_probability=Fraction(3, 4),
    )

    [scenario] = report.scenarios
    assert report.miss_slots == ("Q",)
    assert report.hit_probability == Fraction(3, 4)
    assert report.failure_probability == Fraction(1, 4)
    assert scenario.items == build
    assert scenario.ideal_score == Fraction(2555, 4)
    assert scenario.failure_score == Fraction(2705, 8)
    assert scenario.expected_score == Fraction(18035, 32)
    assert scenario.expected_score == (
        Fraction(3, 4) * Fraction(2555, 4) + Fraction(1, 4) * Fraction(2705, 8)
    )
    assert scenario.drop_ratio == Fraction(481, 1022)
    assert scenario.drop_ratio == Fraction(2555 * 8 - 2705 * 4, 2555 * 8)
    assert scenario.drop_ratio is not None and 0 < scenario.drop_ratio < 1
    assert scenario.missed_slots == ("Q",)
    assert scenario.label is Label.DERIVED
    assert report.label is Label.DERIVED
    assert report.best == scenario
    assert report.most_fragile == scenario

    joined = " ".join(report.notes)
    assert "expected_score" in joined
    assert "drop_ratio" in joined


def test_hit_probability_endpoints_reproduce_ideal_and_failure() -> None:
    evaluator = _ahri_evaluator()
    build = ("6655",)

    certain = evaluate_reliability(evaluator, [build], miss_slots=("Q",), hit_probability=1)
    [certain_scenario] = certain.scenarios
    assert certain.hit_probability == Fraction(1)
    assert certain.failure_probability == Fraction(0)
    assert certain_scenario.expected_score == certain_scenario.ideal_score

    always_missing = evaluate_reliability(evaluator, [build], miss_slots=("Q",), hit_probability=0)
    [miss_scenario] = always_missing.scenarios
    assert always_missing.hit_probability == Fraction(0)
    assert always_missing.failure_probability == Fraction(1)
    assert miss_scenario.expected_score == miss_scenario.failure_score

    # The intrinsic fragility does not depend on the declared probability.
    assert certain_scenario.drop_ratio == miss_scenario.drop_ratio == Fraction(481, 1022)


def test_reliability_ranks_candidates_and_keeps_the_most_fragile_separate() -> None:
    evaluator = _ahri_evaluator()
    fragile = ("3089",)
    sturdier = ("6655",)

    report = evaluate_reliability(
        evaluator,
        [fragile, sturdier],
        miss_slots=("Q",),
        hit_probability=Fraction(3, 4),
    )

    assert tuple(scenario.items for scenario in report.scenarios) == (fragile, sturdier)
    assert report.best is not None and report.best.items == fragile
    assert report.best.expected_score == Fraction(183471, 320)
    assert report.most_fragile is not None and report.most_fragile.items == fragile
    assert report.most_fragile.drop_ratio == Fraction(57070, 106003)
    by_items = {scenario.items: scenario for scenario in report.scenarios}
    assert by_items[sturdier].expected_score == Fraction(18035, 32)
    assert by_items[sturdier].drop_ratio == Fraction(481, 1022)

    reversed_report = evaluate_reliability(
        evaluator,
        [sturdier, fragile],
        miss_slots=("Q",),
        hit_probability=Fraction(3, 4),
    )
    assert reversed_report.scenarios == report.scenarios
    assert reversed_report.best == report.best
    assert reversed_report.most_fragile == report.most_fragile


def test_reliability_ignores_missing_slots_only_when_some_still_miss() -> None:
    evaluator = _ahri_evaluator()
    report = evaluate_reliability(
        evaluator,
        [("6655",)],
        miss_slots=("Q", "R"),
        hit_probability=Fraction(1, 2),
    )
    [scenario] = report.scenarios
    assert report.miss_slots == ("Q",)
    assert scenario.missed_slots == ("Q",)
    assert any("absent from the rotation" in note for note in scenario.notes)
    assert scenario.failure_score < scenario.ideal_score

    both = evaluate_reliability(
        evaluator,
        [("6655",)],
        miss_slots=("Q", "W"),
        hit_probability=Fraction(1, 2),
    )
    [both_scenario] = both.scenarios
    assert both.miss_slots == ("Q", "W")
    assert both_scenario.failure_score < scenario.failure_score


@pytest.mark.parametrize(
    ("hit_probability", "message"),
    [
        (Fraction(3, 2), "within \\[0, 1\\]"),
        (Fraction(-1, 4), "within \\[0, 1\\]"),
        (1.5, "int or a Fraction"),
        (True, "int or a Fraction"),
    ],
)
def test_reliability_rejects_invalid_hit_probability(hit_probability: Any, message: str) -> None:
    evaluator = _ahri_evaluator()
    with pytest.raises(ValueError, match=message):
        evaluate_reliability(
            evaluator,
            [("6655",)],
            miss_slots=("Q",),
            hit_probability=hit_probability,
        )


def test_reliability_rejects_invalid_requests() -> None:
    evaluator = _ahri_evaluator()

    with pytest.raises(ValueError, match="at least one ability slot"):
        evaluate_reliability(evaluator, [("6655",)], miss_slots=())
    with pytest.raises(ValueError, match="empty slots"):
        evaluate_reliability(evaluator, [("6655",)], miss_slots=(" ",))
    with pytest.raises(ValueError, match="at least one build"):
        evaluate_reliability(evaluator, [], miss_slots=("Q",))
    with pytest.raises(StatsError, match="none of the declared miss slots"):
        evaluate_reliability(evaluator, [("6655",)], miss_slots=("R",))
    with pytest.raises(StatsError, match="rotation _BuildEvaluator"):
        evaluate_reliability(object(), [("6655",)], miss_slots=("Q",))  # type: ignore[arg-type]
