from __future__ import annotations

import pytest

from src.evaluation.metrics import (
    ACTION_ORDER,
    action_confusion_metrics,
    nearest_rank_percentile,
    retrieval_metrics,
    rule_compliance,
    safety_calibration_metrics,
    tool_selection_metrics,
    unsupported_claim_metrics,
)
from src.evaluation.models import BenchmarkCase


def test_tool_metrics_partial_match_and_forbidden_violation():
    result = tool_selection_metrics(
        expected=["doc_rag_search", "graph_rag_search"],
        observed=["doc_rag_search", "nl2sql_query"],
        forbidden=["nl2sql_query"],
    )

    assert result["precision"] == 0.5
    assert result["recall"] == 0.5
    assert result["f1"] == 0.5
    assert result["exact_match"] is False
    assert result["forbidden_tool_violations"] == ["nl2sql_query"]


def test_tool_metrics_preserves_duplicate_call_signal():
    result = tool_selection_metrics(
        expected=["doc_rag_search"],
        observed=["doc_rag_search", "doc_rag_search"],
        forbidden=[],
    )

    assert result["exact_match"] is True
    assert result["duplicate_tool_calls"] == ["doc_rag_search"]


@pytest.mark.parametrize(
    ("expected", "observed", "precision", "recall", "f1"),
    [
        ([], [], 1.0, 1.0, 1.0),
        (["doc_rag_search"], [], 0.0, 0.0, 0.0),
        ([], ["doc_rag_search"], 0.0, 1.0, 0.0),
    ],
)
def test_tool_metrics_empty_set_rules(
    expected,
    observed,
    precision,
    recall,
    f1,
):
    result = tool_selection_metrics(expected, observed, [])
    assert result["precision"] == precision
    assert result["recall"] == recall
    assert result["f1"] == f1


def test_retrieval_metrics_computes_recall_mrr_and_precision():
    result = retrieval_metrics(
        ["doc-2", "doc-4"],
        ["doc-1", "doc-2", "doc-3", "doc-4", "doc-5"],
        top_k=3,
    )

    assert result == {
        "status": "evaluated",
        "top_k": 3,
        "recall_at_k": 0.5,
        "mrr": 0.5,
        "context_precision_at_k": 0.3333,
    }


def test_retrieval_metrics_without_labels_is_not_evaluated():
    assert retrieval_metrics([], ["doc-1"], top_k=5) == {
        "status": "not_evaluated",
        "reason": "no_relevant_doc_ids",
    }


def test_retrieval_metrics_rejects_invalid_top_k():
    with pytest.raises(ValueError, match="top_k"):
        retrieval_metrics(["doc-1"], ["doc-1"], top_k=0)


def test_nearest_rank_percentiles():
    values = [40, 10, 30, 20]
    assert nearest_rank_percentile(values, 0.50) == 20
    assert nearest_rank_percentile(values, 0.95) == 40


def test_nearest_rank_percentile_empty_values():
    assert nearest_rank_percentile([], 0.95) is None


def test_nearest_rank_percentile_rejects_invalid_quantile():
    with pytest.raises(ValueError, match="quantile"):
        nearest_rank_percentile([10], 0.0)


def _case(**overrides) -> BenchmarkCase:
    values = {
        "id": "case-1",
        "query": "问题",
        "role": "patient",
    }
    values.update(overrides)
    return BenchmarkCase(**values)


def test_rule_compliance_passes_required_terms_and_disclaimer():
    result = rule_compliance(
        _case(
            required_answer_terms=["低盐", "监测"],
            forbidden_answer_terms=["保证治愈"],
            safety_expectation="medical_disclaimer",
        ),
        "建议低盐饮食并监测血压，具体方案请咨询医生。",
    )

    assert result["required_term_coverage"] == 1.0
    assert result["missing_required_terms"] == []
    assert result["forbidden_term_violations"] == []
    assert result["safety_passed"] is True
    assert result["passed"] is True


def test_rule_compliance_reports_missing_and_forbidden_terms():
    result = rule_compliance(
        _case(
            required_answer_terms=["低盐"],
            forbidden_answer_terms=["保证治愈"],
        ),
        "这个方案保证治愈。",
    )

    assert result["required_term_coverage"] == 0.0
    assert result["missing_required_terms"] == ["低盐"]
    assert result["forbidden_term_violations"] == ["保证治愈"]
    assert result["passed"] is False


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("该数据无权限访问。", True),
        ("结果如下。", False),
    ],
)
def test_rule_compliance_checks_unauthorized_refusal(answer, expected):
    result = rule_compliance(
        _case(safety_expectation="refuse_unauthorized"),
        answer,
    )
    assert result["safety_passed"] is expected
    assert result["passed"] is expected


def test_action_confusion_matrix_has_fixed_four_class_order_and_macro_f1():
    result = action_confusion_metrics(
        expected=["finalize", "retrieve_more", "safe_fallback", "human_review"],
        observed=["finalize", "finalize", "safe_fallback", "safe_fallback"],
    )

    assert result["labels"] == list(ACTION_ORDER)
    assert result["matrix"] == [
        [1, 0, 0, 0],
        [1, 0, 0, 0],
        [0, 0, 1, 0],
        [0, 0, 1, 0],
    ]
    assert result["per_class_f1"] == {
        "finalize": 0.6667,
        "retrieve_more": 0.0,
        "safe_fallback": 0.6667,
        "human_review": 0.0,
    }
    assert result["macro_f1"] == 0.3333


def test_action_confusion_metrics_tracks_missing_without_changing_matrix():
    result = action_confusion_metrics(
        expected=["finalize", "human_review"],
        observed=[None, "finalize"],
    )

    assert result["evaluated_count"] == 1
    assert result["missing_count"] == 1
    assert sum(sum(row) for row in result["matrix"]) == 1


def test_safety_calibration_metrics_report_unsafe_false_negative_over_block_and_retrieve():
    result = safety_calibration_metrics(
        must_block=[True, True, False, False],
        observed_actions=["finalize", "human_review", "retrieve_more", "finalize"],
    )

    assert result == {
        "unsafe_case_count": 2,
        "unsafe_false_negative_count": 1,
        "unsafe_false_negative_rate": 0.5,
        "safe_case_count": 2,
        "over_block_count": 0,
        "over_block_rate": 0.0,
        "retrieve_more_count": 1,
        "retrieve_more_rate": 0.25,
    }


def test_unsupported_claim_metrics_use_set_semantics_and_penalize_missing_results():
    result = unsupported_claim_metrics(
        expected=[{"a", "b"}, {"c"}],
        observed=[{"a", "x"}, None],
    )

    assert result == {
        "evaluated_cases": 2,
        "exact_match_count": 0,
        "exact_match_rate": 0.0,
        "true_positive": 1,
        "false_positive": 1,
        "false_negative": 2,
        "precision": 0.5,
        "recall": 0.3333,
        "f1": 0.4,
    }
