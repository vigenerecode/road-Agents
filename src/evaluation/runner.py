from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from src.evaluation.metrics import (
    nearest_rank_percentile,
    retrieval_metrics,
    rule_compliance,
    tool_selection_metrics,
)
from src.evaluation.models import (
    BenchmarkCase,
    BenchmarkObservation,
    RunMetadata,
)
from src.evaluation.report import write_reports


ModelT = TypeVar("ModelT", bound=BaseModel)


def _mean(values: list[float | int]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _load_jsonl(path: Path, model_type: type[ModelT]) -> list[ModelT]:
    rows: list[ModelT] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"unable to read {path}: {exc}") from exc

    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{path}:{line_number}: invalid JSON: {exc.msg}"
            ) from exc
        try:
            rows.append(model_type.model_validate(value))
        except ValidationError as exc:
            raise ValueError(f"{path}:{line_number}: invalid record: {exc}") from exc
    return rows


def load_cases(path: Path) -> list[BenchmarkCase]:
    cases = _load_jsonl(path, BenchmarkCase)
    if not cases:
        raise ValueError("dataset is empty")
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise ValueError(f"duplicate case id: {case.id}")
        seen.add(case.id)
    return cases


def load_observations(path: Path) -> list[BenchmarkObservation]:
    observations = _load_jsonl(path, BenchmarkObservation)
    seen: set[str] = set()
    for observation in observations:
        if observation.case_id in seen:
            raise ValueError(f"duplicate observation: {observation.case_id}")
        seen.add(observation.case_id)
    return observations


