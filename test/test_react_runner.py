# test/test_react_runner.py
"""P3 ReAct Tool Runner 测试：用 FakeLLM 驱动，验证循环与失控控制。

不依赖真实 LLM，FakeLLM 按预设脚本逐步返回 action JSON，
覆盖：正常终止、未注册工具拒绝、重复调用阻断、步数耗尽强制收尾、
JSON 解析失败终止、工具执行失败回填 observation 后换路。
"""

from __future__ import annotations

import json

import pytest
from langchain_core.messages import AIMessage

from src.agents.knowledge.critic_models import (
    EvidenceAccessContext,
    EvidencePacket,
)
from src.agents.knowledge.react_runner import (
    INSUFFICIENT_EVIDENCE_MESSAGE,
    MAX_STEPS_SAFETY_MESSAGE,
    ReActToolRunner,
)
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import ToolPayload, ToolSpec


class FakeLLM:
    """按脚本逐次返回内容的假 LLM。ainvoke 每调用一次吐一条脚本。"""

    def __init__(self, scripted: list[str]):
        self._scripted = list(scripted)
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        if self._scripted:
            content = self._scripted.pop(0)
        else:
            # 脚本耗尽时的兜底（用于 force_summary 场景）
            content = "根据已检索信息给出的总结回答。"
        return AIMessage(content=content)


def _tool_call(tool_name: str, question: str = "q") -> str:
    return json.dumps({
        "thought": "需要查这个工具",
        "action": "tool_call",
        "tool_name": tool_name,
        "arguments": {"question": question},
    }, ensure_ascii=False)


def _final(answer: str = "最终回答") -> str:
    return json.dumps({
        "thought": "证据足够",
        "action": "final_answer",
        "answer": answer,
        "sources": [],
    }, ensure_ascii=False)


def _registry_with(handler, name="doc_rag_search", **spec_kw) -> ToolRegistry:
    reg = ToolRegistry()
    reg.register(ToolSpec(
        name=name,
        description="测试工具",
        handler=handler,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
        **spec_kw,
    ))
    return reg


def _tracer_in(tmp_path):
    from src.infra.agent_trace import AgentTracer
    return AgentTracer(persist=False, trace_dir=str(tmp_path))


def _raw_evidence(content: str) -> EvidencePacket:
    return EvidencePacket(
        evidence_id="ev-doc-1",
        source_id="doc-1",
        citation_id="cit-doc-1",
        tool_name="doc_rag_search",
        source_type="document",
        source_label="测试文档",
        content=content,
        access_context=EvidenceAccessContext(
            request_role="patient",
            tool_permission="read",
            allowed_roles=None,
        ),
    )


@pytest.mark.asyncio
async def test_tool_call_then_final(tmp_path):
    """一次工具调用后给出 final_answer，正常终止。"""
    async def handler(args):
        content = f"检索结果: {args['question']}"
        return ToolPayload(
            content=content,
            evidence=[_raw_evidence(content)],
        )

    reg = _registry_with(handler)
    llm = FakeLLM([_tool_call("doc_rag_search"), _final("这是答案")])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("高血压用什么药")
    assert result.stop_reason == "final_answer"
    assert result.answer == "这是答案"
    assert result.tool_calls == ["doc_rag_search"]


@pytest.mark.asyncio
async def test_legacy_string_result_without_explicit_count_is_blocked(tmp_path):
    async def handler(_args):
        return "非空旧字符串结果"

    reg = _registry_with(handler)
    llm = FakeLLM([_tool_call("doc_rag_search"), _final("模型确定性回答")])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("问题")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.answer != "模型确定性回答"


@pytest.mark.asyncio
async def test_unknown_tool_rejected_then_recover(tmp_path):
    """选了未注册工具 → 拒绝并回填 observation → 下一步换成合法工具/回答。"""
    async def handler(args):
        return "ok"

    reg = _registry_with(handler)
    llm = FakeLLM([_tool_call("nonexistent_tool"), _final("换路后的回答")])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("问题")
    assert result.stop_reason == "final_answer"
    # 未注册工具不计入实际调用
    assert result.tool_calls == []


