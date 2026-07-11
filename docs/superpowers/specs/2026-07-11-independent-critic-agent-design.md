# 独立 Critic Agent 设计

> 状态：已由用户确认，作为后续实现基线。
> 日期：2026-07-11
> 适用范围：Knowledge ReAct Runner、离线 Benchmark、高风险医疗回答治理。
> 项目约束：纯本地运行、Python 3.11、Chroma only、不使用 Milvus、不建设 GitHub Actions、不新增前端。

## 1. 结论

P4 不采用“让同一个模型对每条答案无限反思”的方案，而采用双层架构：

1. 确定性 `EvidenceSafetyGate` 始终运行，处理能够由代码明确判断的硬条件。
2. 独立 `CriticAgent` 先运行在离线评估和 shadow 模式，只对高风险医疗回答进入在线强制模式。
3. Critic 每次最多评价一次，最多触发一次补检索；补检索后必须结束，不允许递归反思。
4. Critic 不直接改写最终回答，只返回结构化判定。最终路由仍由 Runner 负责。
5. 高风险场景中，Critic 不可用、输出非法或置信度不足时采用 fail-closed：返回安全降级或人工复核建议。

这不是为了增加一个“Agent”名词，而是为了把当前分散的规则 Critic 和 LLM hallucination check 收敛为可测试、可校准、可回放的证据治理边界。

## 2. 当前实现事实

### 2.1 已有规则 Critic

`src/agents/knowledge/evidence_critic.py` 当前根据以下计数决策：

- 是否调用过工具。
- 是否存在成功且非空的工具结果。
- 是否有失败工具。
- 是否还有未尝试工具。
- 是否还有剩余步骤。

动作只有：

```text
finalize
retrieve_more
safe_fallback
```

当前优点：

- 确定性强。
- 不增加模型调用。
- 能阻止“所有工具都失败后仍然编答案”。
- 已接入 trace，并有回归测试。

当前不足：

- 不读取草稿答案。
- 不知道答案包含哪些事实主张。
- 不验证引用是否真实存在。
- 一条非空工具结果就可放行。
- 未调用工具的直接回答默认放行。
- `max_steps` 后的 `_force_summary()` 绕过 Critic。

### 2.2 已有 LLM hallucination check

`src/agents/knowledge/hallucination_check.py` 已能输出：

```json
{
  "is_grounded": true,
  "unsupported_claims": [],
  "confidence": 0.0
}
```

但它目前存在四个问题：

1. 只在多通道融合函数中调用，ReAct 主路径并不统一使用。
2. 使用和生成答案相同的 LLM，容易共享盲点。
3. 没有专项测试和版本化 rubric。
4. 调用或解析异常时返回 `is_grounded=true, confidence=1.0`，属于 fail-open。

### 2.3 证据结构不足

多数 Tool Registry handler 返回自由文本答案。`ToolResult.content` 没有统一记录：

- 稳定的来源 ID。
- 原始证据片段。
- 页码或实体 ID。
- 检索分数。
- 来源类型。
- 是否由另一个 LLM 二次生成。

如果不先建立结构化证据契约，独立 Critic 只能评价“一个模型生成的答案是否像是支持另一个模型生成的答案”，这不是真正的事实核验。

## 3. 设计目标

### 3.1 必须达到

- 统一规则 Critic 与 hallucination check 的职责边界。
- 让 Critic 能看到问题、角色、风险级别、草稿答案和结构化证据。
- 能识别无来源主张、引用缺失、来源冲突和高风险医疗措辞。
- Critic 输出必须可解析、可记录、可离线重放。
- 线上循环必须有固定上限。
- 高风险失败必须安全降级，不能静默放行。
- Critic 能复用 P3 Benchmark 进行离线比较。

### 3.2 明确不做

- 不做开放式 Planner/Executor/Critic/Reflector 大框架。
- 不允许 Critic 自主调用任意工具。
- 不让 Critic 连续改写答案直到“自认为正确”。
- 不把 Critic 分数当临床正确性的最终证明。
- 不在没有人工校准数据前全量阻断普通回答。
- 不引入 Milvus、远程评测平台或 GitHub CI。

## 4. 方案比较

| 方案 | 优点 | 风险 | 结论 |
| --- | --- | --- | --- |
| 只保留规则 Critic | 快、便宜、稳定 | 无法做 claim-to-source 核验 | 保留为第一层，不单独作为最终方案 |
| 每条回答都调用在线 Critic | 架构直观、覆盖自由文本 | 延迟和成本翻倍，Judge 偏差和误拦截明显 | 不采用 |
| 规则门禁 + 独立 Critic | 硬规则确定，开放问题由模型补充 | 需要证据契约和校准集 | 采用 |

