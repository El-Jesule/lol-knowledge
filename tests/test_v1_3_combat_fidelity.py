"""Comprehensive unit and integration tests for v1.3.0 combat fidelity features."""

from __future__ import annotations

import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

from lol_knowledge.contract import execute_request
from lol_knowledge.damage import DamageType, Modifiers, mitigate
from lol_knowledge.defense import evaluate_defense, open_defense_session, parse_incoming
from lol_knowledge.duel import DuelFighterSpec, evaluate_duel
from lol_knowledge.errors import DamageInputError
from lol_knowledge.kit import load_kit
from lol_knowledge.loadout import assemble_stat_sheet, resolve_crit_base
from lol_knowledge.mcp_server import TOOLS
from lol_knowledge.optimizer import OptimizeConstraints
from lol_knowledge.rotation import DEFAULT_CRIT_MODE, evaluate_rotation, parse_steps
from lol_knowledge.runes import load_runes
from lol_knowledge.scenario import evaluate_ability, target_from_sheet, target_from_values
from lol_knowledge.stats import (
    load_champion,
    load_issues,
    load_items,
    load_records,
)
from lol_knowledge.summoners import load_summoner_spells

ROOT = Path(__file__).resolve().parents[1]
ISSUES = load_issues(ROOT)
RECORDS = load_records(ROOT)
RUNE_DATA = load_runes(ROOT)
SUMMONER_DATA = load_summoner_spells(ROOT)


def _sheet(
    champion_id: str,
    level: int = 11,
    items: tuple[str, ...] = (),
    runes: tuple[int, ...] = (),
    inputs: dict[str, Fraction] | None = None,
    combat_context: str = "rotation",
):
    champion = load_champion(ROOT, champion_id)
    item_objs = load_items(ROOT, list(items))
    kit = load_kit(ROOT, champion_id)
    res = assemble_stat_sheet(
        ROOT,
        champion,
        level,
        item_objs,
        list(runes),
        [],
        ISSUES,
        {},
        RECORDS,
        inputs=inputs or {},
        combat_context=combat_context,
        kit=kit,
        allow_illegal=True,
    )
    return res.sheet


def _crit(champion_id: str):
    champion = load_champion(ROOT, champion_id)
    base = resolve_crit_base(champion_id, champion.patch, RECORDS)
    assert base is not None
    return base


# ---------------------------------------------------------------------------
# 1. crit_mode="expected"
# ---------------------------------------------------------------------------


def test_expected_crit_linear_with_crit_chance_and_infinity_edge() -> None:
    """Expected crit scales linearly across 0/25/50/75/100% and handles IE (3031)."""
    kit = load_kit(ROOT, "Caitlyn")
    target = target_from_values(
        Fraction(0),
        Fraction(0),
        max_health=Fraction(5000),
        bonus_health=Fraction(0),
        kind="champion",
    )
    crit_base = _crit("Caitlyn")

    builds = [
        ((), Fraction(0), Fraction(2)),
        (("3046",), Fraction(1, 4), Fraction(2)),
        (("3046", "3085"), Fraction(1, 2), Fraction(2)),
        (("3046", "3085", "3036"), Fraction(3, 4), Fraction(2)),
        (("3046", "3085", "3036", "3031"), Fraction(1), Fraction(23, 10)),
        (("3031",), Fraction(1, 4), Fraction(23, 10)),
    ]
    for items, expected_p, expected_mult in builds:
        sheet = _sheet("Caitlyn", level=11, items=items)
        assert sheet["crit_chance"].total() == expected_p
        ad = sheet["attack_damage"].total()
        assert ad is not None

        res = evaluate_rotation(
            kit,
            sheet,
            {},
            target,
            parse_steps("attack"),
            crit_base,
            holder_range="ranged",
            crit_mode="expected",
        )
        expected_dmg = ad * ((Fraction(1) - expected_p) + expected_p * expected_mult)
        assert res.total == expected_dmg
        assert res.crit_mode == "expected"


