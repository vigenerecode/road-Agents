from __future__ import annotations

import ast
import logging
from pathlib import Path
from types import SimpleNamespace

from httpx import ASGITransport, AsyncClient
from langchain.tools import ToolRuntime
from loguru import logger

from src import main as main_module
from src.agents.inquiry.state import InquiryPhase
from src.agents.knowledge.audit import QueryAuditLog
from src.agents.knowledge.feedback import save_feedback
from src.agents.knowledge.tool_executor import ToolExecutor
from src.agents.knowledge.tool_specs import ToolSpec
from src.agents.tools import store_tools, worker_tools
from src.core import logger as logger_module
from src.infra.agent_trace import AgentTracer
from src.main import app


CANARY = "P05_LOG_CANARY_7F3C91"
TOKEN_CANARY = "Bearer.P05_JWT_SECRET"


class LogCapture:
    def __enter__(self):
        self.messages: list[str] = []
        self.sink_id = logger.add(
            lambda message: self.messages.append(str(message)),
            format="{message}",
        )
        return self

    def __exit__(self, *_args):
        logger.remove(self.sink_id)

    @property
    def text(self) -> str:
        return "".join(self.messages)


def _is_rooted_at_logger(node: ast.AST) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "logger"
    if isinstance(node, ast.Attribute):
        return _is_rooted_at_logger(node.value)
    if isinstance(node, ast.Call):
        return _is_rooted_at_logger(node.func)
    return False


def _is_logger_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and _is_rooted_at_logger(node.func.value)
    )


def _runtime(*, store=None) -> ToolRuntime:
    context = worker_tools.UserContext(
        user_id=f"user-{CANARY}",
        session_id=f"session-{CANARY}",
    )
    return ToolRuntime(
        state={},
        context=context,
        config={"configurable": {"thread_id": f"user-{CANARY}:session-{CANARY}"}},
        stream_writer=lambda _value: None,
        tool_call_id="p05-log-test",
        store=store,
        tools=[],
    )


def test_create_app_disables_uvicorn_access_logger():
    access_logger = logging.getLogger("uvicorn.access")
    previous_disabled = access_logger.disabled
    previous_propagate = access_logger.propagate
    try:
        access_logger.disabled = False
        access_logger.propagate = True

        main_module.create_app()

        assert access_logger.disabled is True
        assert access_logger.propagate is False
    finally:
        access_logger.disabled = previous_disabled
        access_logger.propagate = previous_propagate


def test_setup_logger_disables_uvicorn_access_logger(monkeypatch, tmp_path):
    settings = SimpleNamespace(LOG_LEVEL="INFO", LOG_DIR=str(tmp_path))
    monkeypatch.setattr(logger_module, "get_settings", lambda: settings)
    monkeypatch.setattr(logger_module.logger, "remove", lambda: None)
    monkeypatch.setattr(logger_module.logger, "add", lambda *_args, **_kwargs: None)
    access_logger = logging.getLogger("uvicorn.access")
    previous_disabled = access_logger.disabled
    previous_propagate = access_logger.propagate
    try:
        access_logger.disabled = False
        access_logger.propagate = True

        logger_module.setup_logger()

        assert access_logger.disabled is True
        assert access_logger.propagate is False
    finally:
        access_logger.disabled = previous_disabled
        access_logger.propagate = previous_propagate


def test_query_audit_log_does_not_emit_raw_payloads():
    with LogCapture() as capture:
        QueryAuditLog.log(
            user_id=f"user-{CANARY}",
            role="patient",
            question=f"question-{CANARY}",
            intent="knowledge_qa",
            channels=["doc_rag"],
            answer_preview=f"answer-{CANARY}",
            duration_ms=12.0,
            hallucination_check={"is_grounded": False},
        )

    assert "knowledge_query" in capture.text
    assert "intent=knowledge_qa" in capture.text
    assert CANARY not in capture.text


async def test_feedback_log_does_not_emit_raw_user_content():
    class FakeResult:
        def fetchone(self):
            return (42424242,)

    class FakeSession:
        async def execute(self, _statement, _parameters):
            return FakeResult()

        async def commit(self):
            return None

    user_canary = f"user-{CANARY}"
    question_canary = f"question-{CANARY}"
    answer_canary = f"answer-{CANARY}"
    comment_canary = f"comment-{CANARY}"

    with LogCapture() as capture:
        feedback_id = await save_feedback(
            db=FakeSession(),
            user_id=user_canary,
            question=question_canary,
            answer=answer_canary,
            rating=-1,
            comment=comment_canary,
            intent="knowledge_qa",
            channels="doc_rag",
        )

    assert feedback_id == 42424242
    assert "knowledge_feedback_saved" in capture.text
    assert "rating=-1" in capture.text
    assert "feedback_id" not in capture.text
    assert "42424242" not in capture.text
    assert user_canary not in capture.text
    assert question_canary not in capture.text
    assert answer_canary not in capture.text
    assert comment_canary not in capture.text


async def test_feedback_log_normalizes_unexpected_rating():
    class FakeResult:
        def fetchone(self):
            return (7,)

    class FakeSession:
        async def execute(self, _statement, _parameters):
            return FakeResult()

        async def commit(self):
            return None

    rating_canary = 42424242

    with LogCapture() as capture:
        feedback_id = await save_feedback(
            db=FakeSession(),
            user_id=CANARY,
            question=CANARY,
            answer=CANARY,
            rating=rating_canary,
            comment=CANARY,
        )

    assert feedback_id == 7
    assert "rating=invalid" in capture.text
    assert str(rating_canary) not in capture.text


