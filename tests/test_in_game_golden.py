"""Golden checks against the in-game measurements (QA-01, v1.7)."""

from __future__ import annotations

import json
from fractions import Fraction as F
from pathlib import Path

import pytest

from lol_knowledge.damage.report import format_number
from lol_knowledge.kit import load_kit, passive_contributions
from lol_knowledge.objects import load_catalog
from lol_knowledge.rotation import CritBase, _Rotation, evaluate_rotation, parse_steps
from lol_knowledge.runes import adaptive_stat, load_runes, shard_contributions
from lol_knowledge.scenario import target_from_values
from lol_knowledge.stats import (
    Contribution,
    Label,
    build_stat_sheet,
    load_champion,
    load_issues,
    load_items,
    load_records,
)

ROOT = Path(__file__).resolve().parents[1]
MEASUREMENTS_PATH = ROOT / "tests" / "fixtures" / "in_game_measurements.json"
DOCUMENT = json.loads(MEASUREMENTS_PATH.read_text(encoding="utf-8"))
PATCH = json.loads((ROOT / "data/current/manifest.json").read_text(encoding="utf-8"))["patch"]
MEASUREMENTS = {entry["id"]: entry for entry in DOCUMENT["measurements"]}
RUNE_DATA = load_runes(ROOT)
RECORDS = load_records(ROOT)
KIT = load_kit(ROOT, "Zaahen")
RANKS = {"Q": 5, "W": 1, "E": 5, "R": 3}
CRIT = CritBase(F(2), Label.DERIVED, "in-game fixture")
COMMON_KEYS = {
    "id",
    "scenario",
    "champion",
    "level",
    "items",
    "target",
    "status",
    "observed",
    "engine",
    "notes",
}


def champion_sheet(*items, extras=()):
    return build_stat_sheet(
        load_champion(ROOT, "Zaahen"),
        16,
        load_items(ROOT, list(items)),
        load_issues(ROOT),
        {},
        load_records(ROOT),
        (*passive_contributions(KIT, RANKS), *extras),
    )


def target(*, armor=0, mr=0, health=3000, bonus_health=None, kind="champion"):
    return target_from_values(
        F(armor),
        F(mr),
        max_health=F(health),
        bonus_health=None if bonus_health is None else F(bonus_health),
        kind=kind,
    )


def rotate(steps, *items, timeline=False, target_spec=None, extras=()):
    return evaluate_rotation(
        KIT,
        champion_sheet(*items, extras=extras),
        RANKS,
        target_spec if target_spec is not None else target(),
        parse_steps(steps),
        CRIT,
        holder_range="melee",
        timeline=timeline,
    )


def _all_values_present(value):
    if value is None:
        return False
    if isinstance(value, dict):
        return bool(value) and all(_all_values_present(item) for item in value.values())
    if isinstance(value, list):
        return bool(value) and all(_all_values_present(item) for item in value)
    return True


def test_measurement_file_header_matches_the_current_snapshot():
    assert DOCUMENT["schema"] == "lol-in-game-measurements/1"
    assert DOCUMENT["date"] == "2026-11-29"
    assert DOCUMENT["patch"] == PATCH
    assert DOCUMENT["source"].startswith("League of Legends Practice Tool")
    assert isinstance(DOCUMENT["measurements"], list)


def test_measurement_entries_have_a_strict_consistent_shape():
    ids = [entry["id"] for entry in DOCUMENT["measurements"]]
    assert len(ids) == len(set(ids)) == 12
    for entry in DOCUMENT["measurements"]:
        assert COMMON_KEYS <= set(entry) <= COMMON_KEYS | {"shards"}, entry["id"]
        assert isinstance(entry["id"], str) and entry["id"]
        assert isinstance(entry["scenario"], str) and entry["scenario"]
        assert entry["champion"] is None or (
            isinstance(entry["champion"], str) and entry["champion"]
        )
        assert entry["level"] is None or (
            isinstance(entry["level"], int) and not isinstance(entry["level"], bool)
        )
        assert isinstance(entry["items"], list)
        assert isinstance(entry["target"], dict)
        assert isinstance(entry["notes"], list)
        assert all(isinstance(note, str) and note for note in entry["notes"])


def test_statuses_keep_every_unmeasured_scenario_honest():
    by_status = {
        status: {entry["id"] for entry in DOCUMENT["measurements"] if entry["status"] == status}
        for status in ("verified", "observed_partial", "pending_measurement")
    }
    assert by_status["verified"] == {
        "RUN-03a",
        "RUN-03b",
        "OBJ-10",
        "OBJ-11b",
        "MEC-12",
        "OBS-3153",
    }
    assert by_status["observed_partial"] == {"MEC-14"}
    assert by_status["pending_measurement"] == {
        "MEC-15",
        "MEC-16",
        "MEC-19",
        "MEC-20",
        "OBJ-11a",
    }
    for entry in DOCUMENT["measurements"]:
        if entry["status"] == "pending_measurement":
            assert entry["observed"] is None
            assert entry["engine"] is None
        elif entry["status"] == "verified":
            assert _all_values_present(entry["observed"])
            assert _all_values_present(entry["engine"])
        else:
            assert _all_values_present(entry["observed"])
            assert entry["engine"] is None
            assert entry["notes"]


