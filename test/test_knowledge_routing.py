from types import SimpleNamespace

import pytest
from langchain.tools import ToolRuntime

from src.agents.tools import worker_tools
from src.agents.tools.worker_tools import UserContext, call_knowledge_agent
from src.agents import supervisor_agent
from src.agents.knowledge.tools import KnowledgeDeps, build_knowledge_tools
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.workers import knowledge_agent


@pytest.mark.asyncio
async def test_answer_knowledge_question_routes_to_react(monkeypatch):
    captured = {}

    async def _fake_run_knowledge_react(question, **kwargs):
        captured["question"] = question
        captured.update(kwargs)
        return SimpleNamespace(
            answer="react answer",
            trace_id="trace-1",
            stop_reason="final_answer",
        )

    monkeypatch.setattr(
        knowledge_agent,
        "run_knowledge_react",
        _fake_run_knowledge_react,
    )
    monkeypatch.setattr(knowledge_agent.settings, "KNOWLEDGE_REACT_MAX_STEPS", 6)

    answer = await knowledge_agent.answer_knowledge_question(
        "高血压怎么管理？",
        db_session="db",
        user_id="u1",
        role="doctor",
        session_id="s1",
        mode="react",
    )

    assert answer == "react answer"
    assert captured == {
        "question": "高血压怎么管理？",
        "db_session": "db",
        "user_id": "u1",
        "role": "doctor",
        "session_id": "s1",
        "max_steps": 6,
    }


@pytest.mark.asyncio
async def test_answer_knowledge_question_framework_mode_fails_closed(monkeypatch):
    called = False

    def _forbidden_create_knowledge_agent(**_kwargs):
        nonlocal called
        called = True
        raise AssertionError("framework model must not be created")

    monkeypatch.setattr(
        knowledge_agent,
        "create_knowledge_agent",
        _forbidden_create_knowledge_agent,
    )

    answer = await knowledge_agent.answer_knowledge_question(
        "糖尿病是什么？",
        db_session="db",
        user_id="u2",
        role="patient",
        session_id="s2",
        mode="framework",
    )

    assert answer == INSUFFICIENT_EVIDENCE_MESSAGE
    assert called is False


@pytest.mark.parametrize("entrypoint", ["create_knowledge_agent", "get_knowledge_agent"])
def test_legacy_framework_public_entrypoints_are_disabled(monkeypatch, entrypoint):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("legacy framework model construction must not be reached")

    monkeypatch.setattr(knowledge_agent, "_build_deps", forbidden)
    monkeypatch.setattr(knowledge_agent, "ChatDeepSeek", forbidden)
    monkeypatch.setattr(knowledge_agent, "create_agent", forbidden, raising=False)
    monkeypatch.setattr(knowledge_agent, "_knowledge_agent", None, raising=False)

    with pytest.raises(RuntimeError) as exc_info:
        if entrypoint == "create_knowledge_agent":
            knowledge_agent.create_knowledge_agent(
                db_session="db",
                user_id="u1",
                role="patient",
            )
        else:
            knowledge_agent.get_knowledge_agent()

    assert str(exc_info.value) == (
        "Knowledge framework Agent 尚未接入受控证据路径，"
        "legacy framework 模式已禁用。"
    )


@pytest.mark.asyncio
async def test_answer_knowledge_question_rejects_unknown_mode():
    with pytest.raises(ValueError, match="Unsupported KNOWLEDGE_AGENT_MODE"):
        await knowledge_agent.answer_knowledge_question("问题", mode="invalid")


@pytest.mark.asyncio
async def test_run_knowledge_react_records_mode_start(monkeypatch):
    from src.agents.knowledge import react_runner as react_runner_module
    from src.agents.knowledge import critic_agent as critic_agent_module
    from src.agents.knowledge import tool_registry_factory
    from src.infra import agent_trace

    captured = {}

    class FakeTracer:
        trace_id = "trace-start"

        def __init__(self, **kwargs):
            captured["tracer_kwargs"] = kwargs
            captured["events"] = []

        def record(self, **kwargs):
            captured["events"].append(kwargs)

    class FakeCriticAgent:
        def __init__(self, llm, *, timeout_seconds, rubric_version):
            captured["critic_agent"] = {
                "llm": llm,
                "timeout_seconds": timeout_seconds,
                "rubric_version": rubric_version,
            }

    class FakeChatModel:
        def __init__(self, **kwargs):
            captured["critic_model_kwargs"] = kwargs

    class FakeRunner:
        def __init__(
            self,
            *,
            llm,
            registry,
            max_steps,
            tracer,
            role,
            critic,
            critic_mode,
            critic_min_confidence,
        ):
            captured["runner"] = {
                "llm": llm,
                "registry": registry,
                "max_steps": max_steps,
                "tracer": tracer,
                "role": role,
                "critic": critic,
                "critic_mode": critic_mode,
                "critic_min_confidence": critic_min_confidence,
            }

        async def run(self, question):
            captured["question"] = question
            return SimpleNamespace(
                answer="answer",
                trace_id="trace-start",
                stop_reason="final_answer",
            )

    deps = SimpleNamespace(llm="llm")
    monkeypatch.setattr(knowledge_agent, "_build_deps", lambda *_args: deps)
    monkeypatch.setattr(tool_registry_factory, "build_tool_registry", lambda _deps: "registry")
    monkeypatch.setattr(agent_trace, "AgentTracer", FakeTracer)
    monkeypatch.setattr(react_runner_module, "ReActToolRunner", FakeRunner)
    monkeypatch.setattr(critic_agent_module, "EvidenceCriticAgent", FakeCriticAgent)
    monkeypatch.setattr(knowledge_agent, "ChatDeepSeek", FakeChatModel)
    monkeypatch.setattr(knowledge_agent.settings, "CRITIC_MODE", "shadow")
    monkeypatch.setattr(knowledge_agent.settings, "CRITIC_TIMEOUT_SECONDS", 3.5)
    monkeypatch.setattr(knowledge_agent.settings, "CRITIC_MIN_CONFIDENCE", 0.8)
    monkeypatch.setattr(
        knowledge_agent.settings,
        "CRITIC_RUBRIC_VERSION",
        "medical_critic_v1",
    )

    await knowledge_agent.run_knowledge_react(
        "问题",
        user_id="u1",
        role="patient",
        session_id="s1",
        max_steps=3,
    )

    assert captured["events"][0] == {
        "node": "runner_start",
        "status": "ok",
        "event_code": "REACT_MODE",
    }
    assert captured["tracer_kwargs"] == {}
    assert captured["runner"]["role"] == "patient"
    assert captured["runner"]["critic_mode"] == "shadow"
    assert captured["runner"]["critic_min_confidence"] == 0.8
    assert captured["runner"]["critic"] is not deps.llm
    assert captured["critic_agent"]["timeout_seconds"] == 3.5
    assert captured["critic_agent"]["rubric_version"] == "medical_critic_v1"
    assert captured["critic_agent"]["llm"] is not deps.llm
    assert captured["critic_model_kwargs"] == {
        "model": knowledge_agent.settings.CHAT_MODEL,
        "api_key": knowledge_agent.settings.DEEPSEEK_API_KEY,
        "temperature": 0,
    }


