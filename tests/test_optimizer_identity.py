"""Tests for deterministic combat-identity inference (OPT-06)."""

from __future__ import annotations

import json
from pathlib import Path

from lol_knowledge.kit.model import load_kit
from lol_knowledge.optimizer.identity import VALID_PROFILES, infer_combat_profile
from lol_knowledge.stats import load_champion, load_records

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "current" / "champions"
RECORDS = load_records(ROOT)


def _champion_dict(cid: str):
    return json.loads((DATA / f"{cid}.json").read_text(encoding="utf-8"))


def _kit(cid: str):
    return load_kit(ROOT, cid)


CASES = {
    "marksman_dps": ["Zeri", "Jinx", "Yasuo", "Yone", "Tryndamere", "MasterYi", "Nilah"],
    "sustained_caster": ["Cassiopeia", "Ryze", "Karthus", "Azir", "AurelionSol"],
    "burst_combo": ["Ahri", "Zed", "Lux", "Syndra", "Talon"],
    "bruiser_duelist": ["Darius", "Zaahen", "Aatrox", "Camille", "Garen"],
    "tank_frontline": ["Ornn", "Malphite", "Leona", "Sejuani", "Sion"],
    "enchanter_support": ["Lulu", "Soraka", "Janna", "Milio", "Nami"],
}


def test_all_six_archetypes():
    for profile, champs in CASES.items():
        for cid in champs:
            champ = _champion_dict(cid)
            kit = _kit(cid)
            inferred = infer_combat_profile(champ, kit, None, None)
            assert inferred.profile == profile, (cid, inferred.profile, inferred.notes)


def test_all_six_archetypes_with_champion_data():
    for profile, champs in CASES.items():
        for cid in champs:
            champ_data = load_champion(ROOT, cid)
            champ_dict = _champion_dict(cid)
            kit = _kit(cid)
            from_dc = infer_combat_profile(champ_data, kit, RECORDS, None)
            from_dict = infer_combat_profile(champ_dict, kit, None, None)
            assert from_dc.profile == profile, (cid, from_dc.profile, from_dc.notes)
            assert from_dc.profile == from_dict.profile, (cid, from_dc, from_dict)
            assert from_dc.primary_objective == from_dict.primary_objective
            assert from_dc.notes


def test_level_3_ranks_exclude_unlearned_ultimate():
    for cid in ("Zeri", "Ahri", "Darius", "Ornn", "Lulu", "Cassiopeia"):
        champ = load_champion(ROOT, cid)
        kit = _kit(cid)
        lvl3 = infer_combat_profile(champ, kit, RECORDS, {"Q": 1, "W": 1, "E": 1})
        assert "R" not in lvl3.rotation, (cid, lvl3.rotation)
        assert "Q" in lvl3.rotation, (cid, lvl3.rotation)
        lvl3_explicit_zero = infer_combat_profile(
            champ, kit, RECORDS, {"Q": 1, "W": 1, "E": 1, "R": 0}
        )
        assert lvl3_explicit_zero.rotation == lvl3.rotation
        lvl6 = infer_combat_profile(champ, kit, RECORDS, {"Q": 3, "W": 1, "E": 1, "R": 1})
        assert "R" in lvl6.rotation, (cid, lvl6.rotation)


def test_override_explicit():
    champ = load_champion(ROOT, "Ahri")
    kit = _kit("Ahri")
    inferred = infer_combat_profile(champ, kit, RECORDS, None, profile="tank_frontline")
    assert inferred.profile == "tank_frontline"
    assert inferred.overridden is True


def test_invalid_profile_raises():
    champ = load_champion(ROOT, "Ahri")
    kit = _kit("Ahri")
    try:
        infer_combat_profile(champ, kit, RECORDS, None, profile="nope")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_determinism():
    champ = load_champion(ROOT, "Zeri")
    kit = _kit("Zeri")
    a = infer_combat_profile(champ, kit, RECORDS, {"Q": 5, "W": 5, "E": 5, "R": 2})
    b = infer_combat_profile(champ, kit, RECORDS, {"Q": 5, "W": 5, "E": 5, "R": 2})
    assert a == b


def test_valid_profiles_count():
    assert len(VALID_PROFILES) == 6
