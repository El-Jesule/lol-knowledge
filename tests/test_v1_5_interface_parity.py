"""Interface parity tests for v1.5.0 (INT-01..05, Microtarea F).

Covers the five analytical modules across the three surfaces: CLI (including the
new ``doctor`` subcommand), the ``lol-knowledge-contract/1`` payloads
(``"doctor"`` plus the new ``"optimize"`` parameters) and the MCP tools
(``lol_doctor`` and the extended ``lol_optimize``).
"""

from __future__ import annotations

import io
import json
from fractions import Fraction
from pathlib import Path

import pytest

from lol_knowledge import __version__
from lol_knowledge.cli import main as cli_main
from lol_knowledge.contract import CONTRACT_SCHEMA, OPERATIONS, execute_request
from lol_knowledge.mcp_server import SERVER_INSTRUCTIONS, TOOLS, MCPServer

ROOT = Path(__file__).resolve().parents[1]

NEW_FLAGS = (
    "--threshold",
    "--threshold-target-hp",
    "--threshold-margin",
    "--threshold-max-duration",
    "--threshold-min-hp",
    "--threshold-min-survival",
    "--threshold-secondary",
    "--threshold-cc",
    "--optimize-curve",
    "--curve-weights",
    "--min-cycles",
    "--scenario",
    "--miss-slots",
    "--skillshot-reliability",
)
NEW_PARAMS = (
    "threshold",
    "optimize_curve",
    "curve_weights",
    "min_cycles",
    "scenario",
    "miss_slots",
    "skillshot_reliability",
)
LEARNED = ("--learned", "Q=5", "--learned", "W=5", "--learned", "E=5", "--learned", "R=3")


def _base_optimize(*extra: str) -> list[str]:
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
        "--jobs",
        "1",
        *extra,
    ]


def _ahri_rotation(*extra: str) -> list[str]:
    return [
        "optimize",
        "--champion",
        "Ahri",
        "--level",
        "11",
        "--objective",
        "rotation_damage",
        "--root",
        str(ROOT),
        "--jobs",
        "1",
        "--target-armor",
        "40",
        "--target-mr",
        "40",
        "--target-max-health",
        "1500",
        "--timeline",
        *LEARNED,
        *extra,
    ]


def _tool(name: str) -> dict:
    return {t["name"]: t for t in TOOLS}[name]


def _doctor_cli(*extra: str) -> list[str]:
    return [
        "doctor",
        "--champion",
        "Jinx",
        "--level",
        "16",
        "--items",
        "3031,3072,6670",
        "--target-armor",
        "100",
        "--target-mr",
        "100",
        "--target-max-health",
        "2500",
        "--root",
        str(ROOT),
        *extra,
    ]


# --- version and public API --------------------------------------------------
def test_version_is_1_7_0() -> None:
    assert __version__ == "1.7.0"


def test_optimizer_reexports_v15_public_api() -> None:
    from lol_knowledge import optimizer

    expected = {
        "THRESHOLD_ARCHETYPES",
        "ThresholdSpec",
        "EnemyCcLoad",
        "search_threshold",
        "evaluate_back_smoothness",
        "evaluate_power_curve",
        "evaluate_resource_autonomy",
        "check_min_cycles",
        "evaluate_game_state_branches",
        "evaluate_reliability",
        "diagnose_build",
        "BuildDiagnosis",
        "GameStateReport",
        "ReliabilityReport",
        "format_diagnosis",
        "diagnosis_to_dict",
        "SCENARIOS",
    }
    assert expected <= set(optimizer.__all__)
    for name in expected:
        assert getattr(optimizer, name) is not None, name


