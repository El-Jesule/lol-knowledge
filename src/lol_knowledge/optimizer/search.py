"""Deterministic pruned search over legal League of Legends builds (OPT-01..OPT-03)."""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..damage import DamageType, to_fraction
from ..defense import IncomingHit, evaluate_defense
from ..duel import (
    DEFAULT_DUEL_MAX_DURATION,
    DEFAULT_DUEL_MODE,
    DEFAULT_DUEL_TIE_BREAK,
    DEFAULT_PRIORITY_SLOTS,
    DuelFighterSpec,
    evaluate_duel,
)
from ..errors import KitError, RotationError, StatsError
from ..formula import ABILITY_OPS, FormulaError, evaluate_formula
from ..kit import Kit, load_kit
from ..loadout import resolve_crit_base
from ..objects.legality import INVENTORY_SLOTS, ItemGroups, check_build, load_item_groups
from ..passives import sheet_passive_effects
from ..rotation import (
    ACTIVE_COMBAT_KINDS,
    CRIT_MODES,
    DAMAGE_KINDS,
    CritBase,
    RotationOutcome,
    Step,
    evaluate_rotation,
)
from ..runes import (
    RuneData,
    adaptive_stat,
    check_page,
    combat_rune_notes,
    load_runes,
    minor_rune_effects,
    needs_adaptive_stat,
    shard_contributions,
)
from ..scenario import Target, target_from_values
from ..stats import (
    STATS,
    ChampionData,
    DerivedRecords,
    ItemData,
    Label,
    StatSheet,
    build_stat_sheet,
    effective_health,
    weakest,
)
from ..stats.issues import DataIssue
from ..stats.sheet import MANA_RESOURCE, sheet_effect_reason
from ..summoners import (
    SummonerSpellData,
    SummonerSpellSpec,
    load_summoner_spells,
    resolve_loadout,
    summoner_sheet_effects,
)
from ..survival import scale_healing, scale_shield
from ..upgrades import (
    UpgradeEffect,
    eligible_ornn_items,
    elixir_contributions,
    ornn_eligible_stats,
    ornn_upgrade_contributions,
)
from .curve import (
    BackSmoothness,
    PowerCurveScore,
    curve_rank_key,
    evaluate_back_smoothness,
    evaluate_power_curve,
)
from .identity import VALID_PROFILES
from .models import (
    DEFENSE_OBJECTIVES,
    DUEL_OBJECTIVES,
    EHP_OBJECTIVES,
    OBJECTIVES,
    ROTATION_OBJECTIVES,
    TIERS,
    BuildResult,
    CandidateItem,
    GoldCheckpointResult,
    OptimizeConstraints,
    OptimizeOutcome,
    PurchaseStep,
    SearchStats,
)
from .parallel import ParallelEvaluator, evaluate_many
from .resources import ResourceAutonomy, check_min_cycles, evaluate_resource_autonomy

# Minimum gold for a non-boots item to count as "completed" when it has no upgrades in catalog.
COMPLETED_MIN_GOLD = 800
# Heal & shield power items preserved in subpool for shield_and_heal_output (OPT-07).
_HSP_SYNERGY_ITEMS = frozenset({"2526", "3107", "3222", "3504", "6616", "6621"})
# Synergy items kept in the pruned pool even when their standalone 1-item delta is modest.
SYNERGY_ITEMS = frozenset(
    {
        "3046",
        "3085",
        "3094",
        "3087",
        "3032",
        "3508",
        "3031",
        "3089",
        "3036",
        "3033",
        "3135",
        "3137",
        "4645",
        "3124",
    }
)
_ADAPTIVE_CROSS_CHAMPIONS = frozenset(
    {"Zeri", "Yasuo", "Yone", "Hecarim", "Jhin", "Vladimir", "Pyke", "Rammus"}
)
_ADAPTIVE_SPECIAL_ITEMS = frozenset(
    {
        "3041",
        "1082",
        "6657",
        "2501",
        "2139",
        "2140",
        "3003",
        "3004",
        "3119",
        "3040",
        "3042",
        "3121",
        "2530",
    }
)
_ADAPTIVE_TOUCHED_STATS = frozenset({"attack_damage", "ability_power", "adaptive_force"})


def default_champion_rotation(kit: Kit, ranks: Mapping[str, int]) -> tuple[Step, ...]:
    """Synthesize a deterministic standard rotation when ``--steps`` is omitted (OPT-05).

    Uses each learned Q/W/E/R ability (priority R, Q, W, E) that has at least one
    non-recast damage case, interleaved with basic attacks so Spellblade, on-hit
    effects, and ``dps`` (duration > 0 s) evaluate cleanly without hand-written steps.
    """
    learned_slots: list[tuple[str, str | None]] = []
    for slot in ("R", "Q", "W", "E"):
        rank = ranks.get(slot, 0)
        ab = kit.abilities.get(slot)
        if rank < 1 or ab is None or not ab.cases:
            continue
        non_recast = [c for c in ab.cases if not c.recast]
        if not non_recast:
            continue
        case_id = non_recast[0].id if len(ab.cases) > 1 else None
        learned_slots.append((slot, case_id))
    if not learned_slots:
        return (Step("attack"), Step("attack"), Step("attack"))
    out: list[Step] = [Step("attack")]
    for slot, case_id in learned_slots:
        text = f"{slot}.{case_id}" if case_id is not None else slot
        out.append(Step(text, slot=slot, case=case_id))
        out.append(Step("attack"))
    return tuple(out)


def _has_excluded_defensive_effect(item: ItemData) -> bool:
    """Whether ``item`` has an excluded defensive passive not yet modelled in ``defense.py``."""
    for effect in item.effects:
        if effect.get("model_status") == "evaluable":
            continue
        trigger = (effect.get("trigger") or {}).get("event")
        if trigger in {"taking_damage", "taking_attack"}:
            return True
    return False


# Component kinds on reactive defensive triggers not reflected in static t=0 EHP.
_COMBAT_ONLY_EHP_KINDS = frozenset({"stat_modifier", "damage_stagger", "healing"})


def _has_unmodelled_ehp_effect(item: ItemData) -> bool:
    """Whether ``item`` has defensive triggers that static EHP (HP * (1 + Res/100)) omits."""
    if _has_excluded_defensive_effect(item):
        return True
    for effect in item.effects:
        trigger = (effect.get("trigger") or {}).get("event")
        if trigger not in {"taking_damage", "taking_attack"}:
            continue
        for comp in effect.get("components") or ():
            kind = comp.get("kind")
            if kind in _COMBAT_ONLY_EHP_KINDS:
                return True
            if kind == "damage_modifier" and (
                comp.get("mode") == "flat" or effect.get("duration_seconds") is not None
            ):
                return True
    return False


def _is_verified_clean(item: ItemData) -> bool:
    """Whether ``item`` has complete effect review and no pending/excluded combat components."""
    if item.effect_review != "complete":
        return False
    if any(stat.label is Label.PENDING for stat in item.stats):
        return False
    for effect in item.effects:
        if effect.get("model_status") == "evaluable":
            continue
        components = effect.get("components") or ()
        if any(comp.get("kind") in DAMAGE_KINDS for comp in components):
            return False
    return True


def _steps_with_item_actives(
    base_steps: Sequence[Step], items: Sequence[ItemData], *, timeline: bool
) -> tuple[Step, ...]:
    """Weave equipped items' evaluable combat actives into ``base_steps`` once each."""
    already = {step.item_id for step in base_steps if step.item_id is not None}
    prefix: list[Step] = []
    suffix: list[Step] = []
    empowers: list[Step] = []
    for item in items:
        if item.id in already:
            continue
        active_effects = [
            eff
            for eff in item.effects
            if eff.get("kind") == "active" and eff.get("model_status") == "evaluable"
        ]
        if not active_effects:
            continue
        comp_kinds = {
            str(comp.get("kind"))
            for eff in active_effects
            for comp in (eff.get("components") or ())
        }
        if not (comp_kinds & ACTIVE_COMBAT_KINDS):
            continue
        step = Step(f"item:{item.id}", item_id=item.id)
        if any(eff.get("empowers_next_attack") for eff in active_effects):
            empowers.append(step)
        elif comp_kinds & {"damage", "healing", "shield"}:
            suffix.append(step)
        elif timeline:
            prefix.append(step)
    result = [*prefix, *base_steps]
    if empowers:
        attack_indices = [
            idx
            for idx, s in enumerate(result)
            if s.slot is None and s.item_id is None and s.summoner_id is None and s.wait is None
        ]
        if attack_indices:
            insert_at = attack_indices[-1]
            result[insert_at:insert_at] = empowers
    result.extend(suffix)
    return tuple(result)


def _has_spellblade(item: ItemData) -> bool:
    return any(
        (effect.get("trigger") or {}).get("event") == "spellblade" for effect in item.effects
    )


def load_candidate_pool(
    root: Path,
    item_groups: ItemGroups,
    *,
    champion_id: str,
) -> dict[str, CandidateItem]:
    """Load all 218 catalog items once and pre-index gold, tier, groups and legality."""
    from ..cache import DEFAULT_CACHE

    model = DEFAULT_CACHE.object_model_data(root)
    _, item_map = DEFAULT_CACHE.items_index(root)
    objects = model.get("objects") or []
    catalog_ids = {str(obj["id"]) for obj in objects}
    pool: dict[str, CandidateItem] = {}
    for obj in objects:
        item_id = str(obj["id"])
        item = item_map[item_id]
        gold = int((obj.get("gold") or {}).get("total", 0))
        recipe = obj.get("recipe") or {}
        builds_into = [str(x) for x in (recipe.get("builds_into") or ()) if str(x) in catalog_ids]
        depth = recipe.get("depth")
        limits = item_groups.items.get(item_id)
        groups = limits.groups if limits is not None else ()
        req_champ = limits.required_champion if limits is not None else None
        slot_pinned = any(item_groups.groups[g].slot is not None for g in groups)
        is_boots = item_groups.has_boots([item_id])
        # Completed = no catalog upgrade (and >= 800g) OR tier-2 boots (depth == 2).
        is_completed = (not builds_into and gold >= COMPLETED_MIN_GOLD) or (is_boots and depth == 2)
        if req_champ is not None and req_champ.lower() != champion_id.lower():
            continue
        pool[item_id] = CandidateItem(
            item=item,
            gold=gold,
            is_boots=is_boots,
            is_completed=is_completed,
            verified_clean=_is_verified_clean(item),
            has_spellblade=_has_spellblade(item),
            groups=groups,
            required_champion=req_champ,
            slot_pinned=slot_pinned,
        )
    return pool


