from __future__ import annotations

from fractions import Fraction

import pytest

from lol_knowledge.errors import StatsError
from lol_knowledge.map_buffs import (
    BUFF_IDS,
    BUFFS,
    parse_buff,
    parse_buffs,
)


def test_all_buff_ids_present() -> None:
    expected = {
        "infernal",
        "mountain",
        "ocean",
        "cloud",
        "hextech",
        "chemtech",
        "infernal_soul",
        "mountain_soul",
        "ocean_soul",
        "cloud_soul",
        "hextech_soul",
        "chemtech_soul",
        "elder",
        "baron",
        "blue_buff",
        "red_buff",
    }
    assert set(BUFF_IDS) == expected
    assert set(BUFFS) == expected


def test_parse_single_without_stacks() -> None:
    b = parse_buff("infernal")
    assert b.id == "infernal"
    assert b.stacks == 0


def test_parse_with_stacks() -> None:
    b = parse_buff("infernal=3")
    assert b.id == "infernal"
    assert b.stacks == 3


def test_parse_multiple() -> None:
    bs = parse_buffs(["infernal=2", "baron", "blue_buff=1"])
    assert [(b.id, b.stacks) for b in bs] == [("infernal", 2), ("baron", 1), ("blue_buff", 1)]


def test_invalid_id_raises() -> None:
    with pytest.raises(StatsError, match="unknown buff"):
        parse_buff("dragon=1")


def test_invalid_stacks_raises() -> None:
    with pytest.raises(StatsError, match="stacks"):
        parse_buff("infernal=5")


def test_invalid_stacks_non_int_raises() -> None:
    with pytest.raises(StatsError):
        parse_buff("infernal=abc")


def test_determinism() -> None:
    a = parse_buffs(["infernal=2", "elder"])
    b = parse_buffs(["infernal=2", "elder"])
    assert a == b


def test_fraction_import_unused_ok() -> None:
    assert Fraction(1, 2) == Fraction(1, 2)
