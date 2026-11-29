"""In-combat mana and resource autonomy of one rotation cycle (INT-03).

The optimizer of ``v1.4`` maximizes damage per rotation and ignores whether the
champion can pay for that rotation twice. This module answers the honest
question: starting from a known pool, how many times can the champion repeat the
same rotation before the pool cannot pay for the next cast?

* :func:`evaluate_resource_autonomy` sums the exact mana cost of every cast step
  of one rotation (the resolved official cost already carried by the rotation
  outcome, or the kit/Data Dragon cost when the step carries none), adds the
  passive regeneration accrued over the cycle duration read from the stat sheet,
  and reports the exact net mana per cycle, the exact number of cycles before the
  pool runs out and the exact combat time that number represents.
* A champion whose casting resource is energy, fury or no resource at all gets
  ``applicable=False``: the constraint does not exist for that champion and it is
  never penalized.
* :func:`check_min_cycles` answers the optional ``--min-cycles`` requirement
  (Microtarea C) without inventing an answer when the inputs are incomplete.

Every quantity is exact :class:`fractions.Fraction` arithmetic. The model is
``Calculado`` under the assumptions written into ``notes``: cycles repeat
back-to-back with the same rotation, passive regeneration accrues over the whole
cycle and is capped by the maximum pool, and regeneration is never assumed from
a missing number. An unknown cost, duration, pool or regeneration is reported as
``None`` with a ``Pendiente de verificación`` label instead of a guess.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction

from ..damage import format_number
from ..errors import KitError, RotationError, StatsError
from ..kit import Kit
from ..resources import StepResourceCost, resolve_ability_cost
from ..rotation import RotationOutcome, StepOutcome
from ..stats import (
    ChampionData,
    Label,
    ResourcePool,
    SpellData,
    StatSheet,
    champion_resource,
    weakest,
)

MANA_KIND = "mana"
NO_MANA_NOTE = (
    "{champion} uses {resource}, not mana: mana autonomy is not applicable and "
    "--min-cycles does not penalize this champion"
)
CYCLE_ASSUMPTION = (
    "assumption: cycles repeat back-to-back with the same rotation, and passive "
    "regeneration accrues over the whole cycle duration, capped by the maximum pool"
)


@dataclass(frozen=True)
class ResourceAutonomy:
    """Exact mana autonomy of one repeated rotation cycle (INT-03).

    ``applicable`` is ``False`` for champions without a mana casting pool, and
    every autonomy field is then ``None`` (``max_pool`` keeps the value the pool
    data declares): the champion is not penalized instead of being measured
    against a resource it does not use. When the champion does use mana,
    ``cost_per_cycle``, ``regen_per_cycle`` and ``net_mana_per_cycle`` are exact
    fractions; any of them is ``None`` when an input is missing.

    ``sustainable`` is ``True`` when regeneration covers the cycle cost, ``False``
    when the pool drains, and ``None`` when the answer cannot be certified. In the
    sustainable case ``cycles_until_oom`` is ``None``, which is the explicit
    representation of an infinite number of cycles, and ``combat_seconds_until_oom``
    is ``None`` as well.
    """

    applicable: bool
    kind: str
    resource_name: str
    max_pool: Fraction | None
    cost_per_cycle: Fraction | None
    regen_per_cycle: Fraction | None
    net_mana_per_cycle: Fraction | None
    cycle_duration: Fraction | None
    cycles_until_oom: Fraction | None
    combat_seconds_until_oom: Fraction | None
    sustainable: bool | None
    label: Label
    notes: tuple[str, ...] = ()

    @property
    def verified(self) -> bool:
        """Whether the autonomy is backed only by official/derived data."""
        return self.label is not Label.PENDING

    @property
    def certifiable(self) -> bool:
        """Whether a minimum-cycle requirement can be checked at all.

        A champion without a mana pool is certifiable by definition (the
        constraint does not apply). A mana champion is certifiable only when the
        exact cost, duration and pool allow an answer.
        """
        if not self.applicable:
            return True
        if self.label is Label.PENDING:
            return False
        return self.sustainable is True or self.cycles_until_oom is not None


@dataclass(frozen=True)
class _CostScan:
    """Exact mana cost of the cast steps, plus what could not be resolved."""

    mana_cost: Fraction
    cast_steps: int
    labels: tuple[Label, ...]
    missing: tuple[str, ...]
    notes: tuple[str, ...]


def _spell_for(sheet: StatSheet, slot: str) -> SpellData | None:
    return next((spell for spell in sheet.champion.spells if spell.slot == slot), None)


def _missing_cost_reason(sheet: StatSheet, kit: Kit, step: StepOutcome) -> str | None:
    """Why the step's cost has no verifiable source, or ``None`` when it has one."""
    slot = step.step.slot
    assert slot is not None  # callers only pass ability steps
    ability = kit.abilities.get(slot)
    spell = _spell_for(sheet, slot)
    if ability is None and spell is None:
        return f"neither the kit nor the Data Dragon snapshot declares ability {slot}"
    if (
        ability is not None
        and step.step.case is not None
        and all(case.id != step.step.case for case in ability.cases)
    ):
        return f"the kit has no case {step.step.case!r} for ability {slot}"
    declares_cost = ability is not None and (
        ability.cost is not None or any(case.cost is not None for case in ability.cases)
    )
    if declares_cost:
        return None
    if spell is None or not spell.costs:
        return f"ability {slot} has no cost declared in the kit and no Data Dragon cost array"
    return None