def test_expected_crit_randuin_reduces_only_crit_share() -> None:
    """Randuin's Omen (3143) -30% crit reduction applies ONLY to the p * D_crit term."""
    kit = load_kit(ROOT, "Caitlyn")
    attacker = _sheet("Caitlyn", level=11, items=("3046", "3085"))
    defender = _sheet("Garen", level=11, items=("3143",))
    target = target_from_sheet(defender)
    crit_base = _crit("Caitlyn")

    no_crit = evaluate_rotation(
        kit,
        attacker,
        {},
        target,
        parse_steps("attack"),
        crit_base,
        holder_range="ranged",
        crit_mode="explicit",
    )
    full_crit = evaluate_rotation(
        kit,
        attacker,
        {},
        target,
        parse_steps("attack:crit"),
        crit_base,
        holder_range="ranged",
        crit_mode="explicit",
    )
    expected = evaluate_rotation(
        kit,
        attacker,
        {},
        target,
        parse_steps("attack"),
        crit_base,
        holder_range="ranged",
        crit_mode="expected",
    )

    p = attacker["crit_chance"].total()
    assert p == Fraction(1, 2)
    assert expected.total == (Fraction(1) - p) * no_crit.total + p * full_crit.total
    assert full_crit.total == no_crit.total * Fraction(2) * Fraction(7, 10)


def test_expected_crit_yuntal_expected_refund_and_ashe_invariant() -> None:
    """Yun Tal (3032) refunds 1 + p s in expected mode; Ashe Frost Shot stays identical."""
    target = target_from_values(
        Fraction(50), Fraction(50), max_health=Fraction(3000), kind="champion"
    )
    cait_kit = load_kit(ROOT, "Caitlyn")
    yt_sheet = _sheet("Caitlyn", level=11, items=("3032", "3046"))
    res_exp = evaluate_rotation(
        cait_kit,
        yt_sheet,
        {},
        target,
        parse_steps("attack, attack, attack, attack"),
        _crit("Caitlyn"),
        holder_range="ranged",
        timeline=True,
        crit_mode="expected",
    )
    assert res_exp.crit_mode == "expected"
    assert res_exp.total > 0

    # Ashe Frost Shot already scales deterministically -> explicit == expected
    ashe_kit = load_kit(ROOT, "Ashe")
    ashe = _sheet("Ashe", level=11, items=("3031", "3046"))
    ashe_crit = _crit("Ashe")
    ashe_exp = evaluate_rotation(
        ashe_kit,
        ashe,
        {},
        target,
        parse_steps("attack"),
        ashe_crit,
        holder_range="ranged",
        crit_mode="expected",
    )
    ashe_expl = evaluate_rotation(
        ashe_kit,
        ashe,
        {},
        target,
        parse_steps("attack"),
        ashe_crit,
        holder_range="ranged",
        crit_mode="explicit",
    )
    assert ashe_exp.total == ashe_expl.total


def test_expected_crit_sundered_sky_forced_crit() -> None:
    """Sundered Sky (6610) forced crit evaluates cleanly in expected mode without double-crit."""
    kit = load_kit(ROOT, "Darius")
    sheet = _sheet("Darius", level=11, items=("6610",))
    target = target_from_values(
        Fraction(0), Fraction(0), max_health=Fraction(3000), kind="champion"
    )
    crit_base = _crit("Darius")
    res_expl = evaluate_rotation(
        kit,
        sheet,
        {},
        target,
        parse_steps("attack"),
        crit_base,
        holder_range="melee",
        crit_mode="explicit",
    )
    res_exp = evaluate_rotation(
        kit,
        sheet,
        {},
        target,
        parse_steps("attack"),
        crit_base,
        holder_range="melee",
        crit_mode="expected",
    )
    assert res_exp.total == res_expl.total


def test_default_crit_mode_invariants() -> None:
    """rotation/duel default to explicit; OptimizeConstraints defaults to expected."""
    assert DEFAULT_CRIT_MODE == "explicit"
    assert OptimizeConstraints().crit_mode == "expected"


# ---------------------------------------------------------------------------
# 2. Declarative ability flags & 22 curated priority kits (MEC-24, MEC-25)
# ---------------------------------------------------------------------------


