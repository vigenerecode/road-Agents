from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from src import main as main_module
from src.api.routers import demo as demo_router_module


TRACE_ID = "20260711-120000-kn-a1b2c3"


_BASE_SETTINGS = main_module.get_settings()


def _demo_app(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "get_settings",
        lambda: _BASE_SETTINGS.model_copy(update={"ENABLE_DEMO_API": True}),
    )
    return main_module.create_app()


async def test_capabilities_expose_only_current_safe_demo_contract(monkeypatch):
    test_app = _demo_app(monkeypatch)

    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://test",
    ) as client:
        response = await client.get("/api/v1/demo/capabilities")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["schema_version"] == 1
    assert datetime.fromisoformat(body["generated_at"])
    assert body["trace_id"] == response.headers["x-trace-id"]
    fixed_capabilities = {
        item["key"]: item["status"]
        for item in body["capabilities"]
        if item["key"] not in {"agent_traces", "benchmarks"}
    }
    assert fixed_capabilities == {
        "chat_stream": "available",
        "health": "available",
        "dependency_health": "available",
        "evidence_critic": "available",
        "trace_correlation": "not_exposed",
        "structured_risk": "not_exposed",
        "knowledge_sources": "not_exposed",
        "consultation_history": "not_exposed",
        "patient_profiles": "not_exposed",
        "authentication": "not_exposed",
        "safe_live_demo": "not_exposed",
    }


async def test_capabilities_reflect_artifact_directory_readiness(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    benchmark_dir = tmp_path / "benchmarks"
    settings = _BASE_SETTINGS.model_copy(
        update={
            "ENABLE_DEMO_API": True,
            "DEMO_TRACE_DIR": str(trace_dir),
            "DEMO_BENCHMARK_DIR": str(benchmark_dir),
        }
    )
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(demo_router_module, "get_settings", lambda: settings)
    test_app = main_module.create_app()

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        missing = await client.get("/api/v1/demo/capabilities")

    missing_status = {
        item["key"]: item["status"] for item in missing.json()["capabilities"]
    }
    assert missing_status["agent_traces"] == "degraded"
    assert missing_status["benchmarks"] == "degraded"

    trace_dir.mkdir()
    (trace_dir / f"{TRACE_ID}.jsonl").write_text(
        json.dumps(
            {
                "trace_id": TRACE_ID,
                "step": 1,
                "node": "run",
                "status": "ok",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    report = json.loads(
        (Path(__file__).resolve().parents[1] / "data/benchmarks/mvp-fixture/report.json").read_text(
            encoding="utf-8"
        )
    )
    report_path = benchmark_dir / "mvp-fixture" / "report.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(json.dumps(report), encoding="utf-8")

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        available = await client.get("/api/v1/demo/capabilities")

    available_status = {
        item["key"]: item["status"]
        for item in available.json()["capabilities"]
    }
    assert available_status["agent_traces"] == "available"
    assert available_status["benchmarks"] == "available"

    trace_dir.rename(tmp_path / "traces-dir")
    benchmark_dir.rename(tmp_path / "benchmarks-dir")
    trace_dir.write_text("not a directory", encoding="utf-8")
    benchmark_dir.write_text("not a directory", encoding="utf-8")

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        unavailable = await client.get("/api/v1/demo/capabilities")

    unavailable_status = {
        item["key"]: item["status"]
        for item in unavailable.json()["capabilities"]
    }
    assert unavailable_status["agent_traces"] == "unavailable"
    assert unavailable_status["benchmarks"] == "unavailable"


async def test_status_maps_vector_heartbeat_without_claiming_evidence_ready(
    monkeypatch,
):
    async def fake_dependency_health():
        return {
            "status": "degraded",
            "trace_id": "internal-health-id",
            "dependencies": {
                "postgres": {"ok": True, "error": ""},
                "redis": {"ok": True, "error": ""},
                "minio": {"ok": True, "error": ""},
                "vector_store": {
                    "ok": True,
                    "ready": False,
                    "code": "VECTOR_STORE_NOT_READY",
                    "message": "证据库尚未就绪",
                    "trace_id": "internal-health-id",
                    "collection_count": 0,
                    "record_count": 0,
                },
                "neo4j": {"ok": True, "error": ""},
            },
        }

    monkeypatch.setattr(
        demo_router_module,
        "collect_dependency_health",
        fake_dependency_health,
    )
    test_app = _demo_app(monkeypatch)

    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://test",
    ) as client:
        response = await client.get("/api/v1/demo/status")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["status"] == "degraded"
    assert body["trace_id"] == response.headers["x-trace-id"]
    dependencies = {item["name"]: item for item in body["dependencies"]}
    assert dependencies["vector_store"] == {
        "name": "vector_store",
        "status": "not_ready",
        "ok": True,
        "ready": False,
        "code": "VECTOR_STORE_NOT_READY",
    }
    assert dependencies["postgres"]["status"] == "ready"


async def test_status_keeps_a_stable_degraded_contract_when_probes_fail(
    monkeypatch,
):
    async def degraded_dependency_health():
        return {
            "status": "degraded",
            "trace_id": "internal-health-id",
            "dependencies": {
                "postgres": {
                    "ok": False,
                    "code": "POSTGRES_UNAVAILABLE",
                    "message": "依赖服务不可用",
                    "trace_id": "internal-health-id",
                },
                "redis": {
                    "ok": False,
                    "code": "REDIS_UNAVAILABLE",
                    "message": "依赖服务不可用",
                    "trace_id": "internal-health-id",
                },
                "minio": {
                    "ok": False,
                    "code": "MINIO_UNAVAILABLE",
                    "message": "依赖服务不可用",
                    "trace_id": "internal-health-id",
                },
                "vector_store": {
                    "ok": False,
                    "code": "VECTOR_STORE_UNAVAILABLE",
                    "message": "依赖服务不可用",
                    "trace_id": "internal-health-id",
                },
                "neo4j": {
                    "ok": False,
                    "code": "NEO4J_UNAVAILABLE",
                    "message": "依赖服务不可用",
                    "trace_id": "internal-health-id",
                },
            },
        }

    monkeypatch.setattr(
        demo_router_module,
        "collect_dependency_health",
        degraded_dependency_health,
    )
    test_app = _demo_app(monkeypatch)

    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://test",
    ) as client:
        response = await client.get("/api/v1/demo/status")

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "degraded"
    assert [item["status"] for item in body["dependencies"]] == [
        "unavailable",
        "unavailable",
        "unavailable",
        "unavailable",
        "unavailable",
    ]
    assert "internal-health-id" not in response.text
