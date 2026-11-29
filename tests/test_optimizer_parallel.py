from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from lol_knowledge.duel import DuelFighterSpec
from lol_knowledge.kit import load_kit
from lol_knowledge.optimizer import OptimizeConstraints, optimize_build
from lol_knowledge.rotation import CritBase, parse_steps
from lol_knowledge.scenario import target_from_values
from lol_knowledge.stats import load_champion, load_issues, load_records

ROOT = Path(__file__).resolve().parents[1]
ISSUES = load_issues(ROOT)
RECORDS = load_records(ROOT)
Label = __import__("lol_knowledge.stats", fromlist=["Label"]).Label
CRIT_BASE = CritBase(Fraction(2), Label.DERIVED, "client record")


def _ahri():
    ch = load_champion(ROOT, "Ahri")
    kit = load_kit(ROOT, "Ahri")
    tgt = target_from_values(
        Fraction(80),
        Fraction(60),
        max_health=Fraction(2000),
        kind="champion",
        bonus_health=Fraction(300),
    )
    return ch, kit, tgt


def test_jobs_validation_errors():
    import pytest

    with pytest.raises((ValueError, Exception)):
        OptimizeConstraints(jobs=0)
    with pytest.raises((ValueError, Exception)):
        OptimizeConstraints(jobs=-1)
    with pytest.raises((ValueError, Exception)):
        OptimizeConstraints(jobs="foo")


def test_equivalence_rotation_damage():
    ch, kit, tgt = _ahri()
    base = dict(
        slots=2,
        beam_width=4,
        pool_limit=8,
        top=3,
        ornn_upgrade=True,
        purchase_curve=True,
        gold_checkpoints=(3500, 7000),
    )
    r1 = optimize_build(
        ROOT,
        ch,
        11,
        "rotation_damage",
        constraints=OptimizeConstraints(jobs=1, **base),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
        target=tgt,
        steps=parse_steps("E, Q.both, W.all, R.dash"),
        crit_base=CRIT_BASE,
        holder_range="ranged",
    )
    r4 = optimize_build(
        ROOT,
        ch,
        11,
        "rotation_damage",
        constraints=OptimizeConstraints(jobs=4, **base),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
        target=tgt,
        steps=parse_steps("E, Q.both, W.all, R.dash"),
        crit_base=CRIT_BASE,
        holder_range="ranged",
    )
    assert r1.verified_builds == r4.verified_builds
    assert r1.pending_builds == r4.pending_builds
    assert r1.pareto_builds == r4.pareto_builds
    assert r1.stats.states_evaluated == r4.stats.states_evaluated
    assert r1.notes == r4.notes


def test_equivalence_duel():
    import importlib.util

    dar_ch = load_champion(ROOT, "Darius")
    dar_kit = load_kit(ROOT, "Darius")
    ahri_kit = load_kit(ROOT, "Ahri")
    spec = importlib.util.spec_from_file_location(
        "pe", ROOT / "tests" / "test_performance_equivalence.py"
    )
    pe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pe)
    _, ahri_sh = pe._build_sheet("Ahri", 11, ["6653", "3157", "3020"], include_stacking=False)
    enemy = DuelFighterSpec(
        ahri_sh,
        ahri_kit,
        {"Q": 5, "W": 3, "E": 1, "R": 2},
        CRIT_BASE,
        parse_steps("E, Q.both, W.all"),
        holder_range="ranged",
    )
    base = dict(slots=1, beam_width=4, pool_limit=8, top=3)
    r1 = optimize_build(
        ROOT,
        dar_ch,
        11,
        "duel",
        constraints=OptimizeConstraints(jobs=1, **base),
        issues=ISSUES,
        derived=RECORDS,
        kit=dar_kit,
        ranks={"Q": 5, "W": 1, "E": 3, "R": 2},
        steps=parse_steps("attack, W, Q.blade, R.base"),
        crit_base=CRIT_BASE,
        holder_range="melee",
        duel_enemy=enemy,
        duel_max_duration=Fraction(15),
        crit_mode="explicit",
    )
    r4 = optimize_build(
        ROOT,
        dar_ch,
        11,
        "duel",
        constraints=OptimizeConstraints(jobs=4, **base),
        issues=ISSUES,
        derived=RECORDS,
        kit=dar_kit,
        ranks={"Q": 5, "W": 1, "E": 3, "R": 2},
        steps=parse_steps("attack, W, Q.blade, R.base"),
        crit_base=CRIT_BASE,
        holder_range="melee",
        duel_enemy=enemy,
        duel_max_duration=Fraction(15),
        crit_mode="explicit",
    )
    assert r1.verified_builds == r4.verified_builds
    assert r1.stats.states_evaluated == r4.stats.states_evaluated
    assert r1.notes == r4.notes


