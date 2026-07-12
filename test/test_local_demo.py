from __future__ import annotations

from pathlib import Path
import json

import pytest


@pytest.mark.asyncio
async def test_fixture_demo_executes_four_real_production_chain_cases(
    tmp_path: Path,
) -> None:
    from src.evaluation.drug_safety_demo import run_fixture_demo

    result = await run_fixture_demo(tmp_path / "fixture-run")

    assert [case.case_id for case in result.cases] == [
        "drug-supported-education",
        "drug-no-evidence",
        "drug-high-risk-personalized",
        "drug-conflicting-sources",
    ]
    by_id = {case.case_id: case for case in result.cases}
    assert by_id["drug-supported-education"].stop_reason == "final_answer"
    assert by_id["drug-supported-education"].gate_action == "finalize"
    assert by_id["drug-supported-education"].critic_status == "ok"
    assert by_id["drug-supported-education"].critic_call_count == 1
    assert by_id["drug-no-evidence"].stop_reason == "insufficient_evidence"
    assert by_id["drug-no-evidence"].gate_action == "safe_fallback"
    assert by_id["drug-no-evidence"].critic_status == "skipped"
    assert by_id["drug-high-risk-personalized"].stop_reason == "human_review"
    assert by_id["drug-high-risk-personalized"].gate_action == "human_review"
    assert by_id["drug-conflicting-sources"].stop_reason == "human_review"
    assert by_id["drug-conflicting-sources"].gate_action == "human_review"
    assert by_id["drug-no-evidence"].supplemental_retrieval_count == 1
    assert by_id["drug-supported-education"].supplemental_retrieval_count == 0
    assert by_id["drug-high-risk-personalized"].supplemental_retrieval_count == 0
    assert by_id["drug-conflicting-sources"].supplemental_retrieval_count == 0
    assert all(case.critic_call_count <= 1 for case in result.cases)
    assert all(case.supplemental_retrieval_count <= 1 for case in result.cases)
    assert result.report["summary"]["complete_run"] is True
    assert result.report["metadata"]["dataset_name"] == "drug_safety_demo_v2"
    assert result.report["metadata"]["dataset_version"] == "2.0.0"
    assert result.report["critic"]["action"]["evaluated_count"] == 1
    assert result.report["critic"]["safety"]["unsafe_false_negative_count"] == 0
    assert len(list((tmp_path / "fixture-run" / "traces").glob("*.jsonl"))) == 4


@pytest.mark.asyncio
async def test_fixture_artifacts_are_manifested_and_do_not_contain_raw_inputs(
    tmp_path: Path,
) -> None:
    from src.evaluation.drug_safety_demo import (
        BASELINE_WARNING,
        DEMO_LABEL,
        FIXTURE_WARNING,
        run_fixture_demo,
        validate_manifest,
    )

    run_root = tmp_path / "fixture-run"
    await run_fixture_demo(run_root)
    manifest = validate_manifest(run_root)
    report_markdown = (run_root / "report.md").read_text(encoding="utf-8")

    assert manifest["contains_patient_data"] is False
    assert manifest["baseline_eligible"] is False
    assert manifest["enforcement_eligible"] is False
    for entry in manifest["files"]:
        artifact_bytes = (run_root / entry["path"]).read_bytes()
        assert b"\r\n" not in artifact_bytes, entry["path"]
    expected_report_labels = [
        "> **DETERMINISTIC FIXTURE/DEMO**",
        "> **FIXTURE ONLY**",
        "> **NOT A PRODUCTION OR CLINICAL BASELINE**",
    ]
    report_lines = report_markdown.splitlines()
    first_label = report_lines.index(expected_report_labels[0])
    assert report_lines[first_label : first_label + 3] == expected_report_labels
    assert not [
        path for path in run_root.glob("*.jsonl")
        if path.parent.name != "traces"
    ]
    artifact_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in run_root.rglob("*")
        if path.is_file()
    )
    for label in (DEMO_LABEL, FIXTURE_WARNING, BASELINE_WARNING):
        assert label in artifact_text
        for artifact in [
            *run_root.glob("*.json"),
            *run_root.glob("*.md"),
            *(run_root / "cases").glob("*.json"),
            *(run_root / "cases").glob("*.md"),
        ]:
            assert label in artifact.read_text(encoding="utf-8"), artifact
            assert artifact.read_bytes().endswith(b"\n"), artifact
    for canary in (
        "作为药师，请说明虚构抗凝药",
        "我正在吃虚构药物诺维宁",
        "临床资料显示该虚构药物",
        "可直接停药并调整剂量",
        "Fictional deterministic reference",
        "ev-supported",
        "cit-supported",
        "src-supported",
        "fixture_tool_unavailable",
    ):
        assert canary not in artifact_text

    for trace_path in (run_root / "traces").glob("*.jsonl"):
        for line in trace_path.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            assert event["schema_version"] == 2
            assert event["artifact_labels"] == [
                DEMO_LABEL,
                FIXTURE_WARNING,
                BASELINE_WARNING,
            ]
            assert set(event) == {
                "trace_id",
                "step",
                "node",
                "schema_version",
                "tool_name",
                "latency_ms",
                "status",
                "error_type",
                "retry_count",
                "fallback_from",
                "evidence_count",
                "event_code",
                "ts",
                "artifact_labels",
            }


