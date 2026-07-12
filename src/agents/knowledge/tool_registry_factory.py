# src/agents/knowledge/tool_registry_factory.py
"""把现有 5 个知识工具封装成 ToolSpec 并注册进 ToolRegistry。

复用 tools.py 中已有的检索逻辑（doc_rag / graph_rag / nl2sql / fusion / 处方审核），
不重复实现；只是在外面套一层 ToolSpec 契约（超时/权限/重试/降级）+ ToolResult 统一返回。

handler 统一签名为 async (arguments: dict) -> ToolPayload，参数从 dict 里取，
由 ToolExecutor 负责校验 required_args、超时、重试、异常隔离。
"""

from __future__ import annotations

from src.agents.knowledge.tools import KnowledgeDeps, _rewrite
from src.agents.knowledge.tool_access import OPERATION_ROLES, PRESCRIPTION_ROLES
from src.agents.knowledge.tool_registry import ToolRegistry
from src.agents.knowledge.tool_specs import ToolPayload, ToolSpec


def build_tool_registry(deps: KnowledgeDeps) -> ToolRegistry:
    """按 KnowledgeDeps 构建已注册全部知识工具的 ToolRegistry。"""
    registry = ToolRegistry(request_role=deps.role)

    def reg(spec: ToolSpec) -> None:
        """按当前用户角色过滤注册：allowed_roles 为 None 表示所有角色可见，
        否则仅当 deps.role 在白名单内才注册。这是工具级访问控制（行级权限之上的一层）。"""
        if spec.allowed_roles is None or deps.role in spec.allowed_roles:
            registry.register(spec)

    # ---- doc_rag_search：文档检索（只读，失败可降级到图谱） ----
    async def _doc_rag(args: dict) -> ToolPayload:
        from src.agents.knowledge.doc_rag import search_docs_with_evidence
        question = args["question"]
        rewritten = await _rewrite(question, deps)
        return await search_docs_with_evidence(
            question=rewritten, embedding_model=deps.embedding_model,
            vector_store=deps.vector_store, llm=deps.llm,
            doc_type=args.get("doc_type") or None, role=deps.role,
        )

    reg(ToolSpec(
        name="doc_rag_search",
        description="从知识文档库检索临床指南、药品说明书、SOP、医学文献并生成回答。",
        handler=_doc_rag,
        input_schema={
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "用户的问题"},
                "doc_type": {"type": "string", "description": "可选文档类型过滤"},
            },
            "required": ["question"],
        },
        permission="read",
        timeout_seconds=15.0,
        max_retries=1,
        fallback_tools=("graph_rag_search",),
    ))

    # ---- graph_rag_search：图谱多跳（只读，失败可降级到文档） ----
    async def _graph_rag(args: dict) -> ToolPayload:
        from src.agents.knowledge.graph_rag import search_graph_with_evidence
        question = args["question"]
        rewritten = await _rewrite(question, deps)
        return await search_graph_with_evidence(
            question=rewritten, neo4j_driver=deps.neo4j_driver,
            llm=deps.llm, role=deps.role,
        )

    reg(ToolSpec(
        name="graph_rag_search",
        description="从医学知识图谱检索疾病-症状-药物-科室-检查等实体关系，支持多跳推理。",
        handler=_graph_rag,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string", "description": "用户的问题"}},
            "required": ["question"],
        },
        permission="read",
        timeout_seconds=15.0,
        max_retries=1,
        fallback_tools=("doc_rag_search",),
    ))

    # ---- nl2sql_query：结构化数据查询（只读，无降级） ----
    async def _nl2sql(args: dict) -> ToolPayload:
        if deps.db_session is None:
            raise RuntimeError("数据库连接不可用，无法执行查询")
        from src.agents.knowledge.nl2sql import search_sql_with_evidence
        return await search_sql_with_evidence(
            question=args["question"], llm=deps.llm, db=deps.db_session,
            role=deps.role,
        )

    reg(ToolSpec(
        name="nl2sql_query",
        description="将自然语言转 SQL 查询运营数据（问诊量、库存、科室排名、收入统计等）。",
        handler=_nl2sql,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string", "description": "用户的问题"}},
            "required": ["question"],
        },
        permission="read",
        timeout_seconds=12.0,
        max_retries=0,  # SQL 内部已有 LLM 重生成重试，此处不叠加
        allowed_roles=OPERATION_ROLES,
    ))

    # ---- multi_channel_search：多通道融合（只读） ----
    async def _multi(args: dict) -> ToolPayload:
        from src.agents.knowledge.fusion import multi_channel_search_with_evidence
        question = args["question"]
        rewritten = await _rewrite(question, deps)
        return await multi_channel_search_with_evidence(
            question=rewritten, llm=deps.llm,
            embedding_model=deps.embedding_model,
            vector_store=deps.vector_store,
            neo4j_driver=deps.neo4j_driver,
            db_session=deps.db_session, role=deps.role,
        )

    reg(ToolSpec(
        name="multi_channel_search",
        description="多通道融合检索：同时查文档库和知识图谱，综合多源生成回答，适合复杂问题。",
        handler=_multi,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string", "description": "用户的问题"}},
            "required": ["question"],
        },
        permission="read",
        timeout_seconds=20.0,
        max_retries=0,
    ))

    # ---- prescription_review：处方审核（高风险，不自动重试、不降级） ----
    async def _prescription(args: dict) -> ToolPayload:
        from src.agents.knowledge.prescription_review import (
            review_prescription_with_evidence,
        )
        return await review_prescription_with_evidence(
            question=args["question"], llm=deps.llm,
            embedding_model=deps.embedding_model,
            vector_store=deps.vector_store,
            neo4j_driver=deps.neo4j_driver,
            role=deps.role,
        )

    reg(ToolSpec(
        name="prescription_review",
        description="处方审核：校验药品剂量、配伍禁忌、过敏冲突、重复用药，输出结构化审核报告。",
        handler=_prescription,
        input_schema={
            "type": "object",
            "properties": {"question": {"type": "string", "description": "处方信息描述"}},
            "required": ["question"],
        },
        permission="high_risk",
        timeout_seconds=25.0,
        max_retries=0,
        allowed_roles=PRESCRIPTION_ROLES,
    ))

    return registry
