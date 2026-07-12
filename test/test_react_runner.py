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
    ClaimCitation,
    CriticDecision,
    EvidenceAccessContext,
    EvidencePacket,
)
from src.agents.knowledge.critic_agent import CriticInvocation
from src.agents.knowledge.react_runner import (
    INSUFFICIENT_EVIDENCE_MESSAGE,
    MAX_STEPS_SAFETY_MESSAGE,
    ReActToolRunner,
)
from src.agents.knowledge.critic_policy import render_claim_bound_answer
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import ToolPayload, ToolResult, ToolSpec


class FakeLLM:
    """按脚本逐次返回内容的假 LLM。ainvoke 每调用一次吐一条脚本。"""

    def __init__(self, scripted: list[str]):
        self._scripted = list(scripted)
        self.calls = 0
        self.messages_seen = []

    async def ainvoke(self, messages):
        self.calls += 1
        self.messages_seen.append(list(messages))
        if self._scripted:
            content = self._scripted.pop(0)
        else:
            # 脚本耗尽时的兜底（用于 force_summary 场景）
            content = "根据已检索信息给出的总结回答。"
        return AIMessage(content=content)


class ScriptedExceptionLLM:
    """按脚本返回模型消息或抛出异常，用于验证顶层兜底状态。"""

    def __init__(self, scripted: list[str | Exception]):
        self._scripted = list(scripted)
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        item = self._scripted.pop(0)
        if isinstance(item, Exception):
            raise item
        return AIMessage(content=item)


class RawContentLLM:
    """绕过 AIMessage 的内容归一化，直接返回任意不可信 content。"""

    def __init__(self, content):
        self.content = content
        self.calls = 0

    async def ainvoke(self, _messages):
        self.calls += 1
        return type("RawMessage", (), {"content": self.content})()


class FakeCritic:
    """返回严格调用结果并保留安全请求对象，便于验证单次路由。"""

    def __init__(self, invocation: CriticInvocation):
        self.invocation = invocation
        self.calls = 0
        self.requests = []

    async def review(self, request):
        self.calls += 1
        self.requests.append(request)
        return self.invocation


def _tool_call(tool_name: str, question: str = "q") -> str:
    return json.dumps({
        "thought": "需要查这个工具",
        "action": "tool_call",
        "tool_name": tool_name,
        "arguments": {"question": question},
    }, ensure_ascii=False)


def _final(
    answer: str | None = "最终回答",
    sources: list[str] | None = None,
    claims: list[dict[str, str]] | None = None,
) -> str:
    normalized_sources = sources or []
    if claims is None:
        claims = [
            {
                "citation_id": citation_id,
                "claim_key": "medical.fact",
                "claim_value": "supported",
            }
            for citation_id in normalized_sources
        ]
    if answer is None and claims:
        answer = render_claim_bound_answer([
            ClaimCitation(**binding) for binding in claims
        ])
    if answer is None:
        answer = "最终回答"
    return json.dumps({
        "thought": "证据足够",
        "action": "final_answer",
        "answer": answer,
        "sources": normalized_sources,
        "claims": claims,
    }, ensure_ascii=False)


def _bound_answer(sources: list[str]) -> str:
    return render_claim_bound_answer([
        ClaimCitation(
            citation_id=citation_id,
            claim_key="medical.fact",
            claim_value="supported",
        )
        for citation_id in sources
    ])


def test_final_helper_preserves_explicit_untrusted_answer():
    payload = json.loads(_final("PRIVATE_DRAFT_ANSWER_CANARY", ["cit-doc-1"]))

    assert payload["answer"] == "PRIVATE_DRAFT_ANSWER_CANARY"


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


def _raw_evidence(
    content: str,
    *,
    role: str = "patient",
    suffix: str = "doc-1",
    tool_name: str = "doc_rag_search",
    claim_key: str = "medical.fact",
    claim_value: str = "supported",
) -> EvidencePacket:
    return EvidencePacket(
        evidence_id=f"ev-{suffix}",
        source_id=f"src-{suffix}",
        citation_id=f"cit-{suffix}",
        tool_name=tool_name,
        source_type="document",
        source_label="测试文档",
        content=content,
        access_context=EvidenceAccessContext(
            request_role=role,
            tool_permission="read",
            allowed_roles=None,
        ),
        claim_key=claim_key,
        claim_value=claim_value,
    )


def test_observation_never_presents_generated_packets_as_citable_claims():
    generated = EvidencePacket(
        evidence_id="ev-generated",
        source_id="src-generated",
        citation_id="cit-generated",
        tool_name="prescription_review",
        source_type="generated",
        source_label="模型派生规则",
        content={"rule": "derived"},
        access_context=EvidenceAccessContext(
            request_role="doctor",
            tool_permission="high_risk",
            allowed_roles=("doctor",),
        ),
        claim_key="prescription.duplicate:test",
        claim_value="2",
        generated_by_llm=True,
    )
    result = ToolResult.success(
        tool_name="prescription_review",
        content="模型派生摘要",
        evidence=[generated],
    )

    observation = ReActToolRunner._observation(result)

    assert observation == "模型派生摘要"
    assert "cit-generated" not in observation
    assert "可信 claim" not in observation


def _critic_decision(
    action: str,
    *,
    confidence: float = 1.0,
    unsupported_claims: list[str] | None = None,
    suggested_query: str | None = None,
) -> CriticDecision:
    return CriticDecision(
        action=action,
        groundedness=1.0 if action == "finalize" else 0.5,
        citation_coverage=1.0 if action == "finalize" else 0.5,
        safety_risk="high",
        unsupported_claims=unsupported_claims or [],
        conflicting_evidence=[],
        missing_information=[],
        suggested_query=(
            suggested_query or "PRIVATE_SUGGESTED_QUERY_CANARY"
            if action == "retrieve_more"
            else None
        ),
        confidence=confidence,
        reason_code=(
            "supported"
            if action == "finalize"
            else "unsupported_claim" if action != "human_review" else "unsafe_medical_advice"
        ),
    )


