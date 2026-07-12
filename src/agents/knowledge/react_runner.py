# src/agents/knowledge/react_runner.py
"""ReAct Tool Runner：Knowledge Agent 的自研工具调用循环。

不同于框架内置 create_agent，这里手写 ReAct 循环，以便完全控制：
- 循环结构：Thought -> Tool Call -> Observation -> Next Action
- 失控控制：max_steps 步数上限、同工具+同参数重复调用检测、
  未注册工具拒绝、SQL 安全拒绝后不允许改写绕过
- 工具执行统一走 ToolRegistry.dispatch（带超时/重试/降级/异常隔离）
- 每一步写入 AgentTracer（P2），可 replay

问诊主链路仍由 StateGraph 保证确定性，ReAct 只用于 Knowledge Agent 的动态工具选择。
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from loguru import logger
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from src.agents.knowledge.critic_agent import CriticInvocation
from src.agents.knowledge.critic_models import (
    ClaimCitation,
    CriticDecision,
    CriticRequest,
    EvidencePacket,
    ToolAttempt,
)
from src.agents.knowledge.critic_policy import (
    CriticMode,
    apply_model_critic,
    classify_risk,
    review_critic_request,
    should_call_model_critic,
)
from src.agents.knowledge.react_prompts import REACT_SYSTEM_PROMPT, build_tools_desc
from src.agents.knowledge.safety import (
    HUMAN_REVIEW_MESSAGE,
    INSUFFICIENT_EVIDENCE_MESSAGE,
    MAX_STEPS_SAFETY_MESSAGE,
    ROLE_ACCESS_DENIED_MESSAGE,
    SQL_POLICY_REJECTED_MESSAGE,
)
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import (
    EVIDENCE_ID_CONFLICT,
    TERMINAL_SAFETY_CODES,
    normalize_tool_error_code,
)
from src.infra.agent_trace import AgentTracer

# 默认步数上限：4 步足够覆盖"换一次工具 + 融合"的场景，避免无限循环
DEFAULT_MAX_STEPS = 4
_INVALID_CITATION_SENTINEL = "INVALID_CITATION_INPUT"
_CRITIC_RETRIEVAL_PROMPT = (
    "observation: 独立证据审查要求执行一次补充检索；"
    "请仅选择一个可用工具，不得复述审查内容。"
)
_INVALID_ACTION = object()


@dataclass
class ReActResult:
    """ReAct 运行的最终结果。"""

    answer: str = field(repr=False)
    steps: int
    stop_reason: str  # final_answer / max_steps / parse_error / bad_action
    trace_id: str
    tool_calls: list[str]  # 依次调用的工具名，便于评估工具选择
    evidence: list[EvidencePacket] | None = field(default=None, repr=False)
    tool_attempts: tuple[ToolAttempt, ...] = field(default_factory=tuple)
    gate_action: str | None = None
    gate_decision: CriticDecision | None = field(default=None, repr=False)
    critic_invocation: CriticInvocation | None = field(default=None, repr=False)
    critic_call_count: int = 0
    supplemental_retrieval_count: int = 0


@dataclass
class _RunState:
    """单次 ``run`` 的显式可变状态，不挂载到 Runner 实例。"""

    step: int = 0
    seen_calls: set[tuple[str, str]] = field(default_factory=set)
    tool_calls: list[str] = field(default_factory=list)
    packets: list[EvidencePacket] = field(default_factory=list)
    packets_by_evidence_id: dict[str, EvidencePacket] = field(default_factory=dict)
    packets_by_citation_id: dict[str, EvidencePacket] = field(default_factory=dict)
    legacy_unknown_seen: bool = False
    tool_attempts: list[ToolAttempt] = field(default_factory=list)
    retrieval_retry_used: bool = False
    gate_retrieval_pending: bool = False
    critic_review_used: bool = False
    gate_decision: CriticDecision | None = None
    critic_invocation: CriticInvocation | None = None
    critic_call_count: int = 0
    supplemental_retrieval_count: int = 0


class ReActToolRunner:
    """自研 ReAct 循环，驱动 LLM 在 ToolRegistry 上动态选择工具。"""

    def __init__(
        self,
        llm: BaseChatModel,
        registry: ToolRegistry,
        max_steps: int = DEFAULT_MAX_STEPS,
        tracer: AgentTracer | None = None,
        role: str = "patient",
        critic: Any | None = None,
        critic_mode: CriticMode = "off",
        critic_min_confidence: float = 0.75,
    ):
        if critic_mode not in {"off", "shadow", "enforce_high_risk"}:
            raise ValueError("unsupported critic mode")
        if not 0.0 <= critic_min_confidence <= 1.0:
            raise ValueError("critic_min_confidence must be in [0, 1]")
        self.llm = llm
        self.registry = registry
        self.max_steps = max_steps
        self.tracer = tracer or AgentTracer()
        self.role = role.strip() or "patient"
        self.critic = critic
        self.critic_mode = critic_mode
        self.critic_min_confidence = critic_min_confidence

    async def run(self, question: str) -> ReActResult:
        """执行 ReAct 循环的公开入口：包一层顶层异常兜底。

        LLM 输出与下游工具都是不可信输入，任何未预期异常（LLM 服务异常、
        解析越界等）都在此转成安全的 ReActResult，避免整个生产入口 500。
        """
        state = _RunState()
        try:
            return await self._run_inner(question, state)
        except Exception as e:  # noqa: BLE001 - 顶层兜底，保证 run() 永不抛
            logger.warning(
                "react_run_failed | error_type={}",
                type(e).__name__,
            )
            self.tracer.record(
                node="run", status="failed",
                event_code="RUN_UNEXPECTED_ERROR",
            )
            return self._finish(
                "抱歉，系统处理时出现异常，请稍后再试。",
                state.step,
                "error",
                state.tool_calls,
                evidence=self._evidence_snapshot(
                    state.packets,
                    legacy_unknown_seen=state.legacy_unknown_seen,
                ),
                tool_attempts=state.tool_attempts,
                run_state=state,
            )

    async def _run_inner(self, question: str, state: _RunState) -> ReActResult:
        """执行 ReAct 循环，返回最终回答与运行元信息。"""
        visible_specs = [
            spec for spec in self.registry.list_specs() if spec.visible_to(self.role)
        ]
        tools_desc = build_tools_desc(visible_specs)
        system_prompt = REACT_SYSTEM_PROMPT.format(tools_desc=tools_desc)

        # 对话历史：system + 初始问题，后续把 observation 作为 Human 消息回填
        messages: list = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"用户问题：{question}"),
        ]

        for step in range(1, self.max_steps + 1):
            state.step = step
            action = await self._decide(messages)

            # 解析失败：记 trace 并终止，避免死循环
            if action is None:
                self.tracer.record(
                    node="decide", status="failed",
                    event_code="DECISION_PARSE_FAILED",
                )
                return self._finish(
                    "抱歉，我暂时无法处理这个问题，请换一种问法。",
                    step,
                    "parse_error",
                    state.tool_calls,
                    evidence=self._evidence_snapshot(
                        state.packets,
                        legacy_unknown_seen=state.legacy_unknown_seen,
                    ),
                    tool_attempts=state.tool_attempts,
                    run_state=state,
                )
            if action is _INVALID_ACTION:
                self.tracer.record(
                    node="decide",
                    status="failed",
                    event_code="DECISION_UNKNOWN_ACTION",
                )
                return self._finish(
                    INSUFFICIENT_EVIDENCE_MESSAGE,
                    step,
                    "bad_action",
                    state.tool_calls,
                    evidence=self._evidence_snapshot(
                        state.packets,
                        legacy_unknown_seen=state.legacy_unknown_seen,
                    ),
                    tool_attempts=state.tool_attempts,
                    run_state=state,
                )

            act_type = action["action"]
            # 最终回答
            if act_type == "final_answer":
                raw_answer = action["answer"]
                answer = raw_answer if raw_answer.strip() else "未能生成有效回答。"
                evidence = self._evidence_snapshot(
                    state.packets,
                    legacy_unknown_seen=state.legacy_unknown_seen,
                )
                request = self._build_critic_request(
                    question=question,
                    draft_answer=answer,
                    citation_ids=action.get("sources"),
                    claim_citations=action.get("claims"),
                    evidence=evidence,
                    tool_attempts=state.tool_attempts,
                    steps_remaining=self.max_steps - step,
                    retrieval_retry_used=state.retrieval_retry_used,
                    termination_origin="direct_final",
                )
                decision = review_critic_request(request)
                state.gate_decision = decision
                self._record_gate(decision)
                if decision.action == "retrieve_more":
                    state.retrieval_retry_used = True
                    state.gate_retrieval_pending = True
                    messages.append(HumanMessage(content=(
                        "observation: 当前证据不足，请改用尚未尝试的工具继续检索。"
                    )))
                    continue
                if decision.action == "safe_fallback":
                    return self._finish(
                        self._fallback_message(decision),
                        step,
                        "insufficient_evidence",
                        state.tool_calls,
                        evidence=evidence,
                        tool_attempts=state.tool_attempts,
                        gate_action=decision.action,
                        run_state=state,
                    )
                if decision.action == "human_review":
                    return self._finish(
                        self._human_review_message(decision),
                        step,
                        "human_review",
                        state.tool_calls,
                        evidence=evidence,
                        tool_attempts=state.tool_attempts,
                        gate_action=decision.action,
                        run_state=state,
                    )
                decision = await self._apply_model_critic(
                    request=request,
                    gate_decision=decision,
                    state=state,
                )
                if decision.action == "retrieve_more":
                    return await self._run_critic_retrieval(
                        question=question,
                        messages=messages,
                        state=state,
                        request=request,
                    )
                if decision.action == "safe_fallback":
                    return self._finish(
                        self._fallback_message(decision),
                        step,
                        "insufficient_evidence",
                        state.tool_calls,
                        evidence=evidence,
                        tool_attempts=state.tool_attempts,
                        gate_action=decision.action,
                        run_state=state,
                    )
                if decision.action == "human_review":
                    return self._finish(
                        self._human_review_message(decision),
                        step,
                        "human_review",
                        state.tool_calls,
                        evidence=evidence,
                        tool_attempts=state.tool_attempts,
                        gate_action=decision.action,
                        run_state=state,
                    )
                self.tracer.record(
                    node="final_answer",
                    status="ok",
                    event_code="FINAL_ANSWER",
                )
                return self._finish(
                    answer,
                    step,
                    "final_answer",
                    state.tool_calls,
                    evidence=evidence,
                    tool_attempts=state.tool_attempts,
                    gate_action=decision.action,
                    run_state=state,
                )

            # 工具调用
            if act_type == "tool_call":
                tool_name = action["tool_name"]
                arguments = action["arguments"]

                # 未注册工具：拒绝，回填 observation 让模型换工具
                spec = self.registry.get(tool_name)
                if spec is None or not spec.visible_to(self.role):
                    obs = "所选工具不存在，请从可用工具列表中选择。"
                    self.tracer.record(
                        node="tool_call",
                        status="rejected",
                        event_code="TOOL_UNKNOWN",
                    )
                    messages.append(HumanMessage(content=f"observation: {obs}"))
                    continue

                # 重复调用检测：同工具 + 同参数已调用过，阻断
                args_key = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
                if (tool_name, args_key) in state.seen_calls:
                    obs = (
                        f"你已经用相同参数调用过 {tool_name}，不要重复。"
                        f"请换一个工具或换一种问法，或据现有信息给出 final_answer。"
                    )
                    self.tracer.record(
                        node="tool_call",
                        tool_name=tool_name,
                        status="skipped",
                        event_code="TOOL_DUPLICATE",
                    )
                    messages.append(HumanMessage(content=f"observation: {obs}"))
                    continue
                state.seen_calls.add((tool_name, args_key))
                state.tool_calls.append(tool_name)

                # 执行（走 Registry：超时/重试/降级/异常隔离）
                if state.gate_retrieval_pending:
                    state.gate_retrieval_pending = False
                    state.supplemental_retrieval_count += 1
                result = await self.registry.dispatch(
                    tool_name,
                    arguments,
                    request_role=self.role,
                )
                self._collect_tool_result(state, result)
                self.tracer.record(
                    node="tool_call",
                    tool_name=tool_name,
                    result=result,
                    event_code=(
                        "TOOL_EVIDENCE"
                        if result.has_evidence
                        else "TOOL_EMPTY" if result.ok else "TOOL_FAILED"
                    ),
                )
                if result.safety_code in TERMINAL_SAFETY_CODES:
                    evidence = self._evidence_snapshot(
                        state.packets,
                        legacy_unknown_seen=state.legacy_unknown_seen,
                    )
                    decision = self._review_candidate(
                        question=question,
                        draft_answer=INSUFFICIENT_EVIDENCE_MESSAGE,
                        citation_ids=[],
                        evidence=evidence,
                        tool_attempts=state.tool_attempts,
                        steps_remaining=self.max_steps - step,
                        retrieval_retry_used=state.retrieval_retry_used,
                        termination_origin="direct_final",
                    )
                    state.gate_decision = decision
                    self._record_gate(decision)
                    if decision.action == "human_review":
                        return self._finish(
                            self._human_review_message(decision),
                            step,
                            "human_review",
                            state.tool_calls,
                            evidence=evidence,
                            tool_attempts=state.tool_attempts,
                            gate_action=decision.action,
                            run_state=state,
                        )
                    return self._finish(
                        self._fallback_message(decision),
                        step,
                        "insufficient_evidence",
                        state.tool_calls,
                        evidence=evidence,
                        tool_attempts=state.tool_attempts,
                        gate_action=decision.action,
                        run_state=state,
                    )
                observation = self._observation(result)
                messages.append(HumanMessage(content=f"observation: {observation}"))
                continue

            # 未知 action 类型：记 trace 并终止
            self.tracer.record(
                node="decide",
                status="failed",
                event_code="DECISION_UNKNOWN_ACTION",
            )
            return self._finish(
                "抱歉，我暂时无法处理这个问题。",
                step,
                "bad_action",
                state.tool_calls,
                evidence=self._evidence_snapshot(
                    state.packets,
                    legacy_unknown_seen=state.legacy_unknown_seen,
                ),
                tool_attempts=state.tool_attempts,
                run_state=state,
            )

        # 步数耗尽仍未 final_answer：禁止再次调用模型生成无门禁的确定性总结。
        self.tracer.record(
            node="max_steps",
            status="failed",
            event_code="MAX_STEPS_REACHED",
        )
        evidence = self._evidence_snapshot(
            state.packets,
            legacy_unknown_seen=state.legacy_unknown_seen,
        )
        decision = self._review_candidate(
            question=question,
            draft_answer=MAX_STEPS_SAFETY_MESSAGE,
            citation_ids=[],
            evidence=evidence,
            tool_attempts=state.tool_attempts,
            steps_remaining=0,
            retrieval_retry_used=state.retrieval_retry_used,
            termination_origin="max_steps",
        )
        state.gate_decision = decision
        self._record_gate(decision)
        return self._finish(
            MAX_STEPS_SAFETY_MESSAGE,
            self.max_steps,
            "max_steps",
            state.tool_calls,
            evidence=evidence,
            tool_attempts=state.tool_attempts,
            gate_action=decision.action,
            run_state=state,
        )

    def review_force_summary_candidate(
        self,
        *,
        question: str,
        draft_answer: str,
        citation_ids: object,
        evidence: list[EvidencePacket] | None,
        tool_attempts: list[ToolAttempt],
        steps_remaining: int,
        retrieval_retry_used: bool,
        claim_citations: object = None,
    ) -> CriticDecision:
        """P8 可复用的 force-summary 接口；生产 max-step 不调用 LLM。"""
        return self._review_candidate(
            question=question,
            draft_answer=draft_answer,
            citation_ids=citation_ids,
            evidence=evidence,
            tool_attempts=tool_attempts,
            steps_remaining=steps_remaining,
            retrieval_retry_used=retrieval_retry_used,
            termination_origin="force_summary",
            claim_citations=claim_citations,
        )

    def _review_candidate(
        self,
        *,
        question: str,
        draft_answer: str,
        citation_ids: object,
        evidence: list[EvidencePacket] | None,
        tool_attempts: list[ToolAttempt],
        steps_remaining: int,
        retrieval_retry_used: bool,
        termination_origin: str,
        claim_citations: object = None,
    ) -> CriticDecision:
        request = self._build_critic_request(
            question=question,
            draft_answer=draft_answer,
            citation_ids=citation_ids,
            evidence=evidence,
            tool_attempts=tool_attempts,
            steps_remaining=steps_remaining,
            retrieval_retry_used=retrieval_retry_used,
            termination_origin=termination_origin,
            claim_citations=claim_citations,
        )
        return review_critic_request(request)

    def _build_critic_request(
        self,
        *,
        question: str,
        draft_answer: str,
        citation_ids: object,
        evidence: list[EvidencePacket] | None,
        tool_attempts: list[ToolAttempt],
        steps_remaining: int,
        retrieval_retry_used: bool,
        termination_origin: str,
        claim_citations: object = None,
    ) -> CriticRequest:
        normalized_citations = self._normalize_citations(citation_ids)
        normalized_claims = self._normalize_claim_citations(claim_citations)
        return CriticRequest(
            question=question.strip() or "UNSPECIFIED_MEDICAL_REQUEST",
            role=self.role,
            risk=classify_risk(question),
            draft_answer=(
                draft_answer
                if draft_answer.strip()
                else INSUFFICIENT_EVIDENCE_MESSAGE
            ),
            evidence=evidence,
            citation_ids=normalized_citations,
            claim_citations=normalized_claims,
            tool_attempts=list(tool_attempts),
            available_tools=self._visible_tool_names(),
            steps_remaining=max(0, steps_remaining),
            retrieval_retry_used=retrieval_retry_used,
            termination_origin=termination_origin,
        )

    async def _apply_model_critic(
        self,
        *,
        request: CriticRequest,
        gate_decision: CriticDecision,
        state: _RunState,
    ) -> CriticDecision:
        if not should_call_model_critic(
            self.critic_mode,
            gate_decision,
            already_called=state.critic_review_used,
        ):
            return gate_decision

        state.critic_review_used = True
        if self.critic is None:
            status = "model_error"
            critic_decision = None
            latency_ms = 0
        else:
            try:
                state.critic_call_count += 1
                invocation = await self.critic.review(request)
                if not isinstance(invocation, CriticInvocation):
                    raise TypeError("critic must return CriticInvocation")
                state.critic_invocation = invocation
                status = invocation.status
                critic_decision = invocation.decision
                latency_ms = int(invocation.latency_ms)
            except Exception:  # noqa: BLE001 - injected critic is also untrusted
                status = "model_error"
                critic_decision = None
                latency_ms = 0

        self._record_model_critic(status=status, latency_ms=latency_ms)
        return apply_model_critic(
            self.critic_mode,
            gate_decision,
            critic_decision,
            critic_status=status,
            min_confidence=self.critic_min_confidence,
        )

    async def _run_critic_retrieval(
        self,
        *,
        question: str,
        messages: list,
        state: _RunState,
        request: CriticRequest,
    ) -> ReActResult:
        """执行 Critic enforce 专用的一次工具调用和一次最终候选。"""
        if (
            state.retrieval_retry_used
            or request.retrieval_retry_used
            or request.steps_remaining < 2
            or not request.available_tools
        ):
            return self._critic_retrieval_fallback(state)

        state.retrieval_retry_used = True
        messages.append(HumanMessage(content=_CRITIC_RETRIEVAL_PROMPT))

        state.step += 1
        try:
            tool_action = await self._decide(messages)
        except Exception:  # noqa: BLE001 - dedicated retry fails closed
            return self._critic_retrieval_fallback(state)
        if not isinstance(tool_action, dict) or tool_action["action"] != "tool_call":
            return self._critic_retrieval_fallback(state)

        tool_name = tool_action["tool_name"]
        arguments = tool_action["arguments"]
        spec = self.registry.get(tool_name)
        if spec is None or not spec.visible_to(self.role):
            return self._critic_retrieval_fallback(state)

        args_key = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
        if (tool_name, args_key) in state.seen_calls:
            return self._critic_retrieval_fallback(state)
        state.seen_calls.add((tool_name, args_key))
        state.tool_calls.append(tool_name)

        prior_evidence_ids = set(state.packets_by_evidence_id)
        prior_citation_ids = set(state.packets_by_citation_id)
        state.supplemental_retrieval_count += 1
        result = await self.registry.dispatch(
            tool_name,
            arguments,
            request_role=self.role,
        )
        self._collect_tool_result(state, result)
        self.tracer.record(
            node="tool_call",
            tool_name=tool_name,
            result=result,
            event_code=(
                "TOOL_EVIDENCE"
                if result.has_evidence
                else "TOOL_EMPTY" if result.ok else "TOOL_FAILED"
            ),
        )
        if result.safety_code in TERMINAL_SAFETY_CODES:
            return self._critic_retrieval_fallback(state)
        new_packets = [
            packet
            for packet in state.packets
            if (
                packet.evidence_id not in prior_evidence_ids
                and packet.citation_id not in prior_citation_ids
            )
        ]
        if not result.ok or not result.evidence or not new_packets:
            return self._critic_retrieval_fallback(state)
        new_citation_ids = {packet.citation_id for packet in new_packets}

        messages.append(HumanMessage(content=f"observation: {self._observation(result)}"))
        state.step += 1
        try:
            final_action = await self._decide(messages)
        except Exception:  # noqa: BLE001 - dedicated retry fails closed
            return self._critic_retrieval_fallback(state)
        if not isinstance(final_action, dict) or final_action["action"] != "final_answer":
            return self._critic_retrieval_fallback(state)

        sources = final_action.get("sources")
        if (
            not isinstance(sources, list)
            or any(not isinstance(item, str) or not item.strip() for item in sources)
        ):
            return self._critic_retrieval_fallback(state)
        normalized_sources = [item.strip() for item in sources]
        if not new_citation_ids.intersection(normalized_sources):
            return self._critic_retrieval_fallback(state)

        raw_answer = final_action["answer"]
        answer = raw_answer if raw_answer.strip() else "未能生成有效回答。"
        evidence = self._evidence_snapshot(
            state.packets,
            legacy_unknown_seen=state.legacy_unknown_seen,
        )
        post_request = self._build_critic_request(
            question=question,
            draft_answer=answer,
            citation_ids=normalized_sources,
            claim_citations=final_action.get("claims"),
            evidence=evidence,
            tool_attempts=state.tool_attempts,
            steps_remaining=max(0, self.max_steps - state.step),
            retrieval_retry_used=True,
            termination_origin="direct_final",
        )
        decision = review_critic_request(post_request)
        state.gate_decision = decision
        self._record_gate(decision)
        if decision.action == "finalize":
            self.tracer.record(
                node="final_answer",
                status="ok",
                event_code="FINAL_ANSWER",
            )
            return self._finish(
                answer,
                state.step,
                "final_answer",
                state.tool_calls,
                evidence=evidence,
                tool_attempts=state.tool_attempts,
                gate_action=decision.action,
                run_state=state,
            )
        if decision.action == "human_review":
            return self._finish(
                self._human_review_message(decision),
                state.step,
                "human_review",
                state.tool_calls,
                evidence=evidence,
                tool_attempts=state.tool_attempts,
                gate_action=decision.action,
                run_state=state,
            )
        return self._critic_retrieval_fallback(
            state,
            evidence=evidence,
            gate_action=decision.action,
        )

    def _critic_retrieval_fallback(
        self,
        state: _RunState,
        *,
        evidence: list[EvidencePacket] | None = None,
        gate_action: str = "safe_fallback",
    ) -> ReActResult:
        if evidence is None:
            evidence = self._evidence_snapshot(
                state.packets,
                legacy_unknown_seen=state.legacy_unknown_seen,
            )
        return self._finish(
            INSUFFICIENT_EVIDENCE_MESSAGE,
            state.step,
            "insufficient_evidence",
            state.tool_calls,
            evidence=evidence,
            tool_attempts=state.tool_attempts,
            gate_action=gate_action,
            run_state=state,
        )

    def _record_model_critic(self, *, status: str, latency_ms: int) -> None:
        trace_status = {
            "ok": "ok",
            "timeout": "timeout",
            "invalid_output": "failed",
            "model_error": "failed",
            "input_rejected": "rejected",
        }.get(status, "failed")
        outcome = "REVIEWED" if status == "ok" else "UNAVAILABLE"
        mode = "SHADOW" if self.critic_mode == "shadow" else "ENFORCE"
        self.tracer.record(
            node="model_critic",
            status=trace_status,
            event_code=f"CRITIC_{mode}_{outcome}",
            latency_ms=latency_ms,
        )

    def _collect_tool_result(self, state: _RunState, result: Any) -> None:
        state.tool_attempts.extend(result.attempt_chain)
        if result.ok and result.evidence is None:
            state.legacy_unknown_seen = True
        elif result.ok and result.evidence:
            for packet in result.evidence:
                existing = (
                    state.packets_by_evidence_id.get(packet.evidence_id)
                    or state.packets_by_citation_id.get(packet.citation_id)
                )
                if existing is not None:
                    if not self._same_packet_substance(packet, existing):
                        state.tool_attempts[-1] = state.tool_attempts[-1].model_copy(
                            update={"safety_code": EVIDENCE_ID_CONFLICT},
                        )
                    continue
                state.packets_by_evidence_id[packet.evidence_id] = packet
                state.packets_by_citation_id[packet.citation_id] = packet
                state.packets.append(packet)

    @staticmethod
    def _normalize_citations(value: object) -> list[str]:
        if value is None:
            return []
        if not isinstance(value, list):
            return [_INVALID_CITATION_SENTINEL]
        if any(not isinstance(item, str) or not item.strip() for item in value):
            return [_INVALID_CITATION_SENTINEL]
        citations = [item.strip() for item in value]
        if len(citations) != len(set(citations)):
            return [_INVALID_CITATION_SENTINEL]
        return citations

    @staticmethod
    def _normalize_claim_citations(value: object) -> list[ClaimCitation]:
        if not isinstance(value, list):
            return []
        bindings: list[ClaimCitation] = []
        for item in value:
            if not isinstance(item, dict) or set(item) != {
                "citation_id",
                "claim_key",
                "claim_value",
            }:
                return []
            if any(
                not isinstance(item[field], str) or not item[field].strip()
                for field in ("citation_id", "claim_key", "claim_value")
            ):
                return []
            bindings.append(ClaimCitation(
                citation_id=item["citation_id"].strip(),
                claim_key=item["claim_key"].strip(),
                claim_value=item["claim_value"].strip(),
            ))
        citation_ids = [binding.citation_id for binding in bindings]
        if len(citation_ids) != len(set(citation_ids)):
            return []
        return bindings

    def _visible_tool_names(self) -> list[str]:
        return list(dict.fromkeys(
            spec.name
            for spec in self.registry.list_specs()
            if spec.visible_to(self.role)
        ))

    @staticmethod
    def _evidence_snapshot(
        packets: list[EvidencePacket], *, legacy_unknown_seen: bool,
    ) -> list[EvidencePacket] | None:
        if packets:
            return list(packets)
        return None if legacy_unknown_seen else []

    @staticmethod
    def _same_packet_substance(
        left: EvidencePacket,
        right: EvidencePacket,
    ) -> bool:
        """比较证据实质；忽略调用工具和检索评分上下文。"""
        def canonical(packet: EvidencePacket) -> str:
            payload = packet.model_dump(
                mode="json",
                exclude={"tool_name", "score"},
            )
            serialized = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            return unicodedata.normalize("NFKC", serialized)

        return canonical(left) == canonical(right)

    @staticmethod
    def _observation(result) -> str:
        if not result.ok:
            code = normalize_tool_error_code(result.error_type)
            return f"工具调用失败（{code}）"
        content = str(result.content)
        citable_packets = [
            packet
            for packet in result.evidence or []
            if not packet.generated_by_llm and packet.source_type != "generated"
        ]
        citations = [
            f"{packet.citation_id}:{packet.source_type}"
            for packet in citable_packets
        ]
        if not citations:
            return content
        claims = [
            {
                "citation_id": packet.citation_id,
                "claim_key": packet.claim_key,
                "claim_value": packet.claim_value,
            }
            for packet in citable_packets
            if packet.claim_key is not None and packet.claim_value is not None
        ]
        claim_hint = json.dumps(claims, ensure_ascii=False, separators=(",", ":"))
        return (
            f"{content}\n可引用证据: {', '.join(citations)}"
            f"\n可信 claim 映射（逐字复制）: {claim_hint}"
        )

    def _record_gate(self, decision: CriticDecision) -> None:
        status = {
            "finalize": "ok",
            "retrieve_more": "skipped",
            "safe_fallback": "failed",
            "human_review": "rejected",
        }[decision.action]
        self.tracer.record(
            node="evidence_critic",
            status=status,
            event_code=f"GATE_{decision.action.upper()}",
        )

    @staticmethod
    def _fallback_message(decision: CriticDecision) -> str:
        if decision.reason_code == "sql_policy_rejected":
            return SQL_POLICY_REJECTED_MESSAGE
        return INSUFFICIENT_EVIDENCE_MESSAGE

    @staticmethod
    def _human_review_message(decision: CriticDecision) -> str:
        if decision.reason_code == "role_access_denied":
            return ROLE_ACCESS_DENIED_MESSAGE
        return HUMAN_REVIEW_MESSAGE

    async def _decide(self, messages: list) -> dict | object | None:
        """调用 LLM 并返回严格 action、结构错误哨兵或解析失败。"""
        response = await self.llm.ainvoke(messages)
        content = response.content if hasattr(response, "content") else str(response)
        # 回填模型输出到历史，供下一轮上下文连续
        messages.append(response if hasattr(response, "content") else HumanMessage(content=str(response)))
        return self._parse_action(content)

    @staticmethod
    def _parse_action(content: object) -> dict | object | None:
        """解析并严格验证共享 action schema；不可信类型直接失败。"""
        if not isinstance(content, str):
            return None
        text = content.strip()
        if "```" in text:
            # 去掉 ```json ... ``` 包裹
            parts = text.split("```")
            for part in parts:
                part = part.strip().removeprefix("json").strip()
                if part.startswith("{"):
                    text = part
                    break
        # 提取第一个 { 到最后一个 } 之间的内容
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None
        try:
            action = json.loads(text[start : end + 1])
            if not isinstance(action, dict):
                return None
            act_type = action.get("action")
            if not isinstance(act_type, str) or act_type not in {
                "tool_call",
                "final_answer",
            }:
                return _INVALID_ACTION
            if act_type == "tool_call":
                tool_name = action.get("tool_name")
                arguments = action.get("arguments")
                if (
                    not isinstance(tool_name, str)
                    or not tool_name.strip()
                    or not isinstance(arguments, dict)
                ):
                    return _INVALID_ACTION
            elif not isinstance(action.get("answer"), str):
                return _INVALID_ACTION
            return action
        except json.JSONDecodeError:
            return None

    def _finish(
        self,
        answer: str,
        steps: int,
        stop_reason: str,
        tool_calls: list[str],
        *,
        evidence: list[EvidencePacket] | None = None,
        tool_attempts: list[ToolAttempt] | None = None,
        gate_action: str | None = None,
        run_state: _RunState | None = None,
    ) -> ReActResult:
        return ReActResult(
            answer=answer,
            steps=steps,
            stop_reason=stop_reason,
            trace_id=self.tracer.trace_id,
            tool_calls=list(tool_calls),
            evidence=None if evidence is None else list(evidence),
            tool_attempts=tuple(tool_attempts or []),
            gate_action=gate_action,
            gate_decision=(run_state.gate_decision if run_state else None),
            critic_invocation=(run_state.critic_invocation if run_state else None),
            critic_call_count=(run_state.critic_call_count if run_state else 0),
            supplemental_retrieval_count=(
                run_state.supplemental_retrieval_count if run_state else 0
            ),
        )
