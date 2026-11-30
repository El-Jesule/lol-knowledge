"""Text and JSON reports for the build optimizer and the build doctor (OPT-01..OPT-03, INT-05)."""

from __future__ import annotations

from fractions import Fraction
from typing import TYPE_CHECKING, Any

from ..damage import format_number
from .models import BuildResult, OptimizeOutcome

if TYPE_CHECKING:
    from .curve import BackSmoothness, PowerCurveScore
    from .doctor import BuildDiagnosis
    from .scenarios import GameStateReport, ReliabilityReport
    from .thresholds import ThresholdOutcome, ThresholdSpec

RESULT_LABEL = "Calculado"


def _float(value: Fraction | None) -> float | None:
    """Numeric JSON mirror of an exact value (never the source of truth)."""
    return None if value is None else float(value)


def _exact(value: Fraction | None) -> str | None:
    """Exact ``str(Fraction)`` representation for the JSON contract."""
    return None if value is None else str(value)


def _build_dict(build: BuildResult) -> dict[str, Any]:
    out: dict[str, Any] = {
        "items": list(build.items),
        "item_names": list(build.item_names),
        "total_gold": build.total_gold,
        "score": float(build.score),
        "exact_score": str(build.score),
        "label": build.label.value,
        "verified": build.verified,
        "metrics": dict(build.metrics),
        "notes": list(build.notes),
    }
    if build.ornn_upgraded_item is not None:
        out["ornn_upgraded_item"] = build.ornn_upgraded_item
    if build.elixir is not None:
        out["elixir"] = build.elixir
    return out


def _format_build(rank: int, build: BuildResult, objective: str) -> list[str]:
    item_desc = (
        ", ".join(
            f"{item_id} {name}" for item_id, name in zip(build.items, build.item_names, strict=True)
        )
        or "none"
    )
    if objective == "time_to_die":
        if build.metrics.get("survived"):
            score_str = f"SURVIVED (remaining {format_number(build.score)} HP+shield)"
        elif build.metrics.get("time_to_die") is not None:
            score_str = f"died at {format_number(build.score)} s"
        else:
            score_str = f"died at step {format_number(build.score)}"
    elif objective == "duel":
        w = build.metrics.get("winner", "draw_timeout")
        dur = build.metrics.get("duration", 0.0)
        rem_a = build.metrics.get("remaining_health", 0.0)
        rem_b = build.metrics.get("enemy_remaining_health", 0.0)
        if w == "A":
            score_str = f"WIN ({rem_a:.1f} HP left at {dur:.2f} s)"
        elif w == "B":
            score_str = f"LOSS (survived {dur:.2f} s, enemy {rem_b:.1f} HP left)"
        else:
            score_str = f"{str(w).upper()} (A {rem_a:.1f} vs B {rem_b:.1f} HP at {dur:.2f} s)"
    else:
        score_str = format_number(build.score)
    extra_tags = []
    if build.ornn_upgraded_item is not None:
        extra_tags.append(f"ornn={build.ornn_upgraded_item}")
    if build.elixir is not None:
        extra_tags.append(f"elixir={build.elixir}")
    tag_str = f" | {', '.join(extra_tags)}" if extra_tags else ""
    lines = [
        f"  #{rank} [{build.label.value}] {objective}={score_str} | "
        f"gold={build.total_gold}{tag_str} | items: {item_desc}"
    ]
    if build.notes:
        lines.append(f"      notes: {'; '.join(build.notes[:3])}")
    return lines


