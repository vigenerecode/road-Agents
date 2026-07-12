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


def _evidence_packet(**overrides):
    from src.agents.knowledge.critic_models import (
        EvidenceAccessContext,
        EvidencePacket,
    )

    values = {
        "evidence_id": "ev-1",
        "source_id": "doc-1",
        "citation_id": "cit-1",
        "tool_name": "knowledge_search",
        "source_type": "document",
        "source_label": "临床指南",
        "content": "完整原始证据内容",
        "score": 0.9,
        "access_context": EvidenceAccessContext(
            request_role="doctor",
            tool_permission="read",
            allowed_roles=("doctor",),
        ),
        "metadata": {"section": "diagnosis"},
        "claim_key": None,
        "claim_value": None,
        "generated_by_llm": False,
    }
    values.update(overrides)
    return EvidencePacket(**values)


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
            evidence=[],
        )

    registry = ToolRegistry()
    registry.register(_spec("empty_docs", handler))

    result = await registry.dispatch("empty_docs", {"question": "q"})

    assert result.ok is True
    assert result.content == "当前知识库中未找到相关内容。"
    assert result.evidence == []
    assert result.evidence_count == 0
    assert result.has_evidence is False


async def test_executor_normalizes_legacy_zero_count_to_explicit_empty():
    """旧 evidence_count=0 仍兼容，但归一化为显式空 packet 列表。"""

    async def handler(_args):
        return ToolPayload(content="未命中", evidence_count=0)

    registry = ToolRegistry()
    registry.register(_spec("legacy_empty", handler))

    result = await registry.dispatch("legacy_empty", {"question": "q"})

    assert result.evidence == []
    assert result.evidence_count == 0
    assert result.has_evidence is False


@pytest.mark.parametrize("legacy_content", ["legacy answer", {"answer": "x"}, ["x"]])
async def test_executor_treats_plain_legacy_results_as_unknown_and_unsafe(
    legacy_content,
):
    """旧 string/dict/list 结果不得靠内容 truthiness 推断成证据。"""

    async def handler(_args):
        return legacy_content

    registry = ToolRegistry()
    registry.register(_spec("legacy", handler))

    result = await registry.dispatch("legacy", {"question": "q"})

    assert result.ok is True
    assert result.content is legacy_content
    assert result.evidence is None
    assert result.evidence_count is None
    assert result.has_evidence is False


async def test_executor_preserves_packet_identity_content_and_safety_code():
    """结构化 packet、原始 content 与稳定 safety code 必须无损透传。"""
    packet = _evidence_packet()
    packets = [packet]
    content = {"answer": "建议立即就医", "raw": [1, 2, 3]}

    async def handler(_args):
        return ToolPayload(
            content=content,
            evidence=packets,
            safety_code="MEDICAL_SOURCE_VERIFIED",
        )

    result = await ToolExecutor().execute(
        _spec("knowledge_search", handler),
        {"question": "q"},
    )

    assert result.ok is True
    assert result.content is content
    assert result.evidence is not packets
    assert result.evidence[0] is packet
    assert result.evidence_count == 1
    assert result.safety_code == "MEDICAL_SOURCE_VERIFIED"
    assert result.has_evidence is True


def test_tool_payload_and_result_evidence_are_immutable_snapshots():
    from dataclasses import FrozenInstanceError

    packet = _evidence_packet()
    payload_input = [packet]
    result_input = [packet]
    payload = ToolPayload(content="payload", evidence=payload_input)
    result = ToolResult.success(
        tool_name="knowledge_search",
        content="result",
        evidence=result_input,
    )
    legacy_empty_payload = ToolPayload(content="empty", evidence_count=0)
    legacy_empty_result = ToolResult.success(
        tool_name="knowledge_search",
        content="empty",
        evidence_count=0,
    )

    payload_input.clear()
    result_input.append(_evidence_packet(evidence_id="ev-2", citation_id="cit-2"))

    assert payload.evidence == [packet]
    assert result.evidence == [packet]
    assert payload.evidence_count == 1
    assert result.evidence_count == 1
    assert list(payload.evidence) == [packet]
    assert list(result.evidence) == [packet]

    for owner in (payload, result, legacy_empty_payload, legacy_empty_result):
        with pytest.raises((AttributeError, TypeError)):
            owner.evidence.append(packet)
        if owner.evidence:
            with pytest.raises(TypeError):
                owner.evidence[0] = packet
            with pytest.raises(TypeError):
                del owner.evidence[0]
        with pytest.raises(FrozenInstanceError):
            owner.evidence = []


