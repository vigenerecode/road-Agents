from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage
from langchain.tools import ToolRuntime

from src.agents.tools import worker_tools
from src.agents.tools.worker_tools import UserContext, call_knowledge_agent
from src.agents.knowledge.tools import KnowledgeDeps, build_knowledge_tools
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
async def test_answer_knowledge_question_routes_to_framework(monkeypatch):
    captured = {}

    class FakeAgent:
        async def ainvoke(self, payload):
            captured["payload"] = payload
            return {"messages": [AIMessage(content="framework answer")]}

    def _fake_create_knowledge_agent(**kwargs):
        captured["create_kwargs"] = kwargs
        return FakeAgent()

    monkeypatch.setattr(
        knowledge_agent,
        "create_knowledge_agent",
        _fake_create_knowledge_agent,
    )

    answer = await knowledge_agent.answer_knowledge_question(
        "糖尿病是什么？",
        db_session="db",
        user_id="u2",
        role="patient",
        session_id="s2",
        mode="framework",
    )

    assert answer == "framework answer"
    assert captured["create_kwargs"] == {
        "db_session": "db",
        "user_id": "u2",
        "role": "patient",
    }
    assert captured["payload"] == {
        "messages": [{"role": "user", "content": "糖尿病是什么？"}]
    }


@pytest.mark.asyncio
async def test_answer_knowledge_question_rejects_unknown_mode():
    with pytest.raises(ValueError, match="Unsupported KNOWLEDGE_AGENT_MODE"):
        await knowledge_agent.answer_knowledge_question("问题", mode="invalid")


@pytest.mark.asyncio
async def test_run_knowledge_react_records_mode_start(monkeypatch):
    from src.agents.knowledge import react_runner as react_runner_module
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

    class FakeRunner:
        def __init__(self, *, llm, registry, max_steps, tracer):
            captured["runner"] = {
                "llm": llm,
                "registry": registry,
                "max_steps": max_steps,
                "tracer": tracer,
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
        "observation_summary": "mode=react",
    }


def _tool_runtime(context: UserContext) -> ToolRuntime:
    return ToolRuntime(
        state={},
        context=context,
        config={"configurable": {"thread_id": f"{context.user_id}:{context.session_id}"}},
        stream_writer=lambda _value: None,
        tool_call_id="tool-call-1",
        store=None,
        tools=[],
    )


def test_user_context_defaults_to_patient_role():
    context = UserContext(user_id="u1", session_id="s1")
    assert context.role == "patient"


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
