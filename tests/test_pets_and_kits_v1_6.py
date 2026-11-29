"""v1.6 pets and kit flecos: Ahri R takedowns and Zaahen R values."""

from __future__ import annotations

from fractions import Fraction as F
from pathlib import Path

import pytest

from lol_knowledge.errors import KitError, RotationError
from lol_knowledge.kit import load_kit, passive_contributions
from lol_knowledge.kit.model import parse_kit
from lol_knowledge.rotation import CritBase, evaluate_rotation, parse_steps
from lol_knowledge.scenario import target_from_values
from lol_knowledge.stats import (
    Label,
    build_stat_sheet,
    load_champion,
    load_issues,
    load_items,
    load_records,
)

ROOT = Path(__file__).resolve().parents[1]
AHRI_KIT = load_kit(ROOT, "Ahri")
RANKS = {"Q": 5, "W": 3, "E": 2, "R": 2}
CRIT = CritBase(F(2), Label.DERIVED, "test record")


def sheet():
    return build_stat_sheet(
        load_champion(ROOT, "Ahri"),
        11,
        load_items(ROOT, []),
        load_issues(ROOT),
        {},
        load_records(ROOT),
        passive_contributions(AHRI_KIT, RANKS),
    )


def run(steps, *, inputs=None, timeline=True):
    target = target_from_values(F(0), F(100), max_health=F(10**6), kind="champion")
    return evaluate_rotation(
        AHRI_KIT,
        sheet(),
        RANKS,
        target,
        parse_steps(steps),
        CRIT,
        inputs=inputs or {},
        timeline=timeline,
    )


def test_ahri_r_extra_recasts_with_takedowns():
    # Base: only two recasts allowed.
    with pytest.raises(RotationError, match=r"R has no recast left"):
        run("R.dash wait:1 R.recast wait:1 R.recast wait:1 R.recast", timeline=True)
    # One takedown grants one extra recast.
    outcome = run(
        "R.dash wait:1 R.recast wait:1 R.recast wait:1 R.recast",
        inputs={"champion_takedowns": 1},
        timeline=True,
    )
    assert len([s for s in outcome.steps if s.step.slot == "R"]) == 4


def test_zaahen_r_values_are_verified_in_kit():
    import json

    kit = json.loads((ROOT / "lol-knowledge/champions/Zaahen/kit.json").read_text(encoding="utf-8"))
    r = kit["abilities"]["R"]
    assert any(e["kind"] == "damage_taken_modifier" for e in r["active_effects"])
    assert any(e["kind"] == "damage_dealt_heal" for e in r["active_effects"])
    assert r["cases"][0]["parts"][0]["formula"]["operands"][0]["values"] == [250, 400, 550]
    heal = next(e for e in r["active_effects"] if e["kind"] == "damage_dealt_heal")
    assert heal["target_kind"] == "champion"


def test_zaahen_r_heals_only_champion_damage():
    ranks = {"Q": 3, "W": 1, "E": 3, "R": 3}
    champion = champion_run("Zaahen", "R.slam", ranks, target_kind="champion")
    minion = champion_run("Zaahen", "R.slam", ranks, target_kind="minion")
    assert champion.steps[0].healing > 0
    assert minion.steps[0].healing == 0
    assert step_damage(minion) > 0


def champion_run(champion, steps, ranks, *, inputs=None, target_kind="champion"):
    kit = load_kit(ROOT, champion)
    sheet = build_stat_sheet(
        load_champion(ROOT, champion),
        11,
        load_items(ROOT, []),
        load_issues(ROOT),
        {},
        load_records(ROOT),
        passive_contributions(kit, ranks),
    )
    target = target_from_values(F(0), F(100), max_health=F(10**6), kind=target_kind)
    return evaluate_rotation(
        kit,
        sheet,
        ranks,
        target,
        parse_steps(steps),
        CRIT,
        inputs=inputs or {},
        timeline=True,
    )


def step_damage(outcome, index=0):
    return sum((part.damage for part in outcome.steps[index].parts), start=F(0))


def test_annie_tibbers_aura_scales_with_declared_hits():
    ranks = {"Q": 5, "W": 5, "E": 5, "R": 3}
    one = champion_run("Annie", "R.aura_tick", ranks)
    three = champion_run("Annie", "R.aura_tick", ranks, inputs={"tibbers_aura_ticks": 3})
    assert step_damage(three) == step_damage(one) * 3
    assert any("Tibbers: 3 pet hits" in note for note in three.steps[0].parts[0].notes)


def test_azir_soldier_attacks_scale_the_soldier_case():
    ranks = {"Q": 5, "W": 5, "E": 5, "R": 3}
    one = champion_run("Azir", "W.soldier_stab", ranks)
    two = champion_run("Azir", "W.soldier_stab", ranks, inputs={"soldier_attacks": 2})
    assert step_damage(two) == step_damage(one) * 2


def test_pet_hits_must_be_positive():
    ranks = {"Q": 5, "W": 5, "E": 5, "R": 3}
    with pytest.raises(RotationError, match="pet hits must be >= 1"):
        champion_run("Annie", "R.aura_tick", ranks, inputs={"tibbers_aura_ticks": 0})


def test_pet_metadata_is_validated():
    import json

    kit = json.loads((ROOT / "lol-knowledge/champions/Annie/kit.json").read_text(encoding="utf-8"))
    pet_case = next(case for case in kit["abilities"]["R"]["cases"] if case.get("pet"))
    pet_case["pet"]["default_hits"] = 0
    with pytest.raises(KitError, match=r"default_hits must be an integer >= 1"):
        parse_kit(kit)


def test_priority_pet_kits_declare_pet_metadata():
    import json

    expected = {
        "Azir": "W",
        "Heimerdinger": "Q",
        "Zyra": "P",
        "Malzahar": "W",
        "Yorick": "R",
        "Annie": "R",
        "Ivern": "R",
        "Shaco": "W",
        "Naafiri": "P",
    }
    for champion, slot in expected.items():
        kit = json.loads(
            (ROOT / f"lol-knowledge/champions/{champion}/kit.json").read_text(encoding="utf-8")
        )
        ability = kit["abilities"][slot]
        cases = ability.get("cases") or []
        if champion == "Malzahar":
            # The voidling damage is an internal bin hash: no coefficient is invented.
            assert not cases
            assert any("entes del Vacío" in note for note in ability["not_modelled"])
            continue
        assert cases, f"{champion}.{slot} has no pet cases"
        assert any(case.get("pet") for case in cases), f"{champion}.{slot}"
        assert all(case["pet"]["default_hits"] == 1 for case in cases if case.get("pet"))
