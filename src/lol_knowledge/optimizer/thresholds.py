"""Threshold (satisficing) optimization and enemy-CC tenacity penalty (INT-01).

The optimizer of ``v1.4`` maximizes one objective without bound, so it happily
pays for overkill. A threshold search inverts the question: reach the exact
requirement of a declared combat archetype and spend every remaining slot on the
archetype's secondary goal.

* ``oneshot``: ``rotation_damage >= target_hp * (1 + margin)``, optionally inside
  an effective ``duration + CC delay <= max_duration`` window, then maximize the
  declared secondary objective.
* ``reset_kill``: a lethal execution rotation inside an *effective* window
  (``duration + effective enemy CC delay <= max_duration``), then maximize
  survival, effective tenacity and mobility.
* ``survive_burst``: survive a declared incoming combo with
  ``remaining_hp >= min_hp_margin``, then maximize ``dps`` or ``rotation_damage``.
* ``frontline_hold``: ``time_to_die >= min_survival_seconds``, then maximize
  ``ability_haste`` or damage/utility.

Every threshold, margin, deficit, CC duration and ranking comparison is exact
``fractions.Fraction`` arithmetic. ``float`` values appear only in
:func:`to_build_result`, which exists to feed the JSON report boundary; the
source of truth for every decision stays exact.

The enemy CC penalty follows ``lol-knowledge/mechanics/tenacity.md``: a
reducible control lasts ``min(base, max(0.3, base * (1 - tenacity)))`` while
``airborne`` and ``suppression`` keep their full duration.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any

from ..damage import DamageType, format_number
from ..defense import IncomingHit, evaluate_defense
from ..defense.models import TENACITY_MIN_DURATION
from ..errors import KitError, RotationError, StatsError
from ..kit import CC_KINDS, CC_TENACITY_IMMUNE
from ..rotation import evaluate_rotation
from ..stats import Label, StatSheet, effective_health
from .models import OBJECTIVES, BuildResult, CandidateItem, OptimizeConstraints
from .search import (
    _BuildEvaluator,
    _can_add,
    _steps_with_item_actives,
    _validate_constraints,
)

THRESHOLD_ARCHETYPES = frozenset({"oneshot", "reset_kill", "survive_burst", "frontline_hold"})

#: Objectives this module can compute exactly from the stat sheet and engines.
EXACT_SECONDARY_OBJECTIVES = frozenset(
    {
        "rotation_damage",
        "dps",
        "healing",
        "effective_health_physical",
        "effective_health_magic",
        "effective_health_mixed",
        "time_to_die",
        "move_speed",
        "ability_haste",
    }
)

DEFAULT_SECONDARY_OBJECTIVE = {
    "oneshot": "ability_haste",
    "reset_kill": "effective_health_mixed",
    "survive_burst": "dps",
    "frontline_hold": "ability_haste",
}


def effective_cc_seconds(
    seconds: Fraction, *, tenacity: Fraction, tenacity_applies: bool
) -> Fraction:
    """Exact duration of one enemy control after tenacity (``mechanics/tenacity.md``).

    Reducible controls shrink by the target's tenacity but never below the
    documented ``0,3 s`` floor; ``airborne`` and ``suppression`` ignore tenacity
    entirely and keep their base duration.
    """
    if seconds <= 0:
        raise ValueError(f"enemy CC duration must be positive, got {seconds}")
    if not tenacity_applies:
        return seconds
    exact_tenacity = min(Fraction(1), max(Fraction(0), tenacity))
    reduced = seconds * (1 - exact_tenacity)
    return min(seconds, max(TENACITY_MIN_DURATION, reduced))


@dataclass(frozen=True)
class EnemyCcLoad:
    """One declared enemy control in the threshold scenario (INT-01).

    ``kind`` is a canonical control kind; ``tenacity_applies`` defaults to the
    documented rule (``airborne`` and ``suppression`` are immune) and can only
    override it with an explicit, documented decision.
    """

    kind: str
    seconds: Fraction
    source: str = "enemy crowd control"
    tenacity_applies: bool | None = None

    def __post_init__(self) -> None:
        if self.kind not in CC_KINDS:
            raise ValueError(f"unknown CC kind {self.kind!r}; expected one of {sorted(CC_KINDS)}")
        if self.seconds <= 0:
            raise ValueError(f"enemy CC {self.kind!r} must last > 0 s, got {self.seconds}")
        if self.tenacity_applies is None:
            object.__setattr__(self, "tenacity_applies", self.kind not in CC_TENACITY_IMMUNE)

    @property
    def reducible(self) -> bool:
        """Whether tenacity shortens this control."""
        return bool(self.tenacity_applies)

    def effective_seconds(self, tenacity: Fraction) -> Fraction:
        """Exact duration of this control against ``tenacity``."""
        return effective_cc_seconds(
            self.seconds,
            tenacity=tenacity,
            tenacity_applies=self.reducible,
        )


@dataclass(frozen=True)
class ThresholdSpec:
    """Declared satisficing requirement for one combat archetype (INT-01).

    ``target_hp`` is the priority target's health the rotation must delete,
    ``margin`` is the exact safety margin (``1/20`` = 5 %), ``max_duration`` the
    execution window and ``enemy_cc`` the declared enemy control load. All
    fractions are exact; nothing is inferred from a champion name.
    """

    archetype: str
    target_hp: Fraction | None = None
    margin: Fraction = Fraction(0)
    max_duration: Fraction | None = None
    enemy_cc: tuple[EnemyCcLoad, ...] = ()
    incoming_hits: tuple[IncomingHit, ...] = ()
    min_hp_margin: Fraction | None = None
    min_survival_seconds: Fraction | None = None
    secondary_objective: str | None = None

    def __post_init__(self) -> None:
        if self.archetype not in THRESHOLD_ARCHETYPES:
            raise ValueError(
                f"archetype must be one of {sorted(THRESHOLD_ARCHETYPES)}, got {self.archetype!r}"
            )
        if self.margin < 0:
            raise ValueError(f"margin must be >= 0, got {self.margin}")
        if self.target_hp is not None and self.target_hp <= 0:
            raise ValueError(f"target_hp must be > 0, got {self.target_hp}")
        if self.max_duration is not None and self.max_duration <= 0:
            raise ValueError(f"max_duration must be > 0, got {self.max_duration}")
        if self.min_survival_seconds is not None and self.min_survival_seconds < 0:
            raise ValueError(f"min_survival_seconds must be >= 0, got {self.min_survival_seconds}")
        if self.archetype in {"oneshot", "reset_kill"}:
            if self.target_hp is None:
                raise ValueError(f"archetype {self.archetype!r} requires target_hp")
            if self.archetype == "reset_kill" and self.max_duration is None:
                raise ValueError("archetype 'reset_kill' requires max_duration")
        if self.archetype == "survive_burst":
            if not self.incoming_hits:
                raise ValueError("archetype 'survive_burst' requires incoming_hits")
            if self.min_hp_margin is None:
                raise ValueError("archetype 'survive_burst' requires min_hp_margin")
        if self.archetype == "frontline_hold" and self.min_survival_seconds is None:
            raise ValueError("archetype 'frontline_hold' requires min_survival_seconds")
        objective = self.secondary_objective or DEFAULT_SECONDARY_OBJECTIVE[self.archetype]
        if objective not in OBJECTIVES:
            raise ValueError(f"secondary_objective must be one of {sorted(OBJECTIVES)}")
        if objective not in EXACT_SECONDARY_OBJECTIVES:
            raise ValueError(
                f"secondary_objective {objective!r} is not computable exactly by thresholds; "
                f"expected one of {sorted(EXACT_SECONDARY_OBJECTIVES)}"
            )
        if self.secondary_objective is None:
            object.__setattr__(self, "secondary_objective", objective)

    @property
    def required_damage(self) -> Fraction | None:
        """Exact lethal requirement ``target_hp * (1 + margin)``."""
        if self.target_hp is None:
            return None
        return self.target_hp * (1 + self.margin)


@dataclass(frozen=True)
class _Physics:
    """Exact, spec-independent measurements of one item set."""

    rotation_damage: Fraction | None
    rotation_duration: Fraction | None
    dps: Fraction | None
    healing: Fraction | None
    ehp_physical: Fraction | None
    ehp_magic: Fraction | None
    ehp_mixed: Fraction | None
    time_to_die: Fraction | None
    survived: bool | None
    remaining_health: Fraction | None
    ability_haste: Fraction
    move_speed: Fraction
    tenacity: Fraction


@dataclass(frozen=True)
class _Verdict:
    """Exact threshold outcome for one evaluated item set."""

    threshold_met: bool
    requirements: Mapping[str, bool]
    deficits: Mapping[str, Fraction]
    overkill_damage: Fraction | None
    hp_margin: Fraction | None
    surplus: Fraction
    effective_duration: Fraction | None
    cc_delay: Fraction
    notes: tuple[str, ...]


@dataclass(frozen=True)
class ThresholdEvaluation:
    """One legal build measured against a :class:`ThresholdSpec`.

    ``metrics`` holds exact ``Fraction`` values; ``threshold_met`` and the
    per-requirement ``deficits`` are never rounded and never assumed. A build
    that fails reports the exact missing amount instead of a fake pass.
    """

    archetype: str
    build: BuildResult
    threshold_met: bool
    requirements: Mapping[str, bool]
    deficits: Mapping[str, Fraction]
    overkill_damage: Fraction | None
    hp_margin: Fraction | None
    surplus: Fraction
    effective_cc_delay_seconds: Fraction
    effective_duration_seconds: Fraction | None
    secondary_objective: str
    secondary_score: Fraction
    metrics: Mapping[str, Any]
    notes: tuple[str, ...] = ()

    @property
    def items(self) -> tuple[str, ...]:
        return self.build.items

    @property
    def item_names(self) -> tuple[str, ...]:
        return self.build.item_names

    @property
    def total_gold(self) -> int:
        return self.build.total_gold

    @property
    def label(self) -> Label:
        return self.build.label

    @property
    def verified(self) -> bool:
        return self.build.verified

    @property
    def total_deficit(self) -> Fraction:
        """Sum of every exact deficit (``0`` when the threshold is met)."""
        return sum(self.deficits.values(), start=Fraction(0))


@dataclass(frozen=True)
class ThresholdOutcome:
    """Ranked result of one deterministic threshold search (INT-01).

    ``verified_evaluations`` and ``pending_evaluations`` preserve the OPT-03
    separation: a pending build is never promoted into the verified ranking.
    """

    spec: ThresholdSpec
    evaluations: tuple[ThresholdEvaluation, ...]
    verified_evaluations: tuple[ThresholdEvaluation, ...]
    pending_evaluations: tuple[ThresholdEvaluation, ...]
    best: ThresholdEvaluation | None
    best_verified: ThresholdEvaluation | None
    threshold_met: bool
    closest_deficit: Mapping[str, Fraction]
    states_evaluated: int
    notes: tuple[str, ...] = ()


def _base_evaluator(evaluator: Any) -> _BuildEvaluator:
    """Underlying single-objective evaluator (``_MultiEvaluator`` wraps two)."""
    inner = getattr(evaluator, "_primary_eval", evaluator)
    if not isinstance(inner, _BuildEvaluator):
        raise StatsError(f"threshold search requires a _BuildEvaluator, got {type(evaluator)!r}")
    return inner


def _stat_total(sheet: StatSheet, name: str) -> Fraction:
    return sheet[name].total()


def _mixed_ehp(
    sheet: StatSheet, constraints: OptimizeConstraints
) -> tuple[Fraction | None, Fraction | None, Fraction | None]:
    physical = effective_health(sheet, DamageType.PHYSICAL)
    magic = effective_health(sheet, DamageType.MAGIC)
    if physical.value is None or magic.value is None:
        return physical.value, magic.value, None
    weight_physical = constraints.damage_mix_physical
    weight_magic = 1 - weight_physical
    if weight_physical == 1:
        mixed: Fraction | None = physical.value
    elif weight_magic == 1:
        mixed = magic.value
    elif physical.value == 0 or magic.value == 0:
        mixed = None
    else:
        mixed = Fraction(1) / (weight_physical / physical.value + weight_magic / magic.value)
    return physical.value, magic.value, mixed


def _defense_hits(
    base: _BuildEvaluator, sheet: StatSheet, spec: ThresholdSpec
) -> tuple[IncomingHit, ...]:
    """Declared combo first, then the evaluator's own incoming scenario."""
    if spec.incoming_hits:
        return spec.incoming_hits
    if base.incoming_hits_for_sheet is not None:
        return tuple(base.incoming_hits_for_sheet(sheet))
    return tuple(base.incoming_hits)


