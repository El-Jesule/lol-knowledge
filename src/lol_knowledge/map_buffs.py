"""Neutral Rift buffs: elemental dragons, souls, Elder, Baron, blue/red buffs.

Values are traced where confirmed; unconfirmed patch 16.23 values are marked
``Pendiente de verificación`` instead of being invented (AGENTS.md §6). Because no
confirmed amplifier exists in the repository yet, a declared buff is validated and
reported (``applied: false``) but never silently applied to a calculation.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .errors import StatsError

LABEL_OFFICIAL = "Oficial"
LABEL_DERIVED = "Derivado"
LABEL_CALCULATED = "Calculado"
LABEL_PENDING = "Pendiente de verificación"

EFFECT_STATUS_NOT_APPLIED = "not_applied"
EFFECT_REASON = (
    "patch 16.23 amplifier is Pendiente de verificación; the buff is declared but not "
    "applied to the calculation"
)


@dataclass(frozen=True)
class BuffSpec:
    id: str
    name: str
    min_stacks: int
    max_stacks: int
    label: str = LABEL_PENDING
    notes: tuple[str, ...] = ()


BUFFS: dict[str, BuffSpec] = {
    "infernal": BuffSpec("infernal", "Dragon Infernal (acumulación)", 0, 4),
    "mountain": BuffSpec("mountain", "Dragón de la Montaña (acumulación)", 0, 4),
    "ocean": BuffSpec("ocean", "Dragón del Océano (acumulación)", 0, 4),
    "cloud": BuffSpec("cloud", "Dragón de las Nubes (acumulación)", 0, 4),
    "hextech": BuffSpec("hextech", "Dragón Hextech (acumulación)", 0, 4),
    "chemtech": BuffSpec("chemtech", "Dragón Quimtech (acumulación)", 0, 4),
    "infernal_soul": BuffSpec("infernal_soul", "Alma Infernal", 0, 1),
    "mountain_soul": BuffSpec("mountain_soul", "Alma de la Montaña", 0, 1),
    "ocean_soul": BuffSpec("ocean_soul", "Alma del Océano", 0, 1),
    "cloud_soul": BuffSpec("cloud_soul", "Alma de las Nubes", 0, 1),
    "hextech_soul": BuffSpec("hextech_soul", "Alma Hextech", 0, 1),
    "chemtech_soul": BuffSpec("chemtech_soul", "Alma Quimtech", 0, 1),
    "elder": BuffSpec("elder", "Aspecto del Dragón (Anciano)", 0, 1),
    "baron": BuffSpec("baron", "Mano del Barón (Barón Nashor)", 0, 1),
    "blue_buff": BuffSpec("blue_buff", "Emblema de Perspicacia (Mejora Azul)", 0, 1),
    "red_buff": BuffSpec("red_buff", "Emblema de Ceniza (Mejora Roja)", 0, 1),
}

BUFF_IDS = tuple(BUFFS.keys())
VALID_BUFF_IDS = frozenset(BUFFS)


@dataclass(frozen=True)
class ResolvedBuff:
    id: str
    stacks: int

    @property
    def spec(self) -> BuffSpec:
        return BUFFS[self.id]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.spec.name,
            "stacks": self.stacks,
            "label": self.spec.label,
            "effect_status": EFFECT_STATUS_NOT_APPLIED,
            "applied": False,
            "reason": EFFECT_REASON,
        }


def resolve_buff(token: str) -> ResolvedBuff:
    """Resolve a single ``<id>[=<stacks>]`` specification."""
    raw = token.strip()
    if not raw:
        raise StatsError("buff specification must not be empty")
    if "=" in raw:
        bid, stacks_raw = raw.split("=", 1)
    else:
        bid, stacks_raw = raw, None
    bid = bid.strip().lower()
    if bid not in BUFFS:
        raise StatsError(f"unknown buff {bid!r}; expected one of: {', '.join(BUFF_IDS)}")
    spec = BUFFS[bid]
    if stacks_raw is None:
        # Single-use buffs (souls, Elder, Baron, blue/red) default to their only stack;
        # elemental accumulations default to 0 so a declaration adds no unverified effect.
        stacks = 1 if spec.max_stacks == 1 else 0
    else:
        try:
            stacks = int(stacks_raw.strip())
        except ValueError as exc:
            raise StatsError(f"invalid stacks {stacks_raw!r} for buff {bid!r}") from exc
    if stacks < spec.min_stacks or stacks > spec.max_stacks:
        raise StatsError(
            f"buff {bid!r} stacks must be {spec.min_stacks}..{spec.max_stacks}, got {stacks}"
        )
    return ResolvedBuff(bid, stacks)


def parse_buff(token: str) -> ResolvedBuff:
    return resolve_buff(token)


def parse_buffs(tokens: Sequence[Any]) -> tuple[ResolvedBuff, ...]:
    out: list[ResolvedBuff] = []
    for t in tokens:
        if isinstance(t, ResolvedBuff):
            out.append(t)
        elif isinstance(t, tuple) and len(t) == 2:
            out.append(resolve_buff(f"{t[0]}={t[1]}"))
        elif isinstance(t, str):
            out.append(resolve_buff(t))
        else:
            raise StatsError(f"invalid buff specification {t!r}")
    return tuple(out)


def buffs_to_dict(buffs: Sequence[ResolvedBuff]) -> list[dict[str, Any]]:
    """Serialise declared buffs with their effect status for CLI, contract and MCP."""
    return [buff.to_dict() for buff in buffs]


def buff_notes(buffs: Sequence[ResolvedBuff]) -> tuple[str, ...]:
    """Human-readable declaration notes ready for ``not_modelled`` or stderr."""
    return tuple(f"buff {buff.id}={buff.stacks}: {EFFECT_REASON}" for buff in buffs)


# Aliases for compatibility
parse_buff_spec = parse_buffs
resolve_buffs = parse_buffs


# Compatibility exports for integration attempts
def map_buff_ids() -> tuple[str, ...]:
    return BUFF_IDS
