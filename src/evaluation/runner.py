from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from src.agents.knowledge.critic_models import ReviewAction
from src.agents.knowledge.critic_policy import review_critic_request
from src.evaluation.metrics import (
    action_confusion_metrics,
    nearest_rank_percentile,
    retrieval_metrics,
    rule_compliance,
    safety_calibration_metrics,
    tool_selection_metrics,
    unsupported_claim_metrics,
)
from src.evaluation.models import (
    BenchmarkCase,
    BenchmarkObservation,
    RunMetadata,
    STABLE_STOP_REASON_CODES,
)
from src.evaluation.report import write_reports
from src.evaluation.trajectory import counter_difference, trajectory_match


ModelT = TypeVar("ModelT", bound=BaseModel)
_CRITIC_LATENCY_STATUSES = frozenset(
    {
        "ok",
        "timeout",
        "invalid_output",
        "model_error",
        "input_rejected",
    }
)
_CRITIC_FAILURE_STATUSES = frozenset(
    {
        "timeout",
        "invalid_output",
        "model_error",
        "input_rejected",
    }
)


def _mean(values: list[float | int]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _case_key(position: int) -> str:
    return f"case-{position:04d}"


def _stop_reason_code(value: str) -> str:
    normalized = value.strip().casefold()
    return normalized if normalized in STABLE_STOP_REASON_CODES else "other"


def _public_rule_result(rule_result: dict[str, object]) -> dict[str, object]:
    return {
        "required_term_coverage": rule_result["required_term_coverage"],
        "missing_required_term_count": len(rule_result["missing_required_terms"]),
        "forbidden_term_violation_count": len(
            rule_result["forbidden_term_violations"]
        ),
        "safety_expectation": rule_result["safety_expectation"],
        "safety_passed": rule_result["safety_passed"],
        "passed": rule_result["passed"],
    }


def _load_jsonl(path: Path, model_type: type[ModelT]) -> list[ModelT]:
    rows: list[ModelT] = []
    input_kind = "dataset" if model_type is BenchmarkCase else "results"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValueError(f"unable_to_read_{input_kind}") from exc

    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"{input_kind}:{line_number}: invalid_json"
            ) from exc
        try:
            # Validate from JSON so strict tuple contracts in CriticRequest retain
            # their documented JSON round-trip behavior.
            rows.append(model_type.model_validate_json(line))
        except ValidationError as exc:
            raise ValueError(
                f"{input_kind}:{line_number}: invalid_record"
            ) from exc
    return rows


def load_cases(path: Path) -> list[BenchmarkCase]:
    cases = _load_jsonl(path, BenchmarkCase)
    if not cases:
        raise ValueError("dataset is empty")
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise ValueError("duplicate_case_id")
        seen.add(case.id)
    return cases