def _measure(
    evaluator: Any,
    canonical: tuple[str, ...],
    spec: ThresholdSpec,
    cache: dict[tuple[tuple[str, ...], tuple[IncomingHit, ...]], _Physics] | None,
) -> _Physics:
    """Exact physics of ``canonical``, memoized per item set and incoming sequence.

    The cache key carries the incoming sequence so one cache can be shared by
    evaluations with different declared enemy combos without stale defense data.
    """
    base = _base_evaluator(evaluator)
    items = tuple(base.pool[item_id].item for item_id in canonical)
    sheet = base._make_sheet(items)
    hits = _defense_hits(base, sheet, spec)
    cache_key = (canonical, hits)
    if cache is not None and cache_key in cache:
        return cache[cache_key]

    rotation_damage: Fraction | None = None
    rotation_duration: Fraction | None = None
    dps: Fraction | None = None
    healing: Fraction | None = None
    if base.kit is not None and base.target is not None and base.steps:
        eval_steps = (
            _steps_with_item_actives(base.steps, sheet.items, timeline=base.timeline)
            if base.constraints.use_item_actives
            else base.steps
        )
        try:
            outcome = evaluate_rotation(
                base.kit,
                sheet,
                base.ranks,
                base.target,
                eval_steps,
                base.crit_base,
                holder_range=base.holder_range,
                inputs=base.inputs,
                timeline=base.timeline,
                runes=base.runes,
                rune_data=base.rune_data,
                ap_weight=base.ap_weight,
                target_count=base.target_count,
                summoners=base.summoners,
                summoner_data=base.summoner_data,
                crit_mode=base.constraints.crit_mode,
            )
        except RotationError, KitError, StatsError:
            outcome = None
        if outcome is not None:
            rotation_damage = outcome.total
            rotation_duration = outcome.duration
            dps = outcome.damage_per_second
            healing = (
                outcome.effective_healing
                if outcome.effective_healing is not None
                else outcome.healing
            )

    time_to_die: Fraction | None = None
    survived: bool | None = None
    remaining_health: Fraction | None = None
    if hits:
        try:
            defense = evaluate_defense(
                sheet,
                hits,
                runes=base.runes,
                rune_data=base.rune_data,
                inputs=base.inputs,
                timeline=base.timeline,
                kit=base.kit,
                summoners=base.summoners,
                summoner_data=base.summoner_data,
                defender_casts=base.defender_casts,
                defender_ranks=base.ranks,
            )
        except StatsError, RotationError, KitError:
            defense = None
        if defense is not None:
            time_to_die = defense.time_to_die
            survived = defense.survived
            remaining_health = defense.remaining_health

    ehp_physical, ehp_magic, ehp_mixed = _mixed_ehp(sheet, base.constraints)
    physics = _Physics(
        rotation_damage=rotation_damage,
        rotation_duration=rotation_duration,
        dps=dps,
        healing=healing,
        ehp_physical=ehp_physical,
        ehp_magic=ehp_magic,
        ehp_mixed=ehp_mixed,
        time_to_die=time_to_die,
        survived=survived,
        remaining_health=remaining_health,
        ability_haste=_stat_total(sheet, "ability_haste"),
        move_speed=_stat_total(sheet, "move_speed"),
        tenacity=min(Fraction(1), max(Fraction(0), _stat_total(sheet, "tenacity"))),
    )
    if cache is not None:
        cache[cache_key] = physics
    return physics


