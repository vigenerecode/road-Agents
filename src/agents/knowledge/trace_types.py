# src/agents/knowledge/trace_types.py
"""Trace 数据结构层：AgentTraceEvent（单步事件）。

给 Agent 的每一步工具调用/决策记录一条结构化元数据事件，用于事后复盘：
记录内部节点、工具枚举、耗时、失败类型和降级状态，不保存思维或业务参数。

这一层只定义数据结构与序列化，不关心怎么写盘（由 agent_trace.py 负责）。
JSONL 友好：每个事件 to_dict() 后就是一行 JSON。
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field


@dataclass
class AgentTraceEvent:
    """Agent 执行链路中的单步事件。

    一条 trace（由随机 trace_id 串联）由多个 step 递增的事件组成，
    只还原受控执行元数据，不持久化 Thought、参数、Observation 或患者内容。
    """

    trace_id: str
    step: int
    node: str  # 事件所属节点/阶段，如 "tool_call" / "final_answer" / "evidence_critic"
    schema_version: int = 2
    tool_name: str | None = None
    latency_ms: int | None = None
    status: str = "ok"  # ok / failed / timeout / rejected / skipped
    error_type: str | None = None
    retry_count: int = 0
    fallback_from: str | None = None
    evidence_count: int | None = None
    event_code: str | None = None
    ts: float = field(default_factory=time.time)  # 事件发生的 unix 时间戳

    def to_dict(self) -> dict[str, object]:
        """转成 JSONL 友好的字典（一行一个事件）。"""
        return asdict(self)
