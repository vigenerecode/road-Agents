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
import os
import uuid
from datetime import datetime
from typing import Any

from loguru import logger

from src.agents.knowledge.trace_types import AgentTraceEvent
from src.agents.knowledge.tool_specs import ToolResult

TRACE_DIR = os.path.join("data", "traces")
_OBSERVATION_MAX_LEN = 200  # observation 摘要截断长度，避免 trace 膨胀


def new_trace_id(prefix: str = "kn") -> str:
    """生成带时间前缀的 trace_id，便于按时间排序与人读。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{stamp}-{prefix}-{uuid.uuid4().hex[:6]}"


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
        self.trace_id = trace_id or new_trace_id()
        self.session_id = session_id
        self.user_id = user_id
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
        self._events.append(event)
        if self.persist:
            self._append_jsonl(event)

    def record(
        self,
        node: str,
        thought: str | None = None,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        result: ToolResult | None = None,
        status: str | None = None,
        observation_summary: str | None = None,
    ) -> AgentTraceEvent:
        """便捷记录：可从 ToolResult 自动派生 status/latency/error/observation。"""
        if result is not None:
            status = status or ("ok" if result.ok else self._status_from_result(result))
            latency_ms = result.latency_ms
            error_type = result.error_type
            retry_count = result.retry_count
            fallback_from = result.fallback_from
            if observation_summary is None:
                observation_summary = self._summarize(
                    result.content if result.ok else result.error_message
                )
        else:
            status = status or "ok"
            latency_ms = None
            error_type = None
            retry_count = 0
            fallback_from = None

        event = AgentTraceEvent(
            trace_id=self.trace_id,
            step=self._next_step(),
            node=node,
            session_id=self.session_id,
            user_id=self.user_id,
            thought=thought,
            tool_name=tool_name,
            arguments=arguments,
            observation_summary=observation_summary,
            latency_ms=latency_ms,
            status=status,
            error_type=error_type,
            retry_count=retry_count,
            fallback_from=fallback_from,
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
    def _summarize(content: Any) -> str | None:
        if content is None:
            return None
        text = str(content)
        if len(text) > _OBSERVATION_MAX_LEN:
            return text[:_OBSERVATION_MAX_LEN] + "…"
        return text

    def _append_jsonl(self, event: AgentTraceEvent) -> None:
        try:
            os.makedirs(self.trace_dir, exist_ok=True)
            path = os.path.join(self.trace_dir, f"{self.trace_id}.jsonl")
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event.to_dict(), ensure_ascii=False) + "\n")
        except OSError as e:
            # trace 落盘失败不应影响主流程
            logger.warning(f"trace 落盘失败 ({self.trace_id}): {e}")
