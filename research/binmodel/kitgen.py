"""Compile a champion kit (``lol-champion-kit/1``) from a bin extraction and a curated spec.

The spec says *what* the kit contains (which cases each ability has and which
calculation feeds each damage part). The compiler fills in *the numbers* from
the bin extraction (``python -m binmodel --json``) and takes each part's damage
type from the client tooltip markup (``<physicalDamage>``, ``<magicDamage>``,
``<trueDamage>``). A declared damage type that disagrees with the tooltip, a
calculation node it cannot translate or a missing data value stops the
compilation: nothing is guessed.

Usage::

    python -m binmodel.kitgen --extract zaahen-extract.json \\
        --tooltips research/fixtures/zaahen_tooltips_es_es.json \\
        --spec research/kits/Zaahen.spec.json \\
        --output lol-knowledge/champions/Zaahen/kit.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

KIT_SCHEMA = "lol-champion-kit/1"
DAMAGE_TAGS = {"physicalDamage": "physical", "magicDamage": "magic", "trueDamage": "true"}
TAG_PATTERN = re.compile(r"<(physicalDamage|magicDamage|trueDamage)>(.*?)</\1>", re.DOTALL)
STAT_SCOPES = {
    "attack_damage": {"base", "bonus", "total"},
    "ability_power": {"total"},
    "health": {"base", "bonus", "total", "current", "max"},
    "mana": {"base", "bonus", "total"},
    "armor": {"base", "bonus", "total"},
    "magic_resist": {"base", "bonus", "total"},
    "move_speed": {"base", "bonus", "total"},
    "attack_speed": {"bonus", "total"},
    "critical_strike_chance": {"total"},
    "critical_strike_damage": {"bonus", "total"},
    "life_steal": {"total"},
    "lethality": {"total"},
}
BUFF_COUNTER_INPUT_NAMES: dict[str, str] = {
    "NasusQStacks": "siphoning_strike_stacks",
    "Feast": "feast_stacks",
    "AurelionSolPassive": "stardust_stacks",
    "KindredMarkOfTheKindredStackCounter": "kindred_marks",
    "SmolderQPassive": "dragon_practice_stacks",
    "ThreshPassiveSoulsGain": "souls",
    "SennaPassiveStacks": "mist_stacks",
    "ShyvanaPassive": "passive_stacks",
    "DravenPassiveStacks": "adoration_stacks",
    "BelvethPassiveStacks": "lavender_stacks",
    "GarenWPassive": "courage_stacks",
    "SwainSoulCounter": "soul_fragments",
    "SonaPassiveAccelerandoCount": "accelerando_stacks",
    "KSanteRConversionArmor": "ksante_r_bonus_armor",
    "KSanteRConversionMagicResist": "ksante_r_bonus_mr",
}
INCLUDE_PATTERN = re.compile(r"\{\{([A-Za-z0-9_]+)\}\}")


def _resolve_tooltip(tooltips: Mapping[str, str], key: str | None) -> str:
    """Return a tooltip string with ``{{other_key}}`` includes expanded."""
    if not key:
        return ""
    text = tooltips.get(key, "")
    for _ in range(2):
        if "{{" not in text:
            break
        text = INCLUDE_PATTERN.sub(
            lambda m: tooltips.get(m.group(1).lower(), m.group(0)),
            text,
        )
    return text


def _buff_input_name(buff_name: Any, slot: str) -> str:
    if not isinstance(buff_name, str) or not buff_name.strip():
        raise KitGenError(f"{slot}: buff_counter missing buff_name")
    if buff_name in BUFF_COUNTER_INPUT_NAMES:
        return BUFF_COUNTER_INPUT_NAMES[buff_name]
    if buff_name.startswith("{") and buff_name.endswith("}"):
        raise KitGenError(f"{slot}: unhashed buff counter {buff_name!r} is not translated")
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", buff_name)
    snake = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", snake).lower()
    return snake


class KitGenError(Exception):
    """The kit cannot be compiled without guessing."""


def tooltip_damage_types(tooltip: str, reference: str) -> set[str]:
    """Damage types of the tags that wrap ``@reference@`` (or ``@spell.X:reference*…@``)."""
    return {
        DAMAGE_TAGS[tag]
        for tag, inner in TAG_PATTERN.findall(tooltip)
        if re.search(
            rf"@(?:[A-Za-z0-9_.]+:)?{re.escape(reference)}(?:[*][^@]*)?@",
            inner,
            re.IGNORECASE,
        )
    }


def tooltip_damage_type(tooltip: str, reference: str, declared: str | None = None) -> str:
    """The damage type of ``@reference@``: the one tag that wraps it, or ``declared``.

    A value shown under two tags (Ahri's Q: magic on the way out, true on the
    way back) needs a declared type, and the tooltip must show it under that tag.
    """
    found = tooltip_damage_types(tooltip, reference)
    if declared is not None and len(found) > 1:
        if declared not in found:
            raise KitGenError(
                f"declared {declared!r}, tooltip wraps @{reference}@ in {sorted(found)}"
            )
        return declared
    if len(found) != 1:
        raise KitGenError(
            f"tooltip wraps @{reference}@ in {sorted(found) or 'no'} damage tags; need exactly one"
        )
    return found.pop()


class _Ability:
    def __init__(self, record: Mapping[str, Any]) -> None:
        self.record = record
        self.slot = str(record["slot"])
        raw_levels = record.get("level_count")
        self.max_rank: int | None = int(raw_levels) if raw_levels is not None else None
        self.calculations = {item["name"]: item["tree"] for item in record.get("calculations", [])}
        self.data_values = {
            item["name"]: item
            for item in record.get("data_values", [])
            if item.get("mode", "base") == "base"
        }
        self.effect_amounts = {
            item["name"]: item
            for item in record.get("data_values", [])
            if item.get("mode") == "effect_amount"
        }

    def effect_amount(self, index: Any) -> dict[str, Any]:
        if not isinstance(index, int) or isinstance(index, bool) or index < 1:
            raise KitGenError(f"{self.slot}: invalid effect_index {index!r}")
        if self.max_rank is None:
            raise KitGenError(f"{self.slot}: unknown level_count for effect amount {index}")
        name = f"Effect{index}Amount"
        entry = self.effect_amounts.get(name)
        ranks = entry.get("ranks") if entry else None
        if (
            not isinstance(ranks, Sequence)
            or len(ranks) != self.max_rank
            or not all(_is_num(value) for value in ranks)
        ):
            raise KitGenError(
                f"{self.slot}: effect amount {name!r} has no {self.max_rank} rank values"
            )
        values = [_clean(value) for value in ranks]
        if len(set(values)) == 1:
            return {"op": "constant", "value": values[0]}
        return {"op": "by_rank", "values": values}

    def data_value(self, name: str) -> dict[str, Any]:
        if self.max_rank is None:
            raise KitGenError(f"{self.slot}: unknown level_count for data value {name!r}")
        entry = self.data_values.get(name)
        ranks = entry.get("ranks") if entry else None
        if (
            not isinstance(ranks, Sequence)
            or len(ranks) != self.max_rank
            or not all(
                isinstance(value, (int, float)) and not isinstance(value, bool) for value in ranks
            )
        ):
            raise KitGenError(
                f"{self.slot}: data value {name!r} has no {self.max_rank} rank values"
            )
        values = [_clean(value) for value in ranks]
        if len(set(values)) == 1:
            return {"op": "constant", "value": values[0]}
        return {"op": "by_rank", "values": values}

    def calculation(self, name: str, stack: tuple[str, ...] = ()) -> dict[str, Any]:
        if name in stack:
            raise KitGenError(f"{self.slot}: calculation cycle {' -> '.join((*stack, name))}")
        tree = self.calculations.get(name)
        if tree is None:
            raise KitGenError(f"{self.slot}: no calculation named {name!r}")
        return self.node(tree, (*stack, name))

    def node(self, node: Mapping[str, Any], stack: tuple[str, ...]) -> dict[str, Any]:
        kind = node.get("kind")
        if kind == "game_calculation":
            parts = node.get("parts") or []
            if not parts:
                raise KitGenError(f"{self.slot}: game calculation without parts")
            operands = [self.node(part, stack) for part in parts]
            result = operands[0] if len(operands) == 1 else {"op": "add", "operands": operands}
            multiplier = node.get("multiplier")
            if multiplier is not None:
                return {"op": "mul", "operands": [result, self.node(multiplier, stack)]}
            return result
        if kind == "number":
            value = node.get("value")
            if not _is_num(value):
                raise KitGenError(f"{self.slot}: number node missing numeric value")
            return {"op": "constant", "value": _clean(value)}
        if kind == "data_value":
            return self.data_value(str(node["name"]))
        if kind == "effect_value":
            return self.effect_amount(node.get("effect_index"))
        if kind == "buff_counter":
            input_name = _buff_input_name(node.get("buff_name"), self.slot)
            factor_node = node.get("factor")
            if not isinstance(factor_node, Mapping):
                raise KitGenError(f"{self.slot}: buff_counter missing factor")
            factor = self.node(factor_node, stack)
            return {
                "op": "mul",
                "operands": [
                    {"op": "input", "name": input_name, "default": 0},
                    factor,
                ],
            }
        if kind == "sum":
            raw_ops = node.get("operands")
            if not isinstance(raw_ops, Sequence) or not raw_ops:
                raise KitGenError(f"{self.slot}: sum node without operands")
            operands = [self.node(part, stack) for part in raw_ops]
            return operands[0] if len(operands) == 1 else {"op": "add", "operands": operands}
        if kind == "product":
            raw_ops = node.get("operands")
            if not isinstance(raw_ops, Sequence) or not raw_ops:
                raise KitGenError(f"{self.slot}: product node without operands")
            operands = [self.node(part, stack) for part in raw_ops]
            return operands[0] if len(operands) == 1 else {"op": "mul", "operands": operands}
        if kind == "by_char_level_interpolation":
            start, end = node.get("start_value"), node.get("end_value")
            if not _is_num(start) or not _is_num(end):
                raise KitGenError(f"{self.slot}: level interpolation missing start/end values")
            if node.get("scale_by_stat_progression_multiplier"):
                return _stat_progression_formula(float(start), float(end))
            return {"op": "linear_by_level", "min": _clean(start), "max": _clean(end)}
        if kind == "by_char_level_named_data_values_interpolation":
            start = self.constant_data_value(str(node.get("start_data_value")))
            end = self.constant_data_value(str(node.get("end_data_value")))
            if node.get("scale_by_stat_progression_multiplier"):
                return _stat_progression_formula(float(start), float(end))
            return {"op": "linear_by_level", "min": start, "max": end}
        if kind == "by_char_level_formula":
            raw_vals = node.get("values")
            if not isinstance(raw_vals, Sequence) or isinstance(raw_vals, (str, bytes)):
                raise KitGenError(f"{self.slot}: by_char_level_formula missing values")
            if len(raw_vals) >= 19:
                selected = raw_vals[1:19]
            elif len(raw_vals) == 18:
                selected = raw_vals
            else:
                raise KitGenError(
                    f"{self.slot}: by_char_level_formula needs 18 values, got {len(raw_vals)}"
                )
            if not all(_is_num(v) for v in selected):
                raise KitGenError(f"{self.slot}: by_char_level_formula has non-numeric values")
            return {"op": "by_level", "values": [_clean(v) for v in selected]}
        if kind == "by_char_level_breakpoints":
            return _breakpoints_formula(node, self.slot)
        if kind == "by_char_level_named_breakpoints":
            return self._named_breakpoints_formula(node)
        if kind == "stat_scaled":
            stat = node.get("stat") or {}
            name, scope = stat.get("stat"), stat.get("formula")
            if not (
                stat.get("resolved")
                and stat.get("stat_confidence") == "corroborated"
                and stat.get("formula_confidence") == "corroborated"
            ):
                raise KitGenError(f"{self.slot}: stat {name}/{scope} is not corroborated")
            # Base AP, lethality and life steal are identically 0 in League of Legends,
            # so their bonus scope equals total.
            if name in {"ability_power", "lethality", "life_steal"} and scope == "bonus":
                scope = "total"
            if scope not in STAT_SCOPES.get(name, set()):
                raise KitGenError(f"{self.slot}: stat {name}/{scope} has no kit equivalent")
            factor = self.node(node["factor"], stack)
            if name == "attack_speed" and scope == "bonus":
                stat_expr: dict[str, Any] = {
                    "op": "stat",
                    "stat": "attack_speed_bonus",
                    "scope": "total",
                }
            elif name == "critical_strike_chance":
                stat_expr = {"op": "stat", "stat": "crit_chance", "scope": "total"}
            elif name == "critical_strike_damage" and scope == "bonus":
                stat_expr = {"op": "stat", "stat": "crit_damage_bonus", "scope": "total"}
            elif name == "critical_strike_damage" and scope == "total":
                stat_expr = {
                    "op": "add",
                    "operands": [
                        {"op": "constant", "value": 2},
                        {"op": "stat", "stat": "crit_damage_bonus", "scope": "total"},
                    ],
                }
            else:
                stat_expr = {"op": "stat", "stat": name, "scope": scope}
            return {"op": "mul", "operands": [factor, stat_expr]}
        if kind == "modified":
            base = self.calculation(str(node["base_calculation"]), stack)
            return {"op": "mul", "operands": [base, self.node(node["multiplier"], stack)]}
        if kind == "calculation_reference":
            return self.calculation(str(node["key"]), stack)
        raise KitGenError(f"{self.slot}: calculation node {kind!r} is not translated")

    def constant_data_value(self, name: str) -> float | int:
        resolved = self.data_value(name)
        if resolved.get("op") != "constant":
            raise KitGenError(f"{self.slot}: data value {name!r} changes with the rank")
        return resolved["value"]

    def _named_breakpoints_formula(self, node: Mapping[str, Any]) -> dict[str, Any]:
        level1_dv = node.get("level1_data_value")
        if not isinstance(level1_dv, str) or not level1_dv:
            raise KitGenError(f"{self.slot}: named breakpoints node missing level1_data_value")
        level1 = float(self.constant_data_value(level1_dv))
        per_dv = node.get("bonus_per_level_data_value")
        rate = 0.0
        if isinstance(per_dv, str) and per_dv:
            entry = self.data_values.get(per_dv)
            if not (entry and not entry.get("ranks") and not entry.get("raw_values")):
                rate = float(self.constant_data_value(per_dv))
        raw_bps = node.get("breakpoints")
        if raw_bps is not None and not isinstance(raw_bps, Sequence):
            raise KitGenError(f"{self.slot}: named breakpoints must be a list")
        by_level: dict[int, list[Mapping[str, Any]]] = {}
        for bp in raw_bps or ():
            if not isinstance(bp, Mapping) or not isinstance(bp.get("level"), int):
                raise KitGenError(f"{self.slot}: malformed named breakpoint entry")
            by_level.setdefault(int(bp["level"]), []).append(bp)
        current = level1
        values: list[float | int] = []
        for level in range(1, 19):
            if level > 1:
                current += rate
            for bp in by_level.get(level, ()):
                add_dv = bp.get("additional_bonus_data_value")
                if isinstance(add_dv, str) and add_dv:
                    entry = self.data_values.get(add_dv)
                    if not (
                        entry and entry.get("ranks") is None and entry.get("raw_values") is None
                    ):
                        current += float(self.constant_data_value(add_dv))
                rate_dv = bp.get("bonus_per_level_at_and_after_data_value")
                if isinstance(rate_dv, str) and rate_dv:
                    entry = self.data_values.get(rate_dv)
                    if not (entry and not entry.get("ranks") and not entry.get("raw_values")):
                        rate = float(self.constant_data_value(rate_dv))
            values.append(_clean(current))
        return {"op": "by_level", "values": values}

    def custom(self, formula: Any) -> Any:
        """Resolve ``data_value`` and ``calculation`` placeholders in a curated formula."""
        if isinstance(formula, Mapping):
            op = formula.get("op")
            if op == "data_value":
                return self.data_value(str(formula["name"]))
            if op == "effect_amount":
                return self.effect_amount(formula.get("index"))
            if op == "calculation":
                return self.calculation(str(formula["name"]))
            return {key: self.custom(value) for key, value in formula.items()}
        if isinstance(formula, list):
            return [self.custom(item) for item in formula]
        return formula


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _clean(value: float) -> float | int:
    """Shortest decimal for float32 noise such as 0.20000000298023224."""
    for digits in range(0, 8):
        rounded = round(float(value), digits)
        if abs(rounded - value) <= 1e-6 * max(1.0, abs(value)):
            return int(rounded) if rounded == int(rounded) else rounded
    return float(value)


def _stat_progression_formula(start: float, end: float) -> dict[str, Any]:
    """Expand Riot's stat-progression multiplier curve to an 18-level ``by_level`` table."""
    values = [
        _clean(start + (end - start) * (lvl - 1) / 17.0 * (0.7025 + 0.0175 * (lvl - 1)))
        for lvl in range(1, 19)
    ]
    return {"op": "by_level", "values": values}