def format_text(outcome: OptimizeOutcome, display_rounding: str | None = None) -> str:
    from ..damage.report import _resolve_display_rounding, set_display_rounding

    set_display_rounding(_resolve_display_rounding(display_rounding))
    cfg = outcome.constraints
    budget_str = "unlimited" if cfg.budget is None else f"{cfg.budget} g"
    lines = [
        f"optimizer: {outcome.champion} level {outcome.level}, patch {outcome.patch}",
        f"objective: {outcome.objective}",
        f"constraints: slots={cfg.slots}, budget={budget_str}, tier={cfg.tier}, "
        f"require_boots={cfg.require_boots}, only_verified={cfg.only_verified}, "
        f"crit_mode={cfg.crit_mode}, profile={cfg.profile}, jobs={cfg.jobs}",
    ]
    if cfg.secondary_objective is not None:
        lines.append(
            f"secondary objective: {cfg.secondary_objective}"
            + (" (inferred from identity)" if cfg.pareto_with_identity else "")
        )
    if cfg.min_stats:
        lines.append(
            "min stats: "
            + ", ".join(f"{n}={format_number(v)}" for n, v in sorted(cfg.min_stats.items()))
        )
    if cfg.max_stats:
        lines.append(
            "max stats: "
            + ", ".join(f"{n}={format_number(v)}" for n, v in sorted(cfg.max_stats.items()))
        )
    if cfg.required_items:
        lines.append(f"required items: {', '.join(cfg.required_items)}")
    if cfg.forbidden_items:
        lines.append(f"forbidden items: {', '.join(cfg.forbidden_items)}")
    if cfg.threshold_spec is not None:
        spec = cfg.threshold_spec
        window = "unlimited" if spec.max_duration is None else format_number(spec.max_duration)
        lines.append(
            f"threshold: archetype={spec.archetype}, target_hp="
            f"{format_number(spec.target_hp) if spec.target_hp is not None else 'n/a'}, "
            f"margin={format_number(spec.margin)}, window={window} s, "
            f"secondary={spec.secondary_objective}, enemy_cc={len(spec.enemy_cc)} load(s)"
        )
    if cfg.optimize_curve:
        weights = (
            ", ".join(str(weight) for weight in cfg.curve_weights)
            if cfg.curve_weights
            else "default 3,3,2,1,1,1"
        )
        lines.append(f"optimize curve: enabled (prefix weights {weights})")
    if cfg.min_cycles is not None:
        lines.append(f"min cycles: {format_number(cfg.min_cycles)} sustained rotations")
    if cfg.scenario is not None:
        lines.append(f"scenario: {cfg.scenario} (ahead/even/behind branches)")
    if cfg.miss_slots:
        probability = (
            "0 (full failure)"
            if cfg.skillshot_reliability is None
            else format_number(cfg.skillshot_reliability)
        )
        lines.append(
            f"reliability: miss slots {', '.join(cfg.miss_slots)} at hit probability {probability}"
        )
    st = outcome.stats
    lines.append(
        f"search: strategy={st.strategy}, pool={st.candidate_pool_size} "
        f"(verified={st.verified_pool_size}), evaluated={st.states_evaluated}, "
        f"pruned(illegal={st.pruned_illegal}, budget={st.pruned_budget}, beam={st.pruned_beam}), "
        f"elapsed={st.elapsed_ms:.1f} ms"
    )
    lines.append("verified builds (Oficial/Derivado):")
    if outcome.verified_builds:
        for idx, b in enumerate(outcome.verified_builds, start=1):
            lines.extend(_format_build(idx, b, outcome.objective))
    else:
        lines.append("  (none)")
    if not cfg.only_verified:
        lines.append("pending builds (Pendiente de verificación):")
        if outcome.pending_builds:
            for idx, b in enumerate(outcome.pending_builds, start=1):
                lines.extend(_format_build(idx, b, outcome.objective))
        else:
            lines.append("  (none)")
    if outcome.pareto_builds:
        lines.append(
            f"pareto frontier ({outcome.objective}"
            + (f" vs {cfg.secondary_objective}" if cfg.secondary_objective is not None else "")
            + "):"
        )
        for idx, b in enumerate(outcome.pareto_builds, start=1):
            lines.extend(_format_build(idx, b, outcome.objective))
    if outcome.purchase_curve:
        lines.append("purchase curve (OPT-04):")
        for step in outcome.purchase_curve:
            lines.append(
                f"  step {step.order}: +{step.item_id} {step.item_name} ({step.item_gold} g, "
                f"cum {step.cumulative_gold} g) -> {outcome.objective}={format_number(step.score)} "
                f"(+{format_number(step.delta_score)}, "
                f"{format_number(step.score_per_1000g)}/1000g) "
                f"[{step.label.value}]"
            )
    if outcome.gold_checkpoints:
        lines.append("gold checkpoints (OPT-04):")
        for cp in outcome.gold_checkpoints:
            if cp.build is None:
                lines.append(f"  {cp.gold_budget} g: (no legal build within budget)")
            else:
                cp_items = ", ".join(
                    f"{i} {n}" for i, n in zip(cp.build.items, cp.build.item_names, strict=True)
                )
                lines.append(
                    f"  {cp.gold_budget} g: [{cp.build.label.value}] "
                    f"{outcome.objective}={format_number(cp.build.score)} | "
                    f"gold={cp.build.total_gold} | items: {cp_items}"
                )
    for note in outcome.notes:
        lines.append(f"note: {note}")
    if outcome.threshold is not None:
        lines.extend(_format_threshold(outcome.threshold))
    if outcome.curve_scores:
        lines.extend(_format_curve(outcome.curve_scores, outcome.back_smoothness))
    if outcome.reliability is not None:
        lines.extend(_format_reliability(outcome.reliability))
    if outcome.game_state is not None:
        lines.extend(_format_game_state(outcome.game_state))
    lines.append(f"label: {RESULT_LABEL} (weakest verified input: {outcome.label.value})")
    return "\n".join(lines)


