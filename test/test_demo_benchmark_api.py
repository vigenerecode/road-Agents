from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from httpx import ASGITransport, AsyncClient

from src import main as main_module
from src.api.routers import demo as demo_router_module
from src.evaluation.models import BenchmarkCase, BenchmarkObservation, RunMetadata
from src.evaluation.runner import evaluate_run
from src.services import demo_artifacts as demo_artifacts_module
from src.services.demo_artifacts import (
    FIXTURE_BENCHMARK_LIMITATION,
    MAX_ARTIFACT_FILE_BYTES,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
REAL_REPORT = PROJECT_ROOT / "data" / "benchmarks" / "mvp-fixture" / "report.json"
CANARY = "benchmark-private-canary-patient-query"
_BASE_SETTINGS = main_module.get_settings()


def _real_report() -> dict[str, object]:
    return json.loads(REAL_REPORT.read_text(encoding="utf-8"))


def _new_report(run_id: str) -> dict[str, object]:
    report = evaluate_run(
        [
            BenchmarkCase(
                id="trajectory-case-1",
                query="问题 1",
                role="patient",
                expected_tools=["doc_rag_search"],
                trajectory_mode="strict",
                expected_stop_reasons=["final_answer"],
            ),
            BenchmarkCase(
                id="trajectory-case-2",
                query="问题 2",
                role="patient",
                expected_tools=["graph_rag_search"],
                trajectory_mode="unordered",
            ),
        ],
        [
            BenchmarkObservation(
                case_id="trajectory-case-1",
                run_kind="fixture",
                tool_calls=["doc_rag_search"],
                steps=1,
                latency_ms=10,
                stop_reason="final_answer",
            ),
            BenchmarkObservation(
                case_id="trajectory-case-2",
                run_kind="fixture",
                tool_calls=["graph_rag_search"],
                steps=1,
                latency_ms=12,
                stop_reason="timeout",
            ),
        ],
        RunMetadata(
            run_id=run_id,
            dataset_name="trajectory_suite",
            dataset_version="v1",
            run_kind="fixture",
            git_commit="abc123",
            generated_at=datetime(2026, 7, 11, tzinfo=UTC),
            top_k=5,
        ),
    )
    return report


def _write_report(
    root: Path,
    run_id: str,
    *,
    generated_at: datetime | None = None,
    report_factory=None,
    mutate=None,
) -> Path:
    report = report_factory(run_id) if report_factory is not None else _real_report()
    report["metadata"]["run_id"] = run_id
    if generated_at is not None:
        report["metadata"]["generated_at"] = generated_at.isoformat().replace(
            "+00:00", "Z"
        )
    if mutate is not None:
        mutate(report)
    path = root / run_id / "report.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return path


def _demo_app(monkeypatch, benchmark_dir: Path, *, max_items: int = 100):
    settings = _BASE_SETTINGS.model_copy(
        update={
            "ENABLE_DEMO_API": True,
            "DEMO_BENCHMARK_DIR": str(benchmark_dir),
            "DEMO_MAX_LIST_ITEMS": max_items,
        },
    )
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)
    monkeypatch.setattr(demo_router_module, "get_settings", lambda: settings)
    return main_module.create_app()


