# src/agents/knowledge/tool_executor.py
"""Tool Executor：工具执行的治理层。

统一承接后端治理能力，所有工具调用都经过这里：
- 参数 schema 校验（缺必填参数直接拒绝，不进入执行）
- 超时控制（asyncio.wait_for，超时转结构化错误）
- 指数退避重试（仅对只读工具；高风险工具默认不重试）
- 异常隔离（任何异常都转成 ToolResult(ok=False)，不击穿上层 Agent loop）

执行器不关心工具具体做什么，只关心"怎么安全地执行一个 ToolSpec"。
"""

from __future__ import annotations

import asyncio
import time

from loguru import logger

from src.agents.knowledge.tool_specs import ToolPayload, ToolResult, ToolSpec


class ToolExecutor:
    """按 ToolSpec 声明的策略安全执行工具。"""

    async def execute(self, spec: ToolSpec, arguments: dict) -> ToolResult:
        """执行单个工具，返回统一的 ToolResult（永不抛异常）。"""
        # 1. 参数校验：缺必填参数直接拒绝
        missing = [k for k in spec.required_args() if k not in arguments]
        if missing:
            return ToolResult.failure(
                tool_name=spec.name,
                error_type="InvalidArguments",
                error_message=f"缺少必填参数: {', '.join(missing)}",
            )

        # 2. 重试策略：只读工具允许重试，高风险工具强制不重试
        max_attempts = 1 + (spec.max_retries if spec.permission != "high_risk" else 0)
        start = time.perf_counter()
        last_error: Exception | None = None

        for attempt in range(max_attempts):
            try:
                payload = await asyncio.wait_for(
                    spec.handler(arguments),
                    timeout=spec.timeout_seconds,
                )
                if isinstance(payload, ToolPayload):
                    content = payload.content
                    evidence_count = payload.evidence_count
                    evidence = payload.evidence
                    safety_code = payload.safety_code
                else:
                    content = payload
                    evidence_count = None
                    evidence = None
                    safety_code = None
                elapsed_ms = int((time.perf_counter() - start) * 1000)
                return ToolResult.success(
                    tool_name=spec.name,
                    content=content,
                    latency_ms=elapsed_ms,
                    retry_count=attempt,
                    evidence_count=evidence_count,
                    evidence=evidence,
                    safety_code=safety_code,
                )
            except asyncio.TimeoutError:
                elapsed_ms = int((time.perf_counter() - start) * 1000)
                logger.warning(
                    f"工具 {spec.name} 超时 ({spec.timeout_seconds}s), attempt {attempt + 1}"
                )
                # 超时不重试（大概率下次仍超时），直接返回结构化错误
                return ToolResult.failure(
                    tool_name=spec.name,
                    error_type="Timeout",
                    error_message=f"工具执行超时（{spec.timeout_seconds}秒）",
                    latency_ms=elapsed_ms,
                    retry_count=attempt,
                )
            except Exception as e:  # noqa: BLE001 - 异常隔离，统一转 ToolResult
                last_error = e
                logger.warning(
                    "tool_execution_failed | tool={} attempt={} max_attempts={} "
                    "error_type={}",
                    spec.name,
                    attempt + 1,
                    max_attempts,
                    type(e).__name__,
                )
                # 若还有重试机会，按指数退避 sleep 后重试
                if attempt < max_attempts - 1:
                    backoff = spec.retry_backoff_base * (2 ** attempt)
                    await asyncio.sleep(backoff)

        # 重试耗尽仍失败
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        return ToolResult.failure(
            tool_name=spec.name,
            error_type=last_error.__class__.__name__ if last_error else "UnknownError",
            error_message=str(last_error) if last_error else "工具执行失败",
            latency_ms=elapsed_ms,
            retry_count=max_attempts - 1,
        )
