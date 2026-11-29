"""Tests for Pareto frontier optimizer (OPT-08, PERF-08)."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from lol_knowledge.optimizer import BuildResult, OptimizeConstraints, optimize_build
from lol_knowledge.optimizer.pareto import classify_archetypes, dominates, pareto_frontier
from lol_knowledge.stats import Label, load_champion, load_records

ROOT = Path(__file__).resolve().parents[1]
RECORDS = load_records(ROOT)
ZEAL_ITEMS = frozenset({"3046", "3085", "3094", "3087"})


def _dominated_count(builds):
    cnt = 0
    for a in builds:
        for b in builds:
            if a is b:
                continue
            if dominates(b, a):
                cnt += 1
                break
    return cnt


def test_pareto_no_dominated():
    champ = load_champion(ROOT, "Zeri")
    cfg = OptimizeConstraints(
        slots=4,
        budget=12000,
        top=8,
        beam_width=8,
        pool_limit=12,
        secondary_objective="dps",
        jobs=1,
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    assert outcome.pareto_builds
    assert _dominated_count(outcome.pareto_builds) == 0
    assert all(len(b.items) == 4 for b in outcome.pareto_builds)
    assert all((b in outcome.verified_pareto) == b.verified for b in outcome.pareto_builds)
    assert not any(a is b for a in outcome.verified_pareto for b in outcome.pending_pareto)


def test_zeri_pareto_knee_crit():
    champ = load_champion(ROOT, "Zeri")
    cfg = OptimizeConstraints(
        slots=6,
        budget=18000,
        top=10,
        beam_width=10,
        pool_limit=16,
        secondary_objective="dps",
        jobs=1,
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    assert outcome.pareto_builds
    assert _dominated_count(outcome.pareto_builds) == 0
    # Complete 6-slot builds only (no partial builds polluting the frontier).
    assert all(len(b.items) == 6 for b in outcome.pareto_builds)
    arch = classify_archetypes(outcome.pareto_builds)
    kb = arch["knee_balanced"]
    crit = kb.metrics.get("crit_chance", 0.0)
    assert 0.75 <= crit <= 1.0, (crit, kb.items)
    assert any(iid in ZEAL_ITEMS for iid in kb.items), kb.items
    assert "3031" in kb.items, kb.items
    assert any("3046" in b.items for b in outcome.pareto_builds)


def test_classify_archetypes_pure_fraction_nash_product_no_crit_hack():
    # A balanced build with 0 crit must beat an extreme build with 100% crit.
    extreme_p = BuildResult(
        items=("1",),
        item_names=("PMax",),
        total_gold=3000,
        score=Fraction(100),
        secondary_score=Fraction(10),
        label=Label.DERIVED,
        metrics={"crit_chance": 1.0},
    )
    balanced = BuildResult(
        items=("2",),
        item_names=("Knee",),
        total_gold=3000,
        score=Fraction(80),
        secondary_score=Fraction(80),
        label=Label.DERIVED,
        metrics={"crit_chance": 0.0},
    )
    extreme_s = BuildResult(
        items=("3",),
        item_names=("SMax",),
        total_gold=3000,
        score=Fraction(10),
        secondary_score=Fraction(100),
        label=Label.DERIVED,
        metrics={"crit_chance": 1.0},
    )
    frontier = pareto_frontier([extreme_p, balanced, extreme_s])
    arch = classify_archetypes(frontier)
    assert arch["theme_maximum"].items == ("1",)
    assert arch["knee_balanced"].items == ("2",)
    assert arch["role_optimum"].items == ("3",)


def test_pareto_frontier_o_n_log_n_matches_quadratic_definition():
    builds = [
        BuildResult(("1",), ("A",), 3000, Fraction(100), Fraction(50), Label.DERIVED),
        BuildResult(("2",), ("B",), 3200, Fraction(100), Fraction(50), Label.DERIVED),  # gold dom
        BuildResult(("3",), ("C",), 2800, Fraction(90), Fraction(80), Label.DERIVED),
        BuildResult(("4",), ("D",), 2900, Fraction(85), Fraction(75), Label.DERIVED),  # dom by C
        BuildResult(("5",), ("E",), 3100, Fraction(60), Fraction(100), Label.DERIVED),
        BuildResult(("6",), ("F",), 3000, Fraction(100), Fraction(50), Label.DERIVED),  # exact tie
    ]
    pf = pareto_frontier(builds)
    assert _dominated_count(pf) == 0
    assert {b.items for b in pf} == {("1",), ("3",), ("5",), ("6",)}


def test_multi_evaluator_ornn_considers_distinct_stat_signatures():
    champ = load_champion(ROOT, "Zeri")
    cfg = OptimizeConstraints(
        slots=2,
        required_items=("3031", "3046"),
        ornn_upgrade=True,
        secondary_objective="dps",
        top=1,
        beam_width=2,
        pool_limit=4,
        jobs=1,
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    assert outcome.pareto_builds
    # 3046 (Phantom Dancer) gives AS+MS (eligible for MS upgrade?), 3031 (IE) gives AD.
    # Either way, Ornn upgrade must be selected cleanly without crashing or skipping all items.
    assert outcome.pareto_builds[0].ornn_upgraded_item in {"3031", "3046"}


def test_cache_reuse_bounded():
    champ = load_champion(ROOT, "Zeri")
    cfg = OptimizeConstraints(
        slots=4,
        budget=12000,
        top=5,
        beam_width=6,
        pool_limit=10,
        secondary_objective="dps",
        jobs=1,
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    assert outcome.stats.states_evaluated <= 50000


def test_verified_pending_separation():
    champ = load_champion(ROOT, "Zeri")
    cfg = OptimizeConstraints(
        slots=3,
        budget=9000,
        top=5,
        beam_width=6,
        pool_limit=10,
        secondary_objective="dps",
        only_verified=False,
        jobs=1,
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    for b in outcome.verified_pareto:
        assert b.verified
    for b in outcome.pending_pareto:
        assert not b.verified
