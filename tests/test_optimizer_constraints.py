"""Tests for OPT-07 constraints."""


def test_objectives_present():
    from lol_knowledge.optimizer.models import OBJECTIVES

    assert {"move_speed", "ability_haste", "shield_and_heal_output"} <= OBJECTIVES


def test_optimize_constraints_fields():
    from fractions import Fraction

    from lol_knowledge.optimizer.models import OptimizeConstraints

    c = OptimizeConstraints(
        min_stats={"crit_chance": Fraction(1)}, max_stats={"move_speed": Fraction(420)}
    )
    assert c.min_stats["crit_chance"] == Fraction(1)
    assert c.profile == "auto"
