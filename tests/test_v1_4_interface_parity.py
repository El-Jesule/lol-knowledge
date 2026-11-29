"""Interface parity tests for v1.4.0 (OPT-06..09, Paso 6).

Covers the new ``optimize`` parameters across the three surfaces: CLI flags,
``lol-knowledge-contract/1`` payloads and the MCP ``lol_optimize`` tool schema.
"""

from __future__ import annotations

import io
import json
from fractions import Fraction
from pathlib import Path

import pytest

from lol_knowledge import __version__
from lol_knowledge.cli import main as cli_main
from lol_knowledge.contract import CONTRACT_SCHEMA, execute_request
from lol_knowledge.mcp_server import SERVER_INSTRUCTIONS, TOOLS, MCPServer

ROOT = Path(__file__).resolve().parents[1]

NEW_FLAGS = (
    "--profile",
    "--min-stat",
    "--max-stat",
    "--secondary-objective",
    "--pareto-with-identity",
    "--jobs",
)
NEW_PARAMS = (
    "profile",
    "min_stats",
    "max_stats",
    "secondary_objective",
    "pareto_with_identity",
    "jobs",
)


def _base_cli_args(*extra: str) -> list[str]:
    return [
        "optimize",
        "--champion",
        "Zeri",
        "--level",
        "16",
        "--objective",
        "move_speed",
        "--root",
        str(ROOT),
        *extra,
    ]


def _tool(name: str) -> dict:
    return {t["name"]: t for t in TOOLS}[name]


# --- version -----------------------------------------------------------------
def test_version_is_1_5_0() -> None:
    """The installed build tracks the current phase release."""
    assert __version__ == "1.5.0"


