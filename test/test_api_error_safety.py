import json

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from loguru import logger

from src import main as main_module
from src.api.routers import chat as chat_module
from src.core.config import Settings
from src.core.error_response import ApiError
from src.core.exceptions import BizException, register_exception_handlers
from src.infra.database import get_db
from src.main import app
from src.middlewares.logging import LoggingMiddleware


PHI_CANARY = "患者张三身份证110101199001011234::P05_CANARY"
DSN_CANARY = "postgresql://medical:P05_DB_SECRET@db/medical"
PATH_CANARY = r"C:\secret\patient.json"


async def _override_db():
    yield None


class ExplodingRedis:
    async def exists(self, _key):
        raise RuntimeError(f"{PHI_CANARY} {PATH_CANARY}")


def _build_error_test_app() -> FastAPI:
    test_app = FastAPI(debug=False)
    test_app.add_middleware(LoggingMiddleware)
    register_exception_handlers(test_app)

    @test_app.get("/api-unknown")
    async def api_unknown():
        raise ApiError(
            status_code=500,
            code=f"UNTRUSTED_{PHI_CANARY}",
            message=f"{PHI_CANARY} {DSN_CANARY} {PATH_CANARY}",
        )

    @test_app.get("/api-known")
    async def api_known():
        raise ApiError(
            status_code=500,
            code="CHAT_INTERNAL_ERROR",
            message=f"{PHI_CANARY} {DSN_CANARY} {PATH_CANARY}",
        )

    @test_app.get("/biz-unknown")
    async def biz_unknown():
        raise BizException(
            code=49999,
            message=f"{PHI_CANARY} {DSN_CANARY} {PATH_CANARY}",
        )

    @test_app.get("/unhandled")
    async def unhandled():
        raise RuntimeError(f"{PHI_CANARY} {DSN_CANARY} {PATH_CANARY}")

    return test_app


