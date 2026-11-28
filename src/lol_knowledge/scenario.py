"""Ability scenarios: attacker sheet + kit + target → mitigated damage per part.

Pure functions over already-loaded values; the CLI does the loading.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any

from .damage import DamageResult, DamageType, Modifiers, mitigate
from .errors import StatsError
from .kit import DamagePart, Kit, ability_damage
from .stats import ItemData, Label, StatSheet, weakest
from .survival import validate_shield_type

# Unit kinds that item conditions and limits distinguish.
TARGET_KINDS = frozenset({"champion", "monster", "minion", "structure"})

PENETRATION = {
    DamageType.PHYSICAL: ("armor_penetration_percent", "lethality"),
    DamageType.MAGIC: ("magic_penetration_percent", "magic_penetration_flat"),
}


@dataclass(frozen=True)
class Target:
    """The defender: resistances, health stats for formulas, and how they were obtained.

    ``kind`` is ``None`` when nobody said what the target is; effects that
    depend on it must then refuse to guess. ``items`` are the target's own
    items, whose damage-taken effects a rotation applies.
    """

    armor: Fraction
    magic_resist: Fraction
    stats: Mapping[str, Fraction]
    label: Label
    description: str
    kind: str | None = None
    items: tuple[ItemData, ...] = ()
    shield: Fraction = Fraction(0)
    shield_type: str = "normal"
    runes: tuple[int, ...] = ()
    level: int | None = None
    base_armor: Fraction | None = None

    def resistance(self, damage_type: DamageType) -> Fraction | None:
        if damage_type is DamageType.PHYSICAL:
            return self.armor
        if damage_type is DamageType.MAGIC:
            return self.magic_resist
        return None


def _health(
    max_health: Fraction | None,
    current_health: Fraction | None,
    bonus_health: Fraction | None = None,
) -> dict[str, Fraction]:
    stats: dict[str, Fraction] = {}
    if bonus_health is not None:
        if bonus_health < 0:
            raise StatsError("target bonus health must not be negative")
        if max_health is not None and bonus_health > max_health:
            raise StatsError("target bonus health exceeds its max health")
        stats["bonus_health"] = bonus_health
    if max_health is not None:
        if max_health <= 0:
            raise StatsError("target max health must be positive")
        stats["max_health"] = max_health
    if current_health is not None:
        if current_health < 0:
            raise StatsError("target current health must not be negative")
        if max_health is not None and current_health > max_health:
            raise StatsError("target current health exceeds its max health")
        stats["current_health"] = current_health
    elif max_health is not None:
        stats["current_health"] = max_health
    return stats


def _validated_shield(shield: Fraction | None, shield_type: str) -> tuple[Fraction, str]:
    kind = validate_shield_type(shield_type)
    if shield is None:
        return Fraction(0), kind
    if shield < 0:
        raise StatsError("target shield must not be negative")
    return shield, kind


def target_from_values(
    armor: Fraction,
    magic_resist: Fraction,
    *,
    max_health: Fraction | None = None,
    current_health: Fraction | None = None,
    bonus_health: Fraction | None = None,
    kind: str | None = None,
    shield: Fraction | None = None,
    shield_type: str = "normal",
    base_armor: Fraction | None = None,
) -> Target:
    """A target given by hand.

    Its values are scenario inputs, not knowledge, so they weaken no label.
    """
    if kind is not None and kind not in TARGET_KINDS:
        raise StatsError(f"unknown target kind {kind!r} (use {', '.join(sorted(TARGET_KINDS))})")
    shield_amount, shield_kind = _validated_shield(shield, shield_type)
    description = f"armor {armor}, magic resist {magic_resist}"
    if kind is not None:
        description = f"{kind}, {description}"
    return Target(
        armor,
        magic_resist,
        _health(max_health, current_health, bonus_health),
        Label.OFFICIAL,
        description,
        kind,
        shield=shield_amount,
        shield_type=shield_kind,
        base_armor=base_armor,
    )


def target_from_sheet(
    sheet: StatSheet,
    *,
    current_health: Fraction | None = None,
    shield: Fraction | None = None,
    shield_type: str = "normal",
    runes: tuple[int, ...] = (),
) -> Target:
    """A target champion resolved with the same stat sheet as the attacker."""
    armor, magic_resist, health = sheet["armor"], sheet["magic_resist"], sheet["health"]
    shield_amount, shield_kind = _validated_shield(shield, shield_type)
    items = ", ".join(item.id for item in sheet.items) or "no items"
    return Target(
        armor.total(),
        magic_resist.total(),
        _health(health.total(), current_health, health.scoped("bonus")),
        weakest((armor.label, magic_resist.label, health.label)),
        f"{sheet.champion.id} level {sheet.level} ({items})",
        "champion",
        sheet.items,
        shield=shield_amount,
        shield_type=shield_kind,
        runes=tuple(runes),
        level=sheet.level,
        base_armor=armor.scoped("base"),
    )


@dataclass(frozen=True)
class PartOutcome:
    part: DamagePart
    mitigation: DamageResult


@dataclass(frozen=True)
class CaseOutcome:
    id: str
    name: str
    parts: tuple[PartOutcome, ...]
    targets_hit: int = 1
    secondary_damage_ratio: Fraction = Fraction(1)
    aoe: bool | None = None
    max_targets: int | None = None

    @property
    def primary_total(self) -> Fraction:
        return sum((item.mitigation.damage for item in self.parts), start=Fraction(0))

    @property
    def secondary_total(self) -> Fraction:
        return self.primary_total * (self.targets_hit - 1) * self.secondary_damage_ratio

    @property
    def total(self) -> Fraction:
        return self.primary_total + self.secondary_total


@dataclass(frozen=True)
class AbilityOutcome:
    slot: str
    name: str
    rank: int
    cases: tuple[CaseOutcome, ...]
    label: Label
    not_modelled: tuple[str, ...]
    target_count: int = 1
    notes: tuple[str, ...] = ()


_EMPTY_MODIFIERS = Modifiers()


def penetration_modifiers(sheet: StatSheet, damage_type: DamageType) -> Modifiers:
    """The attacker's penetration against ``damage_type``; true damage has none."""
    if damage_type not in PENETRATION:
        return _EMPTY_MODIFIERS
    cached = sheet._pen_cache.get(damage_type)
    if cached is not None:
        return cached
    percent, flat = PENETRATION[damage_type]
    mods = Modifiers(
        percent_penetration=sheet[percent].sources(), flat_penetration=sheet[flat].sources()
    )
    sheet._pen_cache[damage_type] = mods
    return mods