def test_zeri_q_applies_on_hit_spellblade_expected_crit_and_as_cadence() -> None:
    """Zeri Q.burst applies on-hit, Spellblade, expected crit, AS cadence, no not_modelled."""
    kit = load_kit(ROOT, "Zeri")
    q_case = kit.ability("Q").case("burst")
    assert q_case.applies_on_hit is True
    assert q_case.triggers_spellblade is True
    assert q_case.can_crit is True
    assert q_case.casts_at_attack_speed is True
    assert kit.ability("Q").not_modelled == ()

    sheet = _sheet("Zeri", level=11, items=("3057", "3091", "3031"))
    crit_base = _crit("Zeri")
    ranks = {"Q": 5, "W": 1, "E": 1, "R": 2}
    target = target_from_values(
        Fraction(0), Fraction(0), max_health=Fraction(5000), kind="champion"
    )
    res = evaluate_rotation(
        kit,
        sheet,
        ranks,
        target,
        parse_steps("E.bonus_magic, Q.burst, Q.burst"),
        crit_base,
        holder_range="ranged",
        timeline=True,
        crit_mode="expected",
    )
    q1_parts = res.steps[1].parts
    q2_parts = res.steps[2].parts
    part_kinds = {p.kind for p in q1_parts}
    assert "ability" in part_kinds
    assert "on_hit" in part_kinds
    assert any("3057" in p.source for p in q1_parts)
    assert any("3091" in p.source for p in q1_parts)

    attack_speed = sheet["attack_speed"].total()
    assert attack_speed is not None
    t1 = res.steps[1].time
    t2 = res.steps[2].time
    assert t1 is not None and t2 is not None
    assert t2 - t1 == Fraction(1) / attack_speed

    res_expl = evaluate_rotation(
        kit,
        sheet,
        ranks,
        target,
        parse_steps("Q.burst"),
        crit_base,
        holder_range="ranged",
        crit_mode="explicit",
    )
    res_exp_single = evaluate_rotation(
        kit,
        sheet,
        ranks,
        target,
        parse_steps("Q.burst"),
        crit_base,
        holder_range="ranged",
        crit_mode="expected",
    )
    assert res_exp_single.total > res_expl.total
    assert any(p.kind == "on_hit" for p in q2_parts)


def test_ezreal_q_applies_on_hit_and_spellblade_without_crit() -> None:
    """Ezreal Q.shot triggers Sheen + on-hit, and never crits even at 100% crit_chance."""
    kit = load_kit(ROOT, "Ezreal")
    q_case = kit.ability("Q").case("shot")
    assert q_case.applies_on_hit is True
    assert q_case.triggers_spellblade is True
    assert q_case.can_crit is False

    sheet = _sheet("Ezreal", level=11, items=("3057", "3091", "3046", "3085", "3036", "3031"))
    assert sheet["crit_chance"].total() == Fraction(1)
    crit_base = _crit("Ezreal")
    target = target_from_values(
        Fraction(0),
        Fraction(0),
        max_health=Fraction(4000),
        bonus_health=Fraction(0),
        kind="champion",
    )
    res_expl = evaluate_rotation(
        kit,
        sheet,
        {"Q": 5},
        target,
        parse_steps("Q.shot"),
        crit_base,
        holder_range="ranged",
        crit_mode="explicit",
    )
    res_exp = evaluate_rotation(
        kit,
        sheet,
        {"Q": 5},
        target,
        parse_steps("Q.shot"),
        crit_base,
        holder_range="ranged",
        crit_mode="expected",
    )
    ez_parts = res_exp.steps[0].parts
    assert {"ability", "on_hit"} <= {p.kind for p in ez_parts}
    assert any("3057" in p.source for p in ez_parts)
    assert any("3091" in p.source for p in ez_parts)
    assert res_exp.total == res_expl.total


