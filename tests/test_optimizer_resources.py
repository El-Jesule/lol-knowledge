"""Tests for in-combat mana and resource autonomy (INT-03)."""

from __future__ import annotations

from fractions import Fraction as F
from pathlib import Path

import pytest

from lol_knowledge.errors import StatsError
from lol_knowledge.kit import load_kit, parse_kit
from lol_knowledge.optimizer.resources import (
    CYCLE_ASSUMPTION,
    ResourceAutonomy,
    check_min_cycles,
    evaluate_resource_autonomy,
)
from lol_knowledge.rotation import (
    RotationOutcome,
    StepOutcome,
    Timeline,
    evaluate_rotation,
    parse_steps,
)
from lol_knowledge.scenario import Target
from lol_knowledge.stats import (
    Label,
    build_stat_sheet,
    champion_from_document,
    load_champion,
    load_issues,
    load_items,
    load_records,
)
from stats_helpers import PATCH, champion_document

ROOT = Path(__file__).resolve().parents[1]
ISSUES = load_issues(ROOT)
RECORDS = load_records(ROOT)


def _sheet(champion_id: str, level: int, item_ids: tuple[str, ...] = ()):
    loaded = tuple(load_items(ROOT, list(item_ids))) if item_ids else ()
    return build_stat_sheet(
        load_champion(ROOT, champion_id),
        level,
        loaded,
        issues=ISSUES,
        derived=RECORDS,
    )


def _target() -> Target:
    return Target(
        armor=F(0),
        magic_resist=F(0),
        stats={"max_health": F(3000), "current_health": F(3000)},
        label=Label.OFFICIAL,
        description="dummy",
        kind="champion",
    )


def _rotation(
    champion_id: str,
    sheet,
    ranks: dict[str, int],
    steps: str,
    *,
    holder_range: str,
    timeline: bool = True,
) -> RotationOutcome:
    kit = load_kit(ROOT, champion_id)
    return evaluate_rotation(
        kit,
        sheet,
        ranks,
        _target(),
        parse_steps(steps),
        None,
        holder_range=holder_range,
        timeline=timeline,
    )


def _real_autonomy(
    champion_id: str,
    sheet,
    ranks: dict[str, int],
    steps: str,
    *,
    holder_range: str,
) -> ResourceAutonomy:
    champion_data = load_champion(ROOT, champion_id)
    return evaluate_resource_autonomy(
        sheet,
        _rotation(champion_id, sheet, ranks, steps, holder_range=holder_range),
        champion_data,
        load_kit(ROOT, champion_id),
        ranks,
    )


def test_mana_item_extends_exact_cycles_and_unlocks_min_cycles():
    ranks = {"Q": 5, "W": 5, "E": 5, "R": 2}
    steps = "Q.out wait:4 W.all E R.dash"
    plain = _real_autonomy("Ahri", _sheet("Ahri", 11), ranks, steps, holder_range="ranged")
    tear = _real_autonomy(
        "Ahri", _sheet("Ahri", 11, ("3070",)), ranks, steps, holder_range="ranged"
    )

    assert plain.applicable is True
    assert plain.kind == "mana"
    assert plain.cost_per_cycle == F(285)
    assert plain.cycle_duration == F(4)
    assert plain.regen_per_cycle == F(1502, 125)
    assert plain.net_mana_per_cycle == F(-34123, 125)
    assert plain.cycles_until_oom == F(2)
    assert plain.combat_seconds_until_oom == F(8)
    assert plain.sustainable is False
    assert plain.certifiable is True
    assert plain.label is not Label.PENDING
    assert CYCLE_ASSUMPTION in plain.notes

    # The same rotation and duration: only the pool changes (+240 mana).
    assert tear.cost_per_cycle == plain.cost_per_cycle
    assert tear.regen_per_cycle == plain.regen_per_cycle
    assert tear.max_pool - plain.max_pool == F(240)
    assert tear.cycles_until_oom == F(3)
    assert tear.combat_seconds_until_oom == F(12)
    assert tear.cycles_until_oom == plain.cycles_until_oom + 1

    assert check_min_cycles(plain, F(2)) is True
    assert check_min_cycles(plain, F(3)) is False
    assert check_min_cycles(tear, F(3)) is True


@pytest.mark.parametrize(
    ("champion_id", "kind", "steps"),
    [
        ("Garen", "none", "Q"),
        ("Zed", "energy", "Q.first"),
    ],
)
def test_non_mana_champions_are_cleanly_not_applicable(champion_id: str, kind: str, steps: str):
    autonomy = _real_autonomy(
        champion_id,
        _sheet(champion_id, 11),
        {"Q": 1},
        steps,
        holder_range="melee",
    )

    assert autonomy.applicable is False
    assert autonomy.kind == kind
    assert autonomy.cost_per_cycle is None
    assert autonomy.regen_per_cycle is None
    assert autonomy.net_mana_per_cycle is None
    assert autonomy.cycle_duration is None
    assert autonomy.cycles_until_oom is None
    assert autonomy.combat_seconds_until_oom is None
    assert autonomy.sustainable is None
    assert autonomy.certifiable is True
    assert check_min_cycles(autonomy, F(1000)) is True
    assert any("not applicable" in note for note in autonomy.notes)