def to_dict(outcome: OptimizeOutcome) -> dict[str, Any]:
    cfg = outcome.constraints
    st = outcome.stats
    return {
        "label": RESULT_LABEL,
        "weakest_input_label": outcome.label.value,
        "champion": outcome.champion,
        "level": outcome.level,
        "patch": outcome.patch,
        "objective": outcome.objective,
        "constraints": {
            "budget": cfg.budget,
            "slots": cfg.slots,
            "required_items": list(cfg.required_items),
            "forbidden_items": list(cfg.forbidden_items),
            "require_boots": cfg.require_boots,
            "tier": cfg.tier,
            "only_verified": cfg.only_verified,
            "top": cfg.top,
            "beam_width": cfg.beam_width,
            "pool_limit": cfg.pool_limit,
            "damage_mix_physical": float(cfg.damage_mix_physical),
            "elixir": cfg.elixir,
            "ornn_upgrade": cfg.ornn_upgrade,
            "purchase_curve": cfg.purchase_curve,
            "gold_checkpoints": list(cfg.gold_checkpoints),
            "crit_mode": cfg.crit_mode,
            "profile": cfg.profile,
            "min_stats": {name: str(value) for name, value in sorted(cfg.min_stats.items())},
            "max_stats": {name: str(value) for name, value in sorted(cfg.max_stats.items())},
            "secondary_objective": cfg.secondary_objective,
            "pareto_with_identity": cfg.pareto_with_identity,
            "jobs": cfg.jobs,
            "use_item_actives": cfg.use_item_actives,
            "threshold": _threshold_spec_dict(cfg.threshold_spec),
            "optimize_curve": cfg.optimize_curve,
            "curve_weights": [str(weight) for weight in cfg.curve_weights],
            "min_cycles": _float(cfg.min_cycles),
            "min_cycles_exact": _exact(cfg.min_cycles),
            "scenario": cfg.scenario,
            "miss_slots": list(cfg.miss_slots),
            "skillshot_reliability": _float(cfg.skillshot_reliability),
            "skillshot_reliability_exact": _exact(cfg.skillshot_reliability),
        },
        "search_stats": {
            "candidate_pool_size": st.candidate_pool_size,
            "verified_pool_size": st.verified_pool_size,
            "states_evaluated": st.states_evaluated,
            "pruned_illegal": st.pruned_illegal,
            "pruned_budget": st.pruned_budget,
            "pruned_beam": st.pruned_beam,
            "elapsed_ms": st.elapsed_ms,
            "strategy": st.strategy,
        },
        "verified_builds": [_build_dict(b) for b in outcome.verified_builds],
        "pending_builds": [_build_dict(b) for b in outcome.pending_builds],
        "all_builds": [_build_dict(b) for b in outcome.all_builds],
        "pareto_builds": [_build_dict(b) for b in outcome.pareto_builds],
        "verified_pareto": [_build_dict(b) for b in outcome.verified_pareto],
        "pending_pareto": [_build_dict(b) for b in outcome.pending_pareto],
        "purchase_curve": [
            {
                "order": s.order,
                "item_id": s.item_id,
                "item_name": s.item_name,
                "item_gold": s.item_gold,
                "cumulative_gold": s.cumulative_gold,
                "items_so_far": list(s.items_so_far),
                "score": float(s.score),
                "delta_score": float(s.delta_score),
                "score_per_1000g": float(s.score_per_1000g),
                "label": s.label.value,
                "metrics": dict(s.metrics),
            }
            for s in outcome.purchase_curve
        ],
        "gold_checkpoints": [
            {
                "gold_budget": cp.gold_budget,
                "build": None if cp.build is None else _build_dict(cp.build),
            }
            for cp in outcome.gold_checkpoints
        ],
        "auto_steps": list(outcome.auto_steps),
        "notes": list(outcome.notes),
        "threshold": None if outcome.threshold is None else _threshold_dict(outcome.threshold),
        "curve_metrics": [_curve_dict(score) for score in outcome.curve_scores],
        "back_smoothness": (
            None
            if outcome.back_smoothness is None
            else _back_smoothness_dict(outcome.back_smoothness)
        ),
        "reliability": (
            None if outcome.reliability is None else _reliability_dict(outcome.reliability)
        ),
        "game_state": None if outcome.game_state is None else _game_state_dict(outcome.game_state),
    }


