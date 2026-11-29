"""Build doctor / auditor for one declared user build (INT-05).

The doctor answers four deterministic questions about a build the user already
owns, instead of searching for a new one:

* **Overkill / deficit:** how much exact rotation damage exceeds (or misses) the
  declared target's health, or the exact requirement of a
  :class:`~lol_knowledge.optimizer.thresholds.ThresholdSpec` when one is given.
* **Penetration crossover:** whether the build carries percent armor/magic
  penetration for the declared target resistances, and how much the exact score
  would change by replacing one item with the best legal percent-penetration
  item of the catalog, compared with the best legal flat-penetration item.
* **Mana and survival bottleneck:** the exact repeated-rotation autonomy of
  :mod:`lol_knowledge.optimizer.resources`, the exact effective health against
  each damage type, and the declared incoming combo's survival when one exists.
* **Top one-item swaps:** every legal replacement of exactly one item that
  strictly improves the objective score, ranked deterministically.

Every quantity is exact :class:`fractions.Fraction` arithmetic and is
``Calculado`` under the assumptions written into ``notes``: the declared
rotation repeats against the declared target, no in-combat regeneration, shield
or heal from the enemy is modelled, and item legality comes from the published
item groups. A build that cannot be evaluated reports ``None`` and a
``Pendiente de verificación`` label instead of a guessed number. Verified and
pending replacements stay separated: pending swaps are never promoted above a
verified swap.

The modules of ``v1.5`` are independent of this auditor; the CLI and JSON
contract wiring lives in :mod:`lol_knowledge.optimizer.search` (Microtarea F).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..damage import DamageType, format_number
from ..defense import DefenseOutcome, evaluate_defense
from ..errors import KitError, RotationError, StatsError
from ..kit import Kit, load_kit
from ..objects.legality import ItemGroups, check_build, load_item_groups
from ..rotation import CritBase, RotationOutcome, Step, evaluate_rotation
from ..scenario import Target
from ..stats import (
    ChampionData,
    DerivedRecords,
    EffectiveHealth,
    ItemData,
    Label,
    StatSheet,
    effective_health,
    load_champion,
    load_issues,
    load_records,
    weakest,
)
from ..stats.issues import DataIssue
from .models import (
    DEFENSE_OBJECTIVES,
    DUEL_OBJECTIVES,
    OBJECTIVES,
    ROTATION_OBJECTIVES,
    BuildResult,
    CandidateItem,
    OptimizeConstraints,
)
from .resources import ResourceAutonomy, evaluate_resource_autonomy
from .search import (
    _BuildEvaluator,
    _steps_with_item_actives,
    default_champion_rotation,
    load_candidate_pool,
)
from .thresholds import ThresholdEvaluation, ThresholdSpec, evaluate_threshold

DEFAULT_RANKS: Mapping[str, int] = {"Q": 5, "W": 5, "E": 5, "R": 3}
TOP_SWAPS = 3

PERCENT_PENETRATION_STATS: Mapping[DamageType, tuple[str, ...]] = {
    DamageType.PHYSICAL: ("armor_penetration_percent", "bonus_armor_penetration_percent"),
    DamageType.MAGIC: ("magic_penetration_percent",),
}
FLAT_PENETRATION_STATS: Mapping[DamageType, tuple[str, ...]] = {
    DamageType.PHYSICAL: ("lethality",),
    DamageType.MAGIC: ("magic_penetration_flat",),
}
DAMAGE_TYPE_NAMES: Mapping[DamageType, str] = {
    DamageType.PHYSICAL: "physical",
    DamageType.MAGIC: "magic",
    DamageType.TRUE: "true",
}

OVERKILL_ASSUMPTION = (
    "assumption: rotation damage is compared with the declared target's "
    "maximum health; enemy regeneration, shields and heals are not modelled"
)
SURVIVAL_ASSUMPTION = (
    "assumption: effective health and survival use the declared incoming combo "
    "only; no unlisted damage source is assumed"
)
SWAP_ASSUMPTION = (
    "assumption: a one-item swap keeps the declared rotation, level and target, "
    "and is legal under the published item groups and the declared budget"
)


@dataclass(frozen=True)
class OverkillDiagnosis:
    """Exact rotation damage against the target health or a declared threshold."""

    damage: Fraction | None
    target_hp: Fraction | None
    required_damage: Fraction | None
    surplus: Fraction | None
    deficit: Fraction | None
    threshold_met: bool | None
    label: Label
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class PenetrationDiagnosis:
    """Percent vs flat penetration crossover for the declared target."""

    damage_type: str | None
    target_resist: Fraction | None
    has_percent_penetration: bool
    percent_item: str | None
    percent_delta_score: Fraction | None
    flat_item: str | None
    flat_delta_score: Fraction | None
    recommendation: str
    label: Label
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ResourceDiagnosis:
    """Mana autonomy, effective health and survival of the current build."""

    evaluated: bool
    applicable: bool
    resource_kind: str
    resource_name: str
    sustainable: bool | None
    max_pool: Fraction | None
    cost_per_cycle: Fraction | None
    net_mana_per_cycle: Fraction | None
    cycles_until_oom: Fraction | None
    combat_seconds_until_oom: Fraction | None
    ehp_physical: Fraction | None
    ehp_magic: Fraction | None
    ehp_mixed: Fraction | None
    time_to_die: Fraction | None
    survived: bool | None
    bottleneck: str | None
    label: Label
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SwapRecommendation:
    """One legal one-item replacement that strictly improves the exact score."""

    removed_item: str
    added_item: str
    delta_score: Fraction
    delta_gold: int
    new_label: Label
    explanation: str


@dataclass(frozen=True)
class BuildDiagnosis:
    """Complete deterministic audit of one declared build (INT-05)."""

    champion: str
    level: int
    objective: str
    items: tuple[str, ...]
    item_names: tuple[str, ...]
    legal: bool
    violations: tuple[str, ...]
    score: Fraction
    label: Label
    overkill: OverkillDiagnosis
    penetration: PenetrationDiagnosis
    resource: ResourceDiagnosis
    swaps: tuple[SwapRecommendation, ...]
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class _RotationContext:
    """Exact sheet and rotation outcome of one item set."""

    sheet: StatSheet
    outcome: RotationOutcome | None


@dataclass(frozen=True)
class _SwapOption:
    """One evaluated legal one-item replacement, before ranking."""

    removed_item: str
    added_item: str
    removed_name: str
    added_name: str
    delta_score: Fraction
    delta_gold: int
    build: BuildResult

    @property
    def verified(self) -> bool:
        return self.build.label is not Label.PENDING


def diagnose_build(
    root: Path,
    champion: str,
    level: int,
    items: Sequence[str],
    objective: str = "rotation_damage",
    *,
    target: Target | None = None,
    threshold: ThresholdSpec | None = None,
    constraints: OptimizeConstraints | None = None,
    assumptions: Mapping[str, object] | None = None,
    inputs: Mapping[str, Any] | None = None,
    issues: Sequence[DataIssue] = (),
    derived: DerivedRecords | None = None,
    kit: Kit | None = None,
    ranks: Mapping[str, int] | None = None,
    steps: Sequence[Step] = (),
    crit_base: CritBase | None = None,
    holder_range: str | None = None,
    timeline: bool = True,
) -> BuildDiagnosis:
    """Audit one declared build without searching a new one (INT-05).

    ``items`` is the user's current inventory, ``objective`` the exact score the
    swaps are ranked by, ``target`` the declared enemy, ``threshold`` an optional
    satisficing requirement and ``constraints`` the legality and budget limits.
    A build outside the catalog or illegal under the item groups is reported as
    such; it is never silently repaired or replaced.
    """
    if objective not in OBJECTIVES:
        raise StatsError(f"objective must be one of {sorted(OBJECTIVES)}, got {objective!r}")
    if objective in (DEFENSE_OBJECTIVES | DUEL_OBJECTIVES):
        raise StatsError(
            f"objective {objective!r} is not available in the build doctor: it needs an "
            "incoming sequence or duel opponent the audit does not declare; use a rotation, "
            "effective-health, move_speed or ability_haste objective"
        )
    if objective in ROTATION_OBJECTIVES and target is None:
        raise StatsError(
            f"objective {objective!r} requires a declared target so the rotation damage can be "
            "measured exactly"
        )
    if level < 1:
        raise StatsError(f"level must be >= 1, got {level}")
    item_groups = load_item_groups(root)
    if item_groups is None:
        raise StatsError("item group data is missing: run the snapshot update first")
    champion_data = load_champion(root, champion)
    if derived is None:
        derived = load_records(root)
    if not issues:
        issues = load_issues(root)
    constraints = constraints or OptimizeConstraints()
    ranks = dict(ranks) if ranks is not None else dict(DEFAULT_RANKS)
    pool = load_candidate_pool(root, item_groups, champion_id=champion_data.id)
    if kit is None:
        kit = _load_kit(root, champion_data.id)
    if kit is not None and not steps:
        steps = default_champion_rotation(kit, ranks)
    declared = tuple(str(item_id) for item_id in items)
    notes: list[str] = [
        "calculated: every diagnostic below is exact Fraction arithmetic over the declared "
        "rotation, target, threshold and item legality",
        OVERKILL_ASSUMPTION,
        SWAP_ASSUMPTION,
    ]

    legality = check_build(
        declared, item_groups, patch=champion_data.patch, champion=champion_data.id
    )
    violations = [violation.message for violation in legality.violations]
    missing = sorted({item_id for item_id in declared if item_id not in pool})
    if missing:
        violations.append(f"items missing from the catalog: {missing}")
    legal = legality.legal and not missing
    notes.extend(legality.notes)

    evaluator = _BuildEvaluator(
        objective=objective,
        champion=champion_data,
        level=level,
        pool=pool,
        item_groups=item_groups,
        issues=issues,
        derived=derived,
        assumptions=assumptions,
        inputs=inputs or {},
        kit=kit,
        ranks=ranks,
        target=target,
        steps=steps,
        crit_base=crit_base,
        holder_range=holder_range,
        timeline=timeline,
        target_count=1,
        incoming_hits=(),
        incoming_hits_for_sheet=None,
        runes=(),
        shards=(),
        rune_data=None,
        constraints=constraints,
    )
    base = None if missing else evaluator.evaluate(declared)
    if base is None:
        base_label = Label.PENDING
        base_score = Fraction(0)
        if declared and not missing:
            notes.append(
                "the evaluator rejected the declared build, so the exact score is unavailable"
            )
    else:
        base_label = base.label
        base_score = base.score
    item_names = _item_names(pool, declared)
    context = (
        None
        if base is None or kit is None or target is None or not steps
        else _rotation_context(evaluator, base.items)
    )
    if context is not None and context.outcome is None:
        notes.append("the declared rotation could not be evaluated against the target")

    overkill = _overkill_diagnosis(evaluator, base, context, target, threshold, base_label)
    swap_options = (
        ()
        if base is None or not legal or not declared
        else _swap_options(evaluator, base, item_groups, champion_data, constraints)
    )
    penetration = _penetration_diagnosis(evaluator, base, context, target, swap_options, base_label)
    resource = _resource_diagnosis(evaluator, context, threshold, constraints, base_label)
    swaps = _top_swaps(swap_options)
    if not declared:
        notes.append("empty build: there is no item to remove, so no one-item swap exists")
    if any(option.build.label is Label.PENDING for option in swap_options) and swaps:
        notes.append(
            "verified and pending swaps stay separated: a pending replacement is never "
            "ranked above a verified one, and its label is reported explicitly"
        )
    labels = [base_label, overkill.label, penetration.label, resource.label]
    labels.extend(swap.new_label for swap in swaps)
    label = weakest(labels)
    return BuildDiagnosis(
        champion=champion_data.id,
        level=level,
        objective=objective,
        items=declared,
        item_names=item_names,
        legal=legal,
        violations=tuple(violations),
        score=base_score,
        label=label,
        overkill=overkill,
        penetration=penetration,
        resource=resource,
        swaps=swaps,
        notes=tuple(dict.fromkeys(notes)),
    )


def _load_kit(root: Path, champion_id: str) -> Kit | None:
    """Load the champion kit, or ``None`` when the published kit is missing."""
    try:
        return load_kit(root, champion_id)
    except KitError, StatsError, FileNotFoundError:
        return None


def _item_names(pool: Mapping[str, CandidateItem], item_ids: Sequence[str]) -> tuple[str, ...]:
    return tuple(pool[item_id].item.name if item_id in pool else item_id for item_id in item_ids)


def _items_data(evaluator: _BuildEvaluator, item_ids: Sequence[str]) -> tuple[ItemData, ...]:
    return tuple(evaluator.pool[item_id].item for item_id in sorted(item_ids, key=int))


def _rotation_context(evaluator: _BuildEvaluator, item_ids: Sequence[str]) -> _RotationContext:
    """Exact sheet plus rotation outcome, mirroring the evaluator's own inputs."""
    items = _items_data(evaluator, item_ids)
    sheet = evaluator._make_sheet(items)
    assert evaluator.kit is not None  # callers guard the kit
    assert evaluator.target is not None  # callers guard the target
    eval_steps = (
        _steps_with_item_actives(evaluator.steps, sheet.items, timeline=evaluator.timeline)
        if evaluator.constraints.use_item_actives
        else evaluator.steps
    )
    try:
        outcome = evaluate_rotation(
            evaluator.kit,
            sheet,
            evaluator.ranks,
            evaluator.target,
            eval_steps,
            evaluator.crit_base,
            holder_range=evaluator.holder_range,
            inputs=evaluator.inputs,
            timeline=evaluator.timeline,
            runes=evaluator.runes,
            rune_data=evaluator.rune_data,
            ap_weight=evaluator.ap_weight,
            target_count=evaluator.target_count,
            summoners=evaluator.summoners,
            summoner_data=evaluator.summoner_data,
            crit_mode=evaluator.constraints.crit_mode,
        )
    except RotationError, KitError, StatsError:
        outcome = None
    return _RotationContext(sheet=sheet, outcome=outcome)


