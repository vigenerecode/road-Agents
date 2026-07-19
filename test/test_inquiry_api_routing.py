from __future__ import annotations

import inspect
import json

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain.tools import ToolRuntime
from langchain_core.messages import AIMessage, HumanMessage

from src.agents.inquiry.state import (
    InquiryHandoffPayload,
    InquiryPhase,
    InquiryState,
)
from src.agents.tools import worker_tools
from src.api.routers import chat as chat_module
from src.core.error_response import ApiError, INTERNAL_ERROR_MESSAGE
from src.infra.database import get_db
from src.main import app


async def _override_db():
    yield None


def _tool_runtime(user_id: str = "user-1", session_id: str = "session-1") -> ToolRuntime:
    context = worker_tools.UserContext(user_id=user_id, session_id=session_id)
    return ToolRuntime(
        state={},
        context=context,
        config={"configurable": {"thread_id": f"{user_id}:{session_id}"}},
        stream_writer=lambda _value: None,
        tool_call_id="inquiry-routing-test",
        store=None,
    )


def _events_from_chunks(chunks: list[str | bytes]) -> list[dict]:
    events: list[dict] = []
    for chunk in chunks:
        text = chunk.decode() if isinstance(chunk, bytes) else chunk
        for line in text.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line.removeprefix("data: ")))
    return events


def _handoff_payload(session_id: str = "session-1") -> InquiryHandoffPayload:
    return InquiryHandoffPayload(
        patient_id="user-1",
        confirmed_symptoms=["胃痛"],
        primary_disease="急性胃炎",
        primary_confidence=0.9,
        department="消化内科",
        session_id=session_id,
    )


class RecordingPipeline:
    def __init__(self, owner: "RecordingRedis", transaction: bool):
        self.owner = owner
        self.transaction = transaction
        self.ops: list[tuple[str, str, str, int | None]] = []

    def set(self, key: str, value: str, ex: int | None = None) -> "RecordingPipeline":
        self.ops.append(("set", key, value, ex))
        return self

    async def execute(self):
        self.owner.executed.append(self)
        return [True for _ in self.ops]


class RecordingRedis:
    def __init__(self, *, exists: bool = False, raw_state: str | bytes | None = None):
        self.exists_value = exists
        self.raw_state = raw_state
        self.deleted: list[tuple[str, ...]] = []
        self.executed: list[RecordingPipeline] = []

    async def exists(self, _key: str) -> bool:
        return self.exists_value

    async def get(self, _key: str):
        return self.raw_state

    async def delete(self, *keys: str):
        self.deleted.append(keys)
        return len(keys)

    def pipeline(self, transaction: bool = True) -> RecordingPipeline:
        return RecordingPipeline(self, transaction)


def test_make_keys_uses_exact_contract_and_isolates_users():
    active_key, state_key = chat_module._make_keys("user-1", "session-1")
    other_active_key, other_state_key = chat_module._make_keys("user-2", "session-1")
    session_active_key, session_state_key = chat_module._make_keys("user-1", "session-2")

    assert active_key == "inquiry_active:user-1:session-1"
    assert state_key == "inquiry_state:user-1:session-1"
    assert other_active_key == "inquiry_active:user-2:session-1"
    assert other_state_key == "inquiry_state:user-2:session-1"
    assert session_active_key == "inquiry_active:user-1:session-2"
    assert session_state_key == "inquiry_state:user-1:session-2"
    assert (active_key, state_key) != (other_active_key, other_state_key)
    assert (active_key, state_key) != (session_active_key, session_state_key)


async def test_run_inquiry_turn_accepts_user_id_and_starts_new_inquiry_when_state_missing(
    monkeypatch,
):
    signature = inspect.signature(chat_module._run_inquiry_turn)
    assert "user_id" in signature.parameters

    captured = {}

    async def fake_run_inquiry(**kwargs):
        captured.update(kwargs)
        return "继续问诊", InquiryState(phase=InquiryPhase.CLARIFY)

    monkeypatch.setattr(chat_module, "build_inquiry_deps", lambda db_session=None: object())
    monkeypatch.setattr(chat_module, "run_inquiry", fake_run_inquiry)

    redis = RecordingRedis(raw_state=None)
    reply = await chat_module._run_inquiry_turn(
        message="我胃痛",
        user_id="user-1",
        thread_id="user-1:session-1",
        redis=redis,
        db=None,
    )

    assert reply == "继续问诊"
    assert captured["thread_id"] == "user-1:session-1"
    assert captured["user_id"] == "user-1"
    assert captured["existing_state"] is None


