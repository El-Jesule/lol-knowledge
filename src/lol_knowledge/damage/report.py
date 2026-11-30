"""Text and JSON reports for damage results."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from .mitigation import DamageResult

LABEL = "Calculado"
RULES_PATH = "lol-knowledge/mechanics/damage-mitigation.md"
ASSUMPTIONS = (
    "Internal damage is an exact Fraction; --display-rounding game only rounds the text to "
    "the nearest integer (half up), as measured on 2026-11-29 "
    "(tests/fixtures/in_game_measurements.json).",
    "Only resistance mitigation is modelled: damage amplification, damage reduction "
    "effects and shields are out of scope.",
    "Percent penetration acts on total resistance; bonus-only penetration is not modelled.",
)
DISPLAY_DECIMALS = 6
DISPLAY_ROUNDINGS = ("exact", "game")

_display_rounding: str = "exact"


def set_display_rounding(mode: str) -> None:
    global _display_rounding
    if mode not in DISPLAY_ROUNDINGS:
        raise ValueError(f"display rounding must be one of {DISPLAY_ROUNDINGS}, got {mode!r}")
    _display_rounding = mode


def _resolve_display_rounding(mode: str | None) -> str:
    resolved = _display_rounding if mode is None else mode
    if resolved not in DISPLAY_ROUNDINGS:
        raise ValueError(f"display rounding must be one of {DISPLAY_ROUNDINGS}, got {resolved!r}")
    return resolved


def format_number(value: Fraction, display_rounding: str | None = None) -> str:
    """Render a fraction for people.

    ``exact`` (default) keeps the six-decimal trimmed rendering; ``game`` applies
    the client's visual rounding to the nearest integer without touching the
    internal Fraction or the JSON exact values.
    """
    mode = _resolve_display_rounding(display_rounding)
    if mode == "game":
        quantized = (Decimal(value.numerator) / Decimal(value.denominator)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        return str(int(quantized))
    if value.denominator == 1:
        return str(value.numerator)
    text = f"{float(value):.{DISPLAY_DECIMALS}f}".rstrip("0").rstrip(".")
    if text in ("0", "-0"):
        return repr(float(value))
    return text


def format_percent(value: Fraction, display_rounding: str | None = None) -> str:
    """Render a fraction (0.25) as a percentage for people (25%)."""
    return f"{format_number(value * 100, display_rounding=display_rounding)}%"


def _floats(values: tuple[Fraction, ...]) -> list[float]:
    return [float(value) for value in values]


def to_dict(result: DamageResult) -> dict[str, Any]:
    """Return a JSON-ready report with float values and exact final fractions."""
    trace = result.resistance
    modifiers = result.modifiers
    return {
        "label": LABEL,
        "rules": RULES_PATH,
        "assumptions": list(ASSUMPTIONS),
        "input": {
            "damage_type": result.damage_type.value,
            "raw_damage": float(result.raw_damage),
            "resistance": None if trace is None else float(trace.initial),
            "flat_reduction": _floats(modifiers.flat_reduction),
            "percent_reduction": _floats(modifiers.percent_reduction),
            "percent_penetration": _floats(modifiers.percent_penetration),
            "flat_penetration": _floats(modifiers.flat_penetration),
        },
        "resistance": None
        if trace is None
        else {
            "initial": float(trace.initial),
            "after_flat_reduction": float(trace.after_flat_reduction),
            "after_percent_reduction": float(trace.after_percent_reduction),
            "after_percent_penetration": float(trace.after_percent_penetration),
            "effective": float(trace.effective),
        },
        "multiplier": float(result.multiplier),
        "post_mitigation_damage": float(result.damage),
        "exact": {
            "multiplier": str(result.multiplier),
            "post_mitigation_damage": str(result.damage),
        },
    }


def format_text(result: DamageResult, display_rounding: str | None = None) -> str:
    """Return the human-readable report."""
    mode = _resolve_display_rounding(display_rounding)
    set_display_rounding(mode)
    lines = [
        f"damage type: {result.damage_type.value}",
        f"raw damage: {format_number(result.raw_damage, display_rounding=mode)}",
    ]
    trace = result.resistance
    if trace is None:
        lines.append("resistance: not applicable")
    else:
        lines += [
            f"resistance: {format_number(trace.initial, mode)}",
            f"  after flat reduction: {format_number(trace.after_flat_reduction, mode)}",
            f"  after percent reduction: {format_number(trace.after_percent_reduction, mode)}",
            f"  after percent penetration: {format_number(trace.after_percent_penetration, mode)}",
            f"  after flat penetration: {format_number(trace.effective, mode)}",
        ]
    lines += [
        f"multiplier: {format_number(result.multiplier, display_rounding=mode)}",
        f"post-mitigation damage: {format_number(result.damage, display_rounding=mode)}",
        f"label: {LABEL}",
        f"rules: {RULES_PATH}",
    ]
    return "\n".join(lines)
