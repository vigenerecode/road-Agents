from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import chromadb
from chromadb.config import Settings as ChromaSettings

from src.core.config import get_settings


Metadata = dict[str, str | int | float | bool]


def _clean_metadata(row: dict[str, Any], exclude: set[str]) -> Metadata:
    metadata: Metadata = {}
    for key, value in row.items():
        if key in exclude or value is None:
            continue
        if isinstance(value, (str, int, float, bool)):
            metadata[key] = value
        else:
            metadata[key] = str(value)
    return metadata


class ChromaVectorStore:
    """Small project-owned wrapper around Chroma persistent collections."""

    def __init__(self, path: str):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(
            path=str(self.path),
            settings=ChromaSettings(anonymized_telemetry=False),
        )

    def _collection(self, name: str):
        return self.client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )

    def _collection_names(self) -> set[str]:
        names: set[str] = set()
        for collection in self.client.list_collections():
            name = collection if isinstance(collection, str) else collection.name
            names.add(str(name))
        return names

    def _existing_collection(self, name: str):
        if name not in self._collection_names():
            return None
        return self.client.get_collection(name=name)

    def health(self) -> bool:
        self.client.heartbeat()
        return True

    def collection_count(self, name: str) -> int | None:
        """返回 collection 记录数；缺失时返回 None，且绝不创建 collection。"""
        collection = self._existing_collection(name)
        return None if collection is None else int(collection.count())

    def status(self, required_collections: tuple[str, ...] = ()) -> dict[str, Any]:
        """返回 Chroma 存活、证据就绪和记录数量的只读状态。"""
        self.client.heartbeat()
        names = self._collection_names()
        counts = {
            name: int(self.client.get_collection(name=name).count())
            for name in names
        }
        required = {name: counts.get(name) for name in required_collections}
        ready = all(count is not None and count > 0 for count in required.values())
        return {
            "ok": True,
            "ready": ready,
            "collection_count": len(names),
            "record_count": sum(counts.values()),
            "required_collections": required,
        }

    def upsert(
        self,
        collection_name: str,
        rows: list[dict[str, Any]],
        *,
        text_field: str = "text",
        embedding_field: str = "embedding",
    ) -> None:
        if not rows:
            return
        collection = self._collection(collection_name)
        ids = [str(row["id"]) for row in rows]
        documents = [str(row.get(text_field, "")) for row in rows]
        embeddings = [row[embedding_field] for row in rows]
        metadatas = [
            _clean_metadata(row, exclude={text_field, embedding_field})
            for row in rows
        ]
        collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )

    def delete(
        self,
        collection_name: str,
        *,
        ids: list[str] | None = None,
        where: dict[str, Any] | None = None,
    ) -> None:
        collection = self._collection(collection_name)
        if ids:
            collection.delete(ids=ids)
        elif where:
            collection.delete(where=where)

    def search(
        self,
        collection_name: str,
        query_vector: list[float],
        *,
        limit: int = 10,
        output_fields: list[str] | None = None,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        collection = self._existing_collection(collection_name)
        if collection is None:
            return []
        if collection.count() == 0:
            return []

        result = collection.query(
            query_embeddings=[query_vector],
            n_results=limit,
            where=where,
            include=["metadatas", "documents", "distances"],
        )
        ids = result.get("ids", [[]])[0]
        metadatas = result.get("metadatas", [[]])[0]
        documents = result.get("documents", [[]])[0]
        distances = result.get("distances", [[]])[0]

        fields = set(output_fields or [])
        hits: list[dict[str, Any]] = []
        for item_id, metadata, document, distance in zip(
            ids, metadatas, documents, distances,
        ):
            row = dict(metadata or {})
            row["id"] = item_id
            if not fields or "text" in fields:
                row["text"] = document
            row["score"] = max(0.0, 1.0 - float(distance))
            if fields:
                row = {key: value for key, value in row.items() if key in fields or key in {"id", "score"}}
            hits.append(row)
        return hits


@lru_cache
def get_vector_store() -> ChromaVectorStore:
    settings = get_settings()
    if settings.VECTOR_BACKEND.lower() != "chroma":
        raise ValueError(f"Unsupported VECTOR_BACKEND: {settings.VECTOR_BACKEND}")
    return ChromaVectorStore(settings.VECTOR_STORE_PATH)


def check_vector_store_health() -> bool:
    return get_vector_store().health()


def get_vector_store_status(
    required_collections: tuple[str, ...] = ("knowledge_docs",),
) -> dict[str, Any]:
    return get_vector_store().status(required_collections)
