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

from src.agents.knowledge.critic_models import (
    CriticDecision,
    CriticRequest,
    EvidencePacket,
    ToolAttempt,
)
from src.agents.knowledge.critic_policy import classify_risk, review_critic_request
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


class ReActToolRunner:
    """自研 ReAct 循环，驱动 LLM 在 ToolRegistry 上动态选择工具。"""

    def __init__(
        self,
        llm: BaseChatModel,
        registry: ToolRegistry,
        max_steps: int = DEFAULT_MAX_STEPS,
        tracer: AgentTracer | None = None,
        role: str = "patient",
    ):
        self.llm = llm
        self.registry = registry
        self.max_steps = max_steps
        self.tracer = tracer or AgentTracer()
        self.role = role.strip() or "patient"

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
                )

            act_type = action.get("action")
            # 最终回答
            if act_type == "final_answer":
                answer = str(action.get("answer") or "").strip() or "未能生成有效回答。"
                evidence = self._evidence_snapshot(
                    state.packets,
                    legacy_unknown_seen=state.legacy_unknown_seen,
                )
                decision = self._review_candidate(
                    question=question,
                    draft_answer=answer,
                    citation_ids=action.get("sources"),
                    evidence=evidence,
                    tool_attempts=state.tool_attempts,
                    steps_remaining=self.max_steps - step,
                    retrieval_retry_used=state.retrieval_retry_used,
                    termination_origin="direct_final",
                )
                self._record_gate(decision)
                if decision.action == "retrieve_more":
                    state.retrieval_retry_used = True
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
                )

            # 工具调用
            if act_type == "tool_call":
                tool_name = action.get("tool_name", "")
                arguments = action.get("arguments") or {}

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
                result = await self.registry.dispatch(tool_name, arguments)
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
                                    update={
                                        "safety_code": EVIDENCE_ID_CONFLICT,
                                    },
                                )
                            continue
                        state.packets_by_evidence_id[packet.evidence_id] = packet
                        state.packets_by_citation_id[packet.citation_id] = packet
                        state.packets.append(packet)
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
                        )
                    return self._finish(
                        self._fallback_message(decision),
                        step,
                        "insufficient_evidence",
                        state.tool_calls,
                        evidence=evidence,
                        tool_attempts=state.tool_attempts,
                        gate_action=decision.action,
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
        self._record_gate(decision)
        return self._finish(
            MAX_STEPS_SAFETY_MESSAGE,
            self.max_steps,
            "max_steps",
            state.tool_calls,
            evidence=evidence,
            tool_attempts=state.tool_attempts,
            gate_action=decision.action,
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
    ) -> CriticDecision:
        normalized_citations = self._normalize_citations(citation_ids)
        request = CriticRequest(
            question=question.strip() or "UNSPECIFIED_MEDICAL_REQUEST",
            role=self.role,
            risk=classify_risk(question),
            draft_answer=draft_answer.strip() or INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=evidence,
            citation_ids=normalized_citations,
            tool_attempts=list(tool_attempts),
            available_tools=self._visible_tool_names(),
            steps_remaining=max(0, steps_remaining),
            retrieval_retry_used=retrieval_retry_used,
            termination_origin=termination_origin,
        )
        return review_critic_request(request)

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
        citations = [
            f"{packet.citation_id}:{packet.source_type}"
            for packet in result.evidence or []
        ]
        if not citations:
            return content
        return f"{content}\n可引用证据: {', '.join(citations)}"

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

    async def _decide(self, messages: list) -> dict | None:
        """调用 LLM 生成下一步 action，解析为 dict；解析失败返回 None。"""
        response = await self.llm.ainvoke(messages)
        content = response.content if hasattr(response, "content") else str(response)
        # 回填模型输出到历史，供下一轮上下文连续
        messages.append(response if hasattr(response, "content") else HumanMessage(content=str(response)))
        return self._parse_action(content)

    @staticmethod
    def _parse_action(content: str) -> dict | None:
        """从 LLM 输出中提取 JSON action，容忍 markdown 代码块包裹。"""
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
            return action if isinstance(action, dict) else None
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
        )
