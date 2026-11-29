"""Tests for threshold (satisficing) optimization and enemy CC tenacity (INT-01)."""

from __future__ import annotations

import itertools
import json
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from lol_knowledge.damage import DamageType
from lol_knowledge.defense import IncomingHit
from lol_knowledge.errors import StatsError
from lol_knowledge.kit import CC_TENACITY_IMMUNE, load_kit
from lol_knowledge.objects.legality import load_item_groups
from lol_knowledge.optimizer import OptimizeConstraints
from lol_knowledge.optimizer.search import (
    _BuildEvaluator,
    default_champion_rotation,
    load_candidate_pool,
)
from lol_knowledge.optimizer.thresholds import (
    EnemyCcLoad,
    ThresholdSpec,
    effective_cc_seconds,
    evaluate_threshold,
    search_threshold,
    to_build_result,
)
from lol_knowledge.rotation import CritBase
from lol_knowledge.scenario import target_from_values
from lol_knowledge.stats import Label, load_champion, load_issues, load_records

ROOT = Path(__file__).resolve().parents[1]
GROUPS = load_item_groups(ROOT)
RECORDS = load_records(ROOT)
ISSUES = load_issues(ROOT)
RANKS = {"Q": 5, "W": 5, "E": 5, "R": 3}

# Declared candidate pools for the acceptance scenarios (item ids, never champion rules).
DARIUS_POOL = ("3078", "3153", "3071", "3111", "3083", "6665", "3053")
CARRY_POOL = ("6655", "3089", "3135", "3157", "3111", "3065", "3083", "3143", "3165")
CARRY_PURE_DAMAGE = ("6655", "3089", "3135")
TANK_POOL = ("3065", "3083", "3111", "3143", "3053", "3075", "3068")


def _evaluator(
    champion_id: str,
    *,
    objective: str,
    slots: int,
    target_hp: Fraction | None = None,
    timeline: bool = True,
    holder_range: str = "melee",
    crit_base: CritBase | None = None,
    with_kit: bool = True,
    top: int = 10,
    beam_width: int = 32,
) -> _BuildEvaluator:
    champion = load_champion(ROOT, champion_id)
    pool = load_candidate_pool(ROOT, GROUPS, champion_id=champion.id)
    kit = load_kit(ROOT, champion_id) if with_kit else None
    steps = default_champion_rotation(kit, RANKS) if kit is not None else ()
    target = (
        target_from_values(
            Fraction(80),
            Fraction(60),
            max_health=target_hp,
            bonus_health=Fraction(0),
            kind="champion",
        )
        if target_hp is not None
        else None
    )
    return _BuildEvaluator(
        objective=objective,
        champion=champion,
        level=16,
        pool=pool,
        item_groups=GROUPS,
        issues=ISSUES,
        derived=RECORDS,
        assumptions={},
        inputs={},
        kit=kit,
        ranks=RANKS if kit is not None else {},
        target=target,
        steps=steps,
        crit_base=crit_base,
        holder_range=holder_range,
        timeline=timeline,
        target_count=1,
        incoming_hits=(),
        incoming_hits_for_sheet=None,
        runes=(),
        shards=(),
        rune_data=None,
        constraints=OptimizeConstraints(slots=slots, beam_width=beam_width, top=top, jobs=1),
    )


def _reset_kill_scenario() -> tuple[_BuildEvaluator, ThresholdSpec]:
    evaluator = _evaluator("Darius", objective="rotation_damage", slots=3, target_hp=Fraction(1400))
    spec = ThresholdSpec(
        archetype="reset_kill",
        target_hp=Fraction(1400),
        margin=Fraction(1, 20),
        max_duration=Fraction(21, 5),
        enemy_cc=(EnemyCcLoad("stun", Fraction(6, 5), source="declared enemy stun"),),
    )
    return evaluator, spec


def _evaluate_all(
    evaluator: _BuildEvaluator, spec: ThresholdSpec, pool: tuple[str, ...], slots: int
) -> list[Any]:
    cache: dict[Any, Any] = {}
    evaluations = [
        evaluate_threshold(evaluator, combo, spec, physics_cache=cache)
        for combo in itertools.combinations(pool, slots)
    ]
    return [evaluation for evaluation in evaluations if evaluation is not None]