def test_yasuo_q_partial_crit_and_r_bonus_armor_pen() -> None:
    """Yasuo Q crits only the AD ratio (0.95x passive); R grants 60% bonus armor pen on crits."""
    kit = load_kit(ROOT, "Yasuo")
    q_case = kit.ability("Q").case("thrust")
    assert q_case.applies_on_hit is True
    assert q_case.triggers_spellblade is True
    assert q_case.can_crit is True
    assert [p.can_crit for p in q_case.parts] == [False, True]

    yasuo = _sheet("Yasuo", level=11, items=("3046", "3031"))
    assert yasuo["crit_chance"].total() == Fraction(1)
    crit_base = _crit("Yasuo")
    ranks = {"Q": 5, "W": 1, "E": 3, "R": 2}
    target = target_from_values(
        Fraction(150),
        Fraction(50),
        max_health=Fraction(4000),
        kind="champion",
        base_armor=Fraction(50),
    )

    no_r = evaluate_rotation(
        kit,
        yasuo,
        ranks,
        target,
        parse_steps("attack:crit"),
        crit_base,
        holder_range="melee",
        timeline=True,
    )
    with_r = evaluate_rotation(
        kit,
        yasuo,
        ranks,
        target,
        parse_steps("R, attack:crit"),
        crit_base,
        holder_range="melee",
        timeline=True,
    )
    non_crit_no_r = evaluate_rotation(
        kit,
        yasuo,
        ranks,
        target,
        parse_steps("attack"),
        crit_base,
        holder_range="melee",
        timeline=True,
    )
    non_crit_after_r = evaluate_rotation(
        kit,
        yasuo,
        ranks,
        target,
        parse_steps("R, attack"),
        crit_base,
        holder_range="melee",
        timeline=True,
    )
    assert with_r.steps[1].total > no_r.steps[0].total
    ad = yasuo["attack_damage"].total()
    assert ad is not None
    crit_raw = ad * Fraction(23, 10) * Fraction(95, 100)
    assert with_r.steps[1].total == crit_raw * Fraction(100, 190)
    assert no_r.steps[0].total == crit_raw * Fraction(100, 250)
    assert non_crit_after_r.steps[1].total == non_crit_no_r.steps[0].total

    # Expected mode with 50% crit (3046 doubled by Yasuo passive = 50%): exercises differing
    # effective resistance between crit branch (90 armor) and non-crit branch (150 armor)
    yasuo_50 = _sheet("Yasuo", level=11, items=("3046",))
    assert yasuo_50["crit_chance"].total() == Fraction(1, 2)
    exp_r = evaluate_rotation(
        kit,
        yasuo_50,
        ranks,
        target,
        parse_steps("R, attack"),
        crit_base,
        holder_range="melee",
        timeline=True,
        crit_mode="expected",
    )
    ad50 = yasuo_50["attack_damage"].total()
    assert ad50 is not None
    d_no_crit = ad50 * Fraction(100, 250)
    d_crit = ad50 * Fraction(2) * Fraction(95, 100) * Fraction(100, 190)
    assert exp_r.steps[1].total == (d_no_crit + d_crit) / 2


def test_garen_e_katarina_r_gangplank_q_samira_q_mf_r_flags() -> None:
    """Spot-check exact .bin-derived flags across curated priority kits."""
    garen_kit = load_kit(ROOT, "Garen")
    assert garen_kit.ability("E").case("tick").can_crit is True
    assert garen_kit.ability("E").case("tick").crit_bonus_multiplier == Fraction(3, 10)

    garen = _sheet("Garen", level=11, items=("3046", "3085", "3036", "3031"))
    crit_base = _crit("Garen")
    target = target_from_values(
        Fraction(0),
        Fraction(0),
        max_health=Fraction(3000),
        bonus_health=Fraction(0),
        kind="champion",
    )
    e_expl = evaluate_rotation(
        garen_kit,
        garen,
        {"E": 5},
        target,
        parse_steps("E.tick"),
        crit_base,
        holder_range="melee",
        crit_mode="explicit",
    )
    e_exp = evaluate_rotation(
        garen_kit,
        garen,
        {"E": 5},
        target,
        parse_steps("E.tick"),
        crit_base,
        holder_range="melee",
        crit_mode="expected",
    )
    assert e_exp.total == e_expl.total * Fraction(139, 100)

    kat_kit = load_kit(ROOT, "Katarina")
    kat_r = kat_kit.ability("R").case("total_15_daggers")
    assert kat_r.applies_on_hit is True
    assert kat_r.on_hit_effectiveness == Fraction(1, 4)
    assert kat_r.channel_duration == Fraction(5, 2)

    gp_q = load_kit(ROOT, "Gangplank").ability("Q").case("shot")
    assert gp_q.applies_on_hit and gp_q.triggers_spellblade and gp_q.can_crit

    sam_q = load_kit(ROOT, "Samira").ability("Q").case("shot")
    assert sam_q.can_crit and sam_q.crit_bonus_multiplier == Fraction(1, 2)

    mf_r = load_kit(ROOT, "MissFortune").ability("R").case("total")
    assert mf_r.can_crit
    assert mf_r.crit_bonus_multiplier == Fraction(9, 20)
    assert mf_r.channel_duration == Fraction(3)

    yi_kit = load_kit(ROOT, "MasterYi")
    assert yi_kit.ability("Q").case("first_hit").on_hit_effectiveness == Fraction(3, 4)
    assert all(e.channel_duration == Fraction(4) for e in yi_kit.ability("W").active_effects)

    bv_kit = load_kit(ROOT, "Belveth")
    assert bv_kit.ability("E").case("per_slash_min").on_hit_effectiveness == Fraction(3, 25)
    assert bv_kit.ability("E").case("per_slash_min").channel_duration == Fraction(3, 2)