def _overkill_diagnosis(
    evaluator: _BuildEvaluator,
    base: BuildResult | None,
    context: _RotationContext | None,
    target: Target | None,
    threshold: ThresholdSpec | None,
    base_label: Label,
) -> OverkillDiagnosis:
    """Exact damage surplus or deficit against the target or declared threshold."""
    damage = None if context is None or context.outcome is None else context.outcome.total
    target_hp = None if target is None else target.stats.get("max_health")
    if threshold is not None and threshold.target_hp is not None:
        target_hp = threshold.target_hp
    required = threshold.required_damage if threshold is not None else target_hp
    label = base_label
    notes: list[str] = []
    threshold_eval = _threshold_evaluation(evaluator, threshold, base)
    if threshold_eval is not None:
        if threshold_eval.deficits:
            missing = ", ".join(
                f"{name} {format_number(value)}"
                for name, value in sorted(threshold_eval.deficits.items())
            )
            notes.append(f"exact threshold deficit: {missing}")
        notes.extend(threshold_eval.notes)
    if damage is None:
        return OverkillDiagnosis(
            damage=None,
            target_hp=target_hp,
            required_damage=required,
            surplus=None,
            deficit=None,
            threshold_met=None,
            label=weakest((base_label, Label.PENDING)),
            notes=tuple(
                dict.fromkeys(
                    (
                        *notes,
                        "the rotation damage is unavailable, so overkill cannot be certified",
                    )
                )
            ),
        )
    surplus = None if target_hp is None else damage - target_hp
    if threshold_eval is not None:
        met = threshold_eval.threshold_met
        deficit = threshold_eval.total_deficit
        label = weakest((base_label, threshold_eval.label))
    elif required is not None:
        gap = required - damage
        met = gap <= 0
        deficit = gap if gap > 0 else Fraction(0)
    else:
        met = None
        deficit = None
        notes.append("no target health or threshold was declared, so no deficit is computed")
    if surplus is not None:
        state = "overkill" if surplus > 0 else "no overkill"
        notes.append(
            f"calculated: {format_number(damage)} rotation damage vs "
            f"{format_number(target_hp)} target HP gives {format_number(surplus)} "
            f"{state} before any declared margin"
        )
    return OverkillDiagnosis(
        damage=damage,
        target_hp=target_hp,
        required_damage=required,
        surplus=surplus,
        deficit=deficit,
        threshold_met=met,
        label=label,
        notes=tuple(dict.fromkeys(notes)),
    )