def test_reset_kill_pattern_emerges_from_threshold_without_champion_rules() -> None:
    evaluator, spec = _reset_kill_scenario()
    outcome = search_threshold(evaluator, spec, candidate_ids=DARIUS_POOL)

    assert outcome.threshold_met
    winner = outcome.best
    assert winner is not None
    # Damage to cross the threshold + survival + tenacity/mobility emerge mathematically.
    assert winner.items == ("3078", "3083", "3111")
    assert winner.threshold_met
    assert "threshold_met: true" in " ".join(winner.notes)
    assert "effective_cc_delay_seconds" in " ".join(winner.notes)
    # Exact reporting: the 1.2 s stun reduced by 30 % tenacity delays the rotation by 0.84 s.
    assert winner.effective_cc_delay_seconds == Fraction(21, 25)
    assert winner.effective_duration_seconds == (
        winner.metrics["rotation_duration"] + Fraction(21, 25)
    )
    required = spec.required_damage
    assert required is not None
    assert winner.overkill_damage == winner.metrics["rotation_damage"] - required
    assert winner.overkill_damage is not None and winner.overkill_damage > 0

    evaluations = _evaluate_all(evaluator, spec, DARIUS_POOL, 3)
    met = [evaluation for evaluation in evaluations if evaluation.threshold_met]
    assert winner in met
    # Satisficing: the winner is not the maximum-damage build and still wins on survival.
    assert winner.metrics["rotation_damage"] < max(
        evaluation.metrics["rotation_damage"] for evaluation in met
    )
    assert winner.metrics["effective_health_mixed"] == max(
        evaluation.metrics["effective_health_mixed"] for evaluation in met
    )
    # More damage without the CC window is a rejected build, not a winner.
    overkill_without_window = [
        evaluation
        for evaluation in evaluations
        if not evaluation.threshold_met
        and evaluation.metrics["rotation_damage"] > winner.metrics["rotation_damage"]
        and "effective_duration" in evaluation.deficits
    ]
    assert overkill_without_window


def test_reset_kill_reports_exact_cc_delay_with_immune_controls() -> None:
    evaluator, _ = _reset_kill_scenario()
    spec = ThresholdSpec(
        archetype="reset_kill",
        target_hp=Fraction(1400),
        margin=Fraction(1, 20),
        max_duration=Fraction(5),
        enemy_cc=(
            EnemyCcLoad("stun", Fraction(1), source="reducible"),
            EnemyCcLoad("airborne", Fraction(3, 2), source="immune"),
            EnemyCcLoad("suppression", Fraction(6, 5), source="immune"),
        ),
    )
    evaluation = evaluate_threshold(evaluator, ("3078", "3083", "3111"), spec)
    assert evaluation is not None
    # 1.0 s * 0.7 (30 % tenacity) + 1.5 s airborne + 1.2 s suppression.
    assert evaluation.metrics["tenacity"] == Fraction(3, 10)
    assert evaluation.effective_cc_delay_seconds == Fraction(7, 10) + Fraction(3, 2) + Fraction(
        6, 5
    )


def test_survive_burst_fragile_carry_buys_only_required_defense() -> None:
    evaluator = _evaluator(
        "Ahri",
        objective="rotation_damage",
        slots=3,
        target_hp=Fraction(2000),
        holder_range="ranged",
        crit_base=CritBase(Fraction(2), Label.DERIVED, "client"),
    )
    combo = (
        IncomingHit("physical", DamageType.PHYSICAL, Fraction(1800), "declared enemy burst"),
        IncomingHit("magic", DamageType.MAGIC, Fraction(1800), "declared enemy burst"),
    )
    spec = ThresholdSpec(
        archetype="survive_burst",
        incoming_hits=combo,
        min_hp_margin=Fraction(300),
        secondary_objective="dps",
    )
    outcome = search_threshold(evaluator, spec, candidate_ids=CARRY_POOL, top=12)

    assert outcome.threshold_met
    winner = outcome.best
    assert winner is not None
    assert winner.threshold_met
    assert winner.metrics["remaining_health"] >= Fraction(300)
    assert winner.hp_margin == winner.metrics["remaining_health"] - Fraction(300)

    evaluations = _evaluate_all(evaluator, spec, CARRY_POOL, 3)
    pure_damage_items = tuple(sorted(CARRY_PURE_DAMAGE, key=int))
    pure_damage = next(
        evaluation for evaluation in evaluations if evaluation.items == pure_damage_items
    )
    assert not pure_damage.threshold_met
    assert pure_damage.deficits["remaining_health"] == Fraction(300)
    assert pure_damage.metrics["remaining_health"] == 0

    met = [evaluation for evaluation in evaluations if evaluation.threshold_met]
    # The whole remaining budget goes to damage: no met build beats the winner's DPS.
    assert winner.metrics["dps"] == max(evaluation.metrics["dps"] for evaluation in met)
    # And the winner still carries at least one item with a defensive stat.
    defensive_stats = {"health", "armor", "magic_resist"}
    pool = load_candidate_pool(ROOT, GROUPS, champion_id="Ahri")
    assert any(
        stat.stat in defensive_stats
        for item_id in winner.items
        for stat in pool[item_id].item.stats
    )


