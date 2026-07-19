from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.api.schemas.demo import (
    BenchmarkDetail,
    BenchmarkDetailResponse,
    BenchmarkFailureCase,
    BenchmarkListResponse,
    BenchmarkSummary,
    CapabilityItem,
    DemoDependencyStatus,
    DemoStatusResponse,
    TraceDetail,
    TraceDetailResponse,
    TraceEvent,
    TraceListResponse,
    TraceSummary,
)
from src.services.demo_artifacts import (
    MAX_ARTIFACT_FILE_BYTES,
    DemoArtifactError,
    resolve_child_file,
    validate_run_id,
)


NOW = datetime(2026, 7, 11, tzinfo=UTC)


@pytest.mark.parametrize(
    "value",
    ["mvp-fixture", "run_2026.07.11", "A-1"],
)
def test_validate_run_id_accepts_canonical_values(value: str) -> None:
    assert validate_run_id(value) == value


@pytest.mark.parametrize(
    "value",
    [
        "../escape",
        "..\\escape",
        "/absolute/path",
        r"C:\absolute\path",
        "a" * 65,
        "..",
        ".hidden",
        "contains space",
        "run..id",
        "a...b",
        "",
    ],
)
def test_validate_run_id_rejects_paths_and_noncanonical_values(value: str) -> None:
    with pytest.raises(DemoArtifactError) as exc_info:
        validate_run_id(value)

    assert exc_info.value.code == "INVALID_ARTIFACT_ID"
    if value:
        assert value not in str(exc_info.value)


def test_resolve_child_file_returns_only_a_file_below_root(tmp_path: Path) -> None:
    root = tmp_path / "benchmarks"
    report = root / "mvp-fixture" / "report.json"
    report.parent.mkdir(parents=True)
    report.write_text("{}", encoding="utf-8")

    assert resolve_child_file(root, "mvp-fixture", "report.json") == report.resolve()


@pytest.mark.parametrize("filename", ["../secret.json", "..\\secret.json", "/tmp/x"])
def test_resolve_child_file_rejects_filename_traversal(
    tmp_path: Path,
    filename: str,
) -> None:
    root = tmp_path / "benchmarks"
    root.mkdir()

    with pytest.raises(DemoArtifactError) as exc_info:
        resolve_child_file(root, "mvp-fixture", filename)

    assert exc_info.value.code == "INVALID_ARTIFACT_PATH"
    assert str(root) not in str(exc_info.value)


def test_resolve_child_file_rejects_symlink_escape(tmp_path: Path) -> None:
    if not hasattr(os, "symlink"):
        pytest.skip("symbolic links are not supported")

    root = tmp_path / "benchmarks"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "report.json").write_text("{}", encoding="utf-8")
    link = root / "mvp-fixture"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symbolic link creation is unavailable")

    with pytest.raises(DemoArtifactError) as exc_info:
        resolve_child_file(root, "mvp-fixture", "report.json")

    assert exc_info.value.code == "INVALID_ARTIFACT_PATH"
    error_text = str(exc_info.value)
    assert str(root) not in error_text
    assert str(outside) not in error_text


def test_resolve_child_file_rejects_oversized_artifact(tmp_path: Path) -> None:
    root = tmp_path / "benchmarks"
    report = root / "mvp-fixture" / "report.json"
    report.parent.mkdir(parents=True)
    with report.open("wb") as file_handle:
        file_handle.truncate(MAX_ARTIFACT_FILE_BYTES + 1)

    with pytest.raises(DemoArtifactError) as exc_info:
        resolve_child_file(root, "mvp-fixture", "report.json")

    assert exc_info.value.code == "ARTIFACT_TOO_LARGE"
    assert str(report) not in str(exc_info.value)


def _envelope() -> dict[str, object]:
    return {
        "schema_version": 1,
        "trace_id": "api-123456789abc",
        "generated_at": NOW,
    }


def test_all_demo_schemas_forbid_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        CapabilityItem(
            key="agent_traces",
            status="available",
            label="Agent Trace",
            description="脱敏执行元数据",
            patient_query="canary-patient-query",
        )

    with pytest.raises(ValidationError):
        TraceEvent(
            trace_id="20260711-120000-kn-abcdef",
            step=1,
            node="run",
            schema_version=2,
            status="ok",
            query="canary-patient-query",
        )

    with pytest.raises(ValidationError):
        BenchmarkSummary(
            run_id="mvp-fixture",
            run_kind="fixture",
            dataset_name="knowledge_mvp_v1",
            dataset_version="v1",
            artifact_generated_at=NOW,
            dataset_cases=12,
            observed_cases=12,
            case_coverage=1.0,
            complete_run=True,
            local_path="C:/private/report.json",
        )