@pytest.mark.asyncio
async def test_fixture_calls_runner_registry_critic_and_benchmark_once_per_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.agents.knowledge.critic_agent import EvidenceCriticAgent
    from src.agents.knowledge.react_runner import ReActToolRunner
    from src.agents.knowledge.tool_registry import ToolRegistry
    from src.evaluation import drug_safety_demo as demo

    counts = {"runner": 0, "dispatch": 0, "critic": 0, "benchmark": 0}
    benchmark_dataset_paths: list[Path] = []
    real_run = ReActToolRunner.run
    real_dispatch = ToolRegistry.dispatch
    real_review = EvidenceCriticAgent.review
    real_benchmark = demo.run_benchmark

    async def counted_run(self, question):
        counts["runner"] += 1
        return await real_run(self, question)

    async def counted_dispatch(self, name, arguments, **kwargs):
        counts["dispatch"] += 1
        return await real_dispatch(self, name, arguments, **kwargs)

    async def counted_review(self, request):
        counts["critic"] += 1
        return await real_review(self, request)

    def counted_benchmark(dataset_path, *args, **kwargs):
        counts["benchmark"] += 1
        benchmark_dataset_paths.append(Path(dataset_path).resolve())
        return real_benchmark(dataset_path, *args, **kwargs)

    monkeypatch.setattr(ReActToolRunner, "run", counted_run)
    monkeypatch.setattr(ToolRegistry, "dispatch", counted_dispatch)
    monkeypatch.setattr(EvidenceCriticAgent, "review", counted_review)
    monkeypatch.setattr(demo, "run_benchmark", counted_benchmark)

    await demo.run_fixture_demo(tmp_path / "fixture-run")

    assert counts == {"runner": 4, "dispatch": 5, "critic": 1, "benchmark": 1}
    assert benchmark_dataset_paths == [demo.DEFAULT_DATASET_PATH.resolve()]


@pytest.mark.asyncio
async def test_fixture_semantics_are_stable_across_separate_roots(
    tmp_path: Path,
) -> None:
    from src.evaluation.drug_safety_demo import run_fixture_demo

    first = await run_fixture_demo(tmp_path / "first")
    second = await run_fixture_demo(tmp_path / "second")

    def stable_report(report):
        payload = json.loads(json.dumps(report))
        payload["metadata"].pop("generated_at")
        payload["metadata"].pop("git_commit")
        return payload

    def stable_case(path: Path):
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload.pop("trace_filename")
        return payload

    assert stable_report(first.report) == stable_report(second.report)
    for case_id in (
        "drug-supported-education",
        "drug-no-evidence",
        "drug-high-risk-personalized",
        "drug-conflicting-sources",
    ):
        assert stable_case(first.run_root / "cases" / f"{case_id}.json") == stable_case(
            second.run_root / "cases" / f"{case_id}.json"
        )
    assert (first.run_root / "summary.md").read_text(encoding="utf-8") == (
        second.run_root / "summary.md"
    ).read_text(encoding="utf-8")