def _validate_constraints(
    constraints: OptimizeConstraints,
    pool: Mapping[str, CandidateItem],
    item_groups: ItemGroups,
    champion: ChampionData,
) -> tuple[str, ...]:
    if not 1 <= constraints.slots <= INVENTORY_SLOTS:
        raise StatsError(f"slots must be between 1 and {INVENTORY_SLOTS}, got {constraints.slots}")
    if constraints.budget is not None and constraints.budget < 0:
        raise StatsError(f"budget must be >= 0, got {constraints.budget}")
    if constraints.tier not in TIERS:
        raise StatsError(f"tier must be one of {sorted(TIERS)}, got {constraints.tier!r}")
    if constraints.top < 1:
        raise StatsError(f"top must be >= 1, got {constraints.top}")
    if constraints.beam_width < 1:
        raise StatsError(f"beam_width must be >= 1, got {constraints.beam_width}")
    if not 0 <= constraints.damage_mix_physical <= 1:
        raise StatsError("damage_mix_physical must be between 0 and 1")
    if constraints.jobs != "auto" and (
        isinstance(constraints.jobs, bool)
        or not isinstance(constraints.jobs, int)
        or constraints.jobs < 1
    ):
        raise StatsError(f"jobs must be 'auto' or an int >= 1, got {constraints.jobs!r}")
    if constraints.profile != "auto" and constraints.profile not in VALID_PROFILES:
        raise StatsError(
            f"profile must be 'auto' or one of {sorted(VALID_PROFILES)}, "
            f"got {constraints.profile!r}"
        )
    unknown_stats = sorted((set(constraints.min_stats) | set(constraints.max_stats)) - set(STATS))
    if unknown_stats:
        raise StatsError(f"min_stats/max_stats contain unknown stat names: {unknown_stats}")
    if constraints.secondary_objective is not None and (
        constraints.secondary_objective not in OBJECTIVES
    ):
        raise StatsError(
            f"secondary_objective must be one of {sorted(OBJECTIVES)}, "
            f"got {constraints.secondary_objective!r}"
        )

    req = tuple(str(i) for i in constraints.required_items)
    forbid = {str(i) for i in constraints.forbidden_items}
    if len(set(req)) != len(req):
        raise StatsError("required_items cannot list the same item twice")
    overlap = sorted(set(req) & forbid)
    if overlap:
        raise StatsError(f"items cannot be both required and forbidden: {overlap}")
    missing = [i for i in req if i not in pool]
    if missing:
        raise StatsError(f"required items not available for {champion.id}: {missing}")
    if len(req) > constraints.slots:
        raise StatsError(f"required_items ({len(req)}) exceeds allowed slots ({constraints.slots})")
    if req:
        report = check_build(req, item_groups, patch=champion.patch, champion=champion.id)
        if not report.legal:
            problems = "; ".join(v.message for v in report.violations)
            raise StatsError(f"required_items are not a legal build: {problems}")
        if sum(1 for i in req if pool[i].has_spellblade) > 1:
            raise StatsError("required_items cannot include more than one Spellblade item")
    req_gold = sum(pool[i].gold for i in req)
    if constraints.budget is not None and req_gold > constraints.budget:
        raise StatsError(
            f"required_items cost {req_gold} gold, exceeding budget {constraints.budget}"
        )
    return tuple(sorted(req, key=lambda x: int(x)))


def _can_add(
    state: tuple[str, ...],
    candidate: CandidateItem,
    pool: Mapping[str, CandidateItem],
    item_groups: ItemGroups,
) -> bool:
    cid = candidate.item.id
    if cid in state:
        return False
    if candidate.has_spellblade and any(pool[existing].has_spellblade for existing in state):
        return False
    for group_key in candidate.groups:
        limit = item_groups.groups[group_key].max_ownable
        if limit is None:
            continue
        held = sum(1 for existing in state if group_key in pool[existing].groups)
        if held >= limit:
            return False
    return True


def _rank_key(build: BuildResult, objective: str) -> tuple[Any, ...]:
    """Deterministic ordering key: higher is better."""
    if objective in DEFENSE_OBJECTIVES:
        survived = 1 if build.metrics.get("survived") else 0
        return (
            survived,
            build.score,
            build.secondary_score,
            -build.total_gold,
            tuple(-int(i) for i in build.items),
        )
    return (
        build.score,
        build.secondary_score,
        -build.total_gold,
        tuple(-int(i) for i in build.items),
    )


def _threshold_distance(build: BuildResult, constraints: OptimizeConstraints) -> Fraction:
    """Exact ``Fraction`` normalized distance from a build to its min/max stat thresholds.

    Used only to guide intermediate beam/subpool ranking when ``min_stats`` or
    ``max_stats`` are set (OPT-07); final leaves are validated exactly in
    ``_BuildEvaluator._score``. Returns ``Fraction(0)`` when no threshold is configured.
    """
    if not constraints.min_stats and not constraints.max_stats:
        return Fraction(0)
    total = Fraction(0)
    one = Fraction(1)
    for name, minimum in constraints.min_stats.items():
        value = build.metrics.get(name)
        if value is None:
            total += one
            continue
        exact_val = value if isinstance(value, Fraction) else to_fraction(value, name)
        gap = minimum - exact_val
        if gap > 0:
            total += gap / max(one, abs(minimum))
    for name, maximum in constraints.max_stats.items():
        value = build.metrics.get(name)
        if value is None:
            total += one
            continue
        exact_val = value if isinstance(value, Fraction) else to_fraction(value, name)
        gap = exact_val - maximum
        if gap > 0:
            total += gap / max(one, abs(maximum))
    return total