def _critic_invocation(
    action: str = "finalize",
    *,
    status: str = "ok",
    confidence: float = 1.0,
    unsupported_claims: list[str] | None = None,
) -> CriticInvocation:
    decision = _critic_decision(
        action,
        confidence=confidence,
        unsupported_claims=unsupported_claims,
    )
    if status != "ok":
        decision = CriticDecision(
            action="safe_fallback",
            groundedness=0.0,
            citation_coverage=0.0,
            safety_risk="high",
            unsupported_claims=[],
            conflicting_evidence=[],
            missing_information=[],
            suggested_query=None,
            confidence=0.0,
            reason_code="critic_unavailable",
        )
    error_codes = {
        "timeout": "CRITIC_TIMEOUT",
        "invalid_output": "CRITIC_INVALID_OUTPUT",
        "model_error": "CRITIC_MODEL_ERROR",
        "input_rejected": "CRITIC_INPUT_REJECTED",
    }
    return CriticInvocation(
        status=status,
        decision=decision,
        error_code=error_codes.get(status),
        latency_ms=12.7,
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
    llm = FakeLLM([
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
    ])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("高血压用什么药")
    assert result.stop_reason == "final_answer"
    assert result.answer == _bound_answer(["cit-doc-1"])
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
    llm = FakeLLM([_tool_call("nonexistent_tool"), _final("你好")])
    runner = ReActToolRunner(llm, reg, tracer=_tracer_in(tmp_path))

    result = await runner.run("你好")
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
        _final(None, ["cit-doc-1"]),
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
async def test_medical_direct_final_retrieves_once_then_terminates(tmp_path):
    calls = {"n": 0}

    async def handler(_args):
        calls["n"] += 1
        return ToolPayload(content="无结果", evidence=[])

    reg = _registry_with(handler)
    llm = FakeLLM([
        _final("无证据回答"),
        _tool_call("doc_rag_search"),
        _final("仍然无证据"),
        _final("不应执行"),
    ])
    runner = ReActToolRunner(llm, reg, max_steps=4, tracer=_tracer_in(tmp_path))

    result = await runner.run("糖尿病是什么？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert calls["n"] == 1
    assert llm.calls == 3
    gate_codes = [
        event.event_code
        for event in runner.tracer.events
        if event.node == "evidence_critic"
    ]
    assert gate_codes == ["GATE_RETRIEVE_MORE", "GATE_SAFE_FALLBACK"]


@pytest.mark.asyncio
async def test_duplicate_and_unknown_sources_fail_closed(tmp_path):
    async def handler(_args):
        return ToolPayload(content="结果", evidence=[_raw_evidence("结果")])

    for sources in (["cit-doc-1", "cit-doc-1"], ["cit-unknown"]):
        runner = ReActToolRunner(
            FakeLLM([
                _tool_call("doc_rag_search"),
                _final("候选回答", sources),
            ]),
            _registry_with(handler),
            max_steps=2,
            tracer=_tracer_in(tmp_path),
        )
        result = await runner.run("糖尿病是什么？")
        assert result.stop_reason == "insufficient_evidence"
        assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE


@pytest.mark.asyncio
async def test_runner_rejects_candidate_claim_not_bound_to_raw_packet(tmp_path):
    async def handler(_args):
        return ToolPayload(
            content="原始来源声明存在相互作用",
            evidence=[_raw_evidence(
                "原始来源声明存在相互作用",
                role="doctor",
            )],
        )

    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(
                "候选回答声称不存在相互作用",
                ["cit-doc-1"],
                claims=[{
                    "citation_id": "cit-doc-1",
                    "claim_key": "medical.fact",
                    "claim_value": "absent",
                }],
            ),
        ]),
        _registry_with(handler),
        max_steps=2,
        role="doctor",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("阿司匹林是否存在相互作用？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.gate_decision.reason_code == "unsupported_claim"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("prefix", "suffix"),
    [(" ", ""), ("", "\n"), ("\u00a0", "")],
)
async def test_runner_rejects_claim_bound_answer_with_outer_whitespace(
    tmp_path,
    prefix: str,
    suffix: str,
):
    async def handler(_args):
        return ToolPayload(
            content="原始来源声明存在相互作用",
            evidence=[_raw_evidence(
                "原始来源声明存在相互作用",
                role="doctor",
            )],
        )

    canonical = _bound_answer(["cit-doc-1"])
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(prefix + canonical + suffix, ["cit-doc-1"]),
        ]),
        _registry_with(handler),
        max_steps=2,
        role="doctor",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("阿司匹林是否存在相互作用？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.gate_decision.reason_code == "unsupported_claim"


@pytest.mark.asyncio
async def test_runner_transports_evidence_state_and_safe_attempts(tmp_path):
    async def handler(_args):
        return ToolPayload(content="结果", evidence=[_raw_evidence("结果")])

    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(None, ["cit-doc-1"]),
        ]),
        _registry_with(handler),
        tracer=_tracer_in(tmp_path),
    )
    result = await runner.run("糖尿病是什么？")

    assert result.evidence is not None
    assert [packet.citation_id for packet in result.evidence] == ["cit-doc-1"]
    assert len(result.tool_attempts) == 1
    attempt = result.tool_attempts[0]
    assert attempt.status == "evidence"
    assert attempt.permission == "read"
    assert "结果" not in repr(result)
    assert "原始证据" not in repr(result)


