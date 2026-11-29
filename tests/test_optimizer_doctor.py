"""Tests for the build doctor / auditor (INT-05)."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import pytest

from lol_knowledge.objects.legality import check_build, load_item_groups
from lol_knowledge.optimizer import OptimizeConstraints
from lol_knowledge.optimizer.doctor import diagnose_build
from lol_knowledge.optimizer.thresholds import ThresholdSpec
from lol_knowledge.rotation import CritBase
from lol_knowledge.scenario import target_from_values
from lol_knowledge.stats import Label, load_champion

ROOT = Path(__file__).resolve().parents[1]
GROUPS = load_item_groups(ROOT)
JINX = load_champion(ROOT, "Jinx")
TARGET = target_from_values(
    Fraction(200),
    Fraction(200),
    max_health=Fraction(2500),
    bonus_health=Fraction(0),
    kind="champion",
)
CRIT = CritBase(Fraction(2), Label.OFFICIAL, "tests")
SUBOPTIMAL = ("3031", "3072", "6670")
CONSTRAINTS = OptimizeConstraints(slots=3, jobs=1)


def _diagnose(
    champion: str,
    items: tuple[str, ...],
    *,
    target=TARGET,
    threshold: ThresholdSpec | None = None,
    constraints: OptimizeConstraints | None = None,
    holder_range: str | None = "ranged",
):
    return diagnose_build(
        ROOT,
        champion,
        16,
        items,
        "rotation_damage",
        target=target,
        threshold=threshold,
        constraints=constraints,
        crit_base=CRIT,
        holder_range=holder_range,
    )


@pytest.fixture(scope="module")
def jinx_diagnosis():
    """The deliberately suboptimal build audited once for the read-only checks."""
    return _diagnose("Jinx", SUBOPTIMAL, constraints=CONSTRAINTS)


def test_suboptimal_build_offers_superior_legal_one_swap(jinx_diagnosis) -> None:
    diagnosis = jinx_diagnosis
    assert diagnosis.legal
    assert diagnosis.violations == ()
    assert diagnosis.swaps, "a build with no percent penetration must offer a better swap"
    assert len(diagnosis.swaps) <= 3
    assert not diagnosis.penetration.has_percent_penetration
    assert diagnosis.penetration.percent_item is not None
    assert diagnosis.penetration.percent_delta_score is not None
    assert diagnosis.penetration.percent_delta_score > 0
    for swap in diagnosis.swaps:
        assert isinstance(swap.delta_score, Fraction)
        assert swap.delta_score > 0
        assert isinstance(swap.delta_gold, int)
        assert swap.removed_item in SUBOPTIMAL
        assert swap.added_item not in SUBOPTIMAL
        assert swap.explanation
        candidate = [item_id for item_id in SUBOPTIMAL if item_id != swap.removed_item]
        candidate.append(swap.added_item)
        report = check_build(tuple(candidate), GROUPS, patch=JINX.patch, champion=JINX.id)
        assert report.legal, report.violations
    deltas = [swap.delta_score for swap in diagnosis.swaps]
    assert deltas == sorted(deltas, reverse=True)


def test_overkill_diagnosis_reports_the_exact_surplus() -> None:
    target = target_from_values(
        Fraction(200), Fraction(200), max_health=Fraction(1000), kind="champion"
    )
    diagnosis = _diagnose("Jinx", SUBOPTIMAL, target=target, constraints=CONSTRAINTS)
    overkill = diagnosis.overkill
    assert overkill.damage is not None
    assert overkill.target_hp == Fraction(1000)
    assert overkill.damage > Fraction(1000)
    assert overkill.surplus == overkill.damage - Fraction(1000)
    assert overkill.surplus > 0
    assert overkill.deficit == Fraction(0)
    assert overkill.threshold_met is True


def test_overkill_diagnosis_reports_the_exact_deficit() -> None:
    target = target_from_values(
        Fraction(200), Fraction(200), max_health=Fraction(5000), kind="champion"
    )
    diagnosis = _diagnose("Jinx", SUBOPTIMAL, target=target, constraints=CONSTRAINTS)
    overkill = diagnosis.overkill
    assert overkill.damage is not None
    assert overkill.surplus == overkill.damage - Fraction(5000)
    assert overkill.surplus < 0
    assert overkill.deficit == Fraction(5000) - overkill.damage
    assert overkill.threshold_met is False


def test_threshold_spec_drives_the_requirement() -> None:
    spec = ThresholdSpec(archetype="oneshot", target_hp=Fraction(1000), margin=Fraction(1, 20))
    diagnosis = _diagnose("Jinx", SUBOPTIMAL, threshold=spec, constraints=CONSTRAINTS)
    overkill = diagnosis.overkill
    assert overkill.target_hp == Fraction(1000)
    assert overkill.required_damage == Fraction(1050)
    assert overkill.surplus == overkill.damage - Fraction(1000)
    assert overkill.threshold_met is True
    assert any("overkill" in note for note in overkill.notes)


def test_mana_diagnosis_separates_mana_and_resourceless_champions() -> None:
    mage = _diagnose(
        "Ahri",
        ("6655", "3089", "3157"),
        constraints=OptimizeConstraints(slots=3, jobs=1),
    )
    assert mage.resource.evaluated
    assert mage.resource.applicable
    assert mage.resource.resource_kind == "mana"
    assert mage.resource.cost_per_cycle is not None
    assert mage.resource.cost_per_cycle > 0
    assert mage.resource.ehp_physical is not None
    assert mage.resource.ehp_magic is not None
    assert mage.resource.ehp_physical > 0
    assert mage.resource.ehp_magic > 0
    assert mage.resource.bottleneck is not None
    assert any("mana" in note for note in mage.resource.notes)

    garen = _diagnose(
        "Garen",
        ("3031", "3072"),
        constraints=OptimizeConstraints(slots=2, jobs=1),
        holder_range="melee",
    )
    assert garen.resource.evaluated
    assert not garen.resource.applicable
    assert garen.resource.resource_kind != "mana"
    assert garen.resource.bottleneck is None
    assert any("not mana" in note for note in garen.resource.notes)


def test_percent_penetration_is_detected_when_present() -> None:
    with_percent = _diagnose(
        "Jinx",
        ("3031", "3072", "3036"),
        constraints=CONSTRAINTS,
    )
    assert with_percent.legal
    assert with_percent.penetration.has_percent_penetration
    assert with_percent.penetration.damage_type == "physical"
    assert with_percent.penetration.target_resist == Fraction(200)
    assert with_percent.penetration.recommendation == "already_has_percent_penetration"


def test_empty_build_is_reported_without_crashing() -> None:
    diagnosis = _diagnose("Jinx", (), constraints=OptimizeConstraints(jobs=1))
    assert diagnosis.legal
    assert diagnosis.swaps == ()
    assert isinstance(diagnosis.score, Fraction)
    assert diagnosis.score > 0
    assert diagnosis.overkill.damage is not None
    assert diagnosis.item_names == ()
    assert any("empty build" in note for note in diagnosis.notes)


def test_illegal_build_and_missing_item_are_reported() -> None:
    illegal = _diagnose("Jinx", ("3031", "3031", "3031"), constraints=CONSTRAINTS)
    assert not illegal.legal
    assert illegal.violations
    assert illegal.swaps == ()
    assert illegal.score == Fraction(0)

    missing = _diagnose("Jinx", ("3031", "999999"), constraints=CONSTRAINTS)
    assert not missing.legal
    assert any("999999" in violation for violation in missing.violations)
    assert missing.swaps == ()
    assert missing.score == Fraction(0)


def test_swap_scan_is_deterministic(jinx_diagnosis) -> None:
    repeated = _diagnose("Jinx", SUBOPTIMAL, constraints=CONSTRAINTS)
    assert repeated == jinx_diagnosis
    assert repeated.swaps == jinx_diagnosis.swaps
    assert [swap.added_item for swap in repeated.swaps] == [
        swap.added_item for swap in jinx_diagnosis.swaps
    ]


def test_diagnostics_use_exact_fractions(jinx_diagnosis) -> None:
    diagnosis = jinx_diagnosis
    assert isinstance(diagnosis.score, Fraction)
    assert isinstance(diagnosis.overkill.damage, Fraction)
    assert isinstance(diagnosis.overkill.surplus, Fraction)
    assert isinstance(diagnosis.overkill.deficit, Fraction)
    assert isinstance(diagnosis.penetration.percent_delta_score, Fraction)
    assert isinstance(diagnosis.penetration.flat_delta_score, Fraction)
    assert isinstance(diagnosis.resource.ehp_physical, Fraction)
    assert isinstance(diagnosis.resource.ehp_magic, Fraction)
    assert isinstance(diagnosis.resource.ehp_mixed, Fraction)
    assert isinstance(diagnosis.resource.cycles_until_oom, Fraction)
    assert all(isinstance(swap.delta_score, Fraction) for swap in diagnosis.swaps)
