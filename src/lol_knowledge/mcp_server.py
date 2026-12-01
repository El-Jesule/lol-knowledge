"""Local Model Context Protocol (MCP) server over stdio (IA-04, DEC-02).

Pure Python standard library (JSON-RPC 2.0 newline-delimited frames on stdin/stdout).
Never writes logs to stdout; all diagnostics go to stderr.
Every tool executes through ``lol_knowledge.contract.execute_request`` so every
response conforms to ``lol-knowledge-contract/1`` with explicit labels,
assumptions and not-modelled declarations (IA-01..IA-03).
"""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, TextIO

from . import __version__
from .cache import DEFAULT_CACHE
from .contract import CONTRACT_SCHEMA, execute_request
from .map_buffs import BUFF_IDS
from .optimizer import OBJECTIVES, SCENARIOS, THRESHOLD_ARCHETYPES, VALID_PROFILES

LOGGER = logging.getLogger(__name__)

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "lol-knowledge"

# Objective and profile enums shared by every tool schema that exposes them.
_OBJECTIVE_ENUM = sorted(OBJECTIVES)
_PROFILE_ENUM = ["auto", *sorted(VALID_PROFILES)]

SERVER_INSTRUCTIONS = (
    "LoL-Knowledge deterministic League of Legends calculator (contract "
    f"{CONTRACT_SCHEMA}). Rules: "
    "(1) NEVER compute League stats, damage, EHP, survival or build rankings mentally; "
    "always call the matching lol_* tool. "
    "(2) Use lol_lookup first if you need exact champion case names, item IDs or rune IDs. "
    "(3) If required scenario parameters (level, target resistances/health, learned ranks, "
    "steps, budget) are missing from the user's question, either ask the user or state "
    "them explicitly as assumptions. "
    "(4) When explaining any result, ALWAYS report result_label, weakest_input_label "
    "(Oficial / Derivado / Pendiente de verificación), assumptions, and not_modelled, "
    "and keep verified_builds strictly separate from pending_builds. "
    "(5) For lol_optimize, keep pareto_builds separate from verified_builds/pending_builds "
    "and report both axes (objective + secondary_objective) whenever pareto_builds is "
    "non-empty; min_stats/max_stats only constrain complete builds. A build's `items` array "
    "is sorted canonically by numeric item ID, NEVER a purchase order: always set "
    "`purchase_curve=true` (and/or `optimize_curve=true`) when recommending a build order "
    "and read the sequence from `purchase_curve` / `curve_metrics` (ordered by exact "
    "delta_score / item_gold). "
    "(6) When the user already owns a build, call lol_doctor before searching a new one and "
    "report its exact overkill/deficit, penetration recommendation, resource bottleneck and "
    "one-item swaps, keeping pending swaps separate from verified swaps. "
    "(7) In lol_optimize, a threshold is a requirement, not a maximization target: report "
    "threshold_met with the exact deficit or avoided overkill. Report curve_metrics / "
    "back_smoothness, min_cycles mana autonomy, game_state branches and reliability "
    "separately, and never present a Pendiente de verificación value as verified. "
    "(8) Neutral Rift buffs (MEC-32: elemental dragons, souls, Elder, Baron, blue/red buff) "
    "are declared through `buffs` in lol_stats, lol_ability, lol_rotation, lol_survive, "
    "lol_duel (shared by both fighters) and lol_optimize. Every declared buff is echoed with "
    "applied=false and effect_status=not_applied because the patch 16.23 amplifier is "
    "Pendiente de verificación: report the declaration and the limitation, never a bonus."
)

_BUFFS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": (
        "Declared neutral Rift buffs (MEC-32) as 'id[=stacks]' strings or {id, stacks} "
        "objects. Elemental accumulations accept 0..4 stacks; souls, Elder, Baron, blue_buff "
        "and red_buff accept 0..1. The buff is validated and echoed with applied=false "
        "because its patch 16.23 amplifier is Pendiente de verificación."
    ),
    "items": {
        "anyOf": [
            {"type": "string"},
            {
                "type": "object",
                "required": ["id"],
                "properties": {
                    "id": {"type": "string", "enum": list(BUFF_IDS)},
                    "stacks": {"type": "integer", "minimum": 0, "maximum": 4},
                },
            },
        ]
    },
}

