# 工大医疗智能问诊 Web

这是本仓库 FastAPI 医疗 Agent 的最小 React + Vite Web 前端。页面提供症状输入、流式回答、停止生成、服务状态、医疗免责声明和急症提示。

## 技术栈

- React 19
- TypeScript 5.9
- Vite 7
- Tailwind CSS 4
- Vitest + Testing Library

## 本地启动

前端要求 Node.js 22。先启动仓库后端：

```powershell
uvicorn src.main:app --port 8080 --reload
```

再启动 Web 前端：

```powershell
cd app
npm install
npm run dev
```

浏览器访问 `http://localhost:5173`。

## 环境变量

复制 `.env.example` 为 `.env`：

```env
VITE_API_BASE=http://localhost:8080
```

前端调用：

- `GET /health`
- `POST /api/v1/chat/stream`

## 验证

```powershell
npm test
npm run lint
npm run build
```

## 当前边界

- 仅提供一个 Web 问诊页面。
- 不包含登录、问诊历史、患者档案、挂号或管理后台。
- 不使用本地假数据冒充后端医疗记录。
- 停止按钮只停止浏览器继续接收回答，当前后端没有取消任务接口。
- 后端不可用时，页面会显示安全的连接错误，不展示内部异常信息。

## Agent 演示诊断控制台

仓库已实现独立 `/demo` Web 演示诊断控制台，在不污染患者问诊页的前提下，以默认关闭、只读、脱敏方式展示依赖健康、Agent Trace v2 和离线 Benchmark。控制台是本地工程演示入口，不是患者服务，也不是临床诊断页面。

同时开启后端 API 与前端路由：

```powershell
# 仓库根目录
$env:ENABLE_DEMO_API='true'
$env:DEMO_TRACE_DIR='data/traces'
$env:DEMO_BENCHMARK_DIR='data/benchmarks'
uvicorn src.main:app --port 8080 --reload

# app/ 目录，另一个终端
$env:VITE_ENABLE_DEMO_UI='true'
npm run dev
```

访问 `http://localhost:5173/demo`。两个开关都必须精确设为 `true`；默认配置下后端不注册 `/api/v1/demo/*`，前端也不注册 `/demo`。即使开启也只应在可信本机或受控开发网络中使用，不能直接暴露到公网。

当前控制台包含：

- 总览与能力矩阵；
- API、依赖和证据 readiness；
- 脱敏 Trace 列表与时间线；
- 离线 Benchmark 列表与详情；
- 固定为 `not_exposed` 的 Live Demo 安全门禁。

重要边界：

- Benchmark fixture 只验证评测链路，不代表生产模型、医疗正确性或系统质量基线。
- 当前 Benchmark 后端契约没有聚合 failure 指标，前端不会根据失败案例自行猜算。
- `/health/deps` 会真实检查多个外部依赖；本地依赖不可用时一次状态请求可能耗时约 40–50 秒。
- 浏览器验收使用的 Trace 是脱敏契约 fixture，不是真实模型运行 Trace。
- 当前没有服务端生成且与患者库、长期记忆和问诊落库隔离的匿名 Demo Session，因此 `/demo/live` 不发送 Chat 请求。

详细设计与执行指令见：

- `docs/12-Agent演示诊断控制台设计与Goal.md`
- `../docs/superpowers/specs/2026-07-11-agent-demo-console-design.md`
- `../docs/superpowers/plans/2026-07-11-agent-demo-console.md`

实现与验收事实以 `../docs/CURRENT_STATUS.md` 为准。

## 医疗说明

本系统仅用于医疗信息整理和就医方向参考，不能替代医生诊断。若出现胸痛、呼吸困难、意识不清或大量出血等情况，请立即拨打 120 或前往急诊，不要等待在线回复。