def test_tool_evidence_frozen_list_storage_cannot_be_reassigned_or_deleted():
    packet = _evidence_packet()
    owners = (
        ToolPayload(content="payload", evidence=[packet]),
        ToolResult.success(
            tool_name="knowledge_search",
            content="result",
            evidence=[packet],
        ),
    )

    for owner in owners:
        with pytest.raises(AttributeError):
            owner.evidence._items = ()
        with pytest.raises(AttributeError):
            del owner.evidence._items
        assert owner.evidence == [packet]


async def test_positive_legacy_count_without_packets_stays_fail_closed():
    """正 count 不能替代真实 packet，结构未知时必须 fail-closed。"""

    async def handler(_args):
        return ToolPayload(content="legacy claimed evidence", evidence_count=2)

    result = await ToolExecutor().execute(
        _spec("legacy_positive", handler),
        {"question": "q"},
    )

    assert result.ok is True
    assert result.evidence is None
    assert result.evidence_count == 2
    assert result.has_evidence is False


async def test_generated_only_packets_do_not_satisfy_has_evidence():
    """LLM 生成内容必须显式可区分，不能冒充原始证据。"""
    generated = _evidence_packet(
        source_type="generated",
        generated_by_llm=True,
        source_id="llm-1",
        source_label="模型生成摘要",
    )

    async def handler(_args):
        return ToolPayload(content="生成回答", evidence=[generated])

    result = await ToolExecutor().execute(
        _spec("generated_answer", handler),
        {"question": "q"},
    )

    assert result.evidence_count == 1
    assert result.has_evidence is False


async def test_mixed_packets_satisfy_has_evidence_when_raw_evidence_exists():
    raw = _evidence_packet()
    generated = _evidence_packet(
        evidence_id="ev-2",
        source_id="llm-1",
        citation_id="cit-2",
        source_type="generated",
        source_label="模型生成摘要",
        generated_by_llm=True,
    )

    async def handler(_args):
        return ToolPayload(content="组合结果", evidence=[generated, raw])

    result = await ToolExecutor().execute(
        _spec("mixed", handler),
        {"question": "q"},
    )

    assert result.has_evidence is True


def test_count_and_packet_length_mismatch_is_rejected():
    packet = _evidence_packet()

    with pytest.raises(ValueError):
        ToolPayload(content="x", evidence=[packet], evidence_count=2)
    with pytest.raises(ValueError):
        ToolResult.success(
            tool_name="knowledge_search",
            content="x",
            evidence=[packet],
            evidence_count=2,
        )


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
    """handler 异常只保留类型，原始错误文本不得进入共享 ToolResult。"""
    async def boom(args):
        raise ValueError("内部炸了")

    registry = ToolRegistry()
    registry.register(_spec("boom", boom, max_retries=0))
    result = await registry.dispatch("boom", {"question": "x"})
    assert result.ok is False
    assert result.error_type == "ValueError"
    assert result.error_message == "工具执行失败"
    assert "内部炸了" not in result.error_message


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


async def test_primary_role_denied_before_handler_execution():
    """Registry 必须在执行 primary handler 前按真实请求角色拒绝越权调用。"""
    calls = {"primary": 0}

    async def doctor_only(_args):
        calls["primary"] += 1
        return "private answer"

    registry = ToolRegistry(request_role="patient")
    registry.register(_spec(
        "doctor_only",
        doctor_only,
        permission="read",
        allowed_roles=("doctor",),
    ))

    result = await registry.dispatch("doctor_only", {"question": "q"})

    assert calls["primary"] == 0
    assert result.ok is False
    assert result.safety_code == "ROLE_ACCESS_DENIED"
    assert [attempt.tool_name for attempt in result.attempt_chain] == [
        "doctor_only",
    ]
    assert result.attempt_chain[0].status == "rejected"


async def test_dispatch_explicit_request_role_overrides_registry_default():
    calls = {"doctor_only": 0, "doctor_backup": 0}

    async def doctor_only(_args):
        calls["doctor_only"] += 1
        raise RuntimeError("primary failed")

    async def doctor_backup(_args):
        calls["doctor_backup"] += 1
        return "doctor answer"

    registry = ToolRegistry()
    registry.register(_spec(
        "doctor_only",
        doctor_only,
        permission="read",
        allowed_roles=("doctor",),
        max_retries=0,
        fallback_tools=("doctor_backup",),
    ))
    registry.register(_spec(
        "doctor_backup",
        doctor_backup,
        permission="read",
        allowed_roles=("doctor",),
    ))

    result = await registry.dispatch(
        "doctor_only",
        {"question": "q"},
        request_role="doctor",
    )

    assert result.ok is True
    assert result.content == "doctor answer"
    assert calls["doctor_only"] == 1
    assert calls["doctor_backup"] == 1