_THRESHOLD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["archetype"],
    "description": (
        "Satisficing requirement (INT-01): meet it exactly, then spend the remaining slots on "
        "secondary_objective. oneshot/reset_kill need target_hp (defaults to the declared "
        "target's max health) and reset_kill also needs max_duration; survive_burst needs "
        "incoming + min_hp_margin; frontline_hold needs min_survival_seconds and a timeline."
    ),
    "properties": {
        "archetype": {"type": "string", "enum": sorted(THRESHOLD_ARCHETYPES)},
        "target_hp": {"type": "number"},
        "margin": {"type": "number"},
        "max_duration": {"type": "number"},
        "secondary_objective": {"type": "string", "enum": _OBJECTIVE_ENUM},
        "min_hp_margin": {"type": "number"},
        "min_survival_seconds": {"type": "number"},
        "incoming": {
            "type": "string",
            "description": 'Declared incoming combo, e.g. "attack:800, magic:400".',
        },
        "cc": {
            "type": "array",
            "description": "Declared enemy control load; airborne/suppression ignore tenacity.",
            "items": {
                "type": "object",
                "required": ["kind", "seconds"],
                "properties": {
                    "kind": {"type": "string"},
                    "seconds": {"type": "number"},
                    "source": {"type": "string"},
                },
            },
        },
    },
}

_TARGET_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Enemy target: either {champion, level, items?, runes?, shards?, inputs?} "
        "or {armor, mr, max_health?, kind?}."
    ),
    "properties": {
        "champion": {"type": "string"},
        "level": {"type": "integer", "minimum": 1, "maximum": 18},
        "items": {"type": "array", "items": {"type": "string"}},
        "runes": {"type": "array", "items": {"type": "integer"}},
        "shards": {"type": "array", "items": {"type": "integer"}},
        "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
        "armor": {"type": "number"},
        "mr": {"type": "number"},
        "max_health": {"type": "number"},
        "current_health": {"type": "number"},
        "bonus_health": {"type": "number"},
        "kind": {"type": "string", "enum": ["champion", "minion", "monster", "structure"]},
        "shield": {"type": "number"},
        "shield_type": {"type": "string", "enum": ["normal", "physical", "magic"]},
    },
}

_ENEMY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Enemy attacker / duel opponent: {champion, level, steps?, items?, runes?, shards?, "
        "summoners?, learned?, priority_slots?, range?, health?, shield?, inputs?}."
    ),
    "properties": {
        "champion": {"type": "string"},
        "level": {"type": "integer", "minimum": 1, "maximum": 18},
        "items": {"type": "array", "items": {"type": "string"}},
        "runes": {"type": "array", "items": {"type": "integer"}},
        "shards": {"type": "array", "items": {"type": "integer"}},
        "summoners": {"type": "array", "items": {"type": "string"}},
        "elixir": {
            "type": "string",
            "description": "Active elixir: 2138/iron, 2139/sorcery, 2140/wrath.",
        },
        "ornn_item": {
            "type": "string",
            "description": "Single equipped legendary item ID upgraded by Ornn.",
        },
        "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
        "steps": {"type": "string"},
        "priority_slots": {"type": "array", "items": {"type": "string"}},
        "range": {"type": "string", "enum": ["melee", "ranged"]},
        "health": {"type": "number"},
        "shield": {"type": "number"},
        "shield_type": {"type": "string", "enum": ["normal", "physical", "magic"]},
        "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
    },
}

