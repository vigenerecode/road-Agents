# 简历规划与代码审计报告（2026-07-05）

> **历史审计说明（2026-07-11）：** 本文是 2026-07-05 的旧基线，包含已失效的 Milvus、Memory 未闭环、无 Benchmark 等判断。当前事实与路线请读 `docs/resume-interview/09-current-audit-and-improvement-plan.md` 和 `docs/resume-interview/11-local-p6-p8-roadmap.md`，不要直接使用本文简历文案。

> 本文档由三部分调研汇总而成：① 全仓库代码审计（简历主张逐条比对）；② 2025-2026 大厂 AI Agent 岗面试风向调研；③ 简历三分类规划 + 15 行终稿。

---

## 一、项目现状总判断

| 主线 | 完成度 | 说明 |
|---|---|---|
| 智慧问诊 Agent | ~80% | 核心链路完整可跑：Supervisor 分派、Redis 确定性分流、9 节点 StateGraph、急症识别、三层症状标准化、置信度收敛、记录落库。缺：长期记忆加载（TODO）与结束后写入、人口学 +0.05 权重被注释、挂号为 LLM 模拟 |
| 多路 RAG | ~55-60% | 三通道骨架 + 融合 + 幻觉检测属实；缺混合检索、父子分块、权限过滤、评估体系；多处集成断裂 |
| 工程化底座 | ~45% | MilvusStore/RedisSaver/摘要中间件/SSE 存在但打折；限流、LLM 超时降级、多租户为零 |
| 报告/药物/运营 Agent | ~10% | 空壳 + get_llm(temperature=) 签名 bug，调用即崩 |
| 微调 / 评估 | 0% | LoRA/SFT/LlamaFactory/TruLens/OpenTelemetry 全仓库零痕迹 |

**整体约 60%（与此前 55-65% 的判断一致）。**

### 运行硬伤清单（面试演示前必修）

| # | 问题 | 位置 | 修复成本 |
|---|---|---|---|
| 1 | `get_llm()` 不接参数，report/drug/operation 三 Agent 调用即抛 TypeError | src/core/config.py:71；三个 worker 各自 :23-29 | 10 分钟 |
| 2 | NL2SQL `search_sql()` 引用未定义变量 `validated`，成功查询后必抛 NameError | src/agents/knowledge/nl2sql.py:97 | 5 分钟 |
| 3 | 经 Supervisor 调用知识 Agent 时 `db_session=None`，NL2SQL 通道实际不可达；role 恒为 patient | src/agents/workers/knowledge_agent.py:103-107 | 半天（依赖注入改造） |
| 4 | 处方审核 `asyncio.gather` 未加 `return_exceptions=True`，单路异常整体崩（与简历主张相反） | src/agents/knowledge/prescription_review.py:189 | 5 分钟 |
| 5 | DRUG_INTERACTION 关系未导入 Neo4j，配伍禁忌校验查不到数据 | scripts/init_neo4j.py:165 | 1 天（需数据源） |
| 6 | `ingest_drug_instructions` 无调用方、drug_details 表无数据，说明书 RAG 无数据源 | doc_ingestion.py:182；init_postgres.py | 半天 |
| 7 | 重复用药按药品 name 分组，只能查同名药，非"同类别"检测 | prescription_review.py:139-153 | 半天 |
| 8 | 测试失效：import 路径错、断言与写入数据不符（写"新冠/樱桃过敏"断言"糖尿病"）、缺 asyncio marker | test/test_supervisor_agent.py:5,42 | 半天 |
| 9 | patients/consultations/drug_details 三表无导入数据 | scripts/init_postgres.py | 半天 |

### 简历/话术数值与代码不符清单