def _breakpoints_formula(node: Mapping[str, Any], slot: str) -> dict[str, Any]:
    """Expand ``ByCharLevelBreakpointsCalculationPart`` into an 18-level ``by_level`` table."""
    level1 = node.get("level1_value")
    initial_per = node.get("initial_bonus_per_level")
    raw_bps = node.get("breakpoints")
    if raw_bps is not None and not isinstance(raw_bps, Sequence):
        raise KitGenError(f"{slot}: breakpoints must be a list")
    if level1 is None and node.get("default_policy") == "lol-bin-omitted-float-defaults/v1":
        has_growth = _is_num(initial_per) or any(
            isinstance(bp, Mapping)
            and (
                _is_num(bp.get("additional_bonus_at_this_level"))
                or _is_num(bp.get("bonus_per_level_at_and_after"))
            )
            for bp in (raw_bps or ())
        )
        if has_growth:
            level1 = 0.0
    if not _is_num(level1):
        raise KitGenError(f"{slot}: breakpoints node missing level1_value")
    rate = float(initial_per) if _is_num(initial_per) else 0.0
    by_level: dict[int, list[Mapping[str, Any]]] = {}
    for bp in raw_bps or ():
        if not isinstance(bp, Mapping) or not isinstance(bp.get("level"), int):
            raise KitGenError(f"{slot}: malformed breakpoint entry")
        by_level.setdefault(int(bp["level"]), []).append(bp)
    current = float(level1)
    values: list[float | int] = []
    for level in range(1, 19):
        if level > 1:
            current += rate
        for bp in by_level.get(level, ()):
            add_here = bp.get("additional_bonus_at_this_level")
            if _is_num(add_here):
                current += float(add_here)
            new_rate = bp.get("bonus_per_level_at_and_after")
            if _is_num(new_rate):
                rate = float(new_rate)
        values.append(_clean(current))
    return {"op": "by_level", "values": values}


