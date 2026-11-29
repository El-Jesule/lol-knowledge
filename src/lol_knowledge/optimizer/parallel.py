"""Deterministic multi-process execution helpers (PERF-07).

Reuses a single ``ProcessPoolExecutor`` across an entire ``optimize_build``
invocation, initializing workers once with a cache-free evaluator and sending
only canonical ``tuple[str, ...]`` item-ID batches over IPC.
"""

from __future__ import annotations

import os
import pickle
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from typing import Any

from ..cache import DEFAULT_CACHE

_WORKER_EVALUATOR: Any = None
# Minimum uncached batch size to dispatch to an already-warm worker pool.
_WARM_POOL_MIN_BATCH = 4
# Minimum uncached batch size before auto mode spawns a worker pool on Windows.
_AUTO_SPAWN_MIN_BATCH_DUEL = 24
_AUTO_SPAWN_MIN_BATCH_HEAVY = 48


def _worker_init(evaluator_blob: bytes | None) -> None:
    global _WORKER_EVALUATOR
    _ = DEFAULT_CACHE
    if evaluator_blob is not None:
        _WORKER_EVALUATOR = pickle.loads(evaluator_blob)


def _worker_eval(keys: list[tuple[str, ...]]) -> list[tuple[tuple[str, ...], Any]]:
    global _WORKER_EVALUATOR
    out: list[tuple[tuple[str, ...], Any]] = []
    for key in keys:
        canonical = tuple(sorted(key, key=lambda x: int(x)))
        if _WORKER_EVALUATOR is None:
            out.append((canonical, None))
            continue
        result = _WORKER_EVALUATOR.evaluate(canonical)
        out.append((canonical, result))
    out.sort(key=lambda pair: pair[0])
    return out


def _validate_jobs_value(jobs: int | str) -> int | str:
    if jobs == "auto":
        return "auto"
    if isinstance(jobs, bool) or not isinstance(jobs, int):
        raise ValueError(f"jobs must be 'auto' or an int >= 1, got {jobs!r}")
    if jobs < 1:
        raise ValueError(f"jobs must be >= 1, got {jobs}")
    return jobs


def resolve_jobs(
    jobs: int | str,
    batch_len: int,
    *,
    objective: str | None = None,
    slots: int = 6,
    ornn_upgrade: bool = False,
    secondary_objective: str | None = None,
    pool_warm: bool = False,
) -> int:
    """Resolve worker count for one evaluation batch without hurting single-core latency."""
    validated = _validate_jobs_value(jobs)
    max_cpus = os.cpu_count() or 1
    if validated == "auto":
        if max_cpus <= 1:
            return 1
        heavy_duel = objective == "duel" and slots >= 3
        heavy_ornn_combat = (
            slots >= 5
            and bool(ornn_upgrade)
            and objective in {"rotation_damage", "dps", "duel", "time_to_die"}
        )
        if not (heavy_duel or heavy_ornn_combat):
            return 1
        min_batch = (
            _WARM_POOL_MIN_BATCH
            if pool_warm
            else (_AUTO_SPAWN_MIN_BATCH_DUEL if heavy_duel else _AUTO_SPAWN_MIN_BATCH_HEAVY)
        )
        if batch_len >= min_batch:
            return min(max_cpus, 4)
        return 1
    assert isinstance(validated, int)
    n_workers = min(validated, max_cpus)
    if n_workers <= 1:
        return 1
    if batch_len < (_WARM_POOL_MIN_BATCH if pool_warm else 2):
        return 1
    return n_workers


def _pickle_evaluator_without_cache(evaluator: Any) -> bytes:
    """Serialize ``evaluator`` with empty caches so workers start lean."""
    saved: list[tuple[Any, str, Any]] = []
    for obj in (
        evaluator,
        getattr(evaluator, "_primary_eval", None),
        getattr(evaluator, "_secondary_eval", None),
    ):
        if obj is None:
            continue
        for attr in ("cache", "visited"):
            if attr in getattr(obj, "__dict__", {}):
                saved.append((obj, attr, obj.__dict__[attr]))
                obj.__dict__[attr] = {}
    try:
        return pickle.dumps(evaluator)
    finally:
        for obj, attr, orig in saved:
            obj.__dict__[attr] = orig


