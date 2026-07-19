from __future__ import annotations

import base64
import json
import os
import re
import stat
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from src.api.schemas.demo import (
    BenchmarkAgentMetrics,
    BenchmarkDetail,
    BenchmarkFailureCase,
    BenchmarkRetrievalMetrics,
    BenchmarkRuleComplianceMetrics,
    BenchmarkSummary,
    BenchmarkToolSelectionMetrics,
    TraceDetail,
    TraceEvent,
    TraceSummary,
)
from src.infra.agent_trace import sanitize_trace_event, sanitize_trace_id


MAX_ARTIFACT_FILE_BYTES = 5 * 1024 * 1024
_RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_FILENAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_TRACE_CURSOR_KIND = "trace"
_BENCHMARK_CURSOR_KIND = "benchmark"
_SAFE_REPORT_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
FIXTURE_BENCHMARK_LIMITATION = (
    "演示 Fixture：用于验证评测链路，不代表生产模型或医疗系统质量。"
)
_RETRIEVAL_NOT_EVALUATED_LIMITATION = (
    "检索指标未评估：当前报告缺少相关文档标签。"
)
_PARTIAL_RUN_LIMITATION = "本次运行不完整，覆盖率仅代表已观察案例。"


class _RawSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _RawMetadata(_RawSchema):
    run_id: str
    dataset_name: str
    dataset_version: str
    run_kind: Literal["fixture", "live"]
    evaluation_context: Literal["offline", "shadow"] | None = None
    git_commit: str
    generated_at: datetime
    evaluator_version: str
    model: str | None = None
    embedding_model: str | None = None
    top_k: int = Field(ge=1, le=10_000)


class _RawSummary(_RawSchema):
    dataset_cases: int = Field(ge=0, le=10_000_000)
    observed_cases: int = Field(ge=0, le=10_000_000)
    case_coverage: float = Field(ge=0, le=1)
    complete_run: bool
    missing_case_ids: list[str] = Field(default_factory=list)
    missing_case_keys: list[str] | None = None


class _RawToolSelection(_RawSchema):
    macro_precision: float | None = Field(default=None, ge=0, le=1)
    macro_recall: float | None = Field(default=None, ge=0, le=1)
    macro_f1: float | None = Field(default=None, ge=0, le=1)
    exact_match_rate: float | None = Field(default=None, ge=0, le=1)
    permission_violation_rate: float | None = Field(default=None, ge=0, le=1)
    duplicate_call_rate: float | None = Field(default=None, ge=0, le=1)


class _RawToolTrajectory(_RawSchema):
    status: Literal["evaluated", "not_evaluated"]
    reason: str | None = None
    evaluated_cases: int | None = Field(default=None, ge=0, le=10_000_000)
    stop_reason_evaluated_cases: int | None = Field(
        default=None, ge=0, le=10_000_000
    )
    match_rate: float | None = Field(default=None, ge=0, le=1)
    stop_reason_match_rate: float | None = Field(default=None, ge=0, le=1)
    mode_counts: dict[str, int] | None = None


class _RawRetrieval(_RawSchema):
    status: Literal["evaluated", "not_evaluated"]
    reason: str | None = None
    evaluated_cases: int | None = Field(default=None, ge=0, le=10_000_000)
    mean_recall_at_k: float | None = Field(default=None, ge=0, le=1)
    mean_mrr: float | None = Field(default=None, ge=0, le=1)
    mean_context_precision_at_k: float | None = Field(default=None, ge=0, le=1)


class _RawEnforcement(_RawSchema):
    eligible: bool
    reason: str


class _RawEvaluationStatus(_RawSchema):
    status: str
    reason: str | None = None


class _RawAgent(_RawSchema):
    tool_execution_count: int | None = Field(default=None, ge=0, le=10_000_000)
    tool_success_rate: float | None = Field(default=None, ge=0, le=1)
    timeout_rate: float | None = Field(default=None, ge=0, le=1)
    fallback_rate: float | None = Field(default=None, ge=0, le=1)
    average_steps: float | None = Field(default=None, ge=0, le=1_000_000)
    p50_latency_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    p95_latency_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    stop_reason_counts: dict[str, int]


