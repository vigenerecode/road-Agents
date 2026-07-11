# tiangong-agent

> **唯一当前事实源：** [`docs/CURRENT_STATUS.md`](docs/CURRENT_STATUS.md)。当前后端基线是 Python 3.11 FastAPI 与本地 Chroma，P0.5 安全改动已提交并完成验收。仓库同时跟踪一套尚未接入后端、且当前未通过 TypeScript build/lint 的 React/Vite `app/` mock-first 资产，不能据此声称已完成 AI 全栈集成。

#### 介绍
《天宫医疗-智能体》集中于医疗领域的 Agent 工作流与受控知识检索。目前可验证的主能力是智慧问诊和 Knowledge ReAct；报告解读与运营数据 Worker 仍是原型，model-only 药物 Worker 在接入受控 Evidence 路径前保持禁用。Knowledge Registry 内的 NL2SQL 仅对 `operator/admin/doctor` 角色可见。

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
- `app/` 是独立跟踪的 mock-first 前端资产，尚未证明与 FastAPI 主链路集成，当前也不是可构建的生产前端。
- 私有或受限医疗数据不得进入日志、trace、fixture 或版本控制。
