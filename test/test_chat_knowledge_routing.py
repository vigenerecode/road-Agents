from langchain.tools import ToolRuntime
from langchain_core.messages import AIMessage

from src.agents.tools import worker_tools
from src.agents.tools.worker_tools import call_knowledge_agent
from src.api.routers import chat as chat_module


def _tool_runtime(context):
    return ToolRuntime(
        state={},
        context=context,
        config={"configurable": {"thread_id": f"{context.user_id}:{context.session_id}"}},
        stream_writer=lambda _value: None,
        tool_call_id="knowledge-tool-call",
        store=None,
        tools=[],
    )


async def test_chat_routes_knowledge_request_through_worker_context(monkeypatch):
    captured = {}

    class FakeRedis:
        async def exists(self, _key):
            return False

    async def _fake_answer(question, **kwargs):
        captured["question"] = question
        captured.update(kwargs)
        return "react main-path answer"

    class FakeSupervisor:
        async def ainvoke(self, payload, *, config, context):
            captured["thread_id"] = config["configurable"]["thread_id"]
            answer = await call_knowledge_agent.coroutine(
                message=payload["messages"][0]["content"],
                runtime=_tool_runtime(context),
            )
            return {"messages": [AIMessage(content=answer)]}

    async def _fake_get_supervisor_agent():
        return FakeSupervisor()

    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: FakeRedis())
    monkeypatch.setattr(chat_module, "get_supervisor_agent", _fake_get_supervisor_agent)
    monkeypatch.setattr(worker_tools, "answer_knowledge_question", _fake_answer)

    response = await chat_module.chat(
        chat_module.ChatRequest(
            user_id="user-1",
            session_id="session-1",
            message="高血压是什么？",
        ),
        db=None,
    )

    assert response.reply == "react main-path answer"
    assert response.session_id == "session-1"
    assert captured == {
        "thread_id": "user-1:session-1",
        "question": "高血压是什么？",
        "user_id": "user-1",
        "session_id": "session-1",
        "role": "patient",
    }


async def test_chat_stream_passes_patient_context_to_supervisor(monkeypatch):
    captured = {}

    class FakeRedis:
        async def exists(self, _key):
            return False

    class FakeSupervisor:
        async def astream(
            self,
            payload,
            *,
            config,
            stream_mode,
            context=None,
        ):
            captured["message"] = payload["messages"][0]["content"]
            captured["thread_id"] = config["configurable"]["thread_id"]
            captured["stream_mode"] = stream_mode
            captured["context"] = context
            yield AIMessage(content="stream answer"), {}

    async def _fake_get_supervisor_agent():
        return FakeSupervisor()

    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: FakeRedis())
    monkeypatch.setattr(chat_module, "get_supervisor_agent", _fake_get_supervisor_agent)

    response = await chat_module.chat_stream(
        chat_module.ChatRequest(
            user_id="user-stream",
            session_id="session-stream",
            message="糖尿病是什么？",
        ),
        db=None,
    )
    chunks = [chunk async for chunk in response.body_iterator]

    assert captured["message"] == "糖尿病是什么？"
    assert captured["thread_id"] == "user-stream:session-stream"
    assert captured["stream_mode"] == "messages"
    assert captured["context"].user_id == "user-stream"
    assert captured["context"].session_id == "session-stream"
    assert captured["context"].role == "patient"
    assert any("stream answer" in chunk for chunk in chunks)
    assert all('"type": "error"' not in chunk for chunk in chunks)