def _scale_formula(formula: dict[str, Any], scale: float | int) -> dict[str, Any]:
    if formula.get("op") == "linear_by_level":
        return {
            "op": "linear_by_level",
            "min": _clean(formula["min"] * scale),
            "max": _clean(formula["max"] * scale),
        }
    if formula.get("op") == "by_rank":
        return {
            "op": "by_rank",
            "values": [_clean(value * scale) for value in formula["values"]],
        }
    if formula.get("op") == "constant":
        return {"op": "constant", "value": _clean(formula["value"] * scale)}
    return {"op": "mul", "operands": [formula, {"op": "constant", "value": _clean(scale)}]}


def _compile_formula_ref(
    ability: _Ability | None,
    entry: Mapping[str, Any],
    content_version: Any,
    context: str,
) -> tuple[dict[str, Any], str]:
    if "calculation" in entry:
        if ability is None:
            raise KitGenError(f"{context}: no bin data for this ability")
        ref = str(entry["calculation"])
        formula = ability.calculation(ref)
        source = f"{ability.record['path']}.mSpellCalculations.{ref} ({content_version})"
    elif "data_value" in entry:
        if ability is None:
            raise KitGenError(f"{context}: no bin data for this ability")
        ref = str(entry["data_value"])
        formula = ability.data_value(ref)
        source = f"{ability.record['path']}.DataValues.{ref} ({content_version})"
    elif "effect_index" in entry:
        if ability is None:
            raise KitGenError(f"{context}: no bin data for this ability")
        idx = entry["effect_index"]
        formula = ability.effect_amount(idx)
        source = f"{ability.record['path']}.mEffectAmount.Effect{idx}Amount ({content_version})"
    elif "formula" in entry:
        formula = ability.custom(entry["formula"]) if ability is not None else entry["formula"]
        note = entry.get("source_note") or entry.get("source") or "curated formula"
        prefix = f"{ability.record['path']} · " if ability is not None else ""
        source = f"{prefix}{note} ({content_version})"
    else:
        raise KitGenError(f"{context}: needs 'calculation', 'data_value' or 'formula'")
    if "scale" in entry:
        scale = entry["scale"]
        if not _is_num(scale):
            raise KitGenError(f"{context}: scale must be numeric")
        formula = _scale_formula(formula, scale)
    if entry.get("source_note") and "formula" not in entry:
        source = f"{source}; {entry['source_note']}"
    return formula, source


