from dataclasses import dataclass

from langchain_core.tools import tool
from langchain.tools import ToolRuntime

from src.agents.inquiry.graph import build_inquiry_deps, run_inquiry
from src.agents.inquiry.session import (
    clear_inquiry_session,
    combine_handoff_reply,
    is_terminal_phase,
    make_inquiry_keys,
    persist_inquiry_state,
    should_execute_handoff,
)
from src.agents.workers.inquiry_agent import handle_handoff
from src.agents.workers.knowledge_agent import answer_knowledge_question
from src.agents.workers.operation_agent import get_operation_agent
from src.agents.workers.report_agent import get_report_agent
from src.agents.knowledge.tool_access import OPERATION_ROLES
from src.infra.redis_cache import get_checkpointer_redis


DRUG_AGENT_DISABLED_MESSAGE = (
    "药物咨询功能正在接入受控证据路径，当前无法提供具体用药结论。"
    "请携带药品清单咨询医生或药师；如出现呼吸困难、意识异常等紧急情况，请立即就医。"
)
OPERATION_ACCESS_DENIED_MESSAGE = "当前角色无权访问医院运营数据。"


@dataclass
class UserContext:  # 用户上下文
    user_id: str
    session_id: str
    role: str = "patient"


# 仅第一轮会发起调用
@tool
async def call_inquiry_agent(message: str, runtime: ToolRuntime[UserContext]) -> str:
    """
    启动智慧问诊流程。
    适用场景：患者首次描述症状、询问挂哪个科室时。
    后续多轮对话由系统自动路由，无需再次调用此工具。

    Args:
        message    : 患者描述的症状或问诊需求
    """
    # 获取当前会话 ID 和用户 ID
    session_id = runtime.context.session_id
    user_id = runtime.context.user_id
    deps = build_inquiry_deps()

    # 首轮：初始化空状态，执行第一轮问诊; 调用工作流
    reply, new_state = await run_inquiry(
        user_message=message,
        thread_id=f"{user_id}:{session_id}",
        deps=deps,
        existing_state=None,  # 首轮，无历史状态
        user_id=user_id,
    )

    # 首轮即收敛（精确症状/急症等）：触发挂号移交，不设活跃标记
    if is_terminal_phase(new_state.phase):
        if should_execute_handoff(new_state.phase) and new_state.handoff_payload:
            handoff_reply = await handle_handoff(new_state.handoff_payload)
            return combine_handoff_reply(reply, handoff_reply)
        return reply

    # 问诊未结束：保存状态，设置活跃标记，等待后续轮次
    redis = get_checkpointer_redis()
    active_key, state_key = make_inquiry_keys(user_id=user_id, session_id=session_id)
    await persist_inquiry_state(
        redis,
        active_key=active_key,
        state_key=state_key,
        state=new_state,
    )

    return reply


@tool
async def call_report_agent(message: str) -> str:
    """
    调用报告解读Agent，解读患者的检验报告或影像报告。
    适用场景：患者上传了报告需要解读、询问报告中某项指标含义时。
    message: 报告内容描述或患者的具体问题。
    """
    agent = get_report_agent()
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": message}]}
    )
    return result["messages"][-1].content


@tool
async def call_drug_agent(message: str) -> str:
    """
    药物咨询安全阻断入口。
    当前尚未接入受控 Evidence 路径，不执行模型推荐、交互判断或处方结论；
    对所有用药问题只返回固定安全说明。
    message: 患者的用药问题或处方信息。
    """
    _ = message
    return DRUG_AGENT_DISABLED_MESSAGE


@tool
async def call_knowledge_agent(
    message: str,
    runtime: ToolRuntime[UserContext],
) -> str:
    """
    调用知识问答Agent，回答医学知识类问题。
    适用场景：询问疾病知识、治疗方案、医学术语解释、文献检索时。
    message: 患者或医生的医学知识问题。
    """
    context = runtime.context
    return await answer_knowledge_question(
        message,
        user_id=context.user_id,
        session_id=context.session_id,
        role=context.role,
    )


@tool
async def call_operation_agent(
    message: str,
    runtime: ToolRuntime[UserContext],
) -> str:
    """
    调用运营数据Agent，查询医院运营统计数据。
    适用场景：运营人员询问就诊量、收入、科室排名等运营数据时。
    message: 运营人员的数据查询需求（自然语言）。
    """
    if runtime.context.role not in OPERATION_ROLES:
        return OPERATION_ACCESS_DENIED_MESSAGE

    agent = get_operation_agent()
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": message}]}
    )
    return result["messages"][-1].content


# 所有 Worker 工具列表，供 Supervisor 使用
WORKER_TOOLS = [
    call_inquiry_agent,
    call_report_agent,
    call_drug_agent,
    call_knowledge_agent,
]