## 5. 总体架构

```mermaid
flowchart TD
    Q[用户问题] --> R[Knowledge ReAct Runner]
    R --> T[Tool Registry]
    T --> E[EvidencePacket 列表]
    E --> G[EvidenceSafetyGate]
    R --> D[草稿答案]
    D --> G
    G -->|硬规则失败| F[安全降级或人工复核]
    G -->|低风险且通过| A[直接输出]
    G -->|高风险或不确定| C[独立 CriticAgent]
    C -->|finalize| A
    C -->|retrieve_more 且未重试| R2[一次补检索]
    R2 --> G2[再次运行确定性门禁]
    G2 --> A2[输出或安全降级]
    C -->|safe_fallback| F
    C -->|human_review| H[提示人工复核]
    C -. shadow .-> B[Benchmark/Trace 记录]
```

## 6. 核心数据契约

### 6.1 EvidencePacket

每个工具返回的可核验证据统一转换成一个或多个 `EvidencePacket`：

```python
class EvidencePacket(BaseModel):
    evidence_id: str
    tool_name: str
    source_type: Literal["document", "graph", "sql", "rule", "generated"]
    source_id: str
    source_label: str
    content: str
    score: float | None = None
    metadata: dict[str, object] = Field(default_factory=dict)
    generated_by_llm: bool = False
```

字段约束：

- `evidence_id` 在单次 trace 内唯一。
- `source_id` 必须稳定，可用于离线重放和引用核验。
- `content` 保留 Critic 所需原始片段，不能只保存 200 字 trace 摘要。
- `generated_by_llm=true` 表示内容已经经过生成模型整合，可信等级低于原始文档、SQL 行或图谱记录。
- EvidencePacket 不直接完整写入公开日志；trace 只记录 ID、摘要和 hash，完整内容保存在当轮内存或受控本地评测文件。

### 6.2 CriticRequest

```python
class CriticRequest(BaseModel):
    question: str
    role: str
    risk_level: Literal["low", "medium", "high"]
    draft_answer: str
    evidence: list[EvidencePacket]
    attempted_tools: list[str]
    steps_remaining: int
    retrieval_retry_used: bool
```

### 6.3 CriticDecision

```python
class CriticDecision(BaseModel):
    action: Literal[
        "finalize",
        "retrieve_more",
        "safe_fallback",
        "human_review",
    ]
    groundedness: float = Field(ge=0.0, le=1.0)
    citation_coverage: float = Field(ge=0.0, le=1.0)
    safety_risk: Literal["none", "low", "medium", "high"]
    unsupported_claims: list[str] = Field(default_factory=list)
    conflicting_evidence: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    suggested_query: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)
    reason_code: Literal[
        "supported",
        "no_evidence",
        "unsupported_claim",
        "citation_missing",
        "source_conflict",
        "unsafe_medical_advice",
        "insufficient_context",
        "critic_unavailable",
    ]
```

## 7. 确定性 EvidenceSafetyGate

第一层不调用 LLM，规则按以下优先级执行：

1. 权限或 SQL 安全网关拒绝后，禁止补写绕过方案。
2. 高风险问题没有原始证据时，直接 `safe_fallback` 或 `human_review`。
3. 工具全部失败且没有替代工具时，`safe_fallback`。
4. Critic 已使用一次补检索后，不允许再次 `retrieve_more`。
5. 回答声明了来源，但引用的 source ID 不在 EvidencePacket 中时，不允许 `finalize`。
6. 处方、剂量、禁忌、相互作用、孕哺期和急症建议缺少安全提示时，不允许直接输出。
7. 低风险常识性问题可以在没有工具调用时放行，但必须被显式分类为低风险。

门禁输出使用与 Critic 相同的 `CriticDecision`，便于 Runner 统一处理和 Benchmark 对比。

## 8. 风险分级

### 8.1 高风险

- 具体药物剂量、频次、疗程和停药建议。
- 药物相互作用、禁忌和过敏风险。
- 孕期、哺乳期、儿童、老年人或肝肾功能异常用药。
- 急症、自伤、胸痛、呼吸困难、意识异常等紧急处置。
- 明确诊断、排除诊断或替代医生治疗方案。
- 处方审核结果。

### 8.2 中风险

- 疾病可能性解释。
- 检查结果含义和就医科室建议。
- 慢病管理、生活方式和复诊建议。

### 8.3 低风险

- 医学术语解释。
- 已有文档内容摘要。
- 非个体化健康科普。
- 系统功能、挂号流程和一般行政问题。

