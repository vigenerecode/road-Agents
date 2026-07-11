# Chroma 迁移与启动复盘 2026-07-09

> **历史迁移说明（2026-07-11）：** 本文记录从默认 Milvus 迁移到 Chroma、但仍保留可选 Milvus profile 的中间状态。当前决策已经进一步收敛为 Chroma only，P6 将彻底删除 pymilvus、Milvus、etcd 和 Attu。本文中的 `--profile milvus` 命令不再属于当前路线；最新执行文档见 `docs/resume-interview/11-local-p6-p8-roadmap.md`。

## 结论先说

这次不是做了一个“优化”。这是把项目从“本地启动被 Milvus 卡死”拉回到“能在当前机器跑起来”。

最终结果：

- Python 运行版本改为 3.11。
- `requirements.txt` 已能在 Python 3.11 下解析。
- 默认向量库从 Milvus 改为 Chroma 本地持久化。
- 默认 `docker compose up -d` 不再需要 Milvus / etcd / Attu。
- FastAPI 已启动在 `http://127.0.0.1:8080`。
- `/health` 返回 `ok`。
- `/health/deps` 返回 `postgres / redis / minio / vector_store / neo4j` 全部 `ok`。
- 测试结果：`7 passed, 3 skipped`。

## PUA 流程记录

### 自动选择

`[自动选择：阿里味·验证型 | 因为：原项目存在“代码没跑通但文档已经写得很满”的风险 | 改用：华为味 / 美团味]`

原因很简单：项目不是缺概念，是缺闭环。说“已完成”没有意义，跑通才有意义。

### 诊断

`[PUA-DIAGNOSIS] 问题是本地启动链路被 Milvus 和 Python 3.13 锁包同时卡住；证据是 docker 拉 Milvus 超时、Docker 默认启动依赖 Milvus、requirements 在 Python 3.11 下无法安装 audioop-lts；下一步动作是改默认开发链路：Python 3.11 + Chroma 本地向量库 + Milvus 可选 profile。`

## 原始问题

### 1. Milvus 太重

Milvus 不是不能用，是当前阶段不适合当默认本地依赖。

实际现象：

- `docker compose up -d` 首次启动会拉 Milvus 大镜像。
- Milvus 还依赖 etcd 和 MinIO。
- 拉取过程慢，失败后整个项目启动被卡住。
- 代码启动路径里还直接连接 Milvus，不是“某个功能不可用”，而是应用生命周期就会碰它。

这就是典型的本地开发阻塞。一个向量库不应该让整个 API 起不来。

### 2. Python 版本不一致

文档写的是 Python 3.13，但当前机器主要可用的是 Python 3.11。

直接安装 `requirements.txt` 时失败点是：

```text
audioop-lts==0.2.2
```

这个包是 Python 3.13+ 才需要的兼容包。Python 3.11 自带 `audioop`，所以它不应该无条件安装。

修法：

```text
audioop-lts==0.2.2; python_version >= "3.13"
```

这不是绕过问题，是正确表达依赖条件。

### 3. Milvus API 散落在业务代码里

原代码不是只有一个 Milvus 连接文件。

涉及位置：

- `src/agents/knowledge/doc_rag.py`
- `src/agents/knowledge/doc_ingestion.py`
- `src/agents/inquiry/symptom_normalizer.py`
- `src/infra/milvus_store.py`
- `src/agents/workers/knowledge_agent.py`
- `src/agents/inquiry/graph.py`
- `scripts/init_symptom_index.py`
- `src/main.py`

这说明不能只改连接串。必须先收口接口。

## 方案选择

### 方案 A：继续修 Milvus

不选。

原因：

- 本地启动成本高。
- 镜像拉取慢。
- 开发体验差。
- 当前项目还没有到必须用 Milvus 集群能力的阶段。

### 方案 B：Milvus Lite

可行，但这次没选。

原因：

- 项目里同时用了 `MilvusClient` 和 `connections / Collection / utility` 两套风格。
- Milvus Lite 更适合统一走 `MilvusClient(uri="./xxx.db")`。
- 要改的面不小，收益不如直接抽象向量库接口。

### 方案 C：Chroma 本地持久化

最终选择。

原因：

- 不需要 Docker。
- `PersistentClient(path="data/chroma")` 本地持久化。
- 支持 metadata filter。
- 足够覆盖当前文档 RAG、症状语义索引、长期记忆。
- 启动链路更轻。

## 实际改动

### 1. 新增计划文档

文件：

```text
docs/superpowers/plans/2026-07-09-chroma-vector-backend.md
```

作用：

- 明确迁移目标。
- 明确执行任务。
- 防止边改边漂。

### 2. 配置改动

文件：

```text
src/core/config.py
```

新增配置：

```python
VECTOR_BACKEND: str = "chroma"
VECTOR_STORE_PATH: str = "data/chroma"
VECTOR_EMBEDDING_DIM: int = 1024
```

意义：

- 默认走 Chroma。
- 本地向量数据落在 `data/chroma`。
- 后续如果要切回 Milvus，有配置入口，不需要业务层到处改。