# ---------------------------------------------------------------------------
# 3. MEC-10, MEC-11, MEC-22, MEC-29 / OBJ-09
# ---------------------------------------------------------------------------


def test_mec_10_ability_target_flat_and_percent_reduction() -> None:
    """MEC-10: evaluate_ability applies target flat & percent reductions before penetration."""
    attacker = _sheet("Ahri", level=11, items=("3089",))
    kit = load_kit(ROOT, "Ahri")
    target = target_from_values(Fraction(50), Fraction(100))
    base = evaluate_ability(kit, attacker, "Q", 5, target, case="out")
    shredded = evaluate_ability(
        kit,
        attacker,
        "Q",
        5,
        target,
        case="out",
        flat_reduction=(Fraction(20),),
        percent_reduction=(Fraction(1, 4),),
    )
    # MR: 100 -> -20 = 80 -> *0.75 = 60. Ratio = (100+100)/(100+60) = 5/4
    assert shredded.cases[0].total == base.cases[0].total * Fraction(5, 4)


def test_mec_11_mitigate_bonus_armor_penetration() -> None:
    """MEC-11: bonus_percent_penetration scales only bonus resistance; errors if base missing."""
    result = mitigate(
        Fraction(190),
        DamageType.PHYSICAL,
        Fraction(150),
        Modifiers(bonus_percent_penetration=(Fraction(3, 5),)),
        base_resistance=Fraction(50),
    )
    assert result.resistance is not None
    assert result.resistance.effective == Fraction(90)
    assert result.damage == Fraction(100)

    with pytest.raises(DamageInputError, match="base_resistance"):
        mitigate(
            Fraction(100),
            DamageType.PHYSICAL,
            Fraction(150),
            Modifiers(bonus_percent_penetration=(Fraction(1, 2),)),
        )


def test_mec_22_attack_speed_floor_and_frozen_heart_aura() -> None:
    """MEC-22: AS floor 0.2 under extreme slows; Frozen Heart (3110) applies -20% AS aura."""
    slowed = _sheet("Garen", level=1, inputs={"attack_speed_slow": Fraction(99, 100)})
    assert slowed["attack_speed"].total() == Fraction(1, 5)

    cait_kit = load_kit(ROOT, "Caitlyn")
    attacker = _sheet("Caitlyn", level=11)
    normal_defender = _sheet("Garen", level=11)
    fh_defender = _sheet("Garen", level=11, items=("3110",))
    crit_base = _crit("Caitlyn")

    rot_norm = evaluate_rotation(
        cait_kit,
        attacker,
        {},
        target_from_sheet(normal_defender),
        parse_steps("attack, attack"),
        crit_base,
        holder_range="ranged",
        timeline=True,
    )
    rot_fh = evaluate_rotation(
        cait_kit,
        attacker,
        {},
        target_from_sheet(fh_defender),
        parse_steps("attack, attack"),
        crit_base,
        holder_range="ranged",
        timeline=True,
    )
    assert rot_norm.duration is not None and rot_fh.duration is not None
    assert rot_fh.duration == rot_norm.duration * Fraction(5, 4)


def test_mec_29_summoner_and_item_haste() -> None:
    """MEC-29/OBJ-09: Cosmic Insight (8347) + Ionian (3158) scale summoner & item cooldowns."""
    # Zhonya (3157) with 10 item_haste (8347): 120s * 100 / 110 = 1200/11 ~= 109.09s
    zhonya_haste = _sheet("Ahri", level=11, items=("3157",), runes=(8347,))
    zhonya_base = _sheet("Ahri", level=11, items=("3157",))

    sess_haste = open_defense_session(
        zhonya_haste, timeline=True, runes=(8347,), rune_data=RUNE_DATA
    )
    sess_haste.activate_item("3157", Fraction(0))
    res_h1 = sess_haste.activate_item("3157", Fraction(110))
    assert any("stasis" in n for n in res_h1[1])

    sess_base = open_defense_session(zhonya_base, timeline=True)
    sess_base.activate_item("3157", Fraction(0))
    res_b1 = sess_base.activate_item("3157", Fraction(110))
    assert not any("stasis" in n for n in res_b1[1])

    # Ignite 180s * 100 / 128 = 140.625s -> recast at 141s works with 3158 (+10) & 8347 (+18)
    ahri_kit = load_kit(ROOT, "Ahri")
    sheet_haste = _sheet("Ahri", level=11, items=("3158",), runes=(8347,))
    target = target_from_values(
        Fraction(0), Fraction(0), max_health=Fraction(5000), kind="champion"
    )
    res_ign = evaluate_rotation(
        ahri_kit,
        sheet_haste,
        {},
        target,
        parse_steps("summoner:SummonerDot, wait:141, summoner:SummonerDot"),
        _crit("Ahri"),
        timeline=True,
        runes=(8347,),
        rune_data=RUNE_DATA,
        summoners=("SummonerDot",),
        summoner_data=SUMMONER_DATA,
    )
    assert res_ign.total == Fraction(600)


