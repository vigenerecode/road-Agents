from __future__ import annotations

import copy
import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = PROJECT_ROOT / "evals" / "interview_smoke_v1.json"
CLAIMS_PATH = PROJECT_ROOT / "evals" / "interview_claims_v1.json"

REQUIRED_FAILURE_MODES = {
    "active_route_drift",
    "corrupt_state",
    "graph_entry",
    "role_denial",
    "dispatch_denial",
    "timeout",
    "fallback",
    "duplicate_call",
    "max_steps",
    "empty_evidence",
    "critic_timeout",
    "cross_user_memory",
    "sql_bypass",
    "sse_error",
    "trace_canary",
    "log_canary",
}


def _runner():
    return importlib.import_module("scripts.run_interview_smoke")


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_manifest(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / "smoke.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_manifest_covers_claims_failure_domains_and_safe_existing_tests() -> None:
    manifest = _read_json(MANIFEST_PATH)
    known_claim_ids = {
        claim["id"] for claim in _read_json(CLAIMS_PATH)["claims"]
    }
    scenarios = manifest["scenarios"]

    assert manifest["schema_version"] == "1.0"
    assert 10 <= len(scenarios) <= 15
    assert len({scenario["id"] for scenario in scenarios}) == len(scenarios)
    assert {scenario["claim_id"] for scenario in scenarios} == known_claim_ids
    assert REQUIRED_FAILURE_MODES <= {
        mode for scenario in scenarios for mode in scenario["failure_modes"]
    }

    for scenario in scenarios:
        assert scenario["id"]
        assert scenario["claim_id"] in known_claim_ids
        assert scenario["failure_modes"]
        assert scenario["test_paths"]
        for raw_path in scenario["test_paths"]:
            path = Path(raw_path)
            assert not path.is_absolute()
            assert path.parts[0] == "test"
            assert path.name.startswith("test_")
            assert path.suffix == ".py"
            assert (PROJECT_ROOT / path).is_file()


def test_load_manifest_deduplicates_test_paths_in_first_seen_order() -> None:
    runner = _runner()

    paths = runner.load_test_paths(MANIFEST_PATH)

    expected = []
    for scenario in _read_json(MANIFEST_PATH)["scenarios"]:
        for path in scenario["test_paths"]:
            if path not in expected:
                expected.append(path)
    assert paths == expected
    assert len(paths) < sum(
        len(scenario["test_paths"])
        for scenario in _read_json(MANIFEST_PATH)["scenarios"]
    )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda data: data["scenarios"].append(copy.deepcopy(data["scenarios"][0])),
        lambda data: data["scenarios"][0].update(claim_id="claim-unknown"),
        lambda data: data["scenarios"][0].update(test_paths=["../outside.py"]),
        lambda data: data["scenarios"][0].update(test_paths=["test/missing.py"]),
    ],
    ids=("duplicate-id", "unknown-claim", "path-escape", "missing-test"),
)
def test_invalid_manifest_or_path_returns_41_without_execution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutate,
) -> None:
    runner = _runner()
    manifest = _read_json(MANIFEST_PATH)
    mutate(manifest)
    path = _write_manifest(tmp_path, manifest)
    calls = []
    monkeypatch.setattr(runner.subprocess, "run", lambda *args, **kwargs: calls.append(args))

    assert runner.main(["--manifest", str(path)]) == 41
    assert calls == []


def test_main_runs_one_pytest_process_with_shell_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner = _runner()
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)

    assert runner.main(["--manifest", str(MANIFEST_PATH)]) == 0
    assert len(calls) == 1
    command, kwargs = calls[0]
    assert command == [
        runner.sys.executable,
        "-m",
        "pytest",
        *runner.load_test_paths(MANIFEST_PATH),
        "-q",
    ]
    assert kwargs == {
        "cwd": runner.PROJECT_ROOT,
        "check": False,
        "shell": False,
    }


def test_main_maps_pytest_failure_to_42(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = _runner()
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1),
    )

    assert runner.main(["--manifest", str(MANIFEST_PATH)]) == 42


def test_main_maps_execution_error_to_43_without_traceback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runner = _runner()

    def fail_run(*args, **kwargs):
        raise OSError("CANARY_PRIVATE_EXECUTION_DETAIL")

    monkeypatch.setattr(runner.subprocess, "run", fail_run)

    assert runner.main(["--manifest", str(MANIFEST_PATH)]) == 43
    captured = capsys.readouterr()
    assert "CANARY_PRIVATE_EXECUTION_DETAIL" not in captured.out
    assert "CANARY_PRIVATE_EXECUTION_DETAIL" not in captured.err
    assert "Traceback" not in captured.err