### 3. 新增统一向量库接口

文件：

```text
src/infra/vector_store.py
```

核心对象：

```python
ChromaVectorStore
get_vector_store()
check_vector_store_health()
```

统一接口：

```python
upsert(collection_name, rows, text_field="text", embedding_field="embedding")
search(collection_name, query_vector, limit, output_fields, where=None)
delete(collection_name, ids=None, where=None)
health()
```

这一步是关键。业务代码不应该直接关心 Chroma 原生返回，也不应该直接关心 Milvus 原生返回。

### 4. 文档 RAG 迁移

文件：

```text
src/agents/knowledge/doc_rag.py
src/agents/knowledge/doc_ingestion.py
```

改动：

- `search_docs_raw()` 不再接 `MilvusClient`，改接 `ChromaVectorStore`。
- 文档检索从 `milvus_client.search()` 改为 `vector_store.search()`。
- 文档导入从 `milvus_client.insert/delete()` 改为 `vector_store.upsert/delete()`。

保留行为：

- 返回字段仍然是 `doc_name / doc_type / page_number / chunk_index / text / score`。
- 上层 RAG 生成逻辑不需要知道底层换库。

### 5. 症状索引迁移

文件：

```text
src/agents/inquiry/symptom_normalizer.py
scripts/init_symptom_index.py
```

改动：

- `semantic_match_symptoms()` 改为调用 `vector_store.search()`。
- `scripts/init_symptom_index.py` 改为写 Chroma collection：`symptom_index`。
- 阈值逻辑保持：`SIMILARITY_THRESHOLD = 0.85`。

注意：

Chroma 返回的是 cosine distance，所以统一接口里转成了：

```python
score = 1.0 - distance
```

业务层继续用“越高越相似”的 score，不要把 Chroma 的 distance 泄漏到业务代码。

### 6. 长期记忆迁移

文件：

```text
src/infra/chroma_store.py
src/agents/supervisor_agent.py
```

新增：

```python
ChromaStore(BaseStore)
```

它替代原来的 `MilvusStore(BaseStore)`，用于 LangGraph 长期记忆。

支持：

- `put`
- `get`
- `search`
- `delete`
- `list_namespaces` 简化返回

Supervisor 改为：

```python
store = ChromaStore(
    vector_store=get_vector_store(),
    embeddings=embedding_model,
)
```

这样创建 Supervisor Agent 时不再连接 Milvus。

### 7. Knowledge Agent / Inquiry Graph 迁移

文件：

```text
src/agents/workers/knowledge_agent.py
src/agents/inquiry/graph.py
src/agents/knowledge/tools.py
src/agents/knowledge/fusion.py
src/agents/knowledge/prescription_review.py
```

改动：

- 依赖容器字段从 `milvus_client` 改成 `vector_store`。
- Knowledge Agent 默认 `get_vector_store()`。
- Inquiry Graph 默认 `get_vector_store()`。
- 处方审核剂量说明书检索也走文档 RAG 的 Chroma 后端。

### 8. FastAPI 健康检查迁移

文件：

```text
src/main.py
```

改动：

- 生命周期启动时检查 `check_vector_store_health()`。
- 关闭时不再 `close_milvus_client()`。
- `/health/deps` 里把 `milvus` 改成 `vector_store`。

现在健康检查输出是：

```json
{
  "status": "ok",
  "dependencies": {
    "postgres": {"ok": true, "error": ""},
    "redis": {"ok": true, "error": ""},
    "minio": {"ok": true, "error": ""},
    "vector_store": {"ok": true, "error": ""},
    "neo4j": {"ok": true, "error": ""}
  }
}
```

### 9. Docker 默认依赖调整

文件：

```text
docker-compose.yml
```

改动：

把这些服务放进 profile：

```yaml
profiles: ["milvus"]
```

涉及服务：

- `etcd`
- `milvus`
- `attu`

结果：

```sh
docker compose up -d
```

默认只启动：

- PostgreSQL
- Redis Stack
- MinIO
- Neo4j

如果以后确实要跑 Milvus，再显式执行：

```sh
docker compose --profile milvus up -d
```

### 10. Python 3.11 兼容

文件：

```text
requirements.txt
README.md
AGENTS.md
```

改动：

```text
audioop-lts==0.2.2; python_version >= "3.13"
```

并把环境创建命令改成：

```sh
conda create -n tiangong python=3.11
```

验证：

```sh
python -m pip install --dry-run -r requirements.txt
```

结果：exit code 0。说明 Python 3.11 下依赖解析通过。

## 新增测试

新增文件：

```text
test/test_vector_store.py
test/test_doc_vector_backend.py
test/test_symptom_vector_backend.py
test/test_chroma_langgraph_store.py
test/test_p0_stability.py
```

覆盖内容：

- Chroma upsert / search / filter / delete / health。
- 文档 RAG 使用统一向量接口。
- 症状语义匹配使用 Chroma。
- ChromaStore 对接 LangGraph BaseStore。
- P0 稳定性问题：`get_llm(temperature=...)`、NL2SQL `validated`、处方审核并发异常隔离。