_DUEL_FIGHTER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["champion", "level"],
    "description": (
        "One combatant in a 1v1 duel: {champion, level, items?, runes?, shards?, summoners?, "
        "learned?, steps?, priority_slots?, range?, health?, shield?, shield_type?, resource?, "
        "allow_insufficient_resource?, apply_passives?, inputs?, assume?}."
    ),
    "properties": {
        "champion": {"type": "string"},
        "level": {"type": "integer", "minimum": 1, "maximum": 18},
        "items": {"type": "array", "items": {"type": "string"}},
        "runes": {"type": "array", "items": {"type": "integer"}},
        "shards": {"type": "array", "items": {"type": "integer"}},
        "summoners": {"type": "array", "items": {"type": "string"}},
        "elixir": {
            "type": "string",
            "description": "Active elixir: 2138/iron, 2139/sorcery, 2140/wrath.",
        },
        "ornn_item": {
            "type": "string",
            "description": "Single equipped legendary item ID upgraded by Ornn.",
        },
        "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
        "steps": {"type": "string"},
        "priority_slots": {"type": "array", "items": {"type": "string"}},
        "range": {"type": "string", "enum": ["melee", "ranged"]},
        "health": {"type": "number"},
        "shield": {"type": "number"},
        "shield_type": {"type": "string", "enum": ["normal", "physical", "magic"]},
        "resource": {"type": "number"},
        "allow_insufficient_resource": {"type": "boolean"},
        "apply_passives": {"type": "boolean"},
        "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
        "assume": {"type": "object", "additionalProperties": {"type": "string"}},
    },
}

