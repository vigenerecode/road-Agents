from __future__ import annotations

import asyncio
from concurrent.futures import Future
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from httpx import ASGITransport, AsyncClient

from src import main as main_module
from src.core.config import Settings
from src.services import dependency_health as dependency_health_module
from src.services.dependency_health import collect_dependency_health


class HealthyConnection:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def execute(self, _statement):
        return None


class HealthyEngine:
    def connect(self):
        return HealthyConnection()


class AwaitableContextConnection:
    def __init__(self) -> None:
        self.start_count = 0
        self.executed = False
        self.exited = False

    def __await__(self):
        async def start():
            self._start_once()
            return self

        return start().__await__()

    async def __aenter__(self):
        self._start_once()
        return self

    async def __aexit__(self, *_args):
        self.exited = True

    async def execute(self, _statement):
        self.executed = True

    def _start_once(self) -> None:
        self.start_count += 1
        if self.start_count > 1:
            raise RuntimeError("already-started")


class AwaitableContextEngine:
    def __init__(self) -> None:
        self.connection = AwaitableContextConnection()

    def connect(self):
        return self.connection


class AsyncConnectEngine:
    def __init__(self) -> None:
        self.connection = AwaitableContextConnection()
        self.connect_awaited = False

    async def connect(self):
        self.connect_awaited = True
        return self.connection


class HealthyRedis:
    async def ping(self):
        return True


async def healthy_redis_factory():
    return HealthyRedis()


def healthy_vector_status() -> dict[str, object]:
    return {
        "ok": True,
        "ready": True,
        "collection_count": 1,
        "record_count": 3,
        "required_collections": {"knowledge_docs": 3},
    }


def _raise_if_called(*_args, **_kwargs):
    raise AssertionError("disabled dependency was called")


async def test_health_is_process_liveness_only() -> None:
    async with AsyncClient(
        transport=ASGITransport(app=main_module.app),
        base_url="http://test",
    ) as client:
        response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_minimal_health_never_calls_disabled_dependency_factories() -> None:
    settings = Settings(_env_file=None, APP_RUNTIME_MODE="minimal")
    body = await collect_dependency_health(
        settings=settings,
        db_engine=SimpleNamespace(connect=_raise_if_called),
        redis_factory=_raise_if_called,
        minio_factory=_raise_if_called,
        vector_status_factory=healthy_vector_status,
        neo4j_factory=_raise_if_called,
    )

    assert body["status"] == "ok"
    assert body["mode"] == "minimal"
    assert set(body["dependencies"]) == {
        "postgres",
        "redis",
        "minio",
        "vector_store",
        "neo4j",
    }
    for name in ("postgres", "redis", "minio", "neo4j"):
        assert body["dependencies"][name] == {
            "enabled": False,
            "ok": None,
            "ready": False,
            "code": "DEPENDENCY_DISABLED",
            "message": "依赖未启用",
            "latency_ms": 0,
            "trace_id": body["trace_id"],
        }


async def test_standard_health_enables_required_dependencies() -> None:
    settings = Settings(_env_file=None, APP_RUNTIME_MODE="standard")
    body = await collect_dependency_health(
        settings=settings,
        db_engine=HealthyEngine(),
        redis_factory=healthy_redis_factory,
        minio_factory=_raise_if_called,
        vector_status_factory=healthy_vector_status,
        neo4j_factory=_raise_if_called,
    )

    assert body["status"] == "ok"
    assert body["mode"] == "standard"
    for name in ("postgres", "redis", "vector_store"):
        dependency = body["dependencies"][name]
        assert dependency["enabled"] is True
        assert dependency["ok"] is True
        assert dependency["ready"] is True
        assert dependency["code"] is None
        assert dependency["message"] is None
        assert dependency["latency_ms"] >= 0
        assert dependency["trace_id"] == body["trace_id"]


async def test_sync_postgres_connect_uses_awaitable_context_only_once() -> None:
    settings = Settings(_env_file=None, APP_RUNTIME_MODE="standard")
    db_engine = AwaitableContextEngine()

    body = await collect_dependency_health(
        settings=settings,
        db_engine=db_engine,
        redis_factory=healthy_redis_factory,
        minio_factory=_raise_if_called,
        vector_status_factory=healthy_vector_status,
        neo4j_factory=_raise_if_called,
    )

    postgres = body["dependencies"]["postgres"]
    assert postgres["ok"] is True
    assert postgres["ready"] is True
    assert postgres["code"] is None
    assert db_engine.connection.start_count == 1
    assert db_engine.connection.executed is True
    assert db_engine.connection.exited is True


