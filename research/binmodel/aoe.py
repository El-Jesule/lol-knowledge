"""Deterministic ``aoe`` classification from official Spanish ability text (MEC-17).

``kitgen`` requires every damage case to declare ``aoe`` explicitly: a missing
value is a compilation error, never a silent ``false``. This module classifies
one ability from the Data Dragon description/tooltip (or the client tooltip used
by ``specdraft``) and the case id/name, with a curated override table for the
abilities whose official text does not state the area with a keyword.

Only verifiable numbers are extracted: ``max_targets`` needs the official text to
state a cap and ``secondary_damage_ratio`` needs an explicit percentage for
secondary targets.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
OVERRIDES_PATH = ROOT / "research" / "kits" / "aoe-overrides.json"

# Official Spanish text markers that state an area, cone, line, explosion,
# bounce, aura, rain or zone. Kept explicit so every match is auditable.
STRONG_AOE_MARKERS = (
    r"en un [áa]rea",
    r"en el [áa]rea",
    r"sobre un [áa]rea",
    r"[áa]rea de efecto",
    r"[áa]rea c[óo]nica",
    r"en un cono",
    r"en cono",
    r"en l[íi]nea recta",
    r"en una l[íi]nea",
    r"todos los enemigos",
    r"todas las unidades enemigas",
    r"enemigos cercanos",
    r"unidades enemigas cercanas",
    r"enemigos en el [áa]rea",
    r"enemigos dentro",
    r"unidades enemigas dentro",
    r"dentro de la misma",
    r"en el interior",
    r"cada enemigo",
    r"m[úu]ltiples enemigos",
    r"hasta \d+ enemigos",
    r"explosi[óo]n",
    r"explota",
    r"detona",
    r"rebota",
    r"rebote",
    r"se propaga",
    r"propagaci[óo]n",
    r"salpica",
    r"salpicadura",
    r"\baura\b",
    r"lluvia",
    r"\bzona\b",
    r"c[íi]rculo",
    r"\bradio\b",
    r"alrededor de",
    r"en su entorno",
    r"golpea a todos",
    r"golpear a todos",
    r"afecta a todos",
    r"en cualquier parte del mapa",
    r"cada unidad",
)
WEAK_AOE_MARKERS = (
    r"a los enemigos",
    r"enemigos que se encuentren",
    r"campeones enemigos",
    r"brote",
    r"onda",
    r"remolino",
    r"torbellino",
    r"vendaval",
    r"barrido",
    r"perfora",
    r"atraviesa",
    r"atraviesan",
    r"pasa a trav[ée]s",
    r"en medio de",
)
STRONG_SINGLE_MARKERS = (
    r"un solo objetivo",
    r"objetivo [úu]nico",
    r"su objetivo",
    r"[úu]nicamente a",
    r"primer enemigo",
    r"un campe[óo]n enemigo",
    r"al campe[óo]n enemigo",
    r"un enemigo",
    r"al enemigo",
    r"el objetivo",
)
CASE_AOE_TOKENS = frozenset(
    {"aoe", "explosion", "explode", "bounce", "splash", "area", "zone", "aura", "multi"}
)
CASE_SINGLE_TOKENS = frozenset({"single", "primary", "main"})
MAX_TARGETS_PATTERN = re.compile(
    r"(?:hasta|a un m[áa]ximo de|m[áa]ximo de)\s+(\d+)\s+"
    r"(?:enemigos|campeones|objetivos|unidades enemigas)",
    re.IGNORECASE,
)
SECONDARY_RATIO_PATTERN = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*%\s+(?:de\s+)?da[ñn]o\s+(?:a|contra)\s+"
    r"(?:los\s+)?(?:enemigos|objetivos)\s+(?:adicionales|siguientes|restantes)",
    re.IGNORECASE,
)
TAG_PATTERN = re.compile(r"<[^>]+>")
PLACEHOLDER_PATTERN = re.compile(r"\{\{[^}]+\}\}")


def clean_text(text: str) -> str:
    """Strip tooltip markup and placeholders so keyword matches stay auditable."""
    text = TAG_PATTERN.sub(" ", text)
    text = PLACEHOLDER_PATTERN.sub("N", text)
    return re.sub(r"\s+", " ", text).strip()


def _matches(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def load_overrides(path: Path = OVERRIDES_PATH) -> dict[str, dict[str, Any]]:
    """Load the curated override table (ability and case granularity)."""
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    result: dict[str, dict[str, Any]] = {}
    for group in ("abilities", "cases"):
        for key, entry in (raw.get(group) or {}).items():
            if not isinstance(entry, Mapping):
                raise ValueError(f"{path}: {key} must be an object")
            aoe = entry.get("aoe")
            if not isinstance(aoe, bool):
                raise ValueError(f"{path}: {key}.aoe must be true or false")
            evidence = entry.get("evidence")
            if not isinstance(evidence, str) or not evidence.strip():
                raise ValueError(f"{path}: {key}.evidence must be a non-empty string")
            result[key] = {"aoe": aoe, "evidence": evidence.strip()}
    return result


def classify_ability(
    champion: str,
    slot: str,
    name: str,
    text: str,
    overrides: Mapping[str, Mapping[str, Any]],
) -> tuple[bool, str]:
    """Return ``(aoe, evidence)`` for one ability from its official text or an override."""
    override = overrides.get(f"{champion}.{slot}")
    if override is not None:
        return bool(override["aoe"]), f"override: {override['evidence']}"
    joined = clean_text(f"{name} {text}")
    strong_area = [pattern for pattern in STRONG_AOE_MARKERS if _matches(pattern, joined)]
    weak_area = [pattern for pattern in WEAK_AOE_MARKERS if _matches(pattern, joined)]
    strong_single = [pattern for pattern in STRONG_SINGLE_MARKERS if _matches(pattern, joined)]
    if strong_area:
        return True, f"texto oficial: {strong_area[0]!r}"
    if weak_area and not strong_single:
        return True, f"texto oficial: {weak_area[0]!r}"
    if strong_single:
        return False, f"texto oficial: {strong_single[0]!r}"
    if weak_area:
        return True, f"texto oficial: {weak_area[0]!r}"
    return False, "texto oficial sin marca de área (objetivo único por defecto auditado)"


def classify_case(
    champion: str,
    slot: str,
    case: Mapping[str, Any],
    ability_aoe: bool,
    overrides: Mapping[str, Mapping[str, Any]],
) -> tuple[bool, str]:
    """Return ``(aoe, evidence)`` for one case, letting explicit case names narrow the ability."""
    case_id = str(case.get("id", ""))
    override = overrides.get(f"{champion}.{slot}.{case_id}")
    if override is not None:
        return bool(override["aoe"]), f"override: {override['evidence']}"
    tokens = {token for token in re.split(r"[^a-z0-9]+", case_id.lower()) if token}
    if "target" in tokens or "targets" in tokens:
        tokens.add("target")
    if "one" in tokens and "target" in tokens:
        return False, f"nombre de caso {case_id!r} indica objetivo único"
    for token in sorted(tokens):
        if token in CASE_SINGLE_TOKENS:
            return False, f"nombre de caso {case_id!r} indica objetivo único"
    for token in sorted(tokens):
        if token in CASE_AOE_TOKENS:
            return True, f"nombre de caso {case_id!r} indica área"
    return ability_aoe, "clasificación de la habilidad"


def verifiable_max_targets(text: str) -> int | None:
    """A cap stated by the official text (``hasta N enemigos``), if any."""
    match = MAX_TARGETS_PATTERN.search(clean_text(text))
    return int(match.group(1)) if match else None


def verifiable_secondary_ratio(text: str) -> float | None:
    """A percentage explicitly stated for secondary targets, if any."""
    match = SECONDARY_RATIO_PATTERN.search(clean_text(text))
    if not match:
        return None
    ratio = float(match.group(1).replace(",", ".")) / 100
    return round(ratio, 6) if 0 < ratio <= 1 else None
