from __future__ import annotations

from datetime import datetime

from httpx import ASGITransport, AsyncClient

from src import main as main_module


_BASE_SETTINGS = main_module.get_settings()


def _settings_with_demo(enabled: bool):
    return _BASE_SETTINGS.model_copy(
        update={"ENABLE_DEMO_API": enabled},
    )


def test_demo_routes_are_absent_from_openapi_by_default(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "get_settings",
        lambda: _settings_with_demo(False),
    )

    test_app = main_module.create_app()

    assert all(
        not path.startswith("/api/v1/demo/")
        for path in test_app.openapi()["paths"]
    )


async def test_demo_routes_are_registered_only_when_enabled(monkeypatch):
    monkeypatch.setattr(
        main_module,
        "get_settings",
        lambda: _settings_with_demo(True),
    )

    test_app = main_module.create_app()
    paths = test_app.openapi()["paths"]

    assert set(path for path in paths if path.startswith("/api/v1/demo/")) == {
        "/api/v1/demo/capabilities",
        "/api/v1/demo/status",
        "/api/v1/demo/traces",
        "/api/v1/demo/traces/{trace_id}",
        "/api/v1/demo/benchmarks",
        "/api/v1/demo/benchmarks/{run_id}",
    }
    for path in (
        "/api/v1/demo/capabilities",
        "/api/v1/demo/status",
        "/api/v1/demo/traces",
        "/api/v1/demo/traces/{trace_id}",
        "/api/v1/demo/benchmarks",
        "/api/v1/demo/benchmarks/{run_id}",
    ):
        assert set(paths[path]) == {"get"}

    async with AsyncClient(
        transport=ASGITransport(app=test_app),
        base_url="http://test",
    ) as client:
        capabilities = await client.get("/api/v1/demo/capabilities")
        status = await client.get("/api/v1/demo/status")

    assert capabilities.status_code == 200
    assert status.status_code == 200
    assert capabilities.headers["cache-control"] == "no-store"
    assert status.headers["cache-control"] == "no-store"
    assert capabilities.headers["x-trace-id"]
    assert status.headers["x-trace-id"]

    for response in (capabilities, status):
        body = response.json()
        assert body["schema_version"] == 1
        assert datetime.fromisoformat(body["generated_at"])
        assert body["trace_id"] == response.headers["x-trace-id"]