def _threshold_evaluation(
    evaluator: _BuildEvaluator,
    threshold: ThresholdSpec | None,
    base: BuildResult | None,
) -> ThresholdEvaluation | None:
    """The authoritative threshold verdict, or ``None`` when it cannot be computed."""
    if threshold is None or base is None:
        return None
    try:
        return evaluate_threshold(evaluator, base.items, threshold)
    except StatsError, RotationError, KitError:
        return None


def _swap_options(
    evaluator: _BuildEvaluator,
    base: BuildResult,
    item_groups: ItemGroups,
    champion: ChampionData,
    constraints: OptimizeConstraints,
) -> tuple[_SwapOption, ...]:
    """Every legal one-item replacement, evaluated exactly and deduplicated."""
    original = base.items
    gold_by_id = {item_id: evaluator.pool[item_id].gold for item_id in original}
    base_gold = sum(gold_by_id.values())
    seen: set[tuple[str, ...]] = set()
    options: list[_SwapOption] = []
    for index, removed_id in enumerate(original):
        if removed_id in constraints.required_items:
            continue
        remaining = original[:index] + original[index + 1 :]
        for candidate in sorted(evaluator.pool.values(), key=lambda item: int(item.item.id)):
            added_id = candidate.item.id
            if added_id in remaining or added_id == removed_id:
                continue
            if constraints.tier == "completed" and not candidate.is_completed:
                continue
            if constraints.only_verified and not candidate.verified_clean:
                continue
            if added_id in constraints.forbidden_items:
                continue
            new_gold = base_gold - gold_by_id[removed_id] + candidate.gold
            if constraints.budget is not None and new_gold > constraints.budget:
                continue
            new_ids = tuple(sorted((*remaining, added_id), key=int))
            if new_ids in seen:
                continue
            seen.add(new_ids)
            report = check_build(new_ids, item_groups, patch=champion.patch, champion=champion.id)
            if not report.legal:
                continue
            result = evaluator.evaluate(new_ids)
            if result is None:
                continue
            options.append(
                _SwapOption(
                    removed_item=removed_id,
                    added_item=added_id,
                    removed_name=evaluator.pool[removed_id].item.name,
                    added_name=candidate.item.name,
                    delta_score=result.score - base.score,
                    delta_gold=result.total_gold - base.total_gold,
                    build=result,
                )
            )
    return tuple(sorted(options, key=_option_key))