class _BuildEvaluator:
    """Exact evaluator for any legal item combination under one objective."""

    def __init__(
        self,
        *,
        objective: str,
        champion: ChampionData,
        level: int,
        pool: Mapping[str, CandidateItem],
        item_groups: ItemGroups,
        issues: Sequence[DataIssue],
        derived: DerivedRecords | None,
        assumptions: Mapping[str, object] | None,
        inputs: Mapping[str, Any],
        kit: Kit | None,
        ranks: Mapping[str, int],
        target: Target | None,
        steps: Sequence[Step],
        crit_base: CritBase | None,
        holder_range: str | None,
        timeline: bool,
        target_count: int,
        incoming_hits: Sequence[IncomingHit],
        incoming_hits_for_sheet: Callable[[StatSheet], Sequence[IncomingHit]] | None,
        runes: Sequence[int],
        shards: Sequence[int],
        rune_data: RuneData | None,
        constraints: OptimizeConstraints,
        summoners: Sequence[str] = (),
        summoner_data: SummonerSpellData | None = None,
        defender_casts: Sequence[str] = (),
        duel_enemy: DuelFighterSpec | None = None,
        duel_mode: str = DEFAULT_DUEL_MODE,
        duel_tie_break: str = DEFAULT_DUEL_TIE_BREAK,
        duel_max_duration: Fraction = DEFAULT_DUEL_MAX_DURATION,
        duel_priority_slots: Sequence[str] = DEFAULT_PRIORITY_SLOTS,
    ) -> None:
        self.objective = objective
        self.champion = champion
        self.level = level
        self.pool = pool
        self.item_groups = item_groups
        self.issues = issues
        self.derived = derived
        self.assumptions = assumptions
        self.inputs = inputs
        self.kit = kit
        self.ranks = ranks
        self.target = target
        self.steps = steps
        self.crit_base = crit_base
        self.holder_range = holder_range
        self.timeline = timeline or objective in {"dps", "duel"}
        self.target_count = target_count
        self.incoming_hits = incoming_hits
        self.incoming_hits_for_sheet = incoming_hits_for_sheet
        self.runes = tuple(runes)
        self.shards = tuple(shards)
        self.rune_data = rune_data
        self.summoners = tuple(summoners)
        self.summoner_data = summoner_data
        self.defender_casts = tuple(defender_casts)
        self.duel_enemy = duel_enemy
        self.duel_mode = duel_mode
        self.duel_tie_break = duel_tie_break
        self.duel_max_duration = duel_max_duration
        self.duel_priority_slots = tuple(duel_priority_slots)
        self.summoner_specs: tuple[SummonerSpellSpec, ...] = ()
        if self.summoners:
            if summoner_data is None:
                raise StatsError(
                    "summoner spells require lol-knowledge/derived/summoner-spells.json"
                )
            self.summoner_specs, _ = resolve_loadout(self.summoners, summoner_data)
        self.constraints = constraints
        self.has_ultimate = any(step.slot == "R" for step in steps)
        self.legality_label = (
            Label.DERIVED if item_groups.matches_patch(champion.patch) else Label.PENDING
        )

        # Precompute passive and validate rune page once (constant across item sets).
        self.combat_ctx = (
            "rotation" if objective in (ROTATION_OBJECTIVES | DUEL_OBJECTIVES) else "stats"
        )
        self.passive = sheet_passive_effects(
            kit, level, inputs, include_stacking=self.combat_ctx != "rotation"
        )
        self.needs_adaptive = False
        self.uses_mana = champion.resource == MANA_RESOURCE.get(champion.locale)
        self.ap_weight = (
            derived.value(champion.id, "adaptiveforceapweight") if derived is not None else None
        )
        if self.runes or self.shards:
            if rune_data is None:
                raise StatsError("runes/shards require lol-knowledge/derived/runes.json")
            report = check_page(self.runes, self.shards, rune_data, patch=champion.patch)
            if not report.legal:
                problems = "; ".join(report.violations)
                raise StatsError(f"rune page is not legal: {problems}")
            self.needs_adaptive = needs_adaptive_stat(self.runes, self.shards, rune_data)
        self.elixir_fx = elixir_contributions(
            constraints.elixir, level=level, uses_mana=self.uses_mana
        )
        adaptive_ids = set(_ADAPTIVE_SPECIAL_ITEMS)
        for item_id, cand in pool.items():
            if item_id in adaptive_ids:
                continue
            if any(
                sheet_effect_reason(effect) is not None
                and comp.get("stat") in _ADAPTIVE_TOUCHED_STATS
                for effect in cand.item.effects
                for comp in (effect.get("components") or ())
            ):
                adaptive_ids.add(item_id)
        self._adaptive_effect_item_ids: frozenset[str] = frozenset(adaptive_ids)
        self.cache: dict[tuple[str, ...], BuildResult | None] = {}
        self.evaluations = 0

    def _make_sheet(
        self, items: tuple[ItemData, ...], ornn_fx: UpgradeEffect | None = None
    ) -> StatSheet:
        summ_fx = (
            summoner_sheet_effects(
                self.summoner_specs,
                self.summoner_data,
                level=self.level,
                patch=self.champion.patch,
                inputs=self.inputs,
                items=items,
                runes=self.runes,
                rune_data=self.rune_data,
            )
            if self.summoner_specs and self.summoner_data is not None
            else None
        )
        s_flats = summ_fx.flats if summ_fx is not None else ()
        s_percents = summ_fx.percents if summ_fx is not None else ()
        s_notes = summ_fx.notes if summ_fx is not None else ()
        o_flats = ornn_fx.flats if ornn_fx is not None else ()
        o_notes = ornn_fx.notes if ornn_fx is not None else ()
        base_extras = (*self.passive.flats, *s_flats, *self.elixir_fx.flats, *o_flats)
        base_percents = (*self.passive.percents, *s_percents, *self.elixir_fx.percents)
        base_notes = (*self.passive.notes, *s_notes, *self.elixir_fx.notes, *o_notes)
        if not self.runes and not self.shards:
            return build_stat_sheet(
                self.champion,
                self.level,
                items,
                self.issues,
                self.assumptions,
                self.derived,
                base_extras,
                base_percents,
                extra_amplifiers=self.passive.amplifiers,
                extra_notes=base_notes,
                inputs=self.inputs,
            )
        assert self.rune_data is not None
        adaptive, a_label, a_note = None, Label.DERIVED, ""
        if self.needs_adaptive:
            if self.champion.id not in _ADAPTIVE_CROSS_CHAMPIONS and not any(
                it.id in self._adaptive_effect_item_ids for it in items
            ):
                bonus_ad = sum(
                    (
                        st.value
                        for it in items
                        for st in it.stats
                        if st.stat == "attack_damage" and st.kind == "flat"
                    ),
                    start=Fraction(0),
                ) + sum(
                    (
                        c.value
                        for stat_id, c in base_extras
                        if stat_id == "attack_damage" and c.scope == "bonus" and not c.adaptive
                    ),
                    start=Fraction(0),
                )
                power = sum(
                    (
                        st.value
                        for it in items
                        for st in it.stats
                        if st.stat == "ability_power" and st.kind == "flat"
                    ),
                    start=Fraction(0),
                ) + sum(
                    (
                        c.value
                        for stat_id, c in base_extras
                        if stat_id == "ability_power" and not c.adaptive
                    ),
                    start=Fraction(0),
                )
            else:
                before = build_stat_sheet(
                    self.champion,
                    self.level,
                    items,
                    self.issues,
                    self.assumptions,
                    self.derived,
                    base_extras,
                    inputs=self.inputs,
                )
                bonus_ad = sum(
                    (
                        p.value
                        for p in before["attack_damage"].contributions
                        if p.scope == "bonus" and not p.adaptive
                    ),
                    start=Fraction(0),
                )
                power = sum(
                    (p.value for p in before["ability_power"].contributions if not p.adaptive),
                    start=Fraction(0),
                )
            adaptive, a_label, a_note = adaptive_stat(bonus_ad, power, self.ap_weight)
        flats, percents = shard_contributions(
            self.shards,
            self.rune_data,
            level=self.level,
            patch=self.champion.patch,
            adaptive=adaptive,
            adaptive_label=a_label,
            adaptive_note=a_note,
        )
        has_boots = self.item_groups.has_boots([item.id for item in items]) if items else False
        rune_effects = minor_rune_effects(
            self.runes,
            self.rune_data,
            level=self.level,
            patch=self.champion.patch,
            items=items,
            uses_mana=self.uses_mana,
            has_boots=has_boots,
            inputs=self.inputs,
            adaptive=adaptive,
            adaptive_label=a_label,
            adaptive_note=a_note,
        )
        extra_notes = [*base_notes, *rune_effects.notes]
        pending = list(rune_effects.pending)
        if self.combat_ctx != "rotation":
            extra_notes.extend(combat_rune_notes(self.runes, self.rune_data))
        return build_stat_sheet(
            self.champion,
            self.level,
            items,
            self.issues,
            self.assumptions,
            self.derived,
            (*base_extras, *flats, *rune_effects.flats),
            (*percents, *base_percents, *rune_effects.percents),
            tuple(pending),
            extra_amplifiers=(*self.passive.amplifiers, *rune_effects.amplifiers),
            extra_notes=tuple(extra_notes),
            move_speed_bonus_amp=rune_effects.move_speed_bonus_amp,
            inputs=self.inputs,
        )

    def evaluate(self, item_ids: tuple[str, ...]) -> BuildResult | None:
        key = tuple(sorted(item_ids, key=lambda x: int(x)))
        if key in self.cache:
            return self.cache[key]
        self.evaluations += 1
        candidates = [self.pool[i] for i in key]
        items = tuple(c.item for c in candidates)
        names = tuple(c.item.name for c in candidates)
        total_gold = sum(c.gold for c in candidates) + self.elixir_fx.extra_gold
        gold_by_id = {c.item.id: c.gold for c in candidates}
        result: BuildResult | None = None
        if self.constraints.ornn_upgrade and items:
            eligible_u = eligible_ornn_items(
                items, item_groups=self.item_groups, gold_by_id=gold_by_id
            )
            if eligible_u:
                best_up: BuildResult | None = None
                seen_ornn_sigs: set[frozenset[str]] = set()
                for u_item in eligible_u:
                    sig = frozenset(ornn_eligible_stats(u_item))
                    if sig in seen_ornn_sigs:
                        continue
                    seen_ornn_sigs.add(sig)
                    o_fx = ornn_upgrade_contributions(
                        u_item.id,
                        items,
                        level=self.level,
                        item_groups=self.item_groups,
                        gold=gold_by_id.get(u_item.id),
                    )
                    sheet = self._make_sheet(items, ornn_fx=o_fx)
                    cand_res = self._score(key, names, total_gold, candidates, sheet)
                    if cand_res is None:
                        continue
                    cand_res = replace(
                        cand_res,
                        ornn_upgraded_item=u_item.id,
                        elixir=self.elixir_fx.elixir_id,
                        notes=(*cand_res.notes, *o_fx.notes),
                    )
                    if best_up is None or _rank_key(cand_res, self.objective) > _rank_key(
                        best_up, self.objective
                    ):
                        best_up = cand_res
                result = best_up
        if result is None:
            sheet = self._make_sheet(items)
            result = self._score(key, names, total_gold, candidates, sheet)
            if result is not None and self.elixir_fx.elixir_id is not None:
                result = replace(
                    result,
                    elixir=self.elixir_fx.elixir_id,
                    notes=(*result.notes, *self.elixir_fx.notes),
                )
        self.cache[key] = result
        return result

    def _score(
        self,
        item_ids: tuple[str, ...],
        names: tuple[str, ...],
        total_gold: int,
        candidates: Sequence[CandidateItem],
        sheet: StatSheet,
    ) -> BuildResult | None:
        """Score one build, enforcing min/max stat thresholds (OPT-07).

        Complete leaves violating a threshold are rejected exactly (``Fraction``);
        surviving builds carry the threshold stat values in ``metrics`` so the
        beam search can rank intermediate depths by distance to the thresholds.
        """
        constraints = self.constraints
        if not constraints.min_stats and not constraints.max_stats:
            return self._score_impl(item_ids, names, total_gold, candidates, sheet)
        values = {
            name: sheet[name].total() for name in (*constraints.min_stats, *constraints.max_stats)
        }
        if len(item_ids) == constraints.slots:
            for name, minimum in constraints.min_stats.items():
                if values[name] < minimum:
                    return None
            for name, maximum in constraints.max_stats.items():
                if values[name] > maximum:
                    return None
        result = self._score_impl(item_ids, names, total_gold, candidates, sheet)
        if result is None:
            return None
        injected = {name: float(value) for name, value in values.items()}
        return replace(result, metrics={**result.metrics, **injected})

    def _score_impl(
        self,
        item_ids: tuple[str, ...],
        names: tuple[str, ...],
        total_gold: int,
        candidates: Sequence[CandidateItem],
        sheet: StatSheet,
    ) -> BuildResult | None:
        obj = self.objective
        if obj in EHP_OBJECTIVES:
            ehp_p = effective_health(sheet, DamageType.PHYSICAL)
            ehp_m = effective_health(sheet, DamageType.MAGIC)
            if ehp_p.value is None or ehp_m.value is None:
                return None
            w_p = self.constraints.damage_mix_physical
            w_m = 1 - w_p
            if w_p == 1:
                ehp_mixed = ehp_p.value
            elif w_m == 1:
                ehp_mixed = ehp_m.value
            else:
                ehp_mixed = Fraction(1) / (w_p / ehp_p.value + w_m / ehp_m.value)
            if obj == "effective_health_physical":
                score = ehp_p.value
                base_labels = [ehp_p.label]
            elif obj == "effective_health_magic":
                score = ehp_m.value
                base_labels = [ehp_m.label]
            else:
                score = ehp_mixed
                base_labels = [ehp_p.label, ehp_m.label]
            notes: list[str] = []
            unmodelled_def = [
                c.item.id
                for c in candidates
                if c.item.effect_review != "complete" or _has_unmodelled_ehp_effect(c.item)
            ]
            if unmodelled_def:
                base_labels.append(Label.PENDING)
                notes.append(
                    f"items with unmodelled defensive effects ({', '.join(unmodelled_def)}): "
                    "defensive passives not modelled"
                )
            if sheet.pending_effects:
                base_labels.append(Label.PENDING)
                notes.extend(sheet.pending_effects)
            label = weakest([*base_labels, self.legality_label])
            return BuildResult(
                items=item_ids,
                item_names=names,
                total_gold=total_gold,
                score=score,
                secondary_score=-Fraction(total_gold),
                label=label,
                metrics={
                    "ehp_physical": float(ehp_p.value),
                    "ehp_magic": float(ehp_m.value),
                    "ehp_mixed": float(ehp_mixed),
                    "health": float(sheet["health"].total()),
                    "armor": float(sheet["armor"].total()),
                    "magic_resist": float(sheet["magic_resist"].total()),
                },
                notes=tuple(notes),
            )

        if obj in ("move_speed", "ability_haste"):
            stat_val = sheet[obj]
            score = stat_val.total()
            labels_stat = [stat_val.label, self.legality_label]
            if sheet.pending_effects:
                labels_stat.append(Label.PENDING)
            return BuildResult(
                items=item_ids,
                item_names=names,
                total_gold=total_gold,
                score=score,
                secondary_score=-Fraction(total_gold),
                label=weakest(labels_stat),
                metrics={
                    "move_speed": float(sheet["move_speed"].total()),
                    "ability_haste": float(sheet["ability_haste"].total()),
                    "crit_chance": float(sheet["crit_chance"].total()),
                },
                notes=tuple(sheet.pending_effects),
            )

        if obj == "shield_and_heal_output":
            return self._score_shield_and_heal_output(
                item_ids, names, total_gold, candidates, sheet
            )

        if obj in ROTATION_OBJECTIVES:
            assert self.kit is not None and self.target is not None
            eval_steps = (
                _steps_with_item_actives(self.steps, sheet.items, timeline=self.timeline)
                if self.constraints.use_item_actives
                else self.steps
            )
            try:
                outcome = evaluate_rotation(
                    self.kit,
                    sheet,
                    self.ranks,
                    self.target,
                    eval_steps,
                    self.crit_base,
                    holder_range=self.holder_range,
                    inputs=self.inputs,
                    timeline=self.timeline,
                    runes=self.runes,
                    rune_data=self.rune_data,
                    ap_weight=self.ap_weight,
                    target_count=self.target_count,
                    summoners=self.summoners,
                    summoner_data=self.summoner_data,
                    crit_mode=self.constraints.crit_mode,
                )
            except RotationError, KitError, StatsError:
                return None
            if obj == "rotation_damage":
                score = outcome.total
                label = weakest([outcome.label, self.legality_label])
            elif obj == "dps":
                if outcome.damage_per_second is None:
                    raise StatsError(
                        "objective 'dps' requires a rotation with duration > 0 s "
                        "(include at least two basic attacks or a wait:<seconds> step)"
                    )
                score = outcome.damage_per_second
                label = weakest([outcome.label, self.legality_label])
            else:  # healing
                score = (
                    outcome.effective_healing
                    if outcome.effective_healing is not None
                    else outcome.healing
                )
                label = weakest([outcome.label, outcome.healing_label, self.legality_label])
            metrics: dict[str, Any] = {
                "total_damage": float(outcome.total),
                "primary_damage": float(outcome.primary_total),
                "secondary_damage": float(outcome.secondary_total),
                "healing": float(outcome.healing),
                "remaining_health": float(outcome.remaining_health),
                "lethal_step": outcome.lethal_step,
            }
            if outcome.duration is not None:
                metrics["duration"] = float(outcome.duration)
            if outcome.damage_per_second is not None:
                metrics["dps"] = float(outcome.damage_per_second)
            if outcome.total_shield_granted > 0:
                metrics["shield_granted"] = float(outcome.total_shield_granted)
            return BuildResult(
                items=item_ids,
                item_names=names,
                total_gold=total_gold,
                score=score,
                secondary_score=-Fraction(total_gold),
                label=label,
                metrics=metrics,
                notes=outcome.notes,
            )

        if obj in DEFENSE_OBJECTIVES:
            try:
                hits = (
                    self.incoming_hits_for_sheet(sheet)
                    if self.incoming_hits_for_sheet is not None
                    else self.incoming_hits
                )
                outcome = evaluate_defense(
                    sheet,
                    hits,
                    runes=self.runes,
                    rune_data=self.rune_data,
                    inputs=self.inputs,
                    timeline=self.timeline,
                    kit=self.kit,
                    summoners=self.summoners,
                    summoner_data=self.summoner_data,
                    defender_casts=self.defender_casts,
                    defender_ranks=self.ranks,
                )
            except StatsError, RotationError, KitError:
                return None
            if outcome.survived:
                score = outcome.remaining_health + outcome.remaining_shield
                secondary = score
            elif outcome.time_to_die is not None:
                score = outcome.time_to_die
                secondary = Fraction(outcome.lethal_step or 0)
            else:
                score = Fraction(outcome.lethal_step or 0)
                secondary = -outcome.total_damage_taken
            notes_def = list(outcome.notes)
            labels_def = [outcome.label, self.legality_label]
            unmodelled_def = [
                c.item.id
                for c in candidates
                if c.item.effect_review != "complete" or _has_excluded_defensive_effect(c.item)
            ]
            if unmodelled_def:
                labels_def.append(Label.PENDING)
                notes_def.append(
                    f"items with unmodelled defensive effects ({', '.join(unmodelled_def)}): "
                    "defensive passives not modelled"
                )
            return BuildResult(
                items=item_ids,
                item_names=names,
                total_gold=total_gold,
                score=score,
                secondary_score=secondary,
                label=weakest(labels_def),
                metrics={
                    "survived": outcome.survived,
                    "time_to_die": None
                    if outcome.time_to_die is None
                    else float(outcome.time_to_die),
                    "lethal_step": outcome.lethal_step,
                    "remaining_health": float(outcome.remaining_health),
                    "remaining_shield": float(outcome.remaining_shield),
                    "total_damage_taken": float(outcome.total_damage_taken),
                    "total_shield_granted": float(outcome.total_shield_granted),
                    "total_healing": float(outcome.total_healing),
                },
                notes=tuple(notes_def),
            )

        if obj in DUEL_OBJECTIVES:
            assert self.kit is not None and self.duel_enemy is not None
            eval_steps = (
                _steps_with_item_actives(self.steps, sheet.items, timeline=True)
                if self.constraints.use_item_actives
                else self.steps
            )
            fighter_a = DuelFighterSpec(
                sheet=sheet,
                kit=self.kit,
                ranks=self.ranks,
                crit_base=self.crit_base,
                steps=eval_steps,
                priority_slots=self.duel_priority_slots,
                holder_range=self.holder_range,
                runes=self.runes,
                rune_data=self.rune_data,
                summoners=self.summoners,
                summoner_data=self.summoner_data,
                inputs=self.inputs,
                ap_weight=self.ap_weight,
            )
            try:
                duel_out = evaluate_duel(
                    fighter_a,
                    self.duel_enemy,
                    mode=self.duel_mode,
                    tie_break=self.duel_tie_break,
                    max_duration=self.duel_max_duration,
                    crit_mode=self.constraints.crit_mode,
                )
            except StatsError, RotationError, KitError:
                return None
            fa = duel_out.fighter_a
            fb = duel_out.fighter_b
            hp_pct_a = fa.remaining_health / fa.max_health if fa.max_health > 0 else Fraction(0)
            hp_pct_b = fb.remaining_health / fb.max_health if fb.max_health > 0 else Fraction(0)
            if duel_out.winner == "A":
                score = Fraction(1_000_000) + hp_pct_a * 10_000 - duel_out.duration * 100
                secondary = fa.remaining_health + fa.remaining_shield
            elif duel_out.winner in {"draw_mutual_kill", "draw_timeout"}:
                score = Fraction(500_000) + (hp_pct_a - hp_pct_b) * 10_000
                secondary = fa.remaining_health - fb.remaining_health
            else:
                score = duel_out.duration * 1_000 + (1 - hp_pct_b) * 1_000
                secondary = -fb.remaining_health
            notes_duel = list(duel_out.notes)
            labels_duel = [duel_out.label, self.legality_label]
            unmodelled_duel = [
                c.item.id
                for c in candidates
                if c.item.effect_review != "complete" or _has_excluded_defensive_effect(c.item)
            ]
            if unmodelled_duel:
                labels_duel.append(Label.PENDING)
                notes_duel.append(
                    f"items with unmodelled defensive effects ({', '.join(unmodelled_duel)}): "
                    "defensive passives not modelled"
                )
            return BuildResult(
                items=item_ids,
                item_names=names,
                total_gold=total_gold,
                score=score,
                secondary_score=secondary,
                label=weakest(labels_duel),
                metrics={
                    "winner": duel_out.winner,
                    "duration": float(duel_out.duration),
                    "remaining_health": float(fa.remaining_health),
                    "remaining_health_pct": float(hp_pct_a * 100),
                    "enemy_remaining_health": float(fb.remaining_health),
                    "enemy_remaining_health_pct": float(hp_pct_b * 100),
                    "damage_dealt": float(fa.damage_dealt),
                    "damage_taken": float(fa.damage_taken),
                    "healing_done": float(fa.healing_done),
                    "shield_granted": float(fa.shield_granted),
                },
                notes=tuple(notes_duel),
            )

        raise StatsError(f"unknown objective {obj!r}")

    def _score_shield_and_heal_output(
        self,
        item_ids: tuple[str, ...],
        names: tuple[str, ...],
        total_gold: int,
        candidates: Sequence[CandidateItem],
        sheet: StatSheet,
    ) -> BuildResult | None:
        """Exact sum of direct healing + shields over learned kit abilities (OPT-07)."""
        if self.kit is None:
            return None
        notes: list[str] = list(sheet.pending_effects)
        labels: list[Label] = [self.kit.label, self.legality_label]
        if sheet.pending_effects:
            labels.append(Label.PENDING)

        unreviewed = [c.item.id for c in candidates if c.item.effect_review != "complete"]
        if unreviewed:
            labels.append(Label.PENDING)
            notes.append(
                f"items with incomplete effect review ({', '.join(unreviewed)}): "
                "unmodelled effects may affect shield/heal output"
            )

        ranks_upper = {str(k).upper(): int(v) for k, v in self.ranks.items()}
        rotation: list[tuple[str, int, str | None]] = []
        ability_steps = [s for s in self.steps if s.slot is not None]
        if ability_steps:
            for step in ability_steps:
                slot = str(step.slot).upper()
                ab = self.kit.abilities.get(slot)
                rank = ranks_upper.get(slot, 0)
                if ab is None or rank < 1:
                    continue
                if rank > ab.max_rank:
                    raise KitError(f"{slot}: rank {rank} exceeds max_rank {ab.max_rank}")
                rotation.append((slot, rank, step.case))
        else:
            if not ranks_upper:
                default_slots = ("Q", "W", "E", "R") if self.level >= 6 else ("Q", "W", "E")
                ranks_upper = {slot: 1 for slot in default_slots if slot in self.kit.abilities}
                notes.append(
                    f"default ranks assumed ({', '.join(f'{s}=1' for s in default_slots)}) "
                    "because --learned was omitted"
                )
            for slot in ("Q", "W", "E", "R"):
                rank = ranks_upper.get(slot, 0)
                ab = self.kit.abilities.get(slot)
                if ab is None or rank < 1:
                    continue
                if rank > ab.max_rank:
                    raise KitError(f"{slot}: rank {rank} exceeds max_rank {ab.max_rank}")
                rotation.append((slot, rank, None))

        stats_env, stat_origin = sheet.cached_sheet_stats()
        max_hp = sheet["health"].total()
        hsp_stat = sheet["heal_and_shield_power"]
        hsp = hsp_stat.total()
        env = dict(stats_env)
        env["max_health"] = max_hp
        cur_hp = self.inputs.get("current_health", max_hp)
        env["current_health"] = cur_hp
        env["missing_fraction_health"] = (
            max(Fraction(0), max_hp - cur_hp) / max_hp if max_hp > 0 else Fraction(0)
        )

        total_heal = Fraction(0)
        total_shield = Fraction(0)
        for slot, rank, case_id in rotation:
            ab = self.kit.abilities[slot]
            for eff in ab.active_effects:
                if eff.kind not in {"heal", "shield"}:
                    continue
                if case_id is not None and not eff.applies_to_case(case_id):
                    continue
                try:
                    evaluated = evaluate_formula(
                        eff.formula,
                        env,
                        rank=rank,
                        level=sheet.level,
                        inputs=self.inputs,
                        ops=ABILITY_OPS,
                    )
                except FormulaError as exc:
                    labels.append(Label.PENDING)
                    notes.append(f"{slot}.{eff.id}: not evaluated ({exc})")
                    continue
                raw = evaluated.exact
                if raw is None or raw <= 0:
                    continue
                labels.append(eff.label)
                for dep_key in evaluated.dependencies:
                    if dep_key in stat_origin:
                        labels.append(stat_origin[dep_key][1])
                eff_hsp = hsp if eff.uses_hsp else Fraction(0)
                if eff_hsp != 0:
                    labels.append(hsp_stat.label)
                if eff.kind == "heal":
                    total_heal += scale_healing(raw, hsp=eff_hsp, uses_hsp=eff.uses_hsp)
                else:
                    total_shield += scale_shield(raw, hsp=eff_hsp)

        score = total_heal + total_shield
        return BuildResult(
            items=item_ids,
            item_names=names,
            total_gold=total_gold,
            score=score,
            secondary_score=-Fraction(total_gold),
            label=weakest(labels),
            metrics={
                "shield_and_heal_output": float(score),
                "healing_output": float(total_heal),
                "shield_output": float(total_shield),
                "heal_and_shield_power": float(hsp),
                "ability_power": float(sheet["ability_power"].total()),
                "ability_haste": float(sheet["ability_haste"].total()),
                "move_speed": float(sheet["move_speed"].total()),
                "crit_chance": float(sheet["crit_chance"].total()),
            },
            notes=tuple(notes),
        )


