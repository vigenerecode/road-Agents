from httpx import ASGITransport, AsyncClient

from src import main as main_module
from src.main import app


async def test_root_exposes_api_discovery():
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        response = await client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "name": app.title,
        "status": "ok",
        "docs": "/docs",
        "health": "/health",
        "chat": "/api/v1/chat",
    }


async def test_health_deps_reports_vector_readiness_and_counts(monkeypatch):
    class FakeConnection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def execute(self, _statement):
            return None

    class FakeEngine:
        def connect(self):
            return FakeConnection()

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
        raising=False,
    )

    body = await main_module.health_deps()

    vector = body["dependencies"]["vector_store"]
    assert body["status"] == "degraded"
    assert body["mode"] == "minimal"
    assert body["dependencies"]["postgres"] == {
        "enabled": False,
        "ok": None,
        "ready": False,
        "code": "DEPENDENCY_DISABLED",
        "message": "依赖未启用",
        "latency_ms": 0,
        "trace_id": body["trace_id"],
    }
    assert vector["enabled"] is True
    assert vector["ok"] is True
    assert vector["ready"] is False
    assert vector["collection_count"] == 0
    assert vector["record_count"] == 0
    assert vector["required_collections"] == {"knowledge_docs": None}
    assert vector["code"] == "VECTOR_STORE_NOT_READY"
    assert vector["message"] == "证据库尚未就绪"
    assert vector["latency_ms"] >= 0
    assert vector["trace_id"] == body["trace_id"]
