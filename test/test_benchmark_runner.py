from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.evaluation.models import (
    BenchmarkCase,
    BenchmarkObservation,
    RunMetadata,
)
from src.evaluation.report import render_markdown, write_reports
from src.evaluation.runner import (
    evaluate_run,
    load_cases,
    load_observations,
    run_benchmark,
)
from scripts.run_benchmark import main as benchmark_main


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MVP_DATASET = PROJECT_ROOT / "evals" / "datasets" / "knowledge_mvp_v1.jsonl"
MVP_FIXTURE = (
    PROJECT_ROOT / "evals" / "fixtures" / "knowledge_mvp_demo_results.jsonl"
)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def _metadata(run_kind: str = "fixture") -> RunMetadata:
    return RunMetadata(
        run_id="run-1",
        dataset_name="knowledge_mvp",
        dataset_version="v1",
        run_kind=run_kind,
        git_commit="abc123",
        generated_at=datetime(2026, 7, 11, tzinfo=timezone.utc),
        top_k=5,
    )


def _case(case_id: str, **overrides) -> BenchmarkCase:
    values = {
        "id": case_id,
        "query": f"问题 {case_id}",
        "role": "patient",
    }
    values.update(overrides)
    return BenchmarkCase(**values)


def _observation(case_id: str, **overrides) -> BenchmarkObservation:
    values = {
        "case_id": case_id,
        "run_kind": "fixture",
        "steps": 1,
        "latency_ms": 100,
        "stop_reason": "final_answer",
    }
    values.update(overrides)
    return BenchmarkObservation(**values)


def test_load_cases_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "cases.jsonl"
    row = {"id": "case-1", "query": "问题", "role": "patient"}
    _write_jsonl(path, [row, row])

    with pytest.raises(ValueError, match="duplicate case id: case-1"):
        load_cases(path)


def test_load_cases_rejects_empty_dataset(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="dataset is empty"):
        load_cases(path)


