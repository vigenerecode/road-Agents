import pytest

from src.infra.chroma_store import ChromaStore
from src.infra.vector_store import ChromaVectorStore


class FakeEmbeddings:
    async def aembed_query(self, text: str):
        if "青霉素" in text:
            return [1.0, 0.0, 0.0]
        return [0.0, 1.0, 0.0]


@pytest.mark.asyncio
async def test_chroma_store_put_get_search_and_delete(tmp_path):
    store = ChromaStore(
        ChromaVectorStore(str(tmp_path / "chroma")),
        FakeEmbeddings(),
    )
    namespace = ("users", "u1", "memories")

    await store.aput(namespace, "allergy", {"text": "患者对青霉素过敏"})

    item = await store.aget(namespace, "allergy")
    assert item is not None
    assert item.value == {"text": "患者对青霉素过敏"}

    hits = await store.asearch(namespace, query="青霉素", limit=3)
    assert len(hits) == 1
    assert hits[0].key == "allergy"
    assert hits[0].value == {"text": "患者对青霉素过敏"}

    await store.adelete(namespace, "allergy")
    assert await store.aget(namespace, "allergy") is None
