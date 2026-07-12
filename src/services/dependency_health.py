from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Awaitable, Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from threading import BoundedSemaphore
from typing import Any

from sqlalchemy import text

from src.core.config import Settings, get_settings
from src.core.error_response import DEPENDENCY_ERROR_MESSAGE, get_trace_id


_DEPENDENCY_NAMES = (
    "postgres",
    "redis",
    "minio",
    "vector_store",
    "neo4j",
)
_REQUIRED_VECTOR_COLLECTIONS = ("knowledge_docs",)
_DISABLED_MESSAGE = "依赖未启用"
_TIMEOUT_MESSAGE = "依赖检查超时"
_VECTOR_NOT_READY_MESSAGE = "证据库尚未就绪"
# Match submission capacity to workers so the executor cannot build a backlog.
_SYNC_PROBE_MAX_WORKERS = 8
_SYNC_PROBE_EXECUTOR = ThreadPoolExecutor(
    max_workers=_SYNC_PROBE_MAX_WORKERS,
    thread_name_prefix="dependency-health",
)
_SYNC_PROBE_SLOTS = BoundedSemaphore(_SYNC_PROBE_MAX_WORKERS)


class _ProbeFailed(Exception):
    """Internal signal for an unhealthy probe without public details."""


async def collect_dependency_health(
    *,
    settings: Settings | None = None,
    db_engine: Any = None,
    redis_factory: Callable[[], Any] | None = None,
    minio_factory: Callable[[], Any] | None = None,
    vector_status_factory: Callable[[], Any] | None = None,
    neo4j_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Collect a bounded, stable dependency status without exposing internals."""
    active_settings = settings if settings is not None else get_settings()
    trace_id = get_trace_id()
    enabled = {
        "postgres": active_settings.APP_RUNTIME_MODE == "standard",
        "redis": active_settings.APP_RUNTIME_MODE == "standard",
        "minio": active_settings.MINIO_ENABLED,
        "vector_store": True,
        "neo4j": active_settings.NEO4J_ENABLED,
    }
    probes: dict[str, Callable[[], Awaitable[Any]]] = {
        "postgres": lambda: _probe_postgres(db_engine),
        "redis": lambda: _probe_redis(redis_factory),
        "minio": lambda: _probe_minio(
            minio_factory,
            active_settings.MINIO_BUCKET,
        ),
        "vector_store": lambda: _probe_vector(vector_status_factory),
        "neo4j": lambda: _probe_neo4j(neo4j_factory),
    }

    tasks = {
        name: asyncio.create_task(
            _run_probe(
                name,
                probes[name],
                active_settings.DEPENDENCY_CHECK_TIMEOUT_SECONDS,
                trace_id,
            )
        )
        for name in _DEPENDENCY_NAMES
        if enabled[name]
    }
    completed = await asyncio.gather(*tasks.values()) if tasks else []
    probed = dict(zip(tasks, completed))
    dependencies = {
        name: probed[name] if enabled[name] else _disabled(trace_id)
        for name in _DEPENDENCY_NAMES
    }
    status = "degraded" if any(
        item["enabled"]
        and (item["ok"] is not True or item["ready"] is not True)
        for item in dependencies.values()
    ) else "ok"
    return {
        "status": status,
        "mode": active_settings.APP_RUNTIME_MODE,
        "trace_id": trace_id,
        "dependencies": dependencies,
    }


async def _run_probe(
    name: str,
    probe: Callable[[], Awaitable[Any]],
    timeout_seconds: float,
    trace_id: str,
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        payload = await asyncio.wait_for(probe(), timeout=timeout_seconds)
    except TimeoutError:
        result = _failure(
            name,
            f"{name.upper()}_TIMEOUT",
            _TIMEOUT_MESSAGE,
            trace_id,
            started,
        )
    except Exception:
        result = _failure(
            name,
            f"{name.upper()}_UNAVAILABLE",
            DEPENDENCY_ERROR_MESSAGE,
            trace_id,
            started,
        )
    else:
        if name == "vector_store":
            result = _vector_result(payload, trace_id, started)
        else:
            result = _healthy(trace_id, started)
    return result


async def _probe_postgres(db_engine: Any) -> None:
    active_engine = await _resolve_dependency(
        db_engine,
        _load_database_engine,
    )
    connection_context = await _call_maybe_async(
        active_engine.connect,
        await_sync_result=False,
    )
    async with connection_context as connection:
        await _call_maybe_async(connection.execute, text("SELECT 1"))


async def _probe_redis(factory: Callable[[], Any] | None) -> None:
    active_factory = await _resolve_dependency(factory, _load_redis_factory)
    client = await _call_maybe_async(active_factory)
    result = await _call_maybe_async(client.ping)
    if result is False:
        raise _ProbeFailed


async def _probe_minio(
    factory: Callable[[], Any] | None,
    bucket: str,
) -> None:
    active_factory = await _resolve_dependency(factory, _load_minio_factory)
    client = await _call_maybe_async(active_factory)
    result = await _call_maybe_async(client.bucket_exists, bucket)
    if result is False:
        raise _ProbeFailed


async def _probe_vector(
    factory: Callable[[], Any] | None,
) -> Mapping[str, Any]:
    active_factory = await _resolve_dependency(
        factory,
        _load_vector_status_factory,
    )
    status = await _call_maybe_async(active_factory)
    if not isinstance(status, Mapping):
        raise _ProbeFailed
    return status


async def _probe_neo4j(factory: Callable[[], Any] | None) -> None:
    active_factory = await _resolve_dependency(factory, _load_neo4j_factory)
    driver = await _call_maybe_async(active_factory)
    await _call_maybe_async(driver.verify_connectivity)


async def _call_maybe_async(
    callable_obj: Callable[..., Any],
    *args: Any,
    await_sync_result: bool = True,
) -> Any:
    call_method = getattr(callable_obj, "__call__", None)
    is_async = inspect.iscoroutinefunction(callable_obj) or (
        call_method is not None and inspect.iscoroutinefunction(call_method)
    )
    if is_async:
        return await callable_obj(*args)
    # A probe timeout cancels only the wait; the slot remains reserved until
    # the underlying sync call actually finishes (or is dequeued and runs).
    value = await asyncio.shield(
        asyncio.wrap_future(_submit_sync_probe(callable_obj, *args))
    )
    if await_sync_result and inspect.isawaitable(value):
        return await value
    return value


def _submit_sync_probe(
    callable_obj: Callable[..., Any],
    *args: Any,
) -> Future[Any]:
    if not _SYNC_PROBE_SLOTS.acquire(blocking=False):
        raise TimeoutError
    try:
        future = _SYNC_PROBE_EXECUTOR.submit(callable_obj, *args)
    except BaseException:
        _SYNC_PROBE_SLOTS.release()
        raise
    future.add_done_callback(_release_sync_probe_slot)
    return future


def _release_sync_probe_slot(_future: Future[Any]) -> None:
    _SYNC_PROBE_SLOTS.release()


async def _resolve_dependency(value: Any, loader: Callable[[], Any]) -> Any:
    if value is not None:
        return value
    return await _call_maybe_async(loader)


def _load_database_engine() -> Any:
    from src.infra.database import engine

    return engine


def _load_redis_factory() -> Callable[[], Any]:
    from src.infra.redis_cache import get_redis_client

    return get_redis_client


def _load_minio_factory() -> Callable[[], Any]:
    from src.infra.minio_client import get_minio_client

    return get_minio_client


def _load_vector_status_factory() -> Callable[[], Any]:
    from src.infra.vector_store import get_vector_store_status

    return get_vector_store_status


def _load_neo4j_factory() -> Callable[[], Any]:
    from src.infra.neo4j_client import get_neo4j_driver

    return get_neo4j_driver


def _disabled(trace_id: str) -> dict[str, Any]:
    return {
        "enabled": False,
        "ok": None,
        "ready": False,
        "code": "DEPENDENCY_DISABLED",
        "message": _DISABLED_MESSAGE,
        "latency_ms": 0,
        "trace_id": trace_id,
    }


def _healthy(trace_id: str, started: float) -> dict[str, Any]:
    return {
        "enabled": True,
        "ok": True,
        "ready": True,
        "code": None,
        "message": None,
        "latency_ms": _latency_ms(started),
        "trace_id": trace_id,
    }


def _failure(
    name: str,
    code: str,
    message: str,
    trace_id: str,
    started: float,
) -> dict[str, Any]:
    result = {
        "enabled": True,
        "ok": False,
        "ready": False,
        "code": code,
        "message": message,
        "latency_ms": _latency_ms(started),
        "trace_id": trace_id,
    }
    if name == "vector_store":
        result.update(_empty_vector_counts())
    return result


def _vector_result(
    raw_status: Mapping[str, Any],
    trace_id: str,
    started: float,
) -> dict[str, Any]:
    counts = {
        "collection_count": _non_negative_count(
            raw_status.get("collection_count")
        ),
        "record_count": _non_negative_count(raw_status.get("record_count")),
        "required_collections": _required_collection_counts(
            raw_status.get("required_collections")
        ),
    }
    if raw_status.get("ok") is not True:
        result = _failure(
            "vector_store",
            "VECTOR_STORE_UNAVAILABLE",
            DEPENDENCY_ERROR_MESSAGE,
            trace_id,
            started,
        )
        result.update(counts)
        return result
    if raw_status.get("ready") is not True:
        return {
            "enabled": True,
            "ok": True,
            "ready": False,
            "code": "VECTOR_STORE_NOT_READY",
            "message": _VECTOR_NOT_READY_MESSAGE,
            "latency_ms": _latency_ms(started),
            "trace_id": trace_id,
            **counts,
        }
    return {
        **_healthy(trace_id, started),
        **counts,
    }


def _empty_vector_counts() -> dict[str, Any]:
    return {
        "collection_count": 0,
        "record_count": 0,
        "required_collections": {
            name: None for name in _REQUIRED_VECTOR_COLLECTIONS
        },
    }


def _required_collection_counts(value: Any) -> dict[str, int | None]:
    source = value if isinstance(value, Mapping) else {}
    return {
        name: _optional_non_negative_count(source.get(name))
        for name in _REQUIRED_VECTOR_COLLECTIONS
    }


def _non_negative_count(value: Any) -> int:
    if type(value) is not int:
        return 0
    return max(0, value)


def _optional_non_negative_count(value: Any) -> int | None:
    if value is None:
        return None
    if type(value) is not int:
        return None
    return max(0, value)


def _latency_ms(started: float) -> float:
    return round(max(0.0, (time.perf_counter() - started) * 1000), 2)
