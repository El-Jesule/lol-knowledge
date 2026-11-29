"""Vocabulary shared by every formula: stats, scopes, subjects and operations."""

from __future__ import annotations

STAT_SUBJECTS = frozenset({"champion", "target"})
STAT_SCOPES = frozenset({"base", "bonus", "total", "current", "max", "missing_fraction"})
MAX_FORMULA_DEPTH = 32

# Which scopes make sense for each stat. The engine resolves ``total`` to the
# bare key, ``base``/``bonus`` to ``<scope>_<stat>`` and ``current``/``max`` to
# ``<scope>_<stat>`` (for example ``current_health``). ``missing_fraction`` is the
# target's missing health over its maximum, 0 to 1 (``missing_fraction_health``).
STAT_SCOPES_BY_STAT: dict[str, frozenset[str]] = {
    "attack_damage": frozenset({"base", "bonus", "total"}),
    "ability_power": frozenset({"total"}),
    "health": frozenset({"base", "bonus", "total", "current", "max", "missing_fraction"}),
    "mana": frozenset({"base", "bonus", "total"}),
    "armor": frozenset({"base", "bonus", "total"}),
    "magic_resist": frozenset({"base", "bonus", "total"}),
    "move_speed": frozenset({"base", "bonus", "total"}),
    "health_regen": frozenset({"total"}),
    "mana_regen": frozenset({"total"}),
    "mana_regen_percent": frozenset({"bonus"}),
    "crit_chance": frozenset({"total"}),
    "crit_damage_bonus": frozenset({"total"}),
    "attack_speed": frozenset({"total"}),
    "attack_speed_bonus": frozenset({"total"}),
    "life_steal": frozenset({"total"}),
    "omnivamp": frozenset({"total"}),
    "heal_and_shield_power": frozenset({"total"}),
    "tenacity": frozenset({"total"}),
    "lethality": frozenset({"total"}),
    "armor_penetration_percent": frozenset({"total"}),
    "bonus_armor_penetration_percent": frozenset({"total"}),
    "magic_penetration_percent": frozenset({"total"}),
    "magic_penetration_flat": frozenset({"total"}),
    "ability_haste": frozenset({"total"}),
    "basic_ability_haste": frozenset({"total"}),
    "ultimate_haste": frozenset({"total"}),
    "adaptive_force": frozenset({"bonus"}),
}
# Operations allowed in the item catalog. ``by_level`` (one value per champion
# level) was added in catalog version 12 for client level breakpoints.
OBJECT_OPS = frozenset(
    {
        "by_level",
        "linear_by_level",
        "constant",
        "stat",
        "percent_of",
        "add",
        "mul",
        "min",
        "by_holder_range",
        "unknown",
        "unsupported",
    }
)
# Champion kits also need per-rank values, scenario inputs and exact staircases over an
# input (``floor_div``) plus an upper bound for converted percentages (``max``).
ABILITY_OPS = OBJECT_OPS | {"by_rank", "input", "floor_div", "max"}
ALL_OPS = ABILITY_OPS