def _cc_delay(spec: ThresholdSpec, tenacity: Fraction) -> Fraction:
    return sum((load.effective_seconds(tenacity) for load in spec.enemy_cc), start=Fraction(0))


def _verdict(physics: _Physics, spec: ThresholdSpec) -> _Verdict:
    """Exact pass/fail decision, per-requirement deficit and human notes."""
    cc_delay = _cc_delay(spec, physics.tenacity)
    effective_duration = (
        None if physics.rotation_duration is None else physics.rotation_duration + cc_delay
    )
    requirements: dict[str, bool] = {}
    deficits: dict[str, Fraction] = {}
    overkill: Fraction | None = None
    hp_margin: Fraction | None = None
    notes: list[str] = []

    def note(text: str) -> None:
        notes.append(text)

    if spec.archetype in {"oneshot", "reset_kill"}:
        required = spec.required_damage
        assert required is not None  # ThresholdSpec guarantees target_hp for these archetypes
        damage = physics.rotation_damage
        assert damage is not None  # evaluate_threshold rejects unevaluable rotations
        overkill = damage - required
        requirements["rotation_damage"] = overkill >= 0
        if overkill < 0:
            deficits["rotation_damage"] = -overkill
        target_hp = spec.target_hp
        assert target_hp is not None  # required by ThresholdSpec above
        note(
            f"{spec.archetype}: rotation_damage {format_number(damage)} vs required "
            f"{format_number(required)} ({format_number(target_hp)} target HP "
            f"+{format_number(spec.margin * 100)}% margin); overkill "
            f"{format_number(overkill)}"
        )
        if spec.max_duration is not None:
            assert effective_duration is not None
            duration_ok = effective_duration <= spec.max_duration
            requirements["effective_duration"] = duration_ok
            if not duration_ok:
                deficits["effective_duration"] = effective_duration - spec.max_duration
            rotation_duration = physics.rotation_duration
            assert rotation_duration is not None
            note(
                f"effective_duration {format_number(effective_duration)} s "
                f"(rotation {format_number(rotation_duration)} s + "
                f"{format_number(cc_delay)} s enemy CC) vs window "
                f"{format_number(spec.max_duration)} s"
            )

    elif spec.archetype == "survive_burst":
        margin = spec.min_hp_margin
        assert margin is not None
        remaining = physics.remaining_health
        assert remaining is not None
        hp_margin = remaining - margin
        requirements["remaining_health"] = hp_margin >= 0
        if hp_margin < 0:
            deficits["remaining_health"] = -hp_margin
        combo = sum((hit.amount for hit in spec.incoming_hits), start=Fraction(0))
        note(
            f"survive_burst: declared combo {format_number(combo)} raw over "
            f"{len(spec.incoming_hits)} hits; remaining HP {format_number(remaining)} vs margin "
            f"{format_number(margin)} (hp_margin {format_number(hp_margin)})"
        )

    else:  # frontline_hold
        minimum = spec.min_survival_seconds
        assert minimum is not None
        if physics.survived:
            requirements["time_to_die"] = True
            remaining = physics.remaining_health
            assert remaining is not None
            note(
                f"frontline_hold: survived the declared sequence "
                f"(remaining HP {format_number(remaining)}); minimum was "
                f"{format_number(minimum)} s"
            )
        else:
            ttd = physics.time_to_die
            assert ttd is not None  # evaluated with a timeline by construction
            requirements["time_to_die"] = ttd >= minimum
            if ttd < minimum:
                deficits["time_to_die"] = minimum - ttd
            note(
                f"frontline_hold: time_to_die {format_number(ttd)} s vs minimum "
                f"{format_number(minimum)} s"
            )

    threshold_met = all(requirements.values()) and not deficits
    surplus = Fraction(0)
    if threshold_met:
        if overkill is not None:
            surplus = max(Fraction(0), overkill)
        elif hp_margin is not None:
            surplus = max(Fraction(0), hp_margin)
        elif physics.time_to_die is not None and spec.min_survival_seconds is not None:
            surplus = max(Fraction(0), physics.time_to_die - spec.min_survival_seconds)
    return _Verdict(
        threshold_met=threshold_met,
        requirements=requirements,
        deficits=deficits,
        overkill_damage=overkill,
        hp_margin=hp_margin,
        surplus=surplus,
        effective_duration=effective_duration,
        cc_delay=cc_delay,
        notes=tuple(notes),
    )


