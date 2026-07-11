# test/test_tool_registry.py
"""P1 Tool Registry 单元测试：验证注册、参数校验、超时、指数退避重试、降级、异常隔离。

全部使用假 handler，不依赖任何外部服务（LLM/Neo4j/Chroma/DB），可离线跑通。
"""

from __future__ import annotations

import asyncio

import pytest

from src.agents.knowledge.tool_executor import ToolExecutor
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import ToolPayload, ToolResult, ToolSpec


def _spec(name: str, handler, **kwargs) -> ToolSpec:
    """构造一个最小 ToolSpec，input_schema 默认要求 question。"""
    return ToolSpec(
        name=name,
        description=f"test tool {name}",
        handler=handler,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
        **kwargs,
    )


async def test_unknown_tool_rejected():
    """调用未注册工具 → 返回 UnknownTool 失败，不抛异常。"""
    registry = ToolRegistry()
    result = await registry.dispatch("not_exist", {"question": "hi"})
    assert result.ok is False
    assert result.error_type == "UnknownTool"


async def test_missing_required_arg_rejected():
    """缺必填参数 question → InvalidArguments，不进入 handler。"""
    called = False

    async def handler(args):
        nonlocal called
        called = True
        return "ok"

    registry = ToolRegistry()
    registry.register(_spec("t", handler))
    result = await registry.dispatch("t", {})  # 没传 question
    assert result.ok is False
    assert result.error_type == "InvalidArguments"
    assert called is False  # handler 根本没被调用


async def test_success_returns_content_and_latency():
    """正常执行 → ok=True，content 透传，latency_ms 有值。"""
    async def handler(args):
        return f"answer: {args['question']}"

    registry = ToolRegistry()
    registry.register(_spec("t", handler))
    result = await registry.dispatch("t", {"question": "发烧"})
    assert result.ok is True
    assert result.content == "answer: 发烧"
    assert result.latency_ms is not None


async def test_executor_preserves_explicit_empty_evidence():
    """执行成功但零命中必须保留为显式空证据，不能靠状态文案 truthiness。"""

    async def handler(_args):
        return ToolPayload(
            content="当前知识库中未找到相关内容。",
            evidence_count=0,
        )

    registry = ToolRegistry()
    registry.register(_spec("empty_docs", handler))

    result = await registry.dispatch("empty_docs", {"question": "q"})

    assert result.ok is True
    assert result.content == "当前知识库中未找到相关内容。"
    assert result.evidence_count == 0
    assert result.has_evidence is False


async def test_executor_treats_legacy_text_evidence_as_unknown_and_unsafe():
    """没有显式 evidence_count 的旧字符串结果不得被推断为证据。"""

    async def handler(_args):
        return "legacy answer"

    registry = ToolRegistry()
    registry.register(_spec("legacy", handler))

    result = await registry.dispatch("legacy", {"question": "q"})

    assert result.ok is True
    assert result.evidence_count is None
    assert result.has_evidence is False


async def test_timeout_returns_structured_error():
    """handler 超时 → Timeout 结构化错误，不抛异常。"""
    async def slow_handler(args):
        await asyncio.sleep(1.0)
        return "too late"

    registry = ToolRegistry()
    registry.register(_spec("slow", slow_handler, timeout_seconds=0.05))
    result = await registry.dispatch("slow", {"question": "x"})
    assert result.ok is False
    assert result.error_type == "Timeout"


async def test_exception_isolated_as_failure():
    """handler 抛异常 → 转成 ToolResult(ok=False)，异常类型被记录。"""
    async def boom(args):
        raise ValueError("内部炸了")

    registry = ToolRegistry()
    registry.register(_spec("boom", boom, max_retries=0))
    result = await registry.dispatch("boom", {"question": "x"})
    assert result.ok is False
    assert result.error_type == "ValueError"
    assert "内部炸了" in result.error_message


async def test_readonly_retry_then_succeed():
    """只读工具首次异常、第二次成功 → retry_count 记录重试次数。"""
    attempts = {"n": 0}

    async def flaky(args):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("瞬时错误")
        return "recovered"

    registry = ToolRegistry()
    registry.register(_spec(
        "flaky", flaky, permission="read", max_retries=2, retry_backoff_base=0.01,
    ))
    result = await registry.dispatch("flaky", {"question": "x"})
    assert result.ok is True
    assert result.content == "recovered"
    assert result.retry_count == 1
    assert attempts["n"] == 2


async def test_high_risk_no_retry():
    """高风险工具即使声明 max_retries 也不重试，只执行一次。"""
    attempts = {"n": 0}

    async def always_fail(args):
        attempts["n"] += 1
        raise RuntimeError("失败")

    registry = ToolRegistry()
    registry.register(_spec(
        "risky", always_fail, permission="high_risk", max_retries=3,
    ))
    result = await registry.dispatch("risky", {"question": "x"})
    assert result.ok is False
    assert attempts["n"] == 1  # 高风险强制不重试


async def test_fallback_triggered_on_failure():
    """主工具失败 → 降级到 fallback 工具，fallback_from 记录来源。"""
    async def main_fail(args):
        raise RuntimeError("主工具挂了")

    async def backup(args):
        return "backup answer"

    registry = ToolRegistry()
    registry.register(_spec(
        "main", main_fail, permission="read", max_retries=0,
        fallback_tools=("backup",),
    ))
    registry.register(_spec("backup", backup))
    result = await registry.dispatch("main", {"question": "x"})
    assert result.ok is True
    assert result.content == "backup answer"
    assert result.fallback_from == "main"


async def test_register_duplicate_rejected():
    """重名注册直接报错，避免静默覆盖。"""
    async def handler(args):
        return "ok"

    registry = ToolRegistry()
    registry.register(_spec("dup", handler))
    with pytest.raises(ValueError):
        registry.register(_spec("dup", handler))
