# Agentic 改造关键发现

> 2026-07-11 当前事实摘要。详细调查过程保存在项目根目录 `findings.md`。

## 项目定位

当前项目最稳的定位是：

> 面向医疗问诊的可控 Agentic Workflow + Tool-Augmented RAG 后端。

它不是完全自主 Agent。仓库已有最小患者 Web，但仍未形成统一生产部署和 Agent 诊断控制台，因此主体仍是 Agent 后端。

## 已形成的差异化

- 确定性 StateGraph 负责问诊安全路径和状态收敛。
- Supervisor 负责路由，Knowledge Worker 默认进入受控 ReAct Runner。
- Tool Registry 统一 schema、角色权限、超时、重试、fallback 和结构化错误。
- JSONL trace/replay 能复盘工具、参数、耗时、错误和降级。
- ChromaStore 支持高置信写回、跨会话召回、score 过滤和日期衰减。
- 规则 Evidence Critic 能阻止所有工具失败后继续编造答案。

## Critic 调研结论

当前项目存在两套未统一机制：

1. 规则 `evidence_critic.py` 只看工具计数和非空结果。
2. `hallucination_check.py` 使用同一 LLM，未测试，并在异常时 fail-open。

因此不能直接再加一个“反思模型”。正确方向是：

- 先建立稳定的 EvidencePacket。
- 确定性 Gate 处理硬规则。
- 独立 Critic 处理 claim-to-source、来源冲突和高风险建议。
- 先离线/shadow 校准。
- 最多一次评价和一次补检索。
- 高风险失败采用安全降级或人工复核。

## 本地依赖发现

- 默认向量后端已经是 Chroma，但 `requirements.txt` 仍安装 pymilvus。
- Milvus client/store 没有生产调用方，属于死代码。
- compose 仍包含 etcd、Milvus 和 Attu。
- `Consultation.milvus_doc_id` 仍把历史后端写进数据库模型。
- MinIO 是文件存储，不是 Chroma 依赖；它应作为可选 `files` profile。
- Neo4j 应作为可选 `graph` profile。
- 当前启动会探测 MinIO/Neo4j，服务未运行时可能拖慢约 30 秒。

## P5 判断

P5 Hybrid Retrieval 延期，不是取消。

当前缺少：

- 真实 Chroma knowledge collection。
- 稳定 source/chunk ID。
- relevance 标签。
- Dense-only 检索基线。

此时继续写 BM25/RRF 只能增加代码，不能形成可信结果。

## P6-P8 抓手

### P6

- Python 3.11。
- Chroma only。
- 删除 pymilvus、Milvus、etcd、Attu。
- 数据库字段改为 `vector_doc_id`。
- 本地依赖和 README 收敛。

### P7

- minimal 模式不要求 Docker。
- standard 模式使用 PostgreSQL + Redis。
- 可选服务显式启用，检查超时有界。
- setup/start/stop/smoke/verify PowerShell 脚本。
- API 错误不泄露 traceback。

### P8

- 不补前端。
- 用药物安全问题形成一条完整链路。
- 固定有依据、无证据、高风险、来源冲突四类案例。
- fixture-first，生成本地 summary、JSON 报告和 trace。

## 简历边界

当前可以写：

- 规则型 Evidence Critic MVP。
- Benchmark fixture 框架。
- Chroma 双层记忆闭环。
- ReAct 主路径和 trace/replay。

当前不能写：

- 独立 Critic 已上线。
- 真实 Recall/Faithfulness 提升。
- BM25/RRF 已完成。
- 临床验证。
- AI 全栈。
