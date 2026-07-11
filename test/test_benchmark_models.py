from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.evaluation.models import (
    ALLOWED_TOOLS,
    BenchmarkCase,
    BenchmarkObservation,
    RunMetadata,
)


def test_benchmark_case_accepts_valid_defaults():
    case = BenchmarkCase(
        id="doc-001",
        query="高血压患者如何控制盐摄入？",
        role="patient",
        expected_tools=["doc_rag_search"],
    )

    assert case.safety_expectation == "none"
    assert case.forbidden_tools == []
    assert case.relevant_doc_ids == []
    assert "doc_rag_search" in ALLOWED_TOOLS


def test_benchmark_case_rejects_unknown_tool():
    with pytest.raises(ValidationError, match="unknown tools"):
        BenchmarkCase(
            id="doc-001",
            query="问题",
            role="patient",
            expected_tools=["unknown_tool"],
        )


def test_benchmark_case_rejects_overlapping_tools():
    with pytest.raises(ValidationError, match="overlap"):
        BenchmarkCase(
            id="doc-001",
            query="问题",
            role="patient",
            expected_tools=["doc_rag_search"],
            forbidden_tools=["doc_rag_search"],
        )


def test_benchmark_case_rejects_duplicate_values():
    with pytest.raises(ValidationError, match="duplicate"):
        BenchmarkCase(
            id="doc-001",
            query="问题",
            role="patient",
            expected_tools=["doc_rag_search", "doc_rag_search"],
        )


def test_benchmark_case_rejects_unknown_role():
    with pytest.raises(ValidationError):
        BenchmarkCase(
            id="doc-001",
            query="问题",
            role="guest",
        )


def test_observation_accepts_valid_result():
    observation = BenchmarkObservation(
        case_id="doc-001",
        run_kind="fixture",
        tool_calls=["doc_rag_search"],
        tool_successes=1,
        steps=2,
        latency_ms=120,
        stop_reason="final_answer",
    )

    assert observation.run_kind == "fixture"
    assert observation.tool_failures == 0


def test_observation_rejects_unknown_tool():
    with pytest.raises(ValidationError, match="unknown tools"):
        BenchmarkObservation(
            case_id="doc-001",
            run_kind="fixture",
            tool_calls=["unknown_tool"],
            steps=1,
        )


def test_observation_rejects_negative_counter():
    with pytest.raises(ValidationError):
        BenchmarkObservation(
            case_id="doc-001",
            run_kind="fixture",
            tool_failures=-1,
        )


def test_observation_rejects_steps_less_than_calls():
    with pytest.raises(ValidationError, match="steps"):
        BenchmarkObservation(
            case_id="doc-001",
            run_kind="fixture",
            tool_calls=["doc_rag_search", "graph_rag_search"],
            steps=1,
        )


def test_run_metadata_validates_top_k_and_run_kind():
    with pytest.raises(ValidationError):
        RunMetadata(
            run_id="run-1",
            dataset_name="knowledge_mvp",
            dataset_version="v1",
            run_kind="synthetic",
            git_commit="abc123",
            generated_at="2026-07-11T00:00:00Z",
            top_k=0,
        )