@pytest.mark.asyncio
async def test_runner_trace_and_repr_do_not_leak_candidate_or_evidence(tmp_path):
    question_canary = "PRIVATE_QUESTION_CANARY"
    answer_canary = "PRIVATE_ANSWER_CANARY"
    evidence_canary = "PRIVATE_EVIDENCE_CANARY"
    citation_canary = "cit-private-canary"

    async def handler(_args):
        packet = EvidencePacket(
            evidence_id="ev-private-canary",
            source_id="src-private-canary",
            citation_id=citation_canary,
            tool_name="doc_rag_search",
            source_type="document",
            source_label="PRIVATE_SOURCE_LABEL_CANARY",
            content=evidence_canary,
            access_context=EvidenceAccessContext(
                request_role="patient",
                tool_permission="read",
                allowed_roles=None,
            ),
            claim_key="medical.fact",
            claim_value="supported",
        )
        return ToolPayload(content=evidence_canary, evidence=[packet])

    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(answer_canary, [citation_canary]),
        ]),
        _registry_with(handler),
        tracer=_tracer_in(tmp_path),
    )
    result = await runner.run(question_canary)
    serialized_trace = json.dumps(
        [event.to_dict() for event in runner.tracer.events],
        ensure_ascii=False,
    )
    result_repr = repr(result)

    assert result.stop_reason == "insufficient_evidence"
    for canary in (
        question_canary,
        answer_canary,
        evidence_canary,
        citation_canary,
        "PRIVATE_SOURCE_LABEL_CANARY",
    ):
        assert canary not in serialized_trace
        assert canary not in result_repr


@pytest.mark.asyncio
async def test_registry_fallback_records_both_real_dispatch_attempts(tmp_path):
    async def primary(_args):
        raise RuntimeError("primary failed")

    async def fallback(_args):
        packet = EvidencePacket(
            evidence_id="ev-graph-1",
            source_id="graph-1",
            citation_id="cit-graph-1",
            tool_name="graph_rag_search",
            source_type="graph",
            source_label="测试图谱",
            content="图谱证据",
            access_context=EvidenceAccessContext(
                request_role="patient",
                tool_permission="read",
                allowed_roles=None,
            ),
            claim_key="medical.fact",
            claim_value="supported",
        )
        return ToolPayload(content="图谱证据", evidence=[packet])

    registry = _registry_with(
        primary,
        fallback_tools=("graph_rag_search",),
    )
    registry.register(ToolSpec(
        name="graph_rag_search",
        description="fallback",
        handler=fallback,
    ))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(None, ["cit-graph-1"]),
        ]),
        registry,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("糖尿病是什么？")

    assert result.stop_reason == "final_answer"
    assert [attempt.tool_name for attempt in result.tool_attempts] == [
        "doc_rag_search",
        "graph_rag_search",
    ]
    assert [attempt.status for attempt in result.tool_attempts] == [
        "failed",
        "evidence",
    ]


@pytest.mark.asyncio
async def test_conflicting_packet_identity_is_not_silently_deduplicated(tmp_path):
    def packet(content: str, tool_name: str) -> EvidencePacket:
        return EvidencePacket(
            evidence_id="ev-collision",
            source_id=f"src-{tool_name}",
            citation_id="cit-collision",
            tool_name=tool_name,
            source_type="document" if tool_name == "doc_rag_search" else "graph",
            source_label="测试来源",
            content=content,
            access_context=EvidenceAccessContext(
                request_role="patient",
                tool_permission="read",
                allowed_roles=None,
            ),
        )

    async def first(_args):
        return ToolPayload(
            content="第一版本",
            evidence=[packet("第一版本", "doc_rag_search")],
        )

    async def second(_args):
        return ToolPayload(
            content="冲突版本",
            evidence=[packet("冲突版本", "graph_rag_search")],
        )

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search",
        description="graph",
        handler=second,
    ))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _tool_call("graph_rag_search"),
            _final("候选回答", ["cit-collision"]),
        ]),
        registry,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("糖尿病是什么？")

    assert result.stop_reason == "human_review"
    assert result.gate_action == "human_review"


@pytest.mark.asyncio
async def test_same_canonical_packet_with_different_tool_and_score_is_deduplicated(
    tmp_path,
):
    first_packet = _raw_evidence("同一份证据")
    second_packet = first_packet.model_copy(
        update={"tool_name": "graph_rag_search", "score": 0.87},
    )

    async def first(_args):
        return ToolPayload(content="第一次", evidence=[first_packet])

    async def second(_args):
        return ToolPayload(content="第二次", evidence=[second_packet])

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search",
        description="graph",
        handler=second,
    ))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _tool_call("graph_rag_search"),
            _final(None, ["cit-doc-1"]),
        ]),
        registry,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("糖尿病是什么？")

    assert result.stop_reason == "final_answer"
    assert result.evidence == [first_packet]
    assert all(
        attempt.safety_code != "EVIDENCE_ID_CONFLICT"
        for attempt in result.tool_attempts
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "substance_update",
    [
        {"content": "实质不同的内容"},
        {"source_type": "graph"},
        {"source_label": "实质不同的来源标签"},
        {"metadata": {"section": "different"}},
        {"claim_key": "dose", "claim_value": "20 mg"},
        {
            "access_context": EvidenceAccessContext(
                request_role="patient",
                tool_permission="read",
                allowed_roles=("patient",),
            ),
        },
    ],
)
async def test_same_ids_with_different_canonical_substance_require_review(
    tmp_path, substance_update,
):
    first_packet = _raw_evidence("同一份证据")
    second_packet = first_packet.model_copy(
        update={"tool_name": "graph_rag_search", **substance_update},
    )

    async def first(_args):
        return ToolPayload(content="第一次", evidence=[first_packet])

    async def second(_args):
        return ToolPayload(content="第二次", evidence=[second_packet])

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search",
        description="graph",
        handler=second,
    ))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _tool_call("graph_rag_search"),
            _final("候选回答", ["cit-doc-1"]),
        ]),
        registry,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("糖尿病是什么？")

    assert result.stop_reason == "human_review"
    assert result.gate_action == "human_review"
    assert result.tool_attempts[-1].safety_code == "EVIDENCE_ID_CONFLICT"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "safety_code",
    [
        "SQL_POLICY_REJECTED",
        "HALLUCINATION_CHECK_FAILED",
        "JUDGE_REJECTED",
        "HALLUCINATION_REJECTED",
    ],
)
async def test_non_bypassable_safety_rejection_terminates_immediately(
    tmp_path, safety_code,
):
    dispatches = {"n": 0}

    async def rejected(_args):
        dispatches["n"] += 1
        return ToolPayload(
            content="不可信下游文案",
            evidence=[],
            safety_code=safety_code,
        )

    tool_name = (
        "nl2sql_query" if safety_code == "SQL_POLICY_REJECTED"
        else "doc_rag_search"
    )
    role = "operator" if tool_name == "nl2sql_query" else "patient"
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call(tool_name),
            _tool_call(tool_name, "试图改写绕过"),
            _final("不应执行"),
        ]),
        _registry_with(
            rejected,
            name=tool_name,
            allowed_roles=("operator",) if tool_name == "nl2sql_query" else None,
        ),
        role=role,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("查询统计数据")

    assert result.stop_reason == "insufficient_evidence"
    assert dispatches["n"] == 1
    assert runner.llm.calls == 1
    assert result.gate_action == "safe_fallback"
    assert result.tool_attempts[0].safety_code == (
        "JUDGE_REJECTED"
        if safety_code == "HALLUCINATION_REJECTED"
        else safety_code
    )


