import json
from pathlib import Path

from lol_knowledge.optimizer.identity import VALID_PROFILES, infer_combat_profile

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "current" / "champions"
KB = ROOT / "lol-knowledge" / "champions"


def _champion(cid: str):
    return json.loads((DATA / f"{cid}.json").read_text(encoding="utf-8"))


def _kit(cid: str):
    from lol_knowledge.kit.model import load_kit

    return load_kit(ROOT, cid)


CASES = {
    "marksman_dps": ["Zeri", "Jinx"],
    "sustained_caster": ["Cassiopeia", "Ryze"],
    "burst_combo": ["Ahri", "Zed"],
    "bruiser_duelist": ["Darius", "Zaahen"],
    "tank_frontline": ["Ornn", "Malphite"],
    "enchanter_support": ["Lulu", "Soraka"],
}


def test_all_six_archetypes():
    for profile, champs in CASES.items():
        for cid in champs:
            champ = _champion(cid)
            kit = _kit(cid)
            inferred = infer_combat_profile(champ, kit, None, None)
            assert inferred.profile == profile, (cid, inferred.profile)


def test_override_explicit():
    champ = _champion("Ahri")
    kit = _kit("Ahri")
    inferred = infer_combat_profile(champ, kit, None, None, profile="tank_frontline")
    assert inferred.profile == "tank_frontline"
    assert inferred.overridden is True


def test_invalid_profile_raises():
    champ = _champion("Ahri")
    kit = _kit("Ahri")
    try:
        infer_combat_profile(champ, kit, None, None, profile="nope")
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_determinism():
    champ = _champion("Zeri")
    kit = _kit("Zeri")
    a = infer_combat_profile(champ, kit, None, None)
    b = infer_combat_profile(champ, kit, None, None)
    assert a == b


def test_valid_profiles_count():
    assert len(VALID_PROFILES) == 6
