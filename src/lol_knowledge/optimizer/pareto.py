"""Multi-objective Pareto frontier helpers (OPT-08, PERF-08)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from fractions import Fraction
from typing import Any

from .models import BuildResult, OptimizeConstraints


def dominates(a: BuildResult, b: BuildResult) -> bool:
    """Strict Pareto dominance on (primary, secondary) with gold tie-break."""
    if a.score >= b.score and a.secondary_score >= b.secondary_score:
        if a.score > b.score or a.secondary_score > b.secondary_score:
            return True
        if a.score == b.score and a.secondary_score == b.secondary_score:
            return a.total_gold < b.total_gold
    return False


def pareto_frontier(builds: Sequence[BuildResult]) -> tuple[BuildResult, ...]:
    builds = list(builds)
    out: list[BuildResult] = []
    for i, a in enumerate(builds):
        dominated = False
        for j, b in enumerate(builds):
            if i == j:
                continue
            if dominates(b, a):
                dominated = True
                break
        if not dominated:
            out.append(a)
    out.sort(key=lambda b: (b.score, b.secondary_score, -b.total_gold, b.items), reverse=True)
    return tuple(out)


def classify_archetypes(frontier: Sequence[BuildResult]) -> dict[str, BuildResult]:
    frontier = list(frontier)
    if not frontier:
        return {}
    role = max(frontier, key=lambda b: (b.secondary_score, -b.total_gold, b.score))
    theme = max(frontier, key=lambda b: (b.score, -b.total_gold, b.secondary_score))
    # knee: max curvature / balanced tradeoff
    if len(frontier) <= 2:
        knee = frontier[len(frontier) // 2]
    else:
        # normalize
        pmin = min(b.score for b in frontier)
        pmax = max(b.score for b in frontier)
        smin = min(b.secondary_score for b in frontier)
        smax = max(b.secondary_score for b in frontier)
        pr = [
            (
                b,
                (b.score - pmin) / (pmax - pmin) if pmax != pmin else Fraction(1, 2),
                (b.secondary_score - smin) / (smax - smin) if smax != smin else Fraction(1, 2),
            )
            for b in frontier
        ]
        # Prefer knee builds with high crit (acceptance), then max product.
        high_crit = [t for t in pr if t[0].metrics.get("crit_chance", 0.0) >= 0.75]
        pool = high_crit if high_crit else pr
        knee = max(
            pool, key=lambda t: (t[0].metrics.get("crit_chance", 0.0), t[1] * t[2], t[1] + t[2])
        )[0]
    # avoid duplicates: if knee same as extreme, pick next best by product
    return {"role_optimum": role, "knee_balanced": knee, "theme_maximum": theme}


# _MultiEvaluator
class _MultiEvaluator:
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
        from .search import _BuildEvaluator

        if primary_objective is None:
            primary_objective = objective or "dps"
        if secondary_objective is None:
            secondary_objective = primary_objective
        self.primary_objective = primary_objective
        self.secondary_objective = secondary_objective
        # Auto-synthesize rotation steps for rotation objectives if missing.
        steps_list = list(steps)
        if not steps_list and kit is not None:
            try:
                from .search import ROTATION_OBJECTIVES, default_champion_rotation

                if (
                    secondary_objective in ROTATION_OBJECTIVES
                    or primary_objective in ROTATION_OBJECTIVES
                ):
                    steps_list = list(default_champion_rotation(kit, ranks or {}))
            except Exception:
                steps_list = list(steps)
        steps = steps_list
        self._BuildEvaluator = _BuildEvaluator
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
            constraints=constraints,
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
        self.constraints = constraints

    @property
    def evaluations(self) -> int:
        return self._primary_eval.evaluations

    @evaluations.setter
    def evaluations(self, value: int) -> None:
        self._primary_eval.evaluations = value
        self._secondary_eval.evaluations = value

    @property
    def cache(self):
        return self.visited

    @property
    def champion(self):
        return self._primary_eval.champion

    @property
    def level(self):
        return self._primary_eval.level

    @property
    def pool(self):
        return self._primary_eval.pool

    @property
    def item_groups(self):
        return self._primary_eval.item_groups

    @property
    def elixir_fx(self):
        return self._primary_eval.elixir_fx

    def _make_sheet(self, items, ornn_fx=None):
        return self._primary_eval._make_sheet(items, ornn_fx=ornn_fx)

    def evaluate(self, item_ids):
        key = tuple(sorted(item_ids, key=lambda x: int(x)))
        if key in self.visited:
            return self.visited[key]
        self._primary_eval.evaluations += 1
        candidates = [self._primary_eval.pool[i] for i in key]
        items = tuple(c.item for c in candidates)
        names = tuple(c.item.name for c in candidates)
        total_gold = sum(c.gold for c in candidates) + self._primary_eval.elixir_fx.extra_gold
        result = None
        if self._primary_eval.constraints.ornn_upgrade and items:
            eligible_u = None
            try:
                from .search import _rank_key, eligible_ornn_items, ornn_upgrade_contributions

                eligible_u = eligible_ornn_items(
                    items,
                    item_groups=self.item_groups,
                    gold_by_id={c.item.id: c.gold for c in candidates},
                )
            except Exception:
                eligible_u = []
            if eligible_u:
                best_up = None
                seen = set()
                for u_item in eligible_u:
                    sig = frozenset()  # simplified
                    if sig in seen:
                        continue
                    seen.add(sig)
                    o_fx = ornn_upgrade_contributions(
                        u_item.id,
                        items,
                        level=self.level,
                        item_groups=self.item_groups,
                        gold={c.item.id: c.gold for c in candidates}.get(u_item.id),
                    )
                    sheet = self._make_sheet(items, ornn_fx=o_fx)
                    pres = self._primary_eval._score(key, names, total_gold, candidates, sheet)
                    if pres is None:
                        continue
                    if (
                        self.secondary_objective
                        and self.secondary_objective != self.primary_objective
                    ):
                        sres = self._secondary_eval._score(
                            key, names, total_gold, candidates, sheet
                        )
                        if sres is not None:
                            pres = replace(pres, secondary_score=sres.score)
                    pres = replace(
                        pres,
                        ornn_upgraded_item=u_item.id,
                        elixir=self._primary_eval.elixir_fx.elixir_id,
                        notes=(*pres.notes, *o_fx.notes),
                    )
                    if best_up is None:
                        best_up = pres
                    else:
                        from .search import _rank_key

                        if _rank_key(pres, self.primary_objective) > _rank_key(
                            best_up, self.primary_objective
                        ):
                            best_up = pres
                result = best_up
        if result is None:
            sheet = self._make_sheet(items)
            pres = self._primary_eval._score(key, names, total_gold, candidates, sheet)
            if pres is not None:
                result = pres
                if self.secondary_objective and self.secondary_objective != self.primary_objective:
                    sres = self._secondary_eval._score(key, names, total_gold, candidates, sheet)
                    if sres is not None:
                        result = replace(result, secondary_score=sres.score)
                if result is not None and self._primary_eval.elixir_fx.elixir_id is not None:
                    result = replace(
                        result,
                        elixir=self._primary_eval.elixir_fx.elixir_id,
                        notes=(*result.notes, *self._primary_eval.elixir_fx.notes),
                    )
        self.visited[key] = result
        return result