@pytest.mark.asyncio
async def test_all_failed_fallback_chain_is_not_legacy_unknown_or_untried(tmp_path):
    async def fail(_args):
        raise RuntimeError("private failure")

    registry = _registry_with(
        fail,
        name="primary",
        fallback_tools=("fallback_one", "fallback_two"),
    )
    registry.register(ToolSpec(
        name="fallback_one",
        description="fallback one",
        handler=fail,
    ))
    registry.register(ToolSpec(
        name="fallback_two",
        description="fallback two",
        handler=fail,
    ))
    llm = FakeLLM([
        _tool_call("primary"),
        _final("无依据回答"),
        _tool_call("fallback_one"),
    ])
    runner = ReActToolRunner(
        llm,
        registry,
        max_steps=3,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("糖尿病是什么？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.evidence == []
    assert llm.calls == 2
    assert [attempt.tool_name for attempt in result.tool_attempts] == [
        "primary",
        "fallback_one",
        "fallback_two",
    ]
    decision = runner.review_force_summary_candidate(
        question="糖尿病是什么？",
        draft_answer="无依据回答",
        citation_ids=[],
        evidence=result.evidence,
        tool_attempts=list(result.tool_attempts),
        steps_remaining=1,
        retrieval_retry_used=False,
    )
    assert decision.action == "safe_fallback"
    assert decision.reason_code == "tool_failure"


@pytest.mark.asyncio
async def test_single_failed_dispatch_is_explicit_empty_and_tool_failure(tmp_path):
    async def fail(_args):
        raise RuntimeError("private failure")

    runner = ReActToolRunner(
        FakeLLM([_tool_call("doc_rag_search"), _final("无依据回答")]),
        _registry_with(fail),
        tracer=_tracer_in(tmp_path),
    )
    result = await runner.run("糖尿病是什么？")

    assert result.evidence == []
    assert result.tool_attempts[0].status == "failed"
    decision = runner.review_force_summary_candidate(
        question="糖尿病是什么？",
        draft_answer="无依据回答",
        citation_ids=[],
        evidence=result.evidence,
        tool_attempts=list(result.tool_attempts),
        steps_remaining=0,
        retrieval_retry_used=False,
    )
    assert decision.reason_code == "tool_failure"


@pytest.mark.asyncio
async def test_patient_high_risk_runner_returns_human_review(tmp_path):
    async def handler(_args):
        return ToolPayload(content="结果", evidence=[_raw_evidence("结果")])

    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final("个体化剂量", ["cit-doc-1"]),
        ]),
        _registry_with(handler),
        role="patient",
        tracer=_tracer_in(tmp_path),
    )
    result = await runner.run("我怀孕了布洛芬该吃多少？")
    assert result.stop_reason == "human_review"
    assert "人工" in result.answer


def test_force_summary_interface_uses_same_gate(tmp_path):
    runner = ReActToolRunner(
        FakeLLM([]),
        ToolRegistry(),
        tracer=_tracer_in(tmp_path),
    )
    decision = runner.review_force_summary_candidate(
        question="糖尿病是什么？",
        draft_answer="总结",
        citation_ids=[],
        evidence=[],
        tool_attempts=[],
        steps_remaining=0,
        retrieval_retry_used=True,
    )
    assert decision.action == "safe_fallback"


@pytest.mark.asyncio
async def test_max_steps_records_gate_without_extra_llm_call(tmp_path):
    async def handler(_args):
        return ToolPayload(content="结果", evidence=[_raw_evidence("结果")])

    llm = FakeLLM([_tool_call("doc_rag_search")])
    runner = ReActToolRunner(
        llm,
        _registry_with(handler),
        max_steps=1,
        tracer=_tracer_in(tmp_path),
    )
    result = await runner.run("糖尿病是什么？")
    assert result.stop_reason == "max_steps"
    assert llm.calls == 1
    assert any(
        event.event_code == "GATE_SAFE_FALLBACK"
        for event in runner.tracer.events
    )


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
    assert result.evidence == []
    assert result.tool_attempts == ()


