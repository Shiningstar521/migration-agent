# 面向 Python 仓库的依赖升级与迁移 Agent 平台

[![CI](https://github.com/OWNER/REPO/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/OWNER/REPO/actions/workflows/ci.yml)

当前已完成阶段 2 的可复现基线、阶段 3 的静态分析与上下文选择、阶段 4 的工具接口与 Docker 隔离执行、阶段 5 的模型客户端、工具协议、LangGraph 单任务流程和验收、阶段 6 的持久化与任务模型（interrupt、跨进程 AgentService/CLI、preflight 对账、FastAPI 契约层、Celery/Redis 调度、心跳租约、幂等恢复、对账重排、trace 入库、协作式取消与故障注入）、阶段 7 的 React/TypeScript 前端与端到端交互，以及阶段 8 的系统评测、部署与展示：扩充固定任务集（3 个构造 fixture + 1 个固定提交历史仓库）、对比直接升级/规则转换工具/一次性模型方案/完整 Agent 的重复实验、真实 PostgreSQL + Redis + Celery + API + 前端业务流验收、备份恢复校验与演示材料。在此之上，已按全量改版实施方案（v1.6）完成 P0–P3 全量改版：模型设置、任务草稿与标题、暂停/继续、对话 Agent、审查汇总接口，以及基于页面原型重建的新前端（原型目录已在改版完成后移除，保留在 Git 历史）（Landing、工作区、模型设置、三栏任务对话页、事件栏、结果审查覆盖层/全页、窄屏抽屉、真实 API/SSE 接入），并补充单元测试、Playwright E2E、375/768/1024/1280/1440 视觉截图与文档。fastapi-pagination 真实仓库的 8 项契约已通过端到端迁移，更新日期为 2026-12-17。

后端测试：不带数据库/Redis 环境变量 **406 passed, 19 skipped**（2026-12-17 全量运行结果，以 CI 为准）；带 `.env`（PostgreSQL + Redis 集成）**396 passed, 2 skipped**（历史记录，来源待确认，本轮未复跑，以 CI 为准；PostgreSQL/Redis 集成测试需自备环境运行（本地/CI 均未执行））。前端单测 **41 files / 227 tests passed**（2026-12-17 全量运行结果，以 CI 为准），Playwright E2E 共 24 条，**24 passed**（2026-12-17 复跑，flow 8 已通过，以 CI 为准）。Alembic 已应用到 `0006_chat_messages`，`alembic check` 无待生成操作。阶段 8 评测结果、失败分类、部署与备份恢复验证见 `docs/阶段8/`。

近期收尾改动：新增只读目录浏览/原生选择指纹反查（`GET /fs/browse`、`POST /fs/resolve-native`，未配置 `MIGRATION_AGENT_ALLOWED_ROOTS` 时默认限制用户 home，过滤点目录/隐藏文件与链接）；预算默认档为 40 模型调用 / 80 工具调用 / 25 修复轮 / 1.3M token / 900s，`max_repeated_calls=3` 且 `-1` 表示不限，预算耗尽转为 `paused`（`stop_reason=budget_topup:<reason>`）并通过 `POST /runs/{run_id}/budget-topup` 在同一任务追加预算原地续跑；上下文无损压缩（旧工具结果替换为可重读占位符）、工具循环检测（`tool_loop`）、SQL 聚合的实时用量、草稿态对话、可拖拽/键盘调宽侧栏与事件栏、带 `webkitdirectory` 能力探测的原生文件选择及「手动浏览」入口、新事件标签与审查刷新失败重试提示；SSE 按游标去重、空 200 退避、4xx（含 429）不重试。

本项目目标是交付一个具备完整使用流程、可验证工程能力和可复现实验结果的应用。

## 文档入口

- [阶段 8 系统评测报告](docs/阶段8/系统评测报告.md)记录固定任务集（3 个构造 fixture + fastapi-pagination 历史仓库）、四种方案对照、3 次重复实验、失败分类、指标与费用口径、已知局限和复现命令；原始结果见[评测结果](docs/阶段8/评测结果.json)。
- [阶段 8 部署与运维](docs/阶段8/部署与运维.md)记录本机真实部署拓扑、启动步骤、部署验收、PostgreSQL 备份恢复流程与本机备份校验、回归结果和发布前检查；结构化部署记录见[部署验收结果](docs/阶段8/部署验收结果.json)。
- [阶段 8 演示操作脚本](docs/阶段8/演示操作脚本.md)提供页面主流程、人工确认、结果审查/导出、预算耗尽与收尾检查的操作脚本。
- [前端改版说明](docs/改版说明/全量改版说明.md)记录基于页面原型重建的前端：路由（含旧路由重定向、`?run=`、`?review=1`）、响应式断点与抽屉布局、设计 token、事件标签表、SSE/动作锁/对话流实现、E2E 清单与 375/768/1024/1280/1440 截图清单（截图见 `docs/改版说明/截图/`）。
- [阶段 7 前端与端到端交互](docs/阶段7/前端与端到端交互.md)保留改版前阶段 7 的前端验收记录；当前前端以 `docs/改版说明/全量改版说明.md` 为准。
- [阶段 6 持久化、任务模型与 interrupt](docs/阶段6/持久化与任务模型.md)记录任务、运行、事件和产物表、状态机、事务性仓储、租约、Alembic 迁移、LangGraph interrupt、checkpointer、2B 恢复持久化、2C 跨进程 AgentService/CLI、2D `preflight_resume` 对账、第 3～4 步的 Celery/Redis、心跳恢复、trace 入库、协作式取消、6.5 故障注入验收，以及 SSE 事件流、`POST /runs/{run_id}/resume` 与 API 加固。
- [故障注入验收结果](docs/阶段6/故障注入验收结果.json)记录三类中断点的真实 worker 进程实验、恢复动作、DB/图/工作区/产物一致性与重复投递结果；脱敏日志与验收摘要见[故障注入证据](docs/阶段6/故障注入证据/README.md)。
- [阶段 5 单任务 Agent 完整流程](docs/阶段5/单任务Agent完整流程.md)记录模型客户端、工具协议、LangGraph 图、预算、轨迹、确定性回放和真实 DeepSeek 运行。
- [阶段 5 第一步验收结果](docs/阶段5/阶段5第一步验收结果.json)记录测试、确定性回放、DeepSeek smoke 和固定样例的结构化结果。
- [阶段 4 工具接口与任务隔离](docs/阶段4/工具接口与任务隔离.md)记录结构化文件工具、补丁、验证、任务副本、检查点和当前隔离边界。
- [阶段 4 容器执行与样例流程](docs/阶段4/阶段4第二步执行与验收.md)记录 Docker 执行限制、固定样例完整流程和真实 worker 验收状态。
- [阶段 4 第二步验收结果](docs/阶段4/阶段4第二步验收结果.json)记录 host 与 Ubuntu Docker worker 两轮验收结果、容器限制与产物清单。
- [阶段 3 文档索引与上下文预算](docs/阶段3/文档索引与上下文预算.md)记录固定版本规则来源、上下文文件与字节上限及阶段验收。
- [阶段 3 跨文件引用分析与上下文组织](docs/阶段3/跨文件引用分析与上下文组织.md)记录模型索引、调用证据、测试关联和覆盖边界。
- [阶段 3 只读影响分析与学习检查](docs/阶段3/只读影响分析与学习检查.md)记录分析命令、报告契约、覆盖边界与下一步。
- [阶段 2 基线实验报告](docs/阶段2/迁移基线实验报告.md)记录源版本、直接升级与转换工具的实际结果及实验范围。
- [阶段 2 工程基础与学习检查](docs/阶段2/工程基础与学习检查.md)提供本步结构、运行命令、阅读顺序和检查问题。
- [阶段 1 进度与学习检查](docs/阶段1/阶段进度与学习检查.md)记录当前步骤、交付与理解检查。
- [阶段 1 需求与验收](docs/阶段1/需求与验收.md)定义第一版任务范围、用户输入输出与成功条件。
- [阶段 1 真实仓库调研](docs/阶段1/真实仓库调研.md)记录固定提交候选、源码证据及待验证内容。
- [项目立项说明](docs/项目立项说明.md)记录项目定位、协作方式、已确定事项和待讨论决策。
- [阶段计划与待确认事项](docs/阶段计划与待确认事项.md)列出待补充信息、八个开发阶段及每阶段交付、验收和学习检查；后续阶段编号以此为准。
- [环境与模型配置记录](docs/环境与模型配置记录.md)记录 DeepSeek、虚拟机与数据库配置、按阶段推进的安排及环境检查命令。
- [技术栈与学习检查](docs/技术栈与学习检查.md)说明推荐技术、各层职责和分阶段的学习验收。
- [设计与开发草案](docs/设计与开发草案.md)保留前期提出的架构、开发任务和验收建议，供讨论参考。

## 协作与当前工作

由助手编写代码并解释设计、实现和验证过程，用户阅读代码、理解项目并学习。

按真实开发顺序推进需求、实现、测试和交付，由助手持续完成项目。文档记录设计和验证结果，用户在开发过程中自主学习。学习检查作为可选参考。

阶段 1–8 均已按计划完成并在 `docs/` 中记录验收结果；改版 P0–P3 已完成前端重建、后端接口补齐、测试与文档更新。阶段 8 已完成固定任务集扩充、方案对照评测、真实部署业务流验收、备份恢复校验与演示材料。后续可选加固：outbox/事务消息、公网 PyPI 重锁 `uv.lock`、Linux worker Docker 模式部署与 Nginx 生产反代实测（原计划范围见 `docs/阶段计划与待确认事项.md`）。

后续开发与文档更新均在当前项目目录进行，文档统一放在 `docs/` 下。

前端、FastAPI 后端、Agent 核心和本地 Celery worker 在 Windows 本机开发与调试；使用本机 Redis（`127.0.0.1:6379`，Windows worker 必须 `--pool=solo`）。Ubuntu 虚拟机提供 PostgreSQL 与 Docker 验证环境。涉及虚拟机的操作由用户执行；具体任务运行与产物传输在对应阶段落实。

## 启动步骤

后端源码、测试、依赖配置和虚拟环境统一位于 `backend/`，前端位于 `frontend/`，项目文档位于 `docs/`。

```text
项目根目录/
  backend/          FastAPI 契约层、Agent、worker、Alembic 与后端测试
  frontend/         React 19 + TypeScript + Vite 前端、单测与 Playwright E2E
  docs/             阶段文档与截图
  README.md
  CLAUDE.md
```

### 1. 后端依赖与数据库

```powershell
cd backend
uv sync --locked
copy .env.example .env   # 按本机实际填写数据库与 Redis 配置；不要提交 .env
uv run --locked --env-file .env alembic upgrade head
uv run --locked --env-file .env alembic current   # 应为 0006_chat_messages (head)
uv run --locked --env-file .env python scripts/setup_checkpointer.py
```

数据库业务表由 Alembic 管理（`0001`–`0006`），应用启动时不会自动建表；LangGraph checkpointer 表由 `scripts/setup_checkpointer.py` 创建。

### 2. 模型配置（两种方式）

1. **页面「模型设置」（优先）**：启动服务后打开前端 `/app/settings/model`，选择供应商预设，填写模型名、Base URL、API Key、超时与重试次数，可先「测试连接」再保存。设置写入本机数据库 `app_settings` 表，逐字段合并，未提交或 `null` 的字段保持原值；提交空字符串会按校验失败返回 422。保存后对下一条对话消息与下一个新开始的任务立即生效，运行中的任务不会中途切换模型。
2. **`.env` 环境变量兜底**：在 `backend/.env` 设置 `DEEPSEEK_API_KEY`（以及可选 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_TIMEOUT`、`DEEPSEEK_MAX_RETRIES`）。页面清除设置后回退到环境变量；环境变量 Key 在接口中固定显示为 `****`。

解析顺序为逐字段：数据库页面覆盖值 > 环境变量 > 内置默认值（provider `deepseek`、模型 `deepseek-flash`、Base URL `https://api.deepseek.com`）。接口只返回掩码（已保存 Key 显示前 3 位与末 4 位，环境变量 Key 固定 `****`），不写日志、事件、trace 或产物。

> **安全提示**：通过页面保存的 API Key 以**明文**保存在本机数据库中，仅依赖本机文件权限保护；请勿在共享电脑上保存生产密钥。本平台定位为单机工具：默认仅允许本机回环访问，不做登录与多用户隔离，所有任务对能访问服务的人可见；不要将服务监听在 `0.0.0.0`。如后端设置了 `MIGRATION_AGENT_API_TOKEN`，前端「访问令牌」弹窗填写的 Bearer 令牌仅保存在当前标签页的 `sessionStorage`，新标签页或重启后需重新填写；本机默认免令牌。

### 3. 启动 API、Celery worker 与 beat

```powershell
# 本地 Redis：仅监听 127.0.0.1:6379，maxmemory-policy 为 noeviction；redis-cli ping 应返回 PONG
redis-server

# API：只需要数据库与 Redis 配置，不需要模型密钥；默认只监听本机回环
uv run --locked --env-file .env uvicorn migration_agent.api.app:app --host 127.0.0.1 --port 8000

# worker：需要 MIGRATION_AGENT_DATABASE_URL、MIGRATION_AGENT_REDIS_URL 和 DEEPSEEK_API_KEY（或页面模型设置）
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app worker --pool=solo --loglevel=info -Q migration.start,migration.resume,migration.maintenance

# 定期对账（单独进程；每 60s 投递一次 reconcile_runs）
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app beat --loglevel=info
```

API 与 worker 必须加载同一个 `backend/.env`；`MIGRATION_AGENT_REDIS_URL` 未设置时 API 退回 `NullDispatcher`（任务停在 `queued`）。Redis 只做 broker，队列键带 `migration_agent:` 前缀，不要对本机 Redis 执行 `FLUSHALL`。本地没有 Docker CLI，本地 worker 只支持 `validation_mode=host`；Docker 模式设计支持（validation_mode=docker），已在 Ubuntu VM 历史阶段验证；最终版本未重新做 Ubuntu Docker 验收。

### 4. 启动前端

```powershell
cd frontend
npm install
npm run dev   # 默认 http://localhost:5173，/api 代理到 VITE_API_TARGET（默认 http://127.0.0.1:8000）
```

开发联调也可使用确定性后端而不连接真实模型与 Postgres：

```powershell
cd backend
uv run --locked python scripts/frontend_e2e_server.py serve --port 8765 --work-dir ../frontend/e2e/.tmp
cd ../frontend
$env:VITE_API_TARGET = "http://127.0.0.1:8765"; npm run dev -- --host 127.0.0.1 --port 5173
```

## 前端路由与兼容说明

| 新路由 | 页面 | 说明 |
| --- | --- | --- |
| `/` | Landing | 展示页：职能介绍、工作流程、访问令牌入口；不发起 `/settings/model` 请求 |
| `/app` | Welcome | 工作区欢迎页 |
| `/app/settings/model` | 模型设置 | 预设联动、Key 掩码输入、测试连接、保存、清除与生效范围说明 |
| `/app/tasks/new` | 新建任务草稿 | 支持 `?from=<taskId>&retryReason=<reason>` 预算重试预填 |
| `/app/tasks/:taskId/edit` | 编辑草稿 | 仅可编辑草稿可用 |
| `/app/tasks/:taskId` | 三栏任务页 | 对话、模型徽标与快捷切换、主操作按钮、实时事件栏；支持 `?run=<runId>` 与 `?review=1` |
| `/app/tasks/:taskId/review` | 结果审查全页 | 深链与窄屏兜底；支持 `?run=<runId>` |

旧路由保持兼容：`/tasks/new?...` → `/app/tasks/new?...`、`/tasks/:taskId?...` → `/app/tasks/:taskId?...`、`/tasks/:taskId/review?...` → `/app/tasks/:taskId/review?...` 保留查询参数；`/tasks` → `/app`（不保留查询参数）。

旧接口 `POST /tasks` 保持原请求/响应契约作为兼容入口，**不校验模型是否已配置**（未配置时由 worker 以通用中文提示「模型未配置，请先在设置页配置模型。」失败）。新草稿流程中，创建/编辑草稿不校验模型，`POST /tasks/{task_id}/start`、计划批准（`POST /runs/{run_id}/confirm`）与 queued approved 的 `POST /runs/{run_id}/resume` 在模型未配置时返回 409 `model_not_configured`。

## 环境变量表

后端模板见 `backend/.env.example`（不要提交 `.env`）：

| 变量 | 作用 | 默认/说明 |
| --- | --- | --- |
| `MIGRATION_AGENT_DATABASE_URL` | 业务数据库 URL（`postgresql+psycopg://` 或 SQLite） | 数据库命令与集成测试必需 |
| `MIGRATION_AGENT_TEST_DATABASE_URL` | PostgreSQL 集成测试数据库（使用独立测试库，模板为 `migration_agent_test`） | 未设置时跳过相关测试 |
| `MIGRATION_AGENT_REDIS_URL` | Celery broker URL | 未设置时 API 使用 `NullDispatcher`；API 与 worker 需一致 |
| `MIGRATION_AGENT_TEST_REDIS_URL` | Redis 集成测试（建议 DB index `/15`） | 未设置时跳过相关测试 |
| `MIGRATION_AGENT_API_TOKEN` | 可选 Bearer 访问令牌 | 未设置时仅允许本机回环且拒绝代理头/非本机 Host；设置后需 `Authorization: Bearer <token>`，并同时保护 docs/openapi |
| `MIGRATION_AGENT_ALLOWED_ROOTS` | 允许的来源/验收等路径根目录（`os.pathsep` 分隔） | 未设置时任务路径不限制，但 `/fs/browse`、`/fs/resolve-native` 默认限制在用户 home；对外暴露前必须配置 |
| `MIGRATION_AGENT_ALLOWED_IMAGES` | 允许的 Docker 镜像名（逗号分隔） | 未设置时允许任意合法镜像名 |
| `MIGRATION_AGENT_CORS_ORIGINS` | 显式 CORS origin（逗号分隔，禁止 `*`） | 未设置时不启用 CORS；开发期推荐 Vite proxy |
| `DEEPSEEK_API_KEY` | 执行 Agent 与对话 Agent 的 API Key 兜底 | 页面模型设置优先；不写入仓库/文档 |
| `DEEPSEEK_MODEL` | 默认模型名 | 默认 `deepseek-flash` |
| `DEEPSEEK_BASE_URL` | OpenAI 兼容 Base URL | 默认 `https://api.deepseek.com` |
| `DEEPSEEK_TIMEOUT` | 模型请求超时（秒） | 默认 120 |
| `DEEPSEEK_MAX_RETRIES` | SDK 重试次数 | 默认 3（0–10） |
| `MIGRATION_AGENT_CHAT_MODEL` | 对话 Agent 模型名覆盖 | 留空沿用解析后的执行模型名 |
| `MIGRATION_AGENT_CHAT_MAX_TOKENS` | 对话单次回复最大 token | 默认 1024 |
| `MIGRATION_AGENT_CHAT_TIMEOUT` | 对话单流最大时长（秒） | 默认 120；超时中止并标记 `aborted` |

前端变量（模板见 `frontend/.env.example`）：

| 变量 | 作用 | 默认 |
| --- | --- | --- |
| `VITE_API_BASE` | 前端请求 API 的基础路径前缀 | `/api` |
| `VITE_API_TARGET` | Vite 开发服务器 `/api` 代理目标 | `http://127.0.0.1:8000` |

## 常用命令与测试

所有 Python 命令从 `backend/` 执行。

```powershell
uv sync --locked
uv run --locked migration-agent --help
uv run --locked pytest -q          # 406 passed, 19 skipped
uv run --locked --env-file .env pytest -q   # 历史记录 396 passed, 2 skipped（来源待确认，以 CI 为准；需自备 PostgreSQL/Redis 环境，本地/CI 均未执行）
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked --env-file .env alembic upgrade head
uv run --locked --env-file .env alembic check
uv run --locked migration-agent analyze-pydantic benchmarks/pydantic-v2/source
uv run --locked migration-agent select-context benchmarks/pydantic-v2/source
uv run --locked pytest tests/test_agent.py
uv run --locked python scripts/run_agent_replay.py
```

Agent 持久化流程（`agent run` 默认停在 `awaiting_confirmation`，退出码 3）：

```powershell
uv run --locked --env-file .env migration-agent agent run <source> --acceptance <contract> --target-project <target>
uv run --locked --env-file .env migration-agent agent status <run_id> --preflight
uv run --locked --env-file .env migration-agent agent confirm <run_id>
uv run --locked --env-file .env migration-agent agent confirm <run_id> --reject
uv run --locked --env-file .env migration-agent agent resume <run_id>
```

`confirm` 批准路径和 `resume` 需要模型已配置（页面模型设置或 `DEEPSEEK_API_KEY`）；`--reject` 和 `status` 不需要。`agent run --yes` 会在同一进程内自动批准并 resume。

前端命令从 `frontend/` 执行（本机实测 Node 22.23.4 / npm 11，Vite 8 与 React Router 8 要求 Node ≥20.19 或 ≥22.12）：

```powershell
npm run lint        # oxlint（exit 0；存在少量非阻塞风格 warning）
npm run typecheck   # tsc --noEmit
npm run test        # Vitest：41 files / 227 tests passed（2026-12-17 全量运行结果，以 CI 为准）
npm run build       # tsc --noEmit && vite build（本地打包 Monaco，有 >500kB chunk 提示）
npm run test:e2e    # Playwright：24 条；24 passed（2026-12-17 复跑，flow 8 已通过，以 CI 为准）
```

E2E 使用系统 Chrome/Edge（`PLAYWRIGHT_BROWSER_PATH` 可覆盖，不下载 Playwright Chromium）；`playwright.config.ts` 自动启动确定性后端 `backend/scripts/frontend_e2e_server.py`（端口 8765，SQLite + InMemorySaver + 脚本化模型 + 真实 host 验收）和 Vite（端口 5173，`VITE_API_TARGET=http://127.0.0.1:8765`）。截图验收可用 `CAPTURE_SCREENSHOTS=1 npx playwright test e2e/visual.spec.ts` 重新生成到 `docs/改版说明/截图/`。完整前端说明见 `frontend/README.md` 与 `docs/改版说明/全量改版说明.md`。Playwright E2E 不在 GitHub Actions 中运行，请按上述命令在本地执行。

项目源码、测试、依赖锁文件和阶段文档纳入 Git 版本管理；虚拟环境、缓存、运行产物和本地配置由 `.gitignore` 排除。`inspect-repo` 可以检查已有提交的本地仓库，详细用法见阶段 2 文档。

## 已知限制与后续计划

- 单用户本机部署，无登录体系；访问令牌可选，`sessionStorage` 保存；页面保存的模型 Key 明文在本机数据库。API 默认仅监听回环地址，对外暴露前必须配置鉴权、路径白名单与镜像白名单。
- 尚未实现 outbox/事务消息，任务派发失败走补偿取消并返回 503；取消为协作式，阻塞中的模型或验收调用需返回后才停止。
- 不做跨机器路径映射（worker 与 API 必须同机、路径本地可见）；Windows 本地 worker 必须 `--pool=solo`，不支持 `task_reject_on_worker_lost`，且仅支持 `validation_mode=host`。
- Docker 模式：设计支持 Docker 模式（validation_mode=docker），已在 Ubuntu VM 历史阶段验证；最终版本未重新做 Ubuntu Docker 验收。
- C3：任务级 `model_name` 覆盖当前为只读展示 + 引导去设置页/草稿编辑清空；不提供任务页直接清空覆盖入口（需 `PATCH /tasks/{id}`，语义待定）。
- C6：429 当前按 4xx 统一不自动重试；是否需要按 `Retry-After` 退避重试待产品/接口约定。

## License

[MIT](LICENSE) © 2026 Shiningstar