def _option_key(option: _SwapOption) -> tuple[int, Fraction, int, int, int]:
    """Deterministic rank: verified first, then the exact score gain."""
    return (
        0 if option.verified else 1,
        -option.delta_score,
        option.delta_gold,
        int(option.added_item),
        int(option.removed_item),
    )


def _top_swaps(options: Sequence[_SwapOption]) -> tuple[SwapRecommendation, ...]:
    """Up to three strictly improving swaps, verified before pending."""
    positive = [option for option in options if option.delta_score > 0]
    if not positive:
        return ()
    verified = [option for option in positive if option.verified]
    chosen = verified if verified else positive
    return tuple(_recommendation(option) for option in chosen[:TOP_SWAPS])


def _recommendation(option: _SwapOption) -> SwapRecommendation:
    """Build a concise exact recommendation from one ranked swap option."""
    explanation = (
        f"replace {option.removed_name} ({option.removed_item}) with "
        f"{option.added_name} ({option.added_item}): exact score change "
        f"{format_number(option.delta_score)}, gold change {option.delta_gold:+d}, "
        f"label {option.build.label.value}"
    )
    return SwapRecommendation(
        removed_item=option.removed_item,
        added_item=option.added_item,
        delta_score=option.delta_score,
        delta_gold=option.delta_gold,
        new_label=option.build.label,
        explanation=explanation,
    )


