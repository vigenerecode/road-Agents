# src/agents/knowledge/fusion.py

from __future__ import annotations
import asyncio
from loguru import logger
from langchain_core.messages import SystemMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.embeddings import Embeddings
from neo4j import AsyncDriver
from sqlalchemy.ext.asyncio import AsyncSession

from src.agents.knowledge.prompts import FUSION_PROMPT
from src.agents.knowledge.doc_rag import search_docs_raw, format_doc_context
from src.agents.knowledge.graph_rag import search_graph_raw
from src.agents.knowledge.hallucination_check import check_hallucination
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tool_access import OPERATION_ROLES
from src.agents.knowledge.tool_specs import ToolPayload
from src.infra.vector_store import ChromaVectorStore

import json

ROLE_ACCESS_DENIED = "ROLE_ACCESS_DENIED"

# 默认开启两路并行查询：doc_rag + graph_rag
async def multi_channel_search_with_evidence(
    question: str,
    llm: BaseChatModel,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
    neo4j_driver: AsyncDriver,
    db_session: AsyncSession | None = None,
    channels: list[str] | None = None,
    role: str = "patient",
) -> ToolPayload:
    """
    多通道并行检索 → 结果融合 → 幻觉检测 → 返回最终回答。
    channels: 指定使用哪些通道 ["doc_rag", "graph_rag", "nl2sql"]，默认 doc_rag + graph_rag
    """
    if channels is None:
        channels = ["doc_rag", "graph_rag"]
    if "nl2sql" in channels and role not in OPERATION_ROLES:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=[],
            safety_code=ROLE_ACCESS_DENIED,
        )

    tasks = {}
    if "doc_rag" in channels:
        tasks["doc_rag"] = search_docs_raw(
            question, embedding_model, vector_store,
        )
    if "graph_rag" in channels:
        tasks["graph_rag"] = search_graph_raw(
            question, neo4j_driver, llm,
        )
    if "nl2sql" in channels and db_session:
        from src.agents.knowledge.nl2sql import search_sql_with_evidence
        tasks["nl2sql"] = search_sql_with_evidence(question, llm, db_session)

    results = {}
    gathered = await asyncio.gather(
        *tasks.values(), return_exceptions=True,
    )
    for key, result in zip(tasks.keys(), gathered):
        if isinstance(result, Exception):
            logger.warning(
                "knowledge_channel_failed | channel={} error_type={}",
                key,
                type(result).__name__,
            )
            results[key] = None
        else:
            results[key] = result

    source_parts = []
    evidence_parts = []

    doc_hits = results.get("doc_rag")
    if doc_hits:
        # 加入溯源信息
        ctx = format_doc_context(doc_hits)
        source_parts.append(f"### 文档检索结果\n{ctx}")
        evidence_parts.append(ctx[:1000])

    graph_records = results.get("graph_rag")
    if graph_records:
        graph_str = json.dumps(graph_records, ensure_ascii=False, indent=2)
        source_parts.append(f"### 知识图谱检索结果\n{graph_str}")
        evidence_parts.append(graph_str[:1000])

    sql_payload = results.get("nl2sql")
    if isinstance(sql_payload, ToolPayload) and sql_payload.evidence_count > 0:
        sql_answer = str(sql_payload.content)
        source_parts.append(f"### 运营数据查询结果\n{sql_answer}")
        evidence_parts.append(sql_answer[:1000])

    if not source_parts:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence_count=0,
        )

    sources = "\n\n".join(source_parts)
    # 增强回答
    prompt = FUSION_PROMPT.format(
        question=question, sources=sources, role=role,
    )
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    answer = response.content

    evidence = "\n".join(evidence_parts)

    # 幻觉检测
    hal_result = await check_hallucination(question, evidence, answer, llm)
    if not hal_result["is_grounded"]:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence_count=0,
        )

    evidence_count = 0
    if doc_hits:
        evidence_count += len(doc_hits)
    if graph_records:
        evidence_count += len(graph_records)
    if isinstance(sql_payload, ToolPayload) and sql_payload.evidence_count > 0:
        evidence_count += sql_payload.evidence_count

    return ToolPayload(content=answer, evidence_count=evidence_count)


async def multi_channel_search(
    question: str,
    llm: BaseChatModel,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
    neo4j_driver: AsyncDriver,
    db_session: AsyncSession | None = None,
    channels: list[str] | None = None,
    role: str = "patient",
) -> str:
    """兼容旧调用方：只返回多通道检索的用户可见字符串。"""
    payload = await multi_channel_search_with_evidence(
        question=question,
        llm=llm,
        embedding_model=embedding_model,
        vector_store=vector_store,
        neo4j_driver=neo4j_driver,
        db_session=db_session,
        channels=channels,
        role=role,
    )
    return str(payload.content)
