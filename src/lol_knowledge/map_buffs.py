"""Neutral Rift buffs: elemental dragons, souls, Elder, Baron, blue/red buffs.

Values are traced where confirmed; unconfirmed patch 16.23 values are marked
``Pendiente de verificación`` instead of being invented (AGENTS.md §6).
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


@dataclass(frozen=True)
class BuffSpec:
    id: str
    name: str
    min_stacks: int
    max_stacks: int
    label: str = LABEL_PENDING
    notes: tuple[str, ...] = ()


BUFFS: dict[str, BuffSpec] = {
    "infernal": BuffSpec("infernal", "Dragon Infernal (acumulacion)", 0, 4, LABEL_PENDING),
    "mountain": BuffSpec("mountain", "Dragon de la Montaña (acumulacion)", 0, 4, LABEL_PENDING),
    "ocean": BuffSpec("ocean", "Dragon del Oceano (acumulacion)", 0, 4, LABEL_PENDING),
    "cloud": BuffSpec("cloud", "Dragon de las Nubes (acumulacion)", 0, 4, LABEL_PENDING),
    "hextech": BuffSpec("hextech", "Dragon Hextech (acumulacion)", 0, 4, LABEL_PENDING),
    "chemtech": BuffSpec("chemtech", "Dragon Quimtech (acumulacion)", 0, 4, LABEL_PENDING),
    "infernal_soul": BuffSpec("infernal_soul", "Alma Infernal", 0, 1, LABEL_PENDING),
    "mountain_soul": BuffSpec("mountain_soul", "Alma de la Montaña", 0, 1, LABEL_PENDING),
    "ocean_soul": BuffSpec("ocean_soul", "Alma del Oceano", 0, 1, LABEL_PENDING),
    "cloud_soul": BuffSpec("cloud_soul", "Alma de las Nubes", 0, 1, LABEL_PENDING),
    "hextech_soul": BuffSpec("hextech_soul", "Alma Hextech", 0, 1, LABEL_PENDING),
    "chemtech_soul": BuffSpec("chemtech_soul", "Alma Quimtech", 0, 1, LABEL_PENDING),
    "elder": BuffSpec("elder", "Aspecto del Dragon (Anciano)", 0, 1, LABEL_PENDING),
    "baron": BuffSpec("baron", "Mano del Baron (Baron Nashor)", 0, 1, LABEL_PENDING),
    "blue_buff": BuffSpec("blue_buff", "Emblema de Perspicacia (Mejora Azul)", 0, 1, LABEL_PENDING),
    "red_buff": BuffSpec("red_buff", "Emblema de Ceniza (Mejora Roja)", 0, 1, LABEL_PENDING),
}

BUFF_IDS = tuple(BUFFS.keys())
VALID_BUFF_IDS = frozenset(BUFFS)


@dataclass(frozen=True)
class ResolvedBuff:
    id: str
    stacks: int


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
        stacks = 1 if spec.max_stacks == 1 else 0
        # elemental accumulations default 0 stacks unless specified
        if spec.max_stacks > 1 and stacks_raw is None:
            stacks = 0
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


# Aliases for compatibility
parse_buff_spec = parse_buffs
resolve_buffs = parse_buffs


# Compatibility exports for integration attempts
def map_buff_ids() -> tuple[str, ...]:
    return BUFF_IDS
