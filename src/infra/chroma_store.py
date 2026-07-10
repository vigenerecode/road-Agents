from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Iterable

from langchain_core.embeddings import Embeddings
from langgraph.store.base import (
    BaseStore, GetOp, Item, ListNamespacesOp, Op, PutOp, Result, SearchItem, SearchOp,
)

from src.infra.vector_store import ChromaVectorStore


COLLECTION_NAME = "agent_long_term_memory"


class ChromaStore(BaseStore):
    """LangGraph BaseStore backed by the local Chroma vector store."""

    def __init__(
        self,
        vector_store: ChromaVectorStore,
        embeddings: Embeddings,
    ):
        self._vector_store = vector_store
        self._embeddings = embeddings

    def _ns_to_str(self, namespace: tuple[str, ...]) -> str:
        return "/".join(namespace)

    def _make_id(self, namespace: tuple[str, ...], key: str) -> str:
        return f"{self._ns_to_str(namespace)}::{key}"

    async def _aembed_text(self, text: str) -> list[float]:
        return await self._embeddings.aembed_query(text)

    def _item_from_row(self, row: dict[str, Any], *, search: bool = False):
        value = json.loads(row.get("value_json") or row.get("text") or "{}")
        ns_str = str(row.get("namespace", ""))
        namespace = tuple(ns_str.split("/")) if ns_str else ()
        cls = SearchItem if search else Item
        kwargs = {
            "namespace": namespace,
            "key": str(row.get("key", "")),
            "value": value,
            "created_at": row.get("created_at"),
            "updated_at": row.get("created_at"),
        }
        if search:
            kwargs["score"] = row.get("score")
        return cls(**kwargs)

    def batch(self, ops: Iterable[Op]) -> list[Result]:
        return asyncio.run(self.abatch(list(ops)))

    async def abatch(self, ops: Iterable[Op]) -> list[Result]:
        results: list[Result] = []
        for op in ops:
            if isinstance(op, GetOp):
                results.append(await self._aget(op.namespace, op.key))
            elif isinstance(op, PutOp):
                await self._aput(op.namespace, op.key, op.value)
                results.append(None)
            elif isinstance(op, SearchOp):
                results.append(await self._asearch(op.namespace_prefix, op.query, op.limit))
            elif isinstance(op, ListNamespacesOp):
                results.append([])
            else:
                results.append(None)
        return results

    async def _aput(
        self,
        namespace: tuple[str, ...],
        key: str,
        value: dict[str, Any] | None,
    ) -> None:
        doc_id = self._make_id(namespace, key)
        if value is None:
            self._vector_store.delete(COLLECTION_NAME, ids=[doc_id])
            return

        value_json = json.dumps(value, ensure_ascii=False)
        embedding = await self._aembed_text(value_json)
        self._vector_store.upsert(
            COLLECTION_NAME,
            [{
                "id": doc_id,
                "namespace": self._ns_to_str(namespace),
                "key": key,
                "value_json": value_json,
                "text": value_json,
                "embedding": embedding,
                "created_at": time.time(),
            }],
        )

    async def _aget(
        self,
        namespace: tuple[str, ...],
        key: str,
    ) -> Item | None:
        doc_id = self._make_id(namespace, key)
        collection = self._vector_store._collection(COLLECTION_NAME)
        result = collection.get(
            ids=[doc_id],
            include=["metadatas", "documents"],
        )
        if not result.get("ids"):
            return None
        metadata = result["metadatas"][0] or {}
        metadata["id"] = result["ids"][0]
        metadata["text"] = result["documents"][0]
        return self._item_from_row(metadata)

    async def _asearch(
        self,
        namespace_prefix: tuple[str, ...],
        query: str | None,
        limit: int = 10,
    ) -> list[SearchItem]:
        ns_filter = self._ns_to_str(namespace_prefix)
        where = {"namespace": ns_filter} if ns_filter else None

        if not query:
            collection = self._vector_store._collection(COLLECTION_NAME)
            result = collection.get(
                where=where,
                limit=limit,
                include=["metadatas", "documents"],
            )
            rows = []
            for item_id, metadata, document in zip(
                result.get("ids", []),
                result.get("metadatas", []),
                result.get("documents", []),
            ):
                row = dict(metadata or {})
                row["id"] = item_id
                row["text"] = document
                row["score"] = None
                rows.append(row)
            return [self._item_from_row(row, search=True) for row in rows]

        query_vec = await self._aembed_text(query)
        rows = self._vector_store.search(
            COLLECTION_NAME,
            query_vec,
            limit=limit,
            output_fields=["namespace", "key", "value_json", "created_at", "text"],
            where=where,
        )
        return [self._item_from_row(row, search=True) for row in rows]