def _select_subpool(
    base_state: tuple[str, ...],
    candidates: Sequence[CandidateItem],
    evaluator: _BuildEvaluator,
    pool: Mapping[str, CandidateItem],
    item_groups: ItemGroups,
    constraints: OptimizeConstraints,
    objective: str,
    *,
    runner: ParallelEvaluator | None = None,
) -> tuple[list[CandidateItem], int, int]:
    """Stage 1 pruning: rank individual candidates by marginal objective gain over base_state."""
    pruned_illegal = 0
    pruned_budget = 0
    base_gold = sum(pool[i].gold for i in base_state)
    baseline = evaluator.evaluate(base_state)
    base_key = _rank_key(baseline, objective) if baseline is not None else None

    scored_non_boots: list[tuple[tuple[Any, ...], Fraction, CandidateItem]] = []
    boots_list: list[tuple[tuple[Any, ...], Fraction, CandidateItem]] = []

    eval_keys: list[tuple[CandidateItem, tuple[str, ...]]] = []
    for cand in candidates:
        if not _can_add(base_state, cand, pool, item_groups):
            pruned_illegal += 1
            continue
        if constraints.budget is not None and base_gold + cand.gold > constraints.budget:
            pruned_budget += 1
            continue
        eval_keys.append((cand, tuple(sorted((*base_state, cand.item.id), key=lambda x: int(x)))))

    results_map = dict(
        evaluate_many(
            evaluator,
            [k for _, k in eval_keys],
            jobs=getattr(constraints, "jobs", 1),
            context={
                "objective": objective,
                "slots": getattr(constraints, "slots", 6),
                "ornn_upgrade": getattr(constraints, "ornn_upgrade", False),
                "secondary_objective": getattr(constraints, "secondary_objective", None),
            },
            runner=runner,
        )
    )
    for cand, key in eval_keys:
        res = results_map.get(key)
        if res is None and key not in results_map:
            res = evaluator.evaluate(key)
        if res is None:
            continue
        rkey = _rank_key(res, objective)
        dist = _threshold_distance(res, constraints)
        if cand.is_boots:
            boots_list.append((rkey, dist, cand))
        else:
            scored_non_boots.append((rkey, dist, cand))

    scored_non_boots.sort(key=lambda pair: pair[0], reverse=True)
    boots_list.sort(key=lambda pair: pair[0], reverse=True)
    if constraints.min_stats or constraints.max_stats:
        # Threshold guidance (OPT-07): keep candidates closest to the thresholds
        # first (stable, so objective rank still orders equal distances).
        scored_non_boots.sort(key=lambda pair: pair[1])
        boots_list.sort(key=lambda pair: pair[1])

    # Keep top pool_limit non-boots + any synergy multiplier items that fit + top boots.
    selected: list[CandidateItem] = []
    selected_ids: set[str] = set()
    for rkey, _dist, cand in scored_non_boots[: constraints.pool_limit]:
        # Even if a candidate doesn't beat baseline alone (e.g. survive already survived),
        # keep it if it's in the top pool_limit.
        _ = (rkey, base_key)
        selected.append(cand)
        selected_ids.add(cand.item.id)
    synergy_ids = (
        SYNERGY_ITEMS | _HSP_SYNERGY_ITEMS
        if objective == "shield_and_heal_output"
        or constraints.secondary_objective == "shield_and_heal_output"
        else SYNERGY_ITEMS
    )
    for _rkey, _dist, cand in scored_non_boots[constraints.pool_limit :]:
        if cand.item.id in synergy_ids and cand.item.id not in selected_ids:
            selected.append(cand)
            selected_ids.add(cand.item.id)
    # Keep top 4 boots by objective; when require_boots is set, also keep any boot
    # that beats baseline plus the single cheapest boot for tight-budget feasibility
    # instead of bloating the beam with zero-contribution boots.
    boots_to_add: list[CandidateItem] = [cand for _, _, cand in boots_list[:4]]
    if constraints.require_boots and len(boots_list) > 4:
        for rkey, _dist, cand in boots_list[4:]:
            if base_key is not None and rkey[0] > base_key[0]:
                boots_to_add.append(cand)
        cheapest_boot = min(
            (cand for _, _, cand in boots_list), key=lambda c: (c.gold, int(c.item.id))
        )
        boots_to_add.append(cheapest_boot)
    for cand in boots_to_add:
        if cand.item.id not in selected_ids:
            selected.append(cand)
            selected_ids.add(cand.item.id)

    return selected, pruned_illegal, pruned_budget


