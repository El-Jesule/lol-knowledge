from __future__ import annotations

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHAMPIONS = ROOT / "lol-knowledge" / "champions"


def _kit_paths() -> list[Path]:
    return sorted(CHAMPIONS.glob("*/kit.json"))


def _cases(champion: str, slot: str) -> list[dict]:
    kit = json.loads((CHAMPIONS / champion / "kit.json").read_text(encoding="utf-8"))
    return list(kit["abilities"][slot]["cases"])


def test_all_173_kits_have_explicit_aoe() -> None:
    paths = _kit_paths()
    assert len(paths) == 173, f"expected 173 kit.json, found {len(paths)}"
    missing: list[str] = []
    for path in paths:
        kit = json.loads(path.read_text(encoding="utf-8"))
        for slot, ability in (kit.get("abilities") or {}).items():
            for case in ability.get("cases") or []:
                if not isinstance(case.get("aoe"), bool):
                    missing.append(f"{path.parent.name}.{slot}.{case.get('id')}")
    assert not missing, "missing explicit aoe in: " + ", ".join(missing[:20])


def test_target_count_three_metadata_present() -> None:
    # Every ability case now carries an explicit aoe flag, so multi-target
    # evaluation (target-count 3) cannot degrade due to missing metadata.
    for path in _kit_paths():
        kit = json.loads(path.read_text(encoding="utf-8"))
        for ability in (kit.get("abilities") or {}).values():
            for case in ability.get("cases") or []:
                assert isinstance(case.get("aoe"), bool)


@pytest.mark.parametrize(
    ("champion", "slot"),
    [
        ("Anivia", "R"),
        ("Brand", "W"),
        ("Brand", "R"),
        ("Lux", "E"),
        ("Lux", "R"),
        ("Orianna", "Q"),
        ("Orianna", "W"),
        ("Orianna", "R"),
        ("Ziggs", "Q"),
        ("Ziggs", "E"),
        ("Ziggs", "R"),
        ("Malphite", "R"),
    ],
)
def test_known_area_abilities_are_flagged_as_aoe(champion: str, slot: str) -> None:
    cases = _cases(champion, slot)
    assert cases, f"{champion}.{slot} has no damage cases"
    assert all(case["aoe"] is True for case in cases), champion + "." + slot


@pytest.mark.parametrize(
    ("champion", "slot"),
    [
        ("Caitlyn", "R"),
        ("Veigar", "R"),
    ],
)
def test_known_single_target_abilities_are_not_flagged_as_aoe(champion: str, slot: str) -> None:
    cases = _cases(champion, slot)
    assert cases, f"{champion}.{slot} has no damage cases"
    assert all(case["aoe"] is False for case in cases), champion + "." + slot