class ParallelEvaluator:
    """Lifecycle-scoped deterministic pool reused across one ``optimize_build`` call."""

    def __init__(
        self,
        evaluator: Any,
        jobs: int | str = 1,
        *,
        context: Mapping[str, Any] | None = None,
    ) -> None:
        self.evaluator = evaluator
        self.jobs = _validate_jobs_value(jobs)
        self.context = dict(context or {})
        self._executor: ProcessPoolExecutor | None = None
        self._n_workers = 1
        self._picklable = getattr(evaluator, "incoming_hits_for_sheet", None) is None

    def __enter__(self) -> ParallelEvaluator:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
            self._n_workers = 1

    def _ensure_pool(self, n_workers: int) -> ProcessPoolExecutor:
        if self._executor is not None:
            return self._executor
        blob = _pickle_evaluator_without_cache(self.evaluator)
        self._executor = ProcessPoolExecutor(
            max_workers=n_workers,
            initializer=_worker_init,
            initargs=(blob,),
        )
        self._n_workers = n_workers
        return self._executor

    def evaluate_many(self, keys: Sequence[Sequence[str]]) -> list[tuple[tuple[str, ...], Any]]:
        """Evaluate ``keys`` deterministically, reusing the shared pool and cache."""
        cache = getattr(self.evaluator, "cache", None)
        cached_results: dict[tuple[str, ...], Any] = {}
        uncached_set: set[tuple[str, ...]] = set()
        for raw_key in keys:
            canonical = tuple(sorted(raw_key, key=lambda x: int(x)))
            if cache is not None and canonical in cache:
                cached_results[canonical] = cache[canonical]
            else:
                uncached_set.add(canonical)
        uncached = sorted(uncached_set)

        new_results: list[tuple[tuple[str, ...], Any]] = []
        if uncached:
            if not self._picklable:
                n_workers = 1
            else:
                n_workers = resolve_jobs(
                    self.jobs,
                    len(uncached),
                    objective=self.context.get("objective"),
                    slots=int(self.context.get("slots", 6)),
                    ornn_upgrade=bool(self.context.get("ornn_upgrade", False)),
                    secondary_objective=self.context.get("secondary_objective"),
                    pool_warm=self._executor is not None,
                )
            if n_workers <= 1:
                for key in uncached:
                    new_results.append((key, self.evaluator.evaluate(key)))
            else:
                executor = self._ensure_pool(n_workers)
                active_workers = self._n_workers
                # Split into 4x workers chunks for dynamic load balancing on uneven duel fights.
                n_chunks = min(len(uncached), active_workers * 4)
                chunk_size = max(1, (len(uncached) + n_chunks - 1) // n_chunks)
                chunks = [uncached[i : i + chunk_size] for i in range(0, len(uncached), chunk_size)]
                futures = [executor.submit(_worker_eval, chunk) for chunk in chunks]
                for fut in futures:
                    new_results.extend(fut.result())
                new_results.sort(key=lambda pair: pair[0])
                self.evaluator.evaluations = getattr(self.evaluator, "evaluations", 0) + len(
                    uncached
                )
                if cache is not None:
                    for key, result in new_results:
                        cache[key] = result

        merged: dict[tuple[str, ...], Any] = {}
        merged.update(cached_results)
        for key, result in new_results:
            merged[key] = result
        return sorted(merged.items(), key=lambda pair: pair[0])


def evaluate_many(
    evaluator: Any,
    keys: Sequence[Sequence[str]],
    jobs: int | str = 1,
    *,
    context: Mapping[str, Any] | None = None,
    runner: ParallelEvaluator | None = None,
) -> list[tuple[tuple[str, ...], Any]]:
    """Evaluate a batch of item tuples, reusing ``runner`` when provided."""
    if runner is not None:
        return runner.evaluate_many(keys)
    with ParallelEvaluator(evaluator, jobs=jobs, context=context) as local_runner:
        return local_runner.evaluate_many(keys)