def test_high_regeneration_cycle_is_self_sustaining():
    ranks = {"Q": 1, "E": 1}
    autonomy = _real_autonomy(
        "Ahri",
        _sheet("Ahri", 11),
        ranks,
        "Q.out wait:40 E",
        holder_range="ranged",
    )

    assert autonomy.cycle_duration == F(40)
    assert autonomy.cost_per_cycle == F(115)
    assert autonomy.regen_per_cycle == F(3004, 25)
    assert autonomy.net_mana_per_cycle == F(129, 25)
    assert autonomy.sustainable is True
    assert autonomy.cycles_until_oom is None
    assert autonomy.combat_seconds_until_oom is None
    assert check_min_cycles(autonomy, F(10_000)) is True
    assert any("infinite" in note for note in autonomy.notes)


def test_rotation_without_timeline_is_pending_and_never_certifies():
    ranks = {"Q": 5, "W": 5, "E": 5, "R": 2}
    sheet = _sheet("Ahri", 11)
    kit = load_kit(ROOT, "Ahri")
    outcome = _rotation(
        "Ahri",
        sheet,
        ranks,
        "Q.out W.all E R.dash",
        holder_range="ranged",
        timeline=False,
    )
    autonomy = evaluate_resource_autonomy(sheet, outcome, load_champion(ROOT, "Ahri"), kit, ranks)

    assert autonomy.applicable is True
    assert autonomy.cost_per_cycle == F(285)
    assert autonomy.cycle_duration is None
    assert autonomy.regen_per_cycle is None
    assert autonomy.net_mana_per_cycle is None
    assert autonomy.cycles_until_oom is None
    assert autonomy.sustainable is None
    assert autonomy.label is Label.PENDING
    assert autonomy.certifiable is False
    assert check_min_cycles(autonomy, F(1)) is False
    assert any("no timeline" in note for note in autonomy.notes)


def _minimal_kit() -> dict:
    return {
        "schema": "lol-champion-kit/1",
        "champion": "Testchamp",
        "label": "Derivado",
        "game_version": "16.23",
        "content_version": "16.23.test",
        "abilities": {
            "Q": {
                "name": "Hechizo Q",
                "max_rank": 5,
                "cases": [
                    {
                        "id": "hit",
                        "name": "Golpe",
                        "parts": [
                            {
                                "damage_type": "magic",
                                "formula": {"op": "by_rank", "values": [50, 80, 110, 140, 170]},
                                "label": "Derivado",
                                "source": "test",
                                "damage_type_source": "test",
                            }
                        ],
                    }
                ],
                "passive_stats": [],
                "not_modelled": [],
            }
        },
    }


def _manual_outcome(steps_text: str, times: tuple[F, ...]) -> RotationOutcome:
    parsed = parse_steps(steps_text)
    outcome_steps = tuple(
        StepOutcome(
            index=index,
            step=step,
            name=step.text,
            parts=(),
            health_before=F(3000),
            label=Label.OFFICIAL,
            time=times[index - 1],
        )
        for index, step in enumerate(parsed, start=1)
    )
    return RotationOutcome(
        steps=outcome_steps,
        max_health=F(3000),
        start_health=F(3000),
        holder_range="ranged",
        label=Label.OFFICIAL,
        notes=(),
        timeline=Timeline(attack_interval=F(1), label=Label.OFFICIAL),
    )


def test_missing_costs_are_labelled_without_inventing_numbers():
    document = champion_document()
    # Q has an official Data Dragon cost; E has no kit cost and no rank is given,
    # so its exact cost is unknown and must never be assumed to be zero.
    document["spells"][0]["cost"] = [40, 40, 40, 40, 40]
    champion_data = champion_from_document(document, patch=PATCH, locale="es_ES")
    sheet = build_stat_sheet(champion_data, 1)
    kit = parse_kit(_minimal_kit())
    ranks = {"Q": 1}
    outcome = _manual_outcome("Q E", (F(0), F(4)))

    autonomy = evaluate_resource_autonomy(sheet, outcome, champion_data, kit, ranks)

    assert autonomy.applicable is True
    assert autonomy.cost_per_cycle is None
    assert autonomy.regen_per_cycle is None
    assert autonomy.net_mana_per_cycle is None
    assert autonomy.cycle_duration == F(4)
    assert autonomy.cycles_until_oom is None
    assert autonomy.sustainable is None
    assert autonomy.label is Label.PENDING
    assert autonomy.certifiable is False
    assert check_min_cycles(autonomy, F(1)) is False
    assert any("no rank provided for ability E" in note for note in autonomy.notes)


def test_champion_must_match_the_stat_sheet():
    sheet = _sheet("Ahri", 11)
    ranks = {"Q": 1}
    outcome = _rotation("Ahri", sheet, ranks, "Q.out", holder_range="ranged")
    with pytest.raises(StatsError, match="does not match"):
        evaluate_resource_autonomy(
            sheet, outcome, load_champion(ROOT, "Ryze"), load_kit(ROOT, "Ahri"), ranks
        )


def test_negative_min_cycles_is_rejected():
    autonomy = _real_autonomy("Ahri", _sheet("Ahri", 11), {"Q": 1}, "Q.out", holder_range="ranged")
    with pytest.raises(ValueError, match="min_cycles must be >= 0"):
        check_min_cycles(autonomy, F(-1))