@pytest.mark.asyncio
async def test_duplicate_call_blocked(tmp_path):
    """同工具+同参数重复调用被阻断，不会执行第二次。"""
    call_count = {"n": 0}

    async def handler(args):
        call_count["n"] += 1
        return ToolPayload(content="结果", evidence=[_raw_evidence("结果")])

    reg = _registry_with(handler)
    # 连续两次相同调用，第三步 final
    llm = FakeLLM([
        _tool_call("doc_rag_search", "同样的问题"),
        _tool_call("doc_rag_search", "同样的问题"),
        _final("回答"),
    ])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("问题")
    assert result.stop_reason == "final_answer"
    # handler 只被真正执行一次（第二次被去重阻断）
    assert call_count["n"] == 1


@pytest.mark.asyncio
async def test_max_steps_force_summary(tmp_path):
    """步数耗尽后不得再调用模型生成可能确定性的医疗总结。"""
    async def handler(args):
        return "结果"

    reg = _registry_with(handler)
    # 每步都用不同参数调用工具，避免被去重，逼到 max_steps
    llm = FakeLLM([
        _tool_call("doc_rag_search", "q1"),
        _tool_call("doc_rag_search", "q2"),
    ])
    runner = ReActToolRunner(llm, reg, max_steps=2, tracer=_tracer_in(tmp_path))

    result = await runner.run("问题")
    assert result.stop_reason == "max_steps"
    assert result.steps == 2
    assert len(result.tool_calls) == 2
    assert result.answer == MAX_STEPS_SAFETY_MESSAGE
    assert llm.calls == 2
    assert all(event.node != "force_summary" for event in runner.tracer.events)


@pytest.mark.asyncio
async def test_nonempty_empty_evidence_is_not_counted_as_success(tmp_path):
    """非空的零命中文案也必须触发证据不足，而不是放行模型答案。"""

    async def handler(_args):
        return ToolPayload(content="未找到相关信息。", evidence_count=0)

    reg = _registry_with(handler)
    llm = FakeLLM([_tool_call("doc_rag_search"), _final("模型编造的答案")])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("问题")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.answer != "模型编造的答案"
    assert result.tool_calls == ["doc_rag_search"]


@pytest.mark.asyncio
async def test_max_steps_all_failed_skips_force_summary(tmp_path):
    """唯一一步工具失败后必须立即安全终止，不能再请求模型总结。"""

    async def handler(_args):
        raise RuntimeError("downstream failed")

    reg = _registry_with(handler)
    llm = FakeLLM([_tool_call("doc_rag_search"), "无依据总结"])
    runner = ReActToolRunner(
        llm, reg, max_steps=1, tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "max_steps"
    assert result.answer == MAX_STEPS_SAFETY_MESSAGE
    assert llm.calls == 1
    assert all(event.node != "force_summary" for event in runner.tracer.events)


@pytest.mark.asyncio
async def test_parse_error_terminates(tmp_path):
    """LLM 输出无法解析为 JSON → 终止，不死循环。"""
    async def handler(args):
        return "ok"

    reg = _registry_with(handler)
    llm = FakeLLM(["这不是 JSON，只是一段普通文本"])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("问题")
    assert result.stop_reason == "parse_error"


@pytest.mark.asyncio
async def test_tool_failure_without_alternative_uses_safe_fallback(tmp_path):
    """唯一工具失败后没有证据，Evidence Critic 应安全降级。"""
    async def handler(args):
        raise RuntimeError("下游服务错误")

    reg = _registry_with(handler)  # max_retries 默认 0
    llm = FakeLLM([_tool_call("doc_rag_search"), _final("已知工具失败，如实告知")])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("问题")
    assert result.stop_reason == "insufficient_evidence"
    assert "足够证据" in result.answer
    # 工具虽失败，但调用记录仍在（用于评估工具选择）
    assert result.tool_calls == ["doc_rag_search"]