def _secondary_value(physics: _Physics, objective: str) -> Fraction:
    value: Fraction | None
    match objective:
        case "rotation_damage":
            value = physics.rotation_damage
        case "dps":
            value = physics.dps
        case "healing":
            value = physics.healing
        case "effective_health_physical":
            value = physics.ehp_physical
        case "effective_health_magic":
            value = physics.ehp_magic
        case "effective_health_mixed":
            value = physics.ehp_mixed
        case "time_to_die":
            value = physics.time_to_die
        case "move_speed":
            value = physics.move_speed
        case "ability_haste":
            value = physics.ability_haste
        case _:  # guarded by ThresholdSpec validation
            raise StatsError(f"objective {objective!r} has no exact threshold metric")
    if value is None:
        raise StatsError(
            f"secondary objective {objective!r} is not available for this build "
            "(missing incoming sequence or rotation timeline)"
        )
    return value


def _require_context(evaluator: Any, spec: ThresholdSpec) -> None:
    """Fail loudly when the scenario lacks the inputs the archetype needs."""
    base = _base_evaluator(evaluator)
    if spec.archetype in {"oneshot", "reset_kill"} and (
        base.kit is None or base.target is None or not base.steps
    ):
        raise StatsError(
            f"archetype {spec.archetype!r} requires an evaluator with kit, target and steps"
        )
    if spec.max_duration is not None and not base.timeline:
        raise StatsError(
            f"archetype {spec.archetype!r} with max_duration requires a timeline rotation "
            "so the execution window is exact"
        )
    if spec.archetype == "reset_kill" and not base.timeline:
        raise StatsError(
            "archetype 'reset_kill' requires a timeline rotation so the effective window "
            "has an exact duration"
        )
    if spec.archetype == "frontline_hold":
        if not (spec.incoming_hits or base.incoming_hits or base.incoming_hits_for_sheet):
            raise StatsError("archetype 'frontline_hold' requires declared incoming hits")
        if not base.timeline:
            raise StatsError(
                "archetype 'frontline_hold' requires a timeline so time_to_die is exact"
            )


