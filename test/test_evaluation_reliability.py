from __future__ import annotations

from copy import deepcopy

import pytest

from src.evaluation.reliability import aggregate_repeated_reports


SAFE_CASE_KEYS = {
    "case_key",
    "success_count",
    "failure_count",
    "trial_pass_rate",
    "pass_k",
    "all_pass",
    "failure_run_indexes",
}


def _report(
    run_id: str,
    passed_rows: list[bool],
    *,
    case_keys: list[str] | None = None,
    dataset_name: str = "knowledge_mvp",
    dataset_version: str = "v1",
    run_kind: str = "fixture",
    evaluator_version: str = "2.0",
) -> dict[str, object]:
    keys = case_keys or [f"case-{index:04d}" for index in range(1, len(passed_rows) + 1)]
    return {
        "metadata": {
            "run_id": run_id,
            "dataset_name": dataset_name,
            "dataset_version": dataset_version,
            "run_kind": run_kind,
            "evaluator_version": evaluator_version,
        },
        "cases": [
            {
                "case_key": case_key,
                "passed": passed,
                "answer": f"{run_id}-answer-{index}",
                "query": f"{case_key}-query",
                "tool_calls": ["doc_rag_search"],
                "trace": f"{run_id}-trace-{index}",
            }
            for index, (case_key, passed) in enumerate(
                zip(keys, passed_rows, strict=True)
            )
        ],
    }


def test_aggregate_repeated_reports_requires_two_reports():
    with pytest.raises(ValueError, match="at least two reports"):
        aggregate_repeated_reports([_report("run-1", [True, True])])


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        (
            lambda report: report["metadata"].update(
                {"dataset_name": "other_dataset"}
            ),
            "dataset_name",
        ),
        (
            lambda report: report["metadata"].update(
                {"dataset_version": "v2"}
            ),
            "dataset_version",
        ),
        (
            lambda report: report["metadata"].update({"run_kind": "live"}),
            "run_kind",
        ),
        (
            lambda report: report["metadata"].update(
                {"evaluator_version": "9.9"}
            ),
            "evaluator_version",
        ),
        (
            lambda report: report.__setitem__(
                "cases",
                [report["cases"][1], report["cases"][0]],
            ),
            "case key set",
        ),
        (
            lambda report: report["metadata"].update({"run_id": "run-1"}),
            "duplicate run_id",
        ),
    ],
)
def test_aggregate_repeated_reports_rejects_metadata_and_case_mismatch(
    mutator,
    message,
):
    report_one = _report("run-1", [True, False])
    report_two = deepcopy(report_one)
    report_two["metadata"]["run_id"] = "run-2"
    mutator(report_two)

    with pytest.raises(ValueError, match=message):
        aggregate_repeated_reports([report_one, report_two])


def test_aggregate_repeated_reports_rejects_incomplete_report():
    report_one = _report("run-1", [True, False])
    report_two = deepcopy(report_one)
    report_two["metadata"]["run_id"] = "run-2"
    del report_two["cases"]

    with pytest.raises(ValueError, match="partial report"):
        aggregate_repeated_reports([report_one, report_two])


@pytest.mark.parametrize("k", [0, -1, 3])
def test_aggregate_repeated_reports_rejects_invalid_k(k):
    reports = [
        _report("run-1", [True, False]),
        _report("run-2", [True, True]),
    ]

    with pytest.raises(ValueError, match="k must be between 1 and the number of reports"):
        aggregate_repeated_reports(reports, k=k)


@pytest.mark.parametrize(
    ("mutator", "message"),
    [
        (
            lambda report: report["cases"][0].pop("passed"),
            "passed",
        ),
        (
            lambda report: report["cases"][0].update({"passed": "yes"}),
            "passed",
        ),
    ],
)
def test_aggregate_repeated_reports_rejects_missing_or_non_bool_passed(
    mutator,
    message,
):
    report_one = _report("run-1", [True, False])
    report_two = deepcopy(report_one)
    report_two["metadata"]["run_id"] = "run-2"
    mutator(report_two)

    with pytest.raises(ValueError, match=message):
        aggregate_repeated_reports([report_one, report_two])


