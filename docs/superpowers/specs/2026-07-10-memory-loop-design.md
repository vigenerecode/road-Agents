# 双层记忆写回→召回加权闭环 设计文档

- 日期：2026-07-10
- 状态：已批准（待转 writing-plans）
- 简历对应条目：条 4「双层记忆：短期恢复 + 长期语义检索 + 问诊结论写入→下次召回加权闭环」

## 1. 背景与问题

简历条 4 主张一个完整闭环，但代码审计（子代理 + 主会话逐文件核对）确认闭环的**两个半环都缺**，只有中间的加权逻辑是现成的死代码：

| 环节 | 现状 | 证据 |
|------|------|------|
| 写回：问诊结论存入长期记忆 | ❌ 缺失 | `node_save_record`（`graph.py:388`）只写 PostgreSQL，从不写向量库 |
| 召回：下次会话加载历史记忆 | ❌ 缺失 | `node_load_context`（`graph.py:69`）只有 `## TODO 从Milvus加载长期记忆` |
| 加权：命中长期记忆 +0.10 | ⚠️ 死代码 | `apply_context_weights`（`confidence.py:37-41`）逻辑存在，但 `long_term_memories` 永远为空，分支永不命中 |

命名坑：简历/注释写「MilvusStore / Milvus 长期记忆」，代码实际用的是 `ChromaStore`（`src/infra/chroma_store.py`），`milvus_store.py` 是未接线的备用实现。

## 2. 核心设计洞察

**不新建存储层，复用现有 `ChromaStore` 与统一命名空间。**

- `ChromaStore`（LangGraph `BaseStore` 适配器）已存在，supervisor 的 `save_memory`/`search_memory` 已在用它，命名空间为 `("users", user_id, "memories")`。
- 问诊图的 `InquiryDeps` 已持有构造 `ChromaStore` 所需的 `vector_store` + `embedding_model` 两样东西。
- 因此：让「supervisor 手动存的记忆」与「问诊自动写回的结论」进**同一个池子、同一个命名空间**，召回时一并捞出。这才是真正的「双层记忆统一」，而非再开一个孤岛。

### 命名空间对齐（闭环命门）

- supervisor `save_memory`：`namespace = ("users", user_id, "memories")`，`user_id = thread_id.split(":")[0]`（原始字符串）。
- 问诊 `run_inquiry(user_id=...)`：同一个 `UserContext.user_id` 原始字符串，赋给 `patient_context.patient_id`。
- **约束：问诊写回/召回必须用同一个字符串做 namespace。** `PatientContext.patient_id` 类型标注为 `int | None`，但全程按 str 传递（见 `graph.py:73` 注释「保持 str」）——namespace 构造必须用 `str(patient_id)`，禁止转 int，否则两层记忆命名空间对不上，闭环断裂。

## 3. 架构：3 处改动 + 1 个测试文件

### 改动 1 — `InquiryDeps` 注入 `store`

- `graph.py:34` `InquiryDeps.__init__` 增加 `store` 字段。
- `build_inquiry_deps`（`graph.py:600`）用现成的 `vector_store` + `embedding_model` 构造 `ChromaStore` 注入。零新依赖。

### 改动 2 — 召回：`node_load_context`（`graph.py:69` 的 TODO）

- 删除 `## TODO 从Milvus加载长期记忆`。
- 用本轮首条用户主诉作为 query，调用 `deps.store.asearch(("users", str(patient_id), "memories"), query=..., limit=5)`。
- 命中的 `item.value["content"]` 收集为 `list[str]`，填入 `merged_ctx.long_term_memories`。
- 该字段一被填充，`apply_context_weights` 的 `+0.10` 分支立即生效（因写回内容含疾病名，见改动 3）。

### 改动 3 — 写回：`node_save_record`（`graph.py:388`，紧跟 PostgreSQL 写入之后）

**有条件写回**——仅当以下全部成立：
- `handoff_payload` 存在；
- `primary_confidence >= 0.70`（对齐 `check_convergence` 的 Top1 收敛线，记忆池最纯净）；
- 非 `force_conclude`（非达轮次上限被迫结束）。

