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
from src.agents.knowledge.evidence_adapters import (
    document_hits_to_packets,
    graph_records_to_packets,
)
from src.agents.knowledge.hallucination_check import check_hallucination
from src.agents.knowledge.safety import INSUFFICIENT_EVIDENCE_MESSAGE
from src.agents.knowledge.tool_access import OPERATION_ROLES
from src.agents.knowledge.tool_specs import (
    HALLUCINATION_CHECK_FAILED,
    ROLE_ACCESS_DENIED,
    ToolPayload,
    canonicalize_judge_failure_code,
)
from src.infra.vector_store import ChromaVectorStore

import json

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
        tasks["nl2sql"] = search_sql_with_evidence(
            question, llm, db_session, role=role,
        )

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
    packets = []

    doc_hits = results.get("doc_rag")
    if doc_hits:
        ctx = format_doc_context(doc_hits)
        source_parts.append(f"### 文档检索结果\n{ctx}")
        packets.extend(document_hits_to_packets(
            doc_hits,
            tool_name="multi_channel_search",
            role=role,
        ))

    graph_records = results.get("graph_rag")
    if graph_records:
        graph_packets = graph_records_to_packets(
            graph_records,
            tool_name="multi_channel_search",
            role=role,
        )
        graph_str = json.dumps(
            [
                packet.model_dump(mode="json")["content"]
                for packet in graph_packets
            ],
            ensure_ascii=False,
            indent=2,
        )
        source_parts.append(f"### 知识图谱检索结果\n{graph_str}")
        packets.extend(graph_packets)

    sql_payload = results.get("nl2sql")
    if isinstance(sql_payload, ToolPayload) and sql_payload.evidence:
        sql_rows = [
            packet.model_dump(mode="json")["content"]
            for packet in sql_payload.evidence
        ]
        source_parts.append(
            "### 运营数据查询结果\n"
            + json.dumps(sql_rows, ensure_ascii=False, indent=2)
        )
        packets.extend(sql_payload.evidence)

    packets = list({
        packet.evidence_id: packet
        for packet in packets
        if not packet.generated_by_llm
    }.values())
    if not source_parts or not packets:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=[],
            safety_code="FUSION_NO_EVIDENCE",
        )

    sources = "\n\n".join(source_parts)
    prompt = FUSION_PROMPT.format(
        question=question, sources=sources, role=role,
    )
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    answer = response.content
    evidence = json.dumps(
        [packet.model_dump(mode="json")["content"] for packet in packets],
        ensure_ascii=False,
        default=str,
    )

    try:
        hal_result = await check_hallucination(question, evidence, answer, llm)
    except Exception:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=[],
            safety_code=HALLUCINATION_CHECK_FAILED,
        )
    if not hal_result["is_grounded"]:
        return ToolPayload(
            content=INSUFFICIENT_EVIDENCE_MESSAGE,
            evidence=[],
            safety_code=canonicalize_judge_failure_code(
                hal_result.get("error_code")
            ),
        )

    return ToolPayload(content=answer, evidence=packets)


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
