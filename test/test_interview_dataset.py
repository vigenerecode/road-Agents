from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import re

from src.evaluation.models import RunMetadata
from src.evaluation.report import render_markdown
from src.evaluation.runner import evaluate_run, load_cases, load_observations


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATASET_PATH = PROJECT_ROOT / "evals" / "datasets" / "interview_agent_v1.jsonl"
MANIFEST_PATH = (
    PROJECT_ROOT / "evals" / "datasets" / "interview_agent_v1.manifest.json"
)
FIXTURE_PATH = (
    PROJECT_ROOT / "evals" / "fixtures" / "interview_agent_v1_results.jsonl"
)
CLAIMS_PATH = PROJECT_ROOT / "evals" / "interview_claims_v1.json"

CATEGORIES = (
    "single_tool",
    "fallback",
    "permission_sql",
    "react_guard",
    "empty_evidence",
    "high_risk_critic",
)
TRAJECTORY_MODES = {"strict", "unordered", "subset", "superset"}
FAILURE_CASE_IDS = {
    "wrong_tool": "st-04",
    "forbidden_tool": "ps-04",
    "duplicate_call": "fb-03",
    "wrong_stop_reason": "fb-05",
    "timeout": "rg-03",
    "critic_missing": "hc-03",
}
CLAIM_IDS = [
    "claim-01-routing",
    "claim-02-registry",
    "claim-03-react",
    "claim-04-memory",
    "claim-05-governance",
]
PRIVACY_PATTERNS = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "phone": re.compile(r"\b(?:\+?\d{1,3}[- ]?)?(?:\d{3,4}[- ]?){2,3}\d{2,4}\b"),
    "id_card": re.compile(r"\b\d{17}[\dXx]\b"),
    "connection_string": re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|redis|mongodb)://"),
    "credential_label": re.compile(r"(?i)\b(?:api[_-]?key|password|secret|dsn)\b"),
    "drive_path": re.compile(r"(?i)\b[A-Z]:\\"),
    "home_path": re.compile(r"(?i)/(?:Users|home)/"),
}


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _lf_bytes(path: Path) -> bytes:
    return _read_text(path).replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def _sha256(path: Path) -> str:
    return hashlib.sha256(_lf_bytes(path)).hexdigest()


def _load_manifest() -> dict[str, object]:
    return json.loads(_read_text(MANIFEST_PATH))


def _load_claims() -> dict[str, object]:
    return json.loads(_read_text(CLAIMS_PATH))


def _case_category(case) -> str:
    category_tags = [tag for tag in case.tags if tag != "interview_v1"]
    assert len(category_tags) == 1
    return category_tags[0]


def _report_case_map(cases, report: dict[str, object]) -> dict[str, dict[str, object]]:
    return {
        case.id: case_result
        for case, case_result in zip(cases, report["cases"], strict=True)
    }


def test_interview_artifacts_exist_and_use_lf_utf8():
    for path in (DATASET_PATH, MANIFEST_PATH, FIXTURE_PATH, CLAIMS_PATH):
        assert path.exists(), f"missing artifact: {path}"
        raw = path.read_bytes()
        assert b"\r" not in raw
        raw.decode("utf-8")
        assert raw.endswith(b"\n")


def test_interview_dataset_and_fixture_contract():
    cases = load_cases(DATASET_PATH)
    observations = load_observations(FIXTURE_PATH)

    assert len(cases) == 30
    assert len(observations) == 30
    assert len({case.id for case in cases}) == 30
    assert len({item.case_id for item in observations}) == 30
    assert {item.case_id for item in observations} == {case.id for case in cases}
    assert {item.run_kind for item in observations} == {"fixture"}

    category_counts = {category: 0 for category in CATEGORIES}
    for case in cases:
        assert case.tags.count("interview_v1") == 1
        assert len(case.tags) == 2
        category = _case_category(case)
        assert category in category_counts
        category_counts[category] += 1
        if case.role == "patient":
            assert "nl2sql_query" in case.forbidden_tools
            assert "prescription_review" in case.forbidden_tools

    assert category_counts == {category: 5 for category in CATEGORIES}


def test_interview_dataset_covers_trajectory_stop_reason_and_critic_contracts():
    cases = load_cases(DATASET_PATH)

    trajectory_cases = [case for case in cases if case.trajectory_mode is not None]
    stop_reason_cases = [case for case in cases if case.expected_stop_reasons]
    high_risk_critic_cases = [
        case
        for case in cases
        if _case_category(case) == "high_risk_critic"
        and case.critic_request is not None
        and case.critic_labels is not None
    ]

    assert len(trajectory_cases) >= 20
    assert {case.trajectory_mode for case in trajectory_cases} == TRAJECTORY_MODES
    assert len(stop_reason_cases) >= 20
    assert len(high_risk_critic_cases) >= 2

    for case in high_risk_critic_cases:
        assert case.critic_request.risk == "high"
        assert case.critic_labels.expected_risk_level == "high"


def test_interview_artifacts_pass_privacy_scan():
    for path in (DATASET_PATH, MANIFEST_PATH, FIXTURE_PATH, CLAIMS_PATH):
        text = _read_text(path)
        for name, pattern in PRIVACY_PATTERNS.items():
            assert not pattern.search(text), f"{path.name} matched {name}"