def _threshold_spec_dict(spec: ThresholdSpec | None) -> dict[str, Any] | None:
    """Serialized threshold requirement of the activated threshold mode."""
    if spec is None:
        return None
    return {
        "archetype": spec.archetype,
        "target_hp": _float(spec.target_hp),
        "target_hp_exact": _exact(spec.target_hp),
        "margin": float(spec.margin),
        "margin_exact": str(spec.margin),
        "required_damage": _float(spec.required_damage),
        "required_damage_exact": _exact(spec.required_damage),
        "max_duration": _float(spec.max_duration),
        "max_duration_exact": _exact(spec.max_duration),
        "min_hp_margin": _float(spec.min_hp_margin),
        "min_hp_margin_exact": _exact(spec.min_hp_margin),
        "min_survival_seconds": _float(spec.min_survival_seconds),
        "min_survival_seconds_exact": _exact(spec.min_survival_seconds),
        "secondary_objective": spec.secondary_objective,
        "enemy_cc": [
            {
                "kind": load.kind,
                "seconds": float(load.seconds),
                "seconds_exact": str(load.seconds),
                "source": load.source,
                "tenacity_applies": load.reducible,
            }
            for load in spec.enemy_cc
        ],
        "incoming_hits": [
            {
                "kind": hit.kind,
                "amount": float(hit.amount),
                "amount_exact": str(hit.amount),
                "source": hit.source,
            }
            for hit in spec.incoming_hits
        ],
    }


def _threshold_dict(outcome: ThresholdOutcome) -> dict[str, Any]:
    """Serialized satisficing outcome with exact deficits and the avoided overkill."""
    return {
        "spec": _threshold_spec_dict(outcome.spec),
        "threshold_met": outcome.threshold_met,
        "states_evaluated": outcome.states_evaluated,
        "closest_deficit": {
            name: float(value) for name, value in sorted(outcome.closest_deficit.items())
        },
        "closest_deficit_exact": {
            name: str(value) for name, value in sorted(outcome.closest_deficit.items())
        },
        "notes": list(outcome.notes),
    }


def _curve_dict(score: PowerCurveScore) -> dict[str, Any]:
    """Serialized exact power-curve trajectory (INT-02)."""
    return {
        "items": list(score.items),
        "weights": [str(weight) for weight in score.weights],
        "weights_value": [float(weight) for weight in score.weights],
        "curve_score": float(score.curve_score),
        "curve_score_exact": str(score.curve_score),
        "total_gold": score.total_gold,
        "final_score": _float(score.final_score),
        "final_score_exact": _exact(score.final_score),
        "steps": [
            {
                "prefix_count": step.prefix_count,
                "items": list(step.items),
                "score": float(step.score),
                "score_exact": str(step.score),
                "gold": step.gold,
                "weight": float(step.weight),
                "weight_exact": str(step.weight),
                "weighted_score": float(step.weighted_score),
                "weighted_score_exact": str(step.weighted_score),
            }
            for step in score.steps
        ],
        "notes": list(score.notes),
    }