# --- CLI ---------------------------------------------------------------------
def test_cli_help_exposes_new_optimize_flags(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        cli_main(["optimize", "--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    for flag in NEW_FLAGS:
        assert flag in help_text, flag


def test_cli_min_stat_returns_only_exact_one_hundred_percent_crit(capsys) -> None:
    rc = cli_main(
        _base_cli_args(
            "--slots",
            "5",
            "--top",
            "3",
            "--beam-width",
            "8",
            "--pool-limit",
            "14",
            "--min-stat",
            "crit_chance=1",
            "--jobs",
            "1",
            "--json",
        )
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["constraints"]["min_stats"] == {"crit_chance": "1"}
    assert payload["constraints"]["jobs"] == 1
    builds = payload["all_builds"]
    assert builds, "threshold must still leave a non-empty result"
    for build in builds:
        assert len(build["items"]) == 5
        assert build["metrics"]["crit_chance"] == 1.0, build["items"]


def test_cli_secondary_objective_and_max_stat_text_report(capsys) -> None:
    rc = cli_main(
        _base_cli_args(
            "--slots",
            "3",
            "--top",
            "3",
            "--beam-width",
            "6",
            "--pool-limit",
            "10",
            "--secondary-objective",
            "dps",
            "--max-stat",
            "move_speed=500",
            "--jobs",
            "1",
        )
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "secondary objective: dps" in out
    assert "max stats: move_speed=500" in out
    assert "pareto frontier (move_speed vs dps):" in out


def test_cli_profile_overrides_identity_inference(capsys) -> None:
    rc = cli_main(
        _base_cli_args(
            "--slots",
            "3",
            "--top",
            "3",
            "--beam-width",
            "6",
            "--pool-limit",
            "10",
            "--profile",
            "marksman_dps",
            "--pareto-with-identity",
            "--jobs",
            "1",
            "--json",
        )
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["constraints"]["profile"] == "marksman_dps"
    assert payload["constraints"]["pareto_with_identity"] is True
    assert payload["constraints"]["secondary_objective"] == "dps"
    assert payload["pareto_builds"]


def test_cli_rejects_invalid_jobs_and_threshold(capsys) -> None:
    for bad in (("--jobs", "0"), ("--jobs", "many"), ("--min-stat", "crit_chance")):
        rc = cli_main(_base_cli_args("--slots", "2", *bad))
        assert rc == 2, bad
        err = capsys.readouterr().err
        assert "error:" in err, bad


# --- contract ----------------------------------------------------------------
def test_contract_optimize_exposes_v14_params_and_pareto_serialization() -> None:
    resp = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "optimize",
            "params": {
                "champion": "Zeri",
                "level": 16,
                "objective": "move_speed",
                "slots": 3,
                "top": 3,
                "beam_width": 6,
                "pool_limit": 10,
                "secondary_objective": "dps",
                "profile": "auto",
                "min_stats": {"crit_chance": 0.5},
                "max_stats": {"move_speed": 500},
                "pareto_with_identity": False,
                "jobs": 1,
            },
        },
        ROOT,
    )
    assert resp["ok"] is True, resp.get("error")
    constraints = resp["result"]["constraints"]
    for key in NEW_PARAMS:
        assert key in constraints, key
    assert constraints["profile"] == "auto"
    assert constraints["min_stats"] == {"crit_chance": "1/2"}
    assert constraints["max_stats"] == {"move_speed": "500"}
    assert constraints["secondary_objective"] == "dps"
    assert constraints["pareto_with_identity"] is False
    assert constraints["jobs"] == 1

    pareto = resp["result"]["pareto_builds"]
    assert pareto
    for build in pareto:
        assert isinstance(build["items"], list)
        assert isinstance(build["exact_score"], str)
        assert build["score"] == float(Fraction(build["exact_score"]))
        assert build["verified"] is True
    verified = {tuple(b["items"]) for b in resp["result"]["verified_pareto"]}
    pending = {tuple(b["items"]) for b in resp["result"]["pending_pareto"]}
    frontier = {tuple(b["items"]) for b in pareto}
    assert not (verified & pending)
    assert verified | pending == frontier


def test_contract_optimize_rejects_invalid_v14_params() -> None:
    base = {
        "champion": "Zeri",
        "level": 16,
        "objective": "move_speed",
        "slots": 2,
        "top": 1,
        "beam_width": 4,
        "pool_limit": 8,
    }
    cases = (
        {"jobs": 0},
        {"jobs": "many"},
        {"profile": "no_such_profile"},
        {"min_stats": {"no_such_stat": 1}},
        {"secondary_objective": "no_such_objective"},
    )
    for extra in cases:
        resp = execute_request(
            {"schema": CONTRACT_SCHEMA, "operation": "optimize", "params": {**base, **extra}},
            ROOT,
        )
        assert resp["ok"] is False, extra
        assert resp["error"]["code"] == "invalid_input", extra


# --- MCP ---------------------------------------------------------------------
def test_mcp_lol_optimize_schema_exposes_v14_params() -> None:
    tool = _tool("lol_optimize")
    props = tool["inputSchema"]["properties"]
    for key in NEW_PARAMS:
        assert key in props, key
    objectives = set(props["objective"]["enum"])
    assert {"move_speed", "ability_haste", "shield_and_heal_output"} <= objectives
    assert set(props["secondary_objective"]["enum"]) == objectives
    assert props["profile"]["enum"][0] == "auto"
    assert props["min_stats"]["type"] == "object"
    assert props["max_stats"]["type"] == "object"
    assert props["pareto_with_identity"]["type"] == "boolean"
    assert "pareto" in tool["description"].lower()


def test_mcp_instructions_and_translate_prompt_mention_pareto() -> None:
    assert "pareto_builds" in SERVER_INSTRUCTIONS
    server = MCPServer(ROOT)
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "prompts/get",
            "params": {
                "name": "translate_scenario",
                "arguments": {"question": "Zeri ADC full velocidad de movimiento"},
            },
        },
    ]
    raw_in = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"
    out_buf = io.StringIO()
    rc = server.serve_stdio(io.StringIO(raw_in), out_buf)
    assert rc == 0
    responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    prompt_text = json.dumps(responses, ensure_ascii=False)
    assert "secondary_objective" in prompt_text
    assert "pareto_with_identity" in prompt_text


def test_mcp_optimize_call_roundtrip_with_v14_params() -> None:
    server = MCPServer(ROOT)
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "lol_optimize",
                "arguments": {
                    "champion": "Zeri",
                    "level": 16,
                    "objective": "move_speed",
                    "slots": 3,
                    "top": 3,
                    "beam_width": 6,
                    "pool_limit": 10,
                    "secondary_objective": "dps",
                    "jobs": 1,
                    "min_stats": {"crit_chance": 0.25},
                },
            },
        },
    ]
    raw_in = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"
    out_buf = io.StringIO()
    rc = server.serve_stdio(io.StringIO(raw_in), out_buf)
    assert rc == 0
    responses = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
    call = next(r for r in responses if r.get("id") == 2)
    envelope = call["result"]["structuredContent"]
    assert envelope["ok"] is True, envelope.get("error")
    constraints = envelope["result"]["constraints"]
    assert constraints["secondary_objective"] == "dps"
    assert constraints["min_stats"] == {"crit_chance": "1/4"}
    assert constraints["jobs"] == 1
    assert envelope["result"]["pareto_builds"]
    for build in envelope["result"]["pareto_builds"]:
        assert build["metrics"]["crit_chance"] >= 0.25
