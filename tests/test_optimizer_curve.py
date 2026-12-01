"""Tests for the power curve and back smoothness analysis (INT-02)."""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import pytest

from lol_knowledge.errors import StatsError
from lol_knowledge.kit import load_kit
from lol_knowledge.objects.legality import load_item_groups
from lol_knowledge.optimizer import OptimizeConstraints, optimize_build
from lol_knowledge.optimizer.curve import (
    DEFAULT_CURVE_WEIGHTS,
    evaluate_back_smoothness,
    evaluate_power_curve,
    rank_by_curve,
)
from lol_knowledge.optimizer.models import BuildResult
from lol_knowledge.optimizer.search import (
    _BuildEvaluator,
    _compute_purchase_curve,
    _purchase_step_key,
    load_candidate_pool,
)
from lol_knowledge.rotation import parse_steps
from lol_knowledge.scenario import target_from_values
from lol_knowledge.stats import Label, load_champion, load_issues, load_records

ROOT = Path(__file__).resolve().parents[1]
ITEMS_PATH = ROOT / "data" / "current" / "items.json"
GROUPS = load_item_groups(ROOT)
RECORDS = load_records(ROOT)
ISSUES = load_issues(ROOT)


def _key(item_ids: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted(item_ids, key=int))


def _prefix_scores(build: tuple[str, ...], values: tuple[int, ...]) -> dict[tuple[str, ...], int]:
    return {build[:size]: value for size, value in enumerate(values, start=1)}


class _ScriptedEvaluator:
    """Deterministic evaluator double sharing the optimizer cache contract."""

    def __init__(
        self,
        scores: dict[tuple[str, ...], int],
        *,
        item_gold: dict[str, int] | None = None,
        rejected: tuple[tuple[str, ...], ...] = (),
    ) -> None:
        self._scores = {_key(item_ids): Fraction(score) for item_ids, score in scores.items()}
        self._item_gold = {str(key): int(value) for key, value in (item_gold or {}).items()}
        self._rejected = {_key(item_ids) for item_ids in rejected}
        self.cache: dict[tuple[str, ...], BuildResult | None] = {}
        self.evaluations = 0

    def evaluate(self, item_ids: tuple[str, ...]) -> BuildResult | None:
        key = _key(item_ids)
        if key in self.cache:
            return self.cache[key]
        self.evaluations += 1
        if key in self._rejected or key not in self._scores:
            self.cache[key] = None
            return None
        ids = tuple(sorted(key, key=int))
        result = BuildResult(
            items=ids,
            item_names=tuple(f"item {item_id}" for item_id in ids),
            total_gold=sum(self._item_gold.get(item_id, 0) for item_id in ids),
            score=self._scores[key],
            secondary_score=Fraction(0),
            label=Label.OFFICIAL,
        )
        self.cache[key] = result
        return result


def _real_evaluator(*, objective: str = "ability_haste", slots: int = 3) -> _BuildEvaluator:
    champion = load_champion(ROOT, "Darius")
    pool = load_candidate_pool(ROOT, GROUPS, champion_id=champion.id)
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
        kit=None,
        ranks={},
        target=None,
        steps=(),
        crit_base=None,
        holder_range="melee",
        timeline=False,
        target_count=1,
        incoming_hits=(),
        incoming_hits_for_sheet=None,
        runes=(),
        shards=(),
        rune_data=None,
        constraints=OptimizeConstraints(slots=slots, jobs=1),
    )