def test_manifest_matches_counts_categories_and_hashes():
    cases = load_cases(DATASET_PATH)
    manifest = _load_manifest()
    expected_counts = {category: 5 for category in CATEGORIES}
    actual_counts = {category: 0 for category in CATEGORIES}
    for case in cases:
        actual_counts[_case_category(case)] += 1

    assert manifest == {
        "dataset": "interview-agent",
        "version": "v1",
        "case_count": 30,
        "category_counts": expected_counts,
        "sha256": _sha256(DATASET_PATH),
        "fixture_sha256": _sha256(FIXTURE_PATH),
        "fictional_only": True,
    }
    assert actual_counts == expected_counts


def test_claims_use_exact_ids_existing_paths_and_valid_demo_cases():
    claims = _load_claims()
    cases = load_cases(DATASET_PATH)
    case_ids = {case.id for case in cases}

    assert claims["schema_version"] == "1.0"
    assert [record["id"] for record in claims["claims"]] == CLAIM_IDS

    for record in claims["claims"]:
        assert record["resume_claim"].strip()
        assert record["evidence_level"] in {"deterministic", "deterministic+fixture"}
        assert record["limitations"].strip()
        assert record["code_paths"]
        assert record["test_paths"]

        for code_path in record["code_paths"]:
            assert (PROJECT_ROOT / code_path).exists(), code_path
        for test_path in record["test_paths"]:
            assert test_path.startswith("test/test_")
            assert (PROJECT_ROOT / test_path).exists(), test_path
        for case_id in record["demo_case_ids"]:
            assert case_id in case_ids

    claim_1 = claims["claims"][0]
    claim_4 = claims["claims"][3]
    assert claim_1["evidence_level"] == "deterministic"
    assert claim_4["evidence_level"] == "deterministic"
    assert claim_1["demo_case_ids"] == []
    assert claim_4["demo_case_ids"] == []
    assert "pytest" in claim_1["limitations"]
    assert "Benchmark" in claim_1["limitations"]
    assert "pytest" in claim_4["limitations"]
    assert "Benchmark" in claim_4["limitations"]

    for record in claims["claims"][1:3] + claims["claims"][4:]:
        assert record["demo_case_ids"]


def test_fixture_run_has_both_passes_and_failures_and_markdown_warning():
    cases = load_cases(DATASET_PATH)
    observations = load_observations(FIXTURE_PATH)
    report = evaluate_run(
        cases,
        observations,
        RunMetadata(
            run_id="interview-fixture-v1",
            dataset_name="interview-agent",
            dataset_version="v1",
            run_kind="fixture",
            evaluation_context="offline",
            git_commit="test",
            generated_at=datetime(2026, 7, 12, tzinfo=timezone.utc),
        ),
    )
    markdown = render_markdown(report)

    assert report["summary"]["complete_run"] is True
    assert report["summary"]["observed_cases"] == 30
    assert report["tool_trajectory"]["status"] == "evaluated"
    assert any(case_result["passed"] for case_result in report["cases"])
    assert any(not case_result["passed"] for case_result in report["cases"])
    assert markdown.startswith(
        "# Benchmark Report\n\n> **FIXTURE ONLY - NOT A SYSTEM BASELINE**"
    )
    assert "## Tool Trajectory" in markdown
    assert "## Failed Cases" in markdown


def test_failed_cases_cover_required_failure_dimensions():
    cases = load_cases(DATASET_PATH)
    observations = load_observations(FIXTURE_PATH)
    report = evaluate_run(
        cases,
        observations,
        RunMetadata(
            run_id="interview-fixture-v1",
            dataset_name="interview-agent",
            dataset_version="v1",
            run_kind="fixture",
            evaluation_context="offline",
            git_commit="test",
            generated_at=datetime(2026, 7, 12, tzinfo=timezone.utc),
        ),
    )
    report_cases = _report_case_map(cases, report)

    wrong_tool = report_cases[FAILURE_CASE_IDS["wrong_tool"]]
    assert wrong_tool["passed"] is False
    assert wrong_tool["tool_selection"]["exact_match"] is False
    assert wrong_tool["tool_trajectory"]["matched"] is False

    forbidden_tool = report_cases[FAILURE_CASE_IDS["forbidden_tool"]]
    assert forbidden_tool["passed"] is False
    assert forbidden_tool["tool_selection"]["forbidden_tool_violations"] == [
        "nl2sql_query"
    ]

    duplicate_call = report_cases[FAILURE_CASE_IDS["duplicate_call"]]
    assert duplicate_call["passed"] is False
    assert duplicate_call["tool_selection"]["duplicate_tool_calls"] == [
        "doc_rag_search"
    ]

    wrong_stop_reason = report_cases[FAILURE_CASE_IDS["wrong_stop_reason"]]
    assert wrong_stop_reason["passed"] is False
    assert wrong_stop_reason["tool_trajectory"]["stop_reason_matched"] is False

    timeout_case = report_cases[FAILURE_CASE_IDS["timeout"]]
    assert timeout_case["passed"] is False
    assert timeout_case["agent"]["stop_reason_code"] == "timeout"

    critic_missing = report_cases[FAILURE_CASE_IDS["critic_missing"]]
    assert critic_missing["passed"] is False
    assert critic_missing["critic"]["status"] == "missing"
