from __future__ import annotations

import argparse
import asyncio
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.evaluation.drug_safety_demo import live_preflight, run_fixture_demo


_RUN_ID = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,126}[A-Za-z0-9])?$"
)


def _git_commit() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return result.stdout.strip() or "unknown"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the bounded local drug-safety demo"
    )
    parser.add_argument("--mode", choices=("fixture", "live"), default="fixture")
    parser.add_argument(
        "--output-base", type=Path, default=PROJECT_ROOT / "data" / "demo-runs"
    )
    parser.add_argument("--run-id")
    parser.add_argument("--live-service-url")
    return parser


def _run_root(output_base: Path, run_id: str) -> Path:
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError("invalid_run_id")
    base = output_base.resolve()
    candidate = (base / run_id).resolve()
    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise ValueError("invalid_run_root") from exc
    return candidate


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    run_id = args.run_id or datetime.now(timezone.utc).strftime(
        "drug-safety-demo-%Y%m%d-%H%M%S"
    )

    if args.mode == "live":
        try:
            code, message = live_preflight(service_url=args.live_service_url)
        except Exception:
            code = 21
            message = "live_demo_skipped:required_service_unavailable"
        print(message, file=sys.stderr)
        return code

    try:
        result = asyncio.run(
            run_fixture_demo(
                _run_root(args.output_base, run_id),
                run_id=run_id,
                git_commit=_git_commit(),
            )
        )
    except Exception:
        print("fixture_demo_failed:invalid_or_unavailable", file=sys.stderr)
        return 1

    passed = sum(case.passed for case in result.cases)
    print(f"fixture_demo_complete:{passed}/{len(result.cases)}")
    return 0 if passed == len(result.cases) else 2


if __name__ == "__main__":
    raise SystemExit(main())