def _damage_split(outcome: RotationOutcome) -> dict[DamageType, Fraction]:
    """Exact post-mitigation damage dealt by damage type."""
    split = {damage_type: Fraction(0) for damage_type in DamageType}
    for step in outcome.steps:
        for part in step.parts:
            split[part.damage_type] += part.damage
    return split


def _dominant_damage_type(
    outcome: RotationOutcome | None, items: Sequence[ItemData]
) -> DamageType | None:
    """The damage type the build actually deals most of, exactly."""
    if outcome is not None:
        split = _damage_split(outcome)
        physical = split[DamageType.PHYSICAL]
        magic = split[DamageType.MAGIC]
        if physical or magic:
            return DamageType.PHYSICAL if physical >= magic else DamageType.MAGIC
    attack_damage = sum(
        (stat.value for item in items for stat in item.stats if stat.stat == "attack_damage"),
        start=Fraction(0),
    )
    ability_power = sum(
        (stat.value for item in items for stat in item.stats if stat.stat == "ability_power"),
        start=Fraction(0),
    )
    if not attack_damage and not ability_power:
        return None
    return DamageType.PHYSICAL if attack_damage >= ability_power else DamageType.MAGIC


def _stat_total(items: Sequence[ItemData], names: Sequence[str]) -> Fraction:
    return sum(
        (stat.value for item in items for stat in item.stats if stat.stat in names),
        start=Fraction(0),
    )


