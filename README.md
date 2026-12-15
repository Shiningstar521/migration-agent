# 面向 Python 仓库的依赖升级与迁移 Agent 平台

当前已完成阶段 2 的可复现基线、阶段 3 的静态分析与上下文选择、阶段 4 的工具接口与 Docker 隔离执行、阶段 5 的模型客户端、工具协议、LangGraph 单任务流程和验收（真实成功、人工拒绝、预算耗尽、工具失败），以及阶段 6 第一步的任务/运行/事件/产物持久化、状态机与 Alembic 迁移；阶段 6 第二步 2A 已完成 LangGraph interrupt、PostgreSQL checkpointer 工厂和自动 resume 适配，2B 已完成 `run_config`、初始 snapshot、budget/trace 恢复、start/result checkpoint 和产物登记接口；2C 已完成 `AgentService`/CLI 的跨进程 run → `awaiting_confirmation` → confirm/resume；2D 已完成只读 `preflight_resume` 的 DB/图/workspace/plan 对账和过期租约标记；真实 DeepSeek CLI run → 新进程 status --preflight → 新进程 confirm 也已通过；PostgreSQL 0002 已应用并完成 FastAPI 契约层与服务边界拆分；第 3 步已接入 Celery/Redis 调度与 worker 可靠性（本地 Redis broker、`worker/` 包、Windows solo pool、基础设施错误退避重试、数据库 CAS 幂等、真实 API → Redis → worker → PostgreSQL 链路验收）；第 4 步已完成心跳续租、worker 所有权校验、`running→queued` 释放、幂等恢复、定期对账重排、trace 事件入库和协作式取消（Alembic `0003_run_recovery` 已应用）；6.5 已完成三类故障注入验收（图 checkpoint 与工作区 Git 版本关联、恢复前对齐工作区、真实 worker 进程崩溃 + 租约过期 + 对账恢复实验），并完成复核修复（所有权竞态、未跟踪文件对齐、验证 checkpoint 同步、trace 序号回填、心跳停止超时、reconcile 投递失败补偿）；同时补齐阶段 7 前置 SSE 事件流端点 `GET /runs/{run_id}/events/stream`，并完成阶段 7 前置复核补强（`POST /runs/{run_id}/resume`、CORS/镜像白名单与请求资源上限、SSE 鉴权与 `interrupted` 关闭、trace 投影错误收窄与回填、重试错误清单统一）。阶段 6 与阶段 7 均已完成：阶段 7 交付 React/TypeScript 前端（任务列表/创建/详情/审查）、SSE 事件时间线、计划确认/取消恢复、Monaco Diff 审查与补丁导出，以及 7 项 Playwright E2E 与 375/768/1280/1440 视觉验收。后端测试不带数据库/Redis 环境变量 **268 passed, 18 skipped**，带 `.env`（PostgreSQL + Redis 集成）**285 passed, 1 skipped**；前端单测 **46 passed**、E2E **7 passed**。fastapi-pagination 真实仓库的 8 项契约已通过 Agent 端到端迁移，更新日期为 2026-12-15。

本项目目标是交付一个具备完整使用流程、可验证工程能力和可复现实验结果的应用。

## 文档入口

- [阶段 7 前端与端到端交互](docs/阶段7/前端与端到端交互.md)记录页面路由、设计语言与 token、SSE/动作锁/Diff 重建实现、Playwright 真实后端脚本化模型 E2E、375/768/1280/1440 视觉验收和已知局限；截图见 `docs/阶段7/截图/`。
- [阶段 6 持久化、任务模型与 interrupt](docs/阶段6/持久化与任务模型.md)记录任务、运行、事件和产物表、状态机、事务性仓储、租约、Alembic 迁移、LangGraph interrupt、checkpointer、2B 恢复持久化、2C 跨进程 AgentService/CLI、2D `preflight_resume` 对账、第 3～4 步的 Celery/Redis、心跳恢复、trace 入库、协作式取消、6.5 故障注入验收，以及阶段 7 前置 SSE 事件流、`POST /runs/{run_id}/resume` 与 API 加固。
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
- [环境与模型配置记录](docs/环境与模型配置记录.md)记录 DeepSeek、Ubuntu 虚拟机配置、按阶段推进的安排及环境检查命令。
- [技术栈与学习检查](docs/技术栈与学习检查.md)说明推荐技术、各层职责和分阶段的学习验收。
- [设计与开发草案](docs/设计与开发草案.md)保留前期提出的架构、开发任务和验收建议，供讨论参考。

## 协作与当前工作

由助手编写代码并解释设计、实现和验证过程，用户阅读代码、理解项目并学习。

按真实开发顺序推进需求、实现、测试和交付，由助手持续完成项目。文档记录设计和验证结果，用户在开发过程中自主学习。学习检查作为可选参考。

