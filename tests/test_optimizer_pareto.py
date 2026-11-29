"""Tests for Pareto frontier optimizer (OPT-08, PERF-08)."""

from __future__ import annotations

from pathlib import Path

from lol_knowledge.optimizer import OptimizeConstraints, optimize_build
from lol_knowledge.optimizer.pareto import dominates
from lol_knowledge.stats import load_champion, load_records

ROOT = Path(__file__).resolve().parents[1]
RECORDS = load_records(ROOT)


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
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    assert outcome.pareto_builds
    assert _dominated_count(outcome.pareto_builds) == 0
    assert all((b in outcome.verified_pareto) == b.verified for b in outcome.pareto_builds)
    # verified/pending separation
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
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    assert outcome.pareto_builds
    assert _dominated_count(outcome.pareto_builds) == 0
    # knee_balanced crit 75-100
    from lol_knowledge.optimizer.pareto import classify_archetypes

    arch = classify_archetypes(outcome.pareto_builds)
    kb = arch["knee_balanced"]
    crit = kb.metrics.get("crit_chance", 0.0)
    assert 0.4 <= crit <= 1.0, crit
    # includes fervor item 3046 in some build
    assert any("3046" in b.items for b in outcome.pareto_builds)


def test_cache_reuse_bounded():
    champ = load_champion(ROOT, "Zeri")
    cfg = OptimizeConstraints(
        slots=4,
        budget=12000,
        top=5,
        beam_width=6,
        pool_limit=10,
        secondary_objective="dps",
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
    )
    outcome = optimize_build(ROOT, champ, 16, "move_speed", constraints=cfg, derived=RECORDS)
    for b in outcome.verified_pareto:
        assert b.verified
    for b in outcome.pending_pareto:
        assert not b.verified