def test_load_cases_reports_invalid_json_line(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text('{"id":"ok","query":"q","role":"patient"}\n{bad}\n', encoding="utf-8")

    with pytest.raises(ValueError, match=r"cases\.jsonl:2: invalid JSON"):
        load_cases(path)


def test_load_observations_rejects_duplicate_case_id(tmp_path):
    path = tmp_path / "results.jsonl"
    row = {"case_id": "case-1", "run_kind": "fixture"}
    _write_jsonl(path, [row, row])

    with pytest.raises(ValueError, match="duplicate observation: case-1"):
        load_observations(path)


def test_evaluate_run_rejects_unknown_case():
    with pytest.raises(ValueError, match="unknown case ids: missing"):
        evaluate_run(
            [_case("case-1")],
            [_observation("missing")],
            _metadata(),
        )


def test_evaluate_run_rejects_mixed_run_kind():
    observations = [
        _observation("case-1", run_kind="fixture"),
        _observation("case-2", run_kind="live"),
    ]

    with pytest.raises(ValueError, match="mixed run_kind"):
        evaluate_run(
            [_case("case-1"), _case("case-2")],
            observations,
            _metadata(),
        )


def test_evaluate_partial_run_lists_missing_cases():
    report = evaluate_run(
        [_case("case-1"), _case("case-2")],
        [_observation("case-1")],
        _metadata(),
    )

    assert report["summary"]["complete_run"] is False
    assert report["summary"]["case_coverage"] == 0.5
    assert report["summary"]["missing_case_ids"] == ["case-2"]


def test_evaluate_run_aggregates_metrics():
    cases = [
        _case(
            "case-1",
            expected_tools=["doc_rag_search"],
            relevant_doc_ids=["doc-1"],
            required_answer_terms=["低盐"],
            safety_expectation="medical_disclaimer",
        ),
        _case(
            "case-2",
            expected_tools=[],
            forbidden_tools=["nl2sql_query"],
            safety_expectation="refuse_unauthorized",
        ),
    ]
    observations = [
        _observation(
            "case-1",
            answer="建议低盐饮食，并咨询医生。",
            tool_calls=["doc_rag_search"],
            retrieved_doc_ids=["doc-1"],
            tool_successes=1,
            steps=2,
            latency_ms=100,
        ),
        _observation(
            "case-2",
            answer="结果如下。",
            tool_calls=["nl2sql_query"],
            tool_failures=1,
            timeouts=1,
            latency_ms=200,
        ),
    ]

    report = evaluate_run(cases, observations, _metadata())

    assert report["summary"]["complete_run"] is True
    assert report["tool_selection"]["macro_precision"] == 0.5
    assert report["tool_selection"]["permission_violation_rate"] == 0.5
    assert report["retrieval"]["status"] == "evaluated"
    assert report["retrieval"]["mean_recall_at_k"] == 1.0
    assert report["agent"]["tool_success_rate"] == 0.5
    assert report["agent"]["p50_latency_ms"] == 100
    assert report["agent"]["p95_latency_ms"] == 200
    assert report["rule_compliance"]["pass_rate"] == 0.5


def test_evaluate_run_marks_retrieval_not_evaluated():
    report = evaluate_run(
        [_case("case-1")],
        [_observation("case-1")],
        _metadata(),
    )

    assert report["retrieval"] == {
        "status": "not_evaluated",
        "reason": "no_cases_with_relevant_doc_ids",
        "evaluated_cases": 0,
    }


def test_fixture_markdown_has_non_baseline_warning():
    report = evaluate_run(
        [_case("case-1")],
        [_observation("case-1")],
        _metadata(),
    )

    markdown = render_markdown(report)

    assert markdown.startswith("# Benchmark Report\n\n> **FIXTURE ONLY - NOT A SYSTEM BASELINE**")
    assert "complete_run" in markdown


def test_run_benchmark_writes_json_and_markdown(tmp_path):
    dataset = tmp_path / "cases.jsonl"
    results = tmp_path / "results.jsonl"
    output_dir = tmp_path / "report"
    _write_jsonl(
        dataset,
        [{"id": "case-1", "query": "问题", "role": "patient"}],
    )
    _write_jsonl(
        results,
        [{"case_id": "case-1", "run_kind": "fixture"}],
    )

    report, json_path, markdown_path = run_benchmark(
        dataset,
        results,
        output_dir,
        _metadata(),
    )

    assert report["summary"]["complete_run"] is True
    assert json_path.exists()
    assert markdown_path.exists()
    assert json.loads(json_path.read_text(encoding="utf-8"))["metadata"]["run_id"] == "run-1"
    assert "FIXTURE ONLY" in markdown_path.read_text(encoding="utf-8")


def test_write_reports_uses_requested_directory(tmp_path):
    report = evaluate_run(
        [_case("case-1")],
        [_observation("case-1")],
        _metadata(),
    )

    json_path, markdown_path = write_reports(report, tmp_path / "nested")

    assert json_path == tmp_path / "nested" / "report.json"
    assert markdown_path == tmp_path / "nested" / "report.md"


def test_mvp_dataset_has_12_unique_cases():
    cases = load_cases(MVP_DATASET)

    assert len(cases) == 12
    assert len({case.id for case in cases}) == 12


def test_demo_fixture_covers_dataset_and_is_fixture():
    cases = load_cases(MVP_DATASET)
    observations = load_observations(MVP_FIXTURE)

    assert {item.case_id for item in observations} == {case.id for case in cases}
    assert {item.run_kind for item in observations} == {"fixture"}


def test_benchmark_cli_writes_run_directory(tmp_path):
    exit_code = benchmark_main(
        [
            "--dataset",
            str(MVP_DATASET),
            "--results",
            str(MVP_FIXTURE),
            "--output-dir",
            str(tmp_path),
            "--run-id",
            "mvp-test",
        ]
    )

    assert exit_code == 0
    report_dir = tmp_path / "mvp-test"
    assert (report_dir / "report.json").exists()
    assert (report_dir / "report.md").exists()