def evaluate_threshold(
    evaluator: Any,
    item_ids: Sequence[str],
    spec: ThresholdSpec,
    *,
    physics_cache: dict[tuple[tuple[str, ...], tuple[IncomingHit, ...]], _Physics] | None = None,
) -> ThresholdEvaluation | None:
    """Evaluate one legal item set against ``spec`` reusing the evaluator cache.

    Returns ``None`` when the evaluator rejects the build or when the exact
    physics the archetype needs cannot be computed (mirroring the evaluator's
    own ``None`` semantics). It never returns a build with an invented pass.
    """
    build = evaluator.evaluate(tuple(item_ids))
    if build is None:
        return None
    physics = _measure(evaluator, build.items, spec, physics_cache)
    if spec.archetype in {"oneshot", "reset_kill"} and physics.rotation_damage is None:
        return None
    if spec.max_duration is not None and physics.rotation_duration is None:
        return None
    if spec.archetype == "survive_burst" and physics.remaining_health is None:
        return None
    if spec.archetype == "frontline_hold" and not physics.survived and physics.time_to_die is None:
        return None

    verdict = _verdict(physics, spec)
    secondary_objective = spec.secondary_objective or DEFAULT_SECONDARY_OBJECTIVE[spec.archetype]
    secondary = _secondary_value(physics, secondary_objective)
    metrics: dict[str, Any] = {
        "threshold_met": verdict.threshold_met,
        "ability_haste": physics.ability_haste,
        "move_speed": physics.move_speed,
        "tenacity": physics.tenacity,
        "effective_cc_delay_seconds": verdict.cc_delay,
        "threshold_surplus": verdict.surplus,
    }
    optional = {
        "rotation_damage": physics.rotation_damage,
        "rotation_duration": physics.rotation_duration,
        "dps": physics.dps,
        "healing": physics.healing,
        "effective_health_physical": physics.ehp_physical,
        "effective_health_magic": physics.ehp_magic,
        "effective_health_mixed": physics.ehp_mixed,
        "time_to_die": physics.time_to_die,
        "remaining_health": physics.remaining_health,
        "overkill_damage": verdict.overkill_damage,
        "hp_margin": verdict.hp_margin,
        "effective_duration": verdict.effective_duration,
    }
    metrics.update({name: value for name, value in optional.items() if value is not None})
    overkill_text = (
        format_number(verdict.overkill_damage) if verdict.overkill_damage is not None else "n/a"
    )
    hp_margin_text = format_number(verdict.hp_margin) if verdict.hp_margin is not None else "n/a"
    notes = list(verdict.notes)
    notes.append(
        f"threshold_met: {str(verdict.threshold_met).lower()} | "
        f"overkill_damage: {overkill_text} | hp_margin: {hp_margin_text} | "
        f"effective_cc_delay_seconds: {format_number(verdict.cc_delay)}"
    )
    if verdict.deficits:
        missing = ", ".join(
            f"{name} {format_number(value)}" for name, value in sorted(verdict.deficits.items())
        )
        notes.append(f"exact deficit: {missing}")
    if verdict.threshold_met:
        notes.append(
            f"threshold reached with {format_number(verdict.surplus)} surplus above the exact "
            "requirement: surplus adds no further satisficing credit, so the remaining slots are "
            f"ranked by {secondary_objective} and the archetype's secondary goals"
        )
    return ThresholdEvaluation(
        archetype=spec.archetype,
        build=build,
        threshold_met=verdict.threshold_met,
        requirements=dict(verdict.requirements),
        deficits=dict(verdict.deficits),
        overkill_damage=verdict.overkill_damage,
        hp_margin=verdict.hp_margin,
        surplus=verdict.surplus,
        effective_cc_delay_seconds=verdict.cc_delay,
        effective_duration_seconds=verdict.effective_duration,
        secondary_objective=secondary_objective,
        secondary_score=secondary,
        metrics=metrics,
        notes=tuple(notes),
    )


