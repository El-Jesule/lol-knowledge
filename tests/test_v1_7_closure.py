"""v1.7.0 closure: full-roster sweep, surface parity and warm reference timings.

The sweep runs ``stats``, ``rotation``, ``duel``, ``optimize`` and ``doctor``
over the real 173-champion roster. Every operation must return ``ok: true``
without unexpected exceptions, a positive rotation/duel damage and a build or
diagnosis in ``optimize``/``doctor``.

Warm reference medians measured on 2026-11-30 (Python 3.14, Windows 11, this
repository, ``lol-knowledge-contract/1``):

===========================  ==========
Operation                    Median
===========================  ==========
``stats``                    1.02 ms
``rotation`` (one attack)    1.64 ms
``duel`` 1v1                 13.07 ms
``optimize`` ``slots=1``     44.3 ms
``doctor`` (3 items)         1.16 s
``optimize`` ``slots=6``     1.35 s (``move_speed``, default budget)
``optimize`` ``slots=6``     3.63 s (``rotation_damage``, measured probe)
===========================  ==========

The ceilings asserted below are regression guards with generous headroom for
slower CI machines; they are not the aspirational targets of the phase
document. The 6-slot numbers are recorded as measured reality, so the sweep
documents that the phase's ``< 1 s`` goal for a full 6-slot search was not met.
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from lol_knowledge import __version__
from lol_knowledge.cli import main as cli_main
from lol_knowledge.contract import CONTRACT_SCHEMA, OPERATIONS, execute_request
from lol_knowledge.damage.report import set_display_rounding
from lol_knowledge.mcp_server import TOOLS

ROOT = Path(__file__).resolve().parents[1]
CHAMPIONS = ROOT / "lol-knowledge" / "champions"
CHAMPION_IDS = tuple(sorted(path.parent.name for path in CHAMPIONS.glob("*/kit.json")))
EXPECTED_CHAMPIONS = 173
LEVEL = 11
DOCTOR_ITEMS = ("3047",)
TARGET = {"armor": 40, "mr": 40, "max_health": 1500}
DOCTOR_TARGET = {"armor": 100, "mr": 100, "max_health": 2500}

# Operational ceilings (ms) for warm calls; see the module docstring.
STATS_CEILING_MS = 5.0
ROTATION_CEILING_MS = 5.0
DUEL_CEILING_MS = 50.0
OPTIMIZE_SINGLE_SLOT_CEILING_MS = 250.0
OPTIMIZE_SIX_SLOT_CEILING_MS = 5000.0
DOCTOR_CEILING_MS = 4000.0

CLI_CALCULATING_COMMANDS = frozenset(
    {"stats", "ability", "rotation", "survive", "duel", "optimize", "doctor"}
)
WARM_REFERENCE_MS: dict[str, float] = {}


def _execute(operation: str, params: Mapping[str, object]) -> dict:
    return execute_request(
        {"schema": CONTRACT_SCHEMA, "operation": operation, "params": dict(params)},
        ROOT,
    )


def _stats_params(champion: str) -> dict:
    return {"champion": champion, "level": LEVEL}


def _rotation_params(champion: str) -> dict:
    return {
        "champion": champion,
        "level": LEVEL,
        "steps": "attack",
        "target": TARGET,
    }


def _duel_params(champion: str) -> dict:
    return {
        "fighter_a": {"champion": champion, "level": LEVEL},
        "fighter_b": {"champion": champion, "level": LEVEL},
    }


def _optimize_params(champion: str) -> dict:
    return {
        "champion": champion,
        "level": LEVEL,
        "objective": "move_speed",
        "slots": 1,
        "top": 1,
        "beam_width": 2,
        "pool_limit": 4,
        "jobs": 1,
    }


def _doctor_params(champion: str) -> dict:
    return {
        "champion": champion,
        "level": LEVEL,
        "items": list(DOCTOR_ITEMS),
        "target": DOCTOR_TARGET,
    }


PARAM_BUILDERS: dict[str, Callable[[str], dict]] = {
    "stats": _stats_params,
    "rotation": _rotation_params,
    "duel": _duel_params,
    "optimize": _optimize_params,
    "doctor": _doctor_params,
}


def _check_result(operation: str, champion: str, response: dict) -> str | None:
    """Return a failure description, or ``None`` when the call is healthy."""
    if not response.get("ok"):
        return f"{champion} {operation}: {response.get('error')}"
    result = response["result"]
    if operation == "rotation" and result["total"] <= 0:
        return f"{champion} rotation: total damage is not positive"
    if operation == "duel":
        dealt_a = result["fighter_a"]["damage_dealt"]
        dealt_b = result["fighter_b"]["damage_dealt"]
        if dealt_a <= 0 or dealt_b <= 0:
            return f"{champion} duel: zero damage dealt"
        if abs(dealt_a - dealt_b) > 1e-9:
            return f"{champion} duel: mirror fighters disagree"
    if operation == "optimize" and not result["all_builds"]:
        return f"{champion} optimize: no build returned"
    if operation == "doctor" and "score" not in result:
        return f"{champion} doctor: no score returned"
    return None


# --- version -----------------------------------------------------------------
def test_version_is_1_7_0() -> None:
    assert __version__ == "1.7.0"


# --- roster ------------------------------------------------------------------
def test_sweep_covers_the_real_173_champion_roster() -> None:
    assert len(CHAMPION_IDS) == EXPECTED_CHAMPIONS, (
        f"expected {EXPECTED_CHAMPIONS} kits, found {len(CHAMPION_IDS)}"
    )
    assert "Senna" in CHAMPION_IDS
    assert "Zaahen" in CHAMPION_IDS


@pytest.mark.parametrize("operation", tuple(PARAM_BUILDERS))
def test_full_roster_sweep_has_no_unexpected_exceptions(operation: str) -> None:
    failures: list[str] = []
    for champion in CHAMPION_IDS:
        params = PARAM_BUILDERS[operation](champion)
        try:
            response = _execute(operation, params)
        except Exception as exc:  # pragma: no cover - only on an engine defect
            failures.append(f"{champion} {operation}: unexpected {type(exc).__name__}: {exc}")
            continue
        failure = _check_result(operation, champion, response)
        if failure is not None:
            failures.append(failure)
    assert not failures, "\n".join(failures[:20])


# --- surfaces ----------------------------------------------------------------
def test_cli_contract_and_mcp_expose_the_current_operations(capsys) -> None:
    for command in CLI_CALCULATING_COMMANDS:
        with pytest.raises(SystemExit) as exc:
            cli_main([command, "--help"])
        assert exc.value.code == 0, command
        assert "--help" in capsys.readouterr().out, command

    assert set(OPERATIONS) > CLI_CALCULATING_COMMANDS
    assert set(OPERATIONS) == {
        "lookup",
        "stats",
        "ability",
        "rotation",
        "survive",
        "duel",
        "optimize",
        "doctor",
    }
    assert {tool["name"] for tool in TOOLS} == {f"lol_{name}" for name in OPERATIONS}


def test_cli_doctor_text_accepts_display_rounding(capsys) -> None:
    """Regression: ``doctor`` text mode must accept the phase's display rounding flag."""
    command = [
        "doctor",
        "--champion",
        "Jinx",
        "--level",
        "16",
        "--items",
        "3031,3072,3047",
        "--target-armor",
        "100",
        "--target-mr",
        "100",
        "--target-max-health",
        "2500",
        "--root",
        str(ROOT),
        "--display-rounding",
        "game",
    ]
    try:
        assert cli_main(command) == 0
        captured = capsys.readouterr()
        assert "build doctor: Jinx" in captured.out
        assert "score:" in captured.out
    finally:
        # The text reporters share a module-level rounding mode; restore the
        # default so later exact-value assertions in the process are not rounded.
        set_display_rounding("exact")


