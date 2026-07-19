# 工大医疗 Agent

> **唯一当前事实源：** [`docs/CURRENT_STATUS.md`](docs/CURRENT_STATUS.md)。当前后端基线是 Python 3.11 FastAPI 与本地 Chroma；`app/` 已收敛为可构建的患者问诊 Web，并实现默认关闭的只读 Agent 演示诊断控制台。它仍是本地开发与演示资产，不代表生产部署、临床验证或完整患者端。

#### 介绍
“工大医疗 Agent”集中于医疗领域的 Agent 工作流与受控知识检索。目前可验证的主能力是智慧问诊和 Knowledge ReAct；报告解读与运营数据 Worker 仍是原型，model-only 药物 Worker 在接入受控 Evidence 路径前保持禁用。Knowledge Registry 内的 NL2SQL 仅对 `operator/admin/doctor` 角色可见。

#### 软件架构

- FastAPI 提供 REST、SSE 与健康接口。
- StateGraph 承载确定性多轮问诊流程。
- Knowledge Worker 默认使用受 Tool Registry 约束的自研 ReAct Runner。
- Chroma 承担本地向量检索与长期记忆；PostgreSQL、Redis、Neo4j、MinIO 按具体能力提供依赖。
- 当前安全边界、验证结果和未完成项以 `docs/CURRENT_STATUS.md` 为准。


#### 安装教程

```sh
# 创建环境
conda create -n tiangong python=3.11
# 激活环境
conda activate tiangong

# 安装依赖
pip install -r requirements.txt
```


## 指定端口启动
```
uvicorn src.main:app --port 8080 --reload --no-access-log
```

## env配置
把 .env.example 复制一份 叫 .env ，修改为自己的信息即可
## 能力边界

- 当前工作区的 Drug Worker 只返回固定安全说明，不执行药名、剂量或相互作用结论；最终验收状态见 manifest。
- 处方审核工具只对 `doctor/pharmacist/admin` 角色可见，并仍属于决策支持。
- `app/` 可调用 `/health` 与 `/api/v1/chat/stream`，并在显式门禁开启后展示只读 Demo API；当前不包含正式认证、患者档案和历史能力。
- 私有或受限医疗数据不得进入日志、trace、fixture 或版本控制。

## Web 与演示控制台

患者问诊页默认位于 `http://localhost:5173/`。工程演示台需要同时设置后端 `ENABLE_DEMO_API=true` 和前端 `VITE_ENABLE_DEMO_UI=true`，再访问 `/demo`。

Demo API/UI 默认关闭，只允许在可信本地开发环境使用，不应直接暴露到公网。Trace 和 Benchmark 页面仅展示脱敏工程证据；fixture 不代表生产模型或医疗系统质量。当前没有安全匿名 Demo Session，`/demo/live` 固定为 `not_exposed`，不会发送 Chat 请求。完整启动与边界见 [`app/README.md`](app/README.md)。