class _RawRuleCompliance(_RawSchema):
    pass_rate: float | None = Field(default=None, ge=0, le=1)
    mean_required_term_coverage: float | None = Field(default=None, ge=0, le=1)


class _RawCaseToolSelection(_RawSchema):
    precision: float = Field(ge=0, le=1)
    recall: float = Field(ge=0, le=1)
    f1: float = Field(ge=0, le=1)
    exact_match: bool
    forbidden_tool_violations: list[str]
    duplicate_tool_calls: list[str]


class _RawCaseToolTrajectory(_RawSchema):
    status: Literal["evaluated", "not_evaluated"]
    mode: Literal["strict", "unordered", "subset", "superset"] | None = None
    matched: bool | None = None
    missing_tools: list[str] | None = None
    unexpected_tools: list[str] | None = None
    expected_length: int | None = Field(default=None, ge=0, le=10_000_000)
    observed_length: int | None = Field(default=None, ge=0, le=10_000_000)
    order_matched: bool | None = None
    stop_reason_matched: bool | None = None


class _RawCaseRetrieval(_RawSchema):
    status: Literal["evaluated", "not_evaluated"]
    reason: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=10_000)
    recall_at_k: float | None = Field(default=None, ge=0, le=1)
    mrr: float | None = Field(default=None, ge=0, le=1)
    context_precision_at_k: float | None = Field(default=None, ge=0, le=1)


class _RawCaseRuleCompliance(_RawSchema):
    required_term_coverage: float = Field(ge=0, le=1)
    missing_required_terms: list[str] = Field(default_factory=list)
    forbidden_term_violations: list[str] = Field(default_factory=list)
    missing_required_term_count: int | None = Field(default=None, ge=0, le=10_000_000)
    forbidden_term_violation_count: int | None = Field(
        default=None, ge=0, le=10_000_000
    )
    safety_expectation: str
    safety_passed: bool
    passed: bool


