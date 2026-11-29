"""Champion record extraction tests on synthetic bins and WAD archives."""

from __future__ import annotations

import json
from fractions import Fraction
from pathlib import Path

import pytest
from binmodel.propbin import BinType as T
from binmodel.records import (
    RecordError,
    build_document,
    extract_all,
    extract_record,
    f32_decimal,
    main,
    per_5s,
)
from propbuild import encode_prop, encode_wad, obj, prim

MODIFIABLE = "{ce9b917b}"
ROOT_DIR = Path(__file__).resolve().parents[2]
RESOURCE_HASHES = ("{726ee5cd}", "{6216bf7b}", "{c4ab3550}", "{3a509002}")
RESOURCE_KEYS = (
    "base_mana",
    "mana_per_level",
    "base_mana_regen_per_5s",
    "mana_regen_per_level_per_5s",
)
CROSS_CHECK = {
    "base_mana": "mp",
    "mana_per_level": "mpperlevel",
    "base_hp_regen_per_5s": "hpregen",
    "hp_regen_per_level_per_5s": "hpregenperlevel",
    "base_mana_regen_per_5s": "mpregen",
    "mana_regen_per_level_per_5s": "mpregenperlevel",
}


def modifiable(value: float):
    return obj(MODIFIABLE, {"baseValue": prim(T.F32, value)})


def record_bin(champion: str = "Testchamp", **fields) -> bytes:
    default = {
        "baseHPModifiable": modifiable(640.0),
        "hpPerLevelModifiable": modifiable(114.0),
        "baseDamageModifiable": modifiable(63.0),
        "damagePerLevelModifiable": modifiable(4.0),
        "mrPerLevel": modifiable(2.05),
        "attackSpeedRatioModifiable": prim(T.F32, 0.625),
        "critDamageMultiplier": prim(T.F32, 2.0),
    }
    default.update(fields)
    return encode_prop(
        {f"Characters/{champion}/CharacterRecords/Root": ("CharacterRecord", default)}
    )


def test_extracts_fields_with_data_dragon_names():
    fields, absent = extract_record(record_bin(), "Testchamp")
    assert fields == {
        "attackdamage": 63.0,
        "attackdamageperlevel": 4.0,
        "attackspeedratio": 0.625,
        "critdamagemultiplier": 2.0,
        "hp": 640.0,
        "hpperlevel": 114.0,
        "spellblockperlevel": 2.05,
    }
    assert "armor" in absent and "attackdamageperlevel" not in absent


def test_absent_fields_are_reported_not_filled():
    data = encode_prop(
        {
            "Characters/Testchamp/CharacterRecords/Root": (
                "CharacterRecord",
                {"baseHPModifiable": modifiable(1.0)},
            )
        }
    )
    fields, absent = extract_record(data, "Testchamp")
    assert fields == {"hp": 1.0}
    assert "attackdamageperlevel" in absent


@pytest.mark.parametrize(
    ("value", "expected"),
    [(4.3, 4.3), (2.049999952316284, 2.05), (0.1599999964237213, 0.16), (4.2999997, 4.2999997)],
)
def test_f32_decimal(value, expected):
    assert f32_decimal(value) == expected


def test_missing_root_is_an_error():
    with pytest.raises(RecordError, match="not found"):
        extract_record(record_bin("Other"), "Testchamp")


def test_unsupported_value_is_an_error():
    with pytest.raises(RecordError, match="unsupported"):
        extract_record(record_bin(baseHPModifiable=prim(T.U32, 5)), "Testchamp")


def test_broken_bin_is_an_error():
    with pytest.raises(RecordError, match="bin"):
        extract_record(b"NOPE", "Testchamp")


def _wad_dir(tmp_path):
    directory = tmp_path / "Champions"
    directory.mkdir()
    (directory / "Testchamp.wad.client").write_bytes(
        encode_wad({"data/characters/testchamp/testchamp.bin": (3, record_bin())})
    )
    (directory / "Testchamp.es_ES.wad.client").write_bytes(b"RW")
    (directory / "Broken.wad.client").write_bytes(
        encode_wad({"data/characters/broken/broken.bin": (0, b"junk")})
    )
    return directory


def test_extract_all_reports_failures(tmp_path):
    champions, failures = extract_all(_wad_dir(tmp_path), ["Testchamp", "Broken", "Missing"])
    assert champions["Testchamp"]["fields"]["attackdamageperlevel"] == 4.0
    assert champions["Testchamp"]["bin"] == "data/characters/testchamp/testchamp.bin"
    assert len(champions["Testchamp"]["bin_sha256"]) == 64
    assert "bin" in failures["Broken"]
    assert failures["Missing"] == "no WAD archive for this champion"


def test_document_versions():
    document = build_document({}, {}, content_version="16.22.1+x", retrieved_at="2026-11-15")
    assert document["game_version"] == "16.22"
    assert document["label"] == "Derivado"
    with pytest.raises(RecordError, match="content version"):
        build_document({}, {}, content_version="nope", retrieved_at="d")