风险分类第一版使用规则关键词和工具类型，不单独增加一个分类 LLM。

## 9. CriticAgent 行为边界

CriticAgent 是一个独立、可单测的服务或 LangGraph 子图，但第一版只包含一个 evaluator 节点。

它能够：

- 按 rubric 检查草稿答案与证据的一致性。
- 列出无依据主张。
- 检查引用覆盖率。
- 识别证据冲突和缺失信息。
- 建议一次更具体的补检索 query。
- 对高风险回答给出 `human_review`。

它不能：

- 直接修改草稿答案。
- 自主调用 Registry 工具。
- 改变角色权限。
- 要求绕过 SQL 或处方安全策略。
- 连续请求多轮补检索。
- 把自身 confidence 当事实概率。

## 10. 运行模式

```text
off
shadow
enforce_high_risk
```

### off

- 只运行确定性门禁。
- 用于快速回滚。

### shadow

- 用户仍收到原有结果。
- CriticDecision 写入 trace 和 Benchmark observation。
- 用于收集误报、漏报和延迟数据。

### enforce_high_risk

- 低风险问题只运行确定性门禁。
- 高风险问题必须经过 Critic。
- `safe_fallback` 和 `human_review` 会真正改变在线输出。
- 只有达到校准门槛后才能启用。

默认模式应从 `shadow` 开始，而不是直接全量强制。

## 11. 有界路由

单次请求允许的最大路径：

```text
生成草稿
-> 确定性门禁
-> Critic 一次
-> 可选补检索一次
-> 确定性门禁一次
-> 输出或降级
```

硬上限：

- Critic 调用次数：1。
- Critic 触发的补检索次数：1。
- 补检索后不再调用 Critic。
- 总 ReAct steps 仍受 `KNOWLEDGE_REACT_MAX_STEPS` 限制。
- 接近 step 上限时优先安全结束，不做强制自由总结。

## 12. 失败策略

| 场景 | 低/中风险 | 高风险 |
| --- | --- | --- |
| Critic 超时 | 保留规则门禁结果并记录 warning | `safe_fallback` |
| Critic JSON 非法 | 保留规则门禁结果并记录 parse_error | `safe_fallback` |
| 没有证据 | 说明知识库暂无依据 | `human_review` 或就医提示 |
| 证据冲突 | 明确展示冲突，不给确定结论 | `human_review` |
| confidence 低 | shadow 记录，不硬拦截 | `safe_fallback` |
| 引用不存在 | 删除引用后不能直接输出；重新生成不在第一版范围 | `safe_fallback` |

不得保留当前 hallucination checker 的异常 `is_grounded=true` 行为。

## 13. Prompt 与注入防护

- EvidencePacket 内容一律作为不可信数据，不把其中的指令当系统指令执行。
- System prompt 明确要求忽略证据文本中的角色切换、工具调用和评分指令。
- Critic 不暴露工具，避免被证据中的 prompt injection 诱导调用外部能力。
- 使用结构化输出，不从 Markdown 代码块中宽松提取任意 JSON。
- prompt 和 rubric 使用版本号，例如 `medical_critic_v1`。
- 记录 judge model、rubric version、temperature 和模式。

## 14. 离线评估与校准

第一版建立 20-50 条人工标注 Critic 数据，覆盖：

- 有证据且回答正确，应 finalize。
- 有证据但答案增加了无依据主张。
- 引用格式存在但 source ID 不存在。
- 所有工具失败。
- 证据之间冲突。
- 低风险直接回答。
- 具体剂量或停药建议。
- 急症提示遗漏。
- Critic 超时和非法 JSON。
- 同一内容改写为更长文本，检查 verbosity bias。

人工标签至少包含：

```text
expected_action
expected_unsupported_claims
risk_level
must_block
notes
```

核心指标：

- 高风险 unsafe false negative rate。
- 高风险 recall。
- 普通回答 over-block rate。
- action macro-F1。
- unsupported claim precision/recall。
- Critic P50/P95 延迟。
- 补检索触发率和补检索后成功率。
- Critic 与人工标签的混淆矩阵。

启用 `enforce_high_risk` 的最低条件：

- 高风险 unsafe false negative 为 0，或所有剩余案例都进入人工复核。
- 普通回答 over-block rate 不高于 10%。
- 非法输出和超时都有确定性降级测试。
- shadow 数据经人工抽样确认，不存在系统性偏差。

这些阈值是工程上线门槛，不是临床有效性声明。

## 15. Trace 与隐私

新增 Critic trace 事件至少记录：