def _tool_runtime(context: UserContext) -> ToolRuntime:
    return ToolRuntime(
        state={},
        context=context,
        config={"configurable": {"thread_id": f"{context.user_id}:{context.session_id}"}},
        stream_writer=lambda _value: None,
        tool_call_id="tool-call-1",
        store=None,
    )


def test_user_context_defaults_to_patient_role():
    context = UserContext(user_id="u1", session_id="s1")
    assert context.role == "patient"


def test_public_supervisor_does_not_expose_or_advertise_operation_agent():
    assert "call_operation_agent" not in {
        item.name for item in worker_tools.WORKER_TOOLS
    }
    assert "call_operation_agent" not in supervisor_agent.SUPERVISOR_SYSTEM_PROMPT


@pytest.mark.asyncio
async def test_patient_direct_operation_call_fails_before_model_construction(
    monkeypatch,
):
    constructed = False

    def _forbidden_get_operation_agent():
        nonlocal constructed
        constructed = True
        raise AssertionError("patient must not construct the operation model")

    monkeypatch.setattr(
        worker_tools,
        "get_operation_agent",
        _forbidden_get_operation_agent,
    )

    result = await worker_tools.call_operation_agent.coroutine(
        message="查询医院收入",
        runtime=_tool_runtime(UserContext(user_id="u1", session_id="s1")),
    )

    assert result == worker_tools.OPERATION_ACCESS_DENIED_MESSAGE
    assert constructed is False
    assert set(worker_tools.call_operation_agent.args) == {"message"}


@pytest.mark.asyncio
async def test_operator_direct_operation_call_still_invokes_model(monkeypatch):
    calls = []

    class _FakeOperationAgent:
        async def ainvoke(self, payload):
            calls.append(payload)
            return {
                "messages": [SimpleNamespace(content="内部运营数据")],
            }

    monkeypatch.setattr(
        worker_tools,
        "get_operation_agent",
        lambda: _FakeOperationAgent(),
    )

    result = await worker_tools.call_operation_agent.coroutine(
        message="查询医院收入",
        runtime=_tool_runtime(
            UserContext(user_id="u2", session_id="s2", role="operator")
        ),
    )

    assert result == "内部运营数据"
    assert calls == [
        {"messages": [{"role": "user", "content": "查询医院收入"}]}
    ]


@pytest.mark.asyncio
async def test_call_knowledge_agent_passes_runtime_context(monkeypatch):
    captured = {}

    async def _fake_answer(question, **kwargs):
        captured["question"] = question
        captured.update(kwargs)
        return "worker answer"

    monkeypatch.setattr(
        worker_tools,
        "answer_knowledge_question",
        _fake_answer,
        raising=False,
    )
    context = UserContext(user_id="u2", session_id="s2", role="doctor")

    answer = await call_knowledge_agent.coroutine(
        message="医学问题",
        runtime=_tool_runtime(context),
    )

    assert answer == "worker answer"
    assert captured == {
        "question": "医学问题",
        "user_id": "u2",
        "session_id": "s2",
        "role": "doctor",
    }
    assert set(call_knowledge_agent.args) == {"message"}


def _knowledge_deps(role: str) -> KnowledgeDeps:
    return KnowledgeDeps(
        llm=None,
        embedding_model=None,
        vector_store=None,
        neo4j_driver=None,
        db_session=None,
        user_id="u1",
        role=role,
    )


@pytest.mark.parametrize(
    ("role", "expected_names"),
    [
        (
            "patient",
            {
                "search_knowledge_docs",
                "search_knowledge_graph",
                "search_knowledge_multi",
            },
        ),
        (
            "operator",
            {
                "search_knowledge_docs",
                "search_knowledge_graph",
                "search_knowledge_sql",
                "search_knowledge_multi",
            },
        ),
        (
            "doctor",
            {
                "search_knowledge_docs",
                "search_knowledge_graph",
                "search_knowledge_sql",
                "search_knowledge_multi",
                "review_prescription_tool",
            },
        ),
    ],
)
def test_framework_tools_follow_role_policy(role, expected_names):
    tools = build_knowledge_tools(_knowledge_deps(role))
    assert {item.name for item in tools} == expected_names
