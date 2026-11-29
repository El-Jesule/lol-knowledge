"""Deterministic combat-identity inference for champions (OPT-06).

All classification is derived purely from repository-owned mechanical data:
``ChampionData`` (or Data Dragon champion JSON), the curated champion ``Kit``
(``lol-knowledge/champions/<Id>/kit.json``), and optional ``DerivedRecords``
(``lol-knowledge/derived/champion-records.json``). No win rates, external
tables, or hardcoded champion name lists.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from ..damage import to_fraction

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

_SPELL_SLOTS = ("Q", "W", "E", "R")
_RANGED_THRESHOLD = Fraction(300)
_SUSTAINED_CD_THRESHOLD = Fraction(7, 2)  # <= 3.5 s base cooldown
_KILL_ONLY_CONDITIONS = frozenset({"target_killed", "on_takedown", "takedown"})
_DEFENSIVE_ACTIVE_KINDS = frozenset(
    {"damage_taken_modifier", "dodge_attacks", "invulnerable", "block_first_hit"}
)
_SELF_SUSTAIN_ACTIVE_KINDS = frozenset(
    {"heal", "shield", "damage_dealt_heal", "recent_damage_heal", "recent_damage_shield"}
)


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


@dataclass(frozen=True)
class _ChampionSignals:
    champ_id: str
    attack_range: Fraction | None
    base_armor: Fraction | None
    base_hp: Fraction | None
    resource: str
    cooldowns: Mapping[str, tuple[Fraction, ...]]
    ap_weight: Fraction | None
    as_ratio: Fraction | None
    tags: tuple[str, ...]


@dataclass(frozen=True)
class _KitSignals:
    ap_dmg_parts: int
    ad_dmg_parts: int
    resist_dmg_parts: int
    health_dmg_parts: int
    crit_dmg_parts: int
    resist_active_parts: int
    health_active_parts: int
    crit_active_parts: int
    passive_crit_stats: int
    has_can_crit: bool
    has_on_hit: bool
    has_as_cast: bool
    cc_count: int
    dmg_slots: frozenset[str]
    active_heals_shields: int
    combat_self_sustain: int
    passive_sustain_count: int
    defensive_active_count: int


def _opt_fraction(value: Any) -> Fraction | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Fraction):
        return value
    if isinstance(value, (int, float)):
        return to_fraction(value, "champion stat")
    return None


def _formula_self_stats(node: Any) -> set[str]:
    stats: set[str] = set()
    if isinstance(node, Mapping):
        if node.get("op") == "stat" and node.get("subject", "self") != "target":
            stat_name = node.get("stat")
            if isinstance(stat_name, str):
                stats.add(stat_name)
        for val in node.values():
            stats |= _formula_self_stats(val)
    elif isinstance(node, Sequence) and not isinstance(node, (str, bytes)):
        for item in node:
            stats |= _formula_self_stats(item)
    return stats


def _extract_champion_signals(champion: Any, derived: Any) -> _ChampionSignals:
    if isinstance(champion, Mapping):
        champ_id = str(champion.get("id") or champion.get("name") or "")
        stats_raw = champion.get("stats")
        stats_map = stats_raw if isinstance(stats_raw, Mapping) else {}
        resource = str(champion.get("partype") or "")
        cooldowns: dict[str, tuple[Fraction, ...]] = {}
        spells_raw = champion.get("spells")
        if isinstance(spells_raw, Sequence) and not isinstance(spells_raw, (str, bytes)):
            for slot, sp in zip(_SPELL_SLOTS, spells_raw, strict=False):
                if not isinstance(sp, Mapping):
                    continue
                cds_raw = sp.get("cooldown")
                if isinstance(cds_raw, Sequence) and not isinstance(cds_raw, (str, bytes)):
                    parsed = tuple(f for c in cds_raw if (f := _opt_fraction(c)) is not None)
                    if parsed:
                        cooldowns[slot] = parsed
        raw_tags = champion.get("tags")
        tags = (
            tuple(str(t) for t in raw_tags)
            if isinstance(raw_tags, Sequence) and not isinstance(raw_tags, (str, bytes))
            else ()
        )
    else:
        champ_id = str(getattr(champion, "id", "") or getattr(champion, "name", "") or "")
        stats_raw = getattr(champion, "stats", None)
        stats_map = stats_raw if isinstance(stats_raw, Mapping) else {}
        resource = str(getattr(champion, "resource", "") or "")
        cooldowns = {}
        spells_obj = getattr(champion, "spells", ()) or ()
        for sp in spells_obj:
            slot = getattr(sp, "slot", None)
            cds = getattr(sp, "cooldowns", None)
            if isinstance(slot, str) and isinstance(cds, Sequence):
                parsed = tuple(f for c in cds if (f := _opt_fraction(c)) is not None)
                if parsed:
                    cooldowns[slot.upper()] = parsed
        tags = ()

    attack_range = _opt_fraction(stats_map.get("attackrange"))
    base_armor = _opt_fraction(stats_map.get("armor"))
    base_hp = _opt_fraction(stats_map.get("hp"))
    ap_weight: Fraction | None = None
    as_ratio: Fraction | None = None
    if derived is not None and champ_id and hasattr(derived, "value"):
        ap_weight = _opt_fraction(derived.value(champ_id, "adaptiveforceapweight"))
        as_ratio = _opt_fraction(derived.value(champ_id, "attackspeedratio"))
        if attack_range is None:
            attack_range = _opt_fraction(derived.value(champ_id, "attackrange"))

    return _ChampionSignals(
        champ_id=champ_id,
        attack_range=attack_range,
        base_armor=base_armor,
        base_hp=base_hp,
        resource=resource,
        cooldowns=cooldowns,
        ap_weight=ap_weight,
        as_ratio=as_ratio,
        tags=tags,
    )


def _extract_kit_signals(kit: Any) -> _KitSignals | None:
    if kit is None:
        return None
    abilities = getattr(kit, "abilities", None)
    if not isinstance(abilities, Mapping):
        return None

    ap_dmg = 0
    ad_dmg = 0
    resist_dmg = 0
    health_dmg = 0
    crit_dmg = 0
    resist_active = 0
    health_active = 0
    crit_active = 0
    passive_crit = 0
    has_can_crit = False
    has_on_hit = False
    has_as_cast = False
    cc_count = 0
    dmg_slots: set[str] = set()
    active_hs = 0
    combat_self_sustain = 0
    passive_sustain = 0
    defensive_active = 0

    for slot, ab in abilities.items():
        slot_u = str(slot).upper()
        cc_count += len(getattr(ab, "cc_effects", ()) or ())
        cases = getattr(ab, "cases", ()) or ()
        if cases and slot_u in _SPELL_SLOTS:
            dmg_slots.add(slot_u)
        for case in cases:
            has_can_crit |= bool(getattr(case, "can_crit", False))
            has_on_hit |= bool(getattr(case, "applies_on_hit", False))
            has_as_cast |= bool(getattr(case, "casts_at_attack_speed", False))
            for part in getattr(case, "parts", ()) or ():
                st = _formula_self_stats(getattr(part, "formula", None))
                if slot_u in _SPELL_SLOTS:
                    if "ability_power" in st:
                        ap_dmg += 1
                    if "attack_damage" in st:
                        ad_dmg += 1
                    if st & {"armor", "magic_resist"}:
                        resist_dmg += 1
                    if "health" in st:
                        health_dmg += 1
                    if st & {"crit_chance", "crit_damage_bonus"}:
                        crit_dmg += 1

        for ps in getattr(ab, "passive_stats", ()) or ():
            if getattr(ps, "stat", None) in {"crit_chance", "crit_damage_bonus"}:
                passive_crit += 1

        for pe in getattr(ab, "passive_effects", ()) or ():
            kind = getattr(pe, "kind", None)
            if kind in {"stat_bonus", "stacking_stat"} and getattr(pe, "stat", None) in {
                "crit_chance",
                "crit_damage_bonus",
            }:
                passive_crit += 1
            if kind in {"heal", "shield", "damage_taken_modifier"}:
                passive_sustain += 1

        for ae in getattr(ab, "active_effects", ()) or ():
            kind = getattr(ae, "kind", None)
            cond = str(getattr(ae, "condition", "") or "").strip().lower()
            st = _formula_self_stats(getattr(ae, "formula", None))
            if st & {"armor", "magic_resist"}:
                resist_active += 1
            if "health" in st:
                health_active += 1
            if st & {"crit_chance", "crit_damage_bonus"}:
                crit_active += 1
            if kind in {"heal", "shield"} and slot_u in _SPELL_SLOTS:
                active_hs += 1
            if kind in _SELF_SUSTAIN_ACTIVE_KINDS and cond not in _KILL_ONLY_CONDITIONS:
                combat_self_sustain += 1
            if kind in _DEFENSIVE_ACTIVE_KINDS or (
                kind == "stat_bonus"
                and getattr(ae, "stat", None) in {"armor", "magic_resist", "health"}
            ):
                defensive_active += 1

    return _KitSignals(
        ap_dmg_parts=ap_dmg,
        ad_dmg_parts=ad_dmg,
        resist_dmg_parts=resist_dmg,
        health_dmg_parts=health_dmg,
        crit_dmg_parts=crit_dmg,
        resist_active_parts=resist_active,
        health_active_parts=health_active,
        crit_active_parts=crit_active,
        passive_crit_stats=passive_crit,
        has_can_crit=has_can_crit,
        has_on_hit=has_on_hit,
        has_as_cast=has_as_cast,
        cc_count=cc_count,
        dmg_slots=frozenset(dmg_slots),
        active_heals_shields=active_hs,
        combat_self_sustain=combat_self_sustain,
        passive_sustain_count=passive_sustain,
        defensive_active_count=defensive_active,
    )


def _min_basic_damage_cd(
    cooldowns: Mapping[str, tuple[Fraction, ...]], dmg_slots: frozenset[str]
) -> Fraction | None:
    target_slots = [s for s in ("Q", "W", "E") if not dmg_slots or s in dmg_slots]
    best: Fraction | None = None
    for slot in target_slots:
        cds = cooldowns.get(slot)
        if not cds:
            continue
        low = min(cds)
        if best is None or low < best:
            best = low
    return best


def _filter_rotation(template: tuple[str, ...], ranks: Mapping[str, int] | None) -> tuple[str, ...]:
    """Exclude unlearned spell slots (e.g. ``R`` at level 3) when ``ranks`` is provided."""
    if not isinstance(ranks, Mapping) or not ranks:
        return template
    ranks_upper = {str(k).upper(): int(v) for k, v in ranks.items()}
    kept = [step for step in template if step not in _SPELL_SLOTS or ranks_upper.get(step, 0) >= 1]
    return tuple(kept) if kept else ("attack",)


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
    for cand in candidates:
        if cand is None:
            continue
        text = str(cand).strip()
        if text == "" or text.lower() == "auto":
            continue
        if text not in VALID_PROFILES:
            raise ValueError(f"invalid combat profile: {text!r}")
        return text
    return None


def _classify_from_mechanics(champ: _ChampionSignals, kit: _KitSignals | None) -> tuple[str, str]:
    is_ranged = champ.attack_range is not None and champ.attack_range >= _RANGED_THRESHOLD

    if kit is None:
        # Fallback when no kit is available: attack range, base cooldowns, adaptive weight, tags.
        min_cd = _min_basic_damage_cd(champ.cooldowns, frozenset())
        tags = set(champ.tags)
        if "Support" in tags:
            return "enchanter_support", "no kit; Support tag fallback"
        if "Tank" in tags:
            return "tank_frontline", "no kit; Tank tag fallback"
        if "Fighter" in tags:
            return "bruiser_duelist", "no kit; Fighter tag fallback"
        if is_ranged and ("Marksman" in tags or (champ.ap_weight is None and "Mage" not in tags)):
            return "marksman_dps", f"ranged ({champ.attack_range}) AD profile without kit"
        if (
            min_cd is not None
            and min_cd <= _SUSTAINED_CD_THRESHOLD
            and ("Mage" in tags or (champ.ap_weight is not None and champ.ap_weight > 0))
        ):
            return "sustained_caster", f"low basic cooldown ({min_cd} s) AP profile without kit"
        if not is_ranged and champ.base_armor is not None and champ.base_armor >= 35:
            return "bruiser_duelist", f"melee high base armor ({champ.base_armor}) without kit"
        return "burst_combo", "default burst combo (no kit)"

    is_ap_primary = kit.ap_dmg_parts > 0 and kit.ad_dmg_parts == 0
    is_ad_or_crit = (
        kit.ad_dmg_parts > 0
        or kit.has_can_crit
        or kit.has_on_hit
        or kit.has_as_cast
        or kit.crit_dmg_parts > 0
    )
    min_dmg_cd = _min_basic_damage_cd(champ.cooldowns, kit.dmg_slots)
    has_low_cd = min_dmg_cd is not None and min_dmg_cd <= _SUSTAINED_CD_THRESHOLD

    # 1. Enchanter support: ranged AP kit with ally heal/shield focus (not HP-scaling battlemage).
    if (
        is_ranged
        and is_ap_primary
        and kit.active_heals_shields >= 1
        and kit.health_dmg_parts == 0
        and (len(kit.dmg_slots) <= 2 or kit.active_heals_shields >= 2 or kit.cc_count >= 2)
    ):
        return (
            "enchanter_support",
            f"ranged ({champ.attack_range}) AP kit with {kit.active_heals_shields} active "
            f"heal/shield effect(s), {len(kit.dmg_slots)} damage slot(s) and {kit.cc_count} CC",
        )

    # 2. Ranged marksman DPS: ranged champion with AD/crit/on-hit kit.
    if is_ranged and is_ad_or_crit:
        traits: list[str] = [f"ranged ({champ.attack_range})"]
        if kit.has_can_crit:
            traits.append("can_crit")
        if kit.has_on_hit:
            traits.append("applies_on_hit")
        if kit.has_as_cast:
            traits.append("casts_at_attack_speed")
        if kit.ad_dmg_parts > 0:
            traits.append(f"AD scalings ({kit.ad_dmg_parts})")
        return "marksman_dps", ", ".join(traits)

    # 3. Melee crit/on-hit carry (marksman-style crit profile).
    if not is_ranged and (
        (kit.has_can_crit and kit.has_on_hit)
        or kit.passive_crit_stats > 0
        or (
            (kit.crit_dmg_parts + kit.crit_active_parts) > 0
            and champ.base_armor is not None
            and champ.base_armor < 30
        )
    ):
        return (
            "marksman_dps",
            "melee crit/on-hit carry kit (can_crit/applies_on_hit or passive crit scaling)",
        )

    # 4. Sustained AP caster: AP kit with low-cooldown spammable basic spell (<= 3.5 s).
    if (
        is_ap_primary
        and has_low_cd
        and kit.cc_count <= 2
        and kit.resist_dmg_parts == 0
        and kit.health_dmg_parts == 0
    ):
        return (
            "sustained_caster",
            f"AP kit with low basic damage cooldown ({min_dmg_cd} s <= 3.5 s)",
        )

    # 5. Tank frontline: melee with multi-CC or defensive resistance/health damage scaling.
    if not is_ranged and (
        kit.cc_count >= 2
        or (kit.resist_dmg_parts + kit.resist_active_parts >= 1 and kit.ad_dmg_parts <= 2)
        or (kit.health_dmg_parts >= 2 and kit.ad_dmg_parts <= 2)
    ):
        return (
            "tank_frontline",
            f"melee frontline kit (cc_effects={kit.cc_count}, "
            f"resist_scalings={kit.resist_dmg_parts + kit.resist_active_parts}, "
            f"health_dmg={kit.health_dmg_parts})",
        )

    # 6. Bruiser duelist: melee with combat self-sustain/shields/defensives or fighter profile.
    if not is_ranged and (
        kit.combat_self_sustain > 0
        or kit.passive_sustain_count > 0
        or kit.defensive_active_count > 0
        or kit.health_active_parts > 0
        or kit.health_dmg_parts > 0
        or (champ.base_armor is not None and champ.base_armor >= 35)
    ):
        sustain_total = kit.combat_self_sustain + kit.passive_sustain_count
        return (
            "bruiser_duelist",
            f"melee duelist kit (self_sustain={sustain_total}, "
            f"defensive_actives={kit.defensive_active_count}, base_armor={champ.base_armor})",
        )

    # 7. Burst combo: ranged AP mages with medium/high CDs and melee assassins.
    range_label = f"ranged ({champ.attack_range})" if is_ranged else f"melee ({champ.attack_range})"
    return (
        "burst_combo",
        f"{range_label} burst kit (min_basic_dmg_cd={min_dmg_cd} s, cc_effects={kit.cc_count})",
    )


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
    """Infer deterministic combat profile from ChampionData/dict, Kit, and DerivedRecords."""
    override_value = _resolve_override(profile, override, profile_override, forced_profile, kwargs)

    if override_value is not None:
        chosen = override_value
        overridden = True
        notes = f"explicit override to {chosen}"
    else:
        champ_sig = _extract_champion_signals(champion, derived)
        kit_sig = _extract_kit_signals(kit)
        chosen, notes = _classify_from_mechanics(champ_sig, kit_sig)
        overridden = False

    rotation = _filter_rotation(_ROTATION[chosen], ranks if isinstance(ranks, Mapping) else None)
    return InferredProfile(
        profile=chosen,
        primary_objective=_PRIMARY_OBJECTIVE[chosen],
        rotation=rotation,
        notes=notes,
        overridden=overridden,
    )
