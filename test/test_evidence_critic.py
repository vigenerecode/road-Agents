from __future__ import annotations

import json

import pytest
from langchain_core.messages import AIMessage

from src.agents.knowledge.critic_models import (
    EvidenceAccessContext,
    EvidencePacket,
)
from src.agents.knowledge.evidence_critic import review_evidence
from src.agents.knowledge.react_runner import ReActToolRunner
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import ToolPayload, ToolSpec
from src.infra.agent_trace import AgentTracer


def test_critic_finalizes_with_successful_evidence():
    decision = review_evidence(
        tool_call_count=1,
        successful_evidence_count=1,
        failed_tool_count=0,
        alternative_tools_available=True,
        steps_remaining=2,
    )
    assert decision.action == "finalize"


def test_critic_requests_more_when_alternative_exists():
    decision = review_evidence(
        tool_call_count=1,
        successful_evidence_count=0,
        failed_tool_count=1,
        alternative_tools_available=True,
        steps_remaining=2,
    )
    assert decision.action == "retrieve_more"


def test_critic_uses_safe_fallback_without_alternative():
    decision = review_evidence(
        tool_call_count=1,
        successful_evidence_count=0,
        failed_tool_count=1,
        alternative_tools_available=False,
        steps_remaining=2,
    )
    assert decision.action == "safe_fallback"


def test_critic_distinguishes_all_empty_from_all_failed():
    empty_decision = review_evidence(
        tool_call_count=1,
        successful_evidence_count=0,
        failed_tool_count=0,
        alternative_tools_available=False,
        steps_remaining=2,
        empty_tool_count=1,
    )
    failed_decision = review_evidence(
        tool_call_count=1,
        successful_evidence_count=0,
        failed_tool_count=1,
        alternative_tools_available=False,
        steps_remaining=2,
        empty_tool_count=0,
    )

    assert empty_decision.action == "safe_fallback"
    assert empty_decision.reason == "all attempted tools returned no evidence"
    assert failed_decision.action == "safe_fallback"
    assert failed_decision.reason == "all attempted tools failed and no alternative remains"


def test_critic_keeps_direct_final_backward_compatible():
    decision = review_evidence(
        tool_call_count=0,
        successful_evidence_count=0,
        failed_tool_count=0,
        alternative_tools_available=True,
        steps_remaining=2,
    )
    assert decision.action == "finalize"


class ScriptedLLM:
    def __init__(self, responses: list[str]):
        self.responses = list(responses)

    async def ainvoke(self, _messages):
        return AIMessage(content=self.responses.pop(0))


def _tool_call(name: str) -> str:
    return json.dumps(
        {
            "thought": "检索证据",
            "action": "tool_call",
            "tool_name": name,
            "arguments": {"question": "q"},
        },
        ensure_ascii=False,
    )


def _final(answer: str) -> str:
    return json.dumps(
        {"thought": "回答", "action": "final_answer", "answer": answer},
        ensure_ascii=False,
    )


def _registry() -> ToolRegistry:
    registry = ToolRegistry()

    async def fail(_args):
        raise RuntimeError("downstream failed")

    async def succeed(_args):
        return ToolPayload(
            content="可靠证据",
            evidence=[
                EvidencePacket(
                    evidence_id="ev-graph-1",
                    source_id="graph-1",
                    citation_id="cit-graph-1",
                    tool_name="graph_rag_search",
                    source_type="graph",
                    source_label="测试知识图谱",
                    content="可靠证据",
                    access_context=EvidenceAccessContext(
                        request_role="patient",
                        tool_permission="read",
                        allowed_roles=None,
                    ),
                )
            ],
        )

    registry.register(ToolSpec(name="doc_rag_search", description="doc", handler=fail))
    registry.register(
        ToolSpec(name="graph_rag_search", description="graph", handler=succeed)
    )
    return registry


@pytest.mark.asyncio
async def test_runner_retrieves_more_then_finalizes():
    llm = ScriptedLLM(
        [
            _tool_call("doc_rag_search"),
            _final("过早回答"),
            _tool_call("graph_rag_search"),
            _final("基于证据的回答"),
        ]
    )
    tracer = AgentTracer(persist=False)
    runner = ReActToolRunner(llm, _registry(), max_steps=4, tracer=tracer)

    result = await runner.run("问题")

    assert result.stop_reason == "final_answer"
    assert result.answer == "基于证据的回答"
    assert result.tool_calls == ["doc_rag_search", "graph_rag_search"]
    critic_events = [event for event in tracer.events if event.node == "evidence_critic"]
    assert [event.event_code for event in critic_events] == [
        "EVIDENCE_RETRIEVE_MORE",
        "EVIDENCE_FINALIZE",
    ]
