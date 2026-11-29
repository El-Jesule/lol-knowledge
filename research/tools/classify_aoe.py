"""Classify and declare ``aoe`` per ability case from the official Data Dragon text (MEC-17).

The compiler no longer invents a default: a damage case without an explicit
``aoe`` is a compilation error. This auditor reads each curated spec
(``research/kits/<Id>.spec.json``), the official Data Dragon champion document
(``data/current/champions/<Id>.json``) and the override table
(``research/kits/aoe-overrides.json``), then writes the explicit ``aoe``,
``max_targets`` and ``secondary_damage_ratio`` fields that the spec is missing.

Usage::

    PYTHONPATH=research python -m tools.classify_aoe --check
    PYTHONPATH=research python -m tools.classify_aoe --apply
    PYTHONPATH=research python -m tools.classify_aoe --check --report \\
        research/reports/aoe-classification.md
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from binmodel.aoe import (
    classify_ability,
    classify_case,
    clean_text,
    load_overrides,
    verifiable_max_targets,
    verifiable_secondary_ratio,
)

ROOT = Path(__file__).resolve().parents[2]
KITS_DIR = ROOT / "research" / "kits"
DD_DIR = ROOT / "data" / "current" / "champions"
REPORT_PATH = ROOT / "research" / "reports" / "aoe-classification.md"
SLOT_ORDER = ("Q", "W", "E", "R")


def _ddragon_abilities() -> dict[str, dict[str, Any]]:
    """Champion id -> {slot: official description + tooltip, P included}."""
    result: dict[str, dict[str, Any]] = {}
    for path in sorted(DD_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        spells = data.get("spells") or []
        abilities: dict[str, Any] = {}
        passive = data.get("passive") or {}
        abilities["P"] = {
            "name": passive.get("name", ""),
            "text": clean_text(str(passive.get("description", ""))),
        }
        for slot, spell in zip(SLOT_ORDER, spells, strict=False):
            abilities[slot] = {
                "name": spell.get("name", ""),
                "text": clean_text(
                    " ".join(str(spell.get(key, "")) for key in ("description", "tooltip"))
                ),
            }
        result[path.stem] = abilities
    return result


def annotate_spec(
    champion: str,
    spec: Mapping[str, Any],
    official: Mapping[str, Any] | None,
    overrides: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Return a copy of ``spec`` with explicit ``aoe`` on every damage case."""
    annotated = json.loads(json.dumps(spec))
    abilities = annotated.get("abilities") or {}
    for slot, ability in abilities.items():
        cases = ability.get("cases") or []
        if not cases:
            continue
        slot_official = (official or {}).get(slot) or {}
        ability_aoe, _ability_evidence = classify_ability(
            champion,
            slot,
            str(ability.get("name") or slot_official.get("name", "")),
            str(slot_official.get("text", "")),
            overrides,
        )
        if "aoe" in ability:
            if not isinstance(ability["aoe"], bool):
                raise ValueError(f"{champion}.{slot}: entry aoe must be true or false")
            ability_aoe = ability["aoe"]
        official_text = str(slot_official.get("text", ""))
        max_targets = verifiable_max_targets(official_text)
        secondary = verifiable_secondary_ratio(official_text)
        for case in cases:
            if "aoe" in case:
                if not isinstance(case["aoe"], bool):
                    raise ValueError(f"{champion}.{slot}.{case.get('id')}: aoe must be boolean")
                case_aoe = case["aoe"]
                evidence = "declaración explícita del caso en la especificación"
            else:
                case_aoe, evidence = classify_case(champion, slot, case, ability_aoe, overrides)
                case["aoe"] = case_aoe
            case["aoe_evidence"] = evidence
            if case_aoe and max_targets is not None and "max_targets" not in case:
                case["max_targets"] = max_targets
            if case_aoe and secondary is not None and "secondary_damage_ratio" not in case:
                case["secondary_damage_ratio"] = secondary
    return annotated


def _stats(specs: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    abilities: Counter[str] = Counter()
    evidence: Counter[str] = Counter()
    for spec in specs.values():
        for ability in (spec.get("abilities") or {}).values():
            cases = ability.get("cases") or []
            if not cases:
                continue
            for case in cases:
                value = case.get("aoe")
                counts[
                    "aoe_true" if value is True else "aoe_false" if value is False else "missing"
                ] += 1
                evidence_key = str(case.get("aoe_evidence", "")).split(":")[0]
                evidence[evidence_key or "sin evidencia"] += 1
            values = {case.get("aoe") for case in cases}
            if values == {True}:
                abilities["aoe"] += 1
            elif values == {False}:
                abilities["single"] += 1
            else:
                abilities["mixed"] += 1
    return {
        "cases": dict(sorted(counts.items())),
        "abilities": dict(sorted(abilities.items())),
        "evidence": dict(sorted(evidence.items())),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.classify_aoe", description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="Verify every case has explicit aoe.")
    mode.add_argument("--apply", action="store_true", help="Write the missing fields to the specs.")
    parser.add_argument("--report", type=Path, help="Write a Markdown audit report.")
    args = parser.parse_args(argv)

    official = _ddragon_abilities()
    overrides = load_overrides()
    annotated: dict[str, dict[str, Any]] = {}
    for path in sorted(KITS_DIR.glob("*.spec.json")):
        spec = json.loads(path.read_text(encoding="utf-8"))
        champion = str(spec["champion"])
        annotated[champion] = annotate_spec(champion, spec, official.get(champion), overrides)
    stats = _stats(annotated)
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    if args.check and stats["cases"].get("missing"):
        print("error: cases without explicit aoe remain", file=sys.stderr)
        return 1

    if args.apply:
        for champion, data in annotated.items():
            path = KITS_DIR / f"{champion}.spec.json"
            path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
                newline="\n",
            )

    if args.report is not None:
        lines = [
            "# Auditoría `aoe` (MEC-17)",
            "",
            "Clasificación determinista desde los textos oficiales de Data Dragon "
            "(`data/current/champions/<Id>.json`) y la tabla "
            "`research/kits/aoe-overrides.json` para las habilidades cuyo texto no "
            "declara el área con una marca léxica.",
            "",
            f"- Casos: `{stats['cases'].get('aoe_true', 0)}` con `aoe: true`, "
            f"`{stats['cases'].get('aoe_false', 0)}` con `aoe: false`, "
            f"`{stats['cases'].get('missing', 0)}` sin declarar.",
            f"- Habilidades: `{stats['abilities'].get('aoe', 0)}` de área, "
            f"`{stats['abilities'].get('single', 0)}` de objetivo único, "
            f"`{stats['abilities'].get('mixed', 0)}` mixtas.",
            "",
            "## Evidencia por caso",
            "",
            "| Campeón | Ranura | Caso | `aoe` | Evidencia |",
            "|---|---|---|---|---|",
        ]
        for champion, spec in sorted(annotated.items()):
            for slot, ability in (spec.get("abilities") or {}).items():
                for case in ability.get("cases") or []:
                    lines.append(
                        f"| {champion} | {slot} | `{case.get('id')}` | "
                        f"`{case.get('aoe')}` | {case.get('aoe_evidence', '')} |"
                    )
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
