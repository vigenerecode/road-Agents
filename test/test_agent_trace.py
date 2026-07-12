# test/test_agent_trace.py
"""P2 Trace/Replay 测试：事件记录、ToolResult 派生、JSONL 落盘与回读。"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from src.agents.knowledge.tool_specs import ToolResult
from src.agents.knowledge.trace_types import AgentTraceEvent
from src.infra.agent_trace import AgentTracer, new_trace_id
from scripts import replay_trace
from scripts.replay_trace import load_trace, format_trace


CANARY = "P05_TRACE_CANARY_7F3C91"
NUMERIC_CANARY = 110101199001011234
TEST_TRACE_ID = "20260711-120000-kn-a1b2c3"
SECOND_TEST_TRACE_ID = "20260711-120001-kn-d4e5f6"
UUID_CANARY = "123e4567-e89b-42d3-a456-426614174000"
TRACE_ALLOWED_FIELDS = {
    "schema_version",
    "trace_id",
    "step",
    "node",
    "tool_name",
    "status",
    "latency_ms",
    "error_type",
    "retry_count",
    "fallback_from",
    "evidence_count",
    "event_code",
    "ts",
}


def test_new_trace_id_has_prefix():
    tid = new_trace_id("kn")
    assert "-kn-" in tid


def test_new_trace_id_does_not_embed_untrusted_prefix():
    tid = new_trace_id(CANARY)

    assert CANARY not in tid
    assert "-kn-" in tid


def test_system_generated_trace_ids_are_preserved():
    trace_ids = (
        new_trace_id(),
        "api-0123456789ab",
    )

    for trace_id in trace_ids:
        assert AgentTracer(trace_id=trace_id, persist=False).trace_id == trace_id


def test_uuid_trace_id_is_regenerated():
    tracer = AgentTracer(trace_id=UUID_CANARY, persist=False)

    assert tracer.trace_id != UUID_CANARY
    assert UUID_CANARY not in tracer.trace_id
    assert "-kn-" in tracer.trace_id


def test_noncanonical_external_trace_id_is_regenerated():
    tracer = AgentTracer(trace_id=CANARY, persist=False)

    assert tracer.trace_id != CANARY
    assert CANARY not in tracer.trace_id
    assert "-kn-" in tracer.trace_id


def test_record_plain_event_increments_step():
    tracer = AgentTracer(persist=False)
    e1 = tracer.record(
        node="tool_call",
        thought=CANARY,
        arguments={"question": CANARY},
        observation_summary=CANARY,
        event_code="TOOL_EVIDENCE",
    )
    e2 = tracer.record(node="final_answer")
    assert e1.step == 1
    assert e2.step == 2
    assert e1.status == "ok"
    assert e1.event_code == "TOOL_EVIDENCE"
    assert set(e1.to_dict()) == TRACE_ALLOWED_FIELDS
    assert CANARY not in json.dumps(e1.to_dict(), ensure_ascii=False)
    assert len(tracer.events) == 2


def test_record_derives_status_from_success_result():
    tracer = AgentTracer(persist=False)
    result = ToolResult.success(
        "doc_rag_search",
        content=CANARY,
        latency_ms=120,
        evidence_count=3,
    )
    event = tracer.record(node="tool_call", tool_name="doc_rag_search", result=result)
    assert event.status == "ok"
    assert event.latency_ms == 120
    assert event.evidence_count == 3
    assert CANARY not in json.dumps(event.to_dict(), ensure_ascii=False)


def test_record_derives_status_from_failure_result():
    tracer = AgentTracer(persist=False)
    result = ToolResult.failure(
        "nl2sql_query", error_type="Timeout", error_message="超时", latency_ms=12000,
    )
    event = tracer.record(node="tool_call", tool_name="nl2sql_query", result=result)
    assert event.status == "timeout"
    assert event.error_type == "Timeout"


def test_untrusted_error_type_and_message_are_reduced_to_safe_metadata():
    tracer = AgentTracer(persist=False)
    result = ToolResult.failure(
        "doc_rag_search",
        error_type="RuntimeError",
        error_message=CANARY,
    )

    event = tracer.record(node="tool_call", tool_name="doc_rag_search", result=result)

    assert event.error_type == "ToolExecutionError"
    assert CANARY not in json.dumps(event.to_dict(), ensure_ascii=False)


def test_retained_trace_metadata_canaries_are_normalized():
    tracer = AgentTracer(persist=False)
    result = ToolResult(
        ok=False,
        tool_name=CANARY,
        error_type=CANARY,
        error_message=CANARY,
        fallback_from=CANARY,
    )

    event = tracer.record(
        node=CANARY,
        tool_name=CANARY,
        result=result,
        status=CANARY,
        event_code=CANARY,
    )

    assert event.node == "unknown"
    assert event.tool_name is None
    assert event.status == "failed"
    assert event.error_type == "ToolExecutionError"
    assert event.fallback_from is None
    assert event.event_code is None
    assert CANARY not in json.dumps(event.to_dict(), ensure_ascii=False)


def test_unknown_tool_name_is_not_persisted():
    tracer = AgentTracer(persist=False)

    event = tracer.record(node="tool_call", tool_name="future_dynamic_tool")

    assert event.tool_name is None


@pytest.mark.parametrize(
    "event_code",
    [
        "GATE_FINALIZE",
        "GATE_RETRIEVE_MORE",
        "GATE_SAFE_FALLBACK",
        "GATE_HUMAN_REVIEW",
    ],
)
def test_gate_event_codes_are_allowlisted_without_payload(event_code):
    tracer = AgentTracer(persist=False)
    event = tracer.record(
        node="evidence_critic",
        status="ok",
        event_code=event_code,
        arguments={"question": CANARY},
        observation_summary=CANARY,
    )
    assert event.event_code == event_code
    assert CANARY not in json.dumps(event.to_dict(), ensure_ascii=False)


@pytest.mark.parametrize(
    ("event_code", "status"),
    [
        ("CRITIC_SHADOW_REVIEWED", "ok"),
        ("CRITIC_SHADOW_UNAVAILABLE", "timeout"),
        ("CRITIC_ENFORCE_REVIEWED", "ok"),
        ("CRITIC_ENFORCE_UNAVAILABLE", "failed"),
    ],
)
def test_model_critic_trace_is_allowlisted_bounded_metadata_only(
    tmp_path, event_code, status,
):
    tracer = AgentTracer(persist=True, trace_dir=str(tmp_path))

    event = tracer.record(
        node="model_critic",
        status=status,
        event_code=event_code,
        latency_ms=321,
        thought=CANARY,
        arguments={
            "question": CANARY,
            "draft": CANARY,
            "suggested_query": CANARY,
        },
        observation_summary=CANARY,
    )

    assert event.node == "model_critic"
    assert event.event_code == event_code
    assert event.status == status
    assert event.latency_ms == 321
    serialized = json.dumps(event.to_dict(), ensure_ascii=False)
    persisted = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    assert CANARY not in serialized
    assert CANARY not in persisted


def test_model_critic_trace_rejects_unbounded_latency_and_arbitrary_code():
    tracer = AgentTracer(persist=False)

    event = tracer.record(
        node="model_critic",
        status=CANARY,
        event_code=CANARY,
        latency_ms=NUMERIC_CANARY,
        thought=CANARY,
        observation_summary=CANARY,
    )

    assert event.node == "model_critic"
    assert event.status == "failed"
    assert event.event_code is None
    assert event.latency_ms is None
    assert CANARY not in json.dumps(event.to_dict(), ensure_ascii=False)


def test_log_event_sanitizes_prebuilt_event_metadata():
    tracer = AgentTracer(persist=False)
    event = AgentTraceEvent(
        trace_id=CANARY,
        step=NUMERIC_CANARY,
        node=CANARY,
        tool_name=CANARY,
        latency_ms=NUMERIC_CANARY,
        status=CANARY,
        error_type=CANARY,
        retry_count=NUMERIC_CANARY,
        fallback_from=CANARY,
        evidence_count=NUMERIC_CANARY,
        event_code=CANARY,
        ts=NUMERIC_CANARY,
    )

    tracer.log_event(event)

    stored = tracer.events[0]
    serialized = json.dumps(stored.to_dict(), ensure_ascii=False)
    assert stored.trace_id == tracer.trace_id
    assert stored.node == "unknown"
    assert stored.tool_name is None
    assert stored.status == "failed"
    assert stored.error_type == "ToolExecutionError"
    assert CANARY not in serialized
    assert str(NUMERIC_CANARY) not in serialized


def test_record_maps_rejected_status():
    tracer = AgentTracer(persist=False)
    result = ToolResult.failure(
        "bad_tool", error_type="UnknownTool", error_message="未注册",
    )
    event = tracer.record(node="tool_call", result=result)
    assert event.status == "rejected"


def test_fallback_from_carried_into_event():
    tracer = AgentTracer(persist=False)
    result = ToolResult.success(
        "doc_rag_search", content="降级回答", fallback_from="graph_rag_search",
    )
    event = tracer.record(node="tool_call", result=result)
    assert event.fallback_from == "graph_rag_search"


def test_jsonl_persist_and_load(tmp_path):
    trace_dir = str(tmp_path / "traces")
    tracer = AgentTracer(
        trace_id=TEST_TRACE_ID, session_id=CANARY, user_id=CANARY,
        persist=True, trace_dir=trace_dir,
    )
    tracer.record(node="tool_call", tool_name="doc_rag_search",
                  result=ToolResult.success(
                      "doc_rag_search",
                      content=CANARY,
                      latency_ms=50,
                      evidence_count=1,
                  ))
    tracer.record(
        node="final_answer",
        thought=CANARY,
        arguments={"answer": CANARY},
        observation_summary=CANARY,
        event_code="FINAL_ANSWER",
    )

    # 回读 JSONL
    events = load_trace(TEST_TRACE_ID, trace_dir=trace_dir)
    assert len(events) == 2
    assert events[0]["tool_name"] == "doc_rag_search"
    assert events[1]["node"] == "final_answer"
    assert all(set(event) == TRACE_ALLOWED_FIELDS for event in events)
    serialized = json.dumps(events, ensure_ascii=False)
    assert CANARY not in serialized

    # replay 格式化不报错且含关键信息
    text = format_trace(events)
    assert TEST_TRACE_ID in text
    assert "doc_rag_search" in text
    assert CANARY not in text


def test_jsonl_lines_are_valid_json(tmp_path):
    trace_dir = str(tmp_path / "traces")
    tracer = AgentTracer(
        trace_id=SECOND_TEST_TRACE_ID,
        persist=True,
        trace_dir=trace_dir,
    )
    tracer.record(node="tool_call", tool_name="graph_rag_search",
                  result=ToolResult.success("graph_rag_search", content="x"))
    path = tmp_path / "traces" / f"{SECOND_TEST_TRACE_ID}.jsonl"
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])  # 每行必须是合法 JSON
    assert parsed["trace_id"] == SECOND_TEST_TRACE_ID
    assert set(parsed) == TRACE_ALLOWED_FIELDS


def test_legacy_v1_load_redacts_sensitive_fields_without_rewriting_file(
    tmp_path,
):
    trace_dir = tmp_path / "traces"
    trace_dir.mkdir()
    path = trace_dir / f"{TEST_TRACE_ID}.jsonl"
    path.write_text(
        json.dumps(
            {
                "trace_id": TEST_TRACE_ID,
                "step": 1,
                "node": "tool_call",
                "tool_name": "doc_rag_search",
                "status": "failed",
                "latency_ms": 12,
                "error_type": "Timeout",
                "retry_count": 1,
                "fallback_from": "graph_rag_search",
                "event_code": "TOOL_FAILED",
                "session_id": CANARY,
                "user_id": CANARY,
                "thought": CANARY,
                "arguments": {"patient": CANARY},
                "observation_summary": CANARY,
                "error_message": CANARY,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    before = path.read_bytes()

    events = load_trace(TEST_TRACE_ID, trace_dir=str(trace_dir))
    text = format_trace(events)

    assert path.read_bytes() == before
    assert len(events) == 1
    assert set(events[0]) == TRACE_ALLOWED_FIELDS
    assert events[0]["node"] == "tool_call"
    assert events[0]["tool_name"] == "doc_rag_search"
    assert events[0]["fallback_from"] == "graph_rag_search"
    assert events[0]["error_type"] == "Timeout"
    assert CANARY not in json.dumps(events, ensure_ascii=False)
    assert CANARY not in text


def test_legacy_replay_normalizes_untrusted_display_metadata():
    event = {
        "trace_id": CANARY,
        "step": NUMERIC_CANARY,
        "node": CANARY,
        "tool_name": CANARY,
        "status": CANARY,
        "latency_ms": NUMERIC_CANARY,
        "error_type": CANARY,
        "retry_count": NUMERIC_CANARY,
        "fallback_from": CANARY,
        "evidence_count": NUMERIC_CANARY,
        "event_code": CANARY,
        "ts": NUMERIC_CANARY,
    }

    text = format_trace([event])

    assert CANARY not in text
    assert str(NUMERIC_CANARY) not in text
    assert "unknown" in text
    assert "ToolExecutionError" in text


def test_trace_list_redacts_noncanonical_legacy_filename(
    tmp_path,
    monkeypatch,
    capsys,
):
    (tmp_path / f"{CANARY}.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / f"{UUID_CANARY}.jsonl").write_text("{}\n", encoding="utf-8")
    (tmp_path / f"{TEST_TRACE_ID}.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(replay_trace, "TRACE_DIR", str(tmp_path))

    replay_trace._list_traces()

    output = capsys.readouterr().out
    assert CANARY not in output
    assert UUID_CANARY not in output
    assert TEST_TRACE_ID in output
    assert "redacted-trace" in output


def test_trace_list_os_error_is_stable(monkeypatch, capsys):
    def fail_listdir(_path):
        raise PermissionError(CANARY)

    monkeypatch.setattr(replay_trace.os.path, "isdir", lambda _path: True)
    monkeypatch.setattr(replay_trace.os, "listdir", fail_listdir)

    try:
        succeeded = replay_trace._list_traces()
    except OSError:
        succeeded = None

    captured = capsys.readouterr()
    assert succeeded is False
    assert captured.err.strip() == "TRACE_REPLAY_ERROR"
    assert CANARY not in captured.err


def test_replay_trace_cli_help_runs_from_repo_root():
    repo_root = Path(__file__).resolve().parents[1]

    result = subprocess.run(
        [sys.executable, "scripts/replay_trace.py", "--help"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
    assert "--file" in result.stdout
    assert "--list" in result.stdout
    assert "Traceback" not in result.stderr


def test_replay_trace_cli_missing_file_returns_stable_error(tmp_path):
    repo_root = Path(__file__).resolve().parents[1]
    target = tmp_path / f"missing-{CANARY}.jsonl"

    result = subprocess.run(
        [sys.executable, "scripts/replay_trace.py", "--file", str(target)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert result.stderr.strip() == "TRACE_REPLAY_ERROR"
    assert str(target) not in result.stderr
    assert CANARY not in result.stderr
    assert "Traceback" not in result.stderr
    assert 'File "' not in result.stderr


def test_replay_trace_cli_malformed_json_returns_stable_error(tmp_path):
    repo_root = Path(__file__).resolve().parents[1]
    target = tmp_path / f"malformed-{CANARY}.jsonl"
    target.write_text(
        '{"trace_id": "' + CANARY,
        encoding="utf-8",
    )
    before = target.read_bytes()

    result = subprocess.run(
        [sys.executable, "scripts/replay_trace.py", "--file", str(target)],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert result.stderr.strip() == "TRACE_REPLAY_ERROR"
    assert str(target) not in result.stderr
    assert CANARY not in result.stderr
    assert "Traceback" not in result.stderr
    assert 'File "' not in result.stderr
    assert target.read_bytes() == before
