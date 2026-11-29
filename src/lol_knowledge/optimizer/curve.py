"""Power-curve trajectory and back-smoothness analysis for ordered builds (INT-02).

A build is a path, not only a destination: most games are decided while the
champion still holds one or two completed items. This module scores that path.

* :func:`evaluate_power_curve` walks the ordered prefixes (``1`` item,
  ``2`` items, ..., ``k`` items) through the existing optimizer evaluator, so the
  evaluator cache is reused and no subset is measured twice. The exact
  :class:`fractions.Fraction` weighted mean of the prefix scores is the curve
  score, with default weights that emphasize the peaks at one, two and three
  completed items.
* :func:`evaluate_back_smoothness` reads the real recipe graph (``from`` plus
  ``gold``) of the official ``data/current/items.json`` snapshot and reports the
  largest single gold jump and the mean component purchase step.

Every decision is exact ``Fraction`` arithmetic: ``float`` never enters the math
and the report boundary stays outside this module.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..errors import StatsError

#: Default weights for prefix sizes ``1..6``: early peaks matter most, the
#: six-item ceiling still counts exactly once.
DEFAULT_CURVE_WEIGHTS: tuple[Fraction, ...] = (
    Fraction(3),
    Fraction(3),
    Fraction(2),
    Fraction(1),
    Fraction(1),
    Fraction(1),
)

_ITEMS_RELATIVE_PATH = Path("data") / "current" / "items.json"
_OFFICIAL_SOURCE_NOTE = "source: Data Dragon data/current/items.json (Oficial)"


@dataclass(frozen=True)
class PowerCurveStep:
    """One ordered prefix of a build and its exact objective score."""

    prefix_count: int
    items: tuple[str, ...]
    score: Fraction
    gold: int
    weight: Fraction
    weighted_score: Fraction

    def __post_init__(self) -> None:
        if self.prefix_count < 1:
            raise ValueError(f"prefix_count must be >= 1, got {self.prefix_count}")
        if self.prefix_count != len(self.items):
            raise ValueError(
                f"prefix_count {self.prefix_count} does not match {len(self.items)} items"
            )
        if self.gold < 0:
            raise ValueError(f"prefix gold must be >= 0, got {self.gold}")
        if self.weight < 0:
            raise ValueError(f"prefix weight must be >= 0, got {self.weight}")


@dataclass(frozen=True)
class PowerCurveScore:
    """Exact trajectory score of one ordered build (INT-02).

    ``items`` keeps the requested purchase order, while each step records the
    prefix evaluated for it. Comparisons are only meaningful for builds of the
    same length evaluated under the same objective and constraints.
    """

    items: tuple[str, ...]
    weights: tuple[Fraction, ...]
    steps: tuple[PowerCurveStep, ...]
    curve_score: Fraction
    total_gold: int
    notes: tuple[str, ...] = ()

    @property
    def final_score(self) -> Fraction | None:
        """Score of the full build (the last prefix), or ``None`` when empty."""
        return self.steps[-1].score if self.steps else None


@dataclass(frozen=True)
class RecipeComponent:
    """One direct component of an item recipe, with its official gold."""

    item_id: str
    name: str
    gold: int


@dataclass(frozen=True)
class ItemRecipeBreakdown:
    """Exact recipe cost anatomy of one item in an ordered build."""

    item_id: str
    item_name: str
    components: tuple[RecipeComponent, ...]
    combine_cost: int
    max_recipe_gap: int
    average_component_step: Fraction


@dataclass(frozen=True)
class BackSmoothness:
    """Recipe-graph smoothness of one ordered build (INT-02).

    ``max_recipe_gap`` is the largest single gold jump required by any item in
    the build; ``average_component_step`` is the exact mean gold of every
    component purchase step across the whole build.
    """

    items: tuple[str, ...]
    total_gold: int
    max_recipe_gap: int
    average_component_step: Fraction
    breakdown: tuple[ItemRecipeBreakdown, ...]
    notes: tuple[str, ...] = ()


def _coerce_weight(value: Fraction | int, index: int) -> Fraction:
    if isinstance(value, bool):
        raise ValueError(f"curve weight {index} must be an int or Fraction, got {value!r}")
    if isinstance(value, Fraction):
        weight = value
    elif isinstance(value, int):
        weight = Fraction(value)
    else:
        raise ValueError(f"curve weight {index} must be an int or Fraction, got {value!r}")
    if weight < 0:
        raise ValueError(f"curve weight {index} must be >= 0, got {weight}")
    return weight


def _resolve_weights(
    weights: Sequence[Fraction | int] | None, prefix_count: int
) -> tuple[Fraction, ...]:
    source = DEFAULT_CURVE_WEIGHTS if weights is None else tuple(weights)
    if not source:
        raise ValueError("curve weights must not be empty")
    exact = tuple(_coerce_weight(value, index) for index, value in enumerate(source))
    if not any(weight > 0 for weight in exact):
        raise ValueError("at least one curve weight must be positive")
    if prefix_count > len(exact):
        raise ValueError(
            f"a {prefix_count}-item build needs at least {prefix_count} curve weights, "
            f"got {len(exact)}"
        )
    return exact[:prefix_count]


def evaluate_power_curve(
    evaluator: Any,
    item_ids: Sequence[str],
    *,
    weights: Sequence[Fraction | int] | None = None,
) -> PowerCurveScore | None:
    """Score the ordered prefixes of ``item_ids`` exactly (INT-02).

    Every prefix is evaluated through the optimizer evaluator, reusing its cache
    when one is available. ``None`` means the evaluator rejected at least one
    prefix (for example an illegal build); a partial curve is never invented.
    An empty build is valid and yields a zero curve score with no steps.
    """
    ordered = tuple(str(item_id) for item_id in item_ids)
    applied = _resolve_weights(weights, len(ordered))
    if not ordered:
        return PowerCurveScore(
            items=(),
            weights=(),
            steps=(),
            curve_score=Fraction(0),
            total_gold=0,
            notes=("empty build: no prefixes to evaluate, so curve_score is 0 by definition",),
        )

    steps: list[PowerCurveStep] = []
    for prefix_count in range(1, len(ordered) + 1):
        prefix = ordered[:prefix_count]
        build = evaluator.evaluate(prefix)
        if build is None:
            return None
        weight = applied[prefix_count - 1]
        steps.append(
            PowerCurveStep(
                prefix_count=prefix_count,
                items=prefix,
                score=build.score,
                gold=build.total_gold,
                weight=weight,
                weighted_score=build.score * weight,
            )
        )

    total_weight = sum(applied, Fraction(0))
    curve_score = sum((step.weighted_score for step in steps), Fraction(0)) / total_weight
    weights_text = ", ".join(str(weight) for weight in applied)
    notes = (
        "curve_score is the exact weighted mean of the ordered prefix scores; "
        f"weights ({weights_text}) apply to prefixes 1..{len(ordered)}",
        "each prefix is scored by the optimizer evaluator and its cache; the final prefix "
        "carries the full-build ceiling and comparisons are only meaningful for builds of "
        "the same length under the same objective",
    )
    return PowerCurveScore(
        items=ordered,
        weights=applied,
        steps=tuple(steps),
        curve_score=curve_score,
        total_gold=steps[-1].gold,
        notes=notes,
    )


def curve_rank_key(score: PowerCurveScore) -> tuple[Any, ...]:
    """Deterministic ordering key: higher is better.

    Higher ``curve_score`` wins, then the cheaper build, then canonical numeric
    item ids, matching the optimizer's canonical tie-break.
    """
    return (
        score.curve_score,
        -score.total_gold,
        tuple(-int(item_id) for item_id in sorted(score.items, key=int)),
    )


def rank_by_curve(scores: Sequence[PowerCurveScore]) -> tuple[PowerCurveScore, ...]:
    """Sort curve scores by :func:`curve_rank_key` (best first, deterministic)."""
    return tuple(sorted(scores, key=curve_rank_key, reverse=True))


def _load_catalog(catalog: Path | Mapping[str, Mapping[str, Any]]) -> Mapping[str, Any]:
    if isinstance(catalog, Mapping):
        return catalog
    if not isinstance(catalog, Path):
        raise TypeError(
            "catalog must be a mapping of item id to item data or a Path to items.json, "
            f"got {type(catalog)!r}"
        )
    path = catalog / _ITEMS_RELATIVE_PATH if catalog.is_dir() else catalog
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise StatsError(f"cannot read the item catalog {path.as_posix()}: {exc}") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StatsError(f"the item catalog is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(payload, Mapping):
        raise StatsError("the item catalog must be a JSON object keyed by item id")
    return payload


def _catalog_entry(entries: Mapping[str, Any], item_id: str) -> Mapping[str, Any]:
    entry = entries.get(item_id)
    if entry is None:
        raise StatsError(f"item {item_id!r} is not in the Data Dragon item catalog")
    if not isinstance(entry, Mapping):
        raise StatsError(f"item {item_id!r} must be a JSON object in the item catalog")
    return entry


def _item_name(entry: Mapping[str, Any], item_id: str) -> str:
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise StatsError(f"item {item_id!r} must declare a non-empty name")
    return name


def _gold_total(entry: Mapping[str, Any], item_id: str) -> int:
    gold = entry.get("gold")
    if not isinstance(gold, Mapping):
        raise StatsError(f"item {item_id!r} must declare a gold object")
    total = gold.get("total")
    if isinstance(total, bool) or not isinstance(total, int):
        raise StatsError(f"item {item_id!r} gold.total must be an integer, got {total!r}")
    if total < 0:
        raise StatsError(f"item {item_id!r} gold.total must be >= 0, got {total}")
    return total


def _declared_combine_cost(entry: Mapping[str, Any], item_id: str) -> int | None:
    gold = entry.get("gold")
    base = gold.get("base") if isinstance(gold, Mapping) else None
    if base is None:
        return None
    if isinstance(base, bool) or not isinstance(base, int):
        raise StatsError(f"item {item_id!r} gold.base must be an integer, got {base!r}")
    if base < 0:
        raise StatsError(f"item {item_id!r} gold.base must be >= 0, got {base}")
    return base


def _components(
    entries: Mapping[str, Any], entry: Mapping[str, Any], item_id: str
) -> tuple[RecipeComponent, ...]:
    raw = entry.get("from")
    if raw is None:
        return ()
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        raise StatsError(f"item {item_id!r} 'from' must be a list of item ids")
    components: list[RecipeComponent] = []
    for component_id in raw:
        if not isinstance(component_id, str) or not component_id:
            raise StatsError(f"item {item_id!r} has an invalid component id {component_id!r}")
        component_entry = _catalog_entry(entries, component_id)
        components.append(
            RecipeComponent(
                item_id=component_id,
                name=_item_name(component_entry, component_id),
                gold=_gold_total(component_entry, component_id),
            )
        )
    return tuple(components)


def evaluate_back_smoothness(
    item_ids: Sequence[str],
    catalog: Path | Mapping[str, Mapping[str, Any]],
) -> BackSmoothness:
    """Read the official recipe graph and report the back smoothness (INT-02).

    ``catalog`` is either the parsed ``data/current/items.json`` mapping (item id
    to item object) or a :class:`~pathlib.Path` to that file, or to the
    repository root that contains it. The official ``from`` and ``gold`` fields
    are validated before use; malformed snapshot data raises :class:`StatsError`
    instead of producing a plausible number.

    Per item, ``max_recipe_gap`` is the largest of its direct component golds and
    its combination cost (a basic item is bought in a single back). The mean
    component step averages every direct component purchase across the build.
    """
    entries = _load_catalog(catalog)
    ordered = tuple(str(item_id) for item_id in item_ids)
    breakdown: list[ItemRecipeBreakdown] = []
    steps: list[int] = []
    total_gold = 0
    for item_id in ordered:
        entry = _catalog_entry(entries, item_id)
        name = _item_name(entry, item_id)
        item_gold = _gold_total(entry, item_id)
        components = _components(entries, entry, item_id)
        component_gold = [component.gold for component in components]
        component_total = sum(component_gold)
        if component_total > item_gold:
            raise StatsError(
                f"item {item_id!r} ({name}) components cost {component_total} gold, "
                f"more than its total gold {item_gold}"
            )
        if components:
            combine_cost = item_gold - component_total
            declared = _declared_combine_cost(entry, item_id)
            if declared is not None and declared != combine_cost:
                raise StatsError(
                    f"item {item_id!r} ({name}) declares combination cost {declared}, but "
                    f"its recipe implies {combine_cost}; the official catalog is inconsistent"
                )
            item_gap = max(*component_gold, combine_cost)
            item_average = Fraction(component_total, len(components))
            steps.extend(component_gold)
        else:
            combine_cost = 0
            item_gap = item_gold
            item_average = Fraction(item_gold)
            steps.append(item_gold)
        total_gold += item_gold
        breakdown.append(
            ItemRecipeBreakdown(
                item_id=item_id,
                item_name=name,
                components=components,
                combine_cost=combine_cost,
                max_recipe_gap=item_gap,
                average_component_step=item_average,
            )
        )

    average_step = Fraction(sum(steps), len(steps)) if steps else Fraction(0)
    max_gap = max((item.max_recipe_gap for item in breakdown), default=0)
    notes = [
        "max_recipe_gap is the largest single gold jump among direct recipe components "
        "and the combination cost of each item; a basic item is acquired in one back",
        "average_component_step is the exact mean gold of every component purchase step; "
        "duplicate component ids count once per purchase and combination costs are "
        "reported separately in the per-item breakdown",
        _OFFICIAL_SOURCE_NOTE,
    ]
    if not ordered:
        notes.append("empty build: zero gold, zero gaps and no recipe steps")
    return BackSmoothness(
        items=ordered,
        total_gold=total_gold,
        max_recipe_gap=max_gap,
        average_component_step=average_step,
        breakdown=tuple(breakdown),
        notes=tuple(notes),
    )
