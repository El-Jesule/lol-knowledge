from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAMPIONS = ROOT / "lol-knowledge" / "champions"


def _kit_paths() -> list[Path]:
    return sorted(CHAMPIONS.glob("*/kit.json"))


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