def _back_smoothness_dict(smoothness: BackSmoothness) -> dict[str, Any]:
    """Serialized recipe-graph smoothness of the leading build (INT-02)."""
    return {
        "items": list(smoothness.items),
        "total_gold": smoothness.total_gold,
        "max_recipe_gap": smoothness.max_recipe_gap,
        "average_component_step": float(smoothness.average_component_step),
        "average_component_step_exact": str(smoothness.average_component_step),
        "breakdown": [
            {
                "item_id": item.item_id,
                "item_name": item.item_name,
                "combine_cost": item.combine_cost,
                "max_recipe_gap": item.max_recipe_gap,
                "average_component_step": float(item.average_component_step),
                "average_component_step_exact": str(item.average_component_step),
                "components": [
                    {"item_id": component.item_id, "name": component.name, "gold": component.gold}
                    for component in item.components
                ],
            }
            for item in smoothness.breakdown
        ],
        "notes": list(smoothness.notes),
    }


def _reliability_dict(report: ReliabilityReport) -> dict[str, Any]:
    """Serialized skillshot reliability comparison (INT-04)."""
    return {
        "miss_slots": list(report.miss_slots),
        "hit_probability": float(report.hit_probability),
        "hit_probability_exact": str(report.hit_probability),
        "failure_probability": float(report.failure_probability),
        "failure_probability_exact": str(report.failure_probability),
        "label": report.label.value,
        "verified": report.verified,
        "best": None
        if report.best is None
        else {"items": list(report.best.items), "item_names": list(report.best.item_names)},
        "most_fragile": None
        if report.most_fragile is None
        else {
            "items": list(report.most_fragile.items),
            "item_names": list(report.most_fragile.item_names),
        },
        "scenarios": [
            {
                "items": list(scenario.items),
                "item_names": list(scenario.item_names),
                "ideal_score": float(scenario.ideal_score),
                "ideal_score_exact": str(scenario.ideal_score),
                "failure_score": float(scenario.failure_score),
                "failure_score_exact": str(scenario.failure_score),
                "expected_score": float(scenario.expected_score),
                "expected_score_exact": str(scenario.expected_score),
                "drop_ratio": _float(scenario.drop_ratio),
                "drop_ratio_exact": _exact(scenario.drop_ratio),
                "label": scenario.label.value,
                "missed_slots": list(scenario.missed_slots),
                "notes": list(scenario.notes),
            }
            for scenario in report.scenarios
        ],
        "notes": list(report.notes),
    }


def _game_state_dict(report: GameStateReport) -> dict[str, Any]:
    """Serialized ahead/even/behind branch pivots (INT-04)."""
    return {
        "champion": report.champion,
        "objective": report.objective,
        "base_level": report.base_level,
        "base_budget": report.base_budget,
        "best_tilt": report.best_tilt,
        "branches": [
            {
                "name": branch.name,
                "level_delta": branch.level_delta,
                "gold_delta": branch.gold_delta,
                "level": branch.level,
                "budget": branch.budget,
                "score": _float(branch.score),
                "score_exact": _exact(branch.score),
                "total_gold": branch.total_gold,
                "verified": branch.verified,
                "added_items": list(branch.added_items),
                "removed_items": list(branch.removed_items),
                "items": list(branch.items),
                "best_build": None if branch.best_build is None else _build_dict(branch.best_build),
                "notes": list(branch.notes),
            }
            for branch in report.branches
        ],
        "notes": list(report.notes),
    }


def _format_threshold(outcome: ThresholdOutcome) -> list[str]:
    spec = outcome.spec
    deficit = ", ".join(
        f"{name} {format_number(value)}" for name, value in sorted(outcome.closest_deficit.items())
    )
    lines = [
        f"threshold (INT-01): archetype={spec.archetype}, met={str(outcome.threshold_met).lower()}",
        f"  target_hp={_or(spec.target_hp)}, required={_or(spec.required_damage)}, "
        f"secondary_objective={spec.secondary_objective}, "
        f"evaluated={outcome.states_evaluated}",
    ]
    if deficit:
        lines.append(f"  closest deficit: {deficit}")
    for note in outcome.notes:
        lines.append(f"  note: {note}")
    return lines


