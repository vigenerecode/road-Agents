# 双层记忆闭环 — 执行进度断点（可恢复）

- 最后更新：2026-07-10
- 执行方式：前两项为历史提交；本轮使用 superpowers executing-plans + TDD + 人工代码审查
- 分支：`feat/memory-loop`（从 master 切出，master 工作树干净）
- 计划文件：`docs/superpowers/plans/2026-07-10-memory-loop.md`
- 设计文件：`docs/superpowers/specs/2026-07-10-memory-loop-design.md`

## 一句话目标
打通问诊结论「写回长期记忆 → 下次会话语义召回 → 喂给 `apply_context_weights` +0.10」的完整闭环，激活现有死代码分支。复用现有 `ChromaStore` 与 supervisor 共用命名空间 `("users", str(patient_id), "memories")`，不新建存储层。

## Task 进度总览

| Task | 内容 | 实现 | spec 审查 | 代码质量审查 | commit |
|------|------|------|-----------|--------------|--------|
| 1 | InquiryDeps 注入 store | ✅ DONE | ✅ 合规 | ✅ Approved | `6c413e0` |
| 2 | node_save_record 高置信度写回 | ✅ DONE | ✅ 合规* | ✅ Approved | `09386cb` |
| 3 | 低置信/force_conclude/匿名/异常不写回 | ✅ DONE | ✅ 合规 | ✅ Approved | `8ece187` |
| 4 | node_load_context 语义召回 + 端到端加权验收 | ✅ DONE | ✅ 合规 | ✅ Approved | `8ece187` |
| 5 | 命名坑修正（注释 Milvus → Chroma） | ✅ DONE | ✅ 合规 | ✅ Approved | `8ece187` |
| 6 | episodic 日期衰减 + semantic 免衰减 | ✅ DONE | ✅ 合规 | ✅ Approved | `8ece187` |

\* Task 2 spec 审查唯一「偏差」是一句中文日志文案（把 spec 里分开的两行日志合并成一行），零功能影响，审查员建议 accept as-is，已接受不返工。

## 当前测试状态
- 2026-07-10 复核当前分支后，`test/test_memory_loop.py` 实际只有 2 个测试：
  1. `test_inquiry_deps_holds_store`（Task 1）
  2. `test_save_record_writes_high_confidence`（Task 2）
- 进度文件曾记录 Task 3 commit `26cff98`，但 `git show`、reflog 和对象库均不存在该提交，测试文件也没有对应用例；按未完成处理，不把文档记录当代码事实。
- 基线命令实跑：`.venv/Scripts/python.exe -m pytest test/test_memory_loop.py -q` -> `2 passed, 1 warning`。
- 完成后 Memory 专项：`21 passed, 1 warning`。
- 完成后全量回归：`68 passed, 3 skipped, 1 warning`。
- 运行命令（项目 venv，`python` 不在 PATH）：
  `.venv/Scripts/python.exe -m pytest test/test_memory_loop.py -v`
- 唯一 warning 是 langchain-community 的既有 deprecation，与本次改动无关。

## 已落地的代码改动（在 `src/agents/inquiry/graph.py`）
- 顶部 import 补 `import time`、`from src.infra.chroma_store import ChromaStore`
- `InquiryDeps.__init__` 增 `store=None` 参数 + `self.store = store`
- `build_inquiry_deps` 构造 `ChromaStore(vector_store=..., embeddings=...)` 并注入
- `node_save_record`：PG 写入包 try/except（失败仅 warning 不阻断）+ 尾部调 `_write_back_memory`
- 新增辅助函数 `_write_back_memory`：守卫（store/payload/patient_id）+ 跳过（force_conclude 或 conf<0.70）+ 写入 namespace `("users", str(patient_id), "memories")`、key `inquiry_{session_id}`、value 含 content/disease/confidence/source/timestamp，写入失败 try/except 降级
- `node_load_context` 使用最新用户输入查询同一 namespace，按 `MEMORY_RECALL_MIN_SCORE=0.60` 过滤并与已有记忆去重合并。
- `PatientContext.patient_id` 保留原始字符串；仅在 PostgreSQL 边界安全转 int，兼容旧 Redis 数字状态。
- 新增 `LongTermMemory`，旧字符串自动兼容；`episodic` 按 `MEMORY_DECAY_HALF_LIFE_DAYS=180` 指数衰减，`semantic` 不衰减。
- `apply_context_weights` 对同疾病多条记忆取最大有效 bonus，不累加。

## 断点恢复：下一步该做什么

Memory P1 已完成并提交。下一步进入 P2：用 Feature Flag 将 `run_knowledge_react` 接入 Supervisor 实际调用的 Knowledge Worker 入口，保留 framework 回滚路径，并补 API/工具级集成测试。

## 注意事项 / 坑
- `docs/` 被 `.gitignore:74` 裸规则忽略，spec/plan/本进度文档**不进 git**，仅本地磁盘。项目既有惯例如此（之前 chroma spec 同样 0 跟踪），不 `-f` 强推。
- namespace 使用原始字符串账号 ID；数据库 patient ID 只在 `_database_patient_id` 边界转换。
- Task 之间强依赖（都改同一个 `graph.py` + 追加同一个测试文件），**必须串行**，不可并行派实现子代理。
- 阈值 `0.70`（用户拍板，对齐 `check_convergence` 的 Top1 收敛线）。
- 简历和最新审计文档由本轮同步更新，旧路线图仍作为历史记录保留。
