# src/agents/workers/knowledge_agent.py

from langchain.agents import create_agent
from langchain_deepseek import ChatDeepSeek
from langchain_community.embeddings import DashScopeEmbeddings
from loguru import logger

from src.core.config import get_settings
from src.infra.neo4j_client import get_neo4j_driver
from src.infra.vector_store import get_vector_store
from src.agents.knowledge.tools import KnowledgeDeps, build_knowledge_tools

settings = get_settings()

KNOWLEDGE_SYSTEM_PROMPT = """你是天宫医疗的知识问答助手，面向医生、药师和企业内部员工提供专业知识服务。

## 你的能力

你拥有五个检索工具，根据问题类型选择最合适的工具：

1. search_knowledge_docs — 文档检索
   适用：查询临床指南、药品说明书、医院制度SOP、医学文献
   示例："高血压诊疗指南推荐的一线用药"、"阿莫西林的禁忌症"

2. search_knowledge_graph — 知识图谱检索
   适用：查询疾病与症状/药物/科室/检查/食物的关系，多跳推理
   示例："糖尿病的常用药有哪些"、"头痛可能是什么疾病需要做什么检查"

3. search_knowledge_sql — 运营数据查询
   适用：统计数据、数量、排名、趋势、库存
   示例："上个月各科室问诊量排名"、"库存不足100的OTC药品"

4. search_knowledge_multi — 多通道融合检索（复杂问题首选）
   适用：需要同时参考文档和知识图谱才能回答的复杂问题
   示例："糖尿病合并肾功能不全的降糖方案"、"高血压患者能用哪些感冒药"

5. review_prescription_tool — 处方审核
   适用：校验处方安全性（剂量、配伍禁忌、过敏冲突、重复用药）
   示例："帮我审核这张处方：阿莫西林0.5g tid + 甲硝唑0.4g bid"

## 工具选择策略

- 简单的文档查询 → search_knowledge_docs
- 实体关系查询 → search_knowledge_graph
- 统计数据查询 → search_knowledge_sql
- 涉及"合并症+用药"、"禁忌+推荐"等复杂问题 → search_knowledge_multi
- 处方审核、用药安全校验 → review_prescription_tool
- 不确定时优先用 search_knowledge_multi，它会自动融合多个来源

## 工作原则

1. 回答必须基于工具返回的检索结果，不要编造信息
2. 回答中必须标注信息来源
3. 如果所有工具都未找到相关信息，明确告知用户
4. 涉及用药安全的问题，必须提醒"请遵医嘱"
5. 语言专业但易懂"""


def _build_deps(db_session=None, user_id="anonymous", role="patient") -> KnowledgeDeps:
    llm = ChatDeepSeek(
        model=settings.CHAT_MODEL,
        api_key=settings.DEEPSEEK_API_KEY,
        temperature=0.3,
    )
    embedding_model = DashScopeEmbeddings(
        model=settings.EMBEDDING_MODEL,
        dashscope_api_key=settings.DASHSCOPE_API_KEY,
    )
    neo4j_driver = get_neo4j_driver()
    vector_store = get_vector_store()
    return KnowledgeDeps(
        llm=llm,
        embedding_model=embedding_model,
        vector_store=vector_store,
        neo4j_driver=neo4j_driver,
        db_session=db_session,
        user_id=user_id,
        role=role,
    )


def create_knowledge_agent(db_session=None, user_id="anonymous", role="patient"):
    deps = _build_deps(db_session, user_id, role)
    tools = build_knowledge_tools(deps)
    llm = ChatDeepSeek(
        model=settings.CHAT_MODEL,
        api_key=settings.DEEPSEEK_API_KEY,
        temperature=0.3,
    )
    return create_agent(
        model=llm,
        tools=tools,
        system_prompt=KNOWLEDGE_SYSTEM_PROMPT,
        name="knowledge_agent",
    )


_knowledge_agent = None

def get_knowledge_agent():
    global _knowledge_agent
    if _knowledge_agent is None:
        _knowledge_agent = create_knowledge_agent()
    return _knowledge_agent


async def run_knowledge_react(
    question: str,
    db_session=None,
    user_id: str = "anonymous",
    role: str = "patient",
    session_id: str | None = None,
    max_steps: int = 4,
):
    """自研 ReAct Tool Runner 路径（P1 Registry + P2 Trace + P3 Runner 三者接通）。

    与 create_agent 的框架内置循环并存，作为可切换的自研实现：
    - 工具走 ToolRegistry.dispatch（超时/重试/降级/异常隔离）
    - 每步写入 AgentTracer（可 replay）
    - max_steps / 重复调用检测 / 未注册工具拒绝在 Runner 内控制

    返回 ReActResult（含 answer / steps / stop_reason / trace_id / tool_calls）。
    """
    from src.agents.knowledge.tool_registry_factory import build_tool_registry
    from src.agents.knowledge.react_runner import ReActToolRunner
    from src.infra.agent_trace import AgentTracer

    deps = _build_deps(db_session, user_id, role)
    registry = build_tool_registry(deps)
    tracer = AgentTracer(session_id=session_id, user_id=user_id)
    tracer.record(
        node="runner_start",
        status="ok",
        observation_summary="mode=react",
    )
    runner = ReActToolRunner(
        llm=deps.llm, registry=registry, max_steps=max_steps, tracer=tracer,
    )
    return await runner.run(question)


async def answer_knowledge_question(
    question: str,
    *,
    db_session=None,
    user_id: str = "anonymous",
    role: str = "patient",
    session_id: str | None = None,
    mode: str | None = None,
) -> str:
    """Run the configured Knowledge Agent implementation behind one interface."""
    selected_mode = mode or settings.KNOWLEDGE_AGENT_MODE
    if selected_mode == "react":
        result = await run_knowledge_react(
            question,
            db_session=db_session,
            user_id=user_id,
            role=role,
            session_id=session_id,
            max_steps=settings.KNOWLEDGE_REACT_MAX_STEPS,
        )
        logger.info(
            "Knowledge Agent 完成 | mode=react trace_id={} stop_reason={}",
            result.trace_id,
            result.stop_reason,
        )
        return result.answer

    if selected_mode == "framework":
        agent = create_knowledge_agent(
            db_session=db_session,
            user_id=user_id,
            role=role,
        )
        result = await agent.ainvoke(
            {"messages": [{"role": "user", "content": question}]}
        )
        return str(result["messages"][-1].content)

    raise ValueError(f"Unsupported KNOWLEDGE_AGENT_MODE: {selected_mode}")
