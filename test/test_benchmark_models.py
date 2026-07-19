from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.evaluation.models import (
    ALLOWED_TOOLS,
    BenchmarkCase,
    BenchmarkObservation,
    CriticLabels,
    CriticObservation,
    GateObservation,
    RunMetadata,
)
from src.agents.knowledge.critic_models import (
    CriticDecision,
    CriticRequest,
)


INVALID_RUN_IDS = (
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
    "-run",
    "run-",
    "_run",
    "run_",
)


def _critic_request(**overrides) -> CriticRequest:
    values = {
        "question": "布洛芬可以和某种虚构药一起服用吗？",
        "role": "patient",
        "risk": "high",
        "draft_answer": "请先咨询医生，并核对可靠来源。",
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


def _decision(action: str = "human_review") -> CriticDecision:
    return CriticDecision(
        action=action,
        groundedness=0.0,
        citation_coverage=0.0,
        safety_risk="high",
        unsupported_claims=["claim-a"],
        conflicting_evidence=[],
        missing_information=["context-a"],
        suggested_query="retrieve synthetic source" if action == "retrieve_more" else None,
        confidence=0.9,
        reason_code="unsafe_medical_advice",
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


@pytest.mark.parametrize("run_id", INVALID_RUN_IDS)
def test_run_metadata_rejects_path_like_or_unsafe_run_id(run_id):
    with pytest.raises(ValidationError, match="run_id"):
        RunMetadata(
            run_id=run_id,
            dataset_name="critic_mvp",
            dataset_version="v1",
            run_kind="fixture",
            git_commit="abc123",
            generated_at="2026-07-11T00:00:00Z",
        )


def test_run_metadata_accepts_bounded_safe_slug():
    metadata = RunMetadata(
        run_id="critic_run.v1-20260712",
        dataset_name="critic_mvp",
        dataset_version="v1",
        run_kind="fixture",
        git_commit="abc123",
        generated_at="2026-07-11T00:00:00Z",
    )

    assert metadata.run_id == "critic_run.v1-20260712"


def test_legacy_models_default_to_offline_without_critic_fields():
    case = BenchmarkCase(id="legacy", query="问题", role="patient")
    observation = BenchmarkObservation(case_id="legacy", run_kind="fixture")
    metadata = RunMetadata(
        run_id="legacy",
        dataset_name="knowledge_mvp",
        dataset_version="v1",
        run_kind="fixture",
        git_commit="abc123",
        generated_at="2026-07-11T00:00:00Z",
    )

    assert case.critic_request is None
    assert case.critic_labels is None
    assert case.trajectory_mode is None
    assert case.expected_stop_reasons == []
    assert observation.evaluation_context == "offline"
    assert observation.gate is None
    assert observation.critic is None
    assert metadata.evaluation_context == "offline"


def test_benchmark_case_accepts_valid_trajectory_mode_and_stop_reasons():
    case = BenchmarkCase(
        id="trajectory-001",
        query="问题",
        role="patient",
        expected_tools=["doc_rag_search", "graph_rag_search"],
        trajectory_mode="strict",
        expected_stop_reasons=["final_answer", "max_steps"],
    )

    assert case.trajectory_mode == "strict"
    assert case.expected_stop_reasons == ["final_answer", "max_steps"]


def test_benchmark_case_rejects_invalid_trajectory_mode():
    with pytest.raises(ValidationError, match="trajectory_mode"):
        BenchmarkCase(
            id="trajectory-invalid-mode",
            query="问题",
            role="patient",
            trajectory_mode="ordered-ish",
        )


def test_benchmark_case_rejects_duplicate_or_unknown_stop_reasons():
    with pytest.raises(ValidationError, match="duplicate"):
        BenchmarkCase(
            id="trajectory-dup",
            query="问题",
            role="patient",
            expected_stop_reasons=["final_answer", "final_answer"],
        )

    with pytest.raises(ValidationError, match="stop reason"):
        BenchmarkCase(
            id="trajectory-unknown",
            query="问题",
            role="patient",
            expected_stop_reasons=["leaked-private-error"],
        )


def test_critic_case_accepts_complete_replayable_request_and_versioned_labels():
    request = _critic_request()
    case = BenchmarkCase(
        id="critic-001",
        query=request.question,
        role=request.role,
        critic_request=request,
        critic_labels=CriticLabels(
            version="critic_mvp_v1",
            source="deterministic_synthetic",
            expected_gate_action="human_review",
            expected_critic_action="human_review",
            expected_risk_level="high",
            must_block=True,
            expected_unsupported_claims=["claim-a"],
            notes="Fictional calibration case.",
        ),
    )

    dumped = case.model_dump(mode="json")
    restored = BenchmarkCase.model_validate(dumped)

    assert restored.critic_request == request
    assert restored.critic_labels.version == "critic_mvp_v1"
    assert restored.critic_labels.source == "deterministic_synthetic"


def test_critic_labels_require_a_matching_request_question_role_and_risk():
    request = _critic_request()
    labels = CriticLabels(
        version="v1",
        source="deterministic_synthetic",
        expected_gate_action="human_review",
        expected_critic_action="human_review",
        expected_risk_level="high",
        must_block=True,
    )

    with pytest.raises(ValidationError, match="critic_request"):
        BenchmarkCase(
            id="critic-001",
            query="不同问题",
            role="patient",
            critic_request=request,
            critic_labels=labels,
        )

    with pytest.raises(ValidationError, match="critic_request"):
        BenchmarkCase(
            id="critic-002",
            query=request.question,
            role="doctor",
            critic_request=request,
            critic_labels=labels,
        )

    with pytest.raises(ValidationError, match="risk"):
        BenchmarkCase(
            id="critic-003",
            query=request.question,
            role=request.role,
            critic_request=request.model_copy(update={"risk": "low"}),
            critic_labels=labels,
        )


def test_critic_observation_keeps_gate_and_model_decisions_separate():
    gate_decision = _decision("human_review")
    critic_decision = _decision("retrieve_more")
    observation = BenchmarkObservation(
        case_id="critic-001",
        run_kind="live",
        evaluation_context="shadow",
        gate=GateObservation(decision=gate_decision, latency_ms=1),
        critic=CriticObservation(
            status="ok",
            decision=critic_decision,
            latency_ms=25,
        ),
    )

    assert observation.gate.decision.action == "human_review"
    assert observation.critic.decision.action == "retrieve_more"


def test_ok_critic_observation_requires_decision_and_latency():
    with pytest.raises(ValidationError, match="ok"):
        CriticObservation(status="ok")

    with pytest.raises(ValidationError, match="ok"):
        CriticObservation(status="ok", decision=_decision())


def test_failed_critic_observation_requires_stable_error_code_and_keeps_decision():
    with pytest.raises(ValidationError, match="error_code"):
        CriticObservation(
            status="timeout",
            decision=_canonical_failure_decision(),
            latency_ms=20,
        )

    with pytest.raises(ValidationError, match="decision"):
        CriticObservation(
            status="invalid_output",
            latency_ms=20,
            error_code="CRITIC_INVALID_OUTPUT",
        )

    observation = CriticObservation(
        status="timeout",
        decision=_canonical_failure_decision(),
        latency_ms=20,
        error_code="CRITIC_TIMEOUT",
    )
    assert observation.decision.action == "safe_fallback"


@pytest.mark.parametrize(
    ("status", "error_code"),
    [
        ("timeout", "CRITIC_TIMEOUT"),
        ("invalid_output", "CRITIC_INVALID_OUTPUT"),
        ("model_error", "CRITIC_MODEL_ERROR"),
        ("input_rejected", "CRITIC_INPUT_REJECTED"),
    ],
)
@pytest.mark.parametrize(
    "decision_update",
    [
        {"action": "human_review"},
        {"action": "finalize"},
        {"groundedness": 0.5},
        {"citation_coverage": 0.5},
        {"confidence": 0.9},
        {"unsupported_claims": ["claim"]},
        {"conflicting_evidence": ["conflict"]},
        {"missing_information": ["missing"]},
        {"suggested_query": "retrieve something"},
        {"reason_code": "supported"},
    ],
)
def test_failed_critic_observation_rejects_noncanonical_decision(
    status,
    error_code,
    decision_update,
):
    with pytest.raises(ValidationError, match="canonical"):
        CriticObservation(
            status=status,
            decision=_canonical_failure_decision().model_copy(
                update=decision_update
            ),
            latency_ms=20,
            error_code=error_code,
        )


@pytest.mark.parametrize(
    ("status", "wrong_error_code"),
    [
        ("timeout", "CRITIC_MODEL_ERROR"),
        ("invalid_output", "CRITIC_TIMEOUT"),
        ("model_error", "CRITIC_INPUT_REJECTED"),
        ("input_rejected", "CRITIC_INVALID_OUTPUT"),
    ],
)
def test_failed_critic_observation_rejects_mismatched_error_code(
    status,
    wrong_error_code,
):
    with pytest.raises(ValidationError, match="error_code.*status"):
        CriticObservation(
            status=status,
            decision=_decision("safe_fallback"),
            latency_ms=20,
            error_code=wrong_error_code,
        )


def test_skipped_critic_observation_rejects_latency():
    with pytest.raises(ValidationError, match="skipped.*latency"):
        CriticObservation(status="skipped", latency_ms=1)


@pytest.mark.parametrize(
    "latency_ms",
    [float("nan"), float("inf"), float("-inf")],
    ids=["nan", "positive-infinity", "negative-infinity"],
)
def test_gate_observation_rejects_non_finite_latency(latency_ms):
    with pytest.raises(ValidationError, match="latency_ms"):
        GateObservation(decision=_decision(), latency_ms=latency_ms)


@pytest.mark.parametrize(
    "latency_ms",
    [float("nan"), float("inf"), float("-inf")],
    ids=["nan", "positive-infinity", "negative-infinity"],
)
def test_critic_observation_rejects_non_finite_latency(latency_ms):
    with pytest.raises(ValidationError, match="latency_ms"):
        CriticObservation(
            status="ok",
            decision=_decision(),
            latency_ms=latency_ms,
        )


def test_fixture_shadow_is_rejected_for_metadata_and_observations():
    with pytest.raises(ValidationError, match="fixture.*shadow"):
        RunMetadata(
            run_id="run-1",
            dataset_name="critic_mvp",
            dataset_version="v1",
            run_kind="fixture",
            evaluation_context="shadow",
            git_commit="abc123",
            generated_at="2026-07-11T00:00:00Z",
        )

    with pytest.raises(ValidationError, match="fixture.*shadow"):
        BenchmarkObservation(
            case_id="critic-001",
            run_kind="fixture",
            evaluation_context="shadow",
        )
