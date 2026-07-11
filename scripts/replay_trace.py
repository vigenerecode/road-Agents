# scripts/replay_trace.py
"""Trace Replay：读取 data/traces/{trace_id}.jsonl，按 step 顺序还原 Agent 轨迹。

用法：
    python scripts/replay_trace.py <trace_id>
    python scripts/replay_trace.py --file data/traces/xxx.jsonl
    python scripts/replay_trace.py --list        # 列出所有 trace

输出形如：
    Trace: 20260709-kn-a1b2c3
    Step 1  tool_call        doc_rag_search        ok       820ms
    Step 2  evidence_critic  -                     skipped  -       建议换 graph_rag_search
    Step 3  tool_call        graph_rag_search      ok       640ms   (fallback_from=doc_rag_search)
    Step 4  final_answer     -                     ok       -
"""

from __future__ import annotations

import argparse
import json
import os
import sys

if __package__ in (None, ""):
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)

from src.infra.agent_trace import sanitize_trace_event, sanitize_trace_id

TRACE_DIR = os.path.join("data", "traces")
TRACE_REPLAY_ERROR = "TRACE_REPLAY_ERROR"


class TraceReplayError(Exception):
    """Stable, non-sensitive trace replay failure."""


def _resolve_path(trace_id_or_path: str, trace_dir: str = TRACE_DIR) -> str:
    """接受 trace_id 或直接的文件路径，返回 jsonl 绝对/相对路径。

    trace_dir 允许指定非默认目录（供测试或多环境读取）。
    """
    if trace_id_or_path.endswith(".jsonl") or os.path.sep in trace_id_or_path:
        return trace_id_or_path
    return os.path.join(trace_dir, f"{trace_id_or_path}.jsonl")


def load_trace(trace_id_or_path: str, trace_dir: str = TRACE_DIR) -> list[dict]:
    """读取一条 trace 的全部事件（按 step 升序）。接受 trace_id 或 jsonl 路径。

    trace_dir 允许指定非默认目录（供测试或多环境读取）。
    文件、权限或 JSON 错误统一抛 TraceReplayError，不携带原始路径或内容；
    命令行入口 replay() 会转成固定错误码并退出。
    """
    path = _resolve_path(trace_id_or_path, trace_dir)
    if not os.path.exists(path):
        raise TraceReplayError from None
    events: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        events.append(sanitize_trace_event(event))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise TraceReplayError from None
    events.sort(key=lambda e: e["step"])
    return events


def _list_traces() -> bool:
    try:
        if not os.path.isdir(TRACE_DIR):
            print(f"暂无 trace 目录: {TRACE_DIR}")
            return True
        files = sorted(f for f in os.listdir(TRACE_DIR) if f.endswith(".jsonl"))
    except OSError:
        print(TRACE_REPLAY_ERROR, file=sys.stderr)
        return False
    if not files:
        print("暂无 trace 记录。")
        return True
    print(f"共 {len(files)} 条 trace:")
    for f in files:
        trace_id = sanitize_trace_id(f[:-6]) or "redacted-trace"
        print(f"  {trace_id}")
    return True


def format_trace(events: list[dict]) -> str:
    """把 trace 事件列表渲染成可读的多行文本（供 CLI 打印 / 测试断言）。"""
    safe_events = [
        sanitize_trace_event(event)
        for event in events
        if isinstance(event, dict)
    ]
    if not safe_events:
        return "trace 为空。"

    lines: list[str] = []
    head = safe_events[0]
    lines.append(f"Trace: {head.get('trace_id')}")
    lines.append("-" * 78)

    for e in safe_events:
        step = e.get("step", "?")
        node = e.get("node", "-")
        tool = e.get("tool_name") or "-"
        status = e.get("status", "-")
        latency = e.get("latency_ms")
        latency_str = f"{latency}ms" if latency is not None else "-"

        extra_parts = []
        if e.get("fallback_from"):
            extra_parts.append(f"fallback_from={e['fallback_from']}")
        if e.get("retry_count"):
            extra_parts.append(f"retries={e['retry_count']}")
        if e.get("error_type"):
            extra_parts.append(f"error={e['error_type']}")
        if e.get("evidence_count") is not None:
            extra_parts.append(f"evidence={e['evidence_count']}")
        if e.get("event_code"):
            extra_parts.append(f"event={e['event_code']}")
        extra = ("  " + ", ".join(extra_parts)) if extra_parts else ""

        lines.append(
            f"Step {step:<3} {node:<16} {tool:<22} {status:<8} {latency_str:<8}{extra}"
        )
    # 汇总统计
    total = len(safe_events)
    failed = sum(
        1 for e in safe_events if e.get("status") in ("failed", "timeout")
    )
    fallbacks = sum(1 for e in safe_events if e.get("fallback_from"))
    total_latency = sum(e.get("latency_ms") or 0 for e in safe_events)
    lines.append("-" * 78)
    lines.append(
        f"共 {total} 步 | 失败 {failed} | 降级 {fallbacks} | "
        f"累计耗时 {total_latency}ms"
    )
    return "\n".join(lines)


def replay(trace_id_or_path: str) -> None:
    try:
        events = load_trace(trace_id_or_path)
    except TraceReplayError:
        print(TRACE_REPLAY_ERROR, file=sys.stderr)
        sys.exit(1)
    print(format_trace(events))


def main() -> None:
    parser = argparse.ArgumentParser(description="回放 Agent trace")
    parser.add_argument(
        "trace", nargs="?", help="trace_id 或 jsonl 文件路径"
    )
    parser.add_argument(
        "--file", help="直接指定 jsonl 文件路径（等价于位置参数传路径）"
    )
    parser.add_argument(
        "--list", action="store_true", help="列出所有已记录的 trace"
    )
    args = parser.parse_args()

    if args.list:
        if not _list_traces():
            sys.exit(1)
        return

    target = args.file or args.trace
    if not target:
        parser.error("请提供 trace_id / 文件路径，或使用 --list")
    replay(target)


if __name__ == "__main__":
    main()