def _format_curve(
    scores: tuple[PowerCurveScore, ...], smoothness: BackSmoothness | None
) -> list[str]:
    lines = ["power curve (INT-02):"]
    for score in scores:
        steps = " -> ".join(
            f"{step.prefix_count}:{format_number(step.score)}" for step in score.steps
        )
        lines.append(
            f"  {', '.join(score.items)}: curve_score={format_number(score.curve_score)} "
            f"(prefixes {steps})"
        )
    if smoothness is not None:
        lines.append(
            f"  back smoothness: max_recipe_gap={smoothness.max_recipe_gap} g, "
            f"average_component_step={format_number(smoothness.average_component_step)} g"
        )
    return lines


def _format_reliability(report: ReliabilityReport) -> list[str]:
    lines = [
        f"reliability (INT-04): miss slots {', '.join(report.miss_slots)} at hit probability "
        f"{format_number(report.hit_probability)}"
    ]
    for scenario in report.scenarios:
        drop = "undefined" if scenario.drop_ratio is None else format_number(scenario.drop_ratio)
        lines.append(
            f"  {', '.join(scenario.items)}: ideal={format_number(scenario.ideal_score)}, "
            f"failure={format_number(scenario.failure_score)}, "
            f"expected={format_number(scenario.expected_score)}, drop_ratio={drop}"
        )
    return lines


def _format_game_state(report: GameStateReport) -> list[str]:
    lines = [f"game state branches (INT-04): best_tilt={report.best_tilt or 'n/a'}"]
    for branch in report.branches:
        items = ", ".join(branch.items) or "none"
        lines.append(
            f"  {branch.name}: level {branch.level} (delta {branch.level_delta}), "
            f"budget {branch.budget} g (delta {branch.gold_delta}), items: {items}"
        )
    return lines


def _or(value: Fraction | None) -> str:
    """Human text for an optional exact value."""
    return "n/a" if value is None else format_number(value)


def format_diagnosis(diagnosis: BuildDiagnosis, display_rounding: str | None = None) -> str:
    """Human-readable build audit with exact values and every declared limitation (INT-05)."""
    from ..damage.report import _resolve_display_rounding, set_display_rounding

    set_display_rounding(_resolve_display_rounding(display_rounding))
    items = (
        ", ".join(
            f"{item_id} {name}"
            for item_id, name in zip(diagnosis.items, diagnosis.item_names, strict=True)
        )
        or "none"
    )
    legal = str(diagnosis.legal).lower()
    if diagnosis.violations:
        legal += f" | violations: {'; '.join(diagnosis.violations)}"
    lines = [
        f"build doctor: {diagnosis.champion} level {diagnosis.level}, "
        f"objective {diagnosis.objective}",
        f"items: {items}",
        f"legal: {legal}",
        f"score: {format_number(diagnosis.score)} [{diagnosis.label.value}]",
    ]
    overkill = diagnosis.overkill
    lines.append(
        f"overkill: damage={_or(overkill.damage)}, target_hp={_or(overkill.target_hp)}, "
        f"surplus={_or(overkill.surplus)}, deficit={_or(overkill.deficit)}, "
        f"threshold_met={overkill.threshold_met}"
    )
    penetration = diagnosis.penetration
    lines.append(
        f"penetration: type={penetration.damage_type}, "
        f"target_resist={_or(penetration.target_resist)}, "
        f"has_percent={penetration.has_percent_penetration}, "
        f"recommendation={penetration.recommendation}"
    )
    resource = diagnosis.resource
    lines.append(
        f"resource: kind={resource.resource_kind}, applicable={resource.applicable}, "
        f"sustainable={resource.sustainable}, cycles_until_oom={_or(resource.cycles_until_oom)}, "
        f"ehp_physical={_or(resource.ehp_physical)}, ehp_magic={_or(resource.ehp_magic)}"
    )
    if resource.bottleneck is not None:
        lines.append(f"bottleneck: {resource.bottleneck}")
    if diagnosis.swaps:
        lines.append("top one-item swaps:")
        for index, swap in enumerate(diagnosis.swaps, start=1):
            lines.append(f"  #{index} {swap.explanation}")
    else:
        lines.append("top one-item swaps: none strictly improves the exact score")
    for note in diagnosis.notes:
        lines.append(f"note: {note}")
    lines.append(f"label: {RESULT_LABEL} (weakest verified input: {diagnosis.label.value})")
    return "\n".join(lines)


