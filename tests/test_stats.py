"""Senna DAT-04: no blocked combat stats with mist_stacks=0 default, 60 or 120.

Every command runs against the real snapshot, derived records and Senna kit. The
expected values are exact: base AD 50 with confirmed 0 growth, +0.75 AD per Mist
stack, +20 range and +10 percentage points of crit chance per 20 stacks.
"""

from __future__ import annotations

import json
from fractions import Fraction as F
from pathlib import Path

import pytest

from lol_knowledge.cli import main

ROOT = Path(__file__).resolve().parents[1]
LEVELS = (1, 11, 16)
MIST = (None, 60, 120)
RANKS = {1: 1, 11: 5, 16: 5}


def run(capsys, *args):
    code = main([*args, "--root", str(ROOT), "--json"])
    captured = capsys.readouterr()
    return code, captured


def _mist_args(mist: int | None) -> list[str]:
    return [] if mist is None else ["--input", f"mist_stacks={mist}"]


def _expected(mist: int | None) -> tuple[F, F, F, F]:
    stacks = 0 if mist is None else mist
    bonus = stacks // 20
    attack_damage = F(50) + F(3, 4) * stacks
    attack_range = F(600) + 20 * bonus
    crit_chance = F(min(bonus * 10, 100), 100)
    life_steal = F(max(bonus * 10 - 100, 0) * 35, 10000)
    return attack_damage, attack_range, crit_chance, life_steal


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("mist", MIST)
def test_stats_has_no_blocked_stat(capsys, level, mist):
    code, captured = run(
        capsys, "stats", "--champion", "Senna", "--level", str(level), *_mist_args(mist)
    )
    assert code == 0, captured.err
    report = json.loads(captured.out)
    blocked = {
        stat_id: value["reason"]
        for stat_id, value in report["stats"].items()
        if value["status"] != "resolved"
    }
    assert blocked == {}

    attack_damage, attack_range, crit_chance, life_steal = _expected(mist)
    assert report["stats"]["attack_damage"]["exact"] == str(attack_damage)
    assert report["stats"]["attack_range"]["exact"] == str(attack_range)
    assert report["stats"]["crit_chance"]["exact"] == str(crit_chance)
    assert report["stats"]["life_steal"]["exact"] == str(life_steal)
    contribution_notes = [
        contribution["note"]
        for stat in report["stats"].values()
        for contribution in stat["contributions"]
    ]
    if mist is None:
        assert any("mist_stacks=0" in note and "default" in note for note in report["notes"])
    else:
        assert any(f"mist_stacks={mist}" in note for note in contribution_notes)


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("mist", MIST)
def test_ability_evaluates_with_mist(capsys, level, mist):
    code, captured = run(
        capsys,
        "ability",
        "--champion",
        "Senna",
        "--level",
        str(level),
        "--ability",
        "Q",
        "--rank",
        str(RANKS[level]),
        "--target-armor",
        "0",
        "--target-mr",
        "0",
        *_mist_args(mist),
    )
    assert code == 0, captured.err
    report = json.loads(captured.out)
    total = F(report["cases"][0]["exact_total"])
    assert total > 0
    assert report["cases"][0]["parts"][0]["label"] != "Pendiente de verificación"


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("mist", MIST)
def test_rotation_evaluates_with_mist(capsys, level, mist):
    code, captured = run(
        capsys,
        "rotation",
        "--champion",
        "Senna",
        "--level",
        str(level),
        "--steps",
        "attack,Q",
        "--learned",
        f"Q={RANKS[level]}",
        "--target-armor",
        "50",
        "--target-mr",
        "50",
        "--target-max-health",
        "5000",
        *_mist_args(mist),
    )
    assert code == 0, captured.err
    report = json.loads(captured.out)
    assert F(report["exact_total"]) > 0
    assert report["label"] == "Calculado"
    assert not any("blocked" in item for item in report["not_applied"])


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("mist", MIST)
def test_duel_evaluates_with_mist(capsys, level, mist):
    code, captured = run(
        capsys,
        "duel",
        "--a-champion",
        "Senna",
        "--a-level",
        str(level),
        "--a-learned",
        f"Q={RANKS[level]}",
        "--b-champion",
        "Garen",
        "--b-level",
        str(level),
        *(["--a-input", f"mist_stacks={mist}"] if mist is not None else []),
    )
    assert code == 0, captured.err
    report = json.loads(captured.out)
    assert report["winner"] in {"A", "B", "draw"}
    assert report["duration"] > 0
    assert report["fighter_a"]["champion_id"] == "Senna"
    assert not any("blocked" in note for note in report["notes"])


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("mist", MIST)
def test_optimize_evaluates_with_mist(capsys, level, mist):
    code, captured = run(
        capsys,
        "optimize",
        "--champion",
        "Senna",
        "--level",
        str(level),
        "--objective",
        "effective_health_physical",
        "--slots",
        "1",
        "--tier",
        "completed",
        "--top",
        "1",
        "--jobs",
        "1",
        *_mist_args(mist),
    )
    assert code == 0, captured.err
    report = json.loads(captured.out)
    assert report["verified_builds"] or report["pending_builds"] or report["all_builds"]
    assert not any("blocked" in note for note in report["notes"])