async def test_run_inquiry_turn_restores_valid_string_and_bytes_state(monkeypatch):
    restored = InquiryState(
        session_id="session-1",
        phase=InquiryPhase.CLARIFY,
        messages=[
            HumanMessage(content="我胃痛"),
            AIMessage(content="请描述具体位置"),
        ],
    )

    for raw_state in (restored.model_dump_json(), restored.model_dump_json().encode()):
        captured = {}

        async def fake_run_inquiry(**kwargs):
            captured["existing_state"] = kwargs["existing_state"]
            return "继续问诊", InquiryState(phase=InquiryPhase.CLARIFY)

        monkeypatch.setattr(chat_module, "build_inquiry_deps", lambda db_session=None: object())
        monkeypatch.setattr(chat_module, "run_inquiry", fake_run_inquiry)

        reply = await chat_module._run_inquiry_turn(
            message="还是胃痛",
            user_id="user-1",
            thread_id="user-1:session-1",
            redis=RecordingRedis(raw_state=raw_state),
            db=None,
        )

        assert reply == "继续问诊"
        assert isinstance(captured["existing_state"], InquiryState)
        assert isinstance(captured["existing_state"].messages[0], HumanMessage)
        assert isinstance(captured["existing_state"].messages[1], AIMessage)


async def test_run_inquiry_turn_clears_corrupt_state_and_raises_stable_api_error(monkeypatch):
    monkeypatch.setattr(chat_module, "build_inquiry_deps", lambda db_session=None: object())

    redis = RecordingRedis(raw_state=b"{not-json")

    try:
        await chat_module._run_inquiry_turn(
            message="我胃痛",
            user_id="user-1",
            thread_id="user-1:session-1",
            redis=redis,
            db=None,
        )
    except ApiError as exc:
        assert exc.code == "CHAT_INTERNAL_ERROR"
        assert exc.message == INTERNAL_ERROR_MESSAGE
        assert exc.status_code == 500
    else:
        raise AssertionError("expected ApiError for corrupt redis state")

    assert redis.deleted == [("inquiry_active:user-1:session-1", "inquiry_state:user-1:session-1")]


async def test_chat_active_rest_bypasses_supervisor(monkeypatch):
    redis = RecordingRedis(exists=True)

    async def fake_run_inquiry_turn(*, message, user_id, thread_id, redis, db):
        assert message == "我胃痛"
        assert user_id == "user-1"
        assert thread_id == "user-1:session-1"
        return "active reply"

    async def fail_supervisor():
        raise AssertionError("supervisor should not run for active inquiry")

    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: redis)
    monkeypatch.setattr(chat_module, "_run_inquiry_turn", fake_run_inquiry_turn)
    monkeypatch.setattr(chat_module, "get_supervisor_agent", fail_supervisor)

    response = await chat_module.chat(
        chat_module.ChatRequest(
            user_id="user-1",
            session_id="session-1",
            message="我胃痛",
        ),
        db=None,
    )

    assert response.reply == "active reply"
    assert response.session_id == "session-1"


async def test_chat_inactive_rest_invokes_supervisor_with_thread_and_context(monkeypatch):
    captured = {}

    class FakeSupervisor:
        async def ainvoke(self, payload, *, config, context):
            captured["message"] = payload["messages"][0]["content"]
            captured["thread_id"] = config["configurable"]["thread_id"]
            captured["context"] = context
            return {"messages": [AIMessage(content="supervisor reply")]}

    async def fake_get_supervisor_agent():
        return FakeSupervisor()

    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: RecordingRedis(exists=False))
    monkeypatch.setattr(chat_module, "get_supervisor_agent", fake_get_supervisor_agent)

    response = await chat_module.chat(
        chat_module.ChatRequest(
            user_id="user-1",
            session_id="session-1",
            message="高血压是什么？",
        ),
        db=None,
    )

    assert response.reply == "supervisor reply"
    assert captured["message"] == "高血压是什么？"
    assert captured["thread_id"] == "user-1:session-1"
    assert captured["context"].user_id == "user-1"
    assert captured["context"].session_id == "session-1"


async def test_chat_stream_active_emits_one_token_and_one_done(monkeypatch):
    redis = RecordingRedis(exists=True)

    async def fake_run_inquiry_turn(*, message, user_id, thread_id, redis, db):
        assert message == "我胃痛"
        assert user_id == "user-1"
        assert thread_id == "user-1:session-1"
        return "active stream reply"

    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: redis)
    monkeypatch.setattr(chat_module, "_run_inquiry_turn", fake_run_inquiry_turn)

    response = await chat_module.chat_stream(
        chat_module.ChatRequest(
            user_id="user-1",
            session_id="session-1",
            message="我胃痛",
        ),
        db=None,
    )
    chunks = [chunk async for chunk in response.body_iterator]
    events = _events_from_chunks(chunks)

    assert events == [
        {"type": "token", "content": "active stream reply"},
        {"type": "done", "session_id": "session-1"},
    ]