| 话术/简历写法 | 代码实况 |
|---|---|
| 摘要中间件：消息>12 触发、保留 12 条 | 均为 6（supervisor_agent.py:101-105）；token 4000 一致 |
| 人口学匹配 +0.05（easy_get） | 整段被注释（confidence.py:43-45）；且 easy_get 在 diseases 表不在 patients 表 |
| 候选疾病 Top5 | 查询 LIMIT 10，Top5 仅展示层 |
| MilvusStore namespace (user_id,"memories")，四种操作 | 实为 ("users",user_id,"memories") 三元组；ListNamespaces 是空桩 |
| SSE 双模式流式 | 问诊侧整体块推送、仅 Supervisor 侧 token 流 |
| qwen3-reranker 本地/私有化 | DashScope 云 API，模型串 qwen3-rerank（reranker.py:37-39） |
| BM25+稠密混合检索、父子分块、权限 filter→ANN | 全部不存在；纯稠密 + 固定 512 分块，role 只调回答语气 |
| apply_role_filter 行级权限、ConversationContext 多轮追问、ECharts 推荐 | 均不存在 |
| TruLens 12 组实验、OpenTelemetry 采样监控 | 零实现（opentelemetry 仅在 requirements 里躺着） |
| 令牌桶限流、LLM 15s 超时降级 | 零实现（仅 SQL 执行 10s 超时） |
| LoRA/SFT/LlamaFactory/QwenVL 微调 | 全仓库零痕迹，无训练依赖、无脚本、无 notebook |

### 与话术一致、可放心讲的（有代码背书）

- Redis `inquiry_active:{user_id}:{session_id}` 确定性分流（chat.py:96 / worker_tools.py:76）
- 9 节点 / 3 动态入口 StateGraph（graph.py:500-522），InquiryState 字段齐全
- 三层症状标准化 + COSINE 0.85 阈值 + humanize 反向口语化（symptom_normalizer.py 全套）
- 置信度：基础分公式、+0.15/+0.10/-0.20、Top1≥0.70 或差值≥0.30、10 轮兜底（confidence.py）
- 急症前置识别（graph.py:87-130，LLM 判定 + 120 提示）
- MilvusStore 继承 BaseStore、abatch 分派 Get/Put/Search（milvus_store.py:50-133）
- AsyncRedisSaver checkpointer（Supervisor 侧）
- GraphRAG：NL2Cypher + Schema 注入 prompt + 报错回喂重试 ≤2 次（graph_rag.py:14,66-73）
- NL2SQL 三层防线：Prompt 省略 patients 表 + FORBIDDEN_PATTERNS + SELECT-only/LIMIT 100/10s 超时
- 融合检索 asyncio.gather + 来源标注 + 幻觉检测 0.7 阈值（fusion.py / hallucination_check.py）
- 处方审核：LLM 结构化解析安全默认值 + 过敏三级匹配（精确→名称包含→成分级 GraphRAG 交叉比对）
- MinerU 解析 + LlamaIndex 回退 + 段落感知 512 分块入 Milvus
- HyDE、Query 改写、DashScope rerank 三级降级回退
- medical.json 8808 条疾病 / 45MB，7 类节点 8 类关系图谱

---

## 二、2026 面试风向要点（详细来源见调研原文）

1. **Evaluation 是最大分水岭**："能建 RAG 但不会评估的被筛掉"。RAG 三元（忠实度/答案相关性/上下文召回）、golden dataset、LLM-as-Judge 偏见、Agent 轨迹评估是新常规题。
2. **框架无关的底层理解**：手写 ReAct 循环、tool_response 用什么角色、死循环怎么破（Max Iteration + Loop Detection）、Workflow vs Agent 本质区别。过度强调"熟练 Lang 系列框架"反而被创业公司面试官列为减分项。
3. **MCP / A2A / Skills 协议成必考**；Context Engineering（压缩、just-in-time 检索、sub-agent 隔离）是 2026 最热新学科。
4. **LoRA 考得极细**（阿里系年度 55 次最热）：rank/alpha 设定、参数量手算、QLoRA NF4、loss mask、DPO/PPO/GRPO 对比。**没真跑过必穿帮。**
5. **混合检索 + Rerank 被称为"2026 生产标配"**；陷阱题"加了 Rerank 效果反而变差是为什么"。
6. **量化指标是硬门槛但会被追问测法**："怎么测的、测试集多大、谁标注的"。没有评测集支撑的数字比没有数字更危险。
7. **⚠️ 医疗问诊多 Agent 培训班项目已烂大街（强证据）**：有培训班自述批量售卖同款模板 + 配套 70 道面试题；GitHub 上多个同构模板仓库；招聘端已有 AI 工具批量核查 GitHub commit 归属与简历真实度；"写了项目不给 GitHub 链接 = 直接判假"。
8. 面试官反造假追问链："用什么工具测的？改了哪几行？依赖挂了怎么办？"层层追到答不上为止。