def _compile_cost(
    ability: _Ability | None,
    cost_spec: Mapping[str, Any],
    content_version: Any,
    context: str,
) -> dict[str, Any]:
    formula, source = _compile_formula_ref(ability, cost_spec, content_version, f"{context}.cost")
    return {
        "resource": str(cost_spec["resource"]),
        "formula": formula,
        "label": str(cost_spec.get("label", "Derivado")),
        "source": source,
    }


def _compile_passive_effect(
    ability: _Ability | None,
    effect_spec: Mapping[str, Any],
    content_version: Any,
    context: str,
) -> dict[str, Any]:
    effect_ctx = f"{context}.passive_effects[{effect_spec.get('id')}]"
    formula, source = _compile_formula_ref(ability, effect_spec, content_version, effect_ctx)
    compiled: dict[str, Any] = {
        "id": str(effect_spec["id"]),
        "name": str(effect_spec["name"]),
        "kind": str(effect_spec["kind"]),
        "formula": formula,
        "label": str(effect_spec.get("label", "Derivado")),
        "source": source,
    }
    for key in (
        "stat",
        "mode",
        "trigger",
        "damage_type",
        "input_name",
        "input_default",
        "condition",
        "shield_type",
        "resource",
        "target_kind",
        "only_at_max",
        "stack_source_id",
        "consume_all_stacks",
    ):
        if key in effect_spec:
            compiled[key] = effect_spec[key]
    for key in (
        "max_stacks",
        "charges_per_cast",
        "max_stacks_multiplier",
        "duration_seconds",
        "cooldown_seconds",
        "every",
        "stacks_required",
        "threshold_hp_percent",
        "damage_reduction_cap",
    ):
        if key in effect_spec:
            compiled[key] = _setting(ability, effect_spec[key], f"{effect_ctx}.{key}")
    if "cooldown_calculation" in effect_spec:
        if ability is None:
            raise KitGenError(f"{effect_ctx}: no bin data for cooldown_calculation")
        compiled["cooldown_formula"] = ability.calculation(str(effect_spec["cooldown_calculation"]))
    elif "cooldown_formula" in effect_spec:
        cd_raw = effect_spec["cooldown_formula"]
        compiled["cooldown_formula"] = ability.custom(cd_raw) if ability is not None else cd_raw
    return compiled


