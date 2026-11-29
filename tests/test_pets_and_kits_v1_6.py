"""v1.6 pets and kit flecos: Ahri R takedowns and Zaahen R values."""

from __future__ import annotations

from fractions import Fraction as F
from pathlib import Path

import pytest

from lol_knowledge.errors import RotationError
from lol_knowledge.kit import load_kit, passive_contributions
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