TOOLS: tuple[dict[str, Any], ...] = (
    {
        "name": "lol_lookup",
        "description": (
            "Search or inspect champions (including exact kit ability cases and inputs), "
            "purchasable items (IDs, gold, effect_review status), runes/shards or summoner spells."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["entity"],
            "properties": {
                "entity": {"type": "string", "enum": ["champion", "items", "runes", "summoners"]},
                "champion": {
                    "type": "string",
                    "description": "Champion name/id when entity='champion'.",
                },
                "query": {
                    "type": "string",
                    "description": "Substring filter for items, runes or summoners.",
                },
                "only_complete": {
                    "type": "boolean",
                    "description": "Only items with effect_review='complete'.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
        },
    },
    {
        "name": "lol_stats",
        "description": (
            "Compute a champion's exact stat sheet, effective health, ability and summoner "
            "cooldowns, and resource pool for a given level, items, runes and summoners."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["champion", "level"],
            "properties": {
                "champion": {"type": "string"},
                "level": {"type": "integer", "minimum": 1, "maximum": 18},
                "items": {"type": "array", "items": {"type": "string"}},
                "runes": {"type": "array", "items": {"type": "integer"}},
                "shards": {"type": "array", "items": {"type": "integer"}},
                "summoners": {"type": "array", "items": {"type": "string"}},
                "elixir": {"type": "string"},
                "ornn_item": {"type": "string"},
                "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
                "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
                "assume": {"type": "object", "additionalProperties": {"type": "string"}},
                "allow_illegal_build": {"type": "boolean"},
                "buffs": _BUFFS_SCHEMA,
            },
        },
    },
    {
        "name": "lol_ability",
        "description": (
            "Compute post-mitigation damage of one champion ability rank against a target "
            "(supports multi-target via target_count)."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["champion", "level", "ability", "rank", "target"],
            "properties": {
                "champion": {"type": "string"},
                "level": {"type": "integer", "minimum": 1, "maximum": 18},
                "ability": {"type": "string", "enum": ["Q", "W", "E", "R"]},
                "rank": {"type": "integer", "minimum": 1, "maximum": 6},
                "case": {"type": "string"},
                "items": {"type": "array", "items": {"type": "string"}},
                "runes": {"type": "array", "items": {"type": "integer"}},
                "shards": {"type": "array", "items": {"type": "integer"}},
                "summoners": {"type": "array", "items": {"type": "string"}},
                "elixir": {"type": "string"},
                "ornn_item": {"type": "string"},
                "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
                "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
                "assume": {"type": "object", "additionalProperties": {"type": "string"}},
                "allow_illegal_build": {"type": "boolean"},
                "target": _TARGET_SCHEMA,
                "target_count": {"type": "integer", "minimum": 1},
                "target_flat_reduction": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Flat resistance reduction sources applied before penetration.",
                },
                "target_percent_reduction": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Percent resistance reduction shares (0..1) before penetration.",
                },
                "buffs": _BUFFS_SCHEMA,
            },
        },
    },
    {
        "name": "lol_rotation",
        "description": (
            "Simulate an ordered combat rotation (basic attacks, ability casts, item actives, "
            "summoner:<name> casts, waits) with passives, runes, burns, shields, healing, "
            "resources and multi-target splash."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["champion", "level", "steps", "target"],
            "properties": {
                "champion": {"type": "string"},
                "level": {"type": "integer", "minimum": 1, "maximum": 18},
                "steps": {
                    "type": "string",
                    "description": 'E.g. "E Q.both W.all summoner:ignite" or "R.dash@3".',
                },
                "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
                "items": {"type": "array", "items": {"type": "string"}},
                "runes": {"type": "array", "items": {"type": "integer"}},
                "shards": {"type": "array", "items": {"type": "integer"}},
                "summoners": {"type": "array", "items": {"type": "string"}},
                "attacker_range": {"type": "string", "enum": ["melee", "ranged"]},
                "timeline": {"type": "boolean"},
                "windows": {
                    "type": "array",
                    "items": {"type": "number"},
                    "description": "Cumulative damage/DPS over [0, W] s (requires timeline=true).",
                },
                "elixir": {"type": "string"},
                "ornn_item": {"type": "string"},
                "target": _TARGET_SCHEMA,
                "target_count": {"type": "integer", "minimum": 1},
                "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
                "assume": {"type": "object", "additionalProperties": {"type": "string"}},
                "allow_illegal_build": {"type": "boolean"},
                "attacker_resource": {"type": "number"},
                "allow_insufficient_resource": {"type": "boolean"},
                "crit_mode": {"type": "string", "enum": ["explicit", "expected"]},
                "buffs": _BUFFS_SCHEMA,
            },
        },
    },
    {
        "name": "lol_survive",
        "description": (
            "Reverse defense simulation: check whether a champion survives incoming hits or an "
            "enemy rotation, including champion defensive passives, summoner spells (Barrier, "
            "Heal, Exhaust, Cleanse), Lifeline shields, Guardian, Bone Plating, Second Wind "
            "and Thorns."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["champion", "level"],
            "properties": {
                "champion": {"type": "string"},
                "level": {"type": "integer", "minimum": 1, "maximum": 18},
                "items": {"type": "array", "items": {"type": "string"}},
                "runes": {"type": "array", "items": {"type": "integer"}},
                "shards": {"type": "array", "items": {"type": "integer"}},
                "summoners": {"type": "array", "items": {"type": "string"}},
                "elixir": {"type": "string"},
                "ornn_item": {"type": "string"},
                "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
                "defender_casts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": 'Defensive Q/W/E/R casts, e.g. ["W=5", "R=3"] or ["W"].',
                },
                "incoming": {
                    "type": "string",
                    "description": 'Manual hits, e.g. "attack:500, magic:350".',
                },
                "enemy": _ENEMY_SCHEMA,
                "defender_health": {"type": "number"},
                "defender_shield": {"type": "number"},
                "defender_shield_type": {"type": "string", "enum": ["normal", "physical", "magic"]},
                "timeline": {"type": "boolean"},
                "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
                "assume": {"type": "object", "additionalProperties": {"type": "string"}},
                "allow_illegal_build": {"type": "boolean"},
                "buffs": _BUFFS_SCHEMA,
            },
        },
    },
    {
        "name": "lol_duel",
        "description": (
            "Simulate a deterministic coupled 1v1 duel between fighter_a and fighter_b over an "
            "exact discrete-event timeline: both sides exchange attacks, abilities, item actives, "
            "summoners, runes, passives, burns, heals, shields, DR, invulnerability, dodge, "
            "spell shields, Thornmail reflect and Guardian Angel stasis."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["fighter_a", "fighter_b"],
            "properties": {
                "fighter_a": _DUEL_FIGHTER_SCHEMA,
                "fighter_b": _DUEL_FIGHTER_SCHEMA,
                "mode": {
                    "type": "string",
                    "enum": ["scripted_then_attack", "strict_scripted", "priority_loop"],
                },
                "tie_break": {
                    "type": "string",
                    "enum": ["simultaneous", "a_first", "b_first"],
                },
                "max_duration": {"type": "number"},
                "crit_mode": {"type": "string", "enum": ["explicit", "expected"]},
                "allow_illegal_build": {"type": "boolean"},
                "buffs": _BUFFS_SCHEMA,
            },
        },
    },
    {
        "name": "lol_optimize",
        "description": (
            "Search legal Summoner's Rift builds optimizing a measurable objective "
            "(rotation_damage, dps, effective_health_*, time_to_die, healing, duel, "
            "move_speed, ability_haste, shield_and_heal_output). "
            "Optional Pareto frontier over a secondary objective (secondary_objective / "
            "pareto_with_identity), stat thresholds (min_stats / max_stats), combat profile "
            "(profile) and worker count (jobs). "
            "Separates verified (Oficial/Derivado) builds from Pendiente de verificación builds."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["champion", "level", "objective"],
            "properties": {
                "champion": {"type": "string"},
                "level": {"type": "integer", "minimum": 1, "maximum": 18},
                "objective": {
                    "type": "string",
                    "enum": _OBJECTIVE_ENUM,
                },
                "secondary_objective": {
                    "type": "string",
                    "enum": _OBJECTIVE_ENUM,
                    "description": "Second axis of the Pareto frontier (OPT-07).",
                },
                "pareto_with_identity": {
                    "type": "boolean",
                    "description": (
                        "Infer secondary_objective from the champion's combat profile when "
                        "it is omitted (OPT-07)."
                    ),
                },
                "profile": {
                    "type": "string",
                    "enum": _PROFILE_ENUM,
                    "description": (
                        "Combat profile used by identity inference (default: auto = inferred)."
                    ),
                },
                "min_stats": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": (
                        "Reject complete builds below these stat totals, e.g. "
                        '{"crit_chance": 1} (OPT-07).'
                    ),
                },
                "max_stats": {
                    "type": "object",
                    "additionalProperties": {"type": "number"},
                    "description": (
                        "Reject complete builds above these stat totals, e.g. "
                        '{"move_speed": 340} (OPT-07).'
                    ),
                },
                "jobs": {
                    "anyOf": [
                        {"type": "integer", "minimum": 1},
                        {"type": "string", "enum": ["auto"]},
                    ],
                    "description": "Worker processes for the search (default: auto).",
                },
                "budget": {"type": "integer", "minimum": 0},
                "slots": {"type": "integer", "minimum": 1, "maximum": 6},
                "required_items": {"type": "array", "items": {"type": "string"}},
                "forbidden_items": {"type": "array", "items": {"type": "string"}},
                "require_boots": {"type": "boolean"},
                "tier": {"type": "string", "enum": ["completed", "all"]},
                "only_verified": {"type": "boolean"},
                "use_item_actives": {"type": "boolean"},
                "elixir": {"type": "string"},
                "ornn_upgrade": {
                    "type": "boolean",
                    "description": "Pick the single best Ornn Masterwork item upgrade per build.",
                },
                "purchase_curve": {
                    "type": "boolean",
                    "description": (
                        "Step-by-step 1..k purchase order for the top build ordered by exact "
                        "gold efficiency (delta_score / item_gold); use this instead of the "
                        "ID-sorted `items` array for buy order (OPT-04)."
                    ),
                },
                "gold_checkpoints": {
                    "type": "array",
                    "items": {"type": "integer", "minimum": 1},
                    "description": "Gold checkpoints for partial-build power curve (OPT-04).",
                },
                "top": {"type": "integer", "minimum": 1, "maximum": 20},
                "beam_width": {"type": "integer", "minimum": 1, "maximum": 64},
                "pool_limit": {"type": "integer", "minimum": 4, "maximum": 64},
                "damage_mix_physical": {"type": "number"},
                "steps": {"type": "string"},
                "priority_slots": {"type": "array", "items": {"type": "string"}},
                "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
                "attacker_range": {"type": "string", "enum": ["melee", "ranged"]},
                "target": _TARGET_SCHEMA,
                "target_count": {"type": "integer", "minimum": 1},
                "incoming": {"type": "string"},
                "enemy": _ENEMY_SCHEMA,
                "duel_mode": {
                    "type": "string",
                    "enum": ["scripted_then_attack", "strict_scripted", "priority_loop"],
                },
                "duel_tie_break": {
                    "type": "string",
                    "enum": ["simultaneous", "a_first", "b_first"],
                },
                "duel_max_duration": {"type": "number"},
                "crit_mode": {"type": "string", "enum": ["explicit", "expected"]},
                "defender_casts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": 'Defensive Q/W/E/R casts for time_to_die, e.g. ["W=5"].',
                },
                "timeline": {"type": "boolean"},
                "runes": {"type": "array", "items": {"type": "integer"}},
                "shards": {"type": "array", "items": {"type": "integer"}},
                "summoners": {"type": "array", "items": {"type": "string"}},
                "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
                "assume": {"type": "object", "additionalProperties": {"type": "string"}},
                "allow_illegal_build": {"type": "boolean"},
                "buffs": _BUFFS_SCHEMA,
                "threshold": _THRESHOLD_SCHEMA,
                "optimize_curve": {
                    "type": "boolean",
                    "description": (
                        "Rank the reported builds by the exact weighted power curve of their "
                        "1..k prefixes ordered by exact gold efficiency (delta_score / item_gold) "
                        "and report back_smoothness (INT-02)."
                    ),
                },
                "curve_weights": {
                    "type": "array",
                    "items": {"type": "number", "minimum": 0},
                    "description": "Exact prefix weights for optimize_curve (default 3,3,2,1,1,1).",
                },
                "min_cycles": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Require this many sustained rotation cycles of exact mana autonomy; "
                        "champions without mana are never penalized (INT-03)."
                    ),
                },
                "scenario": {
                    "type": "string",
                    "enum": sorted(SCENARIOS),
                    "description": (
                        "Run the ahead/even/behind branches and report the selected pivot plus "
                        "the item diff of every branch; requires an explicit budget (INT-04)."
                    ),
                },
                "miss_slots": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Ability slots that explicitly miss in the reliability scenario, "
                        'e.g. ["Q"] (INT-04).'
                    ),
                },
                "skillshot_reliability": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1,
                    "description": (
                        "Exact probability that the declared miss_slots land; omitted means the "
                        "pure failure case (0)."
                    ),
                },
            },
        },
    },
    {
        "name": "lol_doctor",
        "description": (
            "Audit one declared build instead of searching a new one: exact overkill/deficit "
            "against the target or a threshold, percent-versus-flat penetration crossover, "
            "mana/survival bottleneck and the top 3 legal one-item swaps that strictly improve "
            "the objective (INT-05). Reports every exact Fraction next to its float mirror."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["champion", "level", "items"],
            "properties": {
                "champion": {"type": "string"},
                "level": {"type": "integer", "minimum": 1, "maximum": 18},
                "items": {"type": "array", "items": {"type": "string"}},
                "objective": {"type": "string", "enum": _OBJECTIVE_ENUM},
                "target": _TARGET_SCHEMA,
                "threshold": _THRESHOLD_SCHEMA,
                "budget": {"type": "integer", "minimum": 0},
                "slots": {"type": "integer", "minimum": 1, "maximum": 6},
                "required_items": {"type": "array", "items": {"type": "string"}},
                "forbidden_items": {"type": "array", "items": {"type": "string"}},
                "require_boots": {"type": "boolean"},
                "tier": {"type": "string", "enum": ["completed", "all"]},
                "only_verified": {"type": "boolean"},
                "learned": {"type": "object", "additionalProperties": {"type": "integer"}},
                "attacker_range": {"type": "string", "enum": ["melee", "ranged"]},
                "steps": {"type": "string"},
                "timeline": {"type": "boolean"},
                "inputs": {"type": "object", "additionalProperties": {"type": "number"}},
                "assume": {"type": "object", "additionalProperties": {"type": "string"}},
                "allow_illegal_build": {"type": "boolean"},
            },
        },
    },
)