def test_aggregate_repeated_reports_defaults_k_to_n_for_all_pass_reports():
    report_one = _report("run-1", [True, True])
    report_two = _report("run-2", [True, True])

    result = aggregate_repeated_reports([report_one, report_two])

    assert result["run_kind"] == "fixture"
    assert result["run_count"] == 2
    assert result["k"] == 2
    assert result["case_count"] == 2
    assert result["all_pass_case_count"] == 2
    assert result["all_pass_case_rate"] == 1.0
    assert result["mean_trial_pass_rate"] == 1.0
    assert result["pass_k"] == 1.0
    assert result["unstable_case_keys"] == []
    assert result["limitation"] == (
        "Repeated fixture reports do not establish model reliability."
    )
    assert all(set(case) == SAFE_CASE_KEYS for case in result["cases"])
    assert all("answer" not in case for case in result["cases"])
    assert all("query" not in case for case in result["cases"])
    assert all("tool_calls" not in case for case in result["cases"])
    assert all("trace" not in case for case in result["cases"])
    assert result["cases"] == [
        {
            "case_key": "case-0001",
            "success_count": 2,
            "failure_count": 0,
            "trial_pass_rate": 1.0,
            "pass_k": 1.0,
            "all_pass": True,
            "failure_run_indexes": [],
        },
        {
            "case_key": "case-0002",
            "success_count": 2,
            "failure_count": 0,
            "trial_pass_rate": 1.0,
            "pass_k": 1.0,
            "all_pass": True,
            "failure_run_indexes": [],
        },
    ]


def test_aggregate_repeated_reports_valid_three_run_aggregation():
    reports = [
        _report("run-1", [True, True]),
        _report("run-2", [True, True]),
        _report("run-3", [True, False]),
    ]

    result = aggregate_repeated_reports(reports)

    assert result["run_count"] == 3
    assert result["k"] == 3
    assert result["case_count"] == 2
    assert result["all_pass_case_count"] == 1
    assert result["all_pass_case_rate"] == 0.5
    assert result["mean_trial_pass_rate"] == 0.8333
    assert result["pass_k"] == 0.5
    assert result["unstable_case_keys"] == ["case-0002"]
    assert result["cases"] == [
        {
            "case_key": "case-0001",
            "success_count": 3,
            "failure_count": 0,
            "trial_pass_rate": 1.0,
            "pass_k": 1.0,
            "all_pass": True,
            "failure_run_indexes": [],
        },
        {
            "case_key": "case-0002",
            "success_count": 2,
            "failure_count": 1,
            "trial_pass_rate": 0.6667,
            "pass_k": 0.0,
            "all_pass": False,
            "failure_run_indexes": [2],
        },
    ]


def test_aggregate_repeated_reports_computes_exact_combinatorial_pass_k_for_k_two():
    reports = [
        _report("run-1", [True, True]),
        _report("run-2", [True, True]),
        _report("run-3", [True, False]),
    ]

    result = aggregate_repeated_reports(reports, k=2)

    assert result["k"] == 2
    assert result["pass_k"] == 0.6667
    assert result["cases"][0]["pass_k"] == 1.0
    assert result["cases"][1]["pass_k"] == 0.3333
    assert result["cases"][1]["failure_run_indexes"] == [2]


def test_aggregate_repeated_reports_keeps_unstable_case_keys_in_case_order():
    reports = [
        _report("run-1", [True, False, True], case_keys=[
            "case-0002",
            "case-0001",
            "case-0003",
        ]),
        _report("run-2", [False, True, True], case_keys=[
            "case-0002",
            "case-0001",
            "case-0003",
        ]),
        _report("run-3", [False, False, True], case_keys=[
            "case-0002",
            "case-0001",
            "case-0003",
        ]),
    ]

    result = aggregate_repeated_reports(reports)

    assert result["unstable_case_keys"] == ["case-0002", "case-0001"]
    assert [case["case_key"] for case in result["cases"]] == [
        "case-0002",
        "case-0001",
        "case-0003",
    ]