def _penetration_diagnosis(
    evaluator: _BuildEvaluator,
    base: BuildResult | None,
    context: _RotationContext | None,
    target: Target | None,
    options: Sequence[_SwapOption],
    base_label: Label,
) -> PenetrationDiagnosis:
    """Percent versus flat penetration crossover at the declared resistances."""
    items = () if base is None else _items_data(evaluator, base.items)
    damage_type = _dominant_damage_type(None if context is None else context.outcome, items)
    percent_names = () if damage_type is None else PERCENT_PENETRATION_STATS[damage_type]
    flat_names = () if damage_type is None else FLAT_PENETRATION_STATS[damage_type]
    has_percent = bool(percent_names) and _stat_total(items, percent_names) > 0
    target_resist: Fraction | None = None
    if target is not None and damage_type is not None:
        target_resist = target.armor if damage_type is DamageType.PHYSICAL else target.magic_resist
    percent_option = _best_penetration_option(evaluator, options, percent_names)
    flat_option = _best_penetration_option(evaluator, options, flat_names)
    notes: list[str] = []
    recommendation = "none"
    if target is None:
        recommendation = "no_declared_target"
        notes.append("no target was declared, so target resistances are unknown")
    elif damage_type is None:
        recommendation = "no_damage_type"
        notes.append("the build deals no modelled damage, so penetration has no baseline")
    elif has_percent:
        recommendation = "already_has_percent_penetration"
        assert target_resist is not None  # guaranteed by the damage type above
        notes.append(
            f"the build already carries {_damage_type_name(damage_type)} percent penetration "
            f"against {format_number(target_resist)} target resistance"
        )
    elif percent_option is None:
        recommendation = "no_legal_percent_item"
        notes.append("no legal one-item percent-penetration replacement fits the build")
    elif flat_option is not None and flat_option.delta_score > percent_option.delta_score:
        recommendation = "flat_penetration_is_better"
    else:
        recommendation = "percent_penetration_is_better"
    if percent_option is not None:
        notes.append(
            f"best legal percent replacement {percent_option.added_item} changes the exact "
            f"score by {format_number(percent_option.delta_score)}"
        )
    if flat_option is not None:
        notes.append(
            f"best legal flat replacement {flat_option.added_item} changes the exact score "
            f"by {format_number(flat_option.delta_score)}"
        )
    if percent_option is not None and flat_option is not None:
        notes.append(
            "calculated: the percent-versus-flat crossover is decided by the exact score "
            "delta against the declared target resistances, never by an item rule"
        )
    return PenetrationDiagnosis(
        damage_type=None if damage_type is None else _damage_type_name(damage_type),
        target_resist=target_resist,
        has_percent_penetration=has_percent,
        percent_item=None if percent_option is None else percent_option.added_item,
        percent_delta_score=None if percent_option is None else percent_option.delta_score,
        flat_item=None if flat_option is None else flat_option.added_item,
        flat_delta_score=None if flat_option is None else flat_option.delta_score,
        recommendation=recommendation,
        label=base_label if target_resist is not None else weakest((base_label, Label.PENDING)),
        notes=tuple(dict.fromkeys(notes)),
    )


