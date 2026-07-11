# test/test_react_robustness.py
"""ReAct Runner 健壮性测试：对应 code-review Important #4。

原问题：
- final_answer 的 answer 若非字符串，.strip() 抛 AttributeError
- _decide 里 llm.ainvoke 抛异常没有被 run() 捕获，整个 run() 崩

修复目标：LLM 输出是不可信输入，任何异常输出都不应让生产入口 500，
run() 主循环有顶层兜底，返回 stop_reason="error" 的安全 ReActResult。
"""

import json

import pytest

from src.agents.knowledge.react_runner import ReActToolRunner
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import ToolSpec


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _ScriptedLLM:
    """按脚本依次返回内容的假 LLM。"""

    def __init__(self, responses):
        self._responses = list(responses)
        self._i = 0

    async def ainvoke(self, messages):
        if self._i >= len(self._responses):
            return _FakeMessage("{}")
        resp = self._responses[self._i]
        self._i += 1
        return _FakeMessage(resp)


class _RaisingLLM:
    """ainvoke 直接抛异常的假 LLM。"""

    async def ainvoke(self, messages):
        raise RuntimeError("LLM 服务异常")


def _empty_registry() -> ToolRegistry:
    return ToolRegistry()


@pytest.mark.asyncio
async def test_non_string_answer_does_not_crash():
    """非字符串候选不崩溃，未知医疗请求仍固定 fail-closed。"""
    llm = _ScriptedLLM([
        json.dumps({"action": "final_answer", "answer": 12345}),
    ])
    runner = ReActToolRunner(llm, _empty_registry(), tracer=_no_persist_tracer())
    result = await runner.run("随便问点什么")
    assert isinstance(result.answer, str)
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert "12345" not in result.answer


@pytest.mark.asyncio
async def test_null_answer_does_not_crash():
    """answer 为 null 时安全兜底，不崩。"""
    llm = _ScriptedLLM([
        json.dumps({"action": "final_answer", "answer": None}),
    ])
    runner = ReActToolRunner(llm, _empty_registry(), tracer=_no_persist_tracer())
    result = await runner.run("随便问点什么")
    assert isinstance(result.answer, str)


@pytest.mark.asyncio
async def test_llm_exception_returns_safe_result():
    """LLM 调用抛异常时 run() 不应向上抛，返回 stop_reason=error 的安全结果。"""
    runner = ReActToolRunner(_RaisingLLM(), _empty_registry(), tracer=_no_persist_tracer())
    result = await runner.run("随便问点什么")
    assert result.stop_reason == "error"
    assert isinstance(result.answer, str)
    assert result.answer  # 非空兜底文案


def _no_persist_tracer():
    from src.infra.agent_trace import AgentTracer
    return AgentTracer(persist=False)