写入内容（结构化，content 必须含疾病名以命中下次加权）：

```python
content = f"既往问诊结论：{primary_disease}（置信度{conf:.2f}），主诉症状：{ '、'.join(confirmed_symptoms[:5]) }"
value = {
    "content": content,
    "disease": primary_disease,
    "confidence": conf,
    "source": "inquiry",
    "timestamp": time.time(),
}
key = f"inquiry_{session_id}"   # 幂等：同会话重写覆盖，不堆积
await deps.store.aput(("users", str(patient_id), "memories"), key, value)
```

低置信 / `force_conclude` / 无结果的结论**一律不写**，避免污染记忆池、把下次加权带偏。

## 4. 数据流闭环

```
第1次问诊 → 结论「急性胃炎 0.82」 → node_save_record 写回 Chroma
                                              ↓
第2次问诊 → node_load_context 语义召回 → long_term_memories=["…急性胃炎…"]
                                              ↓
        node_query_neo4j → apply_context_weights「急性胃炎」+0.10 → 候选排序上浮
```

## 5. 错误处理与边界

- **召回/写回失败不得阻断问诊主流程**：`store.asearch` / `store.aput` 用 try/except 包裹，失败仅 `logger.warning`，`long_term_memories` 退化为空——即当前行为，无回归风险。
- `patient_id` 为空（匿名用户）时跳过读写。
- `long_term_memories` 使用兼容旧字符串输入的结构化模型，保留 content、timestamp、source 和 memory_type。

### 5.1 2026-07-10 补充：记忆日期衰减

原设计的固定 `+0.10` 会让多年前的急性问诊结论永久影响当前诊断。修订为：

- `episodic`：自动问诊结论，按日期做指数衰减。
- `semantic`：用户明确保存的过敏史、长期病史和偏好，默认不衰减。
- 衰减公式：`bonus = 0.10 * 2 ** (-age_days / half_life_days)`。
- 默认 `half_life_days=180`，通过配置调整；未来时间戳按 0 天处理。
- 缺时间戳的旧数据保持完整 bonus，避免迁移时行为突变。
- 同一候选疾病命中多条记忆时取最大 bonus，不累加，避免历史记录越多加权越高。

为保留时间戳和类型，`PatientContext.long_term_memories` 从裸字符串升级为兼容旧字符串输入的 `LongTermMemory` 结构；旧字符串自动视为 `semantic`。

## 6. 测试（TDD，写在 `test/`）

新建 `test/test_memory_loop.py`，复用 `test_chroma_langgraph_store.py` 的模式（`FakeEmbeddings` + `tmp_path` Chroma），覆盖：

1. `node_save_record`：高置信度结论 → 写入 store（断言可 `asearch` 到含疾病名的 content）。
2. `node_save_record`：低置信度 / `force_conclude` → **不写**。
3. `node_load_context`：从 store 召回 → 填充 `long_term_memories`。
4. 端到端验收点：写回的疾病名，下一轮经 `apply_context_weights` 确实 `+0.10`。
5. 日期衰减：刚写入 `+0.10`、180 天 `+0.05`、360 天 `+0.025`；semantic 记忆不衰减。

## 7. 命名坑修正（仅注释/docstring）

将以下位置的「Milvus 长期记忆」文案改为「Chroma 长期记忆」，**不动 `milvus_store.py` 本体**：
- `state.py:41`
- `graph.py:50`、`graph.py:558`
- `confidence.py:18`

简历文案「MilvusStore」→「ChromaStore」由用户自行修改（本设计不涉及简历文件）。

## 8. 验收标准

- [ ] 4 项测试全绿。
- [ ] 高置信问诊结束后，Chroma 中存在 `key=inquiry_{session_id}`、content 含疾病名的记录。
- [ ] 携带该记忆的下一次问诊，`apply_context_weights` 对该疾病加 +0.10。
- [ ] store 异常时问诊主流程不中断（降级为空记忆）。
- [ ] 匿名用户（无 patient_id）跳过读写、不报错。
- [ ] episodic 记忆按 180 天半衰，semantic 记忆保持完整权重。
