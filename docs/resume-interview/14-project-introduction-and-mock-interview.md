# 项目介绍话术与模拟面试

## 15 秒版本

```text
天宫 AI 是一个医疗 Agentic Workflow 后端：问诊主链路用 LangGraph 保证确定性，Knowledge Worker 用受 Tool Registry 约束的 ReAct Runner 动态选择知识工具，再用跨会话记忆、fail-closed 证据 Gate 和脱敏 trace 做后端治理。
```

## 30 秒版本

```text
这个项目不是完全自由的多 Agent，而是 Workflow 和 Agent 的混合架构。多轮问诊通过 Redis 活跃标记直达 StateGraph，避免 Supervisor 每轮重新分类；知识侧把 DocRAG、GraphRAG、NL2SQL、多通道检索和处方审核注册成受角色、超时和降级控制的工具，再由自研 ReAct Runner 动态选择。短期状态放 Redis，长期记忆放 Chroma；空证据、工具失败和 Judge 异常都安全降级。
```

## 1 分钟版本

```text
我做的天宫 AI 是一个医疗 Agentic Workflow 与 Tool-Augmented RAG 后端。第一个核心问题是多轮路由稳定性：问诊开始后通过 Redis 活跃标记让后续回复直达问诊子图，LangGraph 用 9 个业务节点加 dispatcher 和 3 个动态入口完成急症识别、症状标准化、置信度追问和结论持久化。

第二个问题是知识工具治理：我把 5 类知识能力注册为带 JSON Schema、角色权限、超时、重试和 fallback 的 ToolSpec，并把自研 ReAct Runner 接到 Knowledge Worker 主路径。Runner 有 max_steps、重复调用检测、未注册工具拒绝和空证据 Gate。

第三个问题是状态与安全：Redis 负责短期恢复，ChromaStore 负责高置信结论写回、跨会话召回和日期衰减；trace v2 只记录工具步骤和错误元数据，不保存患者原文或模型 Thought。当前项目能支撑 Agent 后端面试，但我不会声称已经完成临床验证、完整 MCP 或真实 RAGAS baseline。
```

## 3 分钟版本

### 1. 背景

```text
医疗问诊的核心矛盾是：自然语言输入高度不确定，但急症识别、问诊顺序、证据边界和隐私要求必须确定。如果把所有步骤交给一个自由 Agent，容易出现路由漂移、重复追问和无证据回答；如果完全写死 Workflow，又缺少动态知识检索能力。
```

### 2. 架构选择

```text
因此我采用 Agentic Workflow：问诊主流程用 LangGraph StateGraph，知识侧用 ReAct Tool Runner。Supervisor 只处理新任务分派，问诊进行中通过 Redis 标记直接进入子图；Knowledge Worker 再从受控工具集合中动态选择 DocRAG、GraphRAG、NL2SQL 等能力。
```

### 3. 关键实现

```text
Tool Registry 不只是函数表，每个工具都有输入输出 schema、角色可见性、权限、超时、有限重试和 fallback。工具返回统一 ToolResult，并显式给出 evidence_count，所以“执行成功但没检索到证据”不会被当成有效回答。ReAct Runner 通过 max_steps、重复调用检测和 final_answer 前的规则 Evidence Critic 控制循环。
```

### 4. 状态与记忆

```text
短期状态由 Redis Checkpointer 保存；高置信且非强制结束的问诊结论写入 ChromaStore，在下一会话按用户 namespace 召回。episodic 记忆按 180 天半衰，semantic 事实不衰减，避免旧问诊永久影响当前判断。
```

### 5. 安全与限制

```text
后端安全上，NL2SQL 做 SELECT-only、LIMIT、超时和 PII 拦截；空证据、工具全失败、max-step 和 hallucination checker 异常都 fail-closed。trace v2 只记录工具、节点、耗时、状态、错误类型和降级元数据，不保存 Thought、参数或患者内容。当前 Benchmark 是离线 fixture 框架，不是生产质量 baseline；完整 EvidencePacket 和独立 Critic 仍是后续工作。
```

## AI 全栈岗位介绍补充