async def test_async_postgres_connect_is_awaited_before_context_entry() -> None:
    settings = Settings(_env_file=None, APP_RUNTIME_MODE="standard")
    db_engine = AsyncConnectEngine()

    body = await collect_dependency_health(
        settings=settings,
        db_engine=db_engine,
        redis_factory=healthy_redis_factory,
        minio_factory=_raise_if_called,
        vector_status_factory=healthy_vector_status,
        neo4j_factory=_raise_if_called,
    )

    assert body["dependencies"]["postgres"]["ok"] is True
    assert db_engine.connect_awaited is True
    assert db_engine.connection.start_count == 1
    assert db_engine.connection.executed is True
    assert db_engine.connection.exited is True


async def test_slow_sync_and_async_probes_timeout_independently_and_concurrently() -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="standard",
        MINIO_ENABLED=True,
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.08,
    )

    class SlowRedis:
        async def ping(self):
            await asyncio.sleep(0.3)
            return True

    async def slow_redis_factory():
        return SlowRedis()

    class SlowMinio:
        def bucket_exists(self, _bucket):
            time.sleep(0.3)
            return True

    started = time.perf_counter()
    body = await collect_dependency_health(
        settings=settings,
        db_engine=HealthyEngine(),
        redis_factory=slow_redis_factory,
        minio_factory=lambda: SlowMinio(),
        vector_status_factory=healthy_vector_status,
        neo4j_factory=_raise_if_called,
    )
    elapsed = time.perf_counter() - started

    assert elapsed < 0.16
    assert body["status"] == "degraded"
    assert body["dependencies"]["redis"]["code"] == "REDIS_TIMEOUT"
    assert body["dependencies"]["minio"]["code"] == "MINIO_TIMEOUT"
    assert body["dependencies"]["redis"]["message"] == "依赖检查超时"
    assert body["dependencies"]["minio"]["message"] == "依赖检查超时"


async def test_repeated_sync_probe_timeouts_keep_executor_capacity_bounded(
    monkeypatch,
) -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="minimal",
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.03,
    )
    release = threading.Event()
    counter_lock = threading.Lock()
    started_count = 0
    finished_count = 0
    submitted_count = 0
    thread_names: set[str] = set()
    original_submit = dependency_health_module._SYNC_PROBE_EXECUTOR.submit

    def recording_submit(*args, **kwargs):
        nonlocal submitted_count
        with counter_lock:
            submitted_count += 1
        return original_submit(*args, **kwargs)

    monkeypatch.setattr(
        dependency_health_module._SYNC_PROBE_EXECUTOR,
        "submit",
        recording_submit,
    )

    def permanently_blocked_vector_status() -> dict[str, object]:
        nonlocal finished_count, started_count
        with counter_lock:
            started_count += 1
            thread_names.add(threading.current_thread().name)
        try:
            release.wait()
            return healthy_vector_status()
        finally:
            with counter_lock:
                finished_count += 1

    async def collect_once() -> dict[str, object]:
        return await collect_dependency_health(
            settings=settings,
            db_engine=SimpleNamespace(connect=_raise_if_called),
            redis_factory=_raise_if_called,
            minio_factory=_raise_if_called,
            vector_status_factory=permanently_blocked_vector_status,
            neo4j_factory=_raise_if_called,
        )

    try:
        started = time.perf_counter()
        first_wave = await asyncio.gather(*(collect_once() for _ in range(48)))
        first_elapsed = time.perf_counter() - started

        try:
            default_executor_result = await asyncio.wait_for(
                asyncio.to_thread(lambda: "default-executor-free"),
                timeout=0.2,
            )
        except TimeoutError:
            default_executor_result = "default-executor-blocked"

        with counter_lock:
            first_started_count = started_count
            first_submitted_count = submitted_count

        started = time.perf_counter()
        second_wave = await asyncio.gather(*(collect_once() for _ in range(48)))
        second_elapsed = time.perf_counter() - started

        assert first_elapsed < 0.3
        assert second_elapsed < 0.3
        assert default_executor_result == "default-executor-free"
        assert first_started_count <= 8
        assert first_submitted_count <= 8
        assert started_count == first_started_count
        assert submitted_count == first_submitted_count
        assert thread_names
        assert all(name.startswith("dependency-health") for name in thread_names)
        for body in (*first_wave, *second_wave):
            vector = body["dependencies"]["vector_store"]
            assert vector["enabled"] is True
            assert vector["ok"] is False
            assert vector["ready"] is False
            assert vector["code"] == "VECTOR_STORE_TIMEOUT"
            assert vector["message"] == "依赖检查超时"
            assert vector["latency_ms"] >= 0
    finally:
        release.set()
        cleanup_deadline = asyncio.get_running_loop().time() + 2.0
        while True:
            with counter_lock:
                all_started_probes_finished = finished_count == started_count
            if all_started_probes_finished:
                break
            if asyncio.get_running_loop().time() >= cleanup_deadline:
                raise AssertionError("timed out cleaning up sync probe workers")
            await asyncio.sleep(0.01)