def _best_penetration_option(
    evaluator: _BuildEvaluator,
    options: Sequence[_SwapOption],
    stat_names: Sequence[str],
) -> _SwapOption | None:
    if not stat_names:
        return None
    eligible = [
        option
        for option in options
        if any(
            stat.stat in stat_names and stat.value > 0
            for stat in evaluator.pool[option.added_item].item.stats
        )
    ]
    if not eligible:
        return None
    return min(
        eligible,
        key=lambda option: (
            0 if option.verified else 1,
            -option.delta_score,
            option.delta_gold,
            int(option.added_item),
            int(option.removed_item),
        ),
    )


def _damage_type_name(damage_type: DamageType) -> str:
    return DAMAGE_TYPE_NAMES[damage_type]


def _resource_diagnosis(
    evaluator: _BuildEvaluator,
    context: _RotationContext | None,
    threshold: ThresholdSpec | None,
    constraints: OptimizeConstraints,
    base_label: Label,
) -> ResourceDiagnosis:
    """Mana autonomy, effective health and declared-combo survival."""
    if context is None:
        return _unavailable_resource(base_label, "the build could not be measured")
    sheet = context.sheet
    outcome = context.outcome
    notes: list[str] = [SURVIVAL_ASSUMPTION]
    autonomy = _autonomy(evaluator, sheet, outcome)
    if autonomy is None:
        notes.append("mana autonomy is unavailable for this rotation")
    else:
        notes.extend(autonomy.notes)
    ehp_physical, ehp_magic, ehp_mixed = _effective_health(sheet, constraints)
    defense = _defense_outcome(evaluator, sheet, threshold)
    if defense is None:
        notes.append(
            "no declared incoming combo was evaluated: survival is reported as unavailable, "
            "not assumed"
        )
    bottleneck = _bottleneck(autonomy, defense, threshold)
    if bottleneck is not None:
        notes.append(f"bottleneck: {bottleneck}")
    label = weakest(
        (
            base_label,
            autonomy.label if autonomy is not None else Label.PENDING,
            ehp_physical.label,
            ehp_magic.label,
        )
    )
    return ResourceDiagnosis(
        evaluated=True,
        applicable=autonomy.applicable if autonomy is not None else False,
        resource_kind=autonomy.kind if autonomy is not None else "unknown",
        resource_name=autonomy.resource_name if autonomy is not None else "unknown",
        sustainable=autonomy.sustainable if autonomy is not None else None,
        max_pool=autonomy.max_pool if autonomy is not None else None,
        cost_per_cycle=autonomy.cost_per_cycle if autonomy is not None else None,
        net_mana_per_cycle=autonomy.net_mana_per_cycle if autonomy is not None else None,
        cycles_until_oom=autonomy.cycles_until_oom if autonomy is not None else None,
        combat_seconds_until_oom=(
            autonomy.combat_seconds_until_oom if autonomy is not None else None
        ),
        ehp_physical=ehp_physical.value,
        ehp_magic=ehp_magic.value,
        ehp_mixed=ehp_mixed,
        time_to_die=None if defense is None else defense.time_to_die,
        survived=None if defense is None else defense.survived,
        bottleneck=bottleneck,
        label=label,
        notes=tuple(dict.fromkeys(notes)),
    )