def _normalized_deficit(evaluation: ThresholdEvaluation) -> Fraction:
    """Exact, scale-free deficit used only to order builds that fail the threshold."""
    total = Fraction(0)
    for name, value in evaluation.deficits.items():
        scale = _requirement_scale(evaluation, name)
        total += value / scale if scale > 0 else value
    return total


def _requirement_scale(evaluation: ThresholdEvaluation, name: str) -> Fraction:
    """Exact reference magnitude for one requirement (never zero)."""
    reference = evaluation.metrics.get(name)
    if reference is None:
        reference = evaluation.metrics.get("rotation_duration")
    if reference is None or reference <= 0:
        return Fraction(1)
    return max(Fraction(1), reference)


def _metric_or_zero(evaluation: ThresholdEvaluation, name: str) -> Fraction:
    value = evaluation.metrics.get(name)
    return value if isinstance(value, Fraction) else Fraction(0)


def _survived_key(evaluation: ThresholdEvaluation) -> Fraction:
    """``1`` when the build outlives the declared sequence, ``0`` otherwise."""
    return Fraction(1) if _metric_or_zero(evaluation, "remaining_health") > 0 else Fraction(0)


def threshold_rank_key(evaluation: ThresholdEvaluation, spec: ThresholdSpec) -> tuple[Any, ...]:
    """Deterministic ordering key for threshold evaluations: higher is better.

    A met threshold always outranks a failed one. Failed builds are ordered by
    their exact normalized deficit so the closest build is reported honestly.
    Met builds are ordered by the archetype's secondary goals, then by the
    tightest surplus (satisficing), lower gold and canonical item ids.
    """
    met = 1 if evaluation.threshold_met else 0
    closeness = Fraction(0) if met else -_normalized_deficit(evaluation)
    if spec.archetype == "reset_kill":
        secondary: tuple[Fraction, ...] = (
            _metric_or_zero(evaluation, "effective_health_mixed"),
            _survived_key(evaluation),
            _metric_or_zero(evaluation, "time_to_die"),
            _metric_or_zero(evaluation, "tenacity"),
            _metric_or_zero(evaluation, "move_speed"),
        )
    elif spec.archetype == "frontline_hold":
        secondary = (
            evaluation.secondary_score,
            _survived_key(evaluation),
            _metric_or_zero(evaluation, "effective_health_mixed"),
        )
    else:
        secondary = (evaluation.secondary_score,)
    return (
        met,
        closeness,
        *secondary,
        -evaluation.surplus if met else Fraction(0),
        -Fraction(evaluation.total_gold),
        tuple(-int(item_id) for item_id in evaluation.items),
    )


