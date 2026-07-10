# src/agents/knowledge/trace_types.py
"""Trace 数据结构层：AgentTraceEvent（单步事件）。

给 Agent 的每一步工具调用/决策记录一条结构化事件，用于事后复盘：
为什么选这个工具、参数是什么、耗时多少、是否失败、失败类型、是否降级。

这一层只定义数据结构与序列化，不关心怎么写盘（由 agent_trace.py 负责）。
JSONL 友好：每个事件 to_dict() 后就是一行 JSON。
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class AgentTraceEvent:
    """Agent 执行链路中的单步事件。

    一条 trace（由 trace_id 串联）由多个 step 递增的事件组成，
    还原出完整的 Thought -> Tool Call -> Observation -> Next Action 轨迹。
    """

    trace_id: str
    step: int
    node: str  # 事件所属节点/阶段，如 "tool_call" / "final_answer" / "evidence_critic"
    session_id: str | None = None
    user_id: str | None = None
    thought: str | None = None  # LLM 的决策理由（若有）
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None
    observation_summary: str | None = None  # 工具返回的摘要（截断，避免 trace 过大）
    latency_ms: int | None = None
    status: str = "ok"  # ok / failed / timeout / rejected / skipped
    error_type: str | None = None
    retry_count: int = 0
    fallback_from: str | None = None
    ts: float = field(default_factory=time.time)  # 事件发生的 unix 时间戳

    def to_dict(self) -> dict[str, Any]:
        """转成 JSONL 友好的字典（一行一个事件）。"""
        return asdict(self)