```text
仓库当前还有一个 React/Vite 的最小患者问诊 Web，已能调用健康检查和 SSE 聊天接口，并通过前端测试、lint 和 production build。但它仍是独立开发服务，没有完成与 FastAPI 的统一生产部署，也没有实现 Agent 诊断控制台，所以我会把项目主体定位为 Agent 后端；投 AI 全栈时再补充 SSE UI、错误态和前后端契约经验。
```

## 后端岗位介绍补充

```text
如果从后端角度看，这个项目的价值是把 LLM 和工具都当成不可信外部依赖：有超时、有限重试、角色过滤、结构化错误、白名单降级、readiness、稳定公开错误协议和脱敏 trace。AI 部分负责处理不确定性，后端部分负责把不确定性限制在可测试、可观测的边界内。
```

## 字节风格模拟面试

### 面试官：你的 ReAct 是自己写的吗？为什么不用框架？

```text
是自研的，但范围只在 Knowledge Worker。我不是为了重复造轮子，而是需要显式控制 max_steps、重复调用、未注册工具、SQL 安全拒绝、空证据和 max-step 安全终止。框架 Agent 更快，但医疗场景下这些 Gate 需要可见、可测、可回放。
```

### 面试官：tool_response 用什么角色回填？

```text
当前 Runner 把 Observation 作为 HumanMessage 回填，核心目的是明确它是外部环境反馈，不是模型自己生成的回答。生产上我会优先遵循具体模型 SDK 的原生 tool message 协议，避免跨模型时自行假设角色语义。
```

### 面试官：达到 max_steps 为什么不让模型总结？

```text
因为最后一次总结可能绕过证据 Gate，产生“工具都失败但模型看起来回答正常”的风险。当前实现达到 max_steps 后直接返回固定安全响应，并写入 MAX_STEPS_REACHED 事件。
```

## 腾讯风格模拟面试

### 面试官：MCP、Skills 和 Tool Registry 有什么区别？

```text
Tool Registry 是应用内的工具契约和治理层；Function Calling 是模型生成结构化工具调用的机制；MCP 是跨进程或跨应用暴露 tools/resources/prompts 的标准协议；Skills 是指令、脚本和资料的可复用能力包。项目当前是 MCP-style Registry，不是 MCP Server。
```

### 面试官：MCP 特别多时怎么管理？

```text
不能把全部工具描述一次性塞给模型。需要按角色、任务类型、权限和能力标签先做候选筛选，再按需加载 schema；同时要做 Server 信任级别、版本、超时、健康状态和审计。当前项目已做角色可见性和 Registry，动态 MCP Server 发现属于后续扩展。
```

## 阿里风格模拟面试

### 面试官：为什么不做多 Agent？

```text
当前问题不需要 Agent 间协商。Supervisor/Worker 已经能完成职责分层，再引入 A2A、投票和仲裁会增加 Token、延迟和故障面。我优先把 Knowledge Worker 的工具契约、动态选择和安全边界做扎实。只有出现跨角色独立目标、异构上下文和真正协商需求时，才值得升级多 Agent。
```

### 面试官：项目最大的落地瓶颈是什么？

```text
不是模型能力，而是证据质量和身份边界。当前 Chroma 可能 heartbeat 正常但 knowledge collection 为空，所以 health 必须区分 ok 与 ready；另外公开 API 的 user_id 仍由客户端提交，不能作为安全认证。下一步要做真实 evidence collection、EvidencePacket、独立 Critic 校准和可信身份接入。
```

## 压力追问：你简历是不是写大了？

```text
我会主动划清边界：已实现的是 Knowledge 路径 Tool Registry、自研 ReAct、规则 Evidence Critic、跨会话记忆和后端安全基线；未实现的是完整 MCP Server、A2A、多 Agent 协商、BM25/RRF、真实 RAGAS baseline 和独立 Critic 在线链路。项目价值在于这些边界都是显式设计和测试的，而不是把 Demo 描述成生产平台。
```

## 反问面试官

1. 团队当前的 Agent 更偏确定性 Workflow，还是动态 Tool Use？
2. 线上质量主要通过 Golden Set、LLM-as-Judge，还是业务指标衡量？
3. 工具层是否已有统一 schema、权限、超时和 trace 规范？
4. 团队如何处理长任务上下文、跨会话记忆和隐私边界？
5. 当前最棘手的 bad case 更偏检索、工具调用，还是模型规划？
6. Agent 平台与现有后端基础设施之间的职责边界如何划分？