def test_power_curve_is_an_exact_weighted_mean_of_ordered_prefixes() -> None:
    build = ("1001", "1002", "1003", "1004", "1005", "1006")
    other = ("2001", "2002", "2003", "2004", "2005", "2006")
    evaluator = _ScriptedEvaluator(
        {
            **_prefix_scores(build, (60, 140, 190, 200, 205, 210)),
            **_prefix_scores(other, (50, 120, 180, 195, 203, 210)),
        }
    )

    score = evaluate_power_curve(evaluator, build)
    assert score is not None
    assert score.items == build
    assert score.weights == DEFAULT_CURVE_WEIGHTS
    assert [step.prefix_count for step in score.steps] == [1, 2, 3, 4, 5, 6]
    assert [step.items for step in score.steps] == [
        build[:1],
        build[:2],
        build[:3],
        build[:4],
        build[:5],
        build,
    ]
    assert [step.score for step in score.steps] == [
        Fraction(60),
        Fraction(140),
        Fraction(190),
        Fraction(200),
        Fraction(205),
        Fraction(210),
    ]
    assert [step.weight for step in score.steps] == list(DEFAULT_CURVE_WEIGHTS)
    assert score.curve_score == Fraction(1595, 11)
    assert score.final_score == Fraction(210)
    assert evaluator.evaluations == 6

    # The evaluator cache is reused: a second walk measures no prefix again.
    assert evaluate_power_curve(evaluator, build) == score
    assert evaluator.evaluations == 6


def test_better_early_peak_beats_equal_six_item_ceiling() -> None:
    early = ("1001", "1002", "1003", "1004", "1005", "1006")
    late = ("2001", "2002", "2003", "2004", "2005", "2006")
    evaluator = _ScriptedEvaluator(
        {
            **_prefix_scores(early, (60, 140, 190, 200, 205, 210)),
            **_prefix_scores(late, (50, 120, 180, 195, 203, 210)),
        }
    )

    early_score = evaluate_power_curve(evaluator, early)
    late_score = evaluate_power_curve(evaluator, late)
    assert early_score is not None and late_score is not None
    assert early_score.final_score == late_score.final_score == Fraction(210)
    assert early_score.curve_score == Fraction(1595, 11)
    assert late_score.curve_score == Fraction(1478, 11)
    assert rank_by_curve([late_score, early_score]) == (early_score, late_score)


def test_curve_ranking_ties_break_by_gold_then_canonical_ids() -> None:
    cheap = ("3001", "3002")
    expensive = ("4001", "4002")
    low_ids = ("5001", "5002")
    high_ids = ("5003", "5004")
    scores = {
        **_prefix_scores(cheap, (10, 30)),
        **_prefix_scores(expensive, (10, 30)),
        **_prefix_scores(low_ids, (10, 30)),
        **_prefix_scores(high_ids, (10, 30)),
    }
    evaluator = _ScriptedEvaluator(
        scores,
        item_gold={
            **{item_id: 100 for item_id in cheap},
            **{item_id: 200 for item_id in expensive},
            **{item_id: 100 for item_id in low_ids},
            **{item_id: 100 for item_id in high_ids},
        },
    )
    cheap_score = evaluate_power_curve(evaluator, cheap)
    expensive_score = evaluate_power_curve(evaluator, expensive)
    low_id_score = evaluate_power_curve(evaluator, low_ids)
    high_id_score = evaluate_power_curve(evaluator, high_ids)
    assert (
        cheap_score is not None
        and expensive_score is not None
        and low_id_score is not None
        and high_id_score is not None
    )
    assert cheap_score.curve_score == expensive_score.curve_score == Fraction(20)

    ranked = rank_by_curve([expensive_score, high_id_score, cheap_score, low_id_score])
    assert ranked == (cheap_score, low_id_score, high_id_score, expensive_score)
    # Deterministic for any input permutation.
    assert rank_by_curve([low_id_score, cheap_score, high_id_score, expensive_score]) == ranked