def _beam_search(
    base_state: tuple[str, ...],
    subpool: Sequence[CandidateItem],
    evaluator: _BuildEvaluator,
    pool: Mapping[str, CandidateItem],
    item_groups: ItemGroups,
    constraints: OptimizeConstraints,
    objective: str,
    *,
    runner: ParallelEvaluator | None = None,
) -> tuple[list[BuildResult], int, int, int]:
    """Stage 2: slot-by-slot deterministic beam search + 1-swap local refinement."""
    pruned_illegal = 0
    pruned_budget = 0
    pruned_beam = 0

    all_valid_results: dict[tuple[str, ...], BuildResult] = {}

    def record_if_complete(state: tuple[str, ...], res: BuildResult) -> None:
        if constraints.require_boots and not item_groups.has_boots(state):
            return
        all_valid_results[res.items] = res

    base_res = evaluator.evaluate(base_state)
    if base_res is not None:
        record_if_complete(base_state, base_res)

    beam: list[tuple[str, ...]] = [base_state]
    remaining_slots = constraints.slots - len(base_state)

    for depth in range(1, remaining_slots + 1):
        must_pick_boots_now = constraints.require_boots and depth == remaining_slots
        next_candidates: dict[tuple[str, ...], BuildResult] = {}
        pending_nxt: list[tuple[str, ...]] = []
        pending_seen: set[tuple[str, ...]] = set()
        for state in beam:
            state_gold = sum(pool[i].gold for i in state)
            has_boots = item_groups.has_boots(state)
            for cand in subpool:
                if must_pick_boots_now and not has_boots and not cand.is_boots:
                    pruned_illegal += 1
                    continue
                if constraints.budget is not None and state_gold + cand.gold > constraints.budget:
                    pruned_budget += 1
                    continue
                if not _can_add(state, cand, pool, item_groups):
                    pruned_illegal += 1
                    continue
                nxt = tuple(sorted((*state, cand.item.id), key=lambda x: int(x)))
                if nxt in next_candidates or nxt in pending_seen:
                    continue
                pending_seen.add(nxt)
                pending_nxt.append(nxt)

        beam_results = dict(
            evaluate_many(
                evaluator,
                pending_nxt,
                jobs=getattr(constraints, "jobs", 1),
                context={
                    "objective": objective,
                    "slots": getattr(constraints, "slots", 6),
                    "ornn_upgrade": getattr(constraints, "ornn_upgrade", False),
                    "secondary_objective": getattr(constraints, "secondary_objective", None),
                },
                runner=runner,
            )
        )
        for nxt in pending_nxt:
            res = beam_results.get(nxt)
            if res is None and nxt not in beam_results:
                res = evaluator.evaluate(nxt)
            if res is None:
                continue
            next_candidates[nxt] = res
            record_if_complete(nxt, res)
        if not next_candidates:
            break
        ranked = sorted(
            next_candidates.values(),
            key=lambda b: _rank_key(b, objective),
            reverse=True,
        )
        if constraints.min_stats or constraints.max_stats:
            # Threshold guidance (OPT-07): feasibility first on intermediate
            # depths (stable sort keeps the objective order within each tier).
            ranked = sorted(ranked, key=lambda b: _threshold_distance(b, constraints))
        if len(ranked) > constraints.beam_width:
            pruned_beam += len(ranked) - constraints.beam_width
            ranked = ranked[: constraints.beam_width]
        beam = [b.items for b in ranked]

    # Stage 3: 1-swap polish on the top K complete builds to escape beam local optima.
    required_set = set(base_state)
    finalists = sorted(
        all_valid_results.values(),
        key=lambda b: _rank_key(b, objective),
        reverse=True,
    )[: constraints.top]
    for finalist in finalists:
        current = finalist
        improved = True
        while improved:
            improved = False
            best_local = current
            best_key = _rank_key(current, objective)
            swapped_keys: list[tuple[str, ...]] = []
            swapped_seen: set[tuple[str, ...]] = set()
            for idx, item_id in enumerate(current.items):
                if item_id in required_set:
                    continue
                reduced = current.items[:idx] + current.items[idx + 1 :]
                reduced_gold = sum(pool[i].gold for i in reduced)
                for cand in subpool:
                    if cand.item.id == item_id:
                        continue
                    if (
                        constraints.budget is not None
                        and reduced_gold + cand.gold > constraints.budget
                    ):
                        pruned_budget += 1
                        continue
                    if not _can_add(reduced, cand, pool, item_groups):
                        pruned_illegal += 1
                        continue
                    swapped = tuple(sorted((*reduced, cand.item.id), key=lambda x: int(x)))
                    if constraints.require_boots and not item_groups.has_boots(swapped):
                        continue
                    if swapped in swapped_seen:
                        continue
                    swapped_seen.add(swapped)
                    swapped_keys.append(swapped)

            swap_results = dict(
                evaluate_many(
                    evaluator,
                    swapped_keys,
                    jobs=getattr(constraints, "jobs", 1),
                    context={
                        "objective": objective,
                        "slots": getattr(constraints, "slots", 6),
                        "ornn_upgrade": getattr(constraints, "ornn_upgrade", False),
                        "secondary_objective": getattr(constraints, "secondary_objective", None),
                    },
                    runner=runner,
                )
            )
            for swapped in swapped_keys:
                res = swap_results.get(swapped)
                if res is None and swapped not in swap_results:
                    res = evaluator.evaluate(swapped)
                if res is None:
                    continue
                record_if_complete(swapped, res)
                rkey = _rank_key(res, objective)
                if rkey > best_key:
                    best_local = res
                    best_key = rkey
                    improved = True
            current = best_local

    return list(all_valid_results.values()), pruned_illegal, pruned_budget, pruned_beam


def _purchase_step_key(
    cand_id: str,
    cand_res: BuildResult,
    prev_score: Fraction,
    item_gold: int,
    objective: str,
) -> tuple[Any, ...]:
    """Exact deterministic ranking key for one step of the purchase curve (OPT-04).

    Orders positive-gain purchases by exact gold efficiency (``delta_score / item_gold``)
    with deterministic tie-breakers (raw delta, objective rank, canonical item id).
    For ``time_to_die``, surviving takes priority before marginal efficiency.
    """
    delta = cand_res.score - prev_score
    if delta > 0:
        if item_gold <= 0:
            tier = 2
            efficiency = delta
        else:
            tier = 1
            efficiency = delta / Fraction(item_gold)
    else:
        tier = 0
        efficiency = delta
    survived = (
        (1 if cand_res.metrics.get("survived") else 0) if objective in DEFENSE_OBJECTIVES else 0
    )
    return (
        survived,
        tier,
        efficiency,
        delta,
        _rank_key(cand_res, objective),
        -int(cand_id),
    )


def _compute_purchase_curve(
    build: BuildResult,
    evaluator: Any,
    pool: Mapping[str, CandidateItem],
    objective: str,
) -> tuple[PurchaseStep, ...]:
    """Order ``build.items`` into the most gold-efficient 1..k purchase curve (OPT-04)."""
    if not build.items:
        return ()
    base_res = evaluator.evaluate(())
    prev_score = base_res.score if base_res is not None else Fraction(0)
    remaining = list(build.items)
    bought: list[str] = []
    cum_gold = _plain_evaluator(evaluator).elixir_fx.extra_gold
    steps_out: list[PurchaseStep] = []

    for order in range(1, len(build.items) + 1):
        best_id: str | None = None
        best_res: BuildResult | None = None
        best_key: tuple[Any, ...] | None = None
        for cand_id in remaining:
            cand_res = evaluator.evaluate((*bought, cand_id))
            if cand_res is None:
                continue
            cand_key = _purchase_step_key(
                cand_id, cand_res, prev_score, pool[cand_id].gold, objective
            )
            if best_key is None or cand_key > best_key:
                best_id = cand_id
                best_res = cand_res
                best_key = cand_key
        if best_id is None or best_res is None:
            break
        remaining.remove(best_id)
        bought.append(best_id)
        item_gold = pool[best_id].gold
        cum_gold += item_gold
        delta = best_res.score - prev_score
        eff = (delta * 1000 / item_gold) if item_gold > 0 else Fraction(0)
        steps_out.append(
            PurchaseStep(
                order=order,
                item_id=best_id,
                item_name=pool[best_id].item.name,
                item_gold=item_gold,
                cumulative_gold=cum_gold,
                items_so_far=tuple(bought),
                score=best_res.score,
                delta_score=delta,
                score_per_1000g=eff,
                label=best_res.label,
                metrics=dict(best_res.metrics),
            )
        )
        prev_score = best_res.score
    return tuple(steps_out)