async def test_registry_transports_complete_safe_fallback_attempt_chain():
    calls = {
        "doctor_only": 0,
        "write": 0,
        "high_risk": 0,
        "safe": 0,
    }

    async def primary(_args):
        raise RuntimeError("private primary detail")

    async def doctor_only(_args):
        calls["doctor_only"] += 1
        raise RuntimeError("private doctor failure")

    async def write_fallback(_args):
        calls["write"] += 1
        raise RuntimeError("private write failure")

    async def high_risk_fallback(_args):
        calls["high_risk"] += 1
        raise RuntimeError("private high risk failure")

    async def safe_fallback(_args):
        calls["safe"] += 1
        return ToolPayload(
            content="safe answer",
            evidence=[_evidence_packet(tool_name="safe_fallback")],
        )

    registry = ToolRegistry(request_role="patient")
    registry.register(_spec(
        "primary",
        primary,
        permission="read",
        allowed_roles=("patient",),
        fallback_tools=(
            "doctor_only",
            "write_fallback",
            "high_risk_fallback",
            "safe_fallback",
        ),
    ))
    registry.register(_spec(
        "doctor_only",
        doctor_only,
        permission="read",
        allowed_roles=("doctor",),
    ))
    registry.register(_spec(
        "write_fallback",
        write_fallback,
        permission="write",
        allowed_roles=("patient",),
    ))
    registry.register(_spec(
        "high_risk_fallback",
        high_risk_fallback,
        permission="high_risk",
        allowed_roles=("patient",),
    ))
    registry.register(_spec(
        "safe_fallback",
        safe_fallback,
        permission="read",
        allowed_roles=None,
    ))

    result = await registry.dispatch("primary", {"question": "q"})

    assert calls == {
        "doctor_only": 0,
        "write": 0,
        "high_risk": 0,
        "safe": 1,
    }
    assert result.ok is True
    assert [attempt.tool_name for attempt in result.attempt_chain] == [
        "primary",
        "doctor_only",
        "write_fallback",
        "high_risk_fallback",
        "safe_fallback",
    ]
    assert [attempt.status for attempt in result.attempt_chain] == [
        "failed",
        "rejected",
        "rejected",
        "rejected",
        "evidence",
    ]
    assert [attempt.permission for attempt in result.attempt_chain] == [
        "read",
        "read",
        "write",
        "high_risk",
        "read",
    ]
    assert result.attempt_chain[0].allowed_roles == ("patient",)
    assert result.attempt_chain[1].allowed_roles == ("doctor",)
    assert result.attempt_chain[2].allowed_roles == ("patient",)
    assert result.attempt_chain[3].allowed_roles == ("patient",)
    assert result.attempt_chain[4].allowed_roles is None
    assert [attempt.error_code for attempt in result.attempt_chain] == [
        "TOOL_EXECUTION_FAILED",
        "TOOL_EXECUTION_FAILED",
        "TOOL_EXECUTION_FAILED",
        "TOOL_EXECUTION_FAILED",
        None,
    ]
    assert [attempt.safety_code for attempt in result.attempt_chain] == [
        None,
        "ROLE_ACCESS_DENIED",
        "ROLE_ACCESS_DENIED",
        "ROLE_ACCESS_DENIED",
        None,
    ]
    assert "private" not in repr(result.attempt_chain)


async def test_registry_all_failed_chain_is_explicit_empty_evidence():
    async def fail(_args):
        raise RuntimeError("private failure")

    registry = ToolRegistry()
    registry.register(_spec(
        "primary",
        fail,
        fallback_tools=("fallback_one", "fallback_two"),
    ))
    registry.register(_spec("fallback_one", fail))
    registry.register(_spec("fallback_two", fail, permission="high_risk"))

    result = await registry.dispatch("primary", {"question": "q"})

    assert result.ok is False
    assert result.evidence == []
    assert result.evidence_count == 0
    assert [attempt.tool_name for attempt in result.attempt_chain] == [
        "primary",
        "fallback_one",
        "fallback_two",
    ]
    assert [attempt.status for attempt in result.attempt_chain] == [
        "failed",
        "failed",
        "rejected",
    ]


def test_failed_tool_result_never_uses_legacy_unknown_evidence_state():
    result = ToolResult.failure(
        tool_name="failed",
        error_type="RuntimeError",
        error_message="private failure",
    )
    assert result.evidence == []
    assert result.evidence_count == 0


def test_failed_tool_result_discards_untrusted_packets():
    result = ToolResult(
        ok=False,
        tool_name="failed",
        error_type="RuntimeError",
        error_message="private failure",
        evidence=[_evidence_packet()],
    )
    assert result.evidence == []
    assert result.evidence_count == 0


async def test_register_duplicate_rejected():
    """重名注册直接报错，避免静默覆盖。"""
    async def handler(args):
        return "ok"

    registry = ToolRegistry()
    registry.register(_spec("dup", handler))
    with pytest.raises(ValueError):
        registry.register(_spec("dup", handler))
