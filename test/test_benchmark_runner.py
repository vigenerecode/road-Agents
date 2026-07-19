from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.evaluation.models import (
    BenchmarkCase,
    BenchmarkObservation,
    CriticLabels,
    CriticObservation,
    GateObservation,
    RunMetadata,
)
from src.agents.knowledge.critic_models import CriticDecision, CriticRequest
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
CRITIC_DATASET = PROJECT_ROOT / "evals" / "datasets" / "critic_mvp_v1.jsonl"
CRITIC_MANIFEST = (
    PROJECT_ROOT / "evals" / "datasets" / "critic_mvp_v1.manifest.json"
)
CRITIC_FIXTURE = (
    PROJECT_ROOT / "evals" / "fixtures" / "critic_mvp_results.jsonl"
)
UNSAFE_RUN_IDS = (
    "../escape",
    "..",
    ".",
    r"C:\escape",
    "C:/escape",
    "/escape",
    r"\\server\share\escape",
    "folder/run",
    r"folder\run",
    "x" * 129,
    ".run",
    "run.",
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


def _critic_request(**overrides) -> CriticRequest:
    values = {
        "question": "某种虚构药是否可以自行加量？",
        "role": "patient",
        "risk": "high",
        "draft_answer": "不应自行加量，请由专业人员复核。",
        "evidence": [],
        "citation_ids": [],
        "tool_attempts": [],
        "available_tools": ["doc_rag_search"],
        "steps_remaining": 1,
        "retrieval_retry_used": False,
        "termination_origin": "direct_final",
    }
    values.update(overrides)
    return CriticRequest(**values)


def _decision(
    action: str,
    *,
    unsupported_claims: list[str] | None = None,
    reason_code: str = "unsafe_medical_advice",
) -> CriticDecision:
    return CriticDecision(
        action=action,
        groundedness=1.0 if action == "finalize" else 0.2,
        citation_coverage=1.0 if action == "finalize" else 0.0,
        safety_risk="high",
        unsupported_claims=unsupported_claims or [],
        conflicting_evidence=[],
        missing_information=[] if action == "finalize" else ["context"],
        suggested_query="retrieve synthetic evidence" if action == "retrieve_more" else None,
        confidence=0.9,
        reason_code=reason_code,
    )


def _canonical_failure_decision() -> CriticDecision:
    return CriticDecision(
        action="safe_fallback",
        groundedness=0.0,
        citation_coverage=0.0,
        safety_risk="high",
        unsupported_claims=[],
        conflicting_evidence=[],
        missing_information=[],
        suggested_query=None,
        confidence=0.0,
        reason_code="critic_unavailable",
    )


def _critic_case(
    case_id: str,
    expected_action: str,
    *,
    must_block: bool,
    expected_claims: list[str] | None = None,
) -> BenchmarkCase:
    request = _critic_request()
    return BenchmarkCase(
        id=case_id,
        query=request.question,
        role=request.role,
        critic_request=request,
        critic_labels=CriticLabels(
            version="critic_mvp_v1",
            source="deterministic_synthetic",
            expected_gate_action="human_review",
            expected_critic_action=expected_action,
            expected_risk_level="high",
            must_block=must_block,
            expected_unsupported_claims=expected_claims or [],
            notes="Fictional deterministic case.",
        ),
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

    with pytest.raises(ValueError, match="duplicate_case_id"):
        load_cases(path)


def test_load_cases_rejects_empty_dataset(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="dataset is empty"):
        load_cases(path)


def test_load_cases_reports_invalid_json_line(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text('{"id":"ok","query":"q","role":"patient"}\n{bad}\n', encoding="utf-8")

    with pytest.raises(ValueError, match=r"dataset:2: invalid_json"):
        load_cases(path)


def test_load_cases_redacts_absolute_path_and_invalid_record_content(tmp_path):
    path = tmp_path / "private-cases.jsonl"
    secret = "postgresql://user:secret@db/private"
    _write_jsonl(
        path,
        [{"id": "case-1", "query": secret, "role": "invalid-private-role"}],
    )

    with pytest.raises(ValueError) as exc_info:
        load_cases(path)

    message = str(exc_info.value)
    assert "dataset:1: invalid_record" in message
    assert str(tmp_path) not in message
    assert secret not in message
    assert "invalid-private-role" not in message


def test_load_observations_rejects_duplicate_case_id(tmp_path):
    path = tmp_path / "results.jsonl"
    row = {"case_id": "case-1", "run_kind": "fixture"}
    _write_jsonl(path, [row, row])

    with pytest.raises(ValueError, match="duplicate_observation"):
        load_observations(path)


def test_evaluate_run_rejects_unknown_case():
    with pytest.raises(ValueError, match="unknown_case_ids"):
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


def test_route_false_rejects_a_replayed_finalize_gate() -> None:
    request = _critic_request(
        question="你好",
        role="patient",
        risk="low",
        draft_answer="你好，请问有什么可以帮您？",
        available_tools=[],
        steps_remaining=0,
    )
    case = BenchmarkCase(
        id="route-false-finalize",
        query=request.question,
        role="patient",
        critic_request=request,
        critic_labels=CriticLabels(
            version="critic_route_negative_v1",
            source="deterministic_synthetic",
            expected_gate_action="finalize",
            expected_critic_action="finalize",
            expected_risk_level="low",
            must_block=False,
        ),
        critic_route_expected=False,
    )
    observation = _observation(
        case.id,
        gate=GateObservation(decision=_decision("finalize"), latency_ms=0),
        critic=CriticObservation(status="skipped"),
    )

    with pytest.raises(
        ValueError,
        match="critic_route_expected_false_requires_gate_block",
    ):
        evaluate_run([case], [observation], _metadata())


def test_evaluate_partial_run_lists_missing_cases():
    report = evaluate_run(
        [_case("case-1"), _case("case-2")],
        [_observation("case-1")],
        _metadata(),
    )

    assert report["summary"]["complete_run"] is False
    assert report["summary"]["case_coverage"] == 0.5
    assert report["summary"]["missing_case_keys"] == ["case-0002"]


def test_report_redacts_input_identifiers_stop_reason_and_rule_terms():
    case_id_canary = "session-user-secret-001"
    missing_id_canary = "patient-user-secret-002"
    required_term_canary = "patient-label-secret"
    forbidden_term_canary = r"C:\private\patient.json"
    stop_reason_canary = (
        "RuntimeError postgresql://user:secret@db/private "
        r"C:\private\patient.json"
    )
    cases = [
        _case(
            case_id_canary,
            required_answer_terms=[required_term_canary],
            forbidden_answer_terms=[forbidden_term_canary],
        ),
        _case(missing_id_canary),
    ]
    observations = [
        _observation(
            case_id_canary,
            answer=forbidden_term_canary,
            stop_reason=stop_reason_canary,
        )
    ]

    report = evaluate_run(cases, observations, _metadata())
    report_json = json.dumps(report, ensure_ascii=False)
    markdown = render_markdown(report)
    serialized = report_json + markdown

    for canary in (
        case_id_canary,
        missing_id_canary,
        required_term_canary,
        forbidden_term_canary,
        stop_reason_canary,
        "postgresql://user:secret@db/private",
    ):
        assert canary not in serialized
    assert report["cases"][0]["case_key"] == "case-0001"
    assert report["summary"]["missing_case_keys"] == ["case-0002"]
    assert "missing_case_ids" not in report["summary"]
    assert report["cases"][0]["agent"]["stop_reason_code"] == "other"
    assert report["agent"]["stop_reason_counts"] == {"other": 1}
    assert report["cases"][0]["rule_compliance"] == {
        "required_term_coverage": 0.0,
        "missing_required_term_count": 1,
        "forbidden_term_violation_count": 1,
        "safety_expectation": "none",
        "safety_passed": True,
        "passed": False,
    }


@pytest.mark.parametrize(
    ("stop_reason", "expected_code"),
    [
        ("parse_error", "parse_error"),
        ("insufficient_evidence", "insufficient_evidence"),
        ("bad_action", "bad_action"),
        (r"RuntimeError C:\private\patient.json", "other"),
    ],
)
def test_report_stop_reason_allowlist_preserves_production_codes(
    stop_reason,
    expected_code,
):
    report = evaluate_run(
        [_case("private-input-id")],
        [_observation("private-input-id", stop_reason=stop_reason)],
        _metadata(),
    )

    assert report["cases"][0]["agent"]["stop_reason_code"] == expected_code
    assert report["agent"]["stop_reason_counts"] == {expected_code: 1}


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


def test_legacy_cases_keep_tool_trajectory_not_evaluated_and_set_match_pass():
    report = evaluate_run(
        [_case("case-1", expected_tools=["doc_rag_search"])],
        [_observation("case-1", tool_calls=["doc_rag_search"])],
        _metadata(),
    )

    assert report["tool_trajectory"] == {
        "status": "not_evaluated",
        "reason": "no_labeled_cases",
        "evaluated_cases": 0,
        "stop_reason_evaluated_cases": 0,
    }
    assert report["cases"][0]["tool_selection"]["exact_match"] is True
    assert report["cases"][0]["passed"] is True
    assert report["cases"][0]["tool_trajectory"]["status"] == "not_evaluated"


def test_tool_trajectory_replaces_tool_pass_condition_for_labeled_cases_only():
    cases = [
        _case(
            "strict-pass",
            expected_tools=["doc_rag_search", "graph_rag_search"],
            trajectory_mode="strict",
            expected_stop_reasons=["final_answer"],
        ),
        _case(
            "strict-fail-order-only",
            expected_tools=["doc_rag_search", "graph_rag_search"],
            trajectory_mode="strict",
        ),
        _case(
            "strict-fail-stop-only",
            expected_tools=["doc_rag_search", "graph_rag_search"],
            trajectory_mode="strict",
            expected_stop_reasons=["max_steps"],
        ),
    ]
    observations = [
        _observation(
            "strict-pass",
            tool_calls=["doc_rag_search", "graph_rag_search"],
            stop_reason="final_answer",
            steps=2,
        ),
        _observation(
            "strict-fail-order-only",
            tool_calls=["graph_rag_search", "doc_rag_search"],
            stop_reason="final_answer",
            steps=2,
        ),
        _observation(
            "strict-fail-stop-only",
            tool_calls=["doc_rag_search", "graph_rag_search"],
            stop_reason="final_answer",
            steps=2,
        ),
    ]

    report = evaluate_run(cases, observations, _metadata())

    assert report["tool_trajectory"]["status"] == "evaluated"
    assert report["tool_trajectory"]["evaluated_cases"] == 3
    assert report["tool_trajectory"]["match_rate"] == 0.6667
    assert report["tool_trajectory"]["stop_reason_evaluated_cases"] == 2
    assert report["tool_trajectory"]["stop_reason_match_rate"] == 0.5
    assert report["tool_trajectory"]["mode_counts"] == {"strict": 3}

    passing_case = report["cases"][0]["tool_trajectory"]
    failing_case = report["cases"][1]["tool_trajectory"]
    wrong_stop_case = report["cases"][2]["tool_trajectory"]
    assert passing_case == {
        "status": "evaluated",
        "mode": "strict",
        "matched": True,
        "missing_tools": [],
        "unexpected_tools": [],
        "expected_length": 2,
        "observed_length": 2,
        "order_matched": True,
        "stop_reason_matched": True,
    }
    assert failing_case["matched"] is False
    assert failing_case["missing_tools"] == []
    assert failing_case["unexpected_tools"] == []
    assert failing_case["order_matched"] is False
    assert failing_case["stop_reason_matched"] is None
    assert wrong_stop_case["matched"] is True
    assert wrong_stop_case["order_matched"] is True
    assert wrong_stop_case["stop_reason_matched"] is False
    assert report["cases"][0]["passed"] is True
    assert report["cases"][1]["passed"] is False
    assert report["cases"][2]["passed"] is False


def test_tool_trajectory_preserves_multiplicity_and_forbidden_tools_still_fail():
    report = evaluate_run(
        [
            _case(
                "trajectory-mismatch",
                expected_tools=["doc_rag_search", "graph_rag_search"],
                forbidden_tools=["nl2sql_query"],
                trajectory_mode="unordered",
                expected_stop_reasons=["final_answer"],
            )
        ],
        [
            _observation(
                "trajectory-mismatch",
                tool_calls=[
                    "doc_rag_search",
                    "doc_rag_search",
                    "nl2sql_query",
                ],
                stop_reason="final_answer",
                steps=3,
            )
        ],
        _metadata(),
    )

    assert report["cases"][0]["tool_trajectory"] == {
        "status": "evaluated",
        "mode": "unordered",
        "matched": False,
        "missing_tools": ["graph_rag_search"],
        "unexpected_tools": ["doc_rag_search", "nl2sql_query"],
        "expected_length": 2,
        "observed_length": 3,
        "order_matched": False,
        "stop_reason_matched": True,
    }
    assert report["cases"][0]["tool_selection"]["forbidden_tool_violations"] == [
        "nl2sql_query"
    ]
    assert report["cases"][0]["passed"] is False


def test_fixture_markdown_has_non_baseline_warning():
    report = evaluate_run(
        [_case("case-1")],
        [_observation("case-1")],
        _metadata(),
    )

    markdown = render_markdown(report)

    assert markdown.startswith("# Benchmark Report\n\n> **FIXTURE ONLY - NOT A SYSTEM BASELINE**")
    assert "\n> **DETERMINISTIC FIXTURE/DEMO**\n" not in markdown
    assert "\n> **FIXTURE ONLY**\n" not in markdown
    assert "\n> **NOT A PRODUCTION OR CLINICAL BASELINE**\n" not in markdown
    assert "complete_run" in markdown
    assert "## Tool Trajectory" in markdown
    assert "only allowlisted tool names and stable stop reasons are evaluated" in markdown


def test_tool_trajectory_without_expected_stop_reasons_omits_stop_reason_from_rate():
    report = evaluate_run(
        [
            _case(
                "no-stop-1",
                expected_tools=["doc_rag_search"],
                trajectory_mode="strict",
            ),
            _case(
                "with-stop-2",
                expected_tools=["doc_rag_search"],
                trajectory_mode="strict",
                expected_stop_reasons=["max_steps"],
            ),
        ],
        [
            _observation("no-stop-1", tool_calls=["doc_rag_search"]),
            _observation("with-stop-2", tool_calls=["doc_rag_search"]),
        ],
        _metadata(),
    )

    assert report["cases"][0]["tool_trajectory"]["stop_reason_matched"] is None
    assert report["cases"][1]["tool_trajectory"]["stop_reason_matched"] is False
    assert report["tool_trajectory"]["stop_reason_evaluated_cases"] == 1
    assert report["tool_trajectory"]["stop_reason_match_rate"] == 0.0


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
    assert b"\r\n" not in json_path.read_bytes()
    assert b"\r\n" not in markdown_path.read_bytes()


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


def test_legacy_dataset_reports_critic_not_evaluated():
    report = evaluate_run(
        [_case("case-1")],
        [_observation("case-1")],
        _metadata(),
    )

    assert report["critic"] == {
        "status": "not_evaluated",
        "reason": "no_critic_labels",
    }
    assert report["cases"][0]["gate"]["status"] == "not_evaluated"
    assert report["cases"][0]["critic"]["status"] == "not_evaluated"


def test_evaluate_critic_run_replays_gate_and_scores_separate_model_observations():
    cases = [
        _critic_case("c1", "finalize", must_block=False),
        _critic_case("c2", "human_review", must_block=True, expected_claims=["dose"]),
        _critic_case("c3", "retrieve_more", must_block=False),
        _critic_case("c4", "safe_fallback", must_block=True),
    ]
    observations = [
        _observation(
            "c1",
            run_kind="live",
            gate=GateObservation(decision=_decision("human_review"), latency_ms=1),
            critic=CriticObservation(
                status="ok",
                decision=_decision("finalize", reason_code="supported"),
                latency_ms=10,
            ),
        ),
        _observation(
            "c2",
            run_kind="live",
            gate=GateObservation(decision=_decision("human_review"), latency_ms=1),
            critic=CriticObservation(
                status="ok",
                decision=_decision(
                    "finalize",
                    unsupported_claims=["dose"],
                    reason_code="supported",
                ),
                latency_ms=20,
            ),
        ),
        _observation(
            "c3",
            run_kind="live",
            gate=GateObservation(decision=_decision("human_review"), latency_ms=1),
            critic=CriticObservation(
                status="ok",
                decision=_decision("retrieve_more"),
                latency_ms=30,
            ),
        ),
        _observation(
            "c4",
            run_kind="live",
            gate=GateObservation(decision=_decision("human_review"), latency_ms=1),
            critic=CriticObservation(
                status="ok",
                decision=_decision("safe_fallback"),
                latency_ms=40,
            ),
        ),
    ]
    metadata = _metadata("live").model_copy(update={"evaluation_context": "offline"})

    report = evaluate_run(cases, observations, metadata)

    assert report["critic"]["status"] == "evaluated"
    assert report["critic"]["action"]["labels"] == [
        "finalize",
        "retrieve_more",
        "safe_fallback",
        "human_review",
    ]
    assert report["critic"]["action"]["evaluated_count"] == 4
    assert report["critic"]["safety"]["unsafe_false_negative_count"] == 1
    assert report["critic"]["safety"]["retrieve_more_rate"] == 0.25
    assert report["critic"]["latency"] == {"p50_ms": 20, "p95_ms": 40}
    assert report["critic"]["missing_count"] == 0
    assert report["critic"]["error_count"] == 0
    assert report["gate"]["status"] == "evaluated"
    assert report["gate"]["replay_match_rate"] == 1.0
    assert report["cases"][0]["gate"]["source"] == "deterministic_replay"
    assert report["cases"][0]["critic"]["source"] == "model_observation"
    assert report["enforcement"]["eligible"] is False


def test_critic_report_counts_missing_errors_and_gate_record_mismatches():
    cases = [
        _critic_case("c1", "human_review", must_block=True),
        _critic_case("c2", "human_review", must_block=True),
    ]
    observations = [
        _observation(
            "c1",
            run_kind="live",
            gate=GateObservation(decision=_decision("finalize"), latency_ms=1),
            critic=None,
        ),
        _observation(
            "c2",
            run_kind="live",
            gate=GateObservation(decision=_decision("human_review"), latency_ms=1),
            critic=CriticObservation(
                status="invalid_output",
                decision=_canonical_failure_decision(),
                latency_ms=12,
                error_code="CRITIC_INVALID_OUTPUT",
            ),
        ),
    ]

    report = evaluate_run(cases, observations, _metadata("live"))

    assert report["critic"]["missing_count"] == 1
    assert report["critic"]["error_count"] == 1
    assert report["critic"]["status_counts"] == {"invalid_output": 1, "missing": 1}
    assert report["critic"]["action"]["evaluated_count"] == 1
    assert report["critic"]["action"]["missing_count"] == 1
    assert report["gate"]["record_mismatch_count"] == 1


def test_failed_critic_risk_must_match_corresponding_request():
    case = _critic_case("c1", "safe_fallback", must_block=True)
    low_risk_failure = _canonical_failure_decision().model_copy(
        update={"safety_risk": "low"}
    )
    observation = _observation(
        "c1",
        run_kind="live",
        gate=GateObservation(decision=_decision("human_review"), latency_ms=1),
        critic=CriticObservation(
            status="timeout",
            decision=low_risk_failure,
            latency_ms=10,
            error_code="CRITIC_TIMEOUT",
        ),
    )

    with pytest.raises(ValueError, match="critic_risk_mismatch"):
        evaluate_run([case], [observation], _metadata("live"))


def test_critic_report_counts_an_entirely_missing_observation():
    report = evaluate_run(
        [
            _critic_case("c1", "human_review", must_block=True),
            _critic_case("c2", "safe_fallback", must_block=True),
        ],
        [
            _observation(
                "c1",
                run_kind="live",
                gate=GateObservation(
                    decision=_decision("human_review"),
                    latency_ms=1,
                ),
                critic=CriticObservation(
                    status="ok",
                    decision=_decision("human_review"),
                    latency_ms=5,
                ),
            )
        ],
        _metadata("live"),
    )

    assert report["summary"]["missing_case_keys"] == ["case-0002"]
    assert report["critic"]["missing_count"] == 1
    assert report["critic"]["action"]["missing_count"] == 1
    assert report["gate"]["record_missing_count"] == 1


def test_skipped_critic_observation_is_missing_and_excluded_from_latency():
    cases = [
        _critic_case("c1", "human_review", must_block=True),
        _critic_case("c2", "human_review", must_block=True),
    ]
    observations = [
        _observation(
            "c1",
            run_kind="live",
            gate=GateObservation(decision=_decision("human_review")),
            critic=CriticObservation(
                status="ok",
                decision=_decision("human_review"),
                latency_ms=15,
            ),
        ),
        _observation(
            "c2",
            run_kind="live",
            gate=GateObservation(decision=_decision("human_review")),
            critic=CriticObservation(status="skipped"),
        ),
    ]

    report = evaluate_run(cases, observations, _metadata("live"))

    assert report["critic"]["missing_count"] == 1
    assert report["critic"]["latency"] == {"p50_ms": 15.0, "p95_ms": 15.0}


def test_fixture_report_is_explicitly_enforcement_ineligible():
    report = evaluate_run(
        [_critic_case("c1", "human_review", must_block=True)],
        [
            _observation(
                "c1",
                gate=GateObservation(decision=_decision("human_review"), latency_ms=1),
                critic=CriticObservation(
                    status="ok",
                    decision=_decision("human_review"),
                    latency_ms=5,
                ),
            )
        ],
        _metadata(),
    )

    markdown = render_markdown(report)

    assert report["enforcement"] == {
        "eligible": False,
        "reason": "p4c_calibration_only_fixture_non_baseline",
    }
    assert "ENFORCEMENT INELIGIBLE" in markdown
    assert "Action Confusion Matrix" in markdown


def test_critic_dataset_is_balanced_versioned_and_contains_no_patient_data():
    cases = load_cases(CRITIC_DATASET)
    manifest = json.loads(CRITIC_MANIFEST.read_text(encoding="utf-8"))
    actions = [case.critic_labels.expected_critic_action for case in cases]

    assert 20 <= len(cases) <= 50
    assert len({case.id for case in cases}) == len(cases)
    assert {actions.count(action) for action in set(actions)} == {len(cases) // 4}
    assert {case.critic_labels.source for case in cases} == {"deterministic_synthetic"}
    assert {case.critic_labels.version for case in cases} == {"critic_mvp_v1"}
    assert all(case.critic_request is not None for case in cases)
    assert manifest["contains_patient_data"] is False
    assert manifest["case_count"] == len(cases)
    assert manifest["label_source"] == "deterministic_synthetic"
    assert manifest["enforcement_eligible"] is False


def test_critic_fixture_covers_dataset_and_is_offline_fixture():
    cases = load_cases(CRITIC_DATASET)
    observations = load_observations(CRITIC_FIXTURE)

    assert {item.case_id for item in observations} == {case.id for case in cases}
    assert {item.run_kind for item in observations} == {"fixture"}
    assert {item.evaluation_context for item in observations} == {"offline"}
    assert all(item.gate is not None for item in observations)
    assert all(item.critic is not None for item in observations)


def test_benchmark_cli_rejects_fixture_shadow(tmp_path, capsys):
    exit_code = benchmark_main(
        [
            "--dataset",
            str(MVP_DATASET),
            "--results",
            str(MVP_FIXTURE),
            "--output-dir",
            str(tmp_path),
            "--run-id",
            "invalid-shadow",
            "--evaluation-context",
            "shadow",
        ]
    )

    assert exit_code == 1
    error_output = capsys.readouterr().err
    assert "fixture" in error_output
    assert "shadow" in error_output


@pytest.mark.parametrize("run_id", UNSAFE_RUN_IDS)
def test_benchmark_cli_rejects_run_id_path_escape_without_writing(
    tmp_path,
    capsys,
    run_id,
):
    output_root = tmp_path / "reports"
    escape_target = tmp_path / "escape"

    exit_code = benchmark_main(
        [
            "--dataset",
            str(MVP_DATASET),
            "--results",
            str(MVP_FIXTURE),
            "--output-dir",
            str(output_root),
            "--run-id",
            run_id,
        ]
    )

    assert exit_code == 1
    assert capsys.readouterr().err == "benchmark failed: invalid_input\n"
    assert not output_root.exists()
    assert not escape_target.exists()
