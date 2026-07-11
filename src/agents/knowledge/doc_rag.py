# src/agents/knowledge/doc_rag.py

from __future__ import annotations
from loguru import logger
from langchain_core.messages import SystemMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.embeddings import Embeddings

from src.agents.knowledge.prompts import DOC_QA_PROMPT
from src.agents.knowledge.evidence_adapters import (
    document_hits_to_packets,
    document_source_label,
)
from src.agents.knowledge.tool_specs import ToolPayload
from src.infra.vector_store import ChromaVectorStore

COLLECTION_NAME = "knowledge_docs"

# 只是搜索。
async def search_docs_raw(
    question: str,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
    top_k: int = 20,
    rerank_top_k: int = 5,
    doc_type: str | None = None,
    llm: BaseChatModel | None = None,
    use_hyde: bool = False,
) -> list[dict]:
    """
    文档向量检索，返回原始检索结果列表。
    支持 HyDE 增强检索和 Reranker 精排。
    """
    if use_hyde and llm is not None:
        from src.agents.knowledge.hyde import generate_hyde_embedding
        # 生成假设文档向量
        query_vec = await generate_hyde_embedding(question, llm, embedding_model)
    else:
        # 直接向量化查询
        query_vec = await embedding_model.aembed_query(question)

    where = {"doc_type": doc_type} if doc_type else None

    try:
        hits = vector_store.search(
            collection_name=COLLECTION_NAME,
            query_vector=query_vec,
            limit=top_k,
            output_fields=["doc_name", "doc_type", "page_number", "chunk_index", "text"],
            where=where,
        )
    except Exception as e:
        logger.warning(
            "document_search_failed | error_type={}",
            type(e).__name__,
        )
        raise

    if not hits:
        return []

    # 检索完后精排
    from src.agents.knowledge.reranker import rerank_docs
    reranked = await rerank_docs(question, hits, top_k=rerank_top_k)
    return reranked

# 增强生成回答
# 追加溯源数据；离线构建 Chroma collection 时必须随切片写入文档元数据
# 元数据至少包含 source/title/page/doc_type，供回答阶段展示来源
def format_doc_context(hits: list[dict]) -> str:
    """将检索结果格式化为 LLM 可读的上下文字符串。
       统一格式: 片段1 [文档名, 第X页]: 内容... 。
    """
    if not hits:
        return ""
    parts = []
    for i, hit in enumerate(hits, 1):
        source = f"[{document_source_label(hit)}]"
        parts.append(f"片段{i} {source}:\n{hit['text']}")
    return "\n\n---\n\n".join(parts)

# 搜索完成后会有 溯源数据 + 精排结果
async def search_docs_with_evidence(
    question: str,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
    llm: BaseChatModel,
    top_k: int = 20,
    rerank_top_k: int = 5,
    doc_type: str | None = None,
    role: str = "patient",
    use_hyde: bool = True,
) -> ToolPayload:
    """文档 RAG 检索，并显式返回实际命中的证据数量。"""
    hits = await search_docs_raw(
        question, embedding_model, vector_store,
        top_k=top_k, rerank_top_k=rerank_top_k, doc_type=doc_type,
        llm=llm, use_hyde=use_hyde,
    )
    if not hits:
        return ToolPayload(
            content="当前知识库中未找到与您问题相关的文档内容。",
            evidence=[],
            safety_code="DOC_NO_EVIDENCE",
        )

    evidence = document_hits_to_packets(
        hits,
        tool_name="doc_rag_search",
        role=role,
    )
    if not evidence:
        return ToolPayload(
            content="当前知识库中未找到与您问题相关的文档内容。",
            evidence=[],
            safety_code="DOC_NO_EVIDENCE",
        )

    context = format_doc_context(hits)

    prompt = DOC_QA_PROMPT.format(question=question, context=context, role=role)
    response = await llm.ainvoke([SystemMessage(content=prompt)])
    return ToolPayload(content=response.content, evidence=evidence)


async def search_docs(
    question: str,
    embedding_model: Embeddings,
    vector_store: ChromaVectorStore,
    llm: BaseChatModel,
    top_k: int = 20,
    rerank_top_k: int = 5,
    doc_type: str | None = None,
    role: str = "patient",
    use_hyde: bool = True,
) -> str:
    """兼容旧调用方：只返回文档 RAG 的用户可见字符串。"""
    payload = await search_docs_with_evidence(
        question=question,
        embedding_model=embedding_model,
        vector_store=vector_store,
        llm=llm,
        top_k=top_k,
        rerank_top_k=rerank_top_k,
        doc_type=doc_type,
        role=role,
        use_hyde=use_hyde,
    )
    return str(payload.content)