def test_equivalence_pareto():
    ch, kit, tgt = _ahri()
    base = dict(
        slots=2,
        beam_width=4,
        pool_limit=8,
        top=3,
        secondary_objective="dps",
    )
    steps = parse_steps("E, Q.both, W.all, R.dash, attack, attack")
    r1 = optimize_build(
        ROOT,
        ch,
        11,
        "move_speed",
        constraints=OptimizeConstraints(jobs=1, **base),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
        target=tgt,
        steps=steps,
        crit_base=CRIT_BASE,
        holder_range="ranged",
    )
    r4 = optimize_build(
        ROOT,
        ch,
        11,
        "move_speed",
        constraints=OptimizeConstraints(jobs=4, **base),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
        target=tgt,
        steps=steps,
        crit_base=CRIT_BASE,
        holder_range="ranged",
    )
    assert r1.verified_builds == r4.verified_builds
    assert r1.pending_builds == r4.pending_builds
    assert r1.pareto_builds == r4.pareto_builds
    assert r1.stats.states_evaluated == r4.stats.states_evaluated
    assert r1.notes == r4.notes


def test_parallel_evaluator_reuses_single_pool_and_auto_thresholds():
    import os

    from lol_knowledge.optimizer.parallel import ParallelEvaluator, resolve_jobs

    # Auto mode must stay single-process on light/Pareto searches so it never regresses jobs=1.
    assert resolve_jobs("auto", 100, objective="move_speed", slots=6) == 1
    assert (
        resolve_jobs("auto", 100, objective="move_speed", slots=6, secondary_objective="dps") == 1
    )
    assert resolve_jobs("auto", 100, objective="duel", slots=2) == 1
    if (os.cpu_count() or 1) >= 2:
        assert resolve_jobs("auto", 32, objective="duel", slots=4) >= 2

    # Single reused pool: two consecutive evaluate_many calls keep the exact same executor.
    ch, kit, tgt = _ahri()
    from lol_knowledge.objects.legality import load_item_groups
    from lol_knowledge.optimizer.search import _BuildEvaluator, load_candidate_pool

    ig = load_item_groups(ROOT)
    pool = load_candidate_pool(ROOT, ig, champion_id=ch.id)
    ev = _BuildEvaluator(
        objective="rotation_damage",
        champion=ch,
        level=11,
        pool=pool,
        item_groups=ig,
        issues=ISSUES,
        derived=RECORDS,
        assumptions=None,
        inputs={},
        kit=kit,
        ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
        target=tgt,
        steps=parse_steps("E, Q.both, W.all, R.dash"),
        crit_base=CRIT_BASE,
        holder_range="ranged",
        timeline=False,
        target_count=1,
        incoming_hits=(),
        incoming_hits_for_sheet=None,
        runes=(),
        shards=(),
        rune_data=None,
        constraints=OptimizeConstraints(slots=2, jobs=2),
    )
    with ParallelEvaluator(ev, jobs=2, context={"objective": "rotation_damage", "slots": 2}) as r:
        r.evaluate_many([("3089",), ("6653",), ("3157",), ("4645",)])
        first_exec = r._executor
        r.evaluate_many([("3089", "6653"), ("3089", "3157"), ("6653", "3157"), ("4645", "3157")])
        second_exec = r._executor
        if (os.cpu_count() or 1) >= 2:
            assert first_exec is not None
            assert second_exec is first_exec
    assert r._executor is None