async def test_chat_stream_inactive_streams_supervisor_content_and_one_done(monkeypatch):
    class FakeSupervisor:
        async def astream(self, payload, *, config, context=None, stream_mode):
            assert payload["messages"][0]["content"] == "糖尿病是什么？"
            assert config["configurable"]["thread_id"] == "user-1:session-1"
            assert stream_mode == "messages"
            assert context.user_id == "user-1"
            assert context.session_id == "session-1"
            yield AIMessage(content="片段1"), {}
            yield AIMessage(content="片段2"), {}

    async def fake_get_supervisor_agent():
        return FakeSupervisor()

    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: RecordingRedis(exists=False))
    monkeypatch.setattr(chat_module, "get_supervisor_agent", fake_get_supervisor_agent)

    response = await chat_module.chat_stream(
        chat_module.ChatRequest(
            user_id="user-1",
            session_id="session-1",
            message="糖尿病是什么？",
        ),
        db=None,
    )
    chunks = [chunk async for chunk in response.body_iterator]
    events = _events_from_chunks(chunks)

    assert events == [
        {"type": "token", "content": "片段1"},
        {"type": "token", "content": "片段2"},
        {"type": "done", "session_id": "session-1"},
    ]


async def test_corrupt_state_yields_stable_rest_and_sse_public_errors(monkeypatch):
    redis = RecordingRedis(exists=True, raw_state='{"bad": ')
    monkeypatch.setattr(chat_module, "get_checkpointer_redis", lambda: redis)
    app.dependency_overrides[get_db] = _override_db
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            rest_response = await client.post(
                "/api/v1/chat",
                json={
                    "user_id": "user-1",
                    "session_id": "session-1",
                    "message": "我胃痛",
                },
            )
            stream_response = await client.post(
                "/api/v1/chat/stream",
                json={
                    "user_id": "user-1",
                    "session_id": "session-1",
                    "message": "我胃痛",
                },
            )
    finally:
        app.dependency_overrides.clear()

    assert rest_response.status_code == 500
    assert rest_response.json() == {
        "code": "CHAT_INTERNAL_ERROR",
        "message": INTERNAL_ERROR_MESSAGE,
        "trace_id": rest_response.headers["x-trace-id"],
    }

    stream_events = _events_from_chunks([stream_response.text])
    assert stream_response.status_code == 200
    assert stream_events == [
        {
            "type": "error",
            "code": "CHAT_STREAM_ERROR",
            "message": INTERNAL_ERROR_MESSAGE,
            "trace_id": stream_response.headers["x-trace-id"],
        }
    ]
    assert redis.deleted == [
        ("inquiry_active:user-1:session-1", "inquiry_state:user-1:session-1"),
        ("inquiry_active:user-1:session-1", "inquiry_state:user-1:session-1"),
    ]


async def test_run_inquiry_turn_persists_nonterminal_state_with_transactional_pipeline(
    monkeypatch,
):
    async def fake_run_inquiry(**_kwargs):
        return "继续问诊", InquiryState(
            session_id="session-1",
            phase=InquiryPhase.CLARIFY,
            messages=[AIMessage(content="继续问诊")],
        )

    monkeypatch.setattr(chat_module, "build_inquiry_deps", lambda db_session=None: object())
    monkeypatch.setattr(chat_module, "run_inquiry", fake_run_inquiry)

    redis = RecordingRedis()
    reply = await chat_module._run_inquiry_turn(
        message="我胃痛",
        user_id="user-1",
        thread_id="user-1:session-1",
        redis=redis,
        db=None,
    )

    assert reply == "继续问诊"
    assert len(redis.executed) == 1
    pipeline = redis.executed[0]
    assert pipeline.transaction is True
    assert [op[:2] for op in pipeline.ops] == [
        ("set", "inquiry_state:user-1:session-1"),
        ("set", "inquiry_active:user-1:session-1"),
    ]
    assert [op[3] for op in pipeline.ops] == [3600, 3600]


async def test_run_inquiry_turn_terminal_handoff_deletes_keys_and_executes_handoff_once(
    monkeypatch,
):
    calls = {"handoff": 0}

    async def fake_run_inquiry(**_kwargs):
        return "问诊结论", InquiryState(
            session_id="session-1",
            phase=InquiryPhase.HANDOFF,
            handoff_payload=_handoff_payload(),
        )

    async def fake_handle_handoff(payload):
        calls["handoff"] += 1
        assert payload.department == "消化内科"
        return "挂号结果"

    monkeypatch.setattr(chat_module, "build_inquiry_deps", lambda db_session=None: object())
    monkeypatch.setattr(chat_module, "run_inquiry", fake_run_inquiry)
    monkeypatch.setattr(chat_module, "handle_handoff", fake_handle_handoff)

    redis = RecordingRedis()
    reply = await chat_module._run_inquiry_turn(
        message="我胃痛",
        user_id="user-1",
        thread_id="user-1:session-1",
        redis=redis,
        db=None,
    )

    assert reply == "问诊结论\n\n---\n挂号结果"
    assert calls["handoff"] == 1
    assert redis.deleted == [("inquiry_active:user-1:session-1", "inquiry_state:user-1:session-1")]


