# test/test_agent_trace.py
"""P2 Trace/Replay 测试：事件记录、ToolResult 派生、JSONL 落盘与回读。"""

from __future__ import annotations

import json

import pytest

from src.agents.knowledge.tool_specs import ToolResult
from src.agents.knowledge.trace_types import AgentTraceEvent
from src.infra.agent_trace import AgentTracer, new_trace_id
from scripts.replay_trace import load_trace, format_trace


def test_new_trace_id_has_prefix():
    tid = new_trace_id("kn")
    assert "-kn-" in tid


def test_record_plain_event_increments_step():
    tracer = AgentTracer(persist=False)
    e1 = tracer.record(node="tool_call", thought="先查文档")
    e2 = tracer.record(node="final_answer")
    assert e1.step == 1
    assert e2.step == 2
    assert e1.status == "ok"
    assert len(tracer.events) == 2


def test_record_derives_status_from_success_result():
    tracer = AgentTracer(persist=False)
    result = ToolResult.success("doc_rag_search", content="回答内容", latency_ms=120)
    event = tracer.record(node="tool_call", tool_name="doc_rag_search", result=result)
    assert event.status == "ok"
    assert event.latency_ms == 120
    assert event.observation_summary == "回答内容"


def test_record_derives_status_from_failure_result():
    tracer = AgentTracer(persist=False)
    result = ToolResult.failure(
        "nl2sql_query", error_type="Timeout", error_message="超时", latency_ms=12000,
    )
    event = tracer.record(node="tool_call", tool_name="nl2sql_query", result=result)
    assert event.status == "timeout"
    assert event.error_type == "Timeout"


def test_record_maps_rejected_status():
    tracer = AgentTracer(persist=False)
    result = ToolResult.failure(
        "bad_tool", error_type="UnknownTool", error_message="未注册",
    )
    event = tracer.record(node="tool_call", result=result)
    assert event.status == "rejected"


def test_observation_summary_truncated():
    tracer = AgentTracer(persist=False)
    long_content = "药" * 500
    result = ToolResult.success("doc_rag_search", content=long_content)
    event = tracer.record(node="tool_call", result=result)
    assert event.observation_summary.endswith("…")
    assert len(event.observation_summary) <= 201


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
        trace_id="unit-test-trace", session_id="s1", user_id="u1",
        persist=True, trace_dir=trace_dir,
    )
    tracer.record(node="tool_call", tool_name="doc_rag_search",
                  result=ToolResult.success("doc_rag_search", content="ok", latency_ms=50))
    tracer.record(node="final_answer", thought="证据足够")

    # 回读 JSONL
    events = load_trace("unit-test-trace", trace_dir=trace_dir)
    assert len(events) == 2
    assert events[0]["tool_name"] == "doc_rag_search"
    assert events[0]["session_id"] == "s1"
    assert events[1]["node"] == "final_answer"

    # replay 格式化不报错且含关键信息
    text = format_trace(events)
    assert "unit-test-trace" in text
    assert "doc_rag_search" in text


def test_jsonl_lines_are_valid_json(tmp_path):
    trace_dir = str(tmp_path / "traces")
    tracer = AgentTracer(trace_id="json-trace", persist=True, trace_dir=trace_dir)
    tracer.record(node="tool_call", tool_name="graph_rag_search",
                  result=ToolResult.success("graph_rag_search", content="x"))
    path = tmp_path / "traces" / "json-trace.jsonl"
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])  # 每行必须是合法 JSON
    assert parsed["trace_id"] == "json-trace"
