# src/agents/knowledge/tool_registry.py
"""Tool Registry：工具注册中心。

负责：
- 注册 ToolSpec（禁止重名）
- 提供工具查询（按名取 spec、列出全部）
- 统一调度执行：委托 ToolExecutor 执行，失败时按 fallback_tools 白名单降级
- 降级只允许调用 spec.fallback_tools 中声明的工具，且降级链只走一层，避免级联失控

这一层是 Knowledge Agent / ReAct Runner 面对的唯一入口：
Agent 只需要 registry.list_specs() 拿工具清单，registry.dispatch(name, args) 执行，
不直接依赖任何具体工具实现。后续接入 MCP 时，只需把 ToolSpec 映射成 MCP tools/list 与 tools/call。
"""

from __future__ import annotations

from dataclasses import replace

from loguru import logger

from src.agents.knowledge.tool_executor import ToolExecutor
from src.agents.knowledge.tool_specs import (
    ToolResult,
    ToolSpec,
    build_tool_attempt,
)


class ToolRegistry:
    """工具注册中心：注册、查询、带降级的统一调度。"""

    def __init__(self, executor: ToolExecutor | None = None):
        self._specs: dict[str, ToolSpec] = {}
        self._executor = executor or ToolExecutor()

    def register(self, spec: ToolSpec) -> None:
        """注册一个工具，重名直接报错（避免静默覆盖）。"""
        if spec.name in self._specs:
            raise ValueError(f"工具 {spec.name} 已注册，不允许重名覆盖")
        self._specs[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def has(self, name: str) -> bool:
        return name in self._specs

    def list_specs(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def list_names(self) -> list[str]:
        return list(self._specs.keys())

    async def dispatch(self, name: str, arguments: dict) -> ToolResult:
        """按工具名调度执行。

        流程：
        1. 未注册工具 → 直接拒绝（不允许 Agent 调用未知工具）
        2. 交给 executor 执行（承载超时/重试/异常隔离）
        3. 失败且声明了 fallback_tools → 按白名单降级执行一层
        """
        spec = self._specs.get(name)
        if spec is None:
            return ToolResult.failure(
                tool_name=name,
                error_type="UnknownTool",
                error_message=f"未注册的工具: {name}，不允许调用",
            )

        result = await self._executor.execute(spec, arguments)
        attempt_chain = [build_tool_attempt(spec, result)]
        if result.ok:
            return result.with_attempt_chain(attempt_chain)

        # 主工具失败，尝试白名单降级（只走一层，降级工具本身失败不再继续降级）
        for fb_name in spec.fallback_tools:
            fb_spec = self._specs.get(fb_name)
            if fb_spec is None:
                logger.warning(f"降级工具 {fb_name} 未注册，跳过")
                continue
            logger.info(f"工具 {name} 失败，降级到 {fb_name}")
            fb_result = await self._executor.execute(fb_spec, arguments)
            attempt_chain.append(build_tool_attempt(fb_spec, fb_result))
            if fb_result.ok:
                return replace(
                    fb_result,
                    fallback_from=name,
                ).with_attempt_chain(attempt_chain)

        # 主工具与所有降级都失败，返回主工具的失败结果
        return result.with_attempt_chain(attempt_chain)
