from __future__ import annotations

from math import comb


def _rounded(value: float) -> float:
    return round(value, 4)


def _limitation_for_run_kind(run_kind: str) -> str:
    if run_kind == "fixture":
        return "Repeated fixture reports do not establish model reliability."
    return "Repeated live reports summarize observed runs only."


def _parse_report(report: dict[str, object]) -> dict[str, object]:
    metadata = report.get("metadata")
    if not isinstance(metadata, dict):
        raise ValueError("partial report")

    required_metadata = (
        "run_id",
        "dataset_name",
        "dataset_version",
        "run_kind",
        "evaluator_version",
    )
    parsed_metadata: dict[str, str] = {}
    for key in required_metadata:
        value = metadata.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("partial report")
        parsed_metadata[key] = value

    cases = report.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("partial report")

    case_keys: list[str] = []
    passed_rows: list[bool] = []
    seen_case_keys: set[str] = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError("partial report")
        case_key = case.get("case_key")
        if not isinstance(case_key, str) or not case_key.strip():
            raise ValueError("partial report")
        if case_key in seen_case_keys:
            raise ValueError("partial report")
        passed = case.get("passed")
        if type(passed) is not bool:
            raise ValueError("passed must be boolean")
        seen_case_keys.add(case_key)
        case_keys.append(case_key)
        passed_rows.append(passed)

    return {
        "metadata": parsed_metadata,
        "case_keys": tuple(case_keys),
        "passed_rows": tuple(passed_rows),
    }


def aggregate_repeated_reports(
    reports: list[dict[str, object]],
    *,
    k: int | None = None,
) -> dict[str, object]:
    if len(reports) < 2:
        raise ValueError("at least two reports are required")

    parsed_reports = [_parse_report(report) for report in reports]
    run_count = len(parsed_reports)
    case_keys = parsed_reports[0]["case_keys"]
    case_count = len(case_keys)

    run_ids = [item["metadata"]["run_id"] for item in parsed_reports]
    if len(set(run_ids)) != run_count:
        raise ValueError("duplicate run_id values are not allowed")

    first_metadata = parsed_reports[0]["metadata"]
    for parsed in parsed_reports[1:]:
        metadata = parsed["metadata"]
        if metadata["dataset_name"] != first_metadata["dataset_name"]:
            raise ValueError("dataset_name mismatch")
        if metadata["dataset_version"] != first_metadata["dataset_version"]:
            raise ValueError("dataset_version mismatch")
        if metadata["run_kind"] != first_metadata["run_kind"]:
            raise ValueError("run_kind mismatch")
        if metadata["evaluator_version"] != first_metadata["evaluator_version"]:
            raise ValueError("evaluator_version mismatch")
        if parsed["case_keys"] != case_keys:
            raise ValueError("case key set mismatch")

    if k is None:
        k = run_count
    if k < 1 or k > run_count:
        raise ValueError("k must be between 1 and the number of reports")

    cases: list[dict[str, object]] = []
    trial_pass_rate_values: list[float] = []
    case_pass_k_raw_values: list[float] = []
    unstable_case_keys: list[str] = []

    for case_index, case_key in enumerate(case_keys):
        passed_rows = [
            bool(parsed["passed_rows"][case_index]) for parsed in parsed_reports
        ]
        success_count = sum(passed_rows)
        failure_run_indexes = [
            run_index
            for run_index, passed in enumerate(passed_rows)
            if not passed
        ]
        all_pass = success_count == run_count
        trial_pass_rate_raw = success_count / run_count
        trial_pass_rate = _rounded(trial_pass_rate_raw)
        case_pass_k_raw = (
            comb(success_count, k) / comb(run_count, k)
            if success_count >= k
            else 0.0
        )
        case_pass_k = _rounded(case_pass_k_raw)

        if not all_pass:
            unstable_case_keys.append(case_key)

        cases.append(
            {
                "case_key": case_key,
                "success_count": success_count,
                "failure_count": run_count - success_count,
                "trial_pass_rate": trial_pass_rate,
                "pass_k": case_pass_k,
                "all_pass": all_pass,
                "failure_run_indexes": failure_run_indexes,
            }
        )
        trial_pass_rate_values.append(trial_pass_rate_raw)
        case_pass_k_raw_values.append(case_pass_k_raw)

    all_pass_case_count = sum(1 for case in cases if case["all_pass"])
    result_run_kind = first_metadata["run_kind"]

    return {
        "run_kind": result_run_kind,
        "run_count": run_count,
        "k": k,
        "case_count": case_count,
        "all_pass_case_count": all_pass_case_count,
        "all_pass_case_rate": _rounded(all_pass_case_count / case_count),
        "mean_trial_pass_rate": _rounded(
            sum(trial_pass_rate_values) / case_count
        ),
        "pass_k": _rounded(sum(case_pass_k_raw_values) / case_count),
        "unstable_case_keys": unstable_case_keys,
        "cases": cases,
        "limitation": _limitation_for_run_kind(result_run_kind),
    }