async def test_api_error_unknown_code_and_message_are_canonicalized():
    test_app = _build_error_test_app()
    messages: list[str] = []
    sink_id = logger.add(
        lambda message: messages.append(str(message)),
        format="{message}",
    )
    try:
        async with AsyncClient(
            transport=ASGITransport(app=test_app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            response = await client.get("/api-unknown")
    finally:
        logger.remove(sink_id)

    assert response.status_code == 500
    assert response.json() == {
        "code": "INTERNAL_ERROR",
        "message": "服务器内部错误",
        "trace_id": response.headers["x-trace-id"],
    }
    blob = response.text + "".join(messages)
    assert PHI_CANARY not in blob
    assert DSN_CANARY not in blob
    assert PATH_CANARY not in blob


async def test_api_error_known_code_uses_catalog_message():
    test_app = _build_error_test_app()
    async with AsyncClient(
        transport=ASGITransport(app=test_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/api-known")

    assert response.status_code == 500
    assert response.json() == {
        "code": "CHAT_INTERNAL_ERROR",
        "message": "服务器内部错误",
        "trace_id": response.headers["x-trace-id"],
    }
    assert PHI_CANARY not in response.text
    assert DSN_CANARY not in response.text
    assert PATH_CANARY not in response.text


async def test_biz_exception_unknown_code_and_message_are_canonicalized():
    test_app = _build_error_test_app()
    async with AsyncClient(
        transport=ASGITransport(app=test_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/biz-unknown")

    assert response.status_code == 200
    assert response.json() == {
        "code": "REQUEST_ERROR",
        "message": "请求失败",
        "trace_id": response.headers["x-trace-id"],
    }
    assert PHI_CANARY not in response.text
    assert DSN_CANARY not in response.text
    assert PATH_CANARY not in response.text


async def test_unhandled_exception_real_asgi_path_uses_safe_catalog_error():
    test_app = _build_error_test_app()
    async with AsyncClient(
        transport=ASGITransport(app=test_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/unhandled")

    assert response.status_code == 500
    assert response.json() == {
        "code": "INTERNAL_ERROR",
        "message": "服务器内部错误",
        "trace_id": response.headers["x-trace-id"],
    }
    assert PHI_CANARY not in response.text
    assert DSN_CANARY not in response.text
    assert PATH_CANARY not in response.text
    assert "Traceback" not in response.text


async def test_chat_internal_error_returns_safe_envelope(monkeypatch):
    monkeypatch.setattr(
        chat_module,
        "get_checkpointer_redis",
        lambda: ExplodingRedis(),
    )
    app.dependency_overrides[get_db] = _override_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/v1/chat",
                json={
                    "user_id": "user-canary",
                    "session_id": "session-canary",
                    "message": PHI_CANARY,
                },
            )
    finally:
        app.dependency_overrides.clear()

    body = response.json()
    assert response.status_code == 500
    assert set(body) == {"code", "message", "trace_id"}
    assert body["code"] == "CHAT_INTERNAL_ERROR"
    assert body["message"] == "服务器内部错误"
    assert body["trace_id"]
    assert response.headers["x-trace-id"] == body["trace_id"]
    assert PHI_CANARY not in response.text
    assert PATH_CANARY not in response.text
    assert "Traceback" not in response.text
    assert 'File "' not in response.text


async def test_chat_stream_error_event_is_safe_and_terminal(monkeypatch):
    monkeypatch.setattr(
        chat_module,
        "get_checkpointer_redis",
        lambda: ExplodingRedis(),
    )
    app.dependency_overrides[get_db] = _override_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/api/v1/chat/stream",
                json={
                    "user_id": "user-canary",
                    "session_id": "session-canary",
                    "message": PHI_CANARY,
                },
            )
    finally:
        app.dependency_overrides.clear()

    events = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert response.status_code == 200
    assert events == [{
        "type": "error",
        "code": "CHAT_STREAM_ERROR",
        "message": "服务器内部错误",
        "trace_id": response.headers["x-trace-id"],
    }]
    assert PHI_CANARY not in response.text
    assert PATH_CANARY not in response.text
    assert "Traceback" not in response.text


async def test_chat_validation_error_does_not_echo_request_body():
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/chat",
            json={"user_id": "u", "message": PHI_CANARY},
        )

    body = response.json()
    assert response.status_code == 422
    assert set(body) == {"code", "message", "trace_id"}
    assert body["code"] == "VALIDATION_ERROR"
    assert body["message"] == "请求参数错误"
    assert response.headers["x-trace-id"] == body["trace_id"]
    assert PHI_CANARY not in response.text


async def test_health_deps_redacts_dependency_exception(monkeypatch):
    settings = Settings(_env_file=None, APP_RUNTIME_MODE="standard")

    class FailingConnection:
        async def __aenter__(self):
            raise RuntimeError(DSN_CANARY)

        async def __aexit__(self, *_args):
            return None

    class FakeEngine:
        def connect(self):
            return FailingConnection()

    class FakeRedis:
        async def ping(self):
            return True

    class FakeMinio:
        def bucket_exists(self, _bucket):
            return True

    class FakeNeo4j:
        async def verify_connectivity(self):
            return None

    async def fake_get_redis_client():
        return FakeRedis()

    monkeypatch.setattr(main_module, "engine", FakeEngine())
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "get_redis_client", fake_get_redis_client)
    monkeypatch.setattr(main_module, "get_minio_client", lambda: FakeMinio())
    monkeypatch.setattr(main_module, "get_neo4j_driver", lambda: FakeNeo4j())
    monkeypatch.setattr(
        main_module,
        "get_vector_store_status",
        lambda: {
            "ok": True,
            "ready": True,
            "collection_count": 1,
            "record_count": 3,
            "required_collections": {"knowledge_docs": 3},
        },
    )

    body = await main_module.health_deps()

    assert body["status"] == "degraded"
    assert body["trace_id"]
    postgres = body["dependencies"]["postgres"]
    assert postgres["enabled"] is True
    assert postgres["ok"] is False
    assert postgres["ready"] is False
    assert postgres["code"] == "POSTGRES_UNAVAILABLE"
    assert postgres["message"] == "依赖服务不可用"
    assert postgres["latency_ms"] >= 0
    assert postgres["trace_id"] == body["trace_id"]
    blob = json.dumps(body, ensure_ascii=False)
    assert DSN_CANARY not in blob
    assert "Traceback" not in blob
    assert 'File "' not in blob


async def test_health_deps_asgi_trace_header_matches_body_and_failures(
    monkeypatch,
):
    settings = Settings(_env_file=None, APP_RUNTIME_MODE="standard")

    class FailingConnection:
        async def __aenter__(self):
            raise RuntimeError(f"{DSN_CANARY} {PATH_CANARY}")

        async def __aexit__(self, *_args):
            return None

    class FakeEngine:
        def connect(self):
            return FailingConnection()

    class FakeRedis:
        async def ping(self):
            return True

    class FakeMinio:
        def bucket_exists(self, _bucket):
            return True

    class FakeNeo4j:
        async def verify_connectivity(self):
            return None

    async def fake_get_redis_client():
        return FakeRedis()

    monkeypatch.setattr(main_module, "engine", FakeEngine())
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(main_module, "get_redis_client", fake_get_redis_client)
    monkeypatch.setattr(main_module, "get_minio_client", lambda: FakeMinio())
    monkeypatch.setattr(main_module, "get_neo4j_driver", lambda: FakeNeo4j())
    monkeypatch.setattr(
        main_module,
        "get_vector_store_status",
        lambda: {
            "ok": True,
            "ready": False,
            "collection_count": 0,
            "record_count": 0,
            "required_collections": {"knowledge_docs": None},
        },
    )

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.get("/health/deps")

    body = response.json()
    trace_id = response.headers["x-trace-id"]
    assert response.status_code == 200
    assert body["trace_id"] == trace_id
    assert body["dependencies"]["postgres"]["trace_id"] == trace_id
    assert body["dependencies"]["vector_store"]["trace_id"] == trace_id
    assert body["dependencies"]["postgres"]["code"] == "POSTGRES_UNAVAILABLE"
    assert body["dependencies"]["vector_store"]["code"] == (
        "VECTOR_STORE_NOT_READY"
    )
    assert DSN_CANARY not in response.text
    assert PATH_CANARY not in response.text
    assert "Traceback" not in response.text
    assert 'File "' not in response.text