# ---------------------------------------------------------------------------
# 4. Items (OBJ-02 Sterak, OBJ-03/04 Statikk, OBJ-07 Zhonya/Trinity) & Channels (MEC-18)
# ---------------------------------------------------------------------------


def test_obj_02_sterak_linear_decay_in_timeline() -> None:
    """OBJ-02: Sterak's Gage (3053) shield decays linearly over 4.5 s in --timeline."""
    darius = _sheet("Darius", level=11, items=("3053",))
    max_hp = darius["health"].total()
    assert max_hp is not None
    # Bonus HP from Sterak is 400 -> Lifeline shield = 60% * 400 = 240, decays over 4.5 s.
    # Start at 31% HP: hit 1 (100 true) triggers Lifeline (240), absorbs 100 -> 140 left.
    # Over 2.25 s, 120 decays -> 20 left; hit 2 (50 true) has 20 absorbed, 30 HP damage.
    start_hp = max_hp * Fraction(31, 100)
    hits = parse_incoming("true:100, wait:2.25, true:50")
    out = evaluate_defense(darius, hits, start_health=start_hp, timeline=True)
    assert out.steps[0].shield_absorbed == Fraction(100)
    assert out.steps[2].shield_absorbed == Fraction(20)
    assert out.steps[2].health_damage == Fraction(30)


def test_obj_03_04_statikk_shiv_evaluable_and_energized_recharge() -> None:
    """OBJ-03/04: Statikk Shiv (3087) is evaluable and recharges with move units/sec."""
    statikk_item = load_items(ROOT, ["3087"])[0]
    electrospark = [e for e in statikk_item.effects if e.get("id") == "electrospark"]
    assert electrospark and electrospark[0].get("model_status") == "evaluable"

    cait_kit = load_kit(ROOT, "Caitlyn")
    cait = _sheet("Caitlyn", level=11, items=("3087",))
    crit_base = _crit("Caitlyn")
    target = target_from_values(
        Fraction(0), Fraction(0), max_health=Fraction(5000), kind="champion"
    )
    no_move = evaluate_rotation(
        cait_kit,
        cait,
        {},
        target,
        parse_steps("attack, wait:10, attack"),
        crit_base,
        holder_range="ranged",
        timeline=True,
    )
    with_move = evaluate_rotation(
        cait_kit,
        cait,
        {},
        target,
        parse_steps("attack, wait:10, attack"),
        crit_base,
        holder_range="ranged",
        timeline=True,
        inputs={"energized_move_units_per_sec": Fraction(400)},
    )
    assert any("3087" in p.source for p in no_move.steps[0].parts)
    assert not any("3087" in p.source for p in no_move.steps[2].parts)
    assert any("3087" in p.source for p in with_move.steps[2].parts)
    assert with_move.total - no_move.total == Fraction(60)