async def test_benchmark_detail_maps_real_report_without_sensitive_case_data(
    tmp_path,
    monkeypatch,
):
    benchmark_dir = tmp_path / "benchmarks"
    _write_report(benchmark_dir, "mvp-fixture")
    test_app = _demo_app(monkeypatch, benchmark_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get("/api/v1/demo/benchmarks/mvp-fixture")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["schema_version"] == 1
    assert body["trace_id"] == response.headers["x-trace-id"]
    benchmark = body["benchmark"]
    assert benchmark["summary"]["run_kind"] == "fixture"
    assert benchmark["summary"]["dataset_cases"] == 12
    assert benchmark["retrieval"]["status"] == "not_evaluated"
    assert benchmark["retrieval"]["reason"] == "no_cases_with_relevant_doc_ids"
    assert FIXTURE_BENCHMARK_LIMITATION in benchmark["limitations"]

    failures = {item["case_id"]: item for item in benchmark["failed_cases"]}
    assert failures["graph-002"] == {
        "case_id": "graph-002",
        "tags": [],
        "metric_flags": ["tool_selection"],
        "failure_categories": ["tool_mismatch"],
    }
    assert failures["sql-deny-001"]["metric_flags"] == [
        "tool_selection",
        "permission_violation",
    ]
    assert failures["sql-deny-001"]["failure_categories"] == [
        "tool_mismatch",
        "forbidden_tool",
    ]

    serialized = response.text
    for forbidden in (
        "高血压患者日常如何控制盐摄入",
        '"query"',
        '"answer"',
        '"role"',
        "expected_tools",
        "observed_tools",
        "retrieved_doc",
        "local_path",
        str(benchmark_dir),
    ):
        assert forbidden not in serialized


async def test_benchmark_detail_reads_report_with_tool_trajectory_fields(
    tmp_path,
    monkeypatch,
):
    benchmark_dir = tmp_path / "benchmarks"
    _write_report(
        benchmark_dir,
        "trajectory-report",
        report_factory=_new_report,
    )
    test_app = _demo_app(monkeypatch, benchmark_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get("/api/v1/demo/benchmarks/trajectory-report")

    assert response.status_code == 200
    assert response.json()["benchmark"]["summary"]["run_id"] == "trajectory-report"


async def test_benchmark_detail_rejects_malformed_new_tool_trajectory(
    tmp_path,
    monkeypatch,
):
    benchmark_dir = tmp_path / "benchmarks"
    _write_report(
        benchmark_dir,
        "trajectory-malformed",
        report_factory=_new_report,
        mutate=lambda report: report["tool_trajectory"].update(
            {"stop_reason_match_rate": 1.5}
        ),
    )
    test_app = _demo_app(monkeypatch, benchmark_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get("/api/v1/demo/benchmarks/trajectory-malformed")

    assert response.status_code == 422
    assert response.json()["code"] == "DEMO_BENCHMARK_MALFORMED"


async def test_benchmark_list_sorts_generated_time_and_uses_opaque_cursor(
    tmp_path,
    monkeypatch,
):
    benchmark_dir = tmp_path / "benchmarks"
    now = datetime(2026, 7, 11, 12, tzinfo=UTC)
    _write_report(benchmark_dir, "run-old", generated_at=now - timedelta(hours=1))
    _write_report(benchmark_dir, "run-new", generated_at=now)
    test_app = _demo_app(monkeypatch, benchmark_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        first = await client.get("/api/v1/demo/benchmarks?limit=1")
        second = await client.get(
            "/api/v1/demo/benchmarks",
            params={"limit": 1, "cursor": first.json()["next_cursor"]},
        )

    assert [item["run_id"] for item in first.json()["items"]] == ["run-new"]
    assert [item["run_id"] for item in second.json()["items"]] == ["run-old"]
    assert "run-new" not in first.json()["next_cursor"]
    assert second.json()["next_cursor"] is None


async def test_benchmark_list_returns_empty_and_enforces_limit(tmp_path, monkeypatch):
    benchmark_dir = tmp_path / "benchmarks"
    benchmark_dir.mkdir()
    test_app = _demo_app(monkeypatch, benchmark_dir, max_items=2)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        empty = await client.get("/api/v1/demo/benchmarks?limit=2")
        too_large = await client.get("/api/v1/demo/benchmarks?limit=3")
        invalid_cursor = await client.get(
            "/api/v1/demo/benchmarks?limit=2&cursor=not-base64!"
        )
        invalid_limit = await client.get("/api/v1/demo/benchmarks?limit=0")

    assert empty.status_code == 200
    assert empty.json()["items"] == []
    assert empty.json()["next_cursor"] is None
    assert too_large.status_code == 400
    assert too_large.json()["code"] == "BAD_REQUEST"
    assert invalid_cursor.status_code == 400
    assert invalid_cursor.json()["code"] == "DEMO_INVALID_CURSOR"
    assert invalid_limit.status_code == 422
    assert invalid_limit.json()["code"] == "VALIDATION_ERROR"
    assert invalid_limit.headers["cache-control"] == "no-store"


async def test_benchmark_detail_has_specific_safe_errors(tmp_path, monkeypatch):
    benchmark_dir = tmp_path / "benchmarks"
    benchmark_dir.mkdir()
    (benchmark_dir / "broken" / "report.json").parent.mkdir()
    (benchmark_dir / "broken" / "report.json").write_text("{bad", encoding="utf-8")
    _write_report(
        benchmark_dir,
        "unknown-field",
        mutate=lambda report: report.update({"private_query": CANARY}),
    )
    oversized = benchmark_dir / "oversized" / "report.json"
    oversized.parent.mkdir()
    with oversized.open("wb") as file_handle:
        file_handle.truncate(MAX_ARTIFACT_FILE_BYTES + 1)
    test_app = _demo_app(monkeypatch, benchmark_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        invalid = await client.get("/api/v1/demo/benchmarks/..%5Cescape")
        missing = await client.get("/api/v1/demo/benchmarks/missing")
        broken = await client.get("/api/v1/demo/benchmarks/broken")
        unknown = await client.get("/api/v1/demo/benchmarks/unknown-field")
        too_large = await client.get("/api/v1/demo/benchmarks/oversized")

    assert (invalid.status_code, invalid.json()["code"]) == (
        400,
        "DEMO_INVALID_BENCHMARK_ID",
    )
    assert (missing.status_code, missing.json()["code"]) == (
        404,
        "DEMO_BENCHMARK_NOT_FOUND",
    )
    assert (broken.status_code, broken.json()["code"]) == (
        422,
        "DEMO_BENCHMARK_MALFORMED",
    )
    assert (unknown.status_code, unknown.json()["code"]) == (
        422,
        "DEMO_BENCHMARK_MALFORMED",
    )
    assert (too_large.status_code, too_large.json()["code"]) == (
        413,
        "DEMO_ARTIFACT_TOO_LARGE",
    )
    for response in (invalid, missing, broken, unknown, too_large):
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["trace_id"] == response.headers["x-trace-id"]
        assert str(benchmark_dir) not in response.text
        assert CANARY not in response.text


async def test_benchmark_reader_enforces_cumulative_bytes_after_open(
    tmp_path,
    monkeypatch,
):
    benchmark_dir = tmp_path / "benchmarks"
    path = _write_report(
        benchmark_dir,
        "growing-report",
        mutate=lambda report: report["cases"][0].update(
            {"query": "x" * (MAX_ARTIFACT_FILE_BYTES + 1)}
        ),
    )
    monkeypatch.setattr(
        demo_artifacts_module,
        "resolve_child_file",
        lambda _root, _run_id, _filename: path,
    )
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
    test_app = _demo_app(monkeypatch, benchmark_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/api/v1/demo/benchmarks/growing-report"
        )

    assert response.status_code == 413
    assert response.json()["code"] == "DEMO_ARTIFACT_TOO_LARGE"
    assert response.headers["cache-control"] == "no-store"
    assert str(path) not in response.text


async def test_benchmark_reader_rejects_object_identity_mismatch(
    tmp_path,
    monkeypatch,
):
    benchmark_dir = tmp_path / "benchmarks"
    _write_report(benchmark_dir, "identity-mismatch")
    original_fstat = demo_artifacts_module.os.fstat

    def mismatched_fstat(fd):
        current = original_fstat(fd)
        return SimpleNamespace(
            st_mode=current.st_mode,
            st_size=current.st_size,
            st_dev=current.st_dev,
            st_ino=current.st_ino + 1,
        )

    monkeypatch.setattr(demo_artifacts_module.os, "fstat", mismatched_fstat)
    test_app = _demo_app(monkeypatch, benchmark_dir)

    async with AsyncClient(
        transport=ASGITransport(app=test_app), base_url="http://test"
    ) as client:
        response = await client.get(
            "/api/v1/demo/benchmarks/identity-mismatch"
        )

    assert response.status_code == 503
    assert response.json()["code"] == "DEMO_ARTIFACT_UNAVAILABLE"
