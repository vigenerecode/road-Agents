from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

from src import main as main_module
from src.api.routers import demo as demo_router_module
from src.services.demo_artifacts import MAX_ARTIFACT_FILE_BYTES
from src.services import demo_artifacts as demo_artifacts_module


TRACE_A = "20260711-120000-kn-a1b2c3"
TRACE_B = "20260711-120001-kn-d4e5f6"
CANARY = "patient-query-canary-secret"
_BASE_SETTINGS = main_module.get_settings()


def _write_trace(
    root: Path,
    trace_id: str,
    events: list[dict[str, object]],
    *,
    mtime_ns: int | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{trace_id}.jsonl"
    path.write_text(
        "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events),
        encoding="utf-8",
    )
    if mtime_ns is not None:
        os.utime(path, ns=(mtime_ns, mtime_ns))
    return path


def _event(trace_id: str, step: int, **overrides) -> dict[str, object]:
    event: dict[str, object] = {
        "schema_version": 2,
        "trace_id": trace_id,
        "step": step,
        "node": "tool_call",
        "tool_name": "doc_rag_search",
        "status": "ok",
        "latency_ms": 25,
        "retry_count": 0,
        "fallback_from": None,
        "evidence_count": 2,
        "event_code": "TOOL_EVIDENCE",
        "ts": 1_752_235_200.0 + step,
    }
    event.update(overrides)
    return event


def _demo_app(monkeypatch, trace_dir: Path, *, max_items: int = 100):
    settings = _BASE_SETTINGS.model_copy(
        update={
            "ENABLE_DEMO_API": True,
            "DEMO_TRACE_DIR": str(trace_dir),
            "DEMO_MAX_LIST_ITEMS": max_items,
        },
    )
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(demo_router_module, "get_settings", lambda: settings)
    return main_module.create_app()


async def test_trace_list_sorts_latest_first_and_paginates_with_opaque_cursor(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    _write_trace(trace_dir, TRACE_A, [_event(TRACE_A, 1)], mtime_ns=100)
    _write_trace(trace_dir, TRACE_B, [_event(TRACE_B, 1)], mtime_ns=200)
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        first = await client.get("/api/v1/demo/traces?limit=1")
        second = await client.get(
            "/api/v1/demo/traces",
            params={"limit": 1, "cursor": first.json()["next_cursor"]},
        )

    assert first.status_code == second.status_code == 200
    assert [item["trace_id"] for item in first.json()["items"]] == [TRACE_B]
    assert [item["trace_id"] for item in second.json()["items"]] == [TRACE_A]
    assert first.json()["next_cursor"]
    assert TRACE_B not in first.json()["next_cursor"]
    assert second.json()["next_cursor"] is None
    for response in (first, second):
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["trace_id"] == response.headers["x-trace-id"]


async def test_trace_list_empty_directory_and_limit_validation(tmp_path, monkeypatch):
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    test_app = _demo_app(monkeypatch, trace_dir, max_items=2)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        empty = await client.get("/api/v1/demo/traces?limit=2")
        too_large = await client.get("/api/v1/demo/traces?limit=3")
        invalid_cursor = await client.get(
            "/api/v1/demo/traces",
            params={
                "limit": 2,
                "cursor": base64.urlsafe_b64encode(b"../escape").decode(),
            },
        )

    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["next_cursor"] is None
    assert too_large.status_code == 400
    assert too_large.json()["code"] == "BAD_REQUEST"
    assert invalid_cursor.status_code == 400
    assert invalid_cursor.json()["code"] == "DEMO_INVALID_CURSOR"


async def test_trace_detail_sanitizes_legacy_events_and_aggregates_metadata(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    legacy = _event(
        TRACE_A,
        2,
        schema_version=1,
        status="timeout",
        latency_ms=50,
        retry_count=1,
        fallback_from="graph_rag_search",
        evidence_count=3,
        query=CANARY,
        answer=CANARY,
        thought=CANARY,
        arguments={"patient": CANARY},
    )
    first = _event(TRACE_A, 1, latency_ms=25, evidence_count=2)
    _write_trace(trace_dir, TRACE_A, [legacy, first])
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/demo/traces/{TRACE_A}")

    assert response.status_code == 200
    body = response.json()
    assert body["schema_version"] == 1
    assert body["trace_id"] == response.headers["x-trace-id"]
    assert [event["step"] for event in body["trace"]["events"]] == [1, 2]
    assert body["trace"]["summary"] == {
        "trace_id": TRACE_A,
        "started_at": "2025-07-11T12:00:01Z",
        "status": "timeout",
        "step_count": 2,
        "total_latency_ms": 75,
        "tool_call_count": 2,
        "fallback_count": 1,
        "evidence_count": 5,
    }
    serialized = response.text
    assert CANARY not in serialized
    for forbidden in ("query", "answer", "thought", "arguments", "observation"):
        assert forbidden not in serialized


async def test_trace_detail_rejects_invalid_missing_empty_and_malformed_records(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    (trace_dir / f"{TRACE_A}.jsonl").write_text("", encoding="utf-8")
    (trace_dir / f"{TRACE_B}.jsonl").write_text("{not-json\n", encoding="utf-8")
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        invalid = await client.get("/api/v1/demo/traces/..%5Cescape")
        missing = await client.get("/api/v1/demo/traces/api-0123456789ab")
        empty = await client.get(f"/api/v1/demo/traces/{TRACE_A}")
        malformed = await client.get(f"/api/v1/demo/traces/{TRACE_B}")

    assert invalid.status_code == 400
    assert invalid.json()["code"] == "DEMO_INVALID_TRACE_ID"
    assert missing.status_code == 404
    assert missing.json()["code"] == "DEMO_TRACE_NOT_FOUND"
    assert empty.status_code == 422
    assert empty.json()["code"] == "DEMO_TRACE_MALFORMED"
    assert malformed.status_code == 422
    assert malformed.json()["code"] == "DEMO_TRACE_MALFORMED"
    for response in (invalid, missing, empty, malformed):
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["trace_id"] == response.headers["x-trace-id"]
    assert str(trace_dir) not in malformed.text
    assert "not-json" not in malformed.text


async def test_trace_detail_rejects_unrecognizable_dict_before_sanitizing(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    (trace_dir / f"{TRACE_A}.jsonl").write_text(
        json.dumps({"query": CANARY}) + "\n",
        encoding="utf-8",
    )
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/demo/traces/{TRACE_A}")

    assert response.status_code == 422
    assert response.json()["code"] == "DEMO_TRACE_MALFORMED"
    assert CANARY not in response.text


async def test_trace_reader_rejects_file_replaced_between_lstat_and_open(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    path = _write_trace(trace_dir, TRACE_A, [_event(TRACE_A, 1)])
    replacement = trace_dir / "replacement.jsonl"
    replacement.write_text(
        json.dumps({"query": CANARY}) + "\n",
        encoding="utf-8",
    )
    original_open = demo_artifacts_module.os.open
    replaced = False

    def replace_then_open(target, flags, *args, **kwargs):
        nonlocal replaced
        if not replaced and Path(target) == path:
            replaced = True
            os.replace(replacement, path)
        return original_open(target, flags, *args, **kwargs)

    monkeypatch.setattr(demo_artifacts_module.os, "open", replace_then_open)
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/demo/traces/{TRACE_A}")

    assert response.status_code == 503
    assert response.json()["code"] == "DEMO_ARTIFACT_UNAVAILABLE"
    assert CANARY not in response.text


@pytest.mark.skipif(os.name != "nt", reason="Windows handle path verification")
async def test_trace_reader_rejects_open_handle_resolved_outside_root(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    _write_trace(trace_dir, TRACE_A, [_event(TRACE_A, 1)])
    outside = tmp_path / "outside" / f"{TRACE_A}.jsonl"
    outside.parent.mkdir()
    outside.write_text(json.dumps(_event(TRACE_A, 1)) + "\n", encoding="utf-8")
    monkeypatch.setattr(
        demo_artifacts_module,
        "_windows_final_path_from_fd",
        lambda _fd: outside,
        raising=False,
    )
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/demo/traces/{TRACE_A}")

    assert response.status_code == 503
    assert response.json()["code"] == "DEMO_ARTIFACT_UNAVAILABLE"
    assert str(outside) not in response.text


async def test_trace_reader_rejects_symbolic_link_even_inside_root(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    target = trace_dir / "target.jsonl"
    target.write_text(json.dumps(_event(TRACE_A, 1)) + "\n", encoding="utf-8")
    link = trace_dir / f"{TRACE_A}.jsonl"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symbolic link creation is unavailable")
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/demo/traces/{TRACE_A}")

    assert response.status_code == 503
    assert response.json()["code"] == "DEMO_ARTIFACT_UNAVAILABLE"


async def test_trace_reader_rejects_oversized_file_after_open(tmp_path, monkeypatch):
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    path = trace_dir / f"{TRACE_A}.jsonl"
    with path.open("wb") as file_handle:
        file_handle.truncate(MAX_ARTIFACT_FILE_BYTES + 1)
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/demo/traces/{TRACE_A}")

    assert response.status_code == 413
    assert response.json()["code"] == "DEMO_ARTIFACT_TOO_LARGE"
    assert str(path) not in response.text


async def test_trace_reader_enforces_cumulative_bytes_after_open(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    path = trace_dir / f"{TRACE_A}.jsonl"
    payload = json.dumps(
        _event(TRACE_A, 1, query="x" * (1024 * 1024)),
        ensure_ascii=False,
    )
    path.write_text((payload + "\n") * 6, encoding="utf-8")
    original_fstat = demo_artifacts_module.os.fstat

    def small_fstat(fd):
        current = original_fstat(fd)
        return SimpleNamespace(
            st_mode=current.st_mode,
            st_size=0,
            st_dev=current.st_dev,
            st_ino=current.st_ino,
        )

    monkeypatch.setattr(
        demo_artifacts_module.os,
        "fstat",
        small_fstat,
    )
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(f"/api/v1/demo/traces/{TRACE_A}")

    assert response.status_code == 413
    assert response.json()["code"] == "DEMO_ARTIFACT_TOO_LARGE"
    assert str(path) not in response.text
    assert CANARY not in response.text


async def test_trace_list_reports_unavailable_artifact_root(tmp_path, monkeypatch):
    trace_root = tmp_path / "not-a-directory"
    trace_root.write_text("private-path-canary", encoding="utf-8")
    test_app = _demo_app(monkeypatch, trace_root)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get("/api/v1/demo/traces")

    assert response.status_code == 503
    assert response.json()["code"] == "DEMO_ARTIFACT_UNAVAILABLE"
    assert str(trace_root) not in response.text
    assert "private-path-canary" not in response.text


async def test_trace_list_ignores_noncanonical_and_malformed_files(
    tmp_path,
    monkeypatch,
):
    trace_dir = tmp_path / "traces"
    _write_trace(trace_dir, TRACE_A, [_event(TRACE_A, 1)])
    (trace_dir / f"patient-{CANARY}.jsonl").write_text(
        json.dumps({"query": CANARY}), encoding="utf-8"
    )
    (trace_dir / f"{TRACE_B}.jsonl").write_text("{broken", encoding="utf-8")
    (trace_dir / "unrelated.txt").write_text(CANARY, encoding="utf-8")
    test_app = _demo_app(monkeypatch, trace_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get("/api/v1/demo/traces")

    assert response.status_code == 200
    assert [item["trace_id"] for item in response.json()["items"]] == [TRACE_A]
    assert CANARY not in response.text
