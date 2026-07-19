from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = PROJECT_ROOT / "evals" / "interview_smoke_v1.json"
CLAIMS_MANIFEST = PROJECT_ROOT / "evals" / "interview_claims_v1.json"

EXIT_PASS = 0
EXIT_INVALID_MANIFEST = 41
EXIT_PYTEST_FAILURE = 42
EXIT_EXECUTION_ERROR = 43


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the deterministic interview failure-domain smoke suite"
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    return parser


def _load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("json_object_required")
    return value


def _known_claim_ids() -> set[str]:
    claims_document = _load_json_object(CLAIMS_MANIFEST)
    claims = claims_document.get("claims")
    if not isinstance(claims, list) or not claims:
        raise ValueError("claims_required")

    claim_ids: set[str] = set()
    for claim in claims:
        if not isinstance(claim, dict):
            raise ValueError("invalid_claim")
        claim_id = claim.get("id")
        if not isinstance(claim_id, str) or not claim_id or claim_id in claim_ids:
            raise ValueError("invalid_claim_id")
        claim_ids.add(claim_id)
    return claim_ids


def _validated_test_path(raw_path: Any) -> str:
    if not isinstance(raw_path, str) or not raw_path:
        raise ValueError("invalid_test_path")

    relative_path = Path(raw_path)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise ValueError("unsafe_test_path")
    if (
        len(relative_path.parts) < 2
        or relative_path.parts[0] != "test"
        or not relative_path.name.startswith("test_")
        or relative_path.suffix != ".py"
    ):
        raise ValueError("invalid_test_path")

    resolved_path = (PROJECT_ROOT / relative_path).resolve()
    try:
        repository_path = resolved_path.relative_to(PROJECT_ROOT)
    except ValueError as exc:
        raise ValueError("unsafe_test_path") from exc
    if not resolved_path.is_file():
        raise ValueError("missing_test_path")
    return repository_path.as_posix()


def load_test_paths(manifest_path: Path) -> list[str]:
    manifest = _load_json_object(manifest_path)
    if manifest.get("schema_version") != "1.0":
        raise ValueError("unsupported_schema")

    scenarios = manifest.get("scenarios")
    if not isinstance(scenarios, list) or not 10 <= len(scenarios) <= 15:
        raise ValueError("invalid_scenario_count")

    known_claim_ids = _known_claim_ids()
    scenario_ids: set[str] = set()
    test_paths: list[str] = []
    seen_paths: set[str] = set()

    for scenario in scenarios:
        if not isinstance(scenario, dict):
            raise ValueError("invalid_scenario")

        scenario_id = scenario.get("id")
        if (
            not isinstance(scenario_id, str)
            or not scenario_id
            or scenario_id in scenario_ids
        ):
            raise ValueError("invalid_scenario_id")
        scenario_ids.add(scenario_id)

        if scenario.get("claim_id") not in known_claim_ids:
            raise ValueError("unknown_claim_id")

        failure_modes = scenario.get("failure_modes")
        if (
            not isinstance(failure_modes, list)
            or not failure_modes
            or any(not isinstance(mode, str) or not mode for mode in failure_modes)
        ):
            raise ValueError("invalid_failure_modes")

        scenario_paths = scenario.get("test_paths")
        if not isinstance(scenario_paths, list) or not scenario_paths:
            raise ValueError("invalid_test_paths")
        for raw_path in scenario_paths:
            path = _validated_test_path(raw_path)
            if path not in seen_paths:
                seen_paths.add(path)
                test_paths.append(path)

    return test_paths


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        test_paths = load_test_paths(args.manifest)
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        print("interview smoke failed: invalid_manifest", file=sys.stderr)
        return EXIT_INVALID_MANIFEST

    command = [sys.executable, "-m", "pytest", *test_paths, "-q"]
    try:
        result = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            check=False,
            shell=False,
        )
    except OSError:
        print("interview smoke failed: execution_error", file=sys.stderr)
        return EXIT_EXECUTION_ERROR

    if result.returncode != 0:
        print("interview smoke failed: pytest_failure", file=sys.stderr)
        return EXIT_PYTEST_FAILURE
    print(f"interview smoke passed: {len(test_paths)} test files")
    return EXIT_PASS


if __name__ == "__main__":
    raise SystemExit(main())