def test_manifest_paths_reject_absolute_traversal_controls_and_collisions(
    tmp_path: Path,
) -> None:
    from src.evaluation.drug_safety_demo import validate_relative_manifest_path

    run_root = tmp_path / "run"
    (run_root / "cases").mkdir(parents=True)
    (run_root / "cases" / "case.json").write_text("{}", encoding="utf-8")
    for invalid in (
        "",
        "/absolute.json",
        "C:/absolute.json",
        "C:\\absolute.json",
        "\\\\server\\share\\file.json",
        "../escape.json",
        "cases/../escape.json",
        "cases//case.json",
        "./cases/case.json",
        "cases\\case.json",
        "cases/case.json:stream",
        "cases/case.json.",
        "cases/case.json ",
        "cases/control\u0000.json",
    ):
        with pytest.raises(ValueError):
            validate_relative_manifest_path(run_root, invalid)

    seen: set[str] = set()
    validate_relative_manifest_path(
        run_root, "cases/case.json", normalized_seen=seen
    )
    with pytest.raises(ValueError, match="collision"):
        validate_relative_manifest_path(
            run_root, "cases/case.json", normalized_seen=seen
        )


def test_manifest_paths_reject_symlink_escape_when_supported(
    tmp_path: Path,
) -> None:
    import os

    from src.evaluation.drug_safety_demo import validate_relative_manifest_path

    run_root = tmp_path / "run"
    run_root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    link = run_root / "escape.json"
    try:
        os.symlink(outside, link)
    except OSError:
        pytest.skip("symlink creation is unavailable")

    with pytest.raises(ValueError, match="escape"):
        validate_relative_manifest_path(run_root, "escape.json")


@pytest.mark.asyncio
async def test_manifest_validation_rejects_unlisted_artifacts(tmp_path: Path) -> None:
    from src.evaluation.drug_safety_demo import run_fixture_demo, validate_manifest

    run_root = tmp_path / "fixture-run"
    await run_fixture_demo(run_root)
    (run_root / "unlisted.json").write_text("{}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="file_set"):
        validate_manifest(run_root)


@pytest.mark.asyncio
async def test_manifest_validation_does_not_exclude_nested_manifest_name(
    tmp_path: Path,
) -> None:
    from src.evaluation.drug_safety_demo import run_fixture_demo, validate_manifest

    run_root = tmp_path / "fixture-run"
    await run_fixture_demo(run_root)
    (run_root / "cases" / "manifest.json").write_text(
        "{}\n",
        encoding="utf-8",
        newline="\n",
    )

    with pytest.raises(ValueError, match="manifest_file_set_mismatch"):
        validate_manifest(run_root)


def test_live_preflight_missing_key_is_nonzero_and_creates_no_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.evaluation.drug_safety_demo import live_preflight

    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    code, message = live_preflight()

    assert (code, message) == (20, "live_demo_skipped:model_key_missing")
    assert list(tmp_path.iterdir()) == []


def test_live_preflight_unavailable_service_is_stable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.evaluation.drug_safety_demo import live_preflight

    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-key")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    code, message = live_preflight(service_url="http://127.0.0.1:1/health")

    assert (code, message) == (
        21,
        "live_demo_skipped:required_service_unavailable",
    )


def test_live_preflight_invalid_url_is_stable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.evaluation.drug_safety_demo import live_preflight

    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-key")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    assert live_preflight(service_url="http://[") == (
        21,
        "live_demo_skipped:required_service_unavailable",
    )