def test_frontline_hold_binds_on_exact_time_to_die() -> None:
    evaluator = _evaluator(
        "Garen", objective="ability_haste", slots=2, timeline=True, with_kit=False
    )
    hits = tuple(
        IncomingHit(
            "physical",
            DamageType.PHYSICAL,
            Fraction(1600),
            "declared enemy pressure",
            time=Fraction(second),
        )
        for second in (1, 2, 3, 4, 5, 6)
    )
    spec = ThresholdSpec(
        archetype="frontline_hold", min_survival_seconds=Fraction(6), incoming_hits=hits
    )
    outcome = search_threshold(evaluator, spec, candidate_ids=TANK_POOL, top=21)

    assert outcome.threshold_met
    winner = outcome.best
    assert winner is not None
    assert winner.threshold_met
    survived_or_late = winner.metrics.get("time_to_die")
    assert survived_or_late is None or survived_or_late >= Fraction(6)

    evaluations = _evaluate_all(evaluator, spec, TANK_POOL, 2)
    met = [evaluation for evaluation in evaluations if evaluation.threshold_met]
    assert winner.metrics["ability_haste"] == max(
        evaluation.metrics["ability_haste"] for evaluation in met
    )
    short_lived = [
        evaluation
        for evaluation in evaluations
        if not evaluation.threshold_met and evaluation.deficits["time_to_die"] == Fraction(1)
    ]
    assert short_lived


def test_tenacity_math_is_exact_and_immune_controls_keep_their_duration() -> None:
    assert "airborne" in CC_TENACITY_IMMUNE
    assert "suppression" in CC_TENACITY_IMMUNE
    for kind in ("airborne", "suppression"):
        load = EnemyCcLoad(kind, Fraction(1))
        assert not load.reducible
        assert load.effective_seconds(Fraction(0)) == Fraction(1)
        assert load.effective_seconds(Fraction(3, 10)) == Fraction(1)
        assert load.effective_seconds(Fraction(1)) == Fraction(1)

    stun = EnemyCcLoad("stun", Fraction(1))
    assert stun.reducible
    assert stun.effective_seconds(Fraction(0)) == Fraction(1)
    assert stun.effective_seconds(Fraction(3, 10)) == Fraction(7, 10)
    assert stun.effective_seconds(Fraction(1)) == Fraction(3, 10)
    assert effective_cc_seconds(Fraction(1, 2), tenacity=Fraction(1), tenacity_applies=True) == (
        Fraction(3, 10)
    )
    assert effective_cc_seconds(Fraction(1, 5), tenacity=Fraction(1), tenacity_applies=True) == (
        Fraction(1, 5)
    )
    override = EnemyCcLoad("stun", Fraction(1), tenacity_applies=False)
    assert override.effective_seconds(Fraction(9, 10)) == Fraction(1)

    with pytest.raises(ValueError, match="unknown CC kind"):
        EnemyCcLoad("banana", Fraction(1))
    with pytest.raises(ValueError, match="must last"):
        EnemyCcLoad("stun", Fraction(0))


def test_impossible_threshold_reports_exact_deficit_and_no_fake_pass() -> None:
    evaluator, _ = _reset_kill_scenario()
    spec = ThresholdSpec(
        archetype="reset_kill",
        target_hp=Fraction(100_000),
        max_duration=Fraction(5),
    )
    outcome = search_threshold(evaluator, spec, candidate_ids=DARIUS_POOL)

    assert not outcome.threshold_met
    assert outcome.best is not None
    assert not outcome.best.threshold_met
    assert all(not evaluation.threshold_met for evaluation in outcome.evaluations)
    best_damage = outcome.best.metrics["rotation_damage"]
    assert outcome.closest_deficit["rotation_damage"] == Fraction(100_000) - best_damage
    assert outcome.closest_deficit["rotation_damage"] > 0
    assert any("no legal build meets the strict threshold" in note for note in outcome.notes)
    assert "exact deficit" in " ".join(outcome.best.notes)

    reported = to_build_result(outcome.best)
    assert reported.metrics["threshold_met"] is False
    assert reported.metrics["deficit_rotation_damage_exact"] == str(
        outcome.closest_deficit["rotation_damage"]
    )


