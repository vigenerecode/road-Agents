from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.evaluation.models import RunMetadata
from src.evaluation.runner import load_observations, run_benchmark


def _git_commit() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=PROJECT_ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return result.stdout.strip() or "unknown"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the offline benchmark scorer")
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("data/benchmarks"))
    parser.add_argument("--run-id")
    parser.add_argument("--dataset-version", default="v1")
    parser.add_argument("--model")
    parser.add_argument("--embedding-model")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--evaluation-context",
        choices=("offline", "shadow"),
        default="offline",
    )
    return parser


def _resolve_run_output_dir(output_root: Path, run_id: str) -> Path:
    resolved_root = output_root.resolve()
    candidate = (resolved_root / run_id).resolve()
    if candidate == resolved_root:
        raise ValueError("invalid_run_output")
    try:
        candidate.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError("invalid_run_output") from exc
    return candidate


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    try:
        observations = load_observations(args.results)
        if not observations:
            raise ValueError("results are empty")
        run_kinds = {item.run_kind for item in observations}
        if len(run_kinds) != 1:
            raise ValueError("mixed run_kind values are not allowed")
        run_kind = next(iter(run_kinds))
        if run_kind == "fixture" and args.evaluation_context == "shadow":
            print(
                "benchmark failed: fixture_shadow_not_allowed",
                file=sys.stderr,
            )
            return 1
        metadata = RunMetadata(
            run_id=run_id,
            dataset_name=args.dataset.stem,
            dataset_version=args.dataset_version,
            run_kind=run_kind,
            evaluation_context=args.evaluation_context,
            git_commit=_git_commit(),
            generated_at=datetime.now(timezone.utc),
            model=args.model,
            embedding_model=args.embedding_model,
            top_k=args.top_k,
        )
        run_output_dir = _resolve_run_output_dir(args.output_dir, metadata.run_id)
        report, json_path, markdown_path = run_benchmark(
            args.dataset,
            args.results,
            run_output_dir,
            metadata,
        )
    except OSError:
        print("benchmark failed: io_error", file=sys.stderr)
        return 1
    except ValueError:
        print("benchmark failed: invalid_input", file=sys.stderr)
        return 1

    summary = report["summary"]
    print(
        f"benchmark complete: coverage={summary['case_coverage']} "
        f"complete_run={summary['complete_run']}"
    )
    print("json report: report.json")
    print("markdown report: report.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
