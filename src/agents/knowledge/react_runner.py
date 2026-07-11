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
from dataclasses import dataclass
from typing import Any

from loguru import logger
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from src.agents.knowledge.evidence_critic import review_evidence
from src.agents.knowledge.react_prompts import REACT_SYSTEM_PROMPT, build_tools_desc
from src.agents.knowledge.tool_registry import ToolRegistry
from src.infra.agent_trace import AgentTracer

# 默认步数上限：4 步足够覆盖"换一次工具 + 融合"的场景，避免无限循环
DEFAULT_MAX_STEPS = 4


@dataclass
class ReActResult:
    """ReAct 运行的最终结果。"""

    answer: str
    steps: int
    stop_reason: str  # final_answer / max_steps / parse_error / bad_action
    trace_id: str
    tool_calls: list[str]  # 依次调用的工具名，便于评估工具选择


class ReActToolRunner:
    """自研 ReAct 循环，驱动 LLM 在 ToolRegistry 上动态选择工具。"""

    def __init__(
        self,
        llm: BaseChatModel,
        registry: ToolRegistry,
        max_steps: int = DEFAULT_MAX_STEPS,
        tracer: AgentTracer | None = None,
    ):
        self.llm = llm
        self.registry = registry
        self.max_steps = max_steps
        self.tracer = tracer or AgentTracer()

    async def run(self, question: str) -> ReActResult:
        """执行 ReAct 循环的公开入口：包一层顶层异常兜底。

        LLM 输出与下游工具都是不可信输入，任何未预期异常（LLM 服务异常、
        解析越界等）都在此转成安全的 ReActResult，避免整个生产入口 500。
        """
        try:
            return await self._run_inner(question)
        except Exception as e:  # noqa: BLE001 - 顶层兜底，保证 run() 永不抛
            logger.warning(f"ReAct run 未预期异常，安全兜底: {e}")
            self.tracer.record(
                node="run", status="failed",
                observation_summary=f"未预期异常: {e}",
            )
            return self._finish(
                "抱歉，系统处理时出现异常，请稍后再试。",
                0, "error", [],
            )

    async def _run_inner(self, question: str) -> ReActResult:
        """执行 ReAct 循环，返回最终回答与运行元信息。"""
        tools_desc = build_tools_desc(self.registry.list_specs())
        system_prompt = REACT_SYSTEM_PROMPT.format(tools_desc=tools_desc)

        # 对话历史：system + 初始问题，后续把 observation 作为 Human 消息回填
        messages: list = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=f"用户问题：{question}"),
        ]

        seen_calls: set[tuple[str, str]] = set()  # (tool_name, args_key) 去重
        tool_calls: list[str] = []
        successful_evidence_count = 0
        failed_tool_count = 0

        for step in range(1, self.max_steps + 1):
            action = await self._decide(messages)

            # 解析失败：记 trace 并终止，避免死循环
            if action is None:
                self.tracer.record(
                    node="decide", status="failed",
                    observation_summary="LLM 未输出可解析的 JSON action",
                )
                return self._finish(
                    "抱歉，我暂时无法处理这个问题，请换一种问法。",
                    step, "parse_error", tool_calls,
                )

            act_type = action.get("action")
            thought = action.get("thought")

            # 最终回答
            if act_type == "final_answer":
                answer = str(action.get("answer") or "").strip() or "未能生成有效回答。"
                available_tool_count = len(self.registry.list_specs())
                decision = review_evidence(
                    tool_call_count=len(tool_calls),
                    successful_evidence_count=successful_evidence_count,
                    failed_tool_count=failed_tool_count,
                    alternative_tools_available=(
                        len(set(tool_calls)) < available_tool_count
                    ),
                    steps_remaining=self.max_steps - step,
                )
                critic_status = {
                    "finalize": "ok",
                    "retrieve_more": "skipped",
                    "safe_fallback": "failed",
                }[decision.action]
                self.tracer.record(
                    node="evidence_critic",
                    status=critic_status,
                    observation_summary=(
                        f"action={decision.action}; {decision.reason}"
                    ),
                )
                if decision.action == "retrieve_more":
                    messages.append(HumanMessage(content=(
                        "observation: 当前证据不足，请改用尚未尝试的工具继续检索。"
                    )))
                    continue
                if decision.action == "safe_fallback":
                    return self._finish(
                        "当前工具未能提供足够证据，暂时无法给出可靠回答。",
                        step,
                        "insufficient_evidence",
                        tool_calls,
                    )
                self.tracer.record(node="final_answer", thought=thought, status="ok")
                return self._finish(answer, step, "final_answer", tool_calls)

            # 工具调用
            if act_type == "tool_call":
                tool_name = action.get("tool_name", "")
                arguments = action.get("arguments") or {}

                # 未注册工具：拒绝，回填 observation 让模型换工具
                if not self.registry.has(tool_name):
                    obs = f"工具 {tool_name} 不存在，请从可用工具列表中选择。"
                    self.tracer.record(
                        node="tool_call", thought=thought, tool_name=tool_name,
                        arguments=arguments, status="rejected", observation_summary=obs,
                    )
                    messages.append(HumanMessage(content=f"observation: {obs}"))
                    continue

                # 重复调用检测：同工具 + 同参数已调用过，阻断
                args_key = json.dumps(arguments, ensure_ascii=False, sort_keys=True)
                if (tool_name, args_key) in seen_calls:
                    obs = (
                        f"你已经用相同参数调用过 {tool_name}，不要重复。"
                        f"请换一个工具或换一种问法，或据现有信息给出 final_answer。"
                    )
                    self.tracer.record(
                        node="tool_call", thought=thought, tool_name=tool_name,
                        arguments=arguments, status="skipped", observation_summary=obs,
                    )
                    messages.append(HumanMessage(content=f"observation: {obs}"))
                    continue
                seen_calls.add((tool_name, args_key))
                tool_calls.append(tool_name)

                # 执行（走 Registry：超时/重试/降级/异常隔离）
                result = await self.registry.dispatch(tool_name, arguments)
                if result.ok and str(result.content or "").strip():
                    successful_evidence_count += 1
                else:
                    failed_tool_count += 1
                self.tracer.record(
                    node="tool_call", thought=thought, tool_name=tool_name,
                    arguments=arguments, result=result,
                )
                observation = (
                    str(result.content) if result.ok
                    else f"工具调用失败（{result.error_type}）：{result.error_message}"
                )
                messages.append(HumanMessage(content=f"observation: {observation}"))
                continue

            # 未知 action 类型：记 trace 并终止
            self.tracer.record(
                node="decide", thought=thought, status="failed",
                observation_summary=f"未知 action 类型: {act_type}",
            )
            return self._finish(
                "抱歉，我暂时无法处理这个问题。", step, "bad_action", tool_calls,
            )

        # 步数耗尽仍未 final_answer：强制收尾，基于已有 observation 让 LLM 总结
        answer = await self._force_summary(messages)
        self.tracer.record(node="force_summary", status="ok")
        return self._finish(answer, self.max_steps, "max_steps", tool_calls)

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

    async def _force_summary(self, messages: list) -> str:
        """步数耗尽时，让 LLM 基于已有 observation 直接给出回答。"""
        messages.append(HumanMessage(content=(
            "已达到最大工具调用步数。请基于以上 observation 直接给出最终回答，"
            "不要再调用工具；若证据不足，请如实说明。"
        )))
        try:
            response = await self.llm.ainvoke(messages)
            text = response.content if hasattr(response, "content") else str(response)
            return text.strip() or "根据已检索的信息，暂时无法给出确定回答。"
        except Exception as e:  # noqa: BLE001
            logger.warning(f"force_summary 失败: {e}")
            return "根据已检索的信息，暂时无法给出确定回答。"

    def _finish(
        self, answer: str, steps: int, stop_reason: str, tool_calls: list[str],
    ) -> ReActResult:
        return ReActResult(
            answer=answer,
            steps=steps,
            stop_reason=stop_reason,
            trace_id=self.tracer.trace_id,
            tool_calls=tool_calls,
        )
