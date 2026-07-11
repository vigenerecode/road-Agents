from src.infra.vector_store import ChromaVectorStore


def test_chroma_vector_store_upsert_search_filter_and_delete(tmp_path):
    store = ChromaVectorStore(str(tmp_path / "chroma"))

    store.upsert(
        "docs",
        [
            {
                "id": "a",
                "text": "alpha medical guideline",
                "embedding": [1.0, 0.0, 0.0],
                "doc_type": "guideline",
                "doc_name": "A",
            },
            {
                "id": "b",
                "text": "beta drug instruction",
                "embedding": [0.0, 1.0, 0.0],
                "doc_type": "drug_instruction",
                "doc_name": "B",
            },
        ],
    )

    hits = store.search(
        "docs",
        [1.0, 0.0, 0.0],
        limit=2,
        output_fields=["doc_name", "doc_type", "text"],
        where={"doc_type": "guideline"},
    )

    assert hits[0]["id"] == "a"
    assert hits[0]["doc_name"] == "A"
    assert hits[0]["doc_type"] == "guideline"
    assert hits[0]["text"] == "alpha medical guideline"
    assert hits[0]["score"] > 0.99

    store.delete("docs", where={"doc_type": "guideline"})

    hits_after_delete = store.search(
        "docs",
        [1.0, 0.0, 0.0],
        limit=2,
        output_fields=["doc_name", "doc_type", "text"],
    )

    assert [hit["id"] for hit in hits_after_delete] == ["b"]
    assert store.health() is True


def test_chroma_status_distinguishes_missing_empty_and_populated(tmp_path):
    store = ChromaVectorStore(str(tmp_path / "chroma-status"))

    missing = store.status(("knowledge_docs",))
    assert missing["ok"] is True
    assert missing["ready"] is False
    assert missing["collection_count"] == 0
    assert missing["record_count"] == 0
    assert missing["required_collections"] == {"knowledge_docs": None}

    store._collection("knowledge_docs")
    empty = store.status(("knowledge_docs",))
    assert empty["ready"] is False
    assert empty["collection_count"] == 1
    assert empty["record_count"] == 0
    assert empty["required_collections"] == {"knowledge_docs": 0}

    store.upsert(
        "knowledge_docs",
        [{"id": "doc-1", "text": "evidence", "embedding": [1.0, 0.0]}],
    )
    populated = store.status(("knowledge_docs",))
    assert populated["ready"] is True
    assert populated["collection_count"] == 1
    assert populated["record_count"] == 1
    assert populated["required_collections"] == {"knowledge_docs": 1}


def test_search_missing_collection_does_not_create_it(tmp_path):
    store = ChromaVectorStore(str(tmp_path / "chroma-readonly"))

    assert store.collection_count("missing_docs") is None
    assert store.search("missing_docs", [1.0, 0.0]) == []
    assert store.collection_count("missing_docs") is None