def test_power_curve_handles_empty_and_single_item_builds() -> None:
    evaluator = _ScriptedEvaluator({("1001",): 60})

    empty = evaluate_power_curve(evaluator, ())
    assert empty is not None
    assert empty.items == ()
    assert empty.weights == ()
    assert empty.steps == ()
    assert empty.curve_score == Fraction(0)
    assert empty.total_gold == 0
    assert empty.final_score is None
    assert "empty build" in " ".join(empty.notes)
    assert evaluator.evaluations == 0

    single = evaluate_power_curve(evaluator, ("1001",))
    assert single is not None
    assert single.weights == (Fraction(3),)
    assert len(single.steps) == 1
    assert single.steps[0].score == Fraction(60)
    assert single.curve_score == Fraction(60)
    assert single.final_score == Fraction(60)
    assert evaluator.evaluations == 1


def test_power_curve_returns_none_when_a_prefix_is_rejected() -> None:
    evaluator = _ScriptedEvaluator({("1001",): 10}, rejected=(("1001", "1002"),))
    assert evaluate_power_curve(evaluator, ("1001", "1002")) is None


@pytest.mark.parametrize(
    "weights",
    [
        (),
        (-1, 3, 2),
        (0, 0, 0),
        (3, 3),
        (1, 1.5, 2),
        (True, 2, 3),
    ],
)
def test_power_curve_rejects_invalid_weights(weights: tuple[object, ...]) -> None:
    evaluator = _ScriptedEvaluator(_prefix_scores(("1001", "1002", "1003"), (10, 20, 30)))
    with pytest.raises(ValueError):
        evaluate_power_curve(
            evaluator,
            ("1001", "1002", "1003"),
            weights=weights,  # type: ignore[arg-type]
        )


def test_power_curve_rejects_invalid_weights_for_an_empty_build() -> None:
    with pytest.raises(ValueError, match="must not be empty"):
        evaluate_power_curve(_ScriptedEvaluator({}), (), weights=())


def test_power_curve_real_evaluator_reuses_the_cache_exactly() -> None:
    evaluator = _real_evaluator()
    items = ("3003", "3171", "3071")

    score = evaluate_power_curve(evaluator, items)
    assert score is not None
    assert [step.score for step in score.steps] == [Fraction(25), Fraction(45), Fraction(65)]
    assert score.curve_score == (Fraction(3) * 25 + Fraction(3) * 45 + Fraction(2) * 65) / 8
    assert score.curve_score == Fraction(85, 2)
    assert score.total_gold == 2900 + 900 + 3000
    assert evaluator.evaluations == 3

    assert evaluate_power_curve(evaluator, items) == score
    assert evaluator.evaluations == 3


def test_back_smoothness_reads_the_official_recipe_graph() -> None:
    smoothness = evaluate_back_smoothness(("3031", "3134"), ITEMS_PATH)

    infinity_edge = smoothness.breakdown[0]
    assert infinity_edge.item_id == "3031"
    assert [(component.item_id, component.gold) for component in infinity_edge.components] == [
        ("1038", 1300),
        ("1037", 875),
        ("1018", 600),
    ]
    assert infinity_edge.combine_cost == 725
    assert infinity_edge.max_recipe_gap == 1300
    assert infinity_edge.average_component_step == Fraction(2775, 3)

    serrated_dirk = smoothness.breakdown[1]
    assert [(component.item_id, component.gold) for component in serrated_dirk.components] == [
        ("1036", 350),
        ("1036", 350),
    ]
    assert serrated_dirk.combine_cost == 300
    assert serrated_dirk.max_recipe_gap == 350
    assert serrated_dirk.average_component_step == Fraction(350)

    assert smoothness.total_gold == 4500
    assert smoothness.max_recipe_gap == 1300
    assert smoothness.max_recipe_gap > serrated_dirk.max_recipe_gap
    assert smoothness.average_component_step == Fraction(695)


def test_back_smoothness_accepts_the_repository_root_and_a_catalog_mapping() -> None:
    payload = json.loads(ITEMS_PATH.read_text(encoding="utf-8"))
    from_root = evaluate_back_smoothness(("3031",), ROOT)
    from_mapping = evaluate_back_smoothness(("3031",), payload)
    assert from_root == from_mapping