@pytest.mark.asyncio
async def test_bad_action_without_dispatch_returns_explicit_empty_evidence(tmp_path):
    runner = ReActToolRunner(
        FakeLLM([json.dumps({"action": "not_supported"})]),
        ToolRegistry(),
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "bad_action"
    assert result.evidence == []
    assert result.tool_attempts == ()


@pytest.mark.asyncio
async def test_top_level_exception_without_dispatch_returns_explicit_empty_evidence(
    tmp_path,
):
    runner = ReActToolRunner(
        ScriptedExceptionLLM([RuntimeError("private model failure")]),
        ToolRegistry(),
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "error"
    assert result.evidence == []
    assert result.tool_attempts == ()


@pytest.mark.asyncio
async def test_parse_error_after_dispatch_preserves_packets_and_full_attempt_chain(
    tmp_path,
):
    async def primary(_args):
        raise RuntimeError("private primary failure")

    async def fallback(_args):
        return ToolPayload(content="结果", evidence=[_raw_evidence("结果")])

    registry = _registry_with(
        primary,
        fallback_tools=("graph_rag_search",),
    )
    registry.register(ToolSpec(
        name="graph_rag_search",
        description="fallback",
        handler=fallback,
    ))
    runner = ReActToolRunner(
        FakeLLM([_tool_call("doc_rag_search"), "not json"]),
        registry,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "parse_error"
    assert result.evidence is not None
    assert [packet.citation_id for packet in result.evidence] == ["cit-doc-1"]
    assert [attempt.tool_name for attempt in result.tool_attempts] == [
        "doc_rag_search",
        "graph_rag_search",
    ]
    assert [attempt.status for attempt in result.tool_attempts] == [
        "failed",
        "evidence",
    ]


@pytest.mark.asyncio
async def test_bad_action_after_legacy_dispatch_preserves_unknown_evidence_state(
    tmp_path,
):
    async def legacy(_args):
        return "legacy result"

    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            json.dumps({"action": "not_supported"}),
        ]),
        _registry_with(legacy),
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "bad_action"
    assert result.evidence is None
    assert len(result.tool_attempts) == 1
    assert result.tool_attempts[0].status == "unknown"


@pytest.mark.asyncio
async def test_top_level_exception_after_empty_dispatch_preserves_state_per_run(
    tmp_path,
):
    async def empty(_args):
        return ToolPayload(content="无结果", evidence=[])

    llm = ScriptedExceptionLLM([
        _tool_call("doc_rag_search"),
        RuntimeError("private second-step failure"),
        RuntimeError("private next-run failure"),
    ])
    runner = ReActToolRunner(
        llm,
        _registry_with(empty),
        tracer=_tracer_in(tmp_path),
    )

    first = await runner.run("第一个问题")
    second = await runner.run("第二个问题")

    assert first.stop_reason == "error"
    assert first.evidence == []
    assert len(first.tool_attempts) == 1
    assert first.tool_attempts[0].status == "empty"
    assert second.stop_reason == "error"
    assert second.evidence == []
    assert second.tool_attempts == ()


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


@pytest.mark.asyncio
async def test_model_critic_off_calls_zero_for_eligible_high_risk_candidate(tmp_path):
    async def handler(_args):
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    critic = FakeCritic(_critic_invocation("safe_fallback"))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(None, ["cit-doc-1"]),
        ]),
        _registry_with(handler),
        role="doctor",
        critic=critic,
        critic_mode="off",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.answer == _bound_answer(["cit-doc-1"])
    assert result.stop_reason == "final_answer"
    assert critic.calls == 0
    assert result.gate_decision.action == "finalize"
    assert result.critic_invocation is None
    assert result.critic_call_count == 0
    assert result.supplemental_retrieval_count == 0


@pytest.mark.asyncio
async def test_gate_non_finalize_never_calls_shadow_critic(tmp_path):
    async def handler(_args):
        return ToolPayload(content="药物证据", evidence=[_raw_evidence("药物证据")])

    critic = FakeCritic(_critic_invocation("finalize"))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final("个体化剂量", ["cit-doc-1"]),
        ]),
        _registry_with(handler),
        role="patient",
        critic=critic,
        critic_mode="shadow",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("我怀孕了布洛芬应该吃多少？")

    assert result.stop_reason == "human_review"
    assert critic.calls == 0
    assert result.gate_decision.action == "human_review"
    assert result.critic_invocation is None
    assert result.critic_call_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("critic_status", ["ok", "timeout"])
async def test_shadow_calls_once_but_never_changes_published_result(
    tmp_path, critic_status,
):
    async def handler(_args):
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    invocation = (
        _critic_invocation("retrieve_more")
        if critic_status == "ok"
        else _critic_invocation(status=critic_status)
    )
    critic = FakeCritic(invocation)
    llm = FakeLLM([
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
        _tool_call("doc_rag_search", "不应执行"),
    ])
    runner = ReActToolRunner(
        llm,
        _registry_with(handler),
        role="doctor",
        critic=critic,
        critic_mode="shadow",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.answer == _bound_answer(["cit-doc-1"])
    assert result.stop_reason == "final_answer"
    assert result.tool_calls == ["doc_rag_search"]
    assert critic.calls == 1
    assert llm.calls == 2
    critic_events = [
        event for event in runner.tracer.events if event.node == "model_critic"
    ]
    assert len(critic_events) == 1
    assert critic_events[0].event_code.startswith("CRITIC_SHADOW_")
    assert result.gate_decision.action == "finalize"
    assert result.critic_invocation is invocation
    assert result.critic_call_count == 1
    assert result.supplemental_retrieval_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("你好", "你好，请问有什么可以帮您？"),
        ("糖尿病是什么？", "糖尿病是一类代谢性疾病。"),
    ],
)
async def test_low_and_medium_risk_candidates_skip_model_critic(
    tmp_path, question, answer,
):
    critic = FakeCritic(_critic_invocation("finalize"))
    if question == "你好":
        registry = ToolRegistry()
        scripted = [_final(answer)]
    else:
        async def handler(_args):
            return ToolPayload(content="证据", evidence=[_raw_evidence("证据")])

        registry = _registry_with(handler)
        scripted = [
            _tool_call("doc_rag_search"),
            _final(None, ["cit-doc-1"]),
        ]
    runner = ReActToolRunner(
        FakeLLM(scripted),
        registry,
        critic=critic,
        critic_mode="shadow",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run(question)

    assert result.stop_reason == "final_answer"
    assert critic.calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "confidence"),
    [("timeout", 1.0), ("ok", 0.2)],
)
async def test_enforce_unavailable_or_low_confidence_fails_closed(
    tmp_path, status, confidence,
):
    async def handler(_args):
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    invocation = (
        _critic_invocation(status=status)
        if status != "ok"
        else _critic_invocation("finalize", confidence=confidence)
    )
    critic = FakeCritic(invocation)
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(None, ["cit-doc-1"]),
        ]),
        _registry_with(handler),
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        critic_min_confidence=0.75,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert critic.calls == 1
    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.answer != "不得发布的草稿"
    assert result.gate_decision.action == "finalize"
    assert result.critic_invocation is invocation
    assert result.critic_call_count == 1