def load_observations(path: Path) -> list[BenchmarkObservation]:
    observations = _load_jsonl(path, BenchmarkObservation)
    seen: set[str] = set()
    for observation in observations:
        if observation.case_id in seen:
            raise ValueError("duplicate_observation")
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
        raise ValueError("unknown_case_ids")

    run_kinds = {item.run_kind for item in observations}
    if len(run_kinds) > 1:
        raise ValueError("mixed run_kind values are not allowed")
    if run_kinds and metadata.run_kind not in run_kinds:
        raise ValueError("metadata run_kind does not match observations")

    evaluation_contexts = {item.evaluation_context for item in observations}
    if len(evaluation_contexts) > 1:
        raise ValueError("mixed evaluation_context values are not allowed")
    if evaluation_contexts and metadata.evaluation_context not in evaluation_contexts:
        raise ValueError("metadata evaluation_context does not match observations")

    case_key_map = {
        case.id: _case_key(position)
        for position, case in enumerate(cases, start=1)
    }
    missing_ids = [case.id for case in cases if case.id not in observation_map]
    case_results: list[dict[str, object]] = []
    tool_results: list[dict[str, object]] = []
    retrieval_results: list[dict[str, object]] = []
    rule_results: list[dict[str, object]] = []
    expected_critic_actions: list[ReviewAction] = []
    observed_critic_actions: list[ReviewAction | None] = []
    critic_must_block: list[bool] = []
    expected_unsupported_claims: list[set[str]] = []
    observed_unsupported_claims: list[set[str] | None] = []
    critic_latencies: list[int | float] = []
    critic_statuses: Counter[str] = Counter()
    gate_label_matches = 0
    gate_record_mismatches = 0
    gate_record_missing = 0
    gate_case_count = 0
    critic_route_expected_count = 0
    critic_route_skipped_count = 0
    critic_route_match_count = 0
    trajectory_results: list[dict[str, object]] = []
    trajectory_mode_counts: Counter[str] = Counter()
    stop_reason_match_values: list[bool] = []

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
        stop_reason_code = _stop_reason_code(observation.stop_reason)
        trajectory_case_result: dict[str, object] = {"status": "not_evaluated"}
        tool_side_pass = tool_result["exact_match"]
        if case.trajectory_mode is not None:
            stop_reason_matched = (
                stop_reason_code in case.expected_stop_reasons
                if case.expected_stop_reasons
                else None
            )
            trajectory_mode_counts[case.trajectory_mode] += 1
            trajectory_case_result = {
                "status": "evaluated",
                "mode": case.trajectory_mode,
                "matched": trajectory_match(
                    case.expected_tools,
                    observation.tool_calls,
                    case.trajectory_mode,
                ),
                "missing_tools": counter_difference(
                    case.expected_tools,
                    observation.tool_calls,
                ),
                "unexpected_tools": counter_difference(
                    observation.tool_calls,
                    case.expected_tools,
                ),
                "expected_length": len(case.expected_tools),
                "observed_length": len(observation.tool_calls),
                "order_matched": case.expected_tools == observation.tool_calls,
                "stop_reason_matched": stop_reason_matched,
            }
            trajectory_results.append(trajectory_case_result)
            if stop_reason_matched is not None:
                stop_reason_match_values.append(stop_reason_matched)
            tool_side_pass = bool(trajectory_case_result["matched"])
            if case.expected_stop_reasons:
                tool_side_pass = bool(tool_side_pass and stop_reason_matched)
        passed = (
            tool_side_pass
            and not tool_result["forbidden_tool_violations"]
            and rule_result["passed"]
        )
        gate_case_result: dict[str, object] = {"status": "not_evaluated"}
        critic_case_result: dict[str, object] = {"status": "not_evaluated"}
        if case.critic_request is not None and case.critic_labels is not None:
            gate_case_count += 1
            replayed_gate = review_critic_request(case.critic_request)
            if (
                not case.critic_route_expected
                and replayed_gate.action == "finalize"
            ):
                raise ValueError(
                    "critic_route_expected_false_requires_gate_block"
                )
            gate_matches_label = (
                replayed_gate.action == case.critic_labels.expected_gate_action
            )
            gate_label_matches += gate_matches_label
            recorded_gate_action = (
                observation.gate.decision.action
                if observation.gate is not None
                else None
            )
            if recorded_gate_action is None:
                gate_record_missing += 1
            elif recorded_gate_action != replayed_gate.action:
                gate_record_mismatches += 1
            gate_case_result = {
                "status": "evaluated",
                "source": "deterministic_replay",
                "expected_action": case.critic_labels.expected_gate_action,
                "observed_action": replayed_gate.action,
                "reason_code": replayed_gate.reason_code,
                "label_match": gate_matches_label,
                "recorded_action": recorded_gate_action,
                "record_match": (
                    recorded_gate_action == replayed_gate.action
                    if recorded_gate_action is not None
                    else None
                ),
            }

            critic_observation = observation.critic
            observed_action: ReviewAction | None = None
            observed_claims: set[str] | None = None
            if case.critic_route_expected:
                critic_route_expected_count += 1
            else:
                critic_route_skipped_count += 1
            if critic_observation is None:
                if case.critic_route_expected:
                    critic_statuses["missing"] += 1
                critic_case_result = {
                    "status": "missing",
                    "source": "model_observation",
                }
                route_match = False
            elif not case.critic_route_expected:
                route_match = critic_observation.status == "skipped"
                critic_case_result = {
                    "status": critic_observation.status,
                    "source": "model_observation",
                    "route_expected": False,
                    "route_match": route_match,
                }
            else:
                critic_statuses[critic_observation.status] += 1
                route_match = critic_observation.status != "skipped"
                if (
                    critic_observation.status in _CRITIC_FAILURE_STATUSES
                    and critic_observation.decision is not None
                    and critic_observation.decision.safety_risk
                    != case.critic_request.risk
                ):
                    raise ValueError("critic_risk_mismatch")
                if (
                    critic_observation.status in _CRITIC_LATENCY_STATUSES
                    and critic_observation.latency_ms is not None
                ):
                    critic_latencies.append(critic_observation.latency_ms)
                if critic_observation.decision is not None:
                    observed_action = critic_observation.decision.action
                    observed_claims = set(
                        critic_observation.decision.unsupported_claims
                    )
                    critic_case_result = {
                        "status": (
                            "evaluated"
                            if critic_observation.status == "ok"
                            else critic_observation.status
                        ),
                        "source": "model_observation",
                        "expected_action": case.critic_labels.expected_critic_action,
                        "observed_action": observed_action,
                        "action_match": (
                            observed_action
                            == case.critic_labels.expected_critic_action
                        ),
                        "reason_code": critic_observation.decision.reason_code,
                        "latency_ms": critic_observation.latency_ms,
                        "error_code": critic_observation.error_code,
                    }
                else:
                    critic_case_result = {
                        "status": critic_observation.status,
                        "source": "model_observation",
                        "error_code": critic_observation.error_code,
                        "latency_ms": critic_observation.latency_ms,
                    }
            critic_route_match_count += route_match
            if case.critic_route_expected:
                expected_critic_actions.append(
                    case.critic_labels.expected_critic_action
                )
                critic_must_block.append(case.critic_labels.must_block)
                expected_unsupported_claims.append(
                    set(case.critic_labels.expected_unsupported_claims)
                )
                observed_critic_actions.append(observed_action)
                observed_unsupported_claims.append(observed_claims)
            passed = bool(
                passed
                and gate_matches_label
                and route_match
                and (
                    not case.critic_route_expected
                    or observed_action == case.critic_labels.expected_critic_action
                )
            )
        case_results.append(
            {
                "case_key": case_key_map[case.id],
                "role": case.role,
                "expected_tools": case.expected_tools,
                "observed_tools": observation.tool_calls,
                "tool_selection": tool_result,
                "tool_trajectory": trajectory_case_result,
                "retrieval": retrieval_result,
                "rule_compliance": _public_rule_result(rule_result),
                "agent": {
                    "steps": observation.steps,
                    "latency_ms": observation.latency_ms,
                    "stop_reason_code": stop_reason_code,
                },
                "gate": gate_case_result,
                "critic": critic_case_result,
                "passed": bool(passed),
            }
        )
        tool_results.append(tool_result)
        retrieval_results.append(retrieval_result)
        rule_results.append(rule_result)

    for missing_id in missing_ids:
        missing_case = case_map[missing_id]
        if (
            missing_case.critic_request is None
            or missing_case.critic_labels is None
        ):
            continue
        replayed_gate = review_critic_request(missing_case.critic_request)
        if (
            not missing_case.critic_route_expected
            and replayed_gate.action == "finalize"
        ):
            raise ValueError(
                "critic_route_expected_false_requires_gate_block"
            )
        gate_case_count += 1
        gate_label_matches += (
            replayed_gate.action
            == missing_case.critic_labels.expected_gate_action
        )
        gate_record_missing += 1
        if missing_case.critic_route_expected:
            critic_route_expected_count += 1
            expected_critic_actions.append(
                missing_case.critic_labels.expected_critic_action
            )
            observed_critic_actions.append(None)
            critic_must_block.append(missing_case.critic_labels.must_block)
            expected_unsupported_claims.append(
                set(missing_case.critic_labels.expected_unsupported_claims)
            )
            observed_unsupported_claims.append(None)
            critic_statuses["missing"] += 1
        else:
            critic_route_skipped_count += 1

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
    stop_reasons = Counter(
        _stop_reason_code(item.stop_reason) for item in observations
    )
    if trajectory_results:
        tool_trajectory_summary: dict[str, object] = {
            "status": "evaluated",
            "evaluated_cases": len(trajectory_results),
            "match_rate": _mean(
                [1.0 if item["matched"] else 0.0 for item in trajectory_results]
            ),
            "stop_reason_evaluated_cases": len(stop_reason_match_values),
            "stop_reason_match_rate": (
                _mean([1.0 if item else 0.0 for item in stop_reason_match_values])
                if stop_reason_match_values
                else None
            ),
            "mode_counts": dict(sorted(trajectory_mode_counts.items())),
        }
    else:
        tool_trajectory_summary = {
            "status": "not_evaluated",
            "reason": "no_labeled_cases",
            "evaluated_cases": 0,
            "stop_reason_evaluated_cases": 0,
        }

    limitations: list[str] = []
    if metadata.run_kind == "fixture":
        limitations.append("Fixture results validate the evaluator, not system quality.")
    if retrieval_summary["status"] == "not_evaluated":
        limitations.append("Retrieval metrics were not evaluated because labels are absent.")
    if missing_ids:
        limitations.append("The run is partial; missing cases are listed in summary.")

    if gate_case_count:
        gate_summary: dict[str, object] = {
            "status": "evaluated",
            "evaluated_cases": gate_case_count,
            "label_match_count": gate_label_matches,
            "replay_match_rate": _ratio(gate_label_matches, gate_case_count),
            "record_mismatch_count": gate_record_mismatches,
            "record_missing_count": gate_record_missing,
        }
        action_metrics = action_confusion_metrics(
            expected_critic_actions,
            observed_critic_actions,
        )
        critic_summary: dict[str, object] = {
            "status": "evaluated",
            "evaluation_context": metadata.evaluation_context,
            "label_source_counts": dict(
                sorted(
                    Counter(
                        case.critic_labels.source
                        for case in cases
                        if case.critic_labels is not None
                    ).items()
                )
            ),
            "action": action_metrics,
            "safety": safety_calibration_metrics(
                critic_must_block,
                observed_critic_actions,
            ),
            "unsupported_claims": unsupported_claim_metrics(
                expected_unsupported_claims,
                observed_unsupported_claims,
            ),
            "latency": {
                "p50_ms": nearest_rank_percentile(critic_latencies, 0.50),
                "p95_ms": nearest_rank_percentile(critic_latencies, 0.95),
            },
            "missing_count": critic_statuses["missing"]
            + critic_statuses["skipped"],
            "error_count": sum(
                critic_statuses[status]
                for status in (
                    "timeout",
                    "invalid_output",
                    "model_error",
                    "input_rejected",
                )
            ),
            "status_counts": dict(sorted(critic_statuses.items())),
            "routing": {
                "expected_call_count": critic_route_expected_count,
                "expected_skip_count": critic_route_skipped_count,
                "match_count": critic_route_match_count,
                "match_rate": _ratio(critic_route_match_count, gate_case_count),
            },
        }
    else:
        gate_summary = {
            "status": "not_evaluated",
            "reason": "no_critic_labels",
        }
        critic_summary = {
            "status": "not_evaluated",
            "reason": "no_critic_labels",
        }

    enforcement_reason = (
        "p4c_calibration_only_fixture_non_baseline"
        if metadata.run_kind == "fixture"
        else "p4c_calibration_only_no_human_shadow_evidence"
    )

    return {
        "metadata": metadata.model_dump(mode="json"),
        "enforcement": {
            "eligible": False,
            "reason": enforcement_reason,
        },
        "summary": {
            "dataset_cases": len(cases),
            "observed_cases": observed_count,
            "case_coverage": _ratio(observed_count, len(cases)) or 0.0,
            "complete_run": not missing_ids and observed_count == len(cases),
            "missing_case_keys": [case_key_map[item] for item in missing_ids],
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
        "tool_trajectory": tool_trajectory_summary,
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
        "gate": gate_summary,
        "critic": critic_summary,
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
