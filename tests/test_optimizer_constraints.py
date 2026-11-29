"""Tests for OPT-07 constraints and shield_and_heal_output."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from lol_knowledge.kit import load_kit
from lol_knowledge.optimizer import OptimizeConstraints, optimize_build
from lol_knowledge.stats import Label, load_champion, load_issues, load_records

ROOT = Path(__file__).resolve().parents[1]
ISSUES = load_issues(ROOT)
RECORDS = load_records(ROOT)
HSP_ITEMS = frozenset({"2526", "3107", "3222", "3504", "6616", "6621"})


def test_objectives_present():
    from lol_knowledge.optimizer.models import OBJECTIVES

    assert {"move_speed", "ability_haste", "shield_and_heal_output"} <= OBJECTIVES


def test_optimize_constraints_fields():
    c = OptimizeConstraints(
        min_stats={"crit_chance": Fraction(1)}, max_stats={"move_speed": Fraction(420)}
    )
    assert c.min_stats["crit_chance"] == Fraction(1)
    assert c.profile == "auto"


def test_shield_and_heal_output_lulu_hsp_beats_no_hsp():
    champ = load_champion(ROOT, "Lulu")
    kit = load_kit(ROOT, "Lulu")
    ranks = {"Q": 3, "W": 1, "E": 5, "R": 2}
    with_hsp = optimize_build(
        ROOT,
        champ,
        11,
        "shield_and_heal_output",
        constraints=OptimizeConstraints(
            slots=3, budget=8000, top=3, beam_width=6, pool_limit=12, jobs=1
        ),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks=ranks,
    )
    no_hsp = optimize_build(
        ROOT,
        champ,
        11,
        "shield_and_heal_output",
        constraints=OptimizeConstraints(
            slots=3,
            budget=8000,
            top=3,
            beam_width=6,
            pool_limit=12,
            forbidden_items=tuple(sorted(HSP_ITEMS)),
            jobs=1,
        ),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks=ranks,
    )
    assert with_hsp.verified_builds and no_hsp.verified_builds
    best_hsp = with_hsp.verified_builds[0]
    best_no_hsp = no_hsp.verified_builds[0]
    assert isinstance(best_hsp.score, Fraction)
    assert best_hsp.score > 0
    assert best_hsp.score > best_no_hsp.score
    assert best_hsp.metrics["heal_and_shield_power"] > 0
    assert any(iid in HSP_ITEMS for iid in best_hsp.items)
    assert best_hsp.label is Label.DERIVED


def test_shield_and_heal_output_soraka_and_janna_exact_and_hsp_superior():
    for cid, ranks, expect_heal, expect_shield in (
        ("Soraka", {"Q": 3, "W": 5, "E": 1, "R": 2}, True, False),
        ("Janna", {"Q": 1, "W": 3, "E": 5, "R": 2}, True, True),
    ):
        champ = load_champion(ROOT, cid)
        kit = load_kit(ROOT, cid)
        res_hsp = optimize_build(
            ROOT,
            champ,
            11,
            "shield_and_heal_output",
            constraints=OptimizeConstraints(
                slots=3, budget=8000, top=3, beam_width=6, pool_limit=12, jobs=1
            ),
            issues=ISSUES,
            derived=RECORDS,
            kit=kit,
            ranks=ranks,
        )
        res_no_hsp = optimize_build(
            ROOT,
            champ,
            11,
            "shield_and_heal_output",
            constraints=OptimizeConstraints(
                slots=3,
                budget=8000,
                top=3,
                beam_width=6,
                pool_limit=12,
                forbidden_items=tuple(sorted(HSP_ITEMS)),
                jobs=1,
            ),
            issues=ISSUES,
            derived=RECORDS,
            kit=kit,
            ranks=ranks,
        )
        top_hsp = res_hsp.verified_builds[0]
        top_no_hsp = res_no_hsp.verified_builds[0]
        assert isinstance(top_hsp.score, Fraction)
        assert top_hsp.score > top_no_hsp.score, (cid, top_hsp.score, top_no_hsp.score)
        assert top_hsp.metrics["heal_and_shield_power"] > 0, cid
        assert any(iid in HSP_ITEMS for iid in top_hsp.items), (cid, top_hsp.items)
        if expect_heal:
            assert top_hsp.metrics["healing_output"] > 0, cid
        if expect_shield:
            assert top_hsp.metrics["shield_output"] > 0, cid
        assert top_hsp.label is Label.DERIVED


def test_shield_and_heal_output_respects_unlearned_ranks():
    champ = load_champion(ROOT, "Soraka")
    kit = load_kit(ROOT, "Soraka")
    with_r = optimize_build(
        ROOT,
        champ,
        11,
        "shield_and_heal_output",
        constraints=OptimizeConstraints(slots=1, top=1, beam_width=4, pool_limit=8, jobs=1),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks={"Q": 1, "W": 5, "E": 1, "R": 2},
    )
    without_r = optimize_build(
        ROOT,
        champ,
        5,
        "shield_and_heal_output",
        constraints=OptimizeConstraints(slots=1, top=1, beam_width=4, pool_limit=8, jobs=1),
        issues=ISSUES,
        derived=RECORDS,
        kit=kit,
        ranks={"Q": 1, "W": 3, "E": 1},
    )
    assert with_r.verified_builds[0].score > without_r.verified_builds[0].score > 0


def test_shield_and_heal_output_exact_fraction_and_health_scaling():
    from lol_knowledge.stats import build_stat_sheet, load_items

    lulu = load_champion(ROOT, "Lulu")
    lulu_kit = load_kit(ROOT, "Lulu")
    # Fixed single item 6621 (Dawncore) on Lulu level 11, E rank 5
    out = optimize_build(
        ROOT,
        lulu,
        11,
        "shield_and_heal_output",
        constraints=OptimizeConstraints(
            slots=1, required_items=("6621",), top=1, beam_width=2, pool_limit=4, jobs=1
        ),
        issues=ISSUES,
        derived=RECORDS,
        kit=lulu_kit,
        ranks={"Q": 1, "W": 1, "E": 5, "R": 2},
    )
    sheet = build_stat_sheet(lulu, 11, load_items(ROOT, ["6621"]), ISSUES, {}, RECORDS)
    expected = (Fraction(230) + Fraction(1, 2) * sheet["ability_power"].total()) * (
        1 + sheet["heal_and_shield_power"].total()
    )
    assert out.verified_builds[0].score == expected

    # Health scaling: Garen W shield scales with bonus health (3083 Warmog > empty build)
    garen = load_champion(ROOT, "Garen")
    garen_kit = load_kit(ROOT, "Garen")
    g_warmog = optimize_build(
        ROOT,
        garen,
        11,
        "shield_and_heal_output",
        constraints=OptimizeConstraints(
            slots=1, required_items=("3083",), top=1, beam_width=2, pool_limit=4, jobs=1
        ),
        issues=ISSUES,
        derived=RECORDS,
        kit=garen_kit,
        ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
    )
    g_sword = optimize_build(
        ROOT,
        garen,
        11,
        "shield_and_heal_output",
        constraints=OptimizeConstraints(
            slots=1, required_items=("3031",), top=1, beam_width=2, pool_limit=4, jobs=1
        ),
        issues=ISSUES,
        derived=RECORDS,
        kit=garen_kit,
        ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
    )
    assert g_warmog.verified_builds[0].score > g_sword.verified_builds[0].score > 0


def test_threshold_distance_uses_exact_fraction():
    from lol_knowledge.optimizer.models import BuildResult
    from lol_knowledge.optimizer.search import _threshold_distance

    build = BuildResult(
        items=("3046",),
        item_names=("Bailarín espectral",),
        total_gold=2650,
        score=Fraction(400),
        secondary_score=Fraction(-2650),
        label=Label.DERIVED,
        metrics={"crit_chance": Fraction(1, 4), "move_speed": Fraction(400)},
    )
    cfg = OptimizeConstraints(
        min_stats={"crit_chance": Fraction(1)},
        max_stats={"move_speed": Fraction(380)},
    )
    dist = _threshold_distance(build, cfg)
    assert isinstance(dist, Fraction)
    # crit gap = 3/4 / 1 = 3/4; ms gap = 20 / 380 = 1/19 -> 3/4 + 1/19 = 61/76
    assert dist == Fraction(61, 76)
