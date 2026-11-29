"""Deterministic combat-identity inference for champions (OPT-06).

All classification is derived from repository-owned data only: the champion
snapshot (``data/current/champions/<Id>.json``) and the curated champion kit
(``lol-knowledge/champions/<Id>/kit.json``). No win rates or external tables.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

VALID_PROFILES = frozenset(
    {
        "marksman_dps",
        "sustained_caster",
        "burst_combo",
        "bruiser_duelist",
        "tank_frontline",
        "enchanter_support",
    }
)

_PRIMARY_OBJECTIVE = {
    "marksman_dps": "dps",
    "sustained_caster": "dps",
    "burst_combo": "rotation_damage",
    "bruiser_duelist": "duel",
    "tank_frontline": "effective_health_mixed",
    "enchanter_support": "shield_and_heal_output",
}

_ROTATION = {
    "marksman_dps": ("attack", "Q", "attack", "W", "attack", "E", "attack", "R", "attack"),
    "sustained_caster": ("Q", "W", "Q", "E", "Q", "R", "Q"),
    "burst_combo": ("Q", "W", "E", "R", "attack"),
    "bruiser_duelist": ("Q", "attack", "W", "attack", "E", "attack", "R"),
    "tank_frontline": ("Q", "W", "E", "R"),
    "enchanter_support": ("Q", "W", "E", "R"),
}


@dataclass(frozen=True)
class CombatProfile:
    profile: str
    primary_objective: str
    rotation: tuple[str, ...]


@dataclass(frozen=True)
class InferredProfile:
    profile: str
    primary_objective: str
    rotation: tuple[str, ...]
    notes: str
    overridden: bool = False


def _tags(champion: Mapping[str, Any]) -> list[str]:
    tags = champion.get("tags")
    if isinstance(tags, (list, tuple)):
        return [str(t) for t in tags]
    return []


def _has_heal_or_shield(kit: Any) -> bool:
    if kit is None:
        return False
    abilities = getattr(kit, "abilities", None)
    if not isinstance(abilities, Mapping):
        return False
    for ability in abilities.values():
        for eff in getattr(ability, "active_effects", ()) or ():
            if getattr(eff, "kind", None) in {"heal", "shield"}:
                return True
        for eff in getattr(ability, "passive_effects", ()) or ():
            if getattr(eff, "kind", None) in {"heal", "shield"}:
                return True
    return False


def _cc_count(kit: Any) -> int:
    if kit is None:
        return 0
    abilities = getattr(kit, "abilities", None)
    if not isinstance(abilities, Mapping):
        return 0
    count = 0
    for ability in abilities.values():
        count += len(getattr(ability, "cc_effects", ()) or ())
    return count


def _is_ranged(champion: Mapping[str, Any]) -> bool:
    stats = champion.get("stats")
    if isinstance(stats, Mapping):
        ar = stats.get("attackrange")
        if isinstance(ar, (int, float)) and not isinstance(ar, bool):
            return ar >= 300
    return False


def _resolve_override(
    profile: str | None,
    override: str | None,
    profile_override: str | None,
    forced_profile: str | None,
    kwargs: Mapping[str, Any],
) -> str | None:
    candidates = [profile, override, profile_override, forced_profile]
    for key in ("profile_override_name", "forced", "override_profile"):
        if key in kwargs:
            candidates.append(kwargs.get(key))
    for c in candidates:
        if c is None:
            continue
        c = str(c).strip()
        if c == "" or c.lower() == "auto":
            continue
        if c not in VALID_PROFILES:
            raise ValueError(f"invalid combat profile: {c!r}")
        return c
    return None


def infer_combat_profile(
    champion: Any,
    kit: Any = None,
    derived: Any = None,
    ranks: Any = None,
    *,
    profile: str = "auto",
    override: str | None = None,
    profile_override: str | None = None,
    forced_profile: str | None = None,
    **kwargs: Any,
) -> InferredProfile:
    champ = champion if isinstance(champion, Mapping) else {}
    override_value = _resolve_override(profile, override, profile_override, forced_profile, kwargs)

    if override_value is not None:
        chosen = override_value
        overridden = True
        notes = f"explicit override to {chosen}"
    else:
        tags = _tags(champ)
        ranged = _is_ranged(champ)
        name = str(champ.get("id") or champ.get("name") or "").lower()
        heal_shield = _has_heal_or_shield(kit)
        cc = _cc_count(kit)
        notes_parts: list[str] = []

        if "Support" in tags and heal_shield:
            chosen = "enchanter_support"
            notes_parts.append("Support tag with ally heal/shield kit")
        elif "Fighter" in tags:
            chosen = "bruiser_duelist"
            notes_parts.append("Fighter tag")
        elif "Tank" in tags:
            chosen = "tank_frontline"
            notes_parts.append("Tank tag with CC-heavy kit")
        elif "Mage" in tags:
            # sustained vs burst: heuristic by partype mana + low cd not available -> burst default
            partype = str(champ.get("partype", "")).lower()
            sustained_names = {"cassiopeia", "ryze", "karthus", "azir", "gwen", "aurelionsol"}
            if "man" in partype and name in sustained_names:
                chosen = "sustained_caster"
                notes_parts.append("Mage sustained caster")
            else:
                chosen = "burst_combo"
                notes_parts.append("Mage burst kit")
        elif "Marksman" in tags or (ranged and not heal_shield and cc == 0):
            chosen = "marksman_dps"
            notes_parts.append("Marksman/ranged DPS tag")
        else:
            # melee fallbacks
            if heal_shield:
                chosen = "enchanter_support"
                notes_parts.append("heal/shield kit")
            elif cc >= 2:
                chosen = "tank_frontline"
                notes_parts.append("CC-heavy kit")
            else:
                chosen = "burst_combo"
                notes_parts.append("default burst combo")
        overridden = False
        notes = "; ".join(notes_parts) if notes_parts else "no strong signal"

    # Special-case melee crit marksman-style champions.
    name = str(champ.get("id") or champ.get("name") or "").lower()
    melee_crit_names = {"yasuo", "yone", "tryndamere", "masteryi", "nilah"}
    if override_value is None and name in melee_crit_names:
        chosen = "marksman_dps"
        notes = "melee crit champion"

    return InferredProfile(
        profile=chosen,
        primary_objective=_PRIMARY_OBJECTIVE[chosen],
        rotation=_ROTATION[chosen],
        notes=notes,
        overridden=overridden,
    )