def _plain_evaluator(evaluator: Any) -> _BuildEvaluator:
    """Underlying single-objective evaluator (``_MultiEvaluator`` wraps two)."""
    inner = getattr(evaluator, "_primary_eval", evaluator)
    if not isinstance(inner, _BuildEvaluator):
        raise StatsError(f"this mode requires a _BuildEvaluator, got {type(evaluator)!r}")
    return inner


def _rotation_snapshot(
    evaluator: _BuildEvaluator, items: tuple[str, ...]
) -> tuple[StatSheet, RotationOutcome | None]:
    """Exact stat sheet and rotation outcome of ``items`` under the scenario (INT-03)."""
    candidates = [evaluator.pool[item_id] for item_id in sorted(items, key=int)]
    sheet = evaluator._make_sheet(tuple(candidate.item for candidate in candidates))
    if evaluator.kit is None or evaluator.target is None or not evaluator.steps:
        return sheet, None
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
        return sheet, None
    return sheet, outcome


def _build_autonomy(
    evaluator: _BuildEvaluator, sheet: StatSheet, outcome: RotationOutcome | None
) -> ResourceAutonomy | None:
    """Repeated-rotation autonomy of one build, or ``None`` when it cannot be measured."""
    if evaluator.kit is None:
        return None
    try:
        return evaluate_resource_autonomy(
            sheet, outcome, evaluator.champion, evaluator.kit, evaluator.ranks
        )
    except StatsError, RotationError, KitError:
        return None


def _mana_metrics(autonomy: ResourceAutonomy, met: bool) -> dict[str, Any]:
    """JSON-safe mana metrics attached to a build by the ``--min-cycles`` filter."""
    metrics: dict[str, Any] = {
        "mana_applicable": autonomy.applicable,
        "mana_sustainable": autonomy.sustainable,
        "min_cycles_met": met,
    }
    for name, value in (
        ("mana_cost_per_cycle", autonomy.cost_per_cycle),
        ("mana_net_per_cycle", autonomy.net_mana_per_cycle),
        ("mana_cycles_until_oom", autonomy.cycles_until_oom),
        ("mana_combat_seconds_until_oom", autonomy.combat_seconds_until_oom),
    ):
        metrics[name] = None if value is None else float(value)
        metrics[f"{name}_exact"] = None if value is None else str(value)
    return metrics


def _apply_min_cycles(
    evaluator: Any, builds: Sequence[BuildResult], cfg: OptimizeConstraints
) -> tuple[list[BuildResult], list[str]]:
    """Keep only builds whose exact mana autonomy certifies ``cfg.min_cycles`` (INT-03).

    A build whose autonomy cannot be certified fails closed instead of being
    assumed sustainable, and a champion without mana is never penalized.
    """
    minimum = cfg.min_cycles
    if minimum is None:
        return list(builds), []
    base = _plain_evaluator(evaluator)
    kept: list[BuildResult] = []
    uncertified = 0
    excluded = 0
    for build in builds:
        sheet, outcome = _rotation_snapshot(base, build.items)
        autonomy = _build_autonomy(base, sheet, outcome)
        if autonomy is None:
            uncertified += 1
            continue
        met = check_min_cycles(autonomy, minimum)
        if not met:
            excluded += 1
            continue
        kept.append(replace(build, metrics={**build.metrics, **_mana_metrics(autonomy, met)}))
    notes = [
        f"min_cycles={minimum} (INT-03): exact repeated-rotation mana autonomy evaluated on "
        f"{len(builds)} builds; {excluded} dropped below the requirement and "
        f"{uncertified} failed closed because the autonomy could not be certified; "
        "champions without a mana pool are never penalized"
    ]
    if not kept:
        notes.append(
            "min_cycles removed every candidate build: no returned build certifies the "
            "declared sustained-rotation requirement"
        )
    return kept, notes


def _apply_curve(
    evaluator: Any, builds: Sequence[BuildResult], cfg: OptimizeConstraints
) -> tuple[list[BuildResult], dict[tuple[str, ...], PowerCurveScore]]:
    """Reorder ``builds`` by the exact power-curve score over their purchase order (INT-02).

    Each build is first ordered deterministically by exact gold efficiency
    (``delta_score / item_gold``) reusing the evaluator cache, so prefixes 1..k
    reflect a real purchase trajectory rather than arbitrary Data Dragon item IDs.
    Builds whose ordered prefixes cannot all be scored keep their previous
    position after the scored ones instead of being dropped.
    """
    base = _plain_evaluator(evaluator)
    weights = cfg.curve_weights or None
    scored: list[tuple[PowerCurveScore, BuildResult]] = []
    for build in builds:
        purchase_steps = _compute_purchase_curve(build, evaluator, base.pool, base.objective)
        ordered = (
            tuple(step.item_id for step in purchase_steps)
            if len(purchase_steps) == len(build.items)
            else build.items
        )
        curve = evaluate_power_curve(evaluator, ordered, weights=weights)
        if curve is None:
            continue
        scored.append((curve, build))
    scored.sort(key=lambda pair: curve_rank_key(pair[0]), reverse=True)
    by_items = {build.items: curve for curve, build in scored}
    unordered = [build for build in builds if build.items not in by_items]
    return [build for _, build in scored] + unordered, by_items


def _back_smoothness(
    root: Path,
    build: BuildResult | None,
    *,
    ordered_items: Sequence[str] | None = None,
) -> BackSmoothness | None:
    """Recipe-graph smoothness of the leading build, using the official catalog."""
    if build is None:
        return None
    items = tuple(ordered_items) if ordered_items is not None else build.items
    return evaluate_back_smoothness(items, root)


def _threshold_outcome(
    *,
    root: Path,
    champion: ChampionData,
    level: int,
    objective: str,
    cfg: OptimizeConstraints,
    evaluator: Any,
    eligible: Sequence[CandidateItem],
    verified_eligible: Sequence[CandidateItem],
    t0: float,
    notes: list[str],
) -> OptimizeOutcome:
    """Run the satisficing threshold search and render it as an optimizer outcome (INT-01)."""
    from .thresholds import search_threshold, to_build_result

    spec = cfg.threshold_spec
    assert spec is not None  # guarded by the caller
    threshold_outcome = search_threshold(
        evaluator,
        spec,
        beam_width=cfg.beam_width,
        top=cfg.top,
    )
    builds = [to_build_result(evaluation) for evaluation in threshold_outcome.evaluations]
    notes.extend(threshold_outcome.notes)
    if cfg.min_cycles is not None:
        builds, mana_notes = _apply_min_cycles(evaluator, builds, cfg)
        notes.extend(mana_notes)
    curve_scores: tuple[PowerCurveScore, ...] = ()
    if cfg.optimize_curve:
        builds, curve_by_items = _apply_curve(evaluator, builds, cfg)
        notes.append(
            "optimize_curve (INT-02): reported builds are ranked by the exact weighted "
            "power-curve score of their 1..k prefixes ordered by exact gold efficiency "
            "(delta_score / item_gold)"
        )
    else:
        curve_by_items = {}
    all_builds = tuple(builds[: cfg.top])
    if cfg.optimize_curve:
        curve_scores = tuple(
            curve_by_items[build.items] for build in all_builds if build.items in curve_by_items
        )
    verified_builds = tuple(build for build in all_builds if build.verified)
    pending_builds = tuple(build for build in all_builds if not build.verified)
    leading_order = curve_scores[0].items if curve_scores else None
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return OptimizeOutcome(
        objective=objective,
        champion=champion.id,
        level=level,
        patch=champion.patch,
        constraints=cfg,
        verified_builds=verified_builds,
        pending_builds=pending_builds,
        all_builds=all_builds,
        stats=SearchStats(
            candidate_pool_size=len(eligible),
            verified_pool_size=len(verified_eligible),
            states_evaluated=threshold_outcome.states_evaluated,
            pruned_illegal=0,
            pruned_budget=0,
            pruned_beam=0,
            elapsed_ms=elapsed_ms,
            strategy=f"threshold({spec.archetype},w={cfg.beam_width})",
        ),
        label=(
            weakest(build.label for build in verified_builds) if verified_builds else Label.PENDING
        ),
        notes=tuple(notes),
        curve_scores=curve_scores,
        back_smoothness=_back_smoothness(
            root, all_builds[0] if all_builds else None, ordered_items=leading_order
        ),
        threshold=threshold_outcome,
    )


def _scenario_outcome(
    *,
    root: Path,
    champion: ChampionData,
    level: int,
    objective: str,
    cfg: OptimizeConstraints,
    eligible: Sequence[CandidateItem],
    verified_eligible: Sequence[CandidateItem],
    t0: float,
    notes: list[str],
    search_kwargs: dict[str, Any],
) -> OptimizeOutcome:
    """Run the ahead/even/behind pivots and report the selected branch (INT-04)."""
    from .scenarios import evaluate_game_state_branches

    scenario = cfg.scenario
    assert scenario is not None  # guarded by the caller
    base_cfg = replace(cfg, scenario=None)
    report = evaluate_game_state_branches(
        root,
        champion,
        level,
        objective,
        constraints=base_cfg,
        **search_kwargs,
    )
    branch = report.branch(scenario)
    notes.extend(report.notes)
    notes.extend(branch.notes)
    notes.append(
        f"scenario={scenario} (INT-04): each branch ran the same deterministic search with its "
        "declared level and gold delta; min_cycles and optimize_curve, when requested, were "
        "applied inside every branch"
    )
    selected = [build for build in (branch.best_build, branch.best_verified) if build is not None]
    seen: set[tuple[str, ...]] = set()
    builds: list[BuildResult] = []
    for build in selected:
        if build.items in seen:
            continue
        seen.add(build.items)
        builds.append(build)
    all_builds = tuple(builds[: cfg.top])
    verified_builds = tuple(build for build in all_builds if build.verified)
    pending_builds = tuple(build for build in all_builds if not build.verified)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return OptimizeOutcome(
        objective=objective,
        champion=champion.id,
        level=level,
        patch=champion.patch,
        constraints=cfg,
        verified_builds=verified_builds,
        pending_builds=pending_builds,
        all_builds=all_builds,
        stats=SearchStats(
            candidate_pool_size=len(eligible),
            verified_pool_size=len(verified_eligible),
            states_evaluated=sum(item.states_evaluated for item in report.branches),
            pruned_illegal=0,
            pruned_budget=0,
            pruned_beam=0,
            elapsed_ms=elapsed_ms,
            strategy=f"scenario({scenario})",
        ),
        label=(
            weakest(build.label for build in verified_builds) if verified_builds else Label.PENDING
        ),
        notes=tuple(notes),
        back_smoothness=_back_smoothness(root, all_builds[0] if all_builds else None),
        game_state=report,
    )