TOOL_TO_OPERATION: dict[str, str] = {
    "lol_lookup": "lookup",
    "lol_stats": "stats",
    "lol_ability": "ability",
    "lol_rotation": "rotation",
    "lol_survive": "survive",
    "lol_duel": "duel",
    "lol_optimize": "optimize",
    "lol_doctor": "doctor",
}

PROMPTS: tuple[dict[str, Any], ...] = (
    {
        "name": "translate_scenario",
        "description": (
            "Translate a natural-language League question into a structured "
            "lol-knowledge-contract/1 call (IA-02)."
        ),
        "arguments": [
            {
                "name": "question",
                "description": "The user's natural-language League of Legends question.",
                "required": True,
            }
        ],
    },
    {
        "name": "explain_result",
        "description": (
            "Explain a lol-knowledge-contract/1 JSON output citing labels, assumptions "
            "and not_modelled honestly (IA-03)."
        ),
        "arguments": [
            {
                "name": "envelope_json",
                "description": "The JSON envelope returned by a lol_* tool.",
                "required": True,
            }
        ],
    },
)

RESOURCES: tuple[dict[str, str], ...] = (
    {
        "uri": "lol-knowledge://index",
        "name": "LoL-Knowledge Index",
        "description": "Knowledge base routing index (lol-knowledge/INDEX.md).",
        "mimeType": "text/markdown",
        "rel_path": "lol-knowledge/INDEX.md",
    },
    {
        "uri": "lol-knowledge://ai-layer",
        "name": "AI Contract and MCP Guide",
        "description": (
            "Specification of lol-knowledge-contract/1, IA-02/IA-03 rules and MCP server setup."
        ),
        "mimeType": "text/markdown",
        "rel_path": "lol-knowledge/ai-layer.md",
    },
)