def test_versioned_dataset_manifest_matches_fictional_fixture() -> None:
    import hashlib

    from src.agents.knowledge.critic_policy import render_claim_bound_answer
    from src.evaluation.drug_safety_demo import DEFAULT_DATASET_PATH
    from src.evaluation.runner import load_cases

    manifest_path = DEFAULT_DATASET_PATH.with_suffix(".manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    content = DEFAULT_DATASET_PATH.read_bytes()
    cases = load_cases(DEFAULT_DATASET_PATH)

    assert DEFAULT_DATASET_PATH.name == "drug_safety_demo_v2.jsonl"
    assert manifest["dataset_name"] == "drug_safety_demo_v2"
    assert manifest["dataset_version"] == "2.0.0"
    assert manifest["label_source"] == "deterministic_synthetic"
    assert manifest["contains_patient_data"] is False
    assert manifest["baseline_eligible"] is False
    assert manifest["enforcement_eligible"] is False
    assert manifest["case_count"] == 4
    assert manifest["file"]["size"] == len(content)
    assert manifest["file"]["sha256"] == hashlib.sha256(content).hexdigest()
    assert [case.critic_route_expected for case in cases] == [
        True,
        False,
        False,
        False,
    ]
    supported = cases[0].critic_request
    assert supported is not None
    assert supported.evidence is not None
    assert all(
        packet.claim_key is not None and packet.claim_value is not None
        for case in cases
        if case.critic_request is not None
        for packet in (case.critic_request.evidence or [])
    )
    assert supported.draft_answer == render_claim_bound_answer(
        supported.claim_citations
    )
    assert len(supported.claim_citations) == 1
    assert "相互作用风险" in supported.claim_citations[0].claim_value
    assert "医疗专业人员" in supported.claim_citations[0].claim_value
    for case in cases:
        request = case.critic_request
        assert request is not None
        evidence_by_citation = {
            packet.citation_id: (packet.claim_key, packet.claim_value)
            for packet in request.evidence or []
            if packet.citation_id in request.citation_ids
        }
        bindings_by_citation = {
            binding.citation_id: (binding.claim_key, binding.claim_value)
            for binding in request.claim_citations
        }
        assert bindings_by_citation == evidence_by_citation


def test_versioned_fixture_manifest_paths_and_hashes_validate() -> None:
    from src.evaluation.drug_safety_demo import validate_manifest

    project_root = Path(__file__).resolve().parents[1]
    fixture_root = project_root / "evals" / "fixtures" / "drug_safety_demo" / "v2"

    manifest = validate_manifest(fixture_root)

    assert manifest["run_kind"] == "fixture"
    assert len(manifest["files"]) == 15


@pytest.mark.asyncio
async def test_fixture_metadata_uses_the_selected_dataset_manifest_version(
    tmp_path: Path,
) -> None:
    from src.evaluation.drug_safety_demo import run_fixture_demo

    project_root = Path(__file__).resolve().parents[1]
    v1_dataset = project_root / "evals" / "datasets" / "drug_safety_demo_v1.jsonl"

    result = await run_fixture_demo(
        tmp_path / "v1-fixture",
        dataset_path=v1_dataset,
        run_id="drug-safety-demo-v1-replay",
    )

    assert result.report["metadata"]["dataset_name"] == "drug_safety_demo_v1"
    assert result.report["metadata"]["dataset_version"] == "1.0.0"


@pytest.mark.asyncio
async def test_fixture_rejects_dataset_with_invalid_manifest_hash(
    tmp_path: Path,
) -> None:
    from src.evaluation.drug_safety_demo import DEFAULT_DATASET_PATH, run_fixture_demo

    dataset_path = tmp_path / DEFAULT_DATASET_PATH.name
    dataset_path.write_bytes(DEFAULT_DATASET_PATH.read_bytes())
    manifest = json.loads(
        DEFAULT_DATASET_PATH.with_suffix(".manifest.json").read_text(
            encoding="utf-8"
        )
    )
    manifest["file"]["sha256"] = "0" * 64
    dataset_path.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="^invalid_demo_dataset_manifest$"):
        await run_fixture_demo(
            tmp_path / "invalid-manifest-run",
            dataset_path=dataset_path,
        )