阶段 1 已形成需求与环境方案。阶段 2 已复跑人工样例和固定历史分页仓库，保留旧环境、直接升级及转换工具结果。阶段 3 已完成本地跨文件引用、规则对应文档章节以及按文件和字节预算读取上下文。阶段 4 已实现可独立调用的迁移工具、目录级任务副本、Docker 执行器和固定样例完整流程，并在 Ubuntu worker 上完成真实容器验收。阶段 5 已完成模型客户端、工具协议、预算与轨迹、LangGraph 的 `计划 → 确认 → 执行 → 验证` 图，并用真实目标环境和独立契约完成无模型回放；`deepseek-flash` 的真实成功、人工拒绝计划、预算耗尽和工具失败场景均已记录，fastapi-pagination 真实仓库的 8 项契约也已通过 Agent 端到端迁移。Docker 模式回放已在 Ubuntu worker 上通过。阶段 6 第一步已实现任务、运行、事件和产物持久化、状态机、worker 租约字段和 Alembic 迁移，PostgreSQL 升降级与并发创建 run 测试通过；第二步 2A 已把人工确认改为 LangGraph interrupt，新增 PostgreSQL checkpointer 工厂、显式 setup 和自动 resume 适配器；2B 已补齐 `run_config`、初始 snapshot、budget/trace 恢复、start/result checkpoint 和产物登记接口；2C 已接入 `AgentService`/CLI 的跨进程 run → 确认 → resume，使用 PostgresSaver 和同一 `thread_id`，不重新创建工作区；2D 已实现只读 `preflight_resume` 对账、plan 回填和过期租约标记。真实 DeepSeek 跨进程 E2E 已通过：样例源 + target，run 在新进程停在确认点，另两个新进程分别执行 status --preflight 和 confirm，最终 `success`、独立验收 returncode 0、`source_unchanged=True`、9 次模型调用 / 9 次工具调用 / 50,637 tokens。PostgreSQL 0002 已应用并完成集成验证；第 3 步已接入 Celery/Redis 调度与 worker 可靠性（本地 Redis broker、`worker/` 包、Windows solo pool、基础设施错误退避重试、数据库 CAS 幂等），真实 API → Redis → worker → PostgreSQL 链路验收通过（POST /tasks 202 → worker 自动到 `awaiting_confirmation` → confirm 202 → worker 完成 `succeeded`、独立验收通过、`source_unchanged=True`；重复投递返回 `claimed=False` 且不重复调用模型；Redis 不可用时返回 503 并补偿取消，无残留 queued run）；第 4 步已完成心跳续租、worker 所有权校验、`running→queued` 释放、幂等恢复、定期对账重排（`migration.maintenance` 队列 + Celery beat 每 60s）、trace 事件入库与协作式取消，Alembic `0003_run_recovery` 已应用；6.5 已完成三类故障注入验收，图 checkpoint 与工作区 Git 版本关联，真实 worker 进程崩溃 + 租约过期 + 对账恢复三次实验全部成功，复核修复后再次实跑通过，结果见 `docs/阶段6/故障注入验收结果.json`。不带数据库/Redis 环境变量测试 262 passed / 18 skipped，带 `.env`（PostgreSQL + Redis 集成）279 passed / 1 skipped。阶段 6 完成；阶段 7 已完成 React/TypeScript 前端、任务列表/创建/详情/审查页面、SSE 事件流、计划确认/取消/恢复、Monaco Diff 折叠与补丁导出，并完成 7 项 Playwright E2E 与 375/768/1280/1440 视觉验收（见 `docs/阶段7/前端与端到端交互.md`）。下一步进入阶段 8 系统评测、部署与展示。

后续开发与文档更新均在当前项目目录进行，文档统一放在 `docs/` 下。

前端、FastAPI 后端、Agent 核心和第 3 步的本地 Celery worker 在 Windows 本机开发与调试；第 3 步使用本机 Redis（`127.0.0.1:6379`，Windows worker 必须 `--pool=solo`）。Ubuntu 虚拟机提供 PostgreSQL 与 Docker 验证环境。涉及虚拟机的操作由用户执行；具体任务运行与产物传输在对应阶段落实。

## 本机快速检查

后端源码、测试、依赖配置和虚拟环境统一位于 `backend/`，项目文档位于 `docs/`。

```text
项目根目录/
  backend/
    src/migration_agent/
    tests/
    pyproject.toml
    uv.lock
    .python-version
    README.md
  frontend/
    src/
    e2e/
    tests/
    package.json
    playwright.config.ts
    README.md
  docs/
  README.md
  .gitignore
```

从项目根目录进入后端目录后执行。