def test_back_smoothness_handles_empty_and_single_basic_item() -> None:
    empty = evaluate_back_smoothness((), ITEMS_PATH)
    assert empty.items == ()
    assert empty.total_gold == 0
    assert empty.max_recipe_gap == 0
    assert empty.average_component_step == Fraction(0)
    assert empty.breakdown == ()
    assert "empty build" in " ".join(empty.notes)

    basic = evaluate_back_smoothness(("1038",), ITEMS_PATH)
    assert basic.breakdown[0].components == ()
    assert basic.breakdown[0].combine_cost == 0
    assert basic.breakdown[0].max_recipe_gap == 1300
    assert basic.breakdown[0].average_component_step == Fraction(1300)


def test_back_smoothness_rejects_missing_items_and_malformed_recipes() -> None:
    with pytest.raises(StatsError, match="not in the Data Dragon"):
        evaluate_back_smoothness(("999999",), ITEMS_PATH)

    missing_component = {"1": {"name": "Bad", "gold": {"total": 500}, "from": ["2"]}}
    with pytest.raises(StatsError, match="not in the Data Dragon"):
        evaluate_back_smoothness(("1",), missing_component)

    components_exceed_total = {
        "1": {"name": "Bad", "gold": {"total": 100, "base": 0}, "from": ["2"]},
        "2": {"name": "Component", "gold": {"total": 200}},
    }
    with pytest.raises(StatsError, match="more than its total gold"):
        evaluate_back_smoothness(("1",), components_exceed_total)

    inconsistent_combination_cost = {
        "1": {"name": "Bad", "gold": {"total": 1000, "base": 900}, "from": ["2"]},
        "2": {"name": "Component", "gold": {"total": 300}},
    }
    with pytest.raises(StatsError, match="inconsistent"):
        evaluate_back_smoothness(("1",), inconsistent_combination_cost)

    with pytest.raises(StatsError, match="gold"):
        evaluate_back_smoothness(("1",), {"1": {"name": "No gold"}})

    with pytest.raises(TypeError):
        evaluate_back_smoothness(("1",), [])  # type: ignore[arg-type]


def test_purchase_step_key_orders_by_exact_gold_efficiency_and_handles_edge_cases() -> None:
    def _res(
        items: tuple[str, ...], score: int, gold: int, *, survived: bool = False
    ) -> BuildResult:
        return BuildResult(
            items=items,
            item_names=items,
            total_gold=gold,
            score=Fraction(score),
            secondary_score=Fraction(0),
            label=Label.OFFICIAL,
            metrics={"survived": survived},
        )

    prev = Fraction(500)
    # 2900g item with +300 delta (300/2900) beats 3500g item with +330 delta (330/3500)
    cheap_efficient = _purchase_step_key(
        "3100", _res(("3100",), 800, 2900), prev, 2900, "rotation_damage"
    )
    expensive_raw = _purchase_step_key(
        "3089", _res(("3089",), 830, 3500), prev, 3500, "rotation_damage"
    )
    assert cheap_efficient > expensive_raw

    # Free positive-gain item precedes paid positive-gain item
    free_gain = _purchase_step_key("1000", _res(("1000",), 510, 0), prev, 0, "rotation_damage")
    assert free_gain > cheap_efficient

    # Any positive gain beats zero or negative gain regardless of gold cost
    zero_gain = _purchase_step_key(
        "3020", _res(("3020",), 500, 1100), prev, 1100, "rotation_damage"
    )
    neg_gain = _purchase_step_key("3021", _res(("3021",), 480, 3000), prev, 3000, "rotation_damage")
    assert expensive_raw > zero_gain > neg_gain

    # Exact efficiency tie breaks by higher raw delta
    tie_big = _purchase_step_key("3089", _res(("3089",), 800, 3000), prev, 3000, "rotation_damage")
    tie_small = _purchase_step_key(
        "3020", _res(("3020",), 600, 1000), prev, 1000, "rotation_damage"
    )
    assert tie_big > tie_small

    # Defense objective prioritizes surviving before gold efficiency
    surv_res = _purchase_step_key(
        "3157", _res(("3157",), 550, 3250, survived=True), prev, 3250, "time_to_die"
    )
    dead_res = _purchase_step_key(
        "3020", _res(("3020",), 700, 1100, survived=False), prev, 1100, "time_to_die"
    )
    assert surv_res > dead_res