def _compile_active_effect(
    ability: _Ability | None,
    effect_spec: Mapping[str, Any],
    content_version: Any,
    context: str,
) -> dict[str, Any]:
    effect_ctx = f"{context}.active_effects[{effect_spec.get('id')}]"
    kind = str(effect_spec["kind"])
    if (
        "calculation" not in effect_spec
        and "data_value" not in effect_spec
        and "formula" not in effect_spec
        and kind
        in {
            "dodge_attacks",
            "spell_shield",
            "block_first_hit",
            "invulnerable",
            "cleanse",
            "cc_immune",
        }
    ):
        formula: Any = {"op": "constant", "value": 1}
        note = effect_spec.get("source_note") or effect_spec.get("source") or kind
        prefix = f"{ability.record['path']} · " if ability is not None else ""
        source = f"{prefix}{note} ({content_version})"
    else:
        formula, source = _compile_formula_ref(ability, effect_spec, content_version, effect_ctx)
    compiled: dict[str, Any] = {
        "id": str(effect_spec["id"]),
        "name": str(effect_spec["name"]),
        "kind": kind,
        "formula": formula,
        "label": str(effect_spec.get("label", "Derivado")),
        "source": source,
    }
    for key in (
        "stat",
        "mode",
        "shield_type",
        "damage_type",
        "case_ids",
        "over_duration",
        "uses_hsp",
        "part_index",
        "input_name",
        "condition",
        "target_kind",
    ):
        if key in effect_spec:
            compiled[key] = effect_spec[key]
    if "damage_reduction_cap" in effect_spec:
        compiled["damage_reduction_cap"] = _setting(
            ability, effect_spec["damage_reduction_cap"], f"{effect_ctx}.damage_reduction_cap"
        )
    if "window_seconds" in effect_spec:
        compiled["window_seconds"] = _setting(
            ability, effect_spec["window_seconds"], f"{effect_ctx}.window_seconds"
        )
    if "channel_duration" in effect_spec:
        compiled["channel_duration"] = _setting(
            ability, effect_spec["channel_duration"], f"{effect_ctx}.channel_duration"
        )
    for bound_key in ("min_formula", "max_formula"):
        if bound_key in effect_spec:
            raw_b = effect_spec[bound_key]
            if isinstance(raw_b, Mapping) and ("calculation" in raw_b or "data_value" in raw_b):
                b_formula, _ = _compile_formula_ref(
                    ability, raw_b, content_version, f"{effect_ctx}.{bound_key}"
                )
                compiled[bound_key] = b_formula
            else:
                compiled[bound_key] = ability.custom(raw_b) if ability is not None else raw_b
    if "duration_seconds" in effect_spec:
        raw_dur = effect_spec["duration_seconds"]
        if isinstance(raw_dur, Mapping) and "data_value" in raw_dur:
            if ability is None:
                raise KitGenError(f"{effect_ctx}.duration_seconds: no bin data")
            dur_formula = ability.data_value(str(raw_dur["data_value"]))
            if dur_formula.get("op") == "constant":
                compiled["duration_seconds"] = dur_formula["value"]
            else:
                compiled["duration_formula"] = dur_formula
        else:
            compiled["duration_seconds"] = _setting(
                ability, raw_dur, f"{effect_ctx}.duration_seconds"
            )
    elif "duration_formula" in effect_spec:
        dur_raw = effect_spec["duration_formula"]
        compiled["duration_formula"] = ability.custom(dur_raw) if ability is not None else dur_raw
    return compiled


