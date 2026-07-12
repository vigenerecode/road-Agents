# src/infra/agent_trace.py
"""AgentTracer：Agent 执行链路的 trace 记录器。

职责：
- 为一次 Agent 运行生成/持有 trace_id，串联多个 step 事件
- 累积事件到内存（供当轮直接读取），并落盘为 JSONL（供 replay）
- 提供 record() 便捷方法，从 ToolResult 直接派生事件字段

存储：data/traces/{trace_id}.jsonl，一行一个事件。
第一版用本地 JSONL；后续可平滑迁移到 PostgreSQL / Langfuse / OpenTelemetry。
"""

from __future__ import annotations

import json
import math
import os
import re
import uuid
from datetime import datetime
from typing import Any

from loguru import logger

from src.agents.knowledge.trace_types import AgentTraceEvent
from src.agents.knowledge.tool_specs import ToolResult

TRACE_DIR = os.path.join("data", "traces")
_AGENT_TRACE_ID_PATTERN = re.compile(
    r"\d{8}-\d{6}-kn-[0-9a-f]{6}",
)
_API_TRACE_ID_PATTERN = re.compile(r"api-[0-9a-f]{12}")
_SAFE_TRACE_PREFIXES = {"kn"}
_SAFE_NODES = {
    "runner_start",
    "run",
    "decide",
    "evidence_critic",
    "model_critic",
    "final_answer",
    "tool_call",
    "max_steps",
}
_SAFE_TOOL_NAMES = {
    "doc_rag_search",
    "graph_rag_search",
    "nl2sql_query",
    "multi_channel_search",
    "prescription_review",
}
_SAFE_STATUSES = {"ok", "failed", "timeout", "rejected", "skipped"}
_SAFE_ERROR_TYPES = {
    "Timeout",
    "UnknownTool",
    "InvalidArguments",
    "ToolExecutionError",
}
_SAFE_EVENT_CODES = {
    "REACT_MODE",
    "RUN_UNEXPECTED_ERROR",
    "DECISION_PARSE_FAILED",
    "GATE_FINALIZE",
    "GATE_RETRIEVE_MORE",
    "GATE_SAFE_FALLBACK",
    "GATE_HUMAN_REVIEW",
    "FINAL_ANSWER",
    "TOOL_UNKNOWN",
    "TOOL_DUPLICATE",
    "TOOL_EVIDENCE",
    "TOOL_EMPTY",
    "TOOL_FAILED",
    "DECISION_UNKNOWN_ACTION",
    "MAX_STEPS_REACHED",
    "CRITIC_SHADOW_REVIEWED",
    "CRITIC_SHADOW_UNAVAILABLE",
    "CRITIC_ENFORCE_REVIEWED",
    "CRITIC_ENFORCE_UNAVAILABLE",
}

_MAX_TRACE_STEP = 1_000_000
_MAX_LATENCY_MS = 86_400_000
_MAX_RETRY_COUNT = 100
_MAX_EVIDENCE_COUNT = 10_000_000
_MIN_TRACE_TIMESTAMP = 946_684_800.0
_MAX_TRACE_TIMESTAMP = 4_102_444_800.0


def sanitize_trace_id(value: object) -> str | None:
    """Return an internally generated trace ID, never an external identifier."""
    if not isinstance(value, str):
        return None
    if _AGENT_TRACE_ID_PATTERN.fullmatch(value):
        return value
    if _API_TRACE_ID_PATTERN.fullmatch(value):
        return value
    return None


def sanitize_trace_node(value: object) -> str:
    return value if isinstance(value, str) and value in _SAFE_NODES else "unknown"


def sanitize_trace_tool_name(value: object) -> str | None:
    if isinstance(value, str) and value in _SAFE_TOOL_NAMES:
        return value
    return None


def sanitize_trace_status(value: object) -> str:
    if isinstance(value, str) and value in _SAFE_STATUSES:
        return value
    return "failed"


