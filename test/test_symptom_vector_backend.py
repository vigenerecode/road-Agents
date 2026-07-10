import pytest

from src.infra.vector_store import ChromaVectorStore


class FakeEmbedding:
    async def aembed_documents(self, texts):
        mapping = {
            "肚子疼": [1.0, 0.0, 0.0],
            "眼睛发光": [0.0, 0.0, 1.0],
        }
        return [mapping[text] for text in texts]


@pytest.mark.asyncio
async def test_semantic_match_symptoms_with_chroma_vector_store(tmp_path):
    from src.agents.inquiry.symptom_normalizer import semantic_match_symptoms

    store = ChromaVectorStore(str(tmp_path / "chroma"))
    store.upsert(
        "symptom_index",
        [
            {"id": "腹痛", "name": "腹痛", "text": "腹痛", "embedding": [1.0, 0.0, 0.0]},
            {"id": "头痛", "name": "头痛", "text": "头痛", "embedding": [0.0, 1.0, 0.0]},
        ],
    )

    mapped, unmatched = await semantic_match_symptoms(
        ["肚子疼", "眼睛发光"],
        FakeEmbedding(),
        store,
    )

    assert mapped == {"肚子疼": "腹痛"}
    assert unmatched == ["眼睛发光"]