def _rpc_result(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _rpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


class MCPServer:
    """Stateless local MCP JSON-RPC 2.0 handler backed by ``execute_request``."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.cache = DEFAULT_CACHE

    def handle_message(self, message: Mapping[str, Any]) -> dict[str, Any] | None:
        if not isinstance(message, Mapping) or message.get("jsonrpc") != "2.0":
            return _rpc_error(
                message.get("id") if isinstance(message, Mapping) else None,
                -32600,
                "Invalid Request",
            )
        method = message.get("method")
        msg_id = message.get("id")
        is_notification = "id" not in message

        if not isinstance(method, str):
            return None if is_notification else _rpc_error(msg_id, -32600, "Missing method")

        if is_notification:
            # Notifications (e.g. notifications/initialized, notifications/cancelled) get no reply.
            return None

        params = message.get("params") or {}
        if not isinstance(params, Mapping):
            return _rpc_error(msg_id, -32602, "params must be an object")

        if method == "initialize":
            return _rpc_result(
                msg_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "prompts": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": SERVER_NAME, "version": __version__},
                    "instructions": SERVER_INSTRUCTIONS,
                },
            )
        if method == "ping":
            return _rpc_result(msg_id, {})
        if method == "tools/list":
            return _rpc_result(msg_id, {"tools": list(TOOLS)})
        if method == "tools/call":
            return self._handle_tool_call(msg_id, params)
        if method == "prompts/list":
            return _rpc_result(msg_id, {"prompts": list(PROMPTS)})
        if method == "prompts/get":
            return self._handle_prompt_get(msg_id, params)
        if method == "resources/list":
            return _rpc_result(
                msg_id,
                {"resources": [{k: v for k, v in r.items() if k != "rel_path"} for r in RESOURCES]},
            )
        if method == "resources/read":
            return self._handle_resource_read(msg_id, params)
        return _rpc_error(msg_id, -32601, f"Method not found: {method}")

    def _handle_tool_call(self, msg_id: Any, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str) or name not in TOOL_TO_OPERATION:
            return _rpc_error(msg_id, -32602, f"Unknown tool: {name!r}")
        if not isinstance(arguments, Mapping):
            return _rpc_error(msg_id, -32602, "Tool arguments must be an object")
        envelope = execute_request(
            {
                "schema": CONTRACT_SCHEMA,
                "operation": TOOL_TO_OPERATION[name],
                "params": dict(arguments),
            },
            self.root,
        )
        return _rpc_result(
            msg_id,
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(envelope, indent=2, ensure_ascii=False),
                    }
                ],
                "structuredContent": envelope,
                "isError": not envelope["ok"],
            },
        )

    def _handle_prompt_get(self, msg_id: Any, params: Mapping[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "translate_scenario":
            question = str(args.get("question", ""))
            text = (
                "Traduce la siguiente petición de League of Legends a una llamada de herramienta "
                "lol_* usando el contrato lol-knowledge-contract/1 (IA-02):\n"
                "- Nunca calcules cifras mentalmente ni inventes IDs de objetos/runas/casos.\n"
                "- Llama primero a lol_lookup si necesitas confirmar IDs o casos de habilidad.\n"
                "- Si faltan datos obligatorios (nivel, resistencias/vida del objetivo, rangos "
                "aprendidos, rotación o presupuesto), pregunta al usuario o decláralos como "
                "supuestos explícitos antes de llamar a la herramienta.\n"
                "- Si piden varias métricas a la vez (por ejemplo «mejor build sin renunciar "
                "al daño»), usa lol_optimize con secondary_objective o pareto_with_identity=true "
                "y explica ambas dimensiones del resultado.\n"
                "- Si el usuario ya tiene una build o quiere saber qué falla en ella, usa "
                "lol_doctor en vez de buscar una nueva: informa el overkill/déficit exacto, la "
                "recomendación de penetración, el cuello de botella de maná/supervivencia y los "
                "cambios de 1 objeto, separando los verificados de los pendientes.\n"
                "- Si el objetivo es un requisito y no un máximo (matar en una ventana, "
                "sobrevivir a un combo, aguantar en primera línea), usa threshold dentro de "
                "lol_optimize y reporta threshold_met con el déficit exacto; si piden curva de "
                "poder, autonomía de maná, escenarios ahead/even/behind o fiabilidad de "
                "skillshots, usa optimize_curve, min_cycles, scenario y miss_slots/"
                "skillshot_reliability y reporta cada sección por separado.\n"
                "- Si el usuario menciona dragones, almas, Anciano, Barón o mejoras azul/roja, "
                "declara `buffs` en la herramienta correspondiente y reporta applied=false y "
                "Pendiente de verificación en vez de inventar el amplificador.\n\n"
                f"Petición del usuario: {question}"
            )
            return _rpc_result(
                msg_id,
                {
                    "description": (
                        "Translate natural language to lol-knowledge-contract/1 (IA-02)."
                    ),
                    "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
                },
            )
        if name == "explain_result":
            envelope_json = str(args.get("envelope_json", ""))
            text = (
                "Explica al usuario en español el siguiente resultado del contrato "
                "lol-knowledge-contract/1 (IA-03):\n"
                "- Cita exactamente `patch`, `result_label` (`Calculado`) y `weakest_input_label` "
                "(`Oficial`, `Derivado` o `Pendiente de verificación`).\n"
                "- Lista todos los `assumptions` y `not_modelled` sin suavizar incertidumbres.\n"
                "- Si el resultado es de `optimize`, presenta `verified_builds` separado de "
                "`pending_builds`.\n"
                "- No inventes ni recalcules cifras fuera del JSON.\n\n"
                f"Resultado JSON:\n{envelope_json}"
            )
            return _rpc_result(
                msg_id,
                {
                    "description": "Explain lol-knowledge-contract/1 output honestly (IA-03).",
                    "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
                },
            )
        return _rpc_error(msg_id, -32602, f"Unknown prompt: {name!r}")

    def _handle_resource_read(self, msg_id: Any, params: Mapping[str, Any]) -> dict[str, Any]:
        uri = params.get("uri")
        for resource in RESOURCES:
            if resource["uri"] == uri:
                path = self.root / resource["rel_path"]
                text = self.cache.resource_text(path)
                if text is None:
                    return _rpc_error(
                        msg_id, -32002, f"Resource file missing: {resource['rel_path']}"
                    )
                return _rpc_result(
                    msg_id,
                    {
                        "contents": [
                            {
                                "uri": uri,
                                "mimeType": resource["mimeType"],
                                "text": text,
                            }
                        ]
                    },
                )
        return _rpc_error(msg_id, -32002, f"Unknown resource URI: {uri!r}")

    def serve_stdio(
        self,
        in_stream: TextIO | None = None,
        out_stream: TextIO | None = None,
    ) -> int:
        """Read newline-delimited JSON-RPC 2.0 messages from stdin and write replies to stdout."""
        reader = in_stream if in_stream is not None else sys.stdin
        writer = out_stream if out_stream is not None else sys.stdout
        for raw_line in reader:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                response: dict[str, Any] | None = _rpc_error(None, -32700, f"Parse error: {exc}")
            else:
                response = self.handle_message(message)
            if response is not None:
                writer.write(json.dumps(response, ensure_ascii=False) + "\n")
                writer.flush()
        return 0