def diagnosis_to_dict(diagnosis: BuildDiagnosis) -> dict[str, Any]:
    """JSON-safe build audit with every exact ``Fraction`` kept as a string (INT-05)."""
    overkill = diagnosis.overkill
    penetration = diagnosis.penetration
    resource = diagnosis.resource
    return {
        "label": RESULT_LABEL,
        "weakest_input_label": diagnosis.label.value,
        "champion": diagnosis.champion,
        "level": diagnosis.level,
        "objective": diagnosis.objective,
        "items": list(diagnosis.items),
        "item_names": list(diagnosis.item_names),
        "legal": diagnosis.legal,
        "violations": list(diagnosis.violations),
        "score": float(diagnosis.score),
        "score_exact": str(diagnosis.score),
        "overkill": {
            "damage": _float(overkill.damage),
            "damage_exact": _exact(overkill.damage),
            "target_hp": _float(overkill.target_hp),
            "target_hp_exact": _exact(overkill.target_hp),
            "required_damage": _float(overkill.required_damage),
            "required_damage_exact": _exact(overkill.required_damage),
            "surplus": _float(overkill.surplus),
            "surplus_exact": _exact(overkill.surplus),
            "deficit": _float(overkill.deficit),
            "deficit_exact": _exact(overkill.deficit),
            "threshold_met": overkill.threshold_met,
            "label": overkill.label.value,
            "notes": list(overkill.notes),
        },
        "penetration": {
            "damage_type": penetration.damage_type,
            "target_resist": _float(penetration.target_resist),
            "target_resist_exact": _exact(penetration.target_resist),
            "has_percent_penetration": penetration.has_percent_penetration,
            "percent_item": penetration.percent_item,
            "percent_delta_score": _float(penetration.percent_delta_score),
            "percent_delta_score_exact": _exact(penetration.percent_delta_score),
            "flat_item": penetration.flat_item,
            "flat_delta_score": _float(penetration.flat_delta_score),
            "flat_delta_score_exact": _exact(penetration.flat_delta_score),
            "recommendation": penetration.recommendation,
            "label": penetration.label.value,
            "notes": list(penetration.notes),
        },
        "resource": {
            "evaluated": resource.evaluated,
            "applicable": resource.applicable,
            "resource_kind": resource.resource_kind,
            "resource_name": resource.resource_name,
            "sustainable": resource.sustainable,
            "max_pool": _float(resource.max_pool),
            "max_pool_exact": _exact(resource.max_pool),
            "cost_per_cycle": _float(resource.cost_per_cycle),
            "cost_per_cycle_exact": _exact(resource.cost_per_cycle),
            "net_mana_per_cycle": _float(resource.net_mana_per_cycle),
            "net_mana_per_cycle_exact": _exact(resource.net_mana_per_cycle),
            "cycles_until_oom": _float(resource.cycles_until_oom),
            "cycles_until_oom_exact": _exact(resource.cycles_until_oom),
            "combat_seconds_until_oom": _float(resource.combat_seconds_until_oom),
            "combat_seconds_until_oom_exact": _exact(resource.combat_seconds_until_oom),
            "ehp_physical": _float(resource.ehp_physical),
            "ehp_physical_exact": _exact(resource.ehp_physical),
            "ehp_magic": _float(resource.ehp_magic),
            "ehp_magic_exact": _exact(resource.ehp_magic),
            "ehp_mixed": _float(resource.ehp_mixed),
            "ehp_mixed_exact": _exact(resource.ehp_mixed),
            "time_to_die": _float(resource.time_to_die),
            "time_to_die_exact": _exact(resource.time_to_die),
            "survived": resource.survived,
            "bottleneck": resource.bottleneck,
            "label": resource.label.value,
            "notes": list(resource.notes),
        },
        "swaps": [
            {
                "removed_item": swap.removed_item,
                "added_item": swap.added_item,
                "delta_score": float(swap.delta_score),
                "delta_score_exact": str(swap.delta_score),
                "delta_gold": swap.delta_gold,
                "new_label": swap.new_label.value,
                "explanation": swap.explanation,
            }
            for swap in diagnosis.swaps
        ],
        "notes": list(diagnosis.notes),
    }