# --- warm reference timings --------------------------------------------------
def _warm_median(call: Callable[[], object], *, repeats: int = 5) -> float:
    call()  # warm caches
    samples = []
    for _ in range(repeats):
        started = time.perf_counter()
        call()
        samples.append((time.perf_counter() - started) * 1000.0)
    return statistics.median(samples)


def _assert_ceiling(name: str, measured: float, ceiling: float) -> None:
    WARM_REFERENCE_MS[name] = round(measured, 3)
    assert measured <= ceiling, f"{name} warm median {measured:.1f} ms > {ceiling:.0f} ms"


def test_warm_reference_timings_stay_within_regression_ceilings() -> None:
    cases = {
        "stats": (
            lambda: _execute("stats", _stats_params("Ahri")),
            STATS_CEILING_MS,
        ),
        "rotation": (
            lambda: _execute("rotation", _rotation_params("Ahri")),
            ROTATION_CEILING_MS,
        ),
        "duel": (
            lambda: _execute("duel", _duel_params("Ahri")),
            DUEL_CEILING_MS,
        ),
        "optimize_slots_1": (
            lambda: _execute("optimize", _optimize_params("Ahri")),
            OPTIMIZE_SINGLE_SLOT_CEILING_MS,
        ),
        "doctor_three_items": (
            lambda: _execute(
                "doctor",
                {
                    "champion": "Ahri",
                    "level": LEVEL,
                    "items": ["3031", "3072", "3047"],
                    "target": DOCTOR_TARGET,
                },
            ),
            DOCTOR_CEILING_MS,
        ),
        "optimize_slots_6": (
            lambda: _execute(
                "optimize",
                {
                    "champion": "Ahri",
                    "level": 16,
                    "objective": "move_speed",
                    "slots": 6,
                    "budget": 18000,
                    "jobs": 1,
                },
            ),
            OPTIMIZE_SIX_SLOT_CEILING_MS,
        ),
    }
    for name, (call, ceiling) in cases.items():
        _assert_ceiling(name, _warm_median(call), ceiling)

    # Recorded in the module docstring: the measured 6-slot search is far above
    # the phase's < 1 s target, so the closure reports the real number.
    assert WARM_REFERENCE_MS["optimize_slots_6"] > 1000.0
    print("warm reference medians (ms):", WARM_REFERENCE_MS)