# --- CLI ---------------------------------------------------------------------
def test_cli_help_exposes_new_optimize_flags_and_doctor(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        cli_main(["optimize", "--help"])
    assert exc.value.code == 0
    optimize_help = capsys.readouterr().out
    for flag in NEW_FLAGS:
        assert flag in optimize_help, flag

    with pytest.raises(SystemExit) as exc:
        cli_main(["doctor", "--help"])
    assert exc.value.code == 0
    doctor_help = capsys.readouterr().out
    assert "--items" in doctor_help
    assert "--threshold" in doctor_help
    assert "--incoming" in doctor_help


def test_cli_optimize_curve_ranks_by_exact_curve_score(capsys) -> None:
    rc = cli_main(
        _base_optimize(
            "--slots",
            "3",
            "--top",
            "2",
            "--beam-width",
            "5",
            "--pool-limit",
            "8",
            "--optimize-curve",
            "--curve-weights",
            "2,1,1",
            "--json",
        )
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["constraints"]["optimize_curve"] is True
    assert payload["constraints"]["curve_weights"] == ["2", "1", "1"]
    metrics = payload["curve_metrics"]
    assert metrics, "optimize_curve must report the trajectory of the returned builds"
    assert len(metrics) == len(payload["all_builds"])
    scores = [Fraction(item["curve_score_exact"]) for item in metrics]
    assert scores == sorted(scores, reverse=True)
    for item in metrics:
        assert item["weights"] == ["2", "1", "1"]
        assert [step["prefix_count"] for step in item["steps"]] == [1, 2, 3]
        assert Fraction(item["steps"][-1]["score_exact"]) == Fraction(item["final_score_exact"])
    smoothness = payload["back_smoothness"]
    assert smoothness is not None
    assert smoothness["items"] == metrics[0]["items"]
    assert isinstance(Fraction(smoothness["average_component_step_exact"]), Fraction)
    for build in payload["all_builds"]:
        assert any(
            sorted(build["items"], key=int) == sorted(item["items"], key=int) for item in metrics
        )


def test_cli_optimize_curve_text_report(capsys) -> None:
    rc = cli_main(
        _base_optimize(
            "--slots",
            "2",
            "--top",
            "1",
            "--beam-width",
            "4",
            "--pool-limit",
            "6",
            "--optimize-curve",
        )
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "optimize curve: enabled" in out
    assert "power curve (INT-02):" in out
    assert "back smoothness: max_recipe_gap=" in out


def test_cli_min_cycles_leaves_resourceless_champions_untouched(capsys) -> None:
    rc = cli_main(
        [
            "optimize",
            "--champion",
            "Garen",
            "--level",
            "11",
            "--objective",
            "move_speed",
            "--root",
            str(ROOT),
            "--jobs",
            "1",
            "--slots",
            "2",
            "--top",
            "2",
            "--beam-width",
            "4",
            "--pool-limit",
            "6",
            "--min-cycles",
            "5",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["constraints"]["min_cycles_exact"] == "5"
    assert payload["all_builds"], "a champion without mana must not be filtered out"
    for build in payload["all_builds"]:
        assert build["metrics"]["mana_applicable"] is False
        assert build["metrics"]["min_cycles_met"] is True


def test_cli_min_cycles_reports_exact_mana_autonomy(capsys) -> None:
    rc = cli_main(
        _ahri_rotation(
            "--slots",
            "2",
            "--top",
            "2",
            "--beam-width",
            "4",
            "--pool-limit",
            "6",
            "--min-cycles",
            "1",
            "--json",
        )
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["all_builds"]
    for build in payload["all_builds"]:
        metrics = build["metrics"]
        assert metrics["mana_applicable"] is True
        assert metrics["min_cycles_met"] is True
        assert Fraction(metrics["mana_cost_per_cycle_exact"]) > 0
        cycles = Fraction(metrics["mana_cycles_until_oom_exact"])
        assert cycles >= 1
        assert metrics["mana_cycles_until_oom"] == float(cycles)


def test_cli_scenario_reports_ahead_even_behind(capsys) -> None:
    rc = cli_main(
        _base_optimize(
            "--slots",
            "3",
            "--top",
            "1",
            "--beam-width",
            "4",
            "--pool-limit",
            "6",
            "--budget",
            "9000",
            "--scenario",
            "even",
            "--json",
        )
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["constraints"]["scenario"] == "even"
    state = payload["game_state"]
    assert state is not None
    assert state["base_budget"] == 9000
    assert [branch["name"] for branch in state["branches"]] == ["ahead", "even", "behind"]
    assert state["best_tilt"] in {"ahead", "even", "behind"}
    ahead, even, behind = state["branches"]
    assert ahead["level_delta"] == 2 and ahead["gold_delta"] == 1500
    assert even["level_delta"] == 0 and even["gold_delta"] == 0
    assert behind["level_delta"] == -2 and behind["gold_delta"] == -1500
    assert payload["all_builds"]


def test_cli_threshold_requires_the_mode_flag(capsys) -> None:
    rc = cli_main(_base_optimize("--slots", "2", "--threshold-target-hp", "1200"))
    assert rc == 2
    assert "requires --threshold" in capsys.readouterr().err


def test_cli_threshold_mode_reports_exact_requirement(capsys) -> None:
    rc = cli_main(
        _ahri_rotation(
            "--slots",
            "2",
            "--top",
            "2",
            "--beam-width",
            "4",
            "--pool-limit",
            "6",
            "--threshold",
            "oneshot",
            "--threshold-max-duration",
            "4",
            "--threshold-margin",
            "1/20",
            "--threshold-cc",
            "stun:1",
            "--json",
        )
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    threshold = payload["threshold"]
    assert threshold is not None
    assert threshold["spec"]["archetype"] == "oneshot"
    assert threshold["spec"]["target_hp_exact"] == "1500"
    assert threshold["spec"]["margin_exact"] == "1/20"
    assert threshold["spec"]["required_damage_exact"] == "1575"
    assert threshold["spec"]["max_duration_exact"] == "4"
    assert threshold["spec"]["enemy_cc"] == [
        {
            "kind": "stun",
            "seconds": 1.0,
            "seconds_exact": "1",
            "source": "enemy crowd control",
            "tenacity_applies": True,
        }
    ]
    assert isinstance(threshold["threshold_met"], bool)
    assert payload["all_builds"]
    for build in payload["all_builds"]:
        metrics = build["metrics"]
        assert isinstance(metrics["threshold_met"], bool)
        assert metrics["threshold_archetype"] == "oneshot"
        exact = metrics.get("overkill_damage_exact") or metrics.get("deficit_rotation_damage_exact")
        assert exact is not None, build["items"]
        Fraction(exact)


def test_cli_doctor_reports_exact_swaps(capsys) -> None:
    rc = cli_main(_doctor_cli("--json"))
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert float(Fraction(payload["score_exact"])) == payload["score"]
    assert payload["legal"] is True
    assert payload["violations"] == []
    assert payload["swaps"], "a suboptimal build must offer at least one improving swap"
    assert len(payload["swaps"]) <= 3
    previous = None
    for swap in payload["swaps"]:
        delta = Fraction(swap["delta_score_exact"])
        assert delta > 0
        assert swap["delta_score"] == float(delta)
        assert isinstance(swap["delta_gold"], int)
        assert swap["added_item"] not in payload["items"]
        assert swap["removed_item"] in payload["items"]
        assert swap["explanation"]
        if previous is not None:
            assert delta <= previous
        previous = delta
    overkill = payload["overkill"]
    assert overkill["damage_exact"] is not None
    assert overkill["surplus_exact"] == str(
        Fraction(overkill["damage_exact"]) - Fraction(overkill["target_hp_exact"])
    )
    assert payload["resource"]["evaluated"] is True


def test_cli_doctor_text_report_and_illegal_build(capsys) -> None:
    rc = cli_main(_doctor_cli())
    assert rc == 0
    out = capsys.readouterr().out
    assert "build doctor: Jinx level 16" in out
    assert "overkill: damage=" in out
    assert "top one-item swaps:" in out
    assert "label: Calculado" in out

    rc = cli_main(
        [
            "doctor",
            "--champion",
            "Jinx",
            "--level",
            "16",
            "--item",
            "3031",
            "--item",
            "3031",
            "--target-armor",
            "100",
            "--target-mr",
            "100",
            "--target-max-health",
            "2500",
            "--root",
            str(ROOT),
        ]
    )
    assert rc == 0
    illegal = capsys.readouterr().out
    assert "legal: false" in illegal
    assert "top one-item swaps: none" in illegal


# --- contract ----------------------------------------------------------------
def test_contract_doctor_operation_is_available() -> None:
    assert "doctor" in OPERATIONS
    assert "optimize" in OPERATIONS


def test_contract_optimize_exposes_v15_params_with_exact_fractions() -> None:
    resp = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "optimize",
            "params": {
                "champion": "Garen",
                "level": 11,
                "objective": "move_speed",
                "slots": 2,
                "top": 1,
                "beam_width": 4,
                "pool_limit": 6,
                "jobs": 1,
                "optimize_curve": True,
                "curve_weights": [2, 1],
                "min_cycles": 2,
                "miss_slots": [],
                "scenario": None,
            },
        },
        ROOT,
    )
    assert resp["ok"] is True, resp.get("error")
    constraints = resp["result"]["constraints"]
    for key in NEW_PARAMS:
        assert key in constraints, key
    assert constraints["optimize_curve"] is True
    assert constraints["curve_weights"] == ["2", "1"]
    assert constraints["min_cycles_exact"] == "2"
    assert constraints["threshold"] is None
    assert constraints["scenario"] is None
    metrics = resp["result"]["curve_metrics"]
    assert metrics
    for item in metrics:
        assert isinstance(Fraction(item["curve_score_exact"]), Fraction)
        assert item["curve_score"] == float(Fraction(item["curve_score_exact"]))
    assert resp["result"]["back_smoothness"]["max_recipe_gap"] >= 0
    for build in resp["result"]["all_builds"]:
        assert build["metrics"]["mana_applicable"] is False
        assert build["metrics"]["min_cycles_met"] is True


def test_contract_optimize_threshold_serializes_exact_requirement() -> None:
    resp = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "optimize",
            "params": {
                "champion": "Ahri",
                "level": 11,
                "objective": "rotation_damage",
                "slots": 2,
                "top": 2,
                "beam_width": 4,
                "pool_limit": 6,
                "jobs": 1,
                "timeline": True,
                "learned": {"Q": 5, "W": 5, "E": 5, "R": 3},
                "target": {"armor": 40, "mr": 40, "max_health": 1500},
                "threshold": {
                    "archetype": "oneshot",
                    "margin": "1/20",
                    "max_duration": 4,
                    "secondary_objective": "ability_haste",
                    "cc": [{"kind": "stun", "seconds": "3/2"}],
                },
            },
        },
        ROOT,
    )
    assert resp["ok"] is True, resp.get("error")
    threshold = resp["result"]["threshold"]
    assert threshold["spec"]["target_hp_exact"] == "1500"
    assert threshold["spec"]["required_damage_exact"] == "1575"
    assert threshold["spec"]["margin_exact"] == "1/20"
    assert threshold["spec"]["max_duration_exact"] == "4"
    assert threshold["spec"]["secondary_objective"] == "ability_haste"
    assert threshold["spec"]["enemy_cc"][0]["seconds_exact"] == "3/2"
    assert threshold["spec"]["enemy_cc"][0]["tenacity_applies"] is True
    assert isinstance(threshold["threshold_met"], bool)
    assert threshold["states_evaluated"] >= 1
    for build in resp["result"]["all_builds"]:
        assert build["metrics"]["threshold_archetype"] == "oneshot"


def test_contract_optimize_rejects_invalid_v15_params() -> None:
    base = {
        "champion": "Zeri",
        "level": 16,
        "objective": "move_speed",
        "slots": 2,
        "top": 1,
        "beam_width": 3,
        "pool_limit": 6,
    }
    cases = (
        {"scenario": "every"},
        {"min_cycles": -1},
        {"skillshot_reliability": 2},
        {"miss_slots": ["Q"], "skillshot_reliability": 1},
        {"curve_weights": [-1, -1]},
        {"threshold": {"archetype": "no_such_archetype"}},
        {"threshold": {"archetype": "oneshot"}},
        {
            "threshold": {
                "archetype": "oneshot",
                "target_hp": 1000,
                "cc": [{"kind": "nap", "seconds": 1}],
            }
        },
        {"threshold": "oneshot"},
    )
    for extra in cases:
        resp = execute_request(
            {"schema": CONTRACT_SCHEMA, "operation": "optimize", "params": {**base, **extra}},
            ROOT,
        )
        assert resp["ok"] is False, extra
        assert resp["error"]["code"] == "invalid_input", extra


def test_contract_doctor_reports_exact_fractions() -> None:
    resp = execute_request(
        {
            "schema": CONTRACT_SCHEMA,
            "operation": "doctor",
            "params": {
                "champion": "Jinx",
                "level": 16,
                "items": ["3031", "3072", "6670"],
                "objective": "rotation_damage",
                "target": {"armor": 100, "mr": 100, "max_health": 2500},
            },
        },
        ROOT,
    )
    assert resp["ok"] is True, resp.get("error")
    assert resp["result_label"] == "Calculado"
    result = resp["result"]
    assert result["label"] == "Calculado"
    assert float(Fraction(result["score_exact"])) == result["score"]
    assert result["legal"] is True
    assert result["swaps"]
    for swap in result["swaps"]:
        delta = Fraction(swap["delta_score_exact"])
        assert delta > 0
        assert swap["delta_score"] == float(delta)
    overkill = result["overkill"]
    assert overkill["damage_exact"] is not None
    assert overkill["target_hp_exact"] == "2500"
    assert overkill["surplus_exact"] == str(
        Fraction(overkill["damage_exact"]) - Fraction(overkill["target_hp_exact"])
    )
    resource = result["resource"]
    assert resource["applicable"] is True
    assert Fraction(resource["cost_per_cycle_exact"]) > 0
    assert Fraction(resource["ehp_physical_exact"]) > 0
    assert resp["weakest_input_label"] in {"Oficial", "Derivado", "Pendiente de verificación"}


def test_contract_doctor_rejects_invalid_params() -> None:
    base = {"champion": "Jinx", "level": 16, "items": ["3031"]}
    cases = (
        {"objective": "no_such_objective"},
        {"threshold": {"archetype": "no_such_archetype"}},
        {"threshold": {"archetype": "survive_burst", "min_hp_margin": 100}},
        {"target": {"armor": 100}},
    )
    for extra in cases:
        resp = execute_request(
            {"schema": CONTRACT_SCHEMA, "operation": "doctor", "params": {**base, **extra}},
            ROOT,
        )
        assert resp["ok"] is False, extra
        assert resp["error"]["code"] in {"invalid_input", "missing_input"}, extra


# --- MCP ---------------------------------------------------------------------
def test_mcp_lol_doctor_tool_and_optimize_schema_expose_v15_params() -> None:
    doctor = _tool("lol_doctor")
    assert doctor["inputSchema"]["required"] == ["champion", "level", "items"]
    assert "swaps" in doctor["description"] or "one-item" in doctor["description"]

    props = _tool("lol_optimize")["inputSchema"]["properties"]
    for key in NEW_PARAMS:
        assert key in props, key
    assert props["threshold"]["properties"]["archetype"]["enum"] == sorted(
        {"oneshot", "reset_kill", "survive_burst", "frontline_hold"}
    )
    assert props["scenario"]["enum"] == ["ahead", "behind", "even"]
    assert props["optimize_curve"]["type"] == "boolean"
    assert props["skillshot_reliability"]["maximum"] == 1


def test_mcp_instructions_and_translate_prompt_mention_doctor_and_threshold() -> None:
    assert "lol_doctor" in SERVER_INSTRUCTIONS
    assert "threshold" in SERVER_INSTRUCTIONS.lower()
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
                "arguments": {"question": "¿Qué falla en mi build de Jinx?"},
            },
        },
    ]
    raw_in = "\n".join(json.dumps(r, ensure_ascii=False) for r in requests) + "\n"
    out_buf = io.StringIO()
    assert server.serve_stdio(io.StringIO(raw_in), out_buf) == 0
    text = out_buf.getvalue()
    assert "lol_doctor" in text
    assert "threshold" in text
    assert "optimize_curve" in text
    assert "NEVER a purchase order" in text
    assert "delta_score / item_gold" in text
    assert "min_cycles" in text


def test_mcp_lol_doctor_roundtrip() -> None:
    server = MCPServer(ROOT)
    call = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {
            "name": "lol_doctor",
            "arguments": {
                "champion": "Jinx",
                "level": 16,
                "items": ["3031", "3072", "6670"],
                "target": {"armor": 100, "mr": 100, "max_health": 2500},
            },
        },
    }
    raw_in = json.dumps(call, ensure_ascii=False) + "\n"
    out_buf = io.StringIO()
    assert server.serve_stdio(io.StringIO(raw_in), out_buf) == 0
    response = json.loads(out_buf.getvalue().strip())
    envelope = response["result"]["structuredContent"]
    assert envelope["ok"] is True, envelope.get("error")
    assert envelope["operation"] == "doctor"
    result = envelope["result"]
    assert result["swaps"]
    assert Fraction(result["swaps"][0]["delta_score_exact"]) > 0
    assert response["result"]["isError"] is False


def test_mcp_lol_optimize_roundtrip_with_v15_params() -> None:
    server = MCPServer(ROOT)
    call = {
        "jsonrpc": "2.0",
        "id": 4,
        "method": "tools/call",
        "params": {
            "name": "lol_optimize",
            "arguments": {
                "champion": "Garen",
                "level": 11,
                "objective": "move_speed",
                "slots": 2,
                "top": 1,
                "beam_width": 4,
                "pool_limit": 6,
                "jobs": 1,
                "optimize_curve": True,
                "min_cycles": 2,
            },
        },
    }
    raw_in = json.dumps(call, ensure_ascii=False) + "\n"
    out_buf = io.StringIO()
    assert server.serve_stdio(io.StringIO(raw_in), out_buf) == 0
    envelope = json.loads(out_buf.getvalue().strip())["result"]["structuredContent"]
    assert envelope["ok"] is True, envelope.get("error")
    constraints = envelope["result"]["constraints"]
    assert constraints["optimize_curve"] is True
    assert constraints["min_cycles_exact"] == "2"
    assert envelope["result"]["curve_metrics"]
    assert envelope["result"]["all_builds"][0]["metrics"]["min_cycles_met"] is True