## 验证结果

### 单元测试

命令：

```sh
.\.venv\Scripts\python.exe -m pytest -q
```

结果：

```text
7 passed, 3 skipped
```

### 应用导入

命令：

```sh
.\.venv\Scripts\python.exe -c "import src.main; print('main import ok')"
```

结果：

```text
main import ok
```

### Docker 默认启动

命令：

```sh
docker compose up -d
```

结果：

```text
tiangong-postgres running
tiangong-redis running
tiangong-minio running
tiangong-neo4j running
```

Milvus / etcd / Attu 已经停掉，API 仍然健康。

### API 启动

启动方式：

```sh
.\.venv\Scripts\python.exe -m uvicorn src.main:app --port 8080
```

当前地址：

```text
http://127.0.0.1:8080
```

### 健康检查

命令：

```sh
Invoke-RestMethod http://127.0.0.1:8080/health
```

结果：

```json
{"status":"ok"}
```

命令：

```sh
Invoke-RestMethod http://127.0.0.1:8080/health/deps
```

结果：

```json
{
  "status": "ok",
  "dependencies": {
    "postgres": {"ok": true, "error": ""},
    "redis": {"ok": true, "error": ""},
    "minio": {"ok": true, "error": ""},
    "vector_store": {"ok": true, "error": ""},
    "neo4j": {"ok": true, "error": ""}
  }
}
```

## PUA 自检

### 1. 修复是否经过验证？

是。

证据：

- `pytest`: `7 passed, 3 skipped`
- `import src.main`: `main import ok`
- `/health`: `ok`
- `/health/deps`: 全部 ok

### 2. 改了代码是否跑过？

是。

不是只改文件，也不是口头说完成。API 已启动，curl/Invoke-RestMethod 已验证。

### 3. 同类问题是否检查？

检查了。

用 `rg` 搜过 Milvus 直接引用。启动路径里的 Milvus 依赖已经移除。剩余 Milvus 文件：

- `src/infra/milvus_client.py`
- `src/infra/milvus_store.py`

这些是保留的旧实现，不在默认启动链路上。

### 4. 上下游是否影响？

影响范围：

- 文档 RAG
- 文档导入
- 症状标准化
- 长期记忆
- FastAPI 健康检查
- Docker 默认服务

这些都做了对应测试或启动验证。

### 5. 是否有边界情况没覆盖？

有。

还没覆盖：

- 大规模文档导入后的 Chroma 性能。
- Chroma 多用户长期记忆 namespace 前缀搜索的复杂场景。
- 真实 DashScope embedding 维度不一致时的错误处理。
- 真实聊天接口调用外部 LLM 的端到端测试。

这些不是这次启动修复的阻塞项，但不能装作不存在。

## 遗留风险

### 1. Chroma 不是 Milvus 的生产等价替代

Chroma 适合本地开发和轻量部署。生产上如果数据规模大、并发高、需要分片和强运维能力，还是应该评估 Milvus、Qdrant、pgvector 或云向量库。

### 2. 当前 requirements 仍然偏重

`requirements.txt` 里依赖很多，而且版本很新。虽然 Python 3.11 dry-run 已通过，但长期应该拆：

```text
requirements.txt
requirements-dev.txt
requirements-optional.txt
```

否则以后还会出现“装一堆暂时用不到的包，把启动卡死”的问题。

### 3. Docker 里 MinIO 还保留

Chroma 不需要 MinIO。Milvus 也被默认移走了，所以 MinIO 是否仍然默认启动，需要下一轮确认业务是否还用文件上传。如果没有用，MinIO 也可以 profile 化。

### 4. 真实 Agent 调用还需要 API Key

健康检查通过不代表聊天一定能生成回答。`DeepSeek / DashScope` 相关 key 仍然需要 `.env` 配好。

## 下次不要再踩的坑

1. 重型基础设施不要放默认本地启动链路，除非它是核心必需。
2. 业务代码不要直接调用第三方数据库原生 API，要先有项目内接口。
3. 文档写 Python 版本要和实际可运行环境一致。
4. 修完必须跑测试和接口，不跑验证就是自嗨。
5. 如果某个依赖只在特定 Python 版本需要，必须写 environment marker。

## 当前可用命令

安装依赖：

```sh
conda create -n tiangong python=3.11
conda activate tiangong
pip install -r requirements.txt
```

启动默认依赖：

```sh
docker compose up -d
```

启动 API：

```sh
uvicorn src.main:app --port 8080 --reload
```

运行测试：

```sh
pytest -q
```

检查 API：

```sh
curl http://127.0.0.1:8080/health
curl http://127.0.0.1:8080/health/deps
```

如果以后要启用 Milvus：

```sh
docker compose --profile milvus up -d
```

## 最终评价

这次交付的价值不是“换了一个向量库”。真正的价值是把启动链路从重基础设施里解耦出来。

现在项目默认能用轻量 Chroma 跑起来；Milvus 作为可选后端保留。这个状态比之前健康：本地开发不卡死，测试能跑，健康检查有证据，后续再做 RAG 评估和 Tool Registry 才有意义。