def evaluate_ability(
    kit: Kit,
    sheet: StatSheet,
    slot: str,
    rank: int,
    target: Target,
    *,
    case: str | None = None,
    inputs: Mapping[str, Any] | None = None,
    target_count: int = 1,
    flat_reduction: Sequence[Fraction] = (),
    percent_reduction: Sequence[Fraction] = (),
) -> AbilityOutcome:
    """Raw damage of each part from the kit, mitigated by the target's matching resistance."""
    if isinstance(target_count, bool) or not isinstance(target_count, int) or target_count < 1:
        raise StatsError("target count must be an integer >= 1")
    flat_reds = tuple(flat_reduction)
    pct_reds = tuple(percent_reduction)
    ability = kit.ability(slot)
    target_stats = dict(target.stats)
    if "max_health" in target_stats and "current_health" in target_stats:
        target_stats["missing_fraction_health"] = (
            1 - target_stats["current_health"] / target_stats["max_health"]
        )
    parts = ability_damage(kit, slot, rank, sheet, case=case, target=target_stats, inputs=inputs)
    # Unmodelled sources on the sheet (tree runes) could change the damage.
    labels = [target.label, *([Label.PENDING] if sheet.pending_effects else [])]
    notes: list[str] = []
    by_case: dict[str, list[PartOutcome]] = {}
    for part in parts:
        resistance = target.resistance(part.damage_type)
        mods = penetration_modifiers(sheet, part.damage_type)
        if part.damage_type in PENETRATION and (flat_reds or pct_reds):
            mods = replace(
                mods,
                flat_reduction=(*mods.flat_reduction, *flat_reds),
                percent_reduction=(*mods.percent_reduction, *pct_reds),
            )
        mitigation = mitigate(
            part.raw,
            part.damage_type,
            resistance,
            mods,
            base_resistance=target.base_armor if part.damage_type is DamageType.PHYSICAL else None,
        )
        labels.append(part.label)
        if part.damage_type in PENETRATION:
            percent, flat = PENETRATION[part.damage_type]
            labels += [sheet[percent].label, sheet[flat].label]
        by_case.setdefault(part.case, []).append(PartOutcome(part, mitigation))
    cases: list[CaseOutcome] = []
    for case_id, items in by_case.items():
        case_spec = ability.case(case_id)
        targets_hit, sec_ratio, unverified = case_spec.resolve_targets(target_count)
        if unverified:
            labels.append(Label.PENDING)
            notes.append(
                f"{ability.slot}.{case_id}: kit does not declare aoe or max_targets; "
                f"evaluated against 1 of {target_count} targets"
            )
        cases.append(
            CaseOutcome(
                case_id,
                case_spec.name,
                tuple(items),
                targets_hit=targets_hit,
                secondary_damage_ratio=sec_ratio,
                aoe=case_spec.aoe,
                max_targets=case_spec.max_targets,
            )
        )
    return AbilityOutcome(
        ability.slot,
        ability.name,
        rank,
        tuple(cases),
        weakest(labels),
        ability.not_modelled,
        target_count=target_count,
        notes=tuple(notes),
    )
