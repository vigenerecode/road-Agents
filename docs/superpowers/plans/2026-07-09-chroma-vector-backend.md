# Chroma Vector Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the project runnable locally without Milvus by using ChromaDB as the default persistent vector backend.

**Architecture:** Add a small project-owned vector store interface and a Chroma implementation, then migrate the document RAG, symptom index, and LangGraph long-term memory paths to that interface. Keep Milvus code available as a future backend, but remove Milvus from the default startup path.

**Tech Stack:** Python, ChromaDB `PersistentClient`, LangGraph `BaseStore`, FastAPI, pytest.

## Global Constraints

- Default local backend is `VECTOR_BACKEND=chroma`.
- Chroma data persists under `data/chroma`.
- Do not require Docker Milvus, etcd, or Attu for local API startup.
- Preserve API routes and response schemas.
- Keep changes focused on vector backend replacement and startup verification.

---

### Task 1: Configuration And Vector Interface

**Files:**
- Modify: `src/core/config.py`
- Create: `src/infra/vector_store.py`
- Test: `test/test_vector_store.py`

**Interfaces:**
- Produces: `get_vector_store() -> ChromaVectorStore`
- Produces: `check_vector_store_health() -> bool`
- Produces: `ChromaVectorStore.search(collection_name, query_vector, limit, output_fields, where=None) -> list[dict]`
- Produces: `ChromaVectorStore.upsert(collection_name, rows, text_field, embedding_field) -> None`
- Produces: `ChromaVectorStore.delete(collection_name, where) -> None`

- [ ] Add settings keys `VECTOR_BACKEND`, `VECTOR_STORE_PATH`, and `VECTOR_EMBEDDING_DIM`.
- [ ] Implement Chroma persistent client wrapper.
- [ ] Add tests for upsert, filtered search, delete, and health.
- [ ] Run `python -m pytest test/test_vector_store.py -q`.

### Task 2: Document RAG And Ingestion

**Files:**
- Modify: `src/agents/knowledge/doc_rag.py`
- Modify: `src/agents/knowledge/doc_ingestion.py`
- Test: `test/test_doc_vector_backend.py`

**Interfaces:**
- Consumes: `ChromaVectorStore.search`, `upsert`, `delete`
- Preserves: `search_docs_raw(...) -> list[dict]`
- Preserves: `ingest_file(...) -> int`
- Preserves: `ingest_drug_instructions(...) -> int`

- [ ] Replace `MilvusClient.search` with vector store search.
- [ ] Replace document insert/delete with vector store upsert/delete.
- [ ] Keep returned hit fields: `doc_name`, `doc_type`, `page_number`, `chunk_index`, `text`, `score`.
- [ ] Run `python -m pytest test/test_doc_vector_backend.py test/test_p0_stability.py -q`.

### Task 3: Symptom Index

**Files:**
- Modify: `src/agents/inquiry/symptom_normalizer.py`
- Modify: `scripts/init_symptom_index.py`
- Test: `test/test_symptom_vector_backend.py`

**Interfaces:**
- Consumes: `ChromaVectorStore.search`
- Preserves: `semantic_match_symptoms(...) -> tuple[dict[str, str], list[str]]`

- [ ] Replace `MilvusClient.search(collection_name="symptom_index")` with vector store search.
- [ ] Update init script to write `id`, `name`, `text`, and `embedding` into Chroma.
- [ ] Run `python -m pytest test/test_symptom_vector_backend.py -q`.

### Task 4: Long-Term Memory Store

**Files:**
- Create: `src/infra/chroma_store.py`
- Modify: `src/agents/supervisor_agent.py`
- Test: `test/test_chroma_langgraph_store.py`

**Interfaces:**
- Produces: `ChromaStore(BaseStore)`
- Preserves BaseStore operations for `GetOp`, `PutOp`, `SearchOp`, and `ListNamespacesOp`.

- [ ] Implement `ChromaStore` using the same namespace/key/value semantics as current `MilvusStore`.
- [ ] Switch Supervisor to ChromaStore when `VECTOR_BACKEND=chroma`.
- [ ] Run `python -m pytest test/test_chroma_langgraph_store.py -q`.

### Task 5: Startup And Health

**Files:**
- Modify: `src/main.py`
- Modify: `src/agents/workers/knowledge_agent.py`
- Modify: `src/agents/inquiry/graph.py`
- Modify: `docker-compose.yml`
- Test: existing test suite

**Interfaces:**
- Preserves: `/health`
- Updates: `/health/deps` reports `vector_store` instead of hard failing on Milvus.

- [ ] Replace default Milvus dependency construction with `get_vector_store()`.
- [ ] Move Milvus, etcd, and Attu services behind an optional compose profile.
- [ ] Run `python -m pytest -q`.
- [ ] Run `python -c "import src.main; print('main import ok')"`.
- [ ] Start `uvicorn src.main:app --port 8080`.
- [ ] Verify `GET /health` and `GET /health/deps`.