@pytest.mark.parametrize(
    "status",
    ["available", "degraded", "unavailable", "not_exposed", "planned"],
)
def test_capability_item_accepts_every_stable_status(status: str) -> None:
    item = CapabilityItem(
        key="agent_traces",
        status=status,
        label="Agent Trace",
        description="脱敏执行元数据",
    )

    assert item.status == status


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (
            CapabilityItem,
            {
                "key": "agent_traces",
                "status": "invented",
                "label": "Agent Trace",
                "description": "脱敏执行元数据",
            },
        ),
        (
            DemoDependencyStatus,
            {"name": "postgres", "status": "healthy", "ok": True},
        ),
        (
            TraceEvent,
            {
                "trace_id": "20260711-120000-kn-abcdef",
                "step": 1,
                "node": "run",
                "schema_version": 2,
                "status": "mystery",
            },
        ),
        (
            BenchmarkSummary,
            {
                "run_id": "mvp-fixture",
                "run_kind": "production-certified",
                "dataset_name": "knowledge_mvp_v1",
                "dataset_version": "v1",
                "artifact_generated_at": NOW,
                "dataset_cases": 12,
                "observed_cases": 12,
                "case_coverage": 1.0,
                "complete_run": True,
            },
        ),
    ],
)
def test_demo_schemas_reject_values_outside_stable_enums(model, payload) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def test_benchmark_failure_case_exposes_only_stable_failure_metadata() -> None:
    failure = BenchmarkFailureCase(
        case_id="sql-deny-001",
        tags=["permission"],
        metric_flags=["tool_selection", "permission_violation"],
        failure_categories=["tool_mismatch", "forbidden_tool"],
    )

    assert failure.model_dump() == {
        "case_id": "sql-deny-001",
        "tags": ["permission"],
        "metric_flags": ["tool_selection", "permission_violation"],
        "failure_categories": ["tool_mismatch", "forbidden_tool"],
    }


@pytest.mark.parametrize(
    "payload",
    [
        {
            "case_id": "case-001",
            "tags": [],
            "metric_flags": ["tool_selection"],
            "failure_categories": ["tool_mismatch"],
            "passed": False,
        },
        {
            "case_id": "case-001",
            "tags": [],
            "metric_flags": ["invented_metric"],
            "failure_categories": ["tool_mismatch"],
        },
        {
            "case_id": "case-001",
            "tags": [],
            "metric_flags": ["tool_selection"],
            "failure_categories": ["patient_query_leaked"],
        },
    ],
)
def test_benchmark_failure_case_rejects_non_allowlisted_metadata(payload) -> None:
    with pytest.raises(ValidationError):
        BenchmarkFailureCase.model_validate(payload)


def test_response_models_serialize_only_allowlisted_metadata() -> None:
    event = TraceEvent(
        trace_id="20260711-120000-kn-abcdef",
        step=1,
        node="tool_call",
        schema_version=2,
        tool_name="doc_rag_search",
        latency_ms=25,
        status="ok",
        retry_count=0,
        evidence_count=2,
        event_code="TOOL_EVIDENCE",
        ts=1_751_020_800.0,
    )
    trace_summary = TraceSummary(
        trace_id=event.trace_id,
        started_at=NOW,
        status="ok",
        step_count=1,
        total_latency_ms=25,
        tool_call_count=1,
        fallback_count=0,
        evidence_count=2,
    )
    trace_response = TraceDetailResponse(
        **_envelope(),
        trace=TraceDetail(summary=trace_summary, events=[event]),
    )
    trace_list = TraceListResponse(
        **_envelope(),
        items=[trace_summary],
        next_cursor=None,
        limit=20,
    )

    benchmark_summary = BenchmarkSummary(
        run_id="mvp-fixture",
        run_kind="fixture",
        dataset_name="knowledge_mvp_v1",
        dataset_version="v1",
        artifact_generated_at=NOW,
        dataset_cases=12,
        observed_cases=12,
        case_coverage=1.0,
        complete_run=True,
    )
    benchmark_response = BenchmarkDetailResponse(
        **_envelope(),
        benchmark=BenchmarkDetail(
            summary=benchmark_summary,
            failed_cases=[],
            limitations=["Fixture results validate the evaluator, not system quality."],
        ),
    )
    benchmark_list = BenchmarkListResponse(
        **_envelope(),
        items=[benchmark_summary],
        next_cursor=None,
        limit=20,
    )

    status_response = DemoStatusResponse(
        **_envelope(),
        status="degraded",
        dependencies=[
            DemoDependencyStatus(
                name="vector_store",
                status="not_ready",
                ok=True,
                ready=False,
                code="VECTOR_STORE_NOT_READY",
            )
        ],
    )

    serialized = json.dumps(
        {
            "trace": trace_response.model_dump(mode="json"),
            "trace_list": trace_list.model_dump(mode="json"),
            "benchmark": benchmark_response.model_dump(mode="json"),
            "benchmark_list": benchmark_list.model_dump(mode="json"),
            "status": status_response.model_dump(mode="json"),
        },
        ensure_ascii=False,
    )

    for forbidden in (
        "canary-patient-query",
        "canary-model-answer",
        "patient_query",
        "model_answer",
        "local_path",
        "C:/private",
    ):
        assert forbidden not in serialized
