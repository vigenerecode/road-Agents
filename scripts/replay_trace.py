# scripts/replay_trace.py
"""Trace Replay：读取 data/traces/{trace_id}.jsonl，按 step 顺序还原 Agent 轨迹。

用法：
    python scripts/replay_trace.py <trace_id>
    python scripts/replay_trace.py --file data/traces/xxx.jsonl
    python scripts/replay_trace.py --list        # 列出所有 trace

输出形如：
    Trace: 20260709-kn-a1b2c3  (session=u1:s1, user=u1)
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

TRACE_DIR = os.path.join("data", "traces")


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
    文件不存在时抛 FileNotFoundError（供测试/调用方处理）；
    命令行入口 replay() 会捕获并友好退出。
    """
    path = _resolve_path(trace_id_or_path, trace_dir)
    if not os.path.exists(path):
        raise FileNotFoundError(f"trace 文件不存在: {path}")
    events: list[dict] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    events.sort(key=lambda e: e.get("step", 0))
    return events


def _list_traces() -> None:
    if not os.path.isdir(TRACE_DIR):
        print(f"暂无 trace 目录: {TRACE_DIR}")
        return
    files = sorted(f for f in os.listdir(TRACE_DIR) if f.endswith(".jsonl"))
    if not files:
        print("暂无 trace 记录。")
        return
    print(f"共 {len(files)} 条 trace:")
    for f in files:
        print(f"  {f[:-6]}")


def format_trace(events: list[dict]) -> str:
    """把 trace 事件列表渲染成可读的多行文本（供 CLI 打印 / 测试断言）。"""
    if not events:
        return "trace 为空。"

    lines: list[str] = []
    head = events[0]
    lines.append(
        f"Trace: {head.get('trace_id')}  "
        f"(session={head.get('session_id')}, user={head.get('user_id')})"
    )
    lines.append("-" * 78)

    for e in events:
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
        if e.get("thought"):
            extra_parts.append(f"thought={e['thought']}")
        extra = ("  " + ", ".join(extra_parts)) if extra_parts else ""

        lines.append(
            f"Step {step:<3} {node:<16} {tool:<22} {status:<8} {latency_str:<8}{extra}"
        )
        obs = e.get("observation_summary")
        if obs:
            lines.append(f"         └─ {obs}")

    # 汇总统计
    total = len(events)
    failed = sum(1 for e in events if e.get("status") in ("failed", "timeout"))
    fallbacks = sum(1 for e in events if e.get("fallback_from"))
    total_latency = sum(e.get("latency_ms") or 0 for e in events)
    lines.append("-" * 78)
    lines.append(
        f"共 {total} 步 | 失败 {failed} | 降级 {fallbacks} | "
        f"累计耗时 {total_latency}ms"
    )
    return "\n".join(lines)


def replay(trace_id_or_path: str) -> None:
    try:
        events = load_trace(trace_id_or_path)
    except FileNotFoundError as e:
        print(str(e), file=sys.stderr)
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
        _list_traces()
        return

    target = args.file or args.trace
    if not target:
        parser.error("请提供 trace_id / 文件路径，或使用 --list")
    replay(target)


if __name__ == "__main__":
    main()