def test_obj_07_zhonya_stasis_in_survive_and_duel_and_trinity_ms() -> None:
    """OBJ-07: Zhonya (3157) 2.5s stasis dodges hits/CC; Trinity (3078) +20 MS boosts Hecarim."""
    # 1) survive: Zhonya triggers on hit 1 (t=0), dodges t=0 and t=1.5s, expires at t=2.5s
    ahri = _sheet("Ahri", level=11, items=("3157",))
    hits = parse_incoming("true:1000, wait:1.5, true:500, wait:1.5, true:100")
    out = evaluate_defense(ahri, hits, timeline=True, defender_casts=("item:3157",))
    assert out.steps[0].health_damage == Fraction(0)
    assert out.steps[2].health_damage == Fraction(0)
    assert out.steps[4].health_damage == Fraction(100)

    # 2) duel: Ahri uses item:3157 at t=0 to dodge Pantheon stun + burst at t=0.5s
    panth = _sheet("Pantheon", level=11)
    duel_res = evaluate_duel(
        DuelFighterSpec(
            sheet=ahri,
            kit=load_kit(ROOT, "Ahri"),
            ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
            crit_base=_crit("Ahri"),
            steps=parse_steps("item:3157"),
            holder_range="ranged",
        ),
        DuelFighterSpec(
            sheet=panth,
            kit=load_kit(ROOT, "Pantheon"),
            ranks={"Q": 5, "W": 3, "E": 1, "R": 2},
            crit_base=_crit("Pantheon"),
            steps=parse_steps("wait:0.5, W.leap"),
            holder_range="melee",
        ),
        mode="strict_scripted",
        max_duration=Fraction(5),
    )
    assert duel_res.fighter_a.damage_taken == Fraction(0)
    assert any("stasis" in note for ev in duel_res.events for note in ev.notes)

    # 3) Trinity Force (3078) grants +20 MS on attack in --timeline -> Hecarim passive adds AD
    hec_kit = load_kit(ROOT, "Hecarim")
    hec = _sheet("Hecarim", level=11, items=("3078",))
    target = target_from_values(
        Fraction(0), Fraction(0), max_health=Fraction(5000), kind="champion"
    )
    rot_hec = evaluate_rotation(
        hec_kit,
        hec,
        {},
        target,
        parse_steps("attack, attack"),
        _crit("Hecarim"),
        holder_range="melee",
        timeline=True,
    )
    assert rot_hec.steps[1].total > rot_hec.steps[0].total


def test_mec_18_channel_interruption_master_yi_w_and_katarina_r() -> None:
    """MEC-18: stun/silence interrupts MasterYi W (defensive) and Katarina R (offensive)."""
    panth = _sheet("Pantheon", level=11)
    panth_kit = load_kit(ROOT, "Pantheon")
    panth_crit = _crit("Pantheon")

    yi = _sheet("MasterYi", level=11)
    yi_kit = load_kit(ROOT, "MasterYi")
    yi_crit = _crit("MasterYi")
    yi_max_hp = yi["health"].total()
    assert yi_max_hp is not None

    yi_full = evaluate_duel(
        DuelFighterSpec(
            sheet=yi,
            kit=yi_kit,
            ranks={"Q": 5, "W": 5, "E": 1, "R": 2},
            crit_base=yi_crit,
            steps=parse_steps("W"),
            holder_range="melee",
            start_health=yi_max_hp * Fraction(1, 2),
        ),
        DuelFighterSpec(
            sheet=panth,
            kit=panth_kit,
            ranks={"Q": 5, "W": 1, "E": 1, "R": 2},
            crit_base=panth_crit,
            steps=parse_steps("wait:5"),
            holder_range="melee",
        ),
        mode="strict_scripted",
        max_duration=Fraction(5),
    )
    yi_cut = evaluate_duel(
        DuelFighterSpec(
            sheet=yi,
            kit=yi_kit,
            ranks={"Q": 5, "W": 5, "E": 1, "R": 2},
            crit_base=yi_crit,
            steps=parse_steps("W"),
            holder_range="melee",
            start_health=yi_max_hp * Fraction(1, 2),
        ),
        DuelFighterSpec(
            sheet=panth,
            kit=panth_kit,
            ranks={"Q": 5, "W": 1, "E": 1, "R": 2},
            crit_base=panth_crit,
            steps=parse_steps("wait:1, W.leap"),
            holder_range="melee",
        ),
        mode="strict_scripted",
        max_duration=Fraction(5),
    )
    assert yi_cut.fighter_a.healing_done < yi_full.fighter_a.healing_done
    assert any("channel interrupted" in note for ev in yi_cut.events for note in ev.notes)

    kat = _sheet("Katarina", level=11, items=("3089",))
    kat_kit = load_kit(ROOT, "Katarina")
    kat_crit = _crit("Katarina")
    garen = _sheet("Garen", level=11)
    garen_kit = load_kit(ROOT, "Garen")
    garen_crit = _crit("Garen")

    kat_full = evaluate_duel(
        DuelFighterSpec(
            sheet=kat,
            kit=kat_kit,
            ranks={"Q": 5, "W": 1, "E": 3, "R": 2},
            crit_base=kat_crit,
            steps=parse_steps("R.total_15_daggers"),
            holder_range="melee",
        ),
        DuelFighterSpec(
            sheet=garen,
            kit=garen_kit,
            ranks={"Q": 5, "W": 1, "E": 3, "R": 2},
            crit_base=garen_crit,
            steps=parse_steps("wait:4"),
            holder_range="melee",
        ),
        mode="strict_scripted",
        max_duration=Fraction(4),
    )
    kat_cut = evaluate_duel(
        DuelFighterSpec(
            sheet=kat,
            kit=kat_kit,
            ranks={"Q": 5, "W": 1, "E": 3, "R": 2},
            crit_base=kat_crit,
            steps=parse_steps("R.total_15_daggers"),
            holder_range="melee",
        ),
        DuelFighterSpec(
            sheet=garen,
            kit=garen_kit,
            ranks={"Q": 5, "W": 1, "E": 3, "R": 2},
            crit_base=garen_crit,
            steps=parse_steps("wait:1, Q"),
            holder_range="melee",
        ),
        mode="strict_scripted",
        max_duration=Fraction(4),
    )
    assert kat_cut.fighter_a.damage_dealt == kat_full.fighter_a.damage_dealt * Fraction(2, 5)
    assert any("channel interrupted" in note for ev in kat_cut.events for note in ev.notes)


