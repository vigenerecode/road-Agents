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