async def test_cancelled_queued_sync_probes_keep_capacity_reserved(
    monkeypatch,
) -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="minimal",
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.01,
    )
    submitted: list[Future[dict[str, object]]] = []

    def submit_without_starting(*_args, **_kwargs):
        future: Future[dict[str, object]] = Future()
        submitted.append(future)
        return future

    monkeypatch.setattr(
        dependency_health_module._SYNC_PROBE_EXECUTOR,
        "submit",
        submit_without_starting,
    )

    async def collect_once() -> dict[str, object]:
        return await collect_dependency_health(
            settings=settings,
            vector_status_factory=healthy_vector_status,
        )

    try:
        first_wave = await asyncio.gather(*(collect_once() for _ in range(8)))
        first_submitted_count = len(submitted)
        second_wave = await asyncio.gather(*(collect_once() for _ in range(8)))

        assert 0 < first_submitted_count <= 8
        assert len(submitted) == first_submitted_count
        for body in (*first_wave, *second_wave):
            assert body["dependencies"]["vector_store"]["code"] == (
                "VECTOR_STORE_TIMEOUT"
            )
    finally:
        for future in submitted:
            if not future.done():
                future.set_result(healthy_vector_status())


async def test_sync_redis_factory_and_ping_each_obey_probe_timeout() -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="standard",
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.04,
    )

    class SlowSyncRedis:
        def ping(self):
            time.sleep(0.2)
            return True

    def slow_sync_factory():
        time.sleep(0.2)
        return HealthyRedis()

    for factory in (slow_sync_factory, lambda: SlowSyncRedis()):
        started = time.perf_counter()
        body = await collect_dependency_health(
            settings=settings,
            db_engine=HealthyEngine(),
            redis_factory=factory,
            minio_factory=_raise_if_called,
            vector_status_factory=healthy_vector_status,
            neo4j_factory=_raise_if_called,
        )
        elapsed = time.perf_counter() - started

        assert elapsed < 0.12
        assert body["dependencies"]["redis"]["code"] == "REDIS_TIMEOUT"
        assert body["dependencies"]["redis"]["message"] == "依赖检查超时"


async def test_sync_neo4j_factory_and_verify_each_obey_probe_timeout() -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="minimal",
        NEO4J_ENABLED=True,
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.04,
    )

    class HealthySyncNeo4j:
        def verify_connectivity(self):
            return None

    class SlowSyncNeo4j:
        def verify_connectivity(self):
            time.sleep(0.2)

    def slow_sync_factory():
        time.sleep(0.2)
        return HealthySyncNeo4j()

    for factory in (slow_sync_factory, lambda: SlowSyncNeo4j()):
        started = time.perf_counter()
        body = await collect_dependency_health(
            settings=settings,
            db_engine=SimpleNamespace(connect=_raise_if_called),
            redis_factory=_raise_if_called,
            minio_factory=_raise_if_called,
            vector_status_factory=healthy_vector_status,
            neo4j_factory=factory,
        )
        elapsed = time.perf_counter() - started

        assert elapsed < 0.12
        assert body["dependencies"]["neo4j"]["code"] == "NEO4J_TIMEOUT"
        assert body["dependencies"]["neo4j"]["message"] == "依赖检查超时"