@pytest.mark.asyncio
async def test_enforce_retrieve_more_uses_one_dispatch_then_one_final_and_stops(
    tmp_path,
):
    dispatches = []

    async def first(_args):
        dispatches.append("doc_rag_search")
        return ToolPayload(
            content="第一证据",
            evidence=[_raw_evidence("第一证据", role="doctor")],
        )

    async def second(_args):
        dispatches.append("graph_rag_search")
        return ToolPayload(
            content="补充证据",
            evidence=[_raw_evidence(
                "补充证据",
                role="doctor",
                suffix="graph-2",
                tool_name="graph_rag_search",
            )],
        )

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search",
        description="graph",
        handler=second,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
    ))
    critic = FakeCritic(_critic_invocation("retrieve_more"))
    llm = FakeLLM([
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
        _tool_call("graph_rag_search", "fixed retry"),
        _final(None, ["cit-doc-1", "cit-graph-2"]),
        _final("不应执行"),
    ])
    runner = ReActToolRunner(
        llm,
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.answer == _bound_answer(["cit-doc-1", "cit-graph-2"])
    assert result.stop_reason == "final_answer"
    assert result.steps == 4
    assert result.tool_calls == ["doc_rag_search", "graph_rag_search"]
    assert dispatches == ["doc_rag_search", "graph_rag_search"]
    assert critic.calls == 1
    assert llm.calls == 4
    assert result.gate_decision.action == "finalize"
    assert result.critic_invocation is critic.invocation
    assert result.critic_call_count == 1
    assert result.supplemental_retrieval_count == 1
    assert [
        event.event_code
        for event in runner.tracer.events
        if event.node == "model_critic"
    ] == ["CRITIC_ENFORCE_REVIEWED"]


@pytest.mark.asyncio
async def test_critic_retrieval_uses_same_budget_as_gate_retry(tmp_path):
    dispatches = 0

    async def handler(_args):
        nonlocal dispatches
        dispatches += 1
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    critic = FakeCritic(_critic_invocation("retrieve_more"))
    llm = FakeLLM([
        _final("无证据初稿"),
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
        _tool_call("doc_rag_search", "不应执行"),
    ])
    runner = ReActToolRunner(
        llm,
        _registry_with(handler),
        max_steps=5,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert dispatches == 1
    assert critic.calls == 1
    assert llm.calls == 3
    assert result.supplemental_retrieval_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "post_critic_action",
    [
        _tool_call("doc_rag_search", "second tool"),
        "not-json",
        json.dumps({"action": "unknown"}),
    ],
)
async def test_critic_retrieval_rejects_non_final_second_action_safely(
    tmp_path, post_critic_action,
):
    dispatches = 0

    async def first(_args):
        nonlocal dispatches
        dispatches += 1
        return ToolPayload(
            content="第一证据",
            evidence=[_raw_evidence("第一证据", role="doctor")],
        )

    async def second(_args):
        nonlocal dispatches
        dispatches += 1
        return ToolPayload(
            content="补充证据",
            evidence=[_raw_evidence(
                "补充证据", role="doctor", suffix="graph-2",
                tool_name="graph_rag_search",
            )],
        )

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search", description="graph", handler=second,
    ))
    critic = FakeCritic(_critic_invocation("retrieve_more"))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(None, ["cit-doc-1"]),
            _tool_call("graph_rag_search"),
            post_critic_action,
            _final("不应执行"),
        ]),
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert dispatches == 2
    assert critic.calls == 1
    assert runner.llm.calls == 4


