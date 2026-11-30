"""Tests for the ``--display-rounding`` option (MEC-12)."""

from __future__ import annotations

import json

from lol_knowledge.cli import main

PHYSICAL = [
    "damage",
    "--raw",
    "450",
    "--type",
    "physical",
    "--resistance",
    "100",
    "--percent-penetration",
    "0.3",
    "--flat-penetration",
    "18",
]


def test_exact_default_unchanged(capsys) -> None:
    assert main(PHYSICAL) == 0
    out = capsys.readouterr().out
    assert "post-mitigation damage: 296.052632" in out


def test_game_rounds_displayed_value(capsys) -> None:
    assert main([*PHYSICAL, "--display-rounding", "game"]) == 0
    out = capsys.readouterr().out
    assert "post-mitigation damage: 296" in out


def test_json_exact_values_unchanged(capsys) -> None:
    assert main([*PHYSICAL, "--display-rounding", "game", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["exact"]["post_mitigation_damage"] == "5625/19"


def test_top_level_option(capsys) -> None:
    assert main(["--display-rounding", "game", *PHYSICAL]) == 0
    out = capsys.readouterr().out
    assert "post-mitigation damage: 296" in out