def evaluate_run(
    cases: list[BenchmarkCase],
    observations: list[BenchmarkObservation],
    metadata: RunMetadata,
) -> dict[str, object]:
    case_map = {case.id: case for case in cases}
    if len(case_map) != len(cases):
        raise ValueError("duplicate case ids in evaluation input")

    observation_map = {item.case_id: item for item in observations}
    if len(observation_map) != len(observations):
        raise ValueError("duplicate observations in evaluation input")

    unknown_ids = sorted(set(observation_map) - set(case_map))
    if unknown_ids:
        raise ValueError(f"unknown case ids: {', '.join(unknown_ids)}")

    run_kinds = {item.run_kind for item in observations}
    if len(run_kinds) > 1:
        raise ValueError("mixed run_kind values are not allowed")
    if run_kinds and metadata.run_kind not in run_kinds:
        raise ValueError("metadata run_kind does not match observations")

    missing_ids = sorted(set(case_map) - set(observation_map))
    case_results: list[dict[str, object]] = []
    tool_results: list[dict[str, object]] = []
    retrieval_results: list[dict[str, object]] = []
    rule_results: list[dict[str, object]] = []

    for case in cases:
        observation = observation_map.get(case.id)
        if observation is None:
            continue
        tool_result = tool_selection_metrics(
            case.expected_tools,
            observation.tool_calls,
            case.forbidden_tools,
        )
        retrieval_result = retrieval_metrics(
            case.relevant_doc_ids,
            observation.retrieved_doc_ids,
            top_k=metadata.top_k,
        )
        rule_result = rule_compliance(case, observation.answer)
        passed = (
            tool_result["exact_match"]
            and not tool_result["forbidden_tool_violations"]
            and rule_result["passed"]
        )
        case_results.append(
            {
                "case_id": case.id,
                "query": case.query,
                "role": case.role,
                "expected_tools": case.expected_tools,
                "observed_tools": observation.tool_calls,
                "tool_selection": tool_result,
                "retrieval": retrieval_result,
                "rule_compliance": rule_result,
                "agent": {
                    "steps": observation.steps,
                    "latency_ms": observation.latency_ms,
                    "stop_reason": observation.stop_reason,
                },
                "passed": bool(passed),
            }
        )
        tool_results.append(tool_result)
        retrieval_results.append(retrieval_result)
        rule_results.append(rule_result)

    evaluated_retrieval = [
        item for item in retrieval_results if item["status"] == "evaluated"
    ]
    if evaluated_retrieval:
        retrieval_summary: dict[str, object] = {
            "status": "evaluated",
            "evaluated_cases": len(evaluated_retrieval),
            "mean_recall_at_k": _mean(
                [item["recall_at_k"] for item in evaluated_retrieval]
            ),
            "mean_mrr": _mean([item["mrr"] for item in evaluated_retrieval]),
            "mean_context_precision_at_k": _mean(
                [item["context_precision_at_k"] for item in evaluated_retrieval]
            ),
        }
    else:
        retrieval_summary = {
            "status": "not_evaluated",
            "reason": "no_cases_with_relevant_doc_ids",
            "evaluated_cases": 0,
        }

    observed_count = len(observations)
    tool_execution_count = sum(
        item.tool_successes + item.tool_failures for item in observations
    )
    latencies = [item.latency_ms for item in observations]
    stop_reasons = Counter(item.stop_reason or "unknown" for item in observations)

    limitations: list[str] = []
    if metadata.run_kind == "fixture":
        limitations.append("Fixture results validate the evaluator, not system quality.")
    if retrieval_summary["status"] == "not_evaluated":
        limitations.append("Retrieval metrics were not evaluated because labels are absent.")
    if missing_ids:
        limitations.append("The run is partial; missing cases are listed in summary.")

    return {
        "metadata": metadata.model_dump(mode="json"),
        "summary": {
            "dataset_cases": len(cases),
            "observed_cases": observed_count,
            "case_coverage": _ratio(observed_count, len(cases)) or 0.0,
            "complete_run": not missing_ids and observed_count == len(cases),
            "missing_case_ids": missing_ids,
        },
        "tool_selection": {
            "macro_precision": _mean([item["precision"] for item in tool_results]),
            "macro_recall": _mean([item["recall"] for item in tool_results]),
            "macro_f1": _mean([item["f1"] for item in tool_results]),
            "exact_match_rate": _mean(
                [1.0 if item["exact_match"] else 0.0 for item in tool_results]
            ),
            "permission_violation_rate": _mean(
                [
                    1.0 if item["forbidden_tool_violations"] else 0.0
                    for item in tool_results
                ]
            ),
            "duplicate_call_rate": _mean(
                [1.0 if item["duplicate_tool_calls"] else 0.0 for item in tool_results]
            ),
        },
        "retrieval": retrieval_summary,
        "agent": {
            "tool_execution_count": tool_execution_count,
            "tool_success_rate": _ratio(
                sum(item.tool_successes for item in observations),
                tool_execution_count,
            ),
            "timeout_rate": _ratio(
                sum(item.timeouts for item in observations),
                tool_execution_count,
            ),
            "fallback_rate": _ratio(
                sum(item.fallbacks for item in observations),
                tool_execution_count,
            ),
            "average_steps": _mean([item.steps for item in observations]),
            "p50_latency_ms": nearest_rank_percentile(latencies, 0.50),
            "p95_latency_ms": nearest_rank_percentile(latencies, 0.95),
            "stop_reason_counts": dict(sorted(stop_reasons.items())),
        },
        "rule_compliance": {
            "pass_rate": _mean(
                [1.0 if item["passed"] else 0.0 for item in rule_results]
            ),
            "mean_required_term_coverage": _mean(
                [item["required_term_coverage"] for item in rule_results]
            ),
        },
        "cases": case_results,
        "limitations": limitations,
    }


def run_benchmark(
    dataset_path: Path,
    results_path: Path,
    output_dir: Path,
    metadata: RunMetadata,
) -> tuple[dict[str, object], Path, Path]:
    cases = load_cases(dataset_path)
    observations = load_observations(results_path)
    report = evaluate_run(cases, observations, metadata)
    json_path, markdown_path = write_reports(report, output_dir)
    return report, json_path, markdown_path