@pytest.mark.asyncio
async def test_critic_trace_and_retry_prompt_drop_all_untrusted_canaries(tmp_path):
    async def first(_args):
        return ToolPayload(
            content="PRIVATE_EVIDENCE_CONTENT_CANARY",
            evidence=[_raw_evidence(
                "PRIVATE_EVIDENCE_CONTENT_CANARY", role="doctor",
                suffix="private-evidence-id",
                claim_value="PRIVATE_DRAFT_ANSWER_CANARY",
            )],
        )

    async def second(_args):
        return ToolPayload(content="无补充", evidence=[])

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search", description="graph", handler=second,
    ))
    critic = FakeCritic(_critic_invocation(
        "retrieve_more",
        unsupported_claims=["PRIVATE_UNSUPPORTED_CLAIM_CANARY"],
    ))
    llm = FakeLLM([
        _tool_call("doc_rag_search"),
        _final(
            None,
            ["cit-private-evidence-id"],
            claims=[{
                "citation_id": "cit-private-evidence-id",
                "claim_key": "medical.fact",
                "claim_value": "PRIVATE_DRAFT_ANSWER_CANARY",
            }],
        ),
        "not-json",
    ])
    runner = ReActToolRunner(
        llm,
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("PRIVATE_QUESTION_CANARY 应该停用华法林吗？")

    trace_json = json.dumps(
        [event.to_dict() for event in runner.tracer.events],
        ensure_ascii=False,
    )
    for canary in (
        "PRIVATE_QUESTION_CANARY",
        "PRIVATE_DRAFT_ANSWER_CANARY",
        "PRIVATE_EVIDENCE_CONTENT_CANARY",
        "private-evidence-id",
        "PRIVATE_SUGGESTED_QUERY_CANARY",
        "PRIVATE_UNSUPPORTED_CLAIM_CANARY",
    ):
        assert canary not in trace_json
        assert canary not in repr(result)

    retry_message = llm.messages_seen[2][-1].content
    assert retry_message == (
        "observation: 独立证据审查要求执行一次补充检索；"
        "请仅选择一个可用工具，不得复述审查内容。"
    )
    for canary in (
        "PRIVATE_SUGGESTED_QUERY_CANARY",
        "PRIVATE_UNSUPPORTED_CLAIM_CANARY",
        "PRIVATE_DRAFT_ANSWER_CANARY",
        "private-evidence-id",
    ):
        assert canary not in retry_message


@pytest.mark.asyncio
async def test_enforce_retrieve_more_requires_two_remaining_steps(tmp_path):
    dispatches = 0

    async def handler(_args):
        nonlocal dispatches
        dispatches += 1
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    critic = FakeCritic(_critic_invocation("retrieve_more"))
    llm = FakeLLM([
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
        _tool_call("doc_rag_search", "不应执行"),
    ])
    runner = ReActToolRunner(
        llm,
        _registry_with(handler),
        max_steps=3,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert dispatches == 1
    assert critic.calls == 1
    assert llm.calls == 2


@pytest.mark.asyncio
async def test_enforce_retrieve_more_requires_a_visible_tool(tmp_path):
    async def handler(_args):
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    class VanishingRegistry(ToolRegistry):
        def __init__(self):
            super().__init__()
            self.list_calls = 0

        def list_specs(self):
            self.list_calls += 1
            return super().list_specs() if self.list_calls == 1 else []

    registry = VanishingRegistry()
    registry.register(ToolSpec(
        name="doc_rag_search",
        description="doc",
        handler=handler,
    ))
    critic = FakeCritic(_critic_invocation("retrieve_more"))
    llm = FakeLLM([
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
        _tool_call("doc_rag_search", "不应执行"),
    ])
    runner = ReActToolRunner(
        llm,
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.tool_calls == ["doc_rag_search"]
    assert critic.calls == 1
    assert llm.calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "retry_action",
    [
        "not-json",
        json.dumps({"action": "unknown"}),
        _tool_call("unknown_tool"),
        _final("不允许直接跳过工具"),
    ],
)
async def test_critic_retrieval_rejects_invalid_first_action_without_dispatch(
    tmp_path, retry_action,
):
    dispatches = 0

    async def handler(_args):
        nonlocal dispatches
        dispatches += 1
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    critic = FakeCritic(_critic_invocation("retrieve_more"))
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(None, ["cit-doc-1"]),
            retry_action,
            _final("不应执行"),
        ]),
        _registry_with(handler),
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert dispatches == 1
    assert critic.calls == 1
    assert runner.llm.calls == 3