def test_oneshot_crosses_damage_threshold_and_spends_rest_on_secondary() -> None:
    evaluator = _evaluator("Darius", objective="rotation_damage", slots=3, target_hp=Fraction(1400))
    spec = ThresholdSpec(
        archetype="oneshot",
        target_hp=Fraction(1400),
        max_duration=Fraction(9, 2),
        secondary_objective="ability_haste",
    )
    outcome = search_threshold(evaluator, spec, candidate_ids=DARIUS_POOL)

    assert outcome.threshold_met
    winner = outcome.best
    assert winner is not None
    required = spec.required_damage
    assert required is not None
    assert winner.metrics["rotation_damage"] >= required
    assert winner.overkill_damage == winner.metrics["rotation_damage"] - required
    assert winner.effective_duration_seconds is not None
    assert winner.effective_duration_seconds <= Fraction(9, 2)

    evaluations = _evaluate_all(evaluator, spec, DARIUS_POOL, 3)
    met = [evaluation for evaluation in evaluations if evaluation.threshold_met]
    assert winner.metrics["ability_haste"] == max(
        evaluation.metrics["ability_haste"] for evaluation in met
    )


def test_threshold_spec_validation_rejects_incomplete_scenarios() -> None:
    with pytest.raises(ValueError, match="archetype must be one of"):
        ThresholdSpec(archetype="unkillable")
    with pytest.raises(ValueError, match="requires target_hp"):
        ThresholdSpec(archetype="oneshot")
    with pytest.raises(ValueError, match="requires max_duration"):
        ThresholdSpec(archetype="reset_kill", target_hp=Fraction(1000))
    with pytest.raises(ValueError, match="requires incoming_hits"):
        ThresholdSpec(archetype="survive_burst", min_hp_margin=Fraction(1))
    with pytest.raises(ValueError, match="min_hp_margin"):
        ThresholdSpec(
            archetype="survive_burst",
            incoming_hits=(
                IncomingHit("physical", DamageType.PHYSICAL, Fraction(100), "declared"),
            ),
        )
    with pytest.raises(ValueError, match="min_survival_seconds"):
        ThresholdSpec(archetype="frontline_hold")
    with pytest.raises(ValueError, match="margin must be"):
        ThresholdSpec(archetype="oneshot", target_hp=Fraction(1000), margin=Fraction(-1))
    with pytest.raises(ValueError, match="not computable exactly"):
        ThresholdSpec(archetype="oneshot", target_hp=Fraction(1000), secondary_objective="duel")

    evaluator, _ = _reset_kill_scenario()
    static_evaluator = _evaluator(
        "Darius", objective="rotation_damage", slots=3, target_hp=Fraction(1400), timeline=False
    )
    with pytest.raises(StatsError, match="timeline"):
        search_threshold(
            static_evaluator,
            ThresholdSpec(
                archetype="reset_kill", target_hp=Fraction(1400), max_duration=Fraction(5)
            ),
            candidate_ids=DARIUS_POOL,
        )
    with pytest.raises(StatsError, match="timeline"):
        search_threshold(
            static_evaluator,
            ThresholdSpec(archetype="oneshot", target_hp=Fraction(1400), max_duration=Fraction(5)),
            candidate_ids=DARIUS_POOL,
        )
    assert evaluator.evaluate(("3078", "3083", "3111")) is not None


def test_threshold_metrics_are_exact_fractions_and_floats_only_at_report_boundary() -> None:
    evaluator, spec = _reset_kill_scenario()
    outcome = search_threshold(evaluator, spec, candidate_ids=DARIUS_POOL)
    winner = outcome.best
    assert winner is not None
    for name, value in winner.metrics.items():
        if name == "threshold_met":
            assert isinstance(value, bool)
        else:
            assert isinstance(value, Fraction), f"{name} is not exact: {value!r}"
    assert winner.secondary_score == winner.metrics["effective_health_mixed"]
    assert winner.surplus == winner.overkill_damage

    reported = to_build_result(winner)
    assert winner.overkill_damage is not None
    assert reported.metrics["overkill_damage"] == float(winner.overkill_damage)
    assert reported.metrics["overkill_damage_exact"] == str(winner.overkill_damage)
    assert reported.metrics["effective_cc_delay_seconds_exact"] == str(
        winner.effective_cc_delay_seconds
    )
    assert json.loads(json.dumps(reported.metrics, ensure_ascii=False))["threshold_met"] is True
    assert "threshold_met: true" in " ".join(reported.notes)

    met = [evaluation for evaluation in outcome.evaluations if evaluation.threshold_met]
    assert all(evaluation.verified for evaluation in outcome.verified_evaluations)
    assert not any(evaluation.verified for evaluation in outcome.pending_evaluations)
    assert outcome.best_verified is not None
    assert outcome.best_verified.verified
    reported_all = (*outcome.verified_evaluations, *outcome.pending_evaluations)
    assert all(evaluation in outcome.evaluations for evaluation in reported_all)
    assert met
