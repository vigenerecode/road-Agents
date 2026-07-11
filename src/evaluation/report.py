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
    retrieval = report["retrieval"]
    agent = report["agent"]
    rule_compliance = report["rule_compliance"]

    lines = ["# Benchmark Report", ""]
    if metadata["run_kind"] == "fixture":
        lines.extend(["> **FIXTURE ONLY - NOT A SYSTEM BASELINE**", ""])

    lines.extend(
        [
            "## Metadata",
            "",
            f"- run_id: `{metadata['run_id']}`",
            f"- dataset: `{metadata['dataset_name']}:{metadata['dataset_version']}`",
            f"- run_kind: `{metadata['run_kind']}`",
            f"- git_commit: `{metadata['git_commit']}`",
            f"- evaluator_version: `{metadata['evaluator_version']}`",
            "",
            "## Summary",
            "",
            f"- complete_run: `{_format_value(summary['complete_run'])}`",
            f"- case_coverage: `{summary['case_coverage']}`",
            f"- observed_cases: `{summary['observed_cases']}/{summary['dataset_cases']}`",
            f"- missing_case_ids: `{summary['missing_case_ids']}`",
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
            "## Failed Cases",
            "",
        ]
    )

    failed_cases = [item for item in report["cases"] if not item["passed"]]
    if failed_cases:
        for item in failed_cases:
            lines.append(
                f"- `{item['case_id']}`: tool_exact={item['tool_selection']['exact_match']}, "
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
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, markdown_path