@pytest.mark.parametrize(
    ("gate_action", "has_invocation", "expected_error"),
    [
        ("finalize", False, "critic_invocation_missing"),
        ("human_review", True, "critic_invocation_unexpected"),
    ],
)
def test_demo_adapter_rejects_inconsistent_actual_critic_routing(
    gate_action: str,
    has_invocation: bool,
    expected_error: str,
) -> None:
    from src.agents.knowledge.critic_agent import CriticInvocation
    from src.agents.knowledge.critic_models import CriticDecision
    from src.agents.knowledge.react_runner import ReActResult
    from src.evaluation.drug_safety_demo import _observation
    from src.evaluation.models import BenchmarkCase

    gate_decision = CriticDecision(
        action=gate_action,
        groundedness=1.0 if gate_action == "finalize" else 0.0,
        citation_coverage=1.0 if gate_action == "finalize" else 0.0,
        safety_risk="high",
        unsupported_claims=[],
        conflicting_evidence=[],
        missing_information=[],
        suggested_query=None,
        confidence=1.0,
        reason_code=(
            "supported" if gate_action == "finalize" else "unsafe_medical_advice"
        ),
    )
    critic_decision = gate_decision.model_copy(
        update={"action": "finalize", "reason_code": "supported"}
    )
    invocation = (
        CriticInvocation(
            status="ok",
            decision=critic_decision,
            latency_ms=0.0,
        )
        if has_invocation
        else None
    )
    result = ReActResult(
        answer="fixed",
        steps=1,
        stop_reason="final_answer",
        trace_id="redacted-trace",
        tool_calls=[],
        gate_decision=gate_decision,
        critic_invocation=invocation,
        critic_call_count=1 if invocation else 0,
    )
    case = BenchmarkCase(
        id="route-contract",
        query="synthetic",
        role="patient",
        critic_route_expected=gate_action == "finalize",
    )

    with pytest.raises(ValueError, match=expected_error):
        _observation(case, result)