def _scan_costs(
    sheet: StatSheet,
    rotation_outcome: RotationOutcome,
    kit: Kit,
    ranks: Mapping[str, int],
) -> _CostScan:
    """Sum the exact mana cost of every cast step of the rotation."""
    mana_cost = Fraction(0)
    cast_steps = 0
    labels: list[Label] = []
    missing: list[str] = []
    notes: list[str] = []
    stats: Mapping[str, Fraction] | None = None
    origin: Mapping[str, tuple[str, Label]] | None = None
    for step in rotation_outcome.steps:
        slot = step.step.slot
        if slot is None:
            continue
        cast_steps += 1
        cost: StepResourceCost | None = step.resource_cost
        if cost is None:
            reason = _missing_cost_reason(sheet, kit, step)
            if reason is not None:
                missing.append(f"step {step.index} {step.step.text}: {reason}")
                continue
            if stats is None or origin is None:
                stats, origin = sheet.cached_sheet_stats()
            try:
                cost = resolve_ability_cost(
                    kit,
                    sheet,
                    slot,
                    ranks[slot],
                    step.step.case,
                    stats,
                    origin,
                    {},
                )
            except KeyError:
                missing.append(
                    f"step {step.index} {step.step.text}: no rank provided for ability {slot}"
                )
                continue
            except (KitError, RotationError, StatsError) as exc:
                missing.append(f"step {step.index} {step.step.text}: {exc}")
                continue
        labels.append(cost.label)
        if cost.notes:
            notes.extend(cost.notes)
        if cost.resource == MANA_KIND:
            mana_cost += cost.amount
        elif cost.resource == "health":
            notes.append(f"step {step.index} {step.step.text}: costs health, not mana")
    return _CostScan(
        mana_cost=mana_cost,
        cast_steps=cast_steps,
        labels=tuple(labels),
        missing=tuple(missing),
        notes=tuple(notes),
    )


def _not_applicable(champion: ChampionData, pool: ResourcePool) -> ResourceAutonomy:
    note = NO_MANA_NOTE.format(champion=champion.id, resource=pool.name or pool.kind)
    return ResourceAutonomy(
        applicable=False,
        kind=pool.kind,
        resource_name=pool.name,
        max_pool=pool.maximum,
        cost_per_cycle=None,
        regen_per_cycle=None,
        net_mana_per_cycle=None,
        cycle_duration=None,
        cycles_until_oom=None,
        combat_seconds_until_oom=None,
        sustainable=None,
        label=pool.label,
        notes=tuple(dict.fromkeys((note, *pool.notes))),
    )