def test_gwen_burst_purchase_curve_and_optimize_curve_do_not_start_with_boots_or_rabadon() -> None:
    gwen = load_champion(ROOT, "Gwen")
    kit = load_kit(ROOT, "Gwen")
    assert kit is not None
    target = target_from_values(
        Fraction(60), Fraction(60), max_health=Fraction(2000), kind="champion"
    )
    steps = parse_steps("E attack Q.full_4_stacks R.cast1 attack R.cast2 attack R.cast3")
    ranks = {"Q": 5, "W": 1, "E": 3, "R": 2}
    pool = load_candidate_pool(ROOT, GROUPS, champion_id=gwen.id)
    ev = _BuildEvaluator(
        objective="rotation_damage",
        champion=gwen,
        level=11,
        pool=pool,
        item_groups=GROUPS,
        issues=ISSUES,
        derived=RECORDS,
        assumptions={},
        inputs={},
        kit=kit,
        ranks=ranks,
        target=target,
        steps=steps,
        crit_base=None,
        holder_range="melee",
        timeline=False,
        target_count=1,
        incoming_hits=(),
        incoming_hits_for_sheet=None,
        runes=(),
        shards=(),
        rune_data=None,
        constraints=OptimizeConstraints(slots=6, jobs=1),
    )
    canonical_build = ("3020", "3089", "3100", "3135", "4645", "6655")
    full_res = ev.evaluate(canonical_build)
    assert full_res is not None
    curve = _compute_purchase_curve(full_res, ev, pool, "rotation_damage")
    ordered_ids = [step.item_id for step in curve]
    # Exact gold efficiency places Lich Bane first, never Sorcerer's Shoes (3020) or Rabadon (3089).
    assert ordered_ids[0] == "3100"
    assert ordered_ids[0] not in {"3020", "3089"}
    assert ordered_ids.index("3089") >= 2
    assert ordered_ids.index("3020") >= 1
    assert set(ordered_ids) == set(canonical_build)
    assert curve[-1].score == full_res.score

    # optimize_curve must evaluate prefixes in gold-efficiency purchase order, not ID order.
    out = optimize_build(
        ROOT,
        gwen,
        11,
        "rotation_damage",
        constraints=OptimizeConstraints(
            slots=4,
            beam_width=4,
            pool_limit=8,
            top=2,
            require_boots=True,
            forbidden_items=("3175",),
            purchase_curve=True,
            optimize_curve=True,
            jobs=1,
        ),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks=ranks,
        target=target,
        steps=steps,
        holder_range="melee",
    )
    assert out.curve_scores
    leading_curve = out.curve_scores[0]
    assert leading_curve.items[0] not in {"3020", "3089"}
    assert out.back_smoothness is not None
    assert out.back_smoothness.items == leading_curve.items
    assert out.stats.elapsed_ms > 0


def test_scenario_and_threshold_report_real_post_search_elapsed_ms() -> None:
    garen = load_champion(ROOT, "Garen")
    scen_out = optimize_build(
        ROOT,
        garen,
        11,
        "move_speed",
        constraints=OptimizeConstraints(
            slots=2,
            budget=5000,
            beam_width=3,
            pool_limit=6,
            scenario="even",
            jobs=1,
        ),
        issues=ISSUES,
        derived=RECORDS,
    )
    assert scen_out.game_state is not None
    assert scen_out.stats.elapsed_ms > 0
