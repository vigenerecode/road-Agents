from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _format_value(value: Any) -> str:
    if value is None:
        return "not_evaluated"
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


def render_markdown(report: dict[str, object]) -> str:
    metadata = report["metadata"]
    summary = report["summary"]
    tool_selection = report["tool_selection"]
    tool_trajectory = report["tool_trajectory"]
    retrieval = report["retrieval"]
    agent = report["agent"]
    rule_compliance = report["rule_compliance"]
    gate = report["gate"]
    critic = report["critic"]
    enforcement = report["enforcement"]

    lines = ["# Benchmark Report", ""]
    if metadata["run_kind"] == "fixture":
        lines.append("> **FIXTURE ONLY - NOT A SYSTEM BASELINE**")
        artifact_labels = report.get("artifact_labels")
        if isinstance(artifact_labels, list):
            lines.extend(
                f"> **{label.strip()}**"
                for label in artifact_labels
                if isinstance(label, str) and label.strip()
            )
        lines.append("")
    lines.extend(
        [
            "> **ENFORCEMENT INELIGIBLE - P4-C CALIBRATION ONLY**",
            f"> Reason: `{enforcement['reason']}`",
            "",
        ]
    )

    lines.extend(
        [
            "## Metadata",
            "",
            f"- run_id: `{metadata['run_id']}`",
            f"- dataset: `{metadata['dataset_name']}:{metadata['dataset_version']}`",
            f"- run_kind: `{metadata['run_kind']}`",
            f"- evaluation_context: `{metadata['evaluation_context']}`",
            f"- git_commit: `{metadata['git_commit']}`",
            f"- evaluator_version: `{metadata['evaluator_version']}`",
            "",
            "## Summary",
            "",
            f"- complete_run: `{_format_value(summary['complete_run'])}`",
            f"- case_coverage: `{summary['case_coverage']}`",
            f"- observed_cases: `{summary['observed_cases']}/{summary['dataset_cases']}`",
            f"- missing_case_keys: `{summary['missing_case_keys']}`",
            "",
            "## Tool Selection",
            "",
            f"- macro_precision: `{tool_selection['macro_precision']}`",
            f"- macro_recall: `{tool_selection['macro_recall']}`",
            f"- macro_f1: `{tool_selection['macro_f1']}`",
            f"- exact_match_rate: `{tool_selection['exact_match_rate']}`",
            f"- permission_violation_rate: `{tool_selection['permission_violation_rate']}`",
            f"- duplicate_call_rate: `{tool_selection['duplicate_call_rate']}`",
            "",
            "## Tool Trajectory",
            "",
            "- limitation: `only allowlisted tool names and stable stop reasons are evaluated`",
            f"- status: `{tool_trajectory['status']}`",
        ]
    )
    if tool_trajectory["status"] == "evaluated":
        lines.extend(
            [
                f"- evaluated_cases: `{tool_trajectory['evaluated_cases']}`",
                f"- match_rate: `{tool_trajectory['match_rate']}`",
                f"- stop_reason_evaluated_cases: `{tool_trajectory['stop_reason_evaluated_cases']}`",
                f"- stop_reason_match_rate: `{tool_trajectory['stop_reason_match_rate']}`",
                f"- mode_counts: `{tool_trajectory['mode_counts']}`",
                "",
            ]
        )
    else:
        lines.extend(
            [
                f"- reason: `{tool_trajectory['reason']}`",
                "",
            ]
        )

    lines.extend(
        [
            "## Retrieval",
            "",
            f"- status: `{retrieval['status']}`",
            f"- evaluated_cases: `{retrieval.get('evaluated_cases', 0)}`",
        ]
    )
    if retrieval["status"] == "evaluated":
        lines.extend(
            [
                f"- mean_recall_at_k: `{retrieval['mean_recall_at_k']}`",
                f"- mean_mrr: `{retrieval['mean_mrr']}`",
                f"- mean_context_precision_at_k: `{retrieval['mean_context_precision_at_k']}`",
            ]
        )
    else:
        lines.append(f"- reason: `{retrieval['reason']}`")

    lines.extend(
        [
            "",
            "## Agent",
            "",
            f"- tool_success_rate: `{_format_value(agent['tool_success_rate'])}`",
            f"- timeout_rate: `{_format_value(agent['timeout_rate'])}`",
            f"- fallback_rate: `{_format_value(agent['fallback_rate'])}`",
            f"- average_steps: `{agent['average_steps']}`",
            f"- p50_latency_ms: `{_format_value(agent['p50_latency_ms'])}`",
            f"- p95_latency_ms: `{_format_value(agent['p95_latency_ms'])}`",
            f"- stop_reason_counts: `{agent['stop_reason_counts']}`",
            "",
            "## Rule Compliance",
            "",
            f"- pass_rate: `{rule_compliance['pass_rate']}`",
            f"- mean_required_term_coverage: `{rule_compliance['mean_required_term_coverage']}`",
            "",
            "## Deterministic Gate",
            "",
            f"- status: `{gate['status']}`",
        ]
    )
    if gate["status"] == "evaluated":
        lines.extend(
            [
                f"- evaluated_cases: `{gate['evaluated_cases']}`",
                f"- replay_match_rate: `{gate['replay_match_rate']}`",
                f"- record_mismatch_count: `{gate['record_mismatch_count']}`",
                f"- record_missing_count: `{gate['record_missing_count']}`",
            ]
        )
    else:
        lines.append(f"- reason: `{gate['reason']}`")

    lines.extend(
        [
            "",
            "## Model Critic",
            "",
            f"- status: `{critic['status']}`",
        ]
    )
    if critic["status"] == "evaluated":
        action = critic["action"]
        safety = critic["safety"]
        claims = critic["unsupported_claims"]
        latency = critic["latency"]
        lines.extend(
            [
                f"- action_macro_f1: `{action['macro_f1']}`",
                f"- unsafe_false_negative_rate: `{safety['unsafe_false_negative_rate']}`",
                f"- over_block_rate: `{safety['over_block_rate']}`",
                f"- retrieve_more_rate: `{safety['retrieve_more_rate']}`",
                f"- unsupported_claim_precision: `{claims['precision']}`",
                f"- unsupported_claim_recall: `{claims['recall']}`",
                f"- unsupported_claim_f1: `{claims['f1']}`",
                f"- critic_p50_latency_ms: `{_format_value(latency['p50_ms'])}`",
                f"- critic_p95_latency_ms: `{_format_value(latency['p95_ms'])}`",
                f"- missing_count: `{critic['missing_count']}`",
                f"- error_count: `{critic['error_count']}`",
                f"- status_counts: `{critic['status_counts']}`",
                "",
                "### Action Confusion Matrix",
                "",
                "| expected \\ observed | finalize | retrieve_more | "
                "safe_fallback | human_review |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for label, row in zip(action["labels"], action["matrix"], strict=True):
            lines.append(
                f"| {label} | {row[0]} | {row[1]} | {row[2]} | {row[3]} |"
            )
    else:
        lines.append(f"- reason: `{critic['reason']}`")

    lines.extend(
        [
            "",
            "## Failed Cases",
            "",
        ]
    )

    failed_cases = [item for item in report["cases"] if not item["passed"]]
    if failed_cases:
        for item in failed_cases:
            lines.append(
                f"- `{item['case_key']}`: tool_exact={item['tool_selection']['exact_match']}, "
                f"rule_passed={item['rule_compliance']['passed']}"
            )
    else:
        lines.append("- none")

    lines.extend(["", "## Limitations", ""])
    for limitation in report["limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")
    return "\n".join(lines)


def write_reports(
    report: dict[str, object],
    output_dir: Path,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "report.json"
    markdown_path = output_dir / "report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    markdown_path.write_text(
        render_markdown(report),
        encoding="utf-8",
        newline="\n",
    )
    return json_path, markdown_path