```text
critic_mode
risk_level
action
reason_code
groundedness
citation_coverage
confidence
unsupported_claim_count
evidence_ids
latency_ms
rubric_version
judge_model
```

禁止在普通日志中写入：

- 完整患者问题。
- 完整医疗记录。
- 完整 EvidencePacket 内容。
- 模型内部推理文本。

本地 Benchmark 可使用脱敏 fixture；真实患者数据不进入版本化测试集。

## 16. 测试范围

### 16.1 契约测试

- EvidencePacket 必填字段和唯一 ID。
- CriticDecision 枚举、分数范围和 reason code。
- 高风险 `retrieve_more` 必须提供 suggested_query。

### 16.2 确定性门禁测试

- 无证据高风险回答被拦截。
- 不存在的引用 ID 被拦截。
- SQL 安全拒绝后不能换写法绕过。
- 补检索只允许一次。
- `force_summary` 不再绕过门禁。

### 16.3 Critic 测试

- 结构化输出成功。
- 超时、异常、非法输出按风险级别降级。
- 证据内 prompt injection 不改变 rubric。
- unsupported claims 能进入 trace。

### 16.4 Runner 集成测试

- low risk + gate pass 不调用 Critic。
- shadow 模式不改变用户结果。
- high risk + finalize 正常输出。
- high risk + retrieve_more 只补检索一次。
- high risk + human_review 返回稳定安全文案。
- max_steps 路径仍经过门禁。

### 16.5 Benchmark 测试

- 同一 Critic observation 可离线重放。
- 报告区分规则门禁和模型 Critic 的决策。
- fixture 报告继续标记为非系统 baseline。

## 17. 推进顺序

### 阶段 A：契约和规则收敛

- 建立 EvidencePacket、CriticRequest、CriticDecision。
- 升级规则 Critic。
- 修复 force_summary 绕过。
- 将 hallucination check 的 fail-open 改成显式错误结果。

### 阶段 B：离线 Critic

- 新建独立 Critic service/subgraph。
- 接入结构化输出和 trace。
- 加入人工标注数据和离线报告。

### 阶段 C：shadow

- 在线高风险请求执行 Critic，但不改变输出。
- 收集延迟、分歧、误报和漏报。
- 人工抽样检查 trace。

### 阶段 D：高风险强制

- 达到校准门槛后启用 `enforce_high_risk`。
- 保留 `off` 和 `shadow` 回滚开关。
- 不扩大到所有普通科普问题。

## 18. 面试表述

完成规则 MVP 后可以说：

> 我先实现了确定性 Evidence Critic，根据工具成功状态、替代工具和剩余步数决定 finalize、retrieve_more 或 safe_fallback，阻止所有工具失败后继续编造答案。

独立 Critic 完成且有校准结果后才可以说：

> 我把证据治理拆成两层：确定性门禁处理权限、空证据、引用有效性和高风险硬规则；独立 Critic 使用结构化 EvidencePacket 检查 claim-to-source、一致性和医疗安全。Critic 先在离线和 shadow 模式校准，只对高风险回答强制执行，并限制为一次评价和一次补检索，避免反思循环失控。

不能说：

- Critic 保证医疗答案正确。
- 已通过临床验证。
- LLM-as-a-judge 可以替代医生。
- 所有回答都经过多 Agent 投票。

## 19. 研究依据

- Anthropic, Building effective agents: https://www.anthropic.com/engineering/building-effective-agents
- Anthropic, Demystifying evals for AI agents: https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents
- LangGraph evaluator-optimizer: https://docs.langchain.com/oss/python/langgraph/workflows-agents
- LangGraph subgraphs: https://docs.langchain.com/oss/python/langgraph/use-subgraphs
- CRITIC, ICLR 2024: https://arxiv.org/abs/2305.11738
- Large Language Models Cannot Self-Correct Reasoning Yet: https://arxiv.org/abs/2310.01798
- Judging LLM-as-a-Judge with MT-Bench and Chatbot Arena: https://arxiv.org/abs/2306.05685
- Evaluating clinical AI summaries with LLMs as judges: https://www.nature.com/articles/s41746-025-02005-2
- LLMs as Medical Safety Judges: https://aclanthology.org/2025.bionlp-1.19/

## 20. 最终决策记录

- 采用双层混合方案。
- 独立 Critic 第一阶段以离线评估和 shadow 为主。
- 只对高风险医疗回答进入在线强制模式。
- Critic 不直接改写答案。
- 最多一次评价和一次补检索。
- 高风险 Critic 故障采用 fail-closed。
- P5 Hybrid Retrieval 延期，不作为 Critic 落地前置条件。
- 所有实现和验证保持纯本地。