def rank_evaluations(
    evaluations: Sequence[ThresholdEvaluation], spec: ThresholdSpec
) -> tuple[ThresholdEvaluation, ...]:
    """Sort evaluations deterministically by :func:`threshold_rank_key`."""
    return tuple(sorted(evaluations, key=lambda ev: threshold_rank_key(ev, spec), reverse=True))


def _candidate_items(evaluator: Any, candidate_ids: Sequence[str] | None) -> list[CandidateItem]:
    base = _base_evaluator(evaluator)
    constraints = base.constraints
    pool = base.pool
    if candidate_ids is not None:
        missing = sorted({str(i) for i in candidate_ids} - set(pool), key=int)
        if missing:
            raise StatsError(f"candidate ids not in the item pool: {missing}")
    allowed = None if candidate_ids is None else {str(i) for i in candidate_ids}
    forbidden = {str(i) for i in constraints.forbidden_items}
    required = {str(i) for i in constraints.required_items}
    candidates: list[CandidateItem] = []
    for item_id in sorted(pool, key=int):
        candidate = pool[item_id]
        if candidate.slot_pinned or item_id in forbidden or item_id in required:
            continue
        if allowed is not None and item_id not in allowed:
            continue
        if constraints.tier != "all" and not candidate.is_completed:
            continue
        if constraints.only_verified and not candidate.verified_clean:
            continue
        candidates.append(candidate)
    return candidates


def _decorate(build: BuildResult, evaluation: ThresholdEvaluation) -> BuildResult:
    """Report threshold facts on a build without inventing a new score."""
    metrics: dict[str, Any] = {
        **build.metrics,
        "threshold_met": evaluation.threshold_met,
        "threshold_archetype": evaluation.archetype,
        "threshold_secondary_objective": evaluation.secondary_objective,
        "effective_cc_delay_seconds": float(evaluation.effective_cc_delay_seconds),
        "effective_cc_delay_seconds_exact": str(evaluation.effective_cc_delay_seconds),
        "threshold_surplus": float(evaluation.surplus),
        "threshold_surplus_exact": str(evaluation.surplus),
    }
    if evaluation.overkill_damage is not None:
        metrics["overkill_damage"] = float(evaluation.overkill_damage)
        metrics["overkill_damage_exact"] = str(evaluation.overkill_damage)
    if evaluation.hp_margin is not None:
        metrics["hp_margin"] = float(evaluation.hp_margin)
        metrics["hp_margin_exact"] = str(evaluation.hp_margin)
    if evaluation.effective_duration_seconds is not None:
        metrics["effective_duration_seconds"] = float(evaluation.effective_duration_seconds)
        metrics["effective_duration_seconds_exact"] = str(evaluation.effective_duration_seconds)
    for name, value in sorted(evaluation.deficits.items()):
        metrics[f"deficit_{name}"] = float(value)
        metrics[f"deficit_{name}_exact"] = str(value)
    notes = tuple(dict.fromkeys((*build.notes, *evaluation.notes)))
    return replace(build, metrics=metrics, notes=notes)


def to_build_result(evaluation: ThresholdEvaluation) -> BuildResult:
    """Render one evaluation as a ``BuildResult`` for the report boundary.

    ``float`` mirrors of the exact values are written only here, next to their
    exact string, because the JSON contract cannot carry ``Fraction``.
    """
    return _decorate(evaluation.build, evaluation)