def _unavailable_resource(label: Label, reason: str) -> ResourceDiagnosis:
    return ResourceDiagnosis(
        evaluated=False,
        applicable=False,
        resource_kind="unknown",
        resource_name="unknown",
        sustainable=None,
        max_pool=None,
        cost_per_cycle=None,
        net_mana_per_cycle=None,
        cycles_until_oom=None,
        combat_seconds_until_oom=None,
        ehp_physical=None,
        ehp_magic=None,
        ehp_mixed=None,
        time_to_die=None,
        survived=None,
        bottleneck=None,
        label=weakest((label, Label.PENDING)),
        notes=(reason, "pending verification: no number is reported without exact inputs"),
    )


def _autonomy(
    evaluator: _BuildEvaluator,
    sheet: StatSheet,
    outcome: RotationOutcome | None,
) -> ResourceAutonomy | None:
    if outcome is None or evaluator.kit is None:
        return None
    try:
        return evaluate_resource_autonomy(
            sheet, outcome, evaluator.champion, evaluator.kit, evaluator.ranks
        )
    except StatsError, RotationError, KitError:
        return None


def _effective_health(
    sheet: StatSheet, constraints: OptimizeConstraints
) -> tuple[EffectiveHealth, EffectiveHealth, Fraction | None]:
    physical = effective_health(sheet, DamageType.PHYSICAL)
    magic = effective_health(sheet, DamageType.MAGIC)
    mixed: Fraction | None = None
    if physical.value is not None and magic.value is not None:
        weight_physical = constraints.damage_mix_physical
        weight_magic = 1 - weight_physical
        if weight_physical == 1:
            mixed = physical.value
        elif weight_magic == 1:
            mixed = magic.value
        else:
            mixed = Fraction(1) / (weight_physical / physical.value + weight_magic / magic.value)
    return physical, magic, mixed


def _defense_outcome(
    evaluator: _BuildEvaluator,
    sheet: StatSheet,
    threshold: ThresholdSpec | None,
) -> DefenseOutcome | None:
    hits = tuple(threshold.incoming_hits) if threshold is not None else ()
    if not hits:
        hits = tuple(evaluator.incoming_hits)
    if not hits and evaluator.incoming_hits_for_sheet is not None:
        hits = tuple(evaluator.incoming_hits_for_sheet(sheet))
    if not hits:
        return None
    try:
        return evaluate_defense(
            sheet,
            hits,
            runes=evaluator.runes,
            rune_data=evaluator.rune_data,
            inputs=evaluator.inputs,
            timeline=evaluator.timeline,
            kit=evaluator.kit,
            summoners=evaluator.summoners,
            summoner_data=evaluator.summoner_data,
            defender_casts=evaluator.defender_casts,
            defender_ranks=evaluator.ranks,
        )
    except StatsError, RotationError, KitError:
        return None


def _bottleneck(
    autonomy: ResourceAutonomy | None,
    defense: DefenseOutcome | None,
    threshold: ThresholdSpec | None,
) -> str | None:
    """The first exact deficit that would change the build's combat plan."""
    if autonomy is not None and autonomy.applicable and autonomy.sustainable is False:
        cycles = (
            "an unknown number of"
            if autonomy.cycles_until_oom is None
            else format_number(autonomy.cycles_until_oom)
        )
        return (
            f"the rotation drains the {autonomy.resource_name} pool: {cycles} sustainable "
            "cycles before going out of mana"
        )
    if defense is not None and defense.survived is False:
        return "the declared incoming combo is lethal for this build"
    if (
        threshold is not None
        and threshold.min_survival_seconds is not None
        and defense is not None
        and defense.time_to_die is not None
        and defense.time_to_die < threshold.min_survival_seconds
    ):
        missing = threshold.min_survival_seconds - defense.time_to_die
        return (
            f"survival is {format_number(missing)} s short of the declared "
            f"{format_number(threshold.min_survival_seconds)} s window"
        )
    return None


__all__ = [
    "DEFAULT_RANKS",
    "BuildDiagnosis",
    "OverkillDiagnosis",
    "PenetrationDiagnosis",
    "ResourceDiagnosis",
    "SwapRecommendation",
    "TOP_SWAPS",
    "diagnose_build",
]