@pytest.mark.parametrize(
    ("measurement_id", "champion_id", "stat_name", "expected"),
    [
        ("RUN-03a", "Garen", "attack_damage", F(27, 5)),
        ("RUN-03b", "Ahri", "ability_power", F(9)),
    ],
)
def test_verified_adaptive_tie_goes_to_the_champion_default_stat(
    measurement_id, champion_id, stat_name, expected
):
    entry = MEASUREMENTS[measurement_id]
    weight = RECORDS.value(champion_id, "adaptiveforceapweight")
    assert (weight == 1) is (stat_name == "ability_power")
    chosen, label, note = adaptive_stat(F(0), F(0), weight)
    assert (chosen, label) == (stat_name, Label.DERIVED)
    assert "in_game_measurements.json" in note

    flats, percents = shard_contributions(
        [5008],
        RUNE_DATA,
        level=1,
        patch=PATCH,
        adaptive=chosen,
        adaptive_label=label,
        adaptive_note=note,
    )
    assert percents == []
    assert len(flats) == 1
    name, contribution = flats[0]
    assert name == stat_name
    assert contribution.value == expected
    assert contribution.label is Label.DERIVED
    engine_key = "bonus_attack_damage" if stat_name == "attack_damage" else "ability_power"
    assert contribution.value == F(entry["engine"][engine_key])


def test_verified_obj10_terminus_starts_with_a_light_hit():
    machine = _Rotation(
        KIT,
        champion_sheet("3302"),
        RANKS,
        target(health=3000),
        CRIT,
        "melee",
        {},
        timeline=True,
    )
    machine.run(parse_steps("attack"))
    assert machine.turns == {"juxtaposition": 1}
    assert set(machine.stacks) == {
        "3302 juxtaposition-light:armor",
        "3302 juxtaposition-light:magic_resist",
    }
    machine._set_moment(F(1))
    bonus = machine.sheet["armor"].contributions[-1]
    assert bonus.value == 8
    assert bonus.label is Label.DERIVED
    assert "light and dark hits alternate from a light one" in bonus.note


def test_verified_obj11b_giant_slayer_reaches_15_percent_at_1500_bonus_health():
    outcome = rotate(
        "attack",
        "3036",
        target_spec=target(health=2500, bonus_health=1500),
    )
    part = outcome.steps[0].parts[0]
    assert part.dealt == (("3036 giant-slayer", F(15)),)
    assert part.mitigation.damage > 0
    assert part.damage == part.mitigation.damage * F(115, 100)
    assert part.label is Label.DERIVED


def test_verified_mec12_game_rounding_matches_the_observed_212():
    exact = F(184) * F(115, 100)
    assert exact == F(1058, 5)
    assert format_number(exact) == "211.6"
    assert format_number(exact, "game") == "212"
    assert F(MEASUREMENTS["MEC-12"]["engine"]["exact"]) == exact
    assert MEASUREMENTS["MEC-12"]["engine"]["displayed_game"] == "212"


def test_verified_obs3153_ruined_king_item_damage_is_exactly_225():
    outcome = rotate("attack", "3153", target_spec=target(health=2500))
    attack, on_hit = outcome.steps[0].parts
    assert on_hit.kind == "on_hit"
    assert on_hit.source.startswith("3153")
    assert on_hit.raw == F(225)
    assert on_hit.damage == F(225)
    assert outcome.steps[0].total == attack.damage + F(225)
    assert F(MEASUREMENTS["OBS-3153"]["observed"]["item_damage"]) == F(225)


def test_pending_engine_mechanics_keep_their_honest_labels():
    # MEC-15: overkill healing is not verified.
    mec15 = rotate("attack attack", "3153", target_spec=target(health=50))
    assert mec15.healing_label is Label.PENDING
    assert any(
        "more damage than the target's remaining health" in note
        for note in mec15.steps[0].healing_notes
    )

    # MEC-16: life steal plus omnivamp on the same part is not verified.
    omnivamp = Contribution(F(5, 100), "bonus", "fixture omnivamp", Label.OFFICIAL)
    mec16 = rotate("attack", "3153", extras=(("omnivamp", omnivamp),))
    assert mec16.healing_label is Label.PENDING
    assert any(
        "life steal and omnivamp on the same damage" in note
        for note in mec16.steps[0].parts[0].healing.notes
    )

    # MEC-19: a changing attack speed while an attack is in flight is not verified.
    mec19 = rotate("attack attack attack", "3124", timeline=True)
    assert mec19.label is Label.PENDING
    assert any("attack speed changes" in note for note in mec19.notes)

    # MEC-20: whether the triggering hit benefits from a timed effect is not verified.
    mec20 = rotate("Q.first_hit attack attack", "3877", timeline=True)
    assert mec20.label is Label.PENDING
    assert any("whether that hit benefits is not verified" in note for note in mec20.notes)


def test_pending_obj11a_stays_unmeasured_and_keeps_the_catalog_note():
    catalog = load_catalog(ROOT)
    item = next(obj for obj in catalog["objects"] if obj["id"] == "6672")
    effect = next(effect for effect in item["effects"] if effect["id"] == "bring-it-down")
    assert "not verified" in effect["note"]

    outcome = rotate("attack attack attack", "6672", timeline=True)
    procs = [part for part in outcome.steps[2].parts if part.source.startswith("6672")]
    assert procs
    assert MEASUREMENTS["OBJ-11a"]["observed"] is None
