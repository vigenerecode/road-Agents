import pytest

from src.infra.vector_store import ChromaVectorStore


class FakeEmbedding:
    async def aembed_query(self, text: str):
        return [1.0, 0.0, 0.0]


@pytest.mark.asyncio
async def test_search_docs_raw_uses_vector_store_results(tmp_path, monkeypatch):
    from src.agents.knowledge import doc_rag

    async def fake_rerank_docs(question, hits, top_k=5):
        return hits[:top_k]

    store = ChromaVectorStore(str(tmp_path / "chroma"))
    store.upsert(
        doc_rag.COLLECTION_NAME,
        [
            {
                "id": "doc-1",
                "doc_id": "doc",
                "doc_name": "指南A",
                "doc_type": "guideline",
                "category": "内科",
                "page_number": 1,
                "chunk_index": 0,
                "text": "高血压指南内容",
                "embedding": [1.0, 0.0, 0.0],
            },
            {
                "id": "doc-2",
                "doc_id": "doc",
                "doc_name": "说明书B",
                "doc_type": "drug_instruction",
                "category": "药剂科",
                "page_number": 2,
                "chunk_index": 0,
                "text": "药品说明书内容",
                "embedding": [0.0, 1.0, 0.0],
            },
        ],
    )
    monkeypatch.setattr("src.agents.knowledge.reranker.rerank_docs", fake_rerank_docs)

    hits = await doc_rag.search_docs_raw(
        "高血压",
        FakeEmbedding(),
        store,
        top_k=5,
        rerank_top_k=3,
        doc_type="guideline",
    )

    assert len(hits) == 1
    assert hits[0]["doc_name"] == "指南A"
    assert hits[0]["doc_type"] == "guideline"
    assert hits[0]["text"] == "高血压指南内容"
    assert hits[0]["score"] > 0.99