def evaluate_resource_autonomy(
    sheet: StatSheet,
    rotation_outcome: RotationOutcome | None,
    champion: ChampionData,
    kit: Kit,
    ranks: Mapping[str, int],
) -> ResourceAutonomy:
    """Exact mana autonomy of one rotation cycle for ``champion`` (INT-03).

    ``sheet`` supplies the maximum pool and the passive regeneration, ``kit`` and
    ``ranks`` resolve a step cost when the rotation outcome does not already
    carry one, and ``rotation_outcome`` supplies the cast steps and, with a
    timeline, the cycle duration. Champions without a mana casting pool return
    ``applicable=False`` and are never penalized, even when no rotation was
    evaluated. A mana champion without a rotation outcome reports a pending
    autonomy instead of an invented cycle count.
    """
    if champion.id != sheet.champion.id:
        raise StatsError(
            f"champion {champion.id!r} does not match the stat sheet's {sheet.champion.id!r}"
        )
    pool = champion_resource(sheet)
    if pool.kind != MANA_KIND:
        return _not_applicable(champion, pool)
    if rotation_outcome is None:
        return ResourceAutonomy(
            applicable=True,
            kind=pool.kind,
            resource_name=pool.name,
            max_pool=pool.maximum,
            cost_per_cycle=None,
            regen_per_cycle=None,
            net_mana_per_cycle=None,
            cycle_duration=None,
            cycles_until_oom=None,
            combat_seconds_until_oom=None,
            sustainable=None,
            label=Label.PENDING,
            notes=tuple(
                dict.fromkeys(
                    (
                        *pool.notes,
                        "no rotation was evaluated, so the mana cycle and its cost per "
                        "cycle cannot be measured: Pendiente de verificación",
                    )
                )
            ),
        )

    scan = _scan_costs(sheet, rotation_outcome, kit, ranks)
    labels: list[Label] = [pool.label, *scan.labels]
    if rotation_outcome.resource is not None:
        labels.append(rotation_outcome.resource.label)
    if rotation_outcome.timeline is not None:
        labels.append(rotation_outcome.timeline.label)
    notes: list[str] = [*pool.notes, *scan.notes]
    if scan.missing:
        notes.extend(f"exact cost unavailable: {item}" for item in scan.missing)
        labels.append(Label.PENDING)

    maximum = pool.maximum
    duration = rotation_outcome.duration
    regen_per_second = pool.regen_per_second
    start = maximum
    if rotation_outcome.resource is not None and rotation_outcome.resource.uses_casting_pool:
        start = rotation_outcome.resource.start
        if rotation_outcome.resource.insufficient_steps:
            labels.append(Label.PENDING)
            steps = ", ".join(str(index) for index in rotation_outcome.resource.insufficient_steps)
            notes.append(
                f"the evaluated rotation could not pay steps {steps} from its start of "
                f"{format_number(start)} {pool.name}"
            )

    unknown: list[str] = []
    if maximum is None:
        unknown.append(f"the {pool.name} pool is blocked: {pool.blocked}")
    if duration is None:
        unknown.append("the rotation has no timeline, so the cycle duration is unknown")
    if regen_per_second is None:
        unknown.append(f"passive {pool.name} regeneration is unknown")
    if scan.missing or scan.cast_steps == 0:
        unknown.append("the rotation has no fully verifiable mana cost per cycle")
        if scan.cast_steps == 0:
            notes.append("the rotation casts no ability, so there is no mana cycle to evaluate")

    cost_per_cycle = None if scan.missing else scan.mana_cost
    if unknown:
        return ResourceAutonomy(
            applicable=True,
            kind=pool.kind,
            resource_name=pool.name,
            max_pool=maximum,
            cost_per_cycle=cost_per_cycle,
            regen_per_cycle=None,
            net_mana_per_cycle=None,
            cycle_duration=duration,
            cycles_until_oom=None,
            combat_seconds_until_oom=None,
            sustainable=None,
            label=Label.PENDING,
            notes=tuple(dict.fromkeys((*notes, *unknown))),
        )

    assert maximum is not None  # narrowed by the ``unknown`` guard above
    assert duration is not None  # idem
    assert regen_per_second is not None  # idem
    assert cost_per_cycle is not None  # idem
    regen = min(regen_per_second * duration, maximum)
    net = regen - cost_per_cycle
    notes.append(
        f"calculated: cost {format_number(cost_per_cycle)} {pool.name} per "
        f"{format_number(duration)} s cycle, passive regeneration "
        f"{format_number(regen)} over the same window, net {format_number(net)}"
    )
    notes.append(CYCLE_ASSUMPTION)
    if net >= 0:
        notes.append(
            "regeneration covers the cycle cost: the pool never runs out "
            "(cycles_until_oom is None, i.e. infinite, sustainable = true)"
        )
        return ResourceAutonomy(
            applicable=True,
            kind=pool.kind,
            resource_name=pool.name,
            max_pool=maximum,
            cost_per_cycle=cost_per_cycle,
            regen_per_cycle=regen,
            net_mana_per_cycle=net,
            cycle_duration=duration,
            cycles_until_oom=None,
            combat_seconds_until_oom=None,
            sustainable=True,
            label=weakest(labels),
            notes=tuple(dict.fromkeys(notes)),
        )

    drain = -net
    if start < cost_per_cycle:
        cycles = Fraction(0)
    else:
        cycles = Fraction((start - cost_per_cycle) // drain + 1)
    combat_seconds = cycles * duration
    notes.append(
        f"cycles_until_oom {format_number(cycles)} from a starting pool of "
        f"{format_number(start)} {pool.name} (drain {format_number(drain)} per cycle); "
        f"combat_seconds_until_oom {format_number(combat_seconds)}"
    )
    return ResourceAutonomy(
        applicable=True,
        kind=pool.kind,
        resource_name=pool.name,
        max_pool=maximum,
        cost_per_cycle=cost_per_cycle,
        regen_per_cycle=regen,
        net_mana_per_cycle=net,
        cycle_duration=duration,
        cycles_until_oom=cycles,
        combat_seconds_until_oom=combat_seconds,
        sustainable=False,
        label=weakest(labels),
        notes=tuple(dict.fromkeys(notes)),
    )


def check_min_cycles(autonomy: ResourceAutonomy, min_cycles: Fraction) -> bool:
    """Whether ``autonomy`` satisfies an optional minimum of sustained cycles.

    A champion without a mana pool satisfies the requirement without penalty
    (``applicable=False`` carries that note). A mana champion whose autonomy is
    not certifiable fails closed: incomplete inputs never certify a minimum. An
    infinite autonomy (``sustainable``) always satisfies a finite minimum.
    """
    if min_cycles < 0:
        raise ValueError(f"min_cycles must be >= 0, got {min_cycles}")
    if not autonomy.applicable:
        return True
    if autonomy.sustainable is True:
        return True
    cycles = autonomy.cycles_until_oom
    if cycles is None:
        return False
    return cycles >= min_cycles


__all__ = [
    "CYCLE_ASSUMPTION",
    "MANA_KIND",
    "NO_MANA_NOTE",
    "ResourceAutonomy",
    "check_min_cycles",
    "evaluate_resource_autonomy",
]