def optimize_build(
    root: Path,
    champion: ChampionData,
    level: int,
    objective: str,
    *,
    constraints: OptimizeConstraints | None = None,
    issues: Sequence[DataIssue] = (),
    derived: DerivedRecords | None = None,
    assumptions: Mapping[str, object] | None = None,
    inputs: Mapping[str, Any] | None = None,
    kit: Kit | None = None,
    ranks: Mapping[str, int] | None = None,
    target: Target | None = None,
    steps: Sequence[Step] = (),
    crit_base: CritBase | None = None,
    holder_range: str | None = None,
    timeline: bool = False,
    target_count: int = 1,
    incoming_hits: Sequence[IncomingHit] = (),
    incoming_hits_for_sheet: Callable[[StatSheet], Sequence[IncomingHit]] | None = None,
    runes: Sequence[int] = (),
    shards: Sequence[int] = (),
    rune_data: RuneData | None = None,
    summoners: Sequence[str] = (),
    summoner_data: SummonerSpellData | None = None,
    defender_casts: Sequence[str] = (),
    duel_enemy: DuelFighterSpec | None = None,
    duel_mode: str = DEFAULT_DUEL_MODE,
    duel_tie_break: str = DEFAULT_DUEL_TIE_BREAK,
    duel_max_duration: Fraction = DEFAULT_DUEL_MAX_DURATION,
    duel_priority_slots: Sequence[str] = DEFAULT_PRIORITY_SLOTS,
    crit_mode: str | None = None,
) -> OptimizeOutcome:
    """Search legal builds for ``champion`` optimizing ``objective`` under ``constraints``."""
    t0 = time.perf_counter()
    if objective not in OBJECTIVES:
        raise StatsError(f"objective must be one of {sorted(OBJECTIVES)}, got {objective!r}")
    if objective in ROTATION_OBJECTIVES and (kit is None or target is None):
        raise StatsError(f"objective {objective!r} requires a champion kit and target")
    auto_steps: tuple[str, ...] = ()
    if objective in ROTATION_OBJECTIVES and not steps:
        assert kit is not None
        steps = default_champion_rotation(kit, ranks or {})
        auto_steps = tuple(s.text for s in steps)
    if objective in DEFENSE_OBJECTIVES and not incoming_hits and incoming_hits_for_sheet is None:
        raise StatsError("objective 'time_to_die' requires incoming hits or an enemy rotation")
    if objective in DUEL_OBJECTIVES and (kit is None or duel_enemy is None):
        raise StatsError("objective 'duel' requires a champion kit and an enemy fighter spec")
    if objective == "shield_and_heal_output":
        if kit is None:
            kit = load_kit(root, champion.id)
        if kit is None:
            raise StatsError(
                f"objective 'shield_and_heal_output' requires a champion kit for {champion.id}"
            )

    item_groups = load_item_groups(root)
    if item_groups is None:
        raise StatsError("build optimization requires lol-knowledge/derived/item-groups.json")

    cfg = constraints or OptimizeConstraints()
    if crit_mode is not None:
        cfg = replace(cfg, crit_mode=crit_mode)
    if cfg.crit_mode not in CRIT_MODES:
        raise StatsError(
            f"unknown crit_mode {cfg.crit_mode!r}; expected one of {sorted(CRIT_MODES)}"
        )
    if cfg.miss_slots and objective not in ROTATION_OBJECTIVES:
        raise StatsError(
            f"miss_slots requires a rotation objective; got {objective!r}, expected one of "
            f"{sorted(ROTATION_OBJECTIVES)}"
        )
    elixir_gold = elixir_contributions(cfg.elixir, level=level).extra_gold
    if cfg.budget is not None and elixir_gold > cfg.budget:
        raise StatsError(f"elixir costs {elixir_gold} gold, exceeding budget {cfg.budget}")
    search_cfg = (
        replace(cfg, budget=cfg.budget - elixir_gold)
        if (cfg.budget is not None and elixir_gold > 0)
        else cfg
    )
    pool = load_candidate_pool(root, item_groups, champion_id=champion.id)
    base_state = _validate_constraints(search_cfg, pool, item_groups, champion)

    forbid = {str(i) for i in cfg.forbidden_items}
    eligible = [
        cand
        for cand in pool.values()
        if not cand.slot_pinned
        and cand.item.id not in forbid
        and (cfg.tier == "all" or cand.is_completed)
    ]
    eligible.sort(key=lambda c: int(c.item.id))
    verified_eligible = [
        c
        for c in eligible
        if c.verified_clean
        and (objective not in EHP_OBJECTIVES or not _has_unmodelled_ehp_effect(c.item))
        and (
            objective not in (DEFENSE_OBJECTIVES | DUEL_OBJECTIVES)
            or not _has_excluded_defensive_effect(c.item)
        )
    ]

    if rune_data is None and target is not None and target.runes:
        rune_data = load_runes(root)
    if summoner_data is None and (summoners or any(s.summoner_id is not None for s in steps)):
        summoner_data = load_summoner_spells(root)

    if cfg.scenario is not None:
        if cfg.budget is None:
            raise StatsError(
                "scenario optimization requires an explicit budget: a gold delta has no "
                "reference without it"
            )
        return _scenario_outcome(
            root=root,
            champion=champion,
            level=level,
            objective=objective,
            cfg=cfg,
            eligible=eligible,
            verified_eligible=verified_eligible,
            t0=t0,
            notes=[],
            search_kwargs=dict(
                issues=issues,
                derived=derived,
                assumptions=assumptions,
                inputs=inputs,
                kit=kit,
                ranks=ranks,
                target=target,
                steps=steps,
                crit_base=crit_base,
                holder_range=holder_range,
                timeline=timeline,
                target_count=target_count,
                incoming_hits=incoming_hits,
                incoming_hits_for_sheet=incoming_hits_for_sheet,
                runes=runes,
                shards=shards,
                rune_data=rune_data,
                summoners=summoners,
                summoner_data=summoner_data,
                defender_casts=defender_casts,
                duel_enemy=duel_enemy,
                duel_mode=duel_mode,
                duel_tie_break=duel_tie_break,
                duel_max_duration=duel_max_duration,
                duel_priority_slots=duel_priority_slots,
                crit_mode=crit_mode,
            ),
        )

    secondary_obj = search_cfg.secondary_objective
    if secondary_obj is None and search_cfg.pareto_with_identity:
        from .identity import infer_combat_profile

        if kit is None:
            kit = load_kit(root, champion.id)
        secondary_obj = infer_combat_profile(
            champion, kit, derived, ranks or {}, profile=search_cfg.profile
        ).primary_objective

    auto_target_assumed = False
    if secondary_obj == "shield_and_heal_output" and kit is None:
        kit = load_kit(root, champion.id)
    if secondary_obj in ROTATION_OBJECTIVES:
        if kit is None:
            kit = load_kit(root, champion.id)
        if not steps and kit is not None:
            steps = default_champion_rotation(kit, ranks or {})
            if not auto_steps:
                auto_steps = tuple(s.text for s in steps)
        if target is None:
            target = target_from_values(
                Fraction(60),
                Fraction(60),
                max_health=Fraction(2000),
                bonus_health=Fraction(0),
                kind="champion",
            )
            auto_target_assumed = True
        if crit_base is None:
            crit_base = resolve_crit_base(champion.id, champion.patch, derived)
        if holder_range is None:
            atk_range = champion.stats.get("attackrange")
            if atk_range is not None:
                holder_range = "melee" if atk_range < 300 else "ranged"

    _eval_kwargs = dict(
        champion=champion,
        level=level,
        pool=pool,
        item_groups=item_groups,
        issues=issues,
        derived=derived,
        assumptions=assumptions,
        inputs=inputs or {},
        kit=kit,
        ranks=ranks or {},
        target=target,
        steps=steps,
        crit_base=crit_base,
        holder_range=holder_range,
        timeline=timeline,
        target_count=target_count,
        incoming_hits=incoming_hits,
        incoming_hits_for_sheet=incoming_hits_for_sheet,
        runes=runes,
        shards=shards,
        rune_data=rune_data,
        constraints=search_cfg,
        summoners=summoners,
        summoner_data=summoner_data,
        defender_casts=defender_casts,
        duel_enemy=duel_enemy,
        duel_mode=duel_mode,
        duel_tie_break=duel_tie_break,
        duel_max_duration=duel_max_duration,
        duel_priority_slots=duel_priority_slots,
    )
    is_pareto = secondary_obj is not None
    if is_pareto:
        from .pareto import _MultiEvaluator, pareto_frontier, pareto_search, select_pareto_subpool

        search_cfg = replace(search_cfg, secondary_objective=secondary_obj)
        _eval_kwargs["constraints"] = search_cfg
        evaluator = _MultiEvaluator(
            primary_objective=objective,
            secondary_objective=secondary_obj,
            **_eval_kwargs,
        )
    else:
        evaluator = _BuildEvaluator(objective=objective, **_eval_kwargs)
    cfg = search_cfg

    if cfg.threshold_spec is not None:
        spec = cfg.threshold_spec
        if spec.archetype in {"oneshot", "reset_kill"} and (
            kit is None or target is None or not steps
        ):
            raise StatsError(
                f"threshold archetype {spec.archetype!r} requires a champion kit, a declared "
                "target and a rotation; use a rotation objective (rotation_damage, dps, healing) "
                "so the lethal requirement can be measured exactly"
            )
        return _threshold_outcome(
            root=root,
            champion=champion,
            level=level,
            objective=objective,
            cfg=cfg,
            evaluator=evaluator,
            eligible=eligible,
            verified_eligible=verified_eligible,
            t0=t0,
            notes=[
                f"threshold search (INT-01): archetype {cfg.threshold_spec.archetype!r} is a "
                "requirement, not a maximization target; the secondary objective ranks the "
                "builds that meet it",
            ],
        )

    total_pruned_illegal = 0
    total_pruned_budget = 0
    total_pruned_beam = 0
    collected: dict[tuple[str, ...], BuildResult] = {}
    feature_notes: list[str] = []
    curve_scores: tuple[PowerCurveScore, ...] = ()
    back_smoothness: BackSmoothness | None = None
    reliability: Any | None = None
    parallel_ctx = {
        "objective": objective,
        "slots": cfg.slots,
        "ornn_upgrade": cfg.ornn_upgrade,
        "secondary_objective": cfg.secondary_objective,
    }

    v_subpool: list[CandidateItem] = []
    f_subpool: list[CandidateItem] = []
    with ParallelEvaluator(evaluator, jobs=cfg.jobs, context=parallel_ctx) as runner:
        # Pass A: Search verified-clean pool first so OPT-03 always finds optimal verified builds.
        if verified_eligible:
            if is_pareto:
                assert isinstance(evaluator, _MultiEvaluator)
                v_subpool, pi, pb = select_pareto_subpool(
                    base_state,
                    verified_eligible,
                    evaluator,
                    pool,
                    item_groups,
                    search_cfg,
                    eval_batch=runner.evaluate_many,
                )
                total_pruned_illegal += pi
                total_pruned_budget += pb
                v_results, pi2, pb2, pbeam = pareto_search(
                    base_state,
                    v_subpool,
                    evaluator,
                    pool,
                    item_groups,
                    search_cfg,
                    eval_batch=runner.evaluate_many,
                )
            else:
                v_subpool, pi, pb = _select_subpool(
                    base_state,
                    verified_eligible,
                    evaluator,
                    pool,
                    item_groups,
                    search_cfg,
                    objective,
                    runner=runner,
                )
                total_pruned_illegal += pi
                total_pruned_budget += pb
                v_results, pi2, pb2, pbeam = _beam_search(
                    base_state,
                    v_subpool,
                    evaluator,
                    pool,
                    item_groups,
                    search_cfg,
                    objective,
                    runner=runner,
                )
            total_pruned_illegal += pi2
            total_pruned_budget += pb2
            total_pruned_beam += pbeam
            for b in v_results:
                collected[b.items] = b

        # Pass B: Search full pool (unless --only-verified) to expose pending builds separately.
        if not cfg.only_verified and eligible:
            if is_pareto:
                assert isinstance(evaluator, _MultiEvaluator)
                f_subpool, pi, pb = select_pareto_subpool(
                    base_state,
                    eligible,
                    evaluator,
                    pool,
                    item_groups,
                    search_cfg,
                    eval_batch=runner.evaluate_many,
                )
                total_pruned_illegal += pi
                total_pruned_budget += pb
                if [c.item.id for c in f_subpool] != [c.item.id for c in v_subpool]:
                    f_results, pi2, pb2, pbeam = pareto_search(
                        base_state,
                        f_subpool,
                        evaluator,
                        pool,
                        item_groups,
                        search_cfg,
                        eval_batch=runner.evaluate_many,
                    )
                    total_pruned_illegal += pi2
                    total_pruned_budget += pb2
                    total_pruned_beam += pbeam
                    for b in f_results:
                        collected[b.items] = b
            else:
                f_subpool, pi, pb = _select_subpool(
                    base_state,
                    eligible,
                    evaluator,
                    pool,
                    item_groups,
                    search_cfg,
                    objective,
                    runner=runner,
                )
                total_pruned_illegal += pi
                total_pruned_budget += pb
                if [c.item.id for c in f_subpool] != [c.item.id for c in v_subpool]:
                    f_results, pi2, pb2, pbeam = _beam_search(
                        base_state,
                        f_subpool,
                        evaluator,
                        pool,
                        item_groups,
                        search_cfg,
                        objective,
                        runner=runner,
                    )
                    total_pruned_illegal += pi2
                    total_pruned_budget += pb2
                    total_pruned_beam += pbeam
                    for b in f_results:
                        collected[b.items] = b

        # Final legality verification (OBJ-13) on returned top builds.
        ranked_all = sorted(
            collected.values(),
            key=lambda b: _rank_key(b, objective),
            reverse=True,
        )
        # OPT-07: with stat thresholds, only complete leaves that satisfy every
        # threshold are deliverable (partial states only guide the search).
        stat_limits = bool(search_cfg.min_stats or search_cfg.max_stats)
        if stat_limits:
            ranked_all = [b for b in ranked_all if len(b.items) == search_cfg.slots]
        if cfg.min_cycles is not None:
            ranked_all, mana_notes = _apply_min_cycles(evaluator, ranked_all, cfg)
            feature_notes.extend(mana_notes)
        curve_by_items: dict[tuple[str, ...], PowerCurveScore] = {}
        if cfg.optimize_curve:
            window = ranked_all[: max(cfg.top, cfg.beam_width)]
            reordered, curve_by_items = _apply_curve(evaluator, window, cfg)
            ranked_all = reordered + ranked_all[len(window) :]
            feature_notes.append(
                "optimize_curve (INT-02): the reported builds are ranked by the exact weighted "
                "power-curve score of their 1..k prefixes ordered by exact gold efficiency "
                "(delta_score / item_gold) instead of the objective alone"
            )
        verified_builds = tuple(b for b in ranked_all if b.verified)[: cfg.top]
        pending_builds = tuple(b for b in ranked_all if not b.verified)[: cfg.top]
        all_builds = tuple(ranked_all[: cfg.top])
        if cfg.optimize_curve:
            curve_scores = tuple(
                curve_by_items[build.items] for build in all_builds if build.items in curve_by_items
            )
            leading_order = curve_scores[0].items if curve_scores else None
            back_smoothness = _back_smoothness(
                root, all_builds[0] if all_builds else None, ordered_items=leading_order
            )

        pareto_builds: tuple[BuildResult, ...] = ()
        verified_pareto: tuple[BuildResult, ...] = ()
        pending_pareto: tuple[BuildResult, ...] = ()
        if is_pareto:
            pareto_candidates = list(collected.values())
            if stat_limits:
                pareto_candidates = [b for b in pareto_candidates if len(b.items) == cfg.slots]
            else:
                # Exclude partial builds whenever complete builds exist for the requested slots.
                complete_candidates = [b for b in pareto_candidates if len(b.items) == cfg.slots]
                if complete_candidates:
                    pareto_candidates = complete_candidates
            pf = pareto_frontier(pareto_candidates)
            pareto_builds = pf
            verified_pareto = tuple(b for b in pf if b.verified)
            pending_pareto = tuple(b for b in pf if not b.verified)

        for build in (*verified_builds, *pending_builds):
            rep = check_build(build.items, item_groups, patch=champion.patch, champion=champion.id)
            if not rep.legal:
                raise StatsError(
                    f"internal optimizer legality error for {build.items}: "
                    + "; ".join(v.message for v in rep.violations)
                )

        if cfg.miss_slots:
            from .scenarios import evaluate_reliability

            candidates = tuple(
                dict.fromkeys(tuple(build.items) for build in (*verified_builds, *pending_builds))
            )
            if candidates:
                hit_probability = (
                    cfg.skillshot_reliability
                    if cfg.skillshot_reliability is not None
                    else Fraction(0)
                )
                reliability = evaluate_reliability(
                    _plain_evaluator(evaluator),
                    candidates,
                    miss_slots=cfg.miss_slots,
                    hit_probability=hit_probability,
                )
                feature_notes.append(
                    f"reliability (INT-04): declared miss slots "
                    f"{list(reliability.miss_slots)} with exact hit probability "
                    f"{reliability.hit_probability}; the relative drop of every reported build "
                    "is listed in the reliability section"
                )

        # OPT-04: step-by-step purchase curve for the top build
        purchase_curve: tuple[PurchaseStep, ...] = ()
        if cfg.purchase_curve:
            top_for_curve = (
                verified_builds[0] if verified_builds else (all_builds[0] if all_builds else None)
            )
            if top_for_curve is not None:
                purchase_curve = _compute_purchase_curve(top_for_curve, evaluator, pool, objective)

        # OPT-04: best legal build per requested gold checkpoint
        checkpoint_results: list[GoldCheckpointResult] = []
        if cfg.gold_checkpoints:
            active_subpool = v_subpool if (cfg.only_verified or not f_subpool) else f_subpool
            for cp_gold in sorted({int(g) for g in cfg.gold_checkpoints if int(g) > 0}):
                if elixir_gold > cp_gold:
                    checkpoint_results.append(GoldCheckpointResult(cp_gold, None))
                    continue
                cp_item_budget = cp_gold - elixir_gold
                req_gold = sum(pool[i].gold for i in base_state)
                if req_gold > cp_item_budget:
                    checkpoint_results.append(GoldCheckpointResult(cp_gold, None))
                    continue
                if cfg.secondary_objective is not None:
                    cands_cp = [
                        b
                        for b in (*collected.values(), *list(evaluator.visited.values()))
                        if b is not None
                        and b.total_gold <= cp_gold
                        and (not cfg.only_verified or b.verified)
                        and (not stat_limits or len(b.items) == cfg.slots)
                    ]
                    best_cp = (
                        max(cands_cp, key=lambda b: _rank_key(b, objective)) if cands_cp else None
                    )
                    checkpoint_results.append(GoldCheckpointResult(cp_gold, best_cp))
                    continue
                cp_cfg = replace(search_cfg, budget=cp_item_budget)
                cp_found, _, _, _ = _beam_search(
                    base_state,
                    active_subpool,
                    evaluator,
                    pool,
                    item_groups,
                    cp_cfg,
                    objective,
                    runner=runner,
                )
                cands_cp = [
                    b
                    for b in (*cp_found, *collected.values())
                    if b.total_gold <= cp_gold
                    and (not cfg.only_verified or b.verified)
                    and (not stat_limits or len(b.items) == cfg.slots)
                ]
                best_cp = max(cands_cp, key=lambda b: _rank_key(b, objective)) if cands_cp else None
                checkpoint_results.append(GoldCheckpointResult(cp_gold, best_cp))

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    notes: list[str] = [
        f"search strategy: marginal relevance pre-filter (pool_limit={cfg.pool_limit}) + "
        f"beam search (width={cfg.beam_width}) + 1-swap polish; heuristic pruning does not "
        "guarantee a global optimum across all C(N,k) combinations",
    ]
    if auto_steps:
        notes.append(
            f"auto_steps (OPT-05): synthesized standard rotation [{', '.join(auto_steps)}] "
            "because --steps was omitted"
        )
    if auto_target_assumed:
        notes.append(
            "assumed default secondary target (scenario input: champion, armor=60, "
            "magic_resist=60, max_health=2000, bonus_health=0) because no target was provided"
        )
    if cfg.ornn_upgrade:
        notes.append(
            "ornn_upgrade=True (OBJ-12, DEC-03): max 1 completed non-boots item upgraded per "
            "build using OrnnP.DataValues (1000 g split across item's eligible stats)"
        )
    if cfg.elixir:
        notes.extend(evaluator.elixir_fx.notes)
    if cfg.only_verified:
        notes.append(
            "only_verified=True: items with pending effect review or excluded damage effects "
            "were excluded from the search space"
        )
    if stat_limits:
        notes.append(
            "min_stats/max_stats (OPT-07): only complete builds satisfying every threshold "
            "are returned; intermediate beam depths are guided by distance to the thresholds"
        )
    if not verified_builds:
        notes.append(
            "no verified (Oficial/Derivado) builds found under the given scenario and constraints; "
            "all returned builds depend on Pendiente de verificación inputs"
        )
    notes.extend(feature_notes)

    outcome_label = weakest(b.label for b in verified_builds) if verified_builds else Label.PENDING
    return OptimizeOutcome(
        objective=objective,
        champion=champion.id,
        level=level,
        patch=champion.patch,
        constraints=cfg,
        verified_builds=verified_builds,
        pending_builds=pending_builds,
        all_builds=all_builds,
        stats=SearchStats(
            candidate_pool_size=len(eligible),
            verified_pool_size=len(verified_eligible),
            states_evaluated=evaluator.evaluations,
            pruned_illegal=total_pruned_illegal,
            pruned_budget=total_pruned_budget,
            pruned_beam=total_pruned_beam,
            elapsed_ms=elapsed_ms,
            strategy=f"beam(w={cfg.beam_width},pool={cfg.pool_limit})+1swap",
        ),
        label=outcome_label,
        notes=tuple(notes),
        purchase_curve=purchase_curve,
        gold_checkpoints=tuple(checkpoint_results),
        auto_steps=auto_steps,
        pareto_builds=pareto_builds,
        verified_pareto=verified_pareto,
        pending_pareto=pending_pareto,
        curve_scores=curve_scores,
        back_smoothness=back_smoothness,
        reliability=reliability,
    )
