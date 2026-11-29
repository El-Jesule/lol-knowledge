"""Deterministic multi-process execution helpers (PERF-07)."""

from __future__ import annotations

import os
import pickle
from concurrent.futures import ProcessPoolExecutor
from typing import Any

from ..cache import DEFAULT_CACHE

_WORKER_EVALUATOR: Any = None


def _worker_init(evaluator_blob: bytes | None) -> None:
    global _WORKER_EVALUATOR
    _ = DEFAULT_CACHE
    if evaluator_blob is not None:
        _WORKER_EVALUATOR = pickle.loads(evaluator_blob)


def _worker_eval(keys: list) -> list:
    global _WORKER_EVALUATOR
    out = []
    for key in keys:
        canonical = tuple(sorted(key, key=lambda x: int(x)))
        if _WORKER_EVALUATOR is None:
            out.append((canonical, None))
            continue
        result = _WORKER_EVALUATOR.evaluate(canonical)
        out.append((canonical, result))
    out.sort(key=lambda pair: pair[0])
    return out


def resolve_jobs(
    jobs,
    batch_len,
    *,
    objective=None,
    slots=6,
    ornn_upgrade=False,
    secondary_objective=None,
):
    if jobs == "auto":
        high_cost = objective == "duel" or (
            slots >= 5 and (bool(ornn_upgrade) or secondary_objective is not None)
        )
        if high_cost and batch_len >= 32:
            return max(2, min(os.cpu_count() or 1, 4))
        return 1
    if isinstance(jobs, bool) or not isinstance(jobs, int):
        raise ValueError(f"jobs must be 'auto' or an int >= 1, got {jobs!r}")
    if jobs < 1:
        raise ValueError(f"jobs must be >= 1, got {jobs}")
    return min(jobs, os.cpu_count() or 1)


def evaluate_many(evaluator, keys, jobs=1, *, context=None):
    ctx = context or {}
    canonical_keys = [tuple(sorted(k, key=lambda x: int(x))) for k in keys]
    uncached = []
    cached_results = {}
    for key in canonical_keys:
        if key in getattr(evaluator, "cache", {}):
            cached_results[key] = evaluator.cache[key]
        else:
            uncached.append(key)

    n_workers = resolve_jobs(
        jobs,
        len(uncached),
        objective=ctx.get("objective"),
        slots=ctx.get("slots", 6),
        ornn_upgrade=ctx.get("ornn_upgrade", False),
        secondary_objective=ctx.get("secondary_objective"),
    )

    new_results = []
    if uncached:
        if n_workers <= 1:
            for key in uncached:
                new_results.append((key, evaluator.evaluate(key)))
        else:
            blob = pickle.dumps(evaluator)
            chunk_size = max(1, (len(uncached) + n_workers - 1) // n_workers)
            chunks = [uncached[i : i + chunk_size] for i in range(0, len(uncached), chunk_size)]
            with ProcessPoolExecutor(
                max_workers=n_workers,
                initializer=_worker_init,
                initargs=(blob,),
            ) as executor:
                futures = [executor.submit(_worker_eval, chunk) for chunk in chunks]
                for fut in futures:
                    new_results.extend(fut.result())
            evaluator.evaluations = getattr(evaluator, "evaluations", 0) + len(uncached)
            for key, result in new_results:
                evaluator.cache[key] = result

    merged = {}
    merged.update(cached_results)
    for key, result in new_results:
        merged[key] = result
    ordered = sorted(merged.items(), key=lambda pair: pair[0])
    return ordered