**差异化策略（应对第 7 条）**：
- 把仓库整理开源作为背书（当前 commit 历史"111/hellochange"需规范化后再公开）。
- 所有数字换成自己实测、可复现的（哪怕小一点）。
- 准备 2-3 个"我踩过的真实坑"故事——真实 bug 修复叙事（如 gather 容错、NameError、配伍数据缺口）比模板话术更有说服力，且培训班同学讲不出来。

---

## 三、三分类规划

### A 类：已实现、有亮点，直接写

1. Redis 会话标记确定性分流（架构决策故事最完整，且是真的）
2. 9 节点 / 3 动态入口 LangGraph 问诊工作流 + 急症前置识别
3. 三层症状标准化管线（阈值 0.85 与话术一致）+ humanize 反向口语化
4. 置信度收敛引擎（写 3 个真实权重，不写被注释的 +0.05；写"候选 Top10、展示 Top5"）
5. 多路 RAG 融合 + 来源标注 + 幻觉检测（0.7 阈值）
6. GraphRAG NL2Cypher 报错回喂重试机制
7. NL2SQL 三层安全防线（真实存在，机制完整）
8. 处方审核四路校验 + 过敏三级匹配（成分级 GraphRAG 交叉比对是真差异点）
9. 自研 MilvusStore（BaseStore 协议）+ AsyncRedisSaver 双层记忆
10. MinerU 解析 + LlamaIndex 回退 + 分块入库；HyDE/改写/Rerank 带降级回退
11. SummarizationMiddleware 摘要压缩（数值按代码说：4000 token / 6 条）

### B 类：未实现但包装价值高 —— 原则是"先补最小真实现，再写"（按性价比排序）

| 优先级 | 补齐项 | 成本 | 面试价值 | 对应简历主张 |
|---|---|---|---|---|
| B1 | RAGAS/TruLens 评估体系 + golden dataset（50-100 条）+ 分块×检索策略对照实验 | 1-2 天 | ★★★★★（2026 筛选线；同时让"60%→95%"等数字变成可辩护的实测值） | 项目二第 4 条 |
| B2 | Milvus 混合检索（sparse BM25 + 稠密 + RRF/加权融合） | 1 天 | ★★★★★（"生产标配"考点） | 项目二 Doc RAG |
| B3 | 修复全部运行硬伤（上表 1-4、6-9 项），全链路可演示 | 1-2 天 | ★★★★（防现场演示/追问穿帮的底线） | 全部 |
| B4 | 长期记忆闭环：问诊结束写 Milvus + 下轮加载加权 | 1 天 | ★★★★（记忆/上下文工程是新考点；简历"记忆闭环"主张成真） | 项目一第 5 条 |
| B5 | NL2SQL 行级权限 apply_role_filter + ECharts 图表推荐 | 1 天 | ★★★ | 项目四第 2、5 条 |
| B6 | 令牌桶限流（Redis Lua）+ LLM 超时降级 | 半天 | ★★★（生产化意识素材） | 话术 10 条 |
| B7 | LoRA 微调：租 4090 用 LlamaFactory 真跑一次 Qwen 小模型 SFT（症状 NER 数据可从 medical.json 构造） | 2-5 天 + 租卡费用 | ★★★★（LoRA 是最热考点，但**不真跑就必须从简历删除**） | 项目一第 4 条 |
| B8 | 报告 Agent 接 QwenVL API 做图片报告解读（不写微调） | 1-2 天 | ★★ | 项目一简介 |

### C 类：绝对不能写（一问就穿 / 有背调风险）

