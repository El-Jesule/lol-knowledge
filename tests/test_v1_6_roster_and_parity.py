"""Interface parity and full-roster sweep tests for v1.6.0 (MEC-32, DAT-04).

Parity for the neutral Rift buffs (``--buff`` on the six calculating subcommands,
``buffs`` in ``lol-knowledge-contract/1`` and ``buffs`` in the MCP tool schemas),
plus an automated sweep over the real 173-champion roster at levels 11 and 16:
``stats``, ``rotation``, ``duel`` and ``optimize`` must run without any blocked
combat statistic and without unexpected exceptions. Senna (DAT-04) is included.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from lol_knowledge import __version__
from lol_knowledge.cli import main as cli_main
from lol_knowledge.contract import CONTRACT_SCHEMA, execute_request
from lol_knowledge.map_buffs import BUFF_IDS
from lol_knowledge.mcp_server import SERVER_INSTRUCTIONS, TOOLS, MCPServer

ROOT = Path(__file__).resolve().parents[1]
CHAMPIONS = ROOT / "lol-knowledge" / "champions"
CHAMPION_IDS = tuple(sorted(path.parent.name for path in CHAMPIONS.glob("*/kit.json")))
BUFF_TOOLS = (
    "lol_stats",
    "lol_ability",
    "lol_rotation",
    "lol_survive",
    "lol_duel",
    "lol_optimize",
)
# Manaless champions legitimately block mana/mana_regen; no other stat may be blocked.
NOT_APPLICABLE_STATS = {"mana", "mana_regen"}
MANALESS_REASON = "only mana is modelled"
LEVELS = (11, 16)


def _tool(name: str) -> dict:
    return {tool["name"]: tool for tool in TOOLS}[name]


def _stats_payload(champion: str, level: int, **extra) -> dict:
    response = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "stats",
            "params": {"champion": champion, "level": level, **extra},
        },
        ROOT,
    )
    assert response["ok"] is True, response.get("error")
    return response


def _optimize_params(champion: str, level: int) -> dict:
    return {
        "champion": champion,
        "level": level,
        "objective": "move_speed",
        "slots": 1,
        "top": 1,
        "beam_width": 2,
        "pool_limit": 4,
        "jobs": 1,
    }


# --- version -----------------------------------------------------------------
def test_version_is_1_6_0() -> None:
    assert __version__ == "1.6.0"


# --- CLI ---------------------------------------------------------------------
def test_cli_buff_flag_is_exposed_by_all_six_subcommands(capsys) -> None:
    for command in ("stats", "ability", "rotation", "survive", "duel", "optimize"):
        with pytest.raises(SystemExit) as exc:
            cli_main([command, "--help"])
        assert exc.value.code == 0
        assert "--buff" in capsys.readouterr().out, command


def test_cli_stats_reports_declared_buff_without_applying_it(capsys) -> None:
    rc = cli_main(
        [
            "stats",
            "--champion",
            "Senna",
            "--level",
            "11",
            "--buff",
            "infernal=2",
            "--buff",
            "blue_buff",
            "--root",
            str(ROOT),
            "--json",
        ]
    )
    assert rc == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert [(buff["id"], buff["stacks"]) for buff in payload["buffs"]] == [
        ("infernal", 2),
        ("blue_buff", 1),
    ]
    for buff in payload["buffs"]:
        assert buff["applied"] is False
        assert buff["effect_status"] == "not_applied"
        assert buff["label"] == "Pendiente de verificación"
        assert "Pendiente de verificación" in buff["reason"]
    # Senna's attack damage stays the official resolved value (DAT-04).
    assert payload["stats"]["attack_damage"]["status"] == "resolved"
    assert "buff infernal=2" in captured.err


def test_cli_rejects_unknown_buff_and_invalid_stacks(capsys) -> None:
    cases = (
        ("dragon", "unknown buff"),
        ("infernal=5", "stacks must be"),
        ("infernal=abc", "invalid stacks"),
    )
    for token, expected in cases:
        rc = cli_main(
            [
                "stats",
                "--champion",
                "Ahri",
                "--level",
                "11",
                "--buff",
                token,
                "--root",
                str(ROOT),
            ]
        )
        assert rc == 2, token
        err = capsys.readouterr().err
        assert "error:" in err, token
        assert expected in err, token


def test_cli_buff_parity_across_ability_rotation_survive_duel_optimize(capsys) -> None:
    commands = (
        [
            "ability",
            "--champion",
            "Ahri",
            "--level",
            "11",
            "--ability",
            "Q",
            "--rank",
            "5",
            "--target-armor",
            "40",
            "--target-mr",
            "40",
        ],
        [
            "rotation",
            "--champion",
            "Ahri",
            "--level",
            "11",
            "--steps",
            "Q.both",
            "--learned",
            "Q=5",
            "--target-armor",
            "40",
            "--target-mr",
            "40",
            "--target-max-health",
            "1500",
        ],
        ["survive", "--champion", "Ahri", "--level", "11", "--incoming", "attack:500"],
        [
            "duel",
            "--a-champion",
            "Ahri",
            "--a-level",
            "11",
            "--b-champion",
            "Garen",
            "--b-level",
            "11",
            "--max-duration",
            "5",
        ],
        [
            "optimize",
            "--champion",
            "Ahri",
            "--level",
            "11",
            "--objective",
            "move_speed",
            "--slots",
            "1",
            "--top",
            "1",
            "--beam-width",
            "2",
            "--pool-limit",
            "4",
            "--jobs",
            "1",
        ],
    )
    for command in commands:
        rc = cli_main([*command, "--buff", "baron", "--root", str(ROOT), "--json"])
        assert rc == 0, command[0]
        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert [(buff["id"], buff["stacks"]) for buff in payload["buffs"]] == [("baron", 1)]
        assert payload["buffs"][0]["applied"] is False
        assert "buff baron=1" in captured.err


# --- contract ----------------------------------------------------------------
def test_contract_buff_strings_and_objects_are_equivalent() -> None:
    strings = _stats_payload("Ahri", 11, buffs=["infernal=2", "baron"])
    objects = _stats_payload("Ahri", 11, buffs=[{"id": "infernal", "stacks": 2}, {"id": "baron"}])
    assert strings["buffs"] == objects["buffs"]


def test_contract_buff_is_echoed_and_declared_not_modelled() -> None:
    response = _stats_payload("Senna", 16, buffs=["infernal=4"])
    buff = response["buffs"][0]
    assert buff["id"] == "infernal"
    assert buff["stacks"] == 4
    assert buff["label"] == "Pendiente de verificación"
    assert buff["applied"] is False
    assert any(note.startswith("buff infernal=4:") for note in response["not_modelled"])
    assert response["result"]["stats"]["attack_damage"]["status"] == "resolved"


def test_contract_rejects_invalid_buffs_with_structured_invalid_input() -> None:
    cases = (
        {"buffs": "infernal"},
        {"buffs": ["dragon"]},
        {"buffs": ["infernal=5"]},
        {"buffs": ["infernal=abc"]},
        {"buffs": [{"stacks": 2}]},
        {"buffs": [{"id": "infernal", "stacks": "2"}]},
        {"buffs": [3]},
        {"buffs": {"infernal": 2}},
    )
    for extra in cases:
        response = execute_request(
            {
                "schema": CONTRACT_SCHEMA,
                "operation": "stats",
                "params": {"champion": "Ahri", "level": 11, **extra},
            },
            ROOT,
        )
        assert response["ok"] is False, extra
        assert response["error"]["code"] == "invalid_input", extra


def test_contract_all_six_operations_accept_buffs() -> None:
    requests = {
        "stats": {"champion": "Ahri", "level": 11},
        "ability": {
            "champion": "Ahri",
            "level": 11,
            "ability": "Q",
            "rank": 5,
            "target": {"armor": 40, "mr": 40},
        },
        "rotation": {
            "champion": "Ahri",
            "level": 11,
            "steps": "Q.both",
            "learned": {"Q": 5},
            "target": {"armor": 40, "mr": 40, "max_health": 1500},
        },
        "survive": {"champion": "Ahri", "level": 11, "incoming": "attack:500"},
        "duel": {
            "fighter_a": {"champion": "Ahri", "level": 11},
            "fighter_b": {"champion": "Garen", "level": 11},
        },
        "optimize": _optimize_params("Ahri", 11),
    }
    assert set(requests) == {name.removeprefix("lol_") for name in BUFF_TOOLS}
    for operation, params in requests.items():
        response = execute_request(
            {
                "schema": CONTRACT_SCHEMA,
                "operation": operation,
                "params": {**params, "buffs": ["elder"]},
            },
            ROOT,
        )
        assert response["ok"] is True, (operation, response.get("error"))
        assert [(buff["id"], buff["stacks"]) for buff in response["buffs"]] == [("elder", 1)]
        assert any(note.startswith("buff elder=1:") for note in response["not_modelled"])


# --- MCP ---------------------------------------------------------------------
def test_mcp_tool_schemas_expose_buffs() -> None:
    for name in BUFF_TOOLS:
        schema = _tool(name)["inputSchema"]["properties"]["buffs"]
        assert schema["type"] == "array", name
        assert schema["items"]["anyOf"][1]["properties"]["id"]["enum"] == list(BUFF_IDS)
        assert "Pendiente de verificación" in schema["description"], name
    assert "buffs" not in _tool("lol_doctor")["inputSchema"]["properties"]


def test_mcp_stats_roundtrip_echoes_declared_buff() -> None:
    server = MCPServer(ROOT)
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "lol_stats",
            "arguments": {"champion": "Senna", "level": 11, "buffs": ["infernal=3"]},
        },
    }
    out_buf = io.StringIO()
    assert server.serve_stdio(io.StringIO(json.dumps(call) + "\n"), out_buf) == 0
    envelope = json.loads(out_buf.getvalue().strip())["result"]["structuredContent"]
    assert envelope["ok"] is True, envelope.get("error")
    assert envelope["buffs"][0]["id"] == "infernal"
    assert envelope["buffs"][0]["applied"] is False
    assert envelope["result"]["stats"]["attack_damage"]["status"] == "resolved"


def test_mcp_instructions_and_translate_prompt_mention_buffs() -> None:
    assert "buffs" in SERVER_INSTRUCTIONS
    assert "MEC-32" in SERVER_INSTRUCTIONS
    server = MCPServer(ROOT)
    request = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "prompts/get",
        "params": {
            "name": "translate_scenario",
            "arguments": {"question": "¿Cuánto daño hago con tres dragones infernales?"},
        },
    }
    out_buf = io.StringIO()
    assert (
        server.serve_stdio(io.StringIO(json.dumps(request, ensure_ascii=False) + "\n"), out_buf)
        == 0
    )
    assert "buffs" in out_buf.getvalue()
    assert "applied=false" in out_buf.getvalue()


# --- full roster sweep -------------------------------------------------------
def _blocked_combat_stats(payload: dict) -> list[str]:
    blocked: list[str] = []
    for stat_id, value in payload["stats"].items():
        if value["status"] != "blocked":
            continue
        if stat_id in NOT_APPLICABLE_STATS and MANALESS_REASON in (value.get("reason") or ""):
            continue
        blocked.append(f"{stat_id}: {value.get('reason')}")
    metrics = payload["metrics"]
    for kind, item in metrics["effective_health"].items():
        if item["blocked"]:
            blocked.append(f"effective_health.{kind}: {item['blocked']}")
    if metrics["cooldowns"]["blocked"]:
        blocked.append(f"cooldowns: {metrics['cooldowns']['blocked']}")
    if metrics["resource"]["blocked"]:
        blocked.append(f"resource: {metrics['resource']['blocked']}")
    return blocked


def _sweep_champion(champion: str, level: int) -> list[str]:
    failures: list[str] = []

    stats = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "stats",
            "params": {"champion": champion, "level": level},
        },
        ROOT,
    )
    if not stats["ok"]:
        return [f"{champion}@{level} stats: {stats.get('error')}"]
    failures.extend(
        f"{champion}@{level} stats blocked {item}"
        for item in _blocked_combat_stats(stats["result"])
    )

    rotation = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "rotation",
            "params": {
                "champion": champion,
                "level": level,
                "steps": "attack",
                "target": {"armor": 40, "mr": 40, "max_health": 1500},
            },
        },
        ROOT,
    )
    if not rotation["ok"]:
        failures.append(f"{champion}@{level} rotation: {rotation.get('error')}")
    elif rotation["result"]["total"] <= 0:
        failures.append(f"{champion}@{level} rotation: total damage is not positive")

    duel = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "duel",
            "params": {
                "fighter_a": {"champion": champion, "level": level},
                "fighter_b": {"champion": champion, "level": level},
            },
        },
        ROOT,
    )
    if not duel["ok"]:
        failures.append(f"{champion}@{level} duel: {duel.get('error')}")
    else:
        result = duel["result"]
        dealt_a = result["fighter_a"]["damage_dealt"]
        dealt_b = result["fighter_b"]["damage_dealt"]
        if dealt_a <= 0 or dealt_b <= 0:
            failures.append(f"{champion}@{level} duel: zero damage dealt")
        elif abs(dealt_a - dealt_b) > 1e-9:
            failures.append(f"{champion}@{level} duel: mirror fighters disagree")

    optimize = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "optimize",
            "params": _optimize_params(champion, level),
        },
        ROOT,
    )
    if not optimize["ok"]:
        failures.append(f"{champion}@{level} optimize: {optimize.get('error')}")
    elif not optimize["result"]["all_builds"]:
        failures.append(f"{champion}@{level} optimize: no build returned")
    return failures


def test_roster_sweep_covers_the_real_173_champions() -> None:
    assert len(CHAMPION_IDS) == 173, f"expected 173 kits, found {len(CHAMPION_IDS)}"
    assert "Senna" in CHAMPION_IDS


@pytest.mark.parametrize("level", LEVELS)
def test_full_roster_stats_rotation_duel_optimize_at_level(level: int) -> None:
    failures: list[str] = []
    for champion in CHAMPION_IDS:
        failures.extend(_sweep_champion(champion, level))
    assert not failures, "\n".join(failures[:20])


def test_senna_is_unblocked_at_11_and_16() -> None:
    for level in LEVELS:
        response = _stats_payload("Senna", level)
        attack_damage = response["result"]["stats"]["attack_damage"]
        assert attack_damage["status"] == "resolved", level
        assert attack_damage["total"] > 0, level
        assert any("mist_stacks=0" in note for note in response["result"]["notes"]), level