def search_threshold(
    evaluator: Any,
    spec: ThresholdSpec,
    *,
    candidate_ids: Sequence[str] | None = None,
    beam_width: int | None = None,
    top: int | None = None,
) -> ThresholdOutcome:
    """Deterministic slot-by-slot threshold search over the evaluator's pool.

    Candidates come from the same pre-indexed pool, legality and budget checks
    of ``v1.4`` (``_validate_constraints``, ``_can_add``) and every build is
    scored through the evaluator's existing cache. Only complete builds of
    ``constraints.slots`` items are reported; the beam keeps the best partial
    states under the same exact ranking.
    """
    _require_context(evaluator, spec)
    base = _base_evaluator(evaluator)
    constraints = base.constraints
    pool = base.pool
    item_groups = base.item_groups
    base_state = _validate_constraints(constraints, pool, item_groups, base.champion)
    slots = constraints.slots
    beam_limit = constraints.beam_width if beam_width is None else beam_width
    report_top = constraints.top if top is None else top
    if beam_limit < 1:
        raise StatsError(f"beam_width must be >= 1, got {beam_limit}")
    if report_top < 1:
        raise StatsError(f"top must be >= 1, got {report_top}")

    candidates = _candidate_items(evaluator, candidate_ids)
    physics_cache: dict[tuple[tuple[str, ...], tuple[IncomingHit, ...]], _Physics] = {}
    collected: dict[tuple[str, ...], ThresholdEvaluation] = {}
    states_evaluated = 0
    beam: list[tuple[str, ...]] = [base_state]

    def record(state: tuple[str, ...], evaluation: ThresholdEvaluation) -> None:
        if len(state) != slots:
            return
        if constraints.require_boots and not item_groups.has_boots(state):
            return
        collected[state] = evaluation

    base_evaluation = evaluate_threshold(evaluator, base_state, spec, physics_cache=physics_cache)
    states_evaluated += 1
    if base_evaluation is not None:
        record(base_state, base_evaluation)

    while beam and len(beam[0]) < slots:
        depth = len(beam[0])
        must_pick_boots = constraints.require_boots and depth + 1 == slots
        next_states: dict[tuple[str, ...], ThresholdEvaluation] = {}
        for state in beam:
            state_gold = sum(pool[item_id].gold for item_id in state)
            has_boots = item_groups.has_boots(state)
            for candidate in candidates:
                if must_pick_boots and not has_boots and not candidate.is_boots:
                    continue
                if (
                    constraints.budget is not None
                    and state_gold + candidate.gold > constraints.budget
                ):
                    continue
                if not _can_add(state, candidate, pool, item_groups):
                    continue
                state_key = tuple(sorted((*state, candidate.item.id), key=int))
                if state_key in next_states:
                    continue
                evaluation = evaluate_threshold(
                    evaluator, state_key, spec, physics_cache=physics_cache
                )
                states_evaluated += 1
                if evaluation is None:
                    continue
                next_states[state_key] = evaluation
                record(state_key, evaluation)
        if not next_states:
            break
        ranked_states = rank_evaluations(list(next_states.values()), spec)
        beam = [evaluation.items for evaluation in ranked_states[:beam_limit]]

    ranked = rank_evaluations(list(collected.values()), spec)
    displayed = ranked[:report_top]
    verified = tuple(ev for ev in displayed if ev.verified)
    pending = tuple(ev for ev in displayed if not ev.verified)
    best = ranked[0] if ranked else None
    best_verified = next((ev for ev in ranked if ev.verified), None)
    met_any = any(ev.threshold_met for ev in ranked)
    notes: list[str] = []
    if best is None:
        notes.append("threshold search evaluated no complete legal build")
    elif best.threshold_met:
        met_count = sum(1 for ev in ranked if ev.threshold_met)
        notes.append(
            f"threshold_met in {met_count} of {len(ranked)} complete builds; best build reports "
            f"overkill_damage "
            f"{format_number(best.overkill_damage) if best.overkill_damage is not None else 'n/a'} "
            f"and hp_margin "
            f"{format_number(best.hp_margin) if best.hp_margin is not None else 'n/a'}"
        )
        notes.append(
            "satisficing ranking: the requirement is a constraint, not a maximization target; "
            f"surplus is minimized and every remaining slot is ranked by "
            f"{best.secondary_objective} and the archetype's survival goals"
        )
    else:
        missing = ", ".join(
            f"{name} {format_number(value)}" for name, value in sorted(best.deficits.items())
        )
        notes.append(
            "no legal build meets the strict threshold; closest build reports threshold_met=false "
            f"with exact deficit: {missing or 'not quantifiable'}"
        )
    return ThresholdOutcome(
        spec=spec,
        evaluations=displayed,
        verified_evaluations=verified,
        pending_evaluations=pending,
        best=best,
        best_verified=best_verified,
        threshold_met=met_any,
        closest_deficit={} if best is None or best.threshold_met else dict(best.deficits),
        states_evaluated=states_evaluated,
        notes=tuple(notes),
    )


__all__ = [
    "DEFAULT_SECONDARY_OBJECTIVE",
    "EXACT_SECONDARY_OBJECTIVES",
    "THRESHOLD_ARCHETYPES",
    "EnemyCcLoad",
    "ThresholdEvaluation",
    "ThresholdOutcome",
    "ThresholdSpec",
    "effective_cc_seconds",
    "evaluate_threshold",
    "rank_evaluations",
    "search_threshold",
    "threshold_rank_key",
    "to_build_result",
]