def sanitize_trace_error_type(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and value in _SAFE_ERROR_TYPES:
        return value
    return "ToolExecutionError"


def sanitize_trace_event_code(value: object) -> str | None:
    if isinstance(value, str) and value in _SAFE_EVENT_CODES:
        return value
    return None


def _bounded_int(
    value: object,
    *,
    minimum: int,
    maximum: int,
    default: int | None,
) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if minimum <= value <= maximum else default


def _safe_timestamp(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    if _MIN_TRACE_TIMESTAMP <= number <= _MAX_TRACE_TIMESTAMP:
        return number
    return None


def sanitize_trace_event(event: dict[str, Any]) -> dict[str, object]:
    """Normalize current or legacy trace data to the metadata-only v2 schema."""
    return {
        "trace_id": sanitize_trace_id(event.get("trace_id")) or "redacted-trace",
        "step": _bounded_int(
            event.get("step"),
            minimum=0,
            maximum=_MAX_TRACE_STEP,
            default=0,
        ),
        "node": sanitize_trace_node(event.get("node")),
        "schema_version": 2,
        "tool_name": sanitize_trace_tool_name(event.get("tool_name")),
        "latency_ms": _bounded_int(
            event.get("latency_ms"),
            minimum=0,
            maximum=_MAX_LATENCY_MS,
            default=None,
        ),
        "status": sanitize_trace_status(event.get("status")),
        "error_type": sanitize_trace_error_type(event.get("error_type")),
        "retry_count": _bounded_int(
            event.get("retry_count"),
            minimum=0,
            maximum=_MAX_RETRY_COUNT,
            default=0,
        ),
        "fallback_from": sanitize_trace_tool_name(event.get("fallback_from")),
        "evidence_count": _bounded_int(
            event.get("evidence_count"),
            minimum=0,
            maximum=_MAX_EVIDENCE_COUNT,
            default=None,
        ),
        "event_code": sanitize_trace_event_code(event.get("event_code")),
        "ts": _safe_timestamp(event.get("ts")),
    }


def new_trace_id(prefix: str = "kn") -> str:
    """生成带时间前缀的 trace_id，便于按时间排序与人读。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_prefix = prefix if prefix in _SAFE_TRACE_PREFIXES else "kn"
    return f"{stamp}-{safe_prefix}-{uuid.uuid4().hex[:6]}"


class AgentTracer:
    """单次 Agent 运行的 trace 记录器（一个 trace_id 一个实例）。"""

    def __init__(
        self,
        trace_id: str | None = None,
        session_id: str | None = None,
        user_id: str | None = None,
        persist: bool = True,
        trace_dir: str = TRACE_DIR,
    ):
        self.trace_id = self._safe_trace_id(trace_id)
        _ = session_id, user_id
        self.persist = persist
        self.trace_dir = trace_dir
        self._events: list[AgentTraceEvent] = []
        self._step = 0

    @property
    def events(self) -> list[AgentTraceEvent]:
        return list(self._events)

    def _next_step(self) -> int:
        self._step += 1
        return self._step

    def log_event(self, event: AgentTraceEvent) -> None:
        """记录一条已构造好的事件（内存累积 + 落盘）。"""
        event_data = event.to_dict()
        event_data["trace_id"] = self.trace_id
        safe_event = AgentTraceEvent(**sanitize_trace_event(event_data))
        self._events.append(safe_event)
        if self.persist:
            self._append_jsonl(safe_event)

    def record(
        self,
        node: str,
        thought: str | None = None,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        result: ToolResult | None = None,
        status: str | None = None,
        observation_summary: str | None = None,
        event_code: str | None = None,
        latency_ms: int | None = None,
    ) -> AgentTraceEvent:
        """记录严格白名单元数据；旧的自由文本参数仅为兼容接收并丢弃。"""
        _ = thought, arguments, observation_summary
        if result is not None:
            status = status or ("ok" if result.ok else self._status_from_result(result))
            latency_ms = _bounded_int(
                result.latency_ms,
                minimum=0,
                maximum=_MAX_LATENCY_MS,
                default=None,
            )
            error_type = sanitize_trace_error_type(result.error_type)
            retry_count = _bounded_int(
                result.retry_count,
                minimum=0,
                maximum=_MAX_RETRY_COUNT,
                default=0,
            )
            fallback_from = sanitize_trace_tool_name(result.fallback_from)
            evidence_count = _bounded_int(
                result.evidence_count,
                minimum=0,
                maximum=_MAX_EVIDENCE_COUNT,
                default=None,
            )
        else:
            status = status or "ok"
            latency_ms = _bounded_int(
                latency_ms,
                minimum=0,
                maximum=_MAX_LATENCY_MS,
                default=None,
            )
            error_type = None
            retry_count = 0
            fallback_from = None
            evidence_count = None

        event = AgentTraceEvent(
            trace_id=self.trace_id,
            step=self._next_step(),
            node=sanitize_trace_node(node),
            tool_name=sanitize_trace_tool_name(tool_name),
            latency_ms=latency_ms,
            status=sanitize_trace_status(status),
            error_type=error_type,
            retry_count=retry_count,
            fallback_from=fallback_from,
            evidence_count=evidence_count,
            event_code=sanitize_trace_event_code(event_code),
        )
        self.log_event(event)
        return event

    @staticmethod
    def _status_from_result(result: ToolResult) -> str:
        """从失败的 ToolResult 推断 trace 状态。"""
        mapping = {
            "Timeout": "timeout",
            "UnknownTool": "rejected",
            "InvalidArguments": "rejected",
        }
        return mapping.get(result.error_type or "", "failed")

    @staticmethod
    def _safe_trace_id(trace_id: str | None) -> str:
        return sanitize_trace_id(trace_id) or new_trace_id()

    def _append_jsonl(self, event: AgentTraceEvent) -> None:
        try:
            os.makedirs(self.trace_dir, exist_ok=True)
            path = os.path.join(self.trace_dir, f"{self.trace_id}.jsonl")
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
        except OSError as e:
            # trace 落盘失败不应影响主流程
            logger.warning(
                "trace_persist_failed | trace_id={} error_type={}",
                self.trace_id,
                type(e).__name__,
            )