async def test_run_inquiry_turn_terminal_end_deletes_keys_without_handoff(
    monkeypatch,
):
    calls = {"handoff": 0}

    async def fake_run_inquiry(**_kwargs):
        return "问诊结束", InquiryState(
            session_id="session-1",
            phase=InquiryPhase.END,
            handoff_payload=_handoff_payload(),
        )

    async def fail_handle_handoff(_payload):
        calls["handoff"] += 1
        raise AssertionError("handoff should not run for END")

    monkeypatch.setattr(chat_module, "build_inquiry_deps", lambda db_session=None: object())
    monkeypatch.setattr(chat_module, "run_inquiry", fake_run_inquiry)
    monkeypatch.setattr(chat_module, "handle_handoff", fail_handle_handoff)

    redis = RecordingRedis()
    reply = await chat_module._run_inquiry_turn(
        message="我胃痛",
        user_id="user-1",
        thread_id="user-1:session-1",
        redis=redis,
        db=None,
    )

    assert reply == "问诊结束"
    assert calls["handoff"] == 0
    assert redis.deleted == [("inquiry_active:user-1:session-1", "inquiry_state:user-1:session-1")]


async def test_call_inquiry_agent_treats_handoff_as_terminal(monkeypatch):
    calls = {"handoff": 0}

    async def fake_run_inquiry(**kwargs):
        assert kwargs["user_id"] == "user-1"
        return "问诊结论", InquiryState(
            session_id="session-1",
            phase=InquiryPhase.HANDOFF,
            handoff_payload=_handoff_payload(),
        )

    async def fake_handle_handoff(payload):
        calls["handoff"] += 1
        assert payload.primary_disease == "急性胃炎"
        return "挂号结果"

    def fail_get_redis():
        raise AssertionError("redis should not be used for first-turn HANDOFF")

    monkeypatch.setattr(worker_tools, "build_inquiry_deps", lambda: object())
    monkeypatch.setattr(worker_tools, "run_inquiry", fake_run_inquiry)
    monkeypatch.setattr(worker_tools, "handle_handoff", fake_handle_handoff)
    monkeypatch.setattr(worker_tools, "get_checkpointer_redis", fail_get_redis)

    reply = await worker_tools.call_inquiry_agent.coroutine(
        message="我胃痛",
        runtime=_tool_runtime(),
    )

    assert reply == "问诊结论\n\n---\n挂号结果"
    assert calls["handoff"] == 1


async def test_call_inquiry_agent_treats_end_as_terminal_without_redis(monkeypatch):
    async def fake_run_inquiry(**kwargs):
        assert kwargs["user_id"] == "user-1"
        return "问诊结束", InquiryState(
            session_id="session-1",
            phase=InquiryPhase.END,
            handoff_payload=_handoff_payload(),
        )

    async def fail_handle_handoff(_payload):
        raise AssertionError("handoff should not run for first-turn END")

    def fail_get_redis():
        raise AssertionError("redis should not be used for first-turn END")

    monkeypatch.setattr(worker_tools, "build_inquiry_deps", lambda: object())
    monkeypatch.setattr(worker_tools, "run_inquiry", fake_run_inquiry)
    monkeypatch.setattr(worker_tools, "handle_handoff", fail_handle_handoff)
    monkeypatch.setattr(worker_tools, "get_checkpointer_redis", fail_get_redis)

    reply = await worker_tools.call_inquiry_agent.coroutine(
        message="我胃痛",
        runtime=_tool_runtime(),
    )

    assert reply == "问诊结束"


def test_inquiry_state_roundtrip_preserves_human_and_ai_message_types():
    state = InquiryState(
        session_id="session-1",
        phase=InquiryPhase.CLARIFY,
        messages=[
            HumanMessage(content="我胃痛"),
            AIMessage(content="请描述持续时间"),
        ],
    )

    restored = InquiryState.model_validate_json(state.model_dump_json())

    assert isinstance(restored.messages[0], HumanMessage)
    assert isinstance(restored.messages[1], AIMessage)
    assert restored.messages[0].content == "我胃痛"
    assert restored.messages[1].content == "请描述持续时间"