def test_cli_writes_the_document(tmp_path, capsys):
    index = tmp_path / "index.json"
    index.write_text(json.dumps([{"id": "Testchamp"}]), encoding="utf-8")
    output = tmp_path / "out" / "records.json"
    code = main(
        [
            "--wad-dir", str(_wad_dir(tmp_path)),
            "--index", str(index),
            "--content-version", "16.22.1+x",
            "--retrieved-at", "2026-11-15",
            "--output", str(output),
        ]
    )  # fmt: skip
    assert code == 0
    document = json.loads(output.read_text(encoding="utf-8"))
    assert document["champions"]["Testchamp"]["fields"]["hp"] == 640.0
    assert document["failures"] == {}
    assert "champions: 1" in capsys.readouterr().out


@pytest.mark.parametrize("content", ["{}", "[]", '[{"name": "x"}]', '["Testchamp"]'])
def test_cli_rejects_bad_index(tmp_path, capsys, content):
    index = tmp_path / "index.json"
    index.write_text(content, encoding="utf-8")
    code = main(
        ["--wad-dir", str(tmp_path), "--index", str(index), "--content-version", "16.22.1+x",
         "--retrieved-at", "d", "--output", str(tmp_path / "o.json")]
    )  # fmt: skip
    assert code == 2
    assert capsys.readouterr().err.startswith("error:")


def _resource(**values: float):
    return obj(
        "AbilityResourceSlotInfo",
        {
            **{
                hashed: modifiable(values[key])
                for hashed, key in zip(RESOURCE_HASHES, RESOURCE_KEYS, strict=True)
            },
            "arType": prim(T.U8, 0),
        },
    )


def _per_second_values() -> dict[str, float]:
    return {
        "base_mana": 350.0,
        "mana_per_level": 45.0,
        "base_mana_regen_per_5s": 2.3,
        "mana_regen_per_level_per_5s": 0.14,
    }


def test_extracts_mana_and_regeneration_as_per_five_seconds():
    data = record_bin(
        baseStaticHPRegenModifiable=modifiable(0.7),
        hpRegenPerLevelModifiable=modifiable(0.11),
        primaryAbilityResource=_resource(**_per_second_values()),
    )
    fields, absent = extract_record(data, "Testchamp")
    assert fields["base_mana"] == 350.0
    assert fields["mana_per_level"] == 45.0
    assert fields["base_mana_regen_per_5s"] == 11.5
    assert fields["mana_regen_per_level_per_5s"] == 0.7
    assert fields["base_hp_regen_per_5s"] == 3.5
    assert fields["hp_regen_per_level_per_5s"] == 0.55
    for key in (*RESOURCE_KEYS, "base_hp_regen_per_5s", "hp_regen_per_level_per_5s"):
        assert key not in absent


def test_missing_resource_and_regeneration_are_reported_not_filled():
    fields, absent = extract_record(record_bin(), "Testchamp")
    for key in (*RESOURCE_KEYS, "base_hp_regen_per_5s", "hp_regen_per_level_per_5s"):
        assert key in absent
        assert key not in fields


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(2.3, 11.5), (0.14, 0.7), (0.11, 0.55), (0.0, 0), (3.0, 15)],
)
def test_per_5s_is_exact(raw, expected):
    assert per_5s(raw) == expected
    assert Fraction(str(per_5s(raw))) == Fraction(str(expected))


def test_project_records_cross_check_data_dragon():
    records = json.loads(
        (ROOT_DIR / "lol-knowledge" / "derived" / "champion-records.json").read_text(
            encoding="utf-8"
        )
    )
    champions = records["champions"]
    snapshot = ROOT_DIR / "data" / "current" / "champions"
    assert len(champions) == len(list(snapshot.glob("*.json"))) == 173
    compared = 0
    for path in sorted(snapshot.glob("*.json")):
        ddragon = json.loads(path.read_text(encoding="utf-8"))
        record = champions[ddragon["id"]]
        for record_key, ddragon_key in CROSS_CHECK.items():
            if record_key in record["absent"]:
                continue
            assert Fraction(str(record["fields"][record_key])) == Fraction(
                str(ddragon["stats"][ddragon_key])
            ), f"{ddragon['id']}.{record_key}"
            compared += 1
    assert compared > 900


def test_absent_resources_are_declared_and_never_guessed():
    records = json.loads(
        (ROOT_DIR / "lol-knowledge" / "derived" / "champion-records.json").read_text(
            encoding="utf-8"
        )
    )
    snapshot = ROOT_DIR / "data" / "current" / "champions"
    for champion_id, record in records["champions"].items():
        ddragon = json.loads((snapshot / f"{champion_id}.json").read_text(encoding="utf-8"))
        if "base_mana" in record["absent"]:
            assert ddragon["partype"] != "Maná"
            assert ddragon["stats"]["mp"] == 100  # Data Dragon placeholder, not a reading
        if "base_hp_regen_per_5s" in record["absent"]:
            assert ddragon["stats"]["hpregen"] == 5


def test_senna_confirmed_zero_growth_is_derived():
    records = json.loads(
        (ROOT_DIR / "lol-knowledge" / "derived" / "champion-records.json").read_text(
            encoding="utf-8"
        )
    )
    senna = records["champions"]["Senna"]
    assert senna["fields"]["attackdamageperlevel"] == 0
    assert "attackdamageperlevel" not in senna["absent"]
    assert senna["confirmed"]["Senna.attackdamageperlevel"].startswith("0 native AD growth")
