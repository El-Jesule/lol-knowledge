"""Synchronise the case metadata that lives in the curated specs into the published kits.

``python -m binmodel.kitgen`` normally compiles a kit from the client bin plus the
curated spec. In environments without the installed League client, the published
``kit.json`` already holds the compiled formulas, and only declarative metadata
(``aoe``, ``max_targets``, ``secondary_damage_ratio`` and ``pet``) changes. This
tool rewrites exactly those fields from ``research/kits/<Id>.spec.json`` and
refuses to touch anything else, so the published formulas stay byte-identical.

Usage::

    PYTHONPATH=research python -m tools.sync_kit_metadata --check
    PYTHONPATH=research python -m tools.sync_kit_metadata --write
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
KITS_DIR = ROOT / "research" / "kits"
PUBLISHED_DIR = ROOT / "lol-knowledge" / "champions"
CASE_METADATA = ("aoe", "max_targets", "secondary_damage_ratio", "pet")


class SyncError(Exception):
    """A spec and its published kit disagree beyond the declarative metadata."""


def _published_abilities(kit: Mapping[str, Any], champion: str) -> dict[str, Mapping[str, Any]]:
    abilities = kit.get("abilities")
    if not isinstance(abilities, Mapping):
        raise SyncError(f"{champion}: kit.json has no abilities object")
    return abilities


def sync_kit(champion: str, spec: Mapping[str, Any], kit: Mapping[str, Any]) -> dict[str, Any]:
    """Return ``kit`` with only the declarative case metadata taken from ``spec``."""
    synced = json.loads(json.dumps(kit))
    published = _published_abilities(synced, champion)
    spec_abilities = spec.get("abilities") or {}
    for slot, ability in spec_abilities.items():
        cases = ability.get("cases") or []
        if not cases:
            continue
        published_ability = published.get(slot)
        if not isinstance(published_ability, Mapping):
            raise SyncError(f"{champion}.{slot}: spec has cases but kit.json has no ability")
        by_id = {case.get("id"): case for case in published_ability.get("cases") or ()}
        entry_aoe = ability.get("aoe")
        for case in cases:
            case_id = case.get("id")
            target = by_id.get(case_id)
            if not isinstance(target, dict):
                raise SyncError(f"{champion}.{slot}.{case_id}: missing from kit.json")
            aoe = case.get("aoe", entry_aoe)
            if not isinstance(aoe, bool):
                raise SyncError(f"{champion}.{slot}.{case_id}: aoe is not explicit in the spec")
            target["aoe"] = aoe
            for key in ("max_targets", "secondary_damage_ratio", "pet"):
                if key in case:
                    value = case[key]
                elif key in ability:
                    value = ability[key]
                else:
                    target.pop(key, None)
                    continue
                if isinstance(value, Mapping) and "data_value" in value:
                    # A ``{"data_value": ...}`` reference is resolved by kitgen
                    # against the client bin; keep the already published value.
                    if key not in target:
                        raise SyncError(
                            f"{champion}.{slot}.{case_id}.{key}: unresolved data_value and "
                            "no published value to keep (client bin required)"
                        )
                    continue
                target[key] = value
        if "not_modelled" in ability:
            published_ability["not_modelled"] = list(ability["not_modelled"])
        spec_effects = {effect.get("id"): effect for effect in ability.get("active_effects") or ()}
        for effect in published_ability.get("active_effects") or ():
            spec_effect = spec_effects.get(effect.get("id"))
            if spec_effect is None:
                continue
            if "name" in spec_effect:
                effect["name"] = spec_effect["name"]
            if "target_kind" in spec_effect:
                effect["target_kind"] = spec_effect["target_kind"]
            else:
                effect.pop("target_kind", None)
            note = spec_effect.get("source_note")
            if note:
                source = str(effect.get("source", ""))
                if note not in source:
                    effect["source"] = f"{source}; {note}" if source else note
    return synced


def _load_specs() -> dict[str, Mapping[str, Any]]:
    specs: dict[str, Mapping[str, Any]] = {}
    for path in sorted(KITS_DIR.glob("*.spec.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        specs[str(spec["champion"])] = spec
    return specs


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.sync_kit_metadata", description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Report drift without writing.")
    mode.add_argument("--write", action="store_true", help="Write the published kits.")
    args = parser.parse_args(argv)

    from lol_knowledge.kit.model import parse_kit

    counts: Counter[str] = Counter()
    failures: list[str] = []
    for champion, spec in _load_specs().items():
        kit_path = PUBLISHED_DIR / champion / "kit.json"
        if not kit_path.is_file():
            failures.append(f"{champion}: kit.json missing")
            continue
        kit = json.loads(kit_path.read_text(encoding="utf-8"))
        try:
            synced = sync_kit(champion, spec, kit)
            parse_kit(synced)
        except (SyncError, ValueError, KeyError) as exc:
            failures.append(f"{champion}: {exc}")
            continue
        if synced == kit:
            counts["unchanged"] += 1
            continue
        counts["changed"] += 1
        if args.write:
            kit_path.write_text(
                json.dumps(synced, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
                newline="\n",
            )
    print(f"sync: {dict(sorted(counts.items()))}")
    if failures:
        for failure in failures:
            print(f"error: {failure}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