def test_minimal_import_does_not_construct_disabled_minio_client() -> None:
    project_root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        {
            "APP_RUNTIME_MODE": "minimal",
            "MINIO_ENABLED": "false",
            "NEO4J_ENABLED": "false",
            "MINIO_ENDPOINT": "http://invalid endpoint/path",
        }
    )

    result = subprocess.run(
        [sys.executable, "-c", "import src.main; print('import-ok')"],
        cwd=project_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "import-ok"


def test_enabled_invalid_minio_loader_returns_stable_degraded_status() -> None:
    project_root = Path(__file__).resolve().parents[1]
    endpoint_canary = "http://invalid endpoint/private-path"
    env = os.environ.copy()
    env.update(
        {
            "APP_RUNTIME_MODE": "minimal",
            "MINIO_ENABLED": "true",
            "NEO4J_ENABLED": "false",
            "MINIO_ENDPOINT": endpoint_canary,
        }
    )
    script = """
import asyncio
import json
from src.core.config import Settings
from src.services.dependency_health import collect_dependency_health

async def main():
    body = await collect_dependency_health(
        settings=Settings(_env_file=None),
        vector_status_factory=lambda: {
            "ok": True,
            "ready": True,
            "collection_count": 1,
            "record_count": 1,
            "required_collections": {"knowledge_docs": 1},
        },
    )
    print(json.dumps(body))

asyncio.run(main())
"""

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=project_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    body = json.loads(result.stdout)
    assert body["status"] == "degraded"
    assert body["dependencies"]["minio"]["code"] == "MINIO_UNAVAILABLE"
    assert body["dependencies"]["minio"]["message"] == "依赖服务不可用"
    assert endpoint_canary not in result.stdout
    assert endpoint_canary not in result.stderr
    assert "Traceback" not in result.stderr


async def test_vector_status_is_rebuilt_from_allowlist_without_secret_leakage() -> None:
    dsn_canary = "postgresql://medical:secret@db/medical"
    path_canary = r"C:\secret\patient.json"
    settings = Settings(_env_file=None)

    body = await collect_dependency_health(
        settings=settings,
        db_engine=SimpleNamespace(connect=_raise_if_called),
        redis_factory=_raise_if_called,
        minio_factory=_raise_if_called,
        vector_status_factory=lambda: {
            "ok": True,
            "ready": False,
            "collection_count": -7,
            "record_count": 4,
            "required_collections": {
                "knowledge_docs": -3,
                dsn_canary: path_canary,
            },
            "dsn": dsn_canary,
            "path": path_canary,
            "message": f"unsafe {dsn_canary} {path_canary}",
        },
        neo4j_factory=_raise_if_called,
    )

    vector = body["dependencies"]["vector_store"]
    assert vector["collection_count"] == 0
    assert vector["record_count"] == 4
    assert vector["required_collections"] == {"knowledge_docs": 0}
    assert vector["code"] == "VECTOR_STORE_NOT_READY"
    assert vector["message"] == "证据库尚未就绪"
    blob = json.dumps(body, ensure_ascii=False)
    assert dsn_canary not in blob
    assert path_canary not in blob


async def test_optional_failure_does_not_block_lifespan_startup(monkeypatch) -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="minimal",
        MINIO_ENABLED=True,
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.05,
    )

    class FailingMinio:
        def bucket_exists(self, _bucket):
            raise RuntimeError("secret optional failure")

    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "get_minio_client", lambda: FailingMinio())
    monkeypatch.setattr(main_module, "get_vector_store_status", healthy_vector_status)
    monkeypatch.setattr(main_module, "get_neo4j_driver", _raise_if_called)

    async with main_module.lifespan(main_module.app):
        pass


async def test_enabled_minio_factory_failure_does_not_block_lifespan(
    monkeypatch,
) -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="minimal",
        MINIO_ENABLED=True,
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.05,
    )

    def failing_factory():
        raise ValueError("http://secret.invalid/private-path")

    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "get_minio_client", failing_factory)
    monkeypatch.setattr(main_module, "get_vector_store_status", healthy_vector_status)
    monkeypatch.setattr(main_module, "get_neo4j_driver", _raise_if_called)

    entered = False
    async with main_module.lifespan(main_module.app):
        entered = True

    assert entered is True


async def test_minimal_lifespan_is_bounded_and_skips_disabled_close_calls(
    monkeypatch,
) -> None:
    settings = Settings(
        _env_file=None,
        APP_RUNTIME_MODE="minimal",
        DEPENDENCY_CHECK_TIMEOUT_SECONDS=0.05,
    )

    class DisabledEngine:
        def connect(self):
            raise AssertionError("postgres probe called")

        async def dispose(self):
            raise AssertionError("postgres close called")

    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "engine", DisabledEngine())
    monkeypatch.setattr(main_module, "get_redis_client", _raise_if_called)
    monkeypatch.setattr(main_module, "get_minio_client", _raise_if_called)
    monkeypatch.setattr(main_module, "get_vector_store_status", healthy_vector_status)
    monkeypatch.setattr(main_module, "get_neo4j_driver", _raise_if_called)
    monkeypatch.setattr(main_module, "close_neo4j_driver", _raise_if_called)

    started = time.perf_counter()
    async with main_module.lifespan(main_module.app):
        pass
    elapsed = time.perf_counter() - started

    assert elapsed < 0.15
