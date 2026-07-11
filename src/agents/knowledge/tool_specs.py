# src/agents/knowledge/tool_specs.py
"""Tool Registry 的数据结构层：ToolSpec（工具契约）与 ToolResult（统一返回）。

设计目标：把散落的 RAG / GraphRAG / NL2SQL / 处方审核函数升级为带契约的结构化工具。
- ToolSpec 描述一个工具的元数据：名称、描述、输入/输出 schema、权限、超时、重试、降级。
- ToolResult 是所有工具执行后的统一返回结构，异常也转成 ok=False 的 ToolResult，
  不把原始异常抛给上层 Agent loop，从而实现异常隔离。

这一层不依赖任何具体工具实现，是 Registry / Executor / ReAct Runner / Trace 的公共基础。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

# 工具权限级别：只读 / 写入 / 高风险（如处方审核，默认不自动重试）
ToolPermission = Literal["read", "write", "high_risk"]


@dataclass
class ToolSpec:
    """工具契约：描述一个工具的元数据与执行策略。

    handler 是实际执行体，签名为 async (arguments: dict) -> Any，
    返回的原始结果由 ToolExecutor 统一封装成 ToolResult。
    """

    name: str
    description: str
    handler: Callable[[dict[str, Any]], Awaitable[Any]]
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    permission: ToolPermission = "read"
    timeout_seconds: float = 10.0
    max_retries: int = 0
    retry_backoff_base: float = 0.5
    fallback_tools: tuple[str, ...] = ()
    allowed_roles: tuple[str, ...] | None = None  # None=所有角色可见；否则仅列出的角色

    def visible_to(self, role: str) -> bool:
        """该工具是否对指定角色可见（用于按角色过滤注册/暴露）。"""
        return self.allowed_roles is None or role in self.allowed_roles

    def required_args(self) -> list[str]:
        """从 input_schema 解析必填参数名（JSON Schema 风格的 required 列表）。"""
        required = self.input_schema.get("required", [])
        return list(required) if isinstance(required, (list, tuple)) else []


@dataclass(frozen=True)
class ToolPayload:
    """工具成功执行后的内容与显式证据数量。

    `evidence_count=0` 表示成功但没有命中；正数表示存在可用证据。
    尚未迁移的旧 handler 仍可直接返回任意内容，但 ToolResult 会以 None
    表示证据语义未知；未知证据必须 fail-closed，不能靠内容非空推断。
    """

    content: Any
    evidence_count: int

    def __post_init__(self) -> None:
        if self.evidence_count < 0:
            raise ValueError("evidence_count must be non-negative")


@dataclass
class ToolResult:
    """所有工具执行后的统一返回结构。

    ok=True 表示成功，content 为工具原始输出（多数为 str）。
    ok=False 表示失败/被拒绝，error_type/error_message 描述原因，
    上层可据此决定换路由、降级或直接安全终止。
    """

    ok: bool
    tool_name: str
    content: Any = None
    error_type: str | None = None
    error_message: str | None = None
    latency_ms: int | None = None
    retry_count: int = 0
    fallback_from: str | None = None  # 若本结果由降级产生，记录原始工具名
    evidence_count: int | None = None

    @property
    def has_evidence(self) -> bool:
        """仅显式正数证据才算成功；未知或失败结果一律 fail-closed。"""
        return self.ok and self.evidence_count is not None and self.evidence_count > 0

    @classmethod
    def success(
        cls,
        tool_name: str,
        content: Any,
        latency_ms: int | None = None,
        retry_count: int = 0,
        fallback_from: str | None = None,
        evidence_count: int | None = None,
    ) -> "ToolResult":
        return cls(
            ok=True,
            tool_name=tool_name,
            content=content,
            latency_ms=latency_ms,
            retry_count=retry_count,
            fallback_from=fallback_from,
            evidence_count=evidence_count,
        )

    @classmethod
    def failure(
        cls,
        tool_name: str,
        error_type: str,
        error_message: str,
        latency_ms: int | None = None,
        retry_count: int = 0,
    ) -> "ToolResult":
        return cls(
            ok=False,
            tool_name=tool_name,
            error_type=error_type,
            error_message=error_message,
            latency_ms=latency_ms,
            retry_count=retry_count,
        )