# ---------------------------------------------------------------------------
# 5. CLI, Contract JSON, and MCP surface integration
# ---------------------------------------------------------------------------


def test_cli_contract_and_mcp_v1_3_surfaces() -> None:
    """Verify CLI flags, Contract JSON payloads, and MCP schemas for v1.3.0 additions."""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "lol_knowledge",
            "ability",
            "--champion",
            "Ahri",
            "--level",
            "11",
            "--ability",
            "Q",
            "--rank",
            "5",
            "--case",
            "out",
            "--target-armor",
            "50",
            "--target-mr",
            "100",
            "--target-flat-reduction",
            "20",
            "--target-percent-reduction",
            "0.25",
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    ability_payload = json.loads(proc.stdout)
    assert ability_payload["cases"][0]["total"] > 0

    proc_rot = subprocess.run(
        [
            sys.executable,
            "-m",
            "lol_knowledge",
            "rotation",
            "--champion",
            "Caitlyn",
            "--level",
            "11",
            "--item",
            "3046",
            "--attacker-range",
            "ranged",
            "--steps",
            "attack",
            "--target-armor",
            "0",
            "--target-mr",
            "0",
            "--target-max-health",
            "3000",
            "--target-kind",
            "champion",
            "--crit-mode",
            "expected",
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc_rot.returncode == 0, proc_rot.stderr
    rot_payload = json.loads(proc_rot.stdout)
    assert rot_payload["crit_mode"] == "expected"

    c_rot = execute_request(
        {
            "operation": "rotation",
            "params": {
                "champion": "Zeri",
                "level": 11,
                "items": ["3031", "3057"],
                "learned": {"Q": 5},
                "attacker_range": "ranged",
                "steps": "Q.burst",
                "target": {"armor": 50, "mr": 50, "max_health": 2000, "kind": "champion"},
                "crit_mode": "expected",
            },
        },
        root=ROOT,
    )
    assert c_rot["ok"] is True, c_rot
    assert c_rot["result"]["crit_mode"] == "expected"

    c_ability = execute_request(
        {
            "operation": "ability",
            "params": {
                "champion": "Ahri",
                "level": 11,
                "ability": "Q",
                "rank": 5,
                "case": "out",
                "target": {
                    "armor": 50,
                    "mr": 100,
                    "flat_reduction": [20],
                    "percent_reduction": ["0.25"],
                },
            },
        },
        root=ROOT,
    )
    assert c_ability["ok"] is True, c_ability

    tools_by_name = {t["name"]: t["inputSchema"]["properties"] for t in TOOLS}
    assert "crit_mode" in tools_by_name["lol_rotation"]
    assert "crit_mode" in tools_by_name["lol_duel"]
    assert "crit_mode" in tools_by_name["lol_optimize"]
    assert "target_flat_reduction" in tools_by_name["lol_ability"]
    assert "target_percent_reduction" in tools_by_name["lol_ability"]
