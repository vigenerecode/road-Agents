from __future__ import annotations

import json

import pytest
from langchain_core.messages import AIMessage

from src.agents.knowledge.critic_models import (
    EvidenceAccessContext,
    EvidencePacket,
)
from src.agents.knowledge.critic_models import CriticRequest
from src.agents.knowledge.critic_policy import review_critic_request
from src.agents.knowledge.evidence_critic import review_evidence
from src.agents.knowledge.react_runner import ReActToolRunner
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import ToolPayload, ToolSpec
from src.infra.agent_trace import AgentTracer


def test_evidence_critic_is_only_a_compatibility_alias_to_the_gate():
    assert review_evidence is review_critic_request


def test_evidence_critic_accepts_only_structured_request():
    request = CriticRequest(
        question="你好",
        role="patient",
        risk="low",
        draft_answer="你好",
        evidence=[],
        citation_ids=[],
        tool_attempts=[],
        available_tools=[],
        steps_remaining=0,
        retrieval_retry_used=False,
        termination_origin="direct_final",
    )
    assert review_evidence(request).action == "finalize"
    with pytest.raises(TypeError):
        review_evidence(tool_call_count=0)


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


def _final(answer: str, sources: list[str] | None = None) -> str:
    normalized_sources = sources or []
    return json.dumps(
        {
            "thought": "回答",
            "action": "final_answer",
            "answer": answer,
            "sources": normalized_sources,
            "claims": [
                {
                    "citation_id": citation_id,
                    "claim_key": "medical.fact",
                    "claim_value": "supported",
                }
                for citation_id in normalized_sources
            ],
        },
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
                    claim_key="medical.fact",
                    claim_value="supported",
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
            _final("medical.fact：supported [cit-graph-1]", ["cit-graph-1"]),
        ]
    )
    tracer = AgentTracer(persist=False)
    runner = ReActToolRunner(llm, _registry(), max_steps=4, tracer=tracer)

    result = await runner.run("问题")

    assert result.stop_reason == "final_answer"
    assert result.answer == "medical.fact：supported [cit-graph-1]"
    assert result.tool_calls == ["doc_rag_search", "graph_rag_search"]
    critic_events = [event for event in tracer.events if event.node == "evidence_critic"]
    assert [event.event_code for event in critic_events] == [
        "GATE_RETRIEVE_MORE",
        "GATE_FINALIZE",
    ]