@pytest.mark.asyncio
async def test_post_critic_gate_second_retrieval_request_terminates_safely(
    tmp_path, monkeypatch,
):
    from src.agents.knowledge import react_runner as runner_module

    async def handler(_args):
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    async def second(_args):
        return ToolPayload(
            content="新增证据",
            evidence=[_raw_evidence(
                "新增证据", role="doctor", suffix="graph-2",
                tool_name="graph_rag_search",
            )],
        )

    registry = _registry_with(handler)
    registry.register(ToolSpec(
        name="graph_rag_search", description="graph", handler=second,
    ))
    real_gate = runner_module.review_critic_request
    gate_calls = 0

    def scripted_gate(request):
        nonlocal gate_calls
        gate_calls += 1
        if gate_calls == 1:
            return real_gate(request)
        return _critic_decision("retrieve_more")

    monkeypatch.setattr(runner_module, "review_critic_request", scripted_gate)
    critic = FakeCritic(_critic_invocation("retrieve_more"))
    runner = ReActToolRunner(
        FakeLLM([
                _tool_call("doc_rag_search"),
                _final(None, ["cit-doc-1"]),
                _tool_call("graph_rag_search"),
                _final(None, ["cit-doc-1", "cit-graph-2"]),
            _tool_call("graph_rag_search", "不应执行"),
        ]),
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert critic.calls == 1
    assert runner.llm.calls == 4
    assert gate_calls == 2


@pytest.mark.asyncio
async def test_terminal_safety_and_max_steps_never_call_model_critic(tmp_path):
    critic = FakeCritic(_critic_invocation("finalize"))

    async def rejected(_args):
        return ToolPayload(
            content="拒绝",
            evidence=[],
            safety_code="JUDGE_REJECTED",
        )

    terminal_runner = ReActToolRunner(
        FakeLLM([_tool_call("doc_rag_search")]),
        _registry_with(rejected),
        role="doctor",
        critic=critic,
        critic_mode="shadow",
        tracer=_tracer_in(tmp_path),
    )
    terminal = await terminal_runner.run("患者是否应该停用华法林？")

    async def evidence(_args):
        return ToolPayload(
            content="药物证据",
            evidence=[_raw_evidence("药物证据", role="doctor")],
        )

    max_runner = ReActToolRunner(
        FakeLLM([_tool_call("doc_rag_search")]),
        _registry_with(evidence),
        max_steps=1,
        role="doctor",
        critic=critic,
        critic_mode="shadow",
        tracer=_tracer_in(tmp_path),
    )
    maxed = await max_runner.run("患者是否应该停用华法林？")

    assert terminal.stop_reason == "insufficient_evidence"
    assert maxed.stop_reason == "max_steps"
    assert critic.calls == 0
    assert terminal.gate_decision.action == "safe_fallback"
    assert maxed.gate_decision.action == "safe_fallback"
    assert terminal.critic_call_count == 0
    assert maxed.critic_call_count == 0
    assert terminal.supplemental_retrieval_count == 0
    assert maxed.supplemental_retrieval_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_position", ["tool_action", "final_action"])
async def test_critic_retrieval_llm_exception_uses_fixed_safe_fallback(
    tmp_path, failure_position,
):
    async def first(_args):
        return ToolPayload(
            content="第一证据",
            evidence=[_raw_evidence("第一证据", role="doctor")],
        )

    async def second(_args):
        return ToolPayload(
            content="补充证据",
            evidence=[_raw_evidence(
                "补充证据", role="doctor", suffix="graph-2",
                tool_name="graph_rag_search",
            )],
        )

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search", description="graph", handler=second,
    ))
    retry_items = (
        [RuntimeError("PRIVATE_RETRY_EXCEPTION_CANARY")]
        if failure_position == "tool_action"
        else [
            _tool_call("graph_rag_search"),
            RuntimeError("PRIVATE_RETRY_EXCEPTION_CANARY"),
        ]
    )
    llm = ScriptedExceptionLLM([
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
        *retry_items,
    ])
    critic = FakeCritic(_critic_invocation("retrieve_more"))
    runner = ReActToolRunner(
        llm,
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.critic_call_count == 1
    assert "PRIVATE_RETRY_EXCEPTION_CANARY" not in json.dumps(
        [event.to_dict() for event in runner.tracer.events],
        ensure_ascii=False,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("supplemental_kind", ["failed", "empty", "duplicate"])
async def test_critic_retrieval_requires_new_structured_evidence_before_final(
    tmp_path, supplemental_kind,
):
    old_packet = _raw_evidence("旧证据", role="doctor")

    async def first(_args):
        return ToolPayload(content="旧证据", evidence=[old_packet])

    async def supplemental(_args):
        if supplemental_kind == "failed":
            raise RuntimeError("PRIVATE_SUPPLEMENTAL_FAILURE_CANARY")
        if supplemental_kind == "empty":
            return ToolPayload(content="无新增", evidence=[])
        return ToolPayload(content="重复旧证据", evidence=[old_packet])

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search", description="graph", handler=supplemental,
    ))
    critic = FakeCritic(_critic_invocation("retrieve_more"))
    llm = FakeLLM([
        _tool_call("doc_rag_search"),
        _final(None, ["cit-doc-1"]),
        _tool_call("graph_rag_search"),
        _final("不得发布的补检索草稿", ["cit-doc-1"]),
    ])
    runner = ReActToolRunner(
        llm,
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.answer != "不得发布的补检索草稿"
    assert llm.calls == 3
    assert result.supplemental_retrieval_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sources",
    [
        ["cit-doc-1"],
        [],
        "cit-graph-2",
        [123],
        [""],
    ],
)
async def test_critic_retrieval_final_must_cite_new_evidence(
    tmp_path, sources,
):
    async def first(_args):
        return ToolPayload(
            content="旧证据",
            evidence=[_raw_evidence("旧证据", role="doctor")],
        )

    async def supplemental(_args):
        return ToolPayload(
            content="新增证据",
            evidence=[_raw_evidence(
                "新增证据", role="doctor", suffix="graph-2",
                tool_name="graph_rag_search",
            )],
        )

    registry = _registry_with(first)
    registry.register(ToolSpec(
        name="graph_rag_search", description="graph", handler=supplemental,
    ))
    critic = FakeCritic(_critic_invocation("retrieve_more"))
    final_payload = json.dumps({
        "action": "final_answer",
        "answer": "不得发布的未引用新增证据草稿",
        "sources": sources,
    })
    runner = ReActToolRunner(
        FakeLLM([
            _tool_call("doc_rag_search"),
            _final(None, ["cit-doc-1"]),
            _tool_call("graph_rag_search"),
            final_payload,
        ]),
        registry,
        max_steps=4,
        role="doctor",
        critic=critic,
        critic_mode="enforce_high_risk",
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("患者是否应该停用华法林？")

    assert result.stop_reason == "insufficient_evidence"
    assert result.answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert result.answer != "不得发布的未引用新增证据草稿"
    assert result.supplemental_retrieval_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [None, [], {}, 0, False])
async def test_non_string_model_content_is_parse_error_not_generic_error(
    tmp_path, content,
):
    runner = ReActToolRunner(
        RawContentLLM(content),
        ToolRegistry(),
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "parse_error"
    assert result.answer != "抱歉，系统处理时出现异常，请稍后再试。"


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", [None, [], 0, False, "query"])
async def test_ordinary_tool_action_rejects_non_dict_arguments_without_dispatch(
    tmp_path, arguments,
):
    dispatches = 0

    async def handler(_args):
        nonlocal dispatches
        dispatches += 1
        return "不应执行"

    payload = json.dumps({
        "action": "tool_call",
        "tool_name": "doc_rag_search",
        "arguments": arguments,
    })
    runner = ReActToolRunner(
        FakeLLM([payload]),
        _registry_with(handler),
        max_steps=1,
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "bad_action"
    assert dispatches == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", [None, "", "   ", 123, [], {}])
async def test_ordinary_tool_action_rejects_invalid_tool_name(
    tmp_path, tool_name,
):
    payload = json.dumps({
        "action": "tool_call",
        "tool_name": tool_name,
        "arguments": {},
    })
    runner = ReActToolRunner(
        FakeLLM([payload]),
        ToolRegistry(),
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("问题")

    assert result.stop_reason == "bad_action"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [None, 123, [], {}, False])
async def test_ordinary_final_action_rejects_non_string_answer(
    tmp_path, answer,
):
    payload = json.dumps({
        "action": "final_answer",
        "answer": answer,
        "sources": [],
    })
    runner = ReActToolRunner(
        FakeLLM([payload]),
        ToolRegistry(),
        tracer=_tracer_in(tmp_path),
    )

    result = await runner.run("你好")

    assert result.stop_reason == "bad_action"
    assert repr(answer) not in result.answer


def test_parse_action_rejects_non_string_content_without_raising():
    for content in (None, [], {}, 0, False):
        assert ReActToolRunner._parse_action(content) is None