def _compile_cc_effect(
    ability: _Ability | None,
    effect_spec: Mapping[str, Any],
    content_version: Any,
    context: str,
) -> dict[str, Any]:
    effect_ctx = f"{context}.cc_effects[{effect_spec.get('id')}]"
    formula, source = _compile_formula_ref(ability, effect_spec, content_version, effect_ctx)
    compiled: dict[str, Any] = {
        "id": str(effect_spec["id"]),
        "name": str(effect_spec["name"]),
        "kind": str(effect_spec["kind"]),
        "duration_formula": formula,
        "label": str(effect_spec.get("label", "Derivado")),
        "source": source,
    }
    for key in (
        "case_ids",
        "tenacity_applies",
        "cleansable_by_cleanse",
        "cleansable_by_qss",
        "condition",
    ):
        if key in effect_spec:
            compiled[key] = effect_spec[key]
    return compiled


def compile_kit(
    extract: Mapping[str, Any], tooltips: Mapping[str, Any], spec: Mapping[str, Any]
) -> dict[str, Any]:
    raw_strings = tooltips.get("strings") if isinstance(tooltips, Mapping) else None
    if isinstance(raw_strings, Mapping):
        tooltips = raw_strings
    by_slot = {str(item["slot"]): _Ability(item) for item in extract["abilities"]}
    content_version = extract.get("content_version")
    abilities: dict[str, Any] = {}
    for slot, entry in spec["abilities"].items():
        context = f"{spec['champion']} {slot}"
        ability = by_slot.get(entry.get("ability") or slot)
        entry_aoe = entry.get("aoe")
        if entry_aoe is not None and not isinstance(entry_aoe, bool):
            raise KitGenError(f"{context}.aoe: must be true or false")
        entry_max = entry.get("max_targets")
        if (
            entry_max is not None
            and not isinstance(entry_max, Mapping)
            and (
                isinstance(entry_max, bool)
                or not isinstance(entry_max, (int, float))
                or int(entry_max) != entry_max
                or int(entry_max) < 1
            )
        ):
            raise KitGenError(f"{context}.max_targets: must be an integer >= 1")
        entry_sec = entry.get("secondary_damage_ratio")
        if (
            entry_sec is not None
            and not isinstance(entry_sec, Mapping)
            and (
                isinstance(entry_sec, bool)
                or not isinstance(entry_sec, (int, float))
                or not (0 < float(entry_sec) <= 1)
            )
        ):
            raise KitGenError(f"{context}.secondary_damage_ratio: must be a number in (0, 1]")
        tooltip_key = entry.get("tooltip")
        tooltip = _resolve_tooltip(tooltips, tooltip_key)
        cases = []
        for case in entry.get("cases", []):
            parts = []
            for part in case["parts"]:
                part_slot = (
                    part.get("ability") or case.get("ability") or entry.get("ability") or slot
                )
                part_ability = by_slot.get(part_slot)
                if part_ability is None:
                    raise KitGenError(f"{context}: no bin data for ability {part_slot!r}")
                part_tooltip_key = part.get("tooltip") or case.get("tooltip") or tooltip_key
                part_tooltip = (
                    _resolve_tooltip(tooltips, part_tooltip_key)
                    if part_tooltip_key != tooltip_key
                    else tooltip
                )
                if "calculation" in part:
                    reference = part["calculation"]
                    formula = part_ability.calculation(reference)
                    source = f"{part_ability.record['path']}.mSpellCalculations.{reference}"
                else:
                    reference = part["tooltip_reference"]
                    formula = part_ability.custom(part["formula"])
                    source = f"{part_ability.record['path']} · {part['source_note']}"
                if not part_tooltip:
                    raise KitGenError(f"{context}: tooltip {part_tooltip_key!r} not found")
                declared = part.get("damage_type")
                damage_type = tooltip_damage_type(part_tooltip, reference, declared)
                if declared is not None and declared != damage_type:
                    raise KitGenError(
                        f"{context}.{case['id']}: declared {declared!r}, "
                        f"tooltip says {damage_type!r}"
                    )
                compiled_part: dict[str, Any] = {
                    "damage_type": damage_type,
                    "formula": formula,
                    "label": "Derivado",
                    "source": f"{source} ({content_version})",
                    "damage_type_source": f"{part_tooltip_key} <{_tag(damage_type)}>",
                }
                if "can_crit" in part:
                    if not isinstance(part["can_crit"], bool):
                        raise KitGenError(f"{context}.{case['id']}: part.can_crit must be bool")
                    compiled_part["can_crit"] = part["can_crit"]
                parts.append(compiled_part)
            generated: dict[str, Any] = {"id": case["id"], "name": case["name"], "parts": parts}
            if case.get("recast"):
                generated["recast"] = True
            case_ctx = f"{context}.{case['id']}"
            aoe = case.get("aoe", entry.get("aoe"))
            if aoe is None:
                raise KitGenError(
                    f"{case_ctx}.aoe: missing; declare true or false from the official tooltip"
                )
            if not isinstance(aoe, bool):
                raise KitGenError(f"{case_ctx}.aoe: must be true or false")
            generated["aoe"] = aoe
            raw_pet = case.get("pet", entry.get("pet"))
            if raw_pet is not None:
                if not isinstance(raw_pet, Mapping):
                    raise KitGenError(f"{case_ctx}.pet: must be an object")
                generated["pet"] = dict(raw_pet)
            raw_max = case.get("max_targets", entry.get("max_targets"))
            if raw_max is not None:
                resolved_max = _setting(ability, raw_max, f"{case_ctx}.max_targets")
                if (
                    isinstance(resolved_max, bool)
                    or not isinstance(resolved_max, (int, float))
                    or int(resolved_max) != resolved_max
                    or int(resolved_max) < 1
                ):
                    raise KitGenError(f"{case_ctx}.max_targets: must be an integer >= 1")
                generated["max_targets"] = int(resolved_max)
            raw_sec = case.get("secondary_damage_ratio", entry.get("secondary_damage_ratio"))
            if raw_sec is not None:
                resolved_sec = _setting(ability, raw_sec, f"{case_ctx}.secondary_damage_ratio")
                if (
                    isinstance(resolved_sec, bool)
                    or not isinstance(resolved_sec, (int, float))
                    or not (0 < float(resolved_sec) <= 1)
                ):
                    raise KitGenError(
                        f"{case_ctx}.secondary_damage_ratio: must be a number in (0, 1]"
                    )
                generated["secondary_damage_ratio"] = round(float(resolved_sec), 6)
            for bool_key in (
                "applies_on_hit",
                "triggers_spellblade",
                "can_crit",
                "casts_at_attack_speed",
            ):
                val = case.get(bool_key, entry.get(bool_key))
                if val is not None:
                    if not isinstance(val, bool):
                        raise KitGenError(f"{case_ctx}.{bool_key}: must be true or false")
                    if val:
                        generated[bool_key] = True
            raw_oh_eff = case.get("on_hit_effectiveness", entry.get("on_hit_effectiveness"))
            if raw_oh_eff is not None:
                resolved_oh = _setting(ability, raw_oh_eff, f"{case_ctx}.on_hit_effectiveness")
                if (
                    isinstance(resolved_oh, bool)
                    or not isinstance(resolved_oh, (int, float))
                    or not (0 < float(resolved_oh) <= 1)
                ):
                    raise KitGenError(
                        f"{case_ctx}.on_hit_effectiveness: must be a number in (0, 1]"
                    )
                generated["on_hit_effectiveness"] = _clean(float(resolved_oh))
            raw_cbm = case.get("crit_bonus_multiplier", entry.get("crit_bonus_multiplier"))
            if raw_cbm is not None:
                resolved_cbm = _setting(ability, raw_cbm, f"{case_ctx}.crit_bonus_multiplier")
                if (
                    isinstance(resolved_cbm, bool)
                    or not isinstance(resolved_cbm, (int, float))
                    or float(resolved_cbm) <= 0
                ):
                    raise KitGenError(
                        f"{case_ctx}.crit_bonus_multiplier: must be a positive number"
                    )
                generated["crit_bonus_multiplier"] = _clean(float(resolved_cbm))
            raw_chan = case.get("channel_duration", entry.get("channel_duration"))
            if raw_chan is not None:
                resolved_chan = _setting(ability, raw_chan, f"{case_ctx}.channel_duration")
                if (
                    isinstance(resolved_chan, bool)
                    or not isinstance(resolved_chan, (int, float))
                    or float(resolved_chan) <= 0
                ):
                    raise KitGenError(f"{case_ctx}.channel_duration: must be a positive number")
                generated["channel_duration"] = _clean(float(resolved_chan))
            if "cost" in case:
                generated["cost"] = _compile_cost(ability, case["cost"], content_version, case_ctx)
            cases.append(generated)
        passive_stats = []
        for item in entry.get("passive_stats", []):
            if ability is None:
                raise KitGenError(f"{context}: no bin data for this ability")
            p_formula = ability.data_value(item["data_value"])
            if "scale" in item:
                if not _is_num(item["scale"]):
                    raise KitGenError(f"{context}.passive_stats: scale must be numeric")
                p_formula = _scale_formula(p_formula, item["scale"])
            passive_stats.append(
                {
                    "stat": item["stat"],
                    "formula": p_formula,
                    "label": "Derivado",
                    "source": f"{ability.record['path']}.DataValues.{item['data_value']} "
                    f"({content_version})",
                    "condition": item["condition"],
                }
            )
        if "max_rank" in entry:
            max_rank = int(entry["max_rank"])
        elif ability is not None and ability.max_rank is not None:
            max_rank = ability.max_rank
        else:
            raise KitGenError(f"{context}: unknown max_rank (declare max_rank in spec)")
        abilities[slot] = {
            "name": entry["name"],
            "max_rank": max_rank,
            "cases": cases,
            "passive_stats": passive_stats,
            "not_modelled": list(entry.get("not_modelled", [])),
        }
        if "cost" in entry:
            abilities[slot]["cost"] = _compile_cost(
                ability, entry["cost"], content_version, context
            )
        if entry.get("passive_effects"):
            abilities[slot]["passive_effects"] = [
                _compile_passive_effect(
                    by_slot.get(effect_spec["ability"]) if "ability" in effect_spec else ability,
                    effect_spec,
                    content_version,
                    context,
                )
                for effect_spec in entry["passive_effects"]
            ]
        if entry.get("active_effects"):
            abilities[slot]["active_effects"] = [
                _compile_active_effect(
                    by_slot.get(effect_spec["ability"]) if "ability" in effect_spec else ability,
                    effect_spec,
                    content_version,
                    context,
                )
                for effect_spec in entry["active_effects"]
            ]
        if entry.get("cc_effects"):
            abilities[slot]["cc_effects"] = [
                _compile_cc_effect(
                    by_slot.get(effect_spec["ability"]) if "ability" in effect_spec else ability,
                    effect_spec,
                    content_version,
                    context,
                )
                for effect_spec in entry["cc_effects"]
            ]
        for key in (
            "recast_window_seconds",
            "max_recasts",
            "max_recasts_input",
            "max_recasts_input_default",
            "max_recasts_per_input",
            "recast_interval_seconds",
        ):
            if key in entry:
                abilities[slot][key] = _setting(ability, entry[key], f"{context}.{key}")
    return {
        "schema": KIT_SCHEMA,
        "champion": spec["champion"],
        "label": "Derivado",
        "game_version": spec["game_version"],
        "content_version": content_version,
        "verified_against": spec.get("verified_against"),
        "source": (
            "Árboles de cálculo del bin del cliente (python -m binmodel) y marcado de los "
            "tooltips del cliente; estructura de casos curada en research/kits/"
        ),
        "abilities": abilities,
    }


def _setting(ability: _Ability | None, value: Any, context: str) -> Any:
    """A literal, or ``{"data_value": name}`` read from the bin (a constant over ranks)."""
    if not isinstance(value, Mapping):
        return value
    if ability is None:
        raise KitGenError(f"{context}: no bin data for this ability")
    resolved = ability.data_value(str(value["data_value"]))
    if resolved.get("op") != "constant":
        raise KitGenError(f"{context}: {value['data_value']} changes with the rank")
    return resolved["value"]


def _tag(damage_type: str) -> str:
    return {value: key for key, value in DAMAGE_TAGS.items()}[damage_type]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m binmodel.kitgen", description=__doc__)
    parser.add_argument("--extract", type=Path, required=True)
    parser.add_argument("--tooltips", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        extract = json.loads(args.extract.read_text(encoding="utf-8"))
        tooltips = json.loads(args.tooltips.read_text(encoding="utf-8"))
        tooltips = tooltips.get("strings", tooltips)
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        kit = compile_kit(extract, tooltips, spec)
    except (OSError, ValueError, KeyError, TypeError, KitGenError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(kit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"kit: {kit['champion']} ({len(kit['abilities'])} abilities) -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