```powershell
cd backend
uv sync --locked
uv run --locked migration-agent --help
uv run --locked pytest
uv run --locked ruff check src tests scripts migrations
uv run --locked ruff format --check src tests scripts migrations
uv run --locked migration-agent analyze-pydantic benchmarks/pydantic-v2/source
uv run --locked migration-agent migration-docs
uv run --locked migration-agent select-context benchmarks/pydantic-v2/source
uv run --locked pytest tests/test_agent.py
uv run --locked python scripts/run_agent_replay.py
```

阶段 6 的数据库命令需要先配置 `MIGRATION_AGENT_DATABASE_URL`，本机使用被 Git 忽略的 `backend/.env`（模板见 `backend/.env.example`）：

```powershell
uv run --locked --env-file .env alembic upgrade head
uv run --locked --env-file .env alembic check
uv run --locked --env-file .env python scripts/setup_checkpointer.py
uv run --locked pytest tests/test_storage.py tests/test_migrations.py
uv run --locked --env-file .env pytest tests/test_storage_postgres.py tests/test_checkpointer.py
```

前端位于 `frontend/`，使用 React 19 + TypeScript + Vite + Ant Design + 本地 Monaco：

```powershell
cd frontend
npm install
npm run lint
npm run typecheck
npm run test
npm run build
npm run test:e2e
```

E2E 使用系统 Chrome/Edge（可通过 `PLAYWRIGHT_BROWSER_PATH` 覆盖），不需要下载 Playwright Chromium；`playwright.config.ts` 自动启动确定性后端 `backend/scripts/frontend_e2e_server.py`（端口 8765）和 Vite（端口 5173）。本地开发可先运行确定性后端再 `npm run dev`（`VITE_API_TARGET=http://127.0.0.1:8765`），或连接真实 API。完整说明见 `frontend/README.md` 与 `docs/阶段7/前端与端到端交互.md`。

Agent 持久化流程（`agent run` 默认停在 `awaiting_confirmation`，退出码 3）：

```powershell
uv run --locked --env-file .env migration-agent agent run <source> --acceptance <contract> --target-project <target>
uv run --locked --env-file .env migration-agent agent status <run_id> --preflight
uv run --locked --env-file .env migration-agent agent confirm <run_id>
uv run --locked --env-file .env migration-agent agent confirm <run_id> --reject
uv run --locked --env-file .env migration-agent agent resume <run_id>
```

`confirm` 批准路径和 `resume` 需要 `DEEPSEEK_API_KEY`；`--reject` 和 `status` 不需要。`agent run --yes` 会在同一进程内自动批准并 resume。

API 服务与 Celery worker（本地 Redis broker，Windows 必须 `--pool=solo`）：

```powershell
# 本地 Redis：仅监听 127.0.0.1:6379，maxmemory-policy 为 noeviction；redis-cli ping 应返回 PONG
redis-server

# API：只需要数据库与 Redis 配置，不需要模型密钥
uv run --locked --env-file .env uvicorn migration_agent.api.app:app --host 127.0.0.1 --port 8000

# worker：需要 MIGRATION_AGENT_DATABASE_URL、MIGRATION_AGENT_REDIS_URL 和 DEEPSEEK_API_KEY
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app worker --pool=solo --loglevel=info -Q migration.start,migration.resume,migration.maintenance

# 定期对账（单独进程；每 60s 投递一次 reconcile_runs）
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app beat --loglevel=info

# 观察任务与队列
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app inspect active
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app inspect reserved
redis-cli keys 'migration_agent:*'
```

API 与 worker 必须加载同一个 `backend/.env`；`MIGRATION_AGENT_REDIS_URL` 未设置时 API 退回 `NullDispatcher`（任务停在 `queued`）。Redis 只做 broker，队列键带 `migration_agent:` 前缀，不要对本机 Redis 执行 `FLUSHALL`；集成测试使用 `MIGRATION_AGENT_TEST_REDIS_URL`（建议独立 DB index `/15`），未设置时跳过。本地没有 Docker CLI，本地 worker 只支持 `validation_mode=host`，docker 模式仍只在 Ubuntu VM 上验证。完整说明见[阶段 6 文档](docs/阶段6/持久化与任务模型.md)的“重新划分后的第 3～4 步”。

配置 `DEEPSEEK_API_KEY` 后可继续运行真实模型检查：

```powershell
uv run --locked python scripts/smoke_deepseek.py
uv run --locked python scripts/run_agent_sample.py --yes
```

项目源码、测试、依赖锁文件和阶段文档纳入 Git 版本管理；虚拟环境、缓存、运行产物和本地配置由 `.gitignore` 排除。`inspect-repo` 可以检查已有提交的本地仓库，详细用法见阶段 2 文档。
