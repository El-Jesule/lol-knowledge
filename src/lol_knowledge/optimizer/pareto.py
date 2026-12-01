"""Multi-objective Pareto frontier search and shared vector evaluator (OPT-08, PERF-08)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from fractions import Fraction
from typing import Any

from ..objects.legality import ItemGroups
from .models import BuildResult, CandidateItem, OptimizeConstraints

# Exact convex weights for the multi-objective Pareto sweep (OPT-08).
PARETO_EXTREME_LAMBDAS: tuple[Fraction, ...] = (Fraction(1), Fraction(0))
PARETO_INTERIOR_LAMBDAS: tuple[Fraction, ...] = (
    Fraction(4, 5),
    Fraction(3, 5),
    Fraction(2, 5),
    Fraction(1, 5),
)
PARETO_LAMBDAS: tuple[Fraction, ...] = (*PARETO_EXTREME_LAMBDAS, *PARETO_INTERIOR_LAMBDAS)
_MAX_PARETO_SWAP_PASSES = 1
_MAX_PARETO_SWAP_SEEDS = 3


def dominates(a: BuildResult, b: BuildResult) -> bool:
    """Strict Pareto dominance on (primary, secondary) with gold tie-break."""
    if a.score >= b.score and a.secondary_score >= b.secondary_score:
        if a.score > b.score or a.secondary_score > b.secondary_score:
            return True
        if a.score == b.score and a.secondary_score == b.secondary_score:
            return a.total_gold < b.total_gold
    return False


def _canonical_item_tie(items: tuple[str, ...]) -> tuple[int, ...]:
    return tuple(-int(i) for i in items)


def pareto_frontier(builds: Sequence[BuildResult]) -> tuple[BuildResult, ...]:
    """Return the exact non-dominated 2D Pareto frontier in O(N log N) time."""
    if not builds:
        return ()
    ordered = sorted(
        builds,
        key=lambda b: (b.score, b.secondary_score, -b.total_gold, _canonical_item_tie(b.items)),
        reverse=True,
    )
    frontier: list[BuildResult] = []
    seen_items: set[tuple[str, ...]] = set()
    best_sec: Fraction | None = None
    last_score: Fraction | None = None
    last_gold: int | None = None

    for build in ordered:
        if build.items in seen_items:
            continue
        if best_sec is None or build.secondary_score > best_sec:
            frontier.append(build)
            seen_items.add(build.items)
            best_sec = build.secondary_score
            last_score = build.score
            last_gold = build.total_gold
            continue
        if (
            build.secondary_score == best_sec
            and build.score == last_score
            and build.total_gold == last_gold
        ):
            frontier.append(build)
            seen_items.add(build.items)
    return tuple(frontier)


def classify_archetypes(frontier: Sequence[BuildResult]) -> dict[str, BuildResult]:
    """Classify the 3 key Pareto archetypes using exact ``Fraction`` arithmetic.

    - ``role_optimum``: maximizes the secondary (role) objective.
    - ``theme_maximum``: maximizes the primary (thematic) objective.
    - ``knee_balanced``: maximizes the exact normalized Nash product ``np * ns``
      (tie-broken by ``np + ns``, lower gold, and canonical item tuple).
    """
    items = list(frontier)
    if not items:
        return {}
    role = max(
        items,
        key=lambda b: (b.secondary_score, -b.total_gold, b.score, _canonical_item_tie(b.items)),
    )
    theme = max(
        items,
        key=lambda b: (b.score, -b.total_gold, b.secondary_score, _canonical_item_tie(b.items)),
    )
    if len(items) <= 2:
        knee = items[len(items) // 2]
        return {"role_optimum": role, "knee_balanced": knee, "theme_maximum": theme}

    pmin = min(b.score for b in items)
    pmax = max(b.score for b in items)
    smin = min(b.secondary_score for b in items)
    smax = max(b.secondary_score for b in items)
    prange = pmax - pmin
    srange = smax - smin

    scored: list[tuple[Fraction, Fraction, int, tuple[int, ...], BuildResult]] = []
    for b in items:
        np = (b.score - pmin) / prange if prange > 0 else Fraction(1)
        ns = (b.secondary_score - smin) / srange if srange > 0 else Fraction(1)
        scored.append((np * ns, np + ns, -b.total_gold, _canonical_item_tie(b.items), b))
    knee = max(scored, key=lambda row: row[:4])[4]
    return {"role_optimum": role, "knee_balanced": knee, "theme_maximum": theme}


class _MultiEvaluator:
    """Shared vector evaluator computing StatSheet once for both objectives (PERF-08)."""

    def __init__(
        self,
        *,
        primary_objective: str | None = None,
        secondary_objective: str | None = None,
        objective: str | None = None,
        champion: Any,
        level: int,
        pool: Mapping[str, Any],
        item_groups: Any,
        issues: Sequence[Any] = (),
        derived: Any = None,
        assumptions: Mapping[str, object] | None = None,
        inputs: Mapping[str, Any] | None = None,
        kit: Any = None,
        ranks: Mapping[str, int] | None = None,
        target: Any = None,
        steps: Sequence[Any] = (),
        crit_base: Any = None,
        holder_range: str | None = None,
        timeline: bool = False,
        target_count: int = 1,
        incoming_hits: Sequence[Any] = (),
        incoming_hits_for_sheet: Callable[[Any], Sequence[Any]] | None = None,
        runes: Sequence[int] = (),
        shards: Sequence[int] = (),
        rune_data: Any = None,
        constraints: OptimizeConstraints | None = None,
        summoners: Sequence[str] = (),
        summoner_data: Any = None,
        defender_casts: Sequence[str] = (),
        duel_enemy: Any = None,
        duel_mode: str = "default",
        duel_tie_break: str = "default",
        duel_max_duration: Fraction = Fraction(10),
        duel_priority_slots: Sequence[str] = (),
    ) -> None:
        from .models import ROTATION_OBJECTIVES
        from .search import _BuildEvaluator, default_champion_rotation

        if primary_objective is None:
            primary_objective = objective or "dps"
        if secondary_objective is None:
            secondary_objective = primary_objective
        self.primary_objective = primary_objective
        self.secondary_objective = secondary_objective

        steps_list = list(steps)
        if (
            not steps_list
            and kit is not None
            and (
                secondary_objective in ROTATION_OBJECTIVES
                or primary_objective in ROTATION_OBJECTIVES
            )
        ):
            steps_list = list(default_champion_rotation(kit, ranks or {}))
        steps = steps_list

        cfg = constraints or OptimizeConstraints()
        kwargs = dict(
            objective=primary_objective,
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
            constraints=cfg,
            summoners=summoners,
            summoner_data=summoner_data,
            defender_casts=defender_casts,
            duel_enemy=duel_enemy,
            duel_mode=duel_mode,
            duel_tie_break=duel_tie_break,
            duel_max_duration=duel_max_duration,
            duel_priority_slots=duel_priority_slots,
        )
        self._primary_eval = _BuildEvaluator(**kwargs)
        sec_kwargs = dict(kwargs)
        sec_kwargs["objective"] = secondary_objective
        self._secondary_eval = _BuildEvaluator(**sec_kwargs)
        self.visited: dict[tuple[str, ...], BuildResult | None] = {}
        self.constraints = cfg

    @property
    def evaluations(self) -> int:
        return self._primary_eval.evaluations

    @evaluations.setter
    def evaluations(self, value: int) -> None:
        self._primary_eval.evaluations = value
        self._secondary_eval.evaluations = value

    @property
    def cache(self) -> dict[tuple[str, ...], BuildResult | None]:
        return self.visited

    @property
    def champion(self) -> Any:
        return self._primary_eval.champion

    @property
    def level(self) -> int:
        return self._primary_eval.level

    @property
    def pool(self) -> Mapping[str, Any]:
        return self._primary_eval.pool

    @property
    def item_groups(self) -> Any:
        return self._primary_eval.item_groups

    @property
    def elixir_fx(self) -> Any:
        return self._primary_eval.elixir_fx

    @property
    def incoming_hits_for_sheet(self) -> Callable[[Any], Sequence[Any]] | None:
        return self._primary_eval.incoming_hits_for_sheet

    def _make_sheet(self, items: tuple[Any, ...], ornn_fx: Any = None) -> Any:
        return self._primary_eval._make_sheet(items, ornn_fx=ornn_fx)

    def _score_pair(
        self,
        key: tuple[str, ...],
        names: tuple[str, ...],
        total_gold: int,
        candidates: Sequence[CandidateItem],
        sheet: Any,
    ) -> BuildResult | None:
        pres = self._primary_eval._score(key, names, total_gold, candidates, sheet)
        if pres is None:
            return None
        if self.secondary_objective and self.secondary_objective != self.primary_objective:
            sres = self._secondary_eval._score(key, names, total_gold, candidates, sheet)
            if sres is None:
                return None
            merged_metrics = {
                **sres.metrics,
                **pres.metrics,
                "secondary_label": sres.label.value,
            }
            pres = replace(
                pres,
                secondary_score=sres.score,
                metrics=merged_metrics,
            )
        return pres

    def evaluate(self, item_ids: Sequence[str]) -> BuildResult | None:
        from ..upgrades import eligible_ornn_items, ornn_eligible_stats, ornn_upgrade_contributions
        from .search import _rank_key

        key = tuple(sorted(item_ids, key=lambda x: int(x)))
        if key in self.visited:
            return self.visited[key]
        self._primary_eval.evaluations += 1
        candidates = [self._primary_eval.pool[i] for i in key]
        items = tuple(c.item for c in candidates)
        names = tuple(c.item.name for c in candidates)
        total_gold = sum(c.gold for c in candidates) + self._primary_eval.elixir_fx.extra_gold
        gold_by_id = {c.item.id: c.gold for c in candidates}
        result: BuildResult | None = None

        if self._primary_eval.constraints.ornn_upgrade and items:
            eligible_u = eligible_ornn_items(
                items,
                item_groups=self.item_groups,
                gold_by_id=gold_by_id,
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
                    pres = self._score_pair(key, names, total_gold, candidates, sheet)
                    if pres is None:
                        continue
                    pres = replace(
                        pres,
                        ornn_upgraded_item=u_item.id,
                        elixir=self._primary_eval.elixir_fx.elixir_id,
                        notes=tuple(dict.fromkeys((*pres.notes, *o_fx.notes))),
                    )
                    if best_up is None or _rank_key(pres, self.primary_objective) > _rank_key(
                        best_up, self.primary_objective
                    ):
                        best_up = pres
                result = best_up

        if result is None:
            sheet = self._make_sheet(items)
            result = self._score_pair(key, names, total_gold, candidates, sheet)
            if result is not None and self._primary_eval.elixir_fx.elixir_id is not None:
                result = replace(
                    result,
                    elixir=self._primary_eval.elixir_fx.elixir_id,
                    notes=tuple(
                        dict.fromkeys((*result.notes, *self._primary_eval.elixir_fx.notes))
                    ),
                )
        self.visited[key] = result
        return result


def _scalar_rank_key(
    build: BuildResult,
    lam: Fraction,
    f1_min: Fraction,
    f1_span: Fraction,
    f2_min: Fraction,
    f2_span: Fraction,
    primary_objective: str,
) -> tuple[Any, ...]:
    """Deterministic ranking key for convex scalarization at exact ``Fraction`` weight ``lam``."""
    from .search import _rank_key

    if lam == 1:
        return _rank_key(build, primary_objective)
    if lam == 0:
        return (
            build.secondary_score,
            build.score,
            -build.total_gold,
            _canonical_item_tie(build.items),
        )
    n1 = (build.score - f1_min) / f1_span if f1_span > 0 else Fraction(0)
    n2 = (build.secondary_score - f2_min) / f2_span if f2_span > 0 else Fraction(0)
    combo = lam * n1 + (1 - lam) * n2
    return (
        combo,
        build.score,
        build.secondary_score,
        -build.total_gold,
        _canonical_item_tie(build.items),
    )


def select_pareto_subpool(
    base_state: tuple[str, ...],
    candidates: Sequence[CandidateItem],
    evaluator: _MultiEvaluator,
    pool: Mapping[str, CandidateItem],
    item_groups: ItemGroups,
    constraints: OptimizeConstraints,
    *,
    eval_batch: Callable[
        [Sequence[tuple[str, ...]]], list[tuple[tuple[str, ...], BuildResult | None]]
    ],
) -> tuple[list[CandidateItem], int, int]:
    """Select compact dual-objective subpool covering primary, secondary, synergy and boots."""
    from .search import (
        _HSP_SYNERGY_ITEMS,
        SYNERGY_ITEMS,
        _can_add,
        _rank_key,
        _threshold_distance,
    )

    pruned_illegal = 0
    pruned_budget = 0
    base_gold = sum(pool[i].gold for i in base_state)
    base_res = evaluator.evaluate(base_state)
    base_p = base_res.score if base_res is not None else None
    base_s = base_res.secondary_score if base_res is not None else None

    eval_keys: list[tuple[CandidateItem, tuple[str, ...]]] = []
    for cand in candidates:
        if not _can_add(base_state, cand, pool, item_groups):
            pruned_illegal += 1
            continue
        if constraints.budget is not None and base_gold + cand.gold > constraints.budget:
            pruned_budget += 1
            continue
        eval_keys.append((cand, tuple(sorted((*base_state, cand.item.id), key=lambda x: int(x)))))

    results_map = dict(eval_batch([k for _, k in eval_keys]))
    non_boots: list[tuple[BuildResult, CandidateItem]] = []
    boots: list[tuple[BuildResult, CandidateItem]] = []
    for cand, key in eval_keys:
        res = results_map.get(key)
        if res is None:
            continue
        if cand.is_boots:
            boots.append((res, cand))
        else:
            non_boots.append((res, cand))

    prim_obj = evaluator.primary_objective
    has_limits = bool(constraints.min_stats or constraints.max_stats)

    by_primary = sorted(non_boots, key=lambda pair: _rank_key(pair[0], prim_obj), reverse=True)
    by_secondary = sorted(
        non_boots,
        key=lambda pair: (
            pair[0].secondary_score,
            pair[0].score,
            -pair[0].total_gold,
            _canonical_item_tie(pair[0].items),
        ),
        reverse=True,
    )
    if has_limits:
        by_primary.sort(key=lambda pair: _threshold_distance(pair[0], constraints))
        by_secondary.sort(key=lambda pair: _threshold_distance(pair[0], constraints))

    # Reserve balanced quotas from both axes + relevant synergy items within pool_limit.
    synergy_ids = (
        SYNERGY_ITEMS | _HSP_SYNERGY_ITEMS
        if prim_obj == "shield_and_heal_output"
        or evaluator.secondary_objective == "shield_and_heal_output"
        else SYNERGY_ITEMS
    )
    selected: list[CandidateItem] = []
    selected_ids: set[str] = set()

    primary_quota = max(1, constraints.pool_limit // 3)
    secondary_quota = max(1, constraints.pool_limit // 3)
    for _res, cand in by_primary[:primary_quota]:
        if cand.item.id not in selected_ids:
            selected.append(cand)
            selected_ids.add(cand.item.id)
    for _res, cand in by_secondary[:secondary_quota]:
        if cand.item.id not in selected_ids:
            selected.append(cand)
            selected_ids.add(cand.item.id)
    # Relevant synergy items (improving at least one objective over base_state) keep quota.
    for res, cand in by_secondary:
        if cand.item.id not in synergy_ids or cand.item.id in selected_ids:
            continue
        improves_p = base_p is None or res.score > base_p
        improves_s = base_s is None or res.secondary_score > base_s
        if improves_p or improves_s:
            selected.append(cand)
            selected_ids.add(cand.item.id)
    # Fill remaining capacity up to pool_limit alternating primary and secondary.
    p_idx, s_idx = primary_quota, secondary_quota
    while len(selected) < constraints.pool_limit and (
        p_idx < len(by_primary) or s_idx < len(by_secondary)
    ):
        if p_idx < len(by_primary):
            cand = by_primary[p_idx][1]
            p_idx += 1
            if cand.item.id not in selected_ids:
                selected.append(cand)
                selected_ids.add(cand.item.id)
                if len(selected) >= constraints.pool_limit:
                    break
        if s_idx < len(by_secondary):
            cand = by_secondary[s_idx][1]
            s_idx += 1
            if cand.item.id not in selected_ids:
                selected.append(cand)
                selected_ids.add(cand.item.id)

    boots_by_p = sorted(boots, key=lambda pair: _rank_key(pair[0], prim_obj), reverse=True)
    boots_by_s = sorted(
        boots,
        key=lambda pair: (pair[0].secondary_score, pair[0].score, -pair[0].total_gold),
        reverse=True,
    )
    if has_limits:
        boots_by_p.sort(key=lambda pair: _threshold_distance(pair[0], constraints))
        boots_by_s.sort(key=lambda pair: _threshold_distance(pair[0], constraints))
    if constraints.require_boots:
        boots_to_add = [cand for _res, cand in boots_by_p[:3]] + [
            cand for _res, cand in boots_by_s[:3]
        ]
        if boots:
            cheapest_boot = min(
                (cand for _res, cand in boots), key=lambda c: (c.gold, int(c.item.id))
            )
            boots_to_add.append(cheapest_boot)
        for cand in boots_to_add:
            if cand.item.id not in selected_ids:
                selected.append(cand)
                selected_ids.add(cand.item.id)
    else:
        for _res, cand in boots_by_p[:1]:
            if cand.item.id not in selected_ids:
                selected.append(cand)
                selected_ids.add(cand.item.id)
        for _res, cand in boots_by_s[:1]:
            if cand.item.id not in selected_ids:
                selected.append(cand)
                selected_ids.add(cand.item.id)

    return selected, pruned_illegal, pruned_budget


def _weighted_beam(
    base_state: tuple[str, ...],
    subpool: Sequence[CandidateItem],
    evaluator: _MultiEvaluator,
    pool: Mapping[str, CandidateItem],
    item_groups: ItemGroups,
    constraints: OptimizeConstraints,
    *,
    lam: Fraction,
    f1_min: Fraction,
    f1_span: Fraction,
    f2_min: Fraction,
    f2_span: Fraction,
    beam_width: int,
    eval_batch: Callable[
        [Sequence[tuple[str, ...]]], list[tuple[tuple[str, ...], BuildResult | None]]
    ],
) -> tuple[dict[tuple[str, ...], BuildResult], int, int, int]:
    """Single deterministic slot-by-slot beam search for convex weight ``lam``."""
    from .search import _can_add, _threshold_distance

    pruned_illegal = 0
    pruned_budget = 0
    pruned_beam = 0
    found: dict[tuple[str, ...], BuildResult] = {}
    prim_obj = evaluator.primary_objective

    def record(state: tuple[str, ...], res: BuildResult) -> None:
        if constraints.require_boots and not item_groups.has_boots(state):
            return
        found[res.items] = res

    base_res = evaluator.evaluate(base_state)
    if base_res is not None:
        record(base_state, base_res)

    beam: list[tuple[str, ...]] = [base_state]
    remaining_slots = constraints.slots - len(base_state)
    has_limits = bool(constraints.min_stats or constraints.max_stats)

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

        batch_results = dict(eval_batch(pending_nxt))
        for nxt in pending_nxt:
            res = batch_results.get(nxt)
            if res is None:
                continue
            next_candidates[nxt] = res
            record(nxt, res)

        if not next_candidates:
            break
        ranked = sorted(
            next_candidates.values(),
            key=lambda b: _scalar_rank_key(b, lam, f1_min, f1_span, f2_min, f2_span, prim_obj),
            reverse=True,
        )
        if has_limits:
            ranked = sorted(ranked, key=lambda b: _threshold_distance(b, constraints))
        if len(ranked) > beam_width:
            pruned_beam += len(ranked) - beam_width
            ranked = ranked[:beam_width]
        beam = [b.items for b in ranked]

    return found, pruned_illegal, pruned_budget, pruned_beam


def pareto_search(
    base_state: tuple[str, ...],
    subpool: Sequence[CandidateItem],
    evaluator: _MultiEvaluator,
    pool: Mapping[str, CandidateItem],
    item_groups: ItemGroups,
    constraints: OptimizeConstraints,
    *,
    eval_batch: Callable[
        [Sequence[tuple[str, ...]]], list[tuple[tuple[str, ...], BuildResult | None]]
    ],
) -> tuple[list[BuildResult], int, int, int]:
    """Multi-objective convex sweep over lambda in {0, 1/5, 2/5, 3/5, 4/5, 1} + 1-swap polish."""
    from .search import _can_add

    pruned_illegal = 0
    pruned_budget = 0
    pruned_beam = 0
    all_valid: dict[tuple[str, ...], BuildResult] = {}

    # 1. Extreme passes (lambda = 1 primary, lambda = 0 secondary) establish exact scales.
    extreme_width = min(constraints.beam_width, 2)
    for lam in PARETO_EXTREME_LAMBDAS:
        found, pi, pb, pbeam = _weighted_beam(
            base_state,
            subpool,
            evaluator,
            pool,
            item_groups,
            constraints,
            lam=lam,
            f1_min=Fraction(0),
            f1_span=Fraction(1),
            f2_min=Fraction(0),
            f2_span=Fraction(1),
            beam_width=extreme_width,
            eval_batch=eval_batch,
        )
        pruned_illegal += pi
        pruned_budget += pb
        pruned_beam += pbeam
        all_valid.update(found)

    # Compute exact Fraction normalization bounds from complete builds (or all found).
    complete_found = [b for b in all_valid.values() if len(b.items) == constraints.slots]
    scale_pool = complete_found if complete_found else list(all_valid.values())
    if scale_pool:
        f1_min = min(b.score for b in scale_pool)
        f1_max = max(b.score for b in scale_pool)
        f2_min = min(b.secondary_score for b in scale_pool)
        f2_max = max(b.secondary_score for b in scale_pool)
        f1_span = f1_max - f1_min if f1_max > f1_min else (abs(f1_max) or Fraction(1))
        f2_span = f2_max - f2_min if f2_max > f2_min else (abs(f2_max) or Fraction(1))
    else:
        f1_min = f2_min = Fraction(0)
        f1_span = f2_span = Fraction(1)

    # 2. Interior convex sweeps lambda in {4/5, 3/5, 2/5, 1/5} sharing evaluator.visited.
    interior_width = 1
    for lam in PARETO_INTERIOR_LAMBDAS:
        found, pi, pb, pbeam = _weighted_beam(
            base_state,
            subpool,
            evaluator,
            pool,
            item_groups,
            constraints,
            lam=lam,
            f1_min=f1_min,
            f1_span=f1_span,
            f2_min=f2_min,
            f2_span=f2_span,
            beam_width=interior_width,
            eval_batch=eval_batch,
        )
        pruned_illegal += pi
        pruned_budget += pb
        pruned_beam += pbeam
        all_valid.update(found)

    # 3. 1-swap Pareto dominance local refinement around key frontier archetypes.
    required_set = set(base_state)
    complete_pool = [b for b in all_valid.values() if len(b.items) == constraints.slots]
    frontier_seed = list(
        pareto_frontier(complete_pool if complete_pool else list(all_valid.values()))
    )
    expanded_seeds: set[tuple[str, ...]] = set()

    for _ in range(_MAX_PARETO_SWAP_PASSES):
        if len(frontier_seed) <= _MAX_PARETO_SWAP_SEEDS:
            selected_seeds = frontier_seed
        else:
            arch = classify_archetypes(frontier_seed)
            picked: dict[tuple[str, ...], BuildResult] = {}
            for key_name in ("theme_maximum", "knee_balanced", "role_optimum"):
                if key_name in arch:
                    picked[arch[key_name].items] = arch[key_name]
            step = max(1, len(frontier_seed) // _MAX_PARETO_SWAP_SEEDS)
            for cand_b in frontier_seed[::step]:
                if len(picked) >= _MAX_PARETO_SWAP_SEEDS:
                    break
                picked[cand_b.items] = cand_b
            selected_seeds = list(picked.values())
        to_expand = [b for b in selected_seeds if b.items not in expanded_seeds]
        if not to_expand:
            break
        swapped_keys: list[tuple[str, ...]] = []
        swapped_seen: set[tuple[str, ...]] = set()
        for current in to_expand:
            expanded_seeds.add(current.items)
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
                    if swapped in swapped_seen or swapped in all_valid:
                        continue
                    swapped_seen.add(swapped)
                    swapped_keys.append(swapped)

        if not swapped_keys:
            break
        swap_results = dict(eval_batch(swapped_keys))
        added_any = False
        for swapped in swapped_keys:
            res = swap_results.get(swapped)
            if res is None:
                continue
            all_valid[res.items] = res
            added_any = True
        if not added_any:
            break
        complete_now = [b for b in all_valid.values() if len(b.items) == constraints.slots]
        new_frontier = list(
            pareto_frontier(complete_now if complete_now else list(all_valid.values()))
        )
        if {b.items for b in new_frontier} == {b.items for b in frontier_seed}:
            break
        frontier_seed = new_frontier

    return list(all_valid.values()), pruned_illegal, pruned_budget, pruned_beam