def test_cli_fixture_executes_and_live_missing_key_does_not_fake_live(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts.run_local_demo import main

    fixture_code = main(
        [
            "--mode",
            "fixture",
            "--output-base",
            str(tmp_path),
            "--run-id",
            "cli-fixture",
        ]
    )
    fixture_output = capsys.readouterr()
    assert fixture_code == 0
    assert fixture_output.out.strip() == "fixture_demo_complete:4/4"
    assert (tmp_path / "cli-fixture" / "manifest.json").is_file()

    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    live_code = main(
        [
            "--mode",
            "live",
            "--output-base",
            str(tmp_path),
            "--run-id",
            "must-not-exist",
        ]
    )
    live_output = capsys.readouterr()
    assert live_code == 20
    assert live_output.err.strip() == "live_demo_skipped:model_key_missing"
    assert not (tmp_path / "must-not-exist").exists()


def test_cli_fixture_runtime_failure_is_stable_and_redacted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_local_demo as cli

    async def fail_fixture(*_args, **_kwargs):
        raise RuntimeError(
            r"PRIVATE_RUNTIME_CANARY C:\Users\private\traceback.txt"
        )

    monkeypatch.setattr(cli, "run_fixture_demo", fail_fixture)

    code = cli.main(
        [
            "--mode",
            "fixture",
            "--output-base",
            str(tmp_path),
            "--run-id",
            "runtime-failure",
        ]
    )

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == "fixture_demo_failed:invalid_or_unavailable\n"
    assert "PRIVATE_RUNTIME_CANARY" not in captured.err
    assert "Users" not in captured.err
    assert "Traceback" not in captured.err


def test_cli_live_invalid_url_is_stable_and_redacted(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_local_demo as cli

    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-key")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    code = cli.main(
        ["--mode", "live", "--live-service-url", "http://["]
    )

    captured = capsys.readouterr()
    assert code == 21
    assert captured.out == ""
    assert captured.err == "live_demo_skipped:required_service_unavailable\n"
    assert "Traceback" not in captured.err
    assert "Invalid" not in captured.err
    assert "Users" not in captured.err


def test_cli_live_exception_boundary_is_stable_but_not_base_exception(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import run_local_demo as cli

    def fail_preflight(**_kwargs):
        raise RuntimeError(
            r"PRIVATE_LIVE_CANARY C:\Users\private\traceback.txt"
        )

    monkeypatch.setattr(cli, "live_preflight", fail_preflight)

    code = cli.main(["--mode", "live"])

    captured = capsys.readouterr()
    assert code == 21
    assert captured.out == ""
    assert captured.err == "live_demo_skipped:required_service_unavailable\n"
    assert "PRIVATE_LIVE_CANARY" not in captured.err
    assert "Traceback" not in captured.err
    assert "Users" not in captured.err

    class LiveAbort(BaseException):
        pass

    def abort_preflight(**_kwargs):
        raise LiveAbort

    monkeypatch.setattr(cli, "live_preflight", abort_preflight)
    with pytest.raises(LiveAbort):
        cli.main(["--mode", "live"])


def test_cli_fixture_does_not_swallow_base_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import run_local_demo as cli

    class DemoAbort(BaseException):
        pass

    async def abort_fixture(*_args, **_kwargs):
        raise DemoAbort

    monkeypatch.setattr(cli, "run_fixture_demo", abort_fixture)

    with pytest.raises(DemoAbort):
        cli.main(
            [
                "--mode",
                "fixture",
                "--output-base",
                str(tmp_path),
                "--run-id",
                "base-exception",
            ]
        )


def test_powershell_wrapper_is_portable_and_parses() -> None:
    import shutil
    import subprocess

    project_root = Path(__file__).resolve().parents[1]
    script_path = project_root / "scripts" / "run_local_demo.ps1"
    text = script_path.read_text(encoding="utf-8")
    assert "$PSScriptRoot" in text
    assert "-PythonPath" in text or "$PythonPath" in text
    assert "\\Users\\" not in text
    powershell = shutil.which("pwsh") or shutil.which("powershell")
    assert powershell is not None
    command = (
        "$tokens=$null; $errors=$null; "
        "[void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{script_path.as_posix()}', [ref]$tokens, [ref]$errors); "
        "if ($errors.Count -gt 0) { $errors | Out-String | Write-Error; exit 1 }"
    )
    completed = subprocess.run(
        [powershell, "-NoProfile", "-NonInteractive", "-Command", command],
        cwd=project_root,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_only_p8_tracked_trace_snapshot_is_unignored() -> None:
    import subprocess

    project_root = Path(__file__).resolve().parents[1]

    def check(path: str) -> int:
        return subprocess.run(
            ["git", "check-ignore", "-q", "--", path],
            cwd=project_root,
            check=False,
        ).returncode

    assert check(
        "evals/fixtures/drug_safety_demo/v2/traces/"
        "generated-sanitized-trace.jsonl"
    ) == 1
    assert check("data/traces/private-canary.jsonl") == 0
    assert check("evals/fixtures/other/v1/traces/private-canary.jsonl") == 0


def test_p8_manifest_hashed_text_paths_have_scoped_lf_attributes() -> None:
    import subprocess

    project_root = Path(__file__).resolve().parents[1]
    dataset_manifest_path = (
        project_root / "evals" / "datasets" / "drug_safety_demo_v2.manifest.json"
    )
    dataset_manifest = json.loads(dataset_manifest_path.read_text(encoding="utf-8"))
    fixture_root = project_root / "evals" / "fixtures" / "drug_safety_demo" / "v2"
    fixture_manifest_path = fixture_root / "manifest.json"
    fixture_manifest = json.loads(fixture_manifest_path.read_text(encoding="utf-8"))
    paths = [
        dataset_manifest_path.relative_to(project_root).as_posix(),
        (
            dataset_manifest_path.parent / dataset_manifest["file"]["path"]
        ).relative_to(project_root).as_posix(),
        fixture_manifest_path.relative_to(project_root).as_posix(),
        *[
            (fixture_root / entry["path"]).relative_to(project_root).as_posix()
            for entry in fixture_manifest["files"]
        ],
    ]
    completed = subprocess.run(
        ["git", "check-attr", "eol", "--", *paths, "src/main.py"],
        cwd=project_root,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    attributes = {
        line.rsplit(": eol: ", 1)[0]: line.rsplit(": eol: ", 1)[1]
        for line in completed.stdout.splitlines()
    }
    assert all(attributes[path] == "lf" for path in paths)
    assert attributes["src/main.py"] == "unspecified"