async def test_store_and_worker_tools_do_not_print_sensitive_inputs(
    monkeypatch,
    capsys,
):
    class FakeStore:
        async def aput(self, **_kwargs):
            return None

        async def asearch(self, *_args, **_kwargs):
            return []

    async def fake_run_inquiry(**_kwargs):
        return "safe reply", SimpleNamespace(
            phase=InquiryPhase.END,
            handoff_payload=None,
        )

    monkeypatch.setattr(worker_tools, "build_inquiry_deps", lambda: object())
    monkeypatch.setattr(worker_tools, "run_inquiry", fake_run_inquiry)

    runtime = _runtime(store=FakeStore())
    await store_tools.save_memory.coroutine(content=CANARY, runtime=runtime)
    await store_tools.search_memory.coroutine(query=CANARY, runtime=runtime)
    await worker_tools.call_inquiry_agent.coroutine(
        message=CANARY,
        runtime=runtime,
    )

    captured = capsys.readouterr()
    assert CANARY not in captured.out
    assert CANARY not in captured.err


async def test_tool_executor_failure_log_omits_exception_message():
    async def fail(_arguments):
        raise RuntimeError(CANARY)

    spec = ToolSpec(
        name="safe_tool",
        description="test",
        handler=fail,
        max_retries=0,
    )

    with LogCapture() as capture:
        result = await ToolExecutor().execute(spec, {})

    assert result.ok is False
    assert "safe_tool" in capture.text
    assert "RuntimeError" in capture.text
    assert CANARY not in capture.text


async def test_logging_middleware_does_not_log_untrusted_path():
    with LogCapture() as capture:
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            await client.get(f"/{CANARY}?token={TOKEN_CANARY}")

    assert "http_request_started" in capture.text
    assert "http_request_finished" in capture.text
    assert CANARY not in capture.text
    assert TOKEN_CANARY not in capture.text


def test_trace_write_failure_log_omits_os_error_message(monkeypatch):
    def fail_open(*_args, **_kwargs):
        raise OSError(CANARY)

    monkeypatch.setattr("builtins.open", fail_open)
    tracer = AgentTracer(
        trace_id="safe-trace",
        persist=True,
        trace_dir="unused",
    )

    with LogCapture() as capture:
        tracer.record(node="tool_call", event_code="TRACE_TEST")

    assert "trace_persist_failed" in capture.text
    assert "OSError" in capture.text
    assert CANARY not in capture.text


def test_source_tree_contains_no_print_calls():
    offenders: list[str] = []
    for path in Path("src").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "print"
            ):
                offenders.append(f"{path}:{node.lineno}")

    assert offenders == [], "\n".join(offenders)


def test_logger_calls_do_not_reference_sensitive_values():
    sensitive_names = {
        "user_id",
        "session_id",
        "patient_id",
        "message",
        "question",
        "answer",
        "answer_preview",
        "content",
        "comment",
        "feedback_id",
        "token",
        "raw_sql",
        "validated",
        "cypher",
        "entities",
        "last_user_msg",
        "symptoms",
        "matched",
        "unmatched",
        "hypothetical_doc",
        "object_name",
        "file_name",
        "doc_name",
    }
    sensitive_attributes = {
        "user_id",
        "session_id",
        "patient_id",
        "message",
        "content",
        "primary_disease",
        "department",
        "confirmed_symptoms",
        "asked_symptoms",
        "pending_ask_symptoms",
        "medical_history",
        "allergies",
        "error_message",
        "feedback_id",
    }
    offenders: list[str] = []

    for path in Path("src").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if not _is_logger_call(node):
                continue
            names = {
                child.id
                for child in ast.walk(node)
                if isinstance(child, ast.Name)
            }
            attributes = {
                child.attr
                for child in ast.walk(node)
                if isinstance(child, ast.Attribute)
            }
            leaked = sorted(
                (names & sensitive_names) | (attributes & sensitive_attributes)
            )
            if leaked:
                offenders.append(
                    f"{path}:{node.lineno}:{','.join(leaked)}"
                )

    assert offenders == [], "\n".join(offenders)


def test_logger_calls_do_not_emit_raw_exception_objects():
    exception_names = {"e", "exc", "error", "result"}
    offenders: list[str] = []

    def is_safe_exception_type(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Attribute)
            and node.attr == "__name__"
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "type"
        )

    for path in Path("src").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for node in ast.walk(tree):
            if not _is_logger_call(node):
                continue
            if node.func.attr == "exception":
                offenders.append(f"{path}:{node.lineno}:logger.exception")
                continue
            for arg in node.args:
                if is_safe_exception_type(arg):
                    continue
                if isinstance(arg, ast.Name) and arg.id in exception_names:
                    offenders.append(f"{path}:{node.lineno}:{arg.id}")
                for formatted in (
                    item for item in ast.walk(arg)
                    if isinstance(item, ast.FormattedValue)
                ):
                    value = formatted.value
                    if isinstance(value, ast.Name) and value.id in exception_names:
                        offenders.append(
                            f"{path}:{node.lineno}:{value.id}"
                        )

    assert offenders == [], "\n".join(offenders)


def test_inquiry_candidate_logs_do_not_render_disease_names():
    source = Path("src/agents/inquiry/neo4j_queries.py").read_text(
        encoding="utf-8",
    )
    assert "Neo4j 候选疾病:" not in source