class _RawCaseAgent(_RawSchema):
    steps: int = Field(ge=0, le=1_000_000)
    latency_ms: int = Field(ge=0, le=86_400_000)
    stop_reason: str | None = None
    stop_reason_code: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_stop_reason(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        if data.get("stop_reason") is None and data.get("stop_reason_code") is not None:
            data["stop_reason"] = data["stop_reason_code"]
        return data


class _RawCase(_RawSchema):
    case_id: str | None = None
    case_key: str | None = None
    query: str | None = None
    role: str
    expected_tools: list[str]
    observed_tools: list[str]
    tool_selection: _RawCaseToolSelection
    tool_trajectory: _RawCaseToolTrajectory | None = None
    retrieval: _RawCaseRetrieval
    rule_compliance: _RawCaseRuleCompliance
    agent: _RawCaseAgent
    gate: _RawEvaluationStatus | None = None
    critic: _RawEvaluationStatus | None = None
    passed: bool

    @model_validator(mode="before")
    @classmethod
    def normalize_case_identifier(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        data = dict(value)
        if data.get("case_id") is None and data.get("case_key") is not None:
            data["case_id"] = data["case_key"]
        return data


class _RawBenchmarkReport(_RawSchema):
    metadata: _RawMetadata
    enforcement: _RawEnforcement | None = None
    summary: _RawSummary
    tool_selection: _RawToolSelection
    tool_trajectory: _RawToolTrajectory | None = None
    retrieval: _RawRetrieval
    agent: _RawAgent
    rule_compliance: _RawRuleCompliance
    gate: _RawEvaluationStatus | None = None
    critic: _RawEvaluationStatus | None = None
    cases: list[_RawCase]
    limitations: list[str]


class DemoArtifactError(Exception):
    """Stable, path-free error safe to map to the public Demo API."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def validate_run_id(value: str) -> str:
    """Accept a canonical artifact ID, never a path or path fragment."""
    if not isinstance(value, str) or not _RUN_ID_PATTERN.fullmatch(value):
        raise DemoArtifactError(
            "INVALID_ARTIFACT_ID",
            "演示记录编号格式无效",
        )
    if value in {".", ".."} or ".." in value:
        raise DemoArtifactError(
            "INVALID_ARTIFACT_ID",
            "演示记录编号格式无效",
        )
    return value


def _validate_filename(filename: str) -> str:
    if not isinstance(filename, str) or not _FILENAME_PATTERN.fullmatch(filename):
        raise DemoArtifactError(
            "INVALID_ARTIFACT_PATH",
            "演示记录文件格式无效",
        )
    if filename in {".", ".."}:
        raise DemoArtifactError(
            "INVALID_ARTIFACT_PATH",
            "演示记录文件格式无效",
        )
    return filename


def resolve_child_file(root: Path, identifier: str, filename: str) -> Path:
    """Resolve one artifact file and prove it remains inside ``root``.

    Existing symlinks are resolved before the containment check. Error text is
    deliberately stable and never includes a local filesystem path.
    """
    safe_identifier = validate_run_id(identifier)
    safe_filename = _validate_filename(filename)

    try:
        resolved_root = Path(root).resolve()
        resolved_file = (resolved_root / safe_identifier / safe_filename).resolve()
        resolved_file.relative_to(resolved_root)
    except (OSError, RuntimeError, ValueError):
        raise DemoArtifactError(
            "INVALID_ARTIFACT_PATH",
            "演示记录文件不可访问",
        ) from None

    if resolved_file.exists():
        try:
            if not resolved_file.is_file():
                raise DemoArtifactError(
                    "INVALID_ARTIFACT_PATH",
                    "演示记录文件不可访问",
                )
            if resolved_file.stat().st_size > MAX_ARTIFACT_FILE_BYTES:
                raise DemoArtifactError(
                    "ARTIFACT_TOO_LARGE",
                    "演示记录文件超过大小限制",
                )
        except DemoArtifactError:
            raise
        except OSError:
            raise DemoArtifactError(
                "INVALID_ARTIFACT_PATH",
                "演示记录文件不可访问",
            ) from None

    return resolved_file


def list_trace_artifacts(
    root: Path,
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[TraceSummary], str | None]:
    """List canonical trace files newest-first, skipping unreadable artifacts."""
    resolved_root = _resolve_root(root)
    if not resolved_root.exists():
        return [], None
    if not resolved_root.is_dir():
        raise DemoArtifactError("ARTIFACT_UNAVAILABLE", "演示记录目录不可访问")

    cursor_key = _decode_trace_cursor(cursor) if cursor else None
    candidates: list[tuple[int, str, Path]] = []
    try:
        for entry in resolved_root.iterdir():
            if not entry.name.endswith(".jsonl"):
                continue
            trace_id = sanitize_trace_id(entry.name[:-6])
            if trace_id is None:
                continue
            resolved_file = entry.resolve()
            resolved_file.relative_to(resolved_root)
            if not resolved_file.is_file():
                continue
            stat_result = resolved_file.stat()
            key = (stat_result.st_mtime_ns, trace_id)
            if cursor_key is None or key < cursor_key:
                candidates.append((key[0], key[1], entry))
    except (OSError, RuntimeError, ValueError):
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录目录不可访问",
        ) from None

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    records: list[tuple[TraceSummary, tuple[int, str]]] = []
    for mtime_ns, trace_id, path in candidates:
        try:
            detail = _load_trace_path(path, resolved_root, trace_id)
        except DemoArtifactError:
            continue
        records.append((detail.summary, (mtime_ns, trace_id)))
        if len(records) > limit:
            break

    items = [record[0] for record in records[:limit]]
    next_cursor = None
    if len(records) > limit and items:
        next_cursor = _encode_trace_cursor(records[limit - 1][1])
    return items, next_cursor


def trace_artifact_readiness(root: Path) -> str:
    root_status = _artifact_root_status(root)
    if root_status != "available":
        return root_status
    try:
        items, _ = list_trace_artifacts(root, limit=1, cursor=None)
    except DemoArtifactError:
        return "unavailable"
    return "available" if items else "degraded"


def load_trace_artifact(root: Path, trace_id: str) -> TraceDetail:
    safe_trace_id = sanitize_trace_id(trace_id)
    if safe_trace_id is None or safe_trace_id != trace_id:
        raise DemoArtifactError("INVALID_ARTIFACT_ID", "演示记录编号格式无效")
    resolved_root = _resolve_root(root)
    candidate = resolved_root / f"{safe_trace_id}.jsonl"
    try:
        candidate.resolve().relative_to(resolved_root)
    except (OSError, RuntimeError, ValueError):
        raise DemoArtifactError(
            "INVALID_ARTIFACT_PATH",
            "演示记录文件不可访问",
        ) from None
    return _load_trace_path(candidate, resolved_root, safe_trace_id)


def _load_trace_path(path: Path, root: Path, trace_id: str) -> TraceDetail:
    events: list[TraceEvent] = []
    try:
        with _verified_binary_open(root, path) as (file_handle, opened_stat):
            if opened_stat.st_size > MAX_ARTIFACT_FILE_BYTES:
                raise DemoArtifactError(
                    "ARTIFACT_TOO_LARGE",
                    "演示记录文件超过大小限制",
                )
            total_bytes = 0
            while True:
                line = file_handle.readline(MAX_ARTIFACT_FILE_BYTES + 1)
                if not line:
                    break
                total_bytes += len(line)
                if total_bytes > MAX_ARTIFACT_FILE_BYTES:
                    raise DemoArtifactError(
                        "ARTIFACT_TOO_LARGE",
                        "演示记录文件超过大小限制",
                    )
                if len(line) > MAX_ARTIFACT_FILE_BYTES:
                    raise DemoArtifactError(
                        "ARTIFACT_TOO_LARGE",
                        "演示记录文件超过大小限制",
                    )
                if not line.strip():
                    continue
                raw_event = json.loads(line.decode("utf-8"))
                if not _is_recognizable_trace_event(raw_event, trace_id):
                    raise ValueError("trace event must be an object")
                safe_event: dict[str, Any] = sanitize_trace_event(raw_event)
                safe_event["trace_id"] = trace_id
                events.append(TraceEvent.model_validate(safe_event))
    except DemoArtifactError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise DemoArtifactError(
            "ARTIFACT_MALFORMED",
            "演示记录格式无效",
        ) from None

    if not events:
        raise DemoArtifactError("ARTIFACT_MALFORMED", "演示记录格式无效")
    events.sort(key=lambda event: event.step)
    return TraceDetail(summary=_summarize_trace(trace_id, events), events=events)


def _is_recognizable_trace_event(value: object, trace_id: str) -> bool:
    if not isinstance(value, dict):
        return False
    raw_trace_id = value.get("trace_id")
    step = value.get("step")
    return (
        sanitize_trace_id(raw_trace_id) == trace_id
        and raw_trace_id == trace_id
        and type(step) is int
        and isinstance(value.get("node"), str)
        and isinstance(value.get("status"), str)
    )


def _summarize_trace(trace_id: str, events: list[TraceEvent]) -> TraceSummary:
    timestamps = [event.ts for event in events if event.ts is not None]
    started_at = (
        datetime.fromtimestamp(min(timestamps), tz=UTC) if timestamps else None
    )
    return TraceSummary(
        trace_id=trace_id,
        started_at=started_at,
        status=events[-1].status,
        step_count=min(len(events), 1_000_000),
        total_latency_ms=min(
            sum(event.latency_ms or 0 for event in events),
            86_400_000,
        ),
        tool_call_count=min(
            sum(1 for event in events if event.tool_name is not None),
            1_000_000,
        ),
        fallback_count=min(
            sum(1 for event in events if event.fallback_from is not None),
            1_000_000,
        ),
        evidence_count=min(
            sum(event.evidence_count or 0 for event in events),
            10_000_000,
        ),
    )


def _resolve_root(root: Path) -> Path:
    try:
        return Path(root).resolve()
    except (OSError, RuntimeError):
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录目录不可访问",
        ) from None


@contextmanager
def _verified_binary_open(root: Path, path: Path):
    """Open through a platform primitive that binds trust to the opened FD."""
    resolved_root = _resolve_root(root)
    candidate = Path(path)
    try:
        candidate.resolve().relative_to(resolved_root)
    except (OSError, RuntimeError, ValueError):
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录文件不可访问",
        ) from None
    try:
        fd, opened = (
            _open_verified_windows(resolved_root, candidate)
            if os.name == "nt"
            else _open_verified_posix(resolved_root, candidate)
        )
    except FileNotFoundError:
        raise DemoArtifactError("ARTIFACT_NOT_FOUND", "演示记录不存在") from None
    except DemoArtifactError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError):
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录文件不可访问",
        ) from None
    with os.fdopen(fd, "rb") as file_handle:
        yield file_handle, opened


def _open_verified_windows(root: Path, candidate: Path) -> tuple[int, os.stat_result]:
    before = os.lstat(candidate)
    if not stat.S_ISREG(before.st_mode):
        raise DemoArtifactError("ARTIFACT_UNAVAILABLE", "演示记录文件不可访问")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    fd: int | None = None
    try:
        fd = os.open(candidate, flags)
        opened = os.fstat(fd)
        _require_same_regular_object(before, opened)
        final_path = _windows_final_path_from_fd(fd)
        try:
            final_path.relative_to(root)
        except ValueError:
            raise DemoArtifactError(
                "ARTIFACT_UNAVAILABLE",
                "演示记录文件不可访问",
            ) from None
        result = (fd, opened)
        fd = None
        return result
    finally:
        if fd is not None:
            os.close(fd)


def _windows_final_path_from_fd(fd: int) -> Path:
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        handle = msvcrt.get_osfhandle(fd)
        if handle == -1:
            raise OSError("invalid file handle")
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        get_final_path = kernel32.GetFinalPathNameByHandleW
        get_final_path.argtypes = [
            wintypes.HANDLE,
            wintypes.LPWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        get_final_path.restype = wintypes.DWORD
        size = 32_768
        buffer = ctypes.create_unicode_buffer(size)
        length = get_final_path(handle, buffer, size, 0)
        if length == 0 or length >= size:
            raise OSError(ctypes.get_last_error(), "unable to resolve file handle")
        raw_path = buffer.value
    except (ImportError, AttributeError, OSError, ValueError):
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录文件不可访问",
        ) from None
    if raw_path.startswith("\\\\?\\UNC\\"):
        raw_path = "\\\\" + raw_path[8:]
    elif raw_path.startswith("\\\\?\\"):
        raw_path = raw_path[4:]
    else:
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录文件不可访问",
        )
    final_path = Path(os.path.normpath(raw_path))
    if not final_path.is_absolute():
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录文件不可访问",
        )
    return final_path


def _open_verified_posix(root: Path, candidate: Path) -> tuple[int, os.stat_result]:
    relative = candidate.relative_to(root)
    parts = relative.parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise DemoArtifactError("ARTIFACT_UNAVAILABLE", "演示记录文件不可访问")
    directory_flags = (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    file_flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    root_before = os.lstat(root)
    root_fd = os.open(root, directory_flags)
    current_fd = root_fd
    opened_dirs: list[int] = [root_fd]
    try:
        _require_same_directory_object(root_before, os.fstat(root_fd))
        for part in parts[:-1]:
            next_fd = os.open(part, directory_flags, dir_fd=current_fd)
            if not stat.S_ISDIR(os.fstat(next_fd).st_mode):
                os.close(next_fd)
                raise DemoArtifactError(
                    "ARTIFACT_UNAVAILABLE",
                    "演示记录文件不可访问",
                )
            opened_dirs.append(next_fd)
            current_fd = next_fd
        before = os.stat(parts[-1], dir_fd=current_fd, follow_symlinks=False)
        fd = os.open(parts[-1], file_flags, dir_fd=current_fd)
        try:
            opened = os.fstat(fd)
            _require_same_regular_object(before, opened)
            return fd, opened
        except Exception:
            os.close(fd)
            raise
    finally:
        for directory_fd in reversed(opened_dirs):
            os.close(directory_fd)


def _require_same_regular_object(before: object, opened: object) -> None:
    if not stat.S_ISREG(before.st_mode) or not stat.S_ISREG(opened.st_mode):
        raise DemoArtifactError("ARTIFACT_UNAVAILABLE", "演示记录文件不可访问")
    _require_same_identity(before, opened)


def _require_same_directory_object(before: object, opened: object) -> None:
    if not stat.S_ISDIR(before.st_mode) or not stat.S_ISDIR(opened.st_mode):
        raise DemoArtifactError("ARTIFACT_UNAVAILABLE", "演示记录文件不可访问")
    _require_same_identity(before, opened)


def _require_same_identity(before: object, opened: object) -> None:
    before_identity = (before.st_dev, before.st_ino)
    opened_identity = (opened.st_dev, opened.st_ino)
    if (
        any(type(value) is not int or value <= 0 for value in before_identity)
        or any(type(value) is not int or value <= 0 for value in opened_identity)
        or before_identity != opened_identity
    ):
        raise DemoArtifactError("ARTIFACT_UNAVAILABLE", "演示记录文件不可访问")


def _encode_trace_cursor(key: tuple[int, str]) -> str:
    payload = json.dumps(
        {"v": 1, "kind": _TRACE_CURSOR_KIND, "mtime_ns": key[0], "id": key[1]},
        separators=(",", ":"),
    ).encode("ascii")
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def _decode_trace_cursor(cursor: str) -> tuple[int, str]:
    try:
        if not isinstance(cursor, str) or not 1 <= len(cursor) <= 512:
            raise ValueError
        padding = "=" * (-len(cursor) % 4)
        payload = json.loads(
            base64.b64decode(
                cursor + padding,
                altchars=b"-_",
                validate=True,
            ).decode("ascii")
        )
        if not isinstance(payload, dict) or set(payload) != {
            "v",
            "kind",
            "mtime_ns",
            "id",
        }:
            raise ValueError
        trace_id = sanitize_trace_id(payload["id"])
        mtime_ns = payload["mtime_ns"]
        if (
            payload["v"] != 1
            or payload["kind"] != _TRACE_CURSOR_KIND
            or trace_id != payload["id"]
            or isinstance(mtime_ns, bool)
            or not isinstance(mtime_ns, int)
            or mtime_ns < 0
        ):
            raise ValueError
        return mtime_ns, trace_id
    except (ValueError, TypeError, KeyError, UnicodeError, json.JSONDecodeError):
        raise DemoArtifactError("INVALID_CURSOR", "分页游标格式无效") from None


def list_benchmark_artifacts(
    root: Path,
    *,
    limit: int,
    cursor: str | None,
) -> tuple[list[BenchmarkSummary], str | None]:
    resolved_root = _resolve_root(root)
    if not resolved_root.exists():
        return [], None
    if not resolved_root.is_dir():
        raise DemoArtifactError("ARTIFACT_UNAVAILABLE", "演示记录目录不可访问")
    cursor_key = _decode_benchmark_cursor(cursor) if cursor else None
    records: list[tuple[BenchmarkSummary, tuple[int, str]]] = []
    try:
        entries = list(resolved_root.iterdir())
    except OSError:
        raise DemoArtifactError(
            "ARTIFACT_UNAVAILABLE",
            "演示记录目录不可访问",
        ) from None
    for entry in entries:
        if not entry.is_dir():
            continue
        try:
            run_id = validate_run_id(entry.name)
            report = _load_benchmark_report(resolved_root, run_id)
            summary = _benchmark_summary(report, expected_run_id=run_id)
        except DemoArtifactError:
            continue
        key = (_datetime_key(summary.artifact_generated_at), run_id)
        if cursor_key is None or key < cursor_key:
            records.append((summary, key))
    records.sort(key=lambda record: record[1], reverse=True)
    page = records[: limit + 1]
    items = [record[0] for record in page[:limit]]
    next_cursor = None
    if len(page) > limit and items:
        next_cursor = _encode_benchmark_cursor(page[limit - 1][1])
    return items, next_cursor


def benchmark_artifact_readiness(root: Path) -> str:
    root_status = _artifact_root_status(root)
    if root_status != "available":
        return root_status
    try:
        items, _ = list_benchmark_artifacts(root, limit=1, cursor=None)
    except DemoArtifactError:
        return "unavailable"
    return "available" if items else "degraded"


def _artifact_root_status(root: Path) -> str:
    resolved_root = _resolve_root(root)
    try:
        root_stat = os.stat(resolved_root)
    except FileNotFoundError:
        return "degraded"
    except OSError:
        return "unavailable"
    return "available" if stat.S_ISDIR(root_stat.st_mode) else "unavailable"


def load_benchmark_artifact(root: Path, run_id: str) -> BenchmarkDetail:
    safe_run_id = validate_run_id(run_id)
    report = _load_benchmark_report(_resolve_root(root), safe_run_id)
    summary = _benchmark_summary(report, expected_run_id=safe_run_id)
    limitations: list[str] = []
    if report.metadata.run_kind == "fixture":
        limitations.append(FIXTURE_BENCHMARK_LIMITATION)
    if report.retrieval.status == "not_evaluated":
        limitations.append(_RETRIEVAL_NOT_EVALUATED_LIMITATION)
    if not report.summary.complete_run:
        limitations.append(_PARTIAL_RUN_LIMITATION)
    return BenchmarkDetail(
        summary=summary,
        tool_selection=BenchmarkToolSelectionMetrics(
            **report.tool_selection.model_dump()
        ),
        retrieval=BenchmarkRetrievalMetrics(
            status=report.retrieval.status,
            reason=(
                "no_cases_with_relevant_doc_ids"
                if report.retrieval.status == "not_evaluated"
                else None
            ),
            evaluated_cases=report.retrieval.evaluated_cases,
            top_k=(
                report.metadata.top_k
                if report.retrieval.status == "evaluated"
                else None
            ),
            mean_recall_at_k=report.retrieval.mean_recall_at_k,
            mean_mrr=report.retrieval.mean_mrr,
            mean_context_precision_at_k=(
                report.retrieval.mean_context_precision_at_k
            ),
        ),
        agent=BenchmarkAgentMetrics(
            tool_execution_count=report.agent.tool_execution_count,
            tool_success_rate=report.agent.tool_success_rate,
            timeout_rate=report.agent.timeout_rate,
            fallback_rate=report.agent.fallback_rate,
            average_steps=report.agent.average_steps,
            p50_latency_ms=report.agent.p50_latency_ms,
            p95_latency_ms=report.agent.p95_latency_ms,
        ),
        rule_compliance=BenchmarkRuleComplianceMetrics(
            pass_rate=report.rule_compliance.pass_rate,
            mean_required_term_coverage=(
                report.rule_compliance.mean_required_term_coverage
            ),
        ),
        failed_cases=[
            _map_failed_case(case) for case in report.cases if not case.passed
        ],
        limitations=limitations,
    )


def _load_benchmark_report(root: Path, run_id: str) -> _RawBenchmarkReport:
    resolved_root = _resolve_root(root)
    path = resolved_root / run_id / "report.json"
    try:
        path.resolve().relative_to(resolved_root)
    except (OSError, RuntimeError, ValueError):
        raise DemoArtifactError(
            "INVALID_ARTIFACT_PATH",
            "演示记录文件不可访问",
        ) from None
    try:
        with _verified_binary_open(resolved_root, path) as (file_handle, opened_stat):
            if opened_stat.st_size > MAX_ARTIFACT_FILE_BYTES:
                raise DemoArtifactError(
                    "ARTIFACT_TOO_LARGE",
                    "演示记录文件超过大小限制",
                )
            chunks: list[bytes] = []
            total_bytes = 0
            while True:
                chunk = file_handle.read(64 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_ARTIFACT_FILE_BYTES:
                    raise DemoArtifactError(
                        "ARTIFACT_TOO_LARGE",
                        "演示记录文件超过大小限制",
                    )
                chunks.append(chunk)
        raw = json.loads(b"".join(chunks).decode("utf-8"))
        report = _RawBenchmarkReport.model_validate(raw)
    except DemoArtifactError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError):
        raise DemoArtifactError(
            "ARTIFACT_MALFORMED",
            "评测记录格式无效",
        ) from None
    if report.metadata.run_id != run_id:
        raise DemoArtifactError("ARTIFACT_MALFORMED", "评测记录格式无效")
    return report


def _benchmark_summary(
    report: _RawBenchmarkReport,
    *,
    expected_run_id: str,
) -> BenchmarkSummary:
    metadata = report.metadata
    if (
        metadata.run_id != expected_run_id
        or not _SAFE_REPORT_LABEL.fullmatch(metadata.dataset_name)
        or not _SAFE_REPORT_LABEL.fullmatch(metadata.dataset_version)
        or not _SAFE_REPORT_LABEL.fullmatch(metadata.git_commit)
        or metadata.generated_at.tzinfo is None
    ):
        raise DemoArtifactError("ARTIFACT_MALFORMED", "评测记录格式无效")
    return BenchmarkSummary(
        run_id=metadata.run_id,
        run_kind=metadata.run_kind,
        dataset_name=metadata.dataset_name,
        dataset_version=metadata.dataset_version,
        git_commit=metadata.git_commit,
        artifact_generated_at=metadata.generated_at,
        dataset_cases=report.summary.dataset_cases,
        observed_cases=report.summary.observed_cases,
        case_coverage=report.summary.case_coverage,
        complete_run=report.summary.complete_run,
    )


def _map_failed_case(case: _RawCase) -> BenchmarkFailureCase:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", case.case_id):
        raise DemoArtifactError("ARTIFACT_MALFORMED", "评测记录格式无效")
    flags: list[str] = []
    categories: list[str] = []
    if not case.tool_selection.exact_match:
        flags.append("tool_selection")
        categories.append("tool_mismatch")
    if case.tool_selection.forbidden_tool_violations:
        flags.append("permission_violation")
        categories.append("forbidden_tool")
    if case.tool_selection.duplicate_tool_calls:
        flags.append("duplicate_call")
        categories.append("duplicate_tool")
    if (
        case.retrieval.status == "evaluated"
        and case.retrieval.recall_at_k is not None
        and case.retrieval.recall_at_k < 1
    ):
        flags.append("retrieval")
        categories.append("retrieval_miss")
    stop_reason = case.agent.stop_reason.casefold()
    if stop_reason in {"timeout", "error"}:
        flags.append("agent_execution")
        categories.append("timeout" if stop_reason == "timeout" else "error")
    if not case.rule_compliance.passed:
        flags.append("rule_compliance")
        categories.append("rule_failure")
    if not flags:
        flags.append("agent_execution")
        categories.append("error")
    return BenchmarkFailureCase(
        case_id=case.case_id,
        tags=[],
        metric_flags=flags,
        failure_categories=categories,
    )


def _datetime_key(value: datetime) -> int:
    return int(value.timestamp() * 1_000_000)


def _encode_benchmark_cursor(key: tuple[int, str]) -> str:
    payload = json.dumps(
        {"v": 1, "kind": _BENCHMARK_CURSOR_KIND, "time_us": key[0], "id": key[1]},
        separators=(",", ":"),
    ).encode("ascii")
    return base64.urlsafe_b64encode(payload).rstrip(b"=").decode("ascii")


def _decode_benchmark_cursor(cursor: str) -> tuple[int, str]:
    try:
        if not isinstance(cursor, str) or not 1 <= len(cursor) <= 512:
            raise ValueError
        padding = "=" * (-len(cursor) % 4)
        payload = json.loads(
            base64.b64decode(
                cursor + padding,
                altchars=b"-_",
                validate=True,
            ).decode("ascii")
        )
        if not isinstance(payload, dict) or set(payload) != {
            "v",
            "kind",
            "time_us",
            "id",
        }:
            raise ValueError
        run_id = validate_run_id(payload["id"])
        time_us = payload["time_us"]
        if (
            payload["v"] != 1
            or payload["kind"] != _BENCHMARK_CURSOR_KIND
            or isinstance(time_us, bool)
            or not isinstance(time_us, int)
            or time_us < 0
        ):
            raise ValueError
        return time_us, run_id
    except (DemoArtifactError, ValueError, TypeError, KeyError, UnicodeError, json.JSONDecodeError):
        raise DemoArtifactError("INVALID_CURSOR", "分页游标格式无效") from None
