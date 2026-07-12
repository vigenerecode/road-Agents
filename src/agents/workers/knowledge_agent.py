# src/agents/workers/knowledge_agent.py

from langchain_deepseek import ChatDeepSeek
from langchain_community.embeddings import DashScopeEmbeddings
from loguru import logger

from src.core.config import get_settings
from src.infra.neo4j_client import get_neo4j_driver
from src.infra.vector_store import get_vector_store
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tools import KnowledgeDeps

settings = get_settings()

KNOWLEDGE_FRAMEWORK_DISABLED_ERROR = (
    "Knowledge framework Agent 尚未接入受控证据路径，"
    "legacy framework 模式已禁用。"
)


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
    _ = db_session, user_id, role
    raise RuntimeError(KNOWLEDGE_FRAMEWORK_DISABLED_ERROR)


def get_knowledge_agent():
    raise RuntimeError(KNOWLEDGE_FRAMEWORK_DISABLED_ERROR)


async def run_knowledge_react(
    question: str,
    db_session=None,
    user_id: str = "anonymous",
    role: str = "patient",
    session_id: str | None = None,
    max_steps: int = 4,
):
    """自研 ReAct Tool Runner 路径（P1 Registry + P2 Trace + P3 Runner 三者接通）。

    - 工具走 ToolRegistry.dispatch（超时/重试/降级/异常隔离）
    - 每步写入 AgentTracer（可 replay）
    - max_steps / 重复调用检测 / 未注册工具拒绝在 Runner 内控制

    返回 ReActResult（含 answer / steps / stop_reason / trace_id / tool_calls）。
    """
    from src.agents.knowledge.tool_registry_factory import build_tool_registry
    from src.agents.knowledge.react_runner import ReActToolRunner
    from src.agents.knowledge.critic_agent import EvidenceCriticAgent
    from src.infra.agent_trace import AgentTracer

    deps = _build_deps(db_session, user_id, role)
    registry = build_tool_registry(deps)
    critic = None
    if settings.CRITIC_MODE != "off":
        critic_llm = ChatDeepSeek(
            model=settings.CHAT_MODEL,
            api_key=settings.DEEPSEEK_API_KEY,
            temperature=0,
        )
        critic = EvidenceCriticAgent(
            critic_llm,
            timeout_seconds=settings.CRITIC_TIMEOUT_SECONDS,
            rubric_version=settings.CRITIC_RUBRIC_VERSION,
        )
    tracer = AgentTracer()
    tracer.record(
        node="runner_start",
        status="ok",
        event_code="REACT_MODE",
    )
    runner = ReActToolRunner(
        llm=deps.llm,
        registry=registry,
        max_steps=max_steps,
        tracer=tracer,
        role=role,
        critic=critic,
        critic_mode=settings.CRITIC_MODE,
        critic_min_confidence=settings.CRITIC_MIN_CONFIDENCE,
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
        logger.warning("knowledge_framework_mode_blocked")
        return INSUFFICIENT_EVIDENCE_MESSAGE

    raise ValueError(f"Unsupported KNOWLEDGE_AGENT_MODE: {selected_mode}")