1. **QwenVL 多模态微调、CT/B 超稳定支持**——报告 Agent 目前连 LLM 都调不起来，多模态微调的数据集、评测一问即穿。
2. **LoRA/SFT 微调细节（6 小时 4090、80% 效率提升、300ms 耗时）**——代码零痕迹。要么按 B7 真跑拿真数字，要么整条删除。LoRA 超参会被问到手算参数量的深度。
3. **"内测环境药师医生验证"、"5 万条线上真实问诊记录"、"采样线上 0.01% 请求动态监控"**——系统只有 4 个 API 端点、无监控栈，追问日志/监控/部署即穿帮。
4. **多租户 partition 已实现**——零代码。可作为"下一步设计"口头讲。
5. **"qwen3-reranker 私有化部署"**——实为 DashScope 云 API。措辞改"DashScope qwen3-rerank 精排 + 失败降级回退"，或真本地部署再写。
6. **未补齐前不能写**：混合检索、父子分块、RAG 权限过滤、TruLens 实验、限流/超时降级、行级权限、ECharts、记忆闭环（对应 B 类各项，补完即可写）。
7. **无评测集支撑的精确数字写成已验证结论**（65%→100%、70%→92%、760ms 等）——按 B1 补评测后换成实测值，或措辞降级为"设计目标/线下验证"。
8. **同一仓库拆成 4 段独立项目经历（时间线互相矛盾）**——在"GitHub 核查 + 背调"趋势下风险高。建议合并为 1 个主项目（天宫 AI，含 RAG 基座与处方审核模块）+ 至多 1 个真正独立的项目。

---

## 四、15 行简历终稿

> 前提：完成 B1-B4（约一周工作量）。标 ◆ 的行依赖补齐动作，未补齐前需删改。

```
天宫 AI · 医疗多智能体问诊系统（核心开发者，2026.03 – 至今）
基于 LangGraph 的医疗多智能体系统：Supervisor + 5 Worker（问诊/报告/药物/知识/运营）架构，
实现智能问诊分诊、多路 RAG 知识问答与处方审核；RAG 与记忆组件下沉为可复用 Agent 基座。
技术栈：LangGraph / FastAPI / Neo4j / Milvus / Redis Stack / PostgreSQL / DeepSeek / MinerU / RAGAS
1. 设计 API 路由层 Redis 会话标记确定性分流：多轮问诊期间直达问诊子图、绕过 Supervisor 重复
   意图识别，解决 ReAct 多轮决策"路由判飞"问题，保障问诊流程连续性与状态一致性
2. 以 StateGraph 构建 9 节点 / 3 动态入口问诊工作流：急症前置识别→三层症状标准化→图谱候选
   疾病→置信度追问→结论落库，条件边路由实现多轮对话确定性状态流转
3. 三层症状标准化管线（LLM 结构化提取→Neo4j 精确匹配→Milvus 向量兜底 COSINE≥0.85），解决
   口语-医学术语鸿沟，自建标注评测集上症状召回率 60%→95% ◆B1
4. 置信度收敛引擎：症状命中基础分叠加既往病史/长期记忆/症状否认多维加权，Top1≥70% 或
   Top1-Top2≥30% 双条件收敛 + 10 轮兜底，平均问诊轮次由 7-8 轮收敛至 4 轮内 ◆B1
5. 多路 RAG 基座：Doc RAG（MinerU 入库 + BM25/稠密混合检索 ◆B2 + HyDE + Rerank 降级回退）、
   Graph RAG（NL2Cypher + Schema 注入 + 报错回喂重试）、NL2SQL（三层安全防线）并行融合，
   检索结果全链路来源标注 + 幻觉检测（groundedness<0.7 追加警示）
6. 基于 RAGAS 构建 golden dataset 与三元指标对照实验（分块×检索策略），确定生产 RAG 配置 ◆B1
7. 双层记忆：Redis checkpointer 短期会话恢复 + 自研 MilvusStore（实现 LangGraph BaseStore
   协议）长期记忆语义检索，形成问诊结论写入→下次问诊检索加权的记忆闭环 ◆B4
```

处方审核已并入项目简介，面试展开时用"过敏三级匹配（成分级 GraphRAG 交叉比对）"做钩子。
若完成 B7（真跑 LoRA），可将第 6 行替换为微调条目并把评估合并进第 3 行。

---

## 五、执行顺序建议

1. **第 1 天**：修运行硬伤（B3 中的 5 分钟级 bug：get_llm 签名、validated、gather 容错）→ 全链路能跑。
2. **第 2-3 天**：B1 评估体系——从 medical.json 抽样构造 golden dataset，RAGAS 跑三元指标，把简历所有数字换成实测值。
3. **第 4 天**：B2 混合检索（Milvus sparse 字段 + RRFRanker，需重建 collection）。
4. **第 5 天**：B4 记忆闭环 + B5/B6 择一。
5. **之后**：整理 commit 历史、补 README、开源作为简历背书；有余力再做 B7 微调。
