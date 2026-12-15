# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目定位

面向 Python 仓库的依赖升级与迁移 Agent 平台，第一项任务是 Pydantic V1 → V2。项目包含只读静态分析、按预算和范围选择上下文、有界文件/补丁/验证工具、独立验收隔离，以及 DeepSeek + LangGraph 的单任务 Agent。

八个阶段的计划和当前范围以 `docs/阶段计划与待确认事项.md` 为准；不要在本文推断阶段完成状态。fastapi-pagination 真实仓库的 8 项契约已通过端到端迁移，Docker 模式回放也已在 Ubuntu worker 上通过；阶段 6 已完成持久化与任务模型、interrupt、跨进程服务、preflight 对账、FastAPI 契约层、服务边界拆分、Celery/Redis 调度与 worker 可靠性、心跳租约、幂等恢复、对账重排、trace 入库、协作式取消和 6.5 故障注入验收；阶段 7 已完成 React/TypeScript 前端（任务列表/创建/详情/审查）、SSE 事件时间线、计划确认/取消/恢复、Monaco Diff 审查与补丁导出、7 项 Playwright E2E 与 375/768/1280/1440 视觉验收。阶段 6 与阶段 7 均已全部完成，下一步进入阶段 8，完成状态以阶段文档为准。

## 常用命令

所有 Python 命令从 `backend/` 执行。

```powershell
uv sync --locked
uv run --locked migration-agent --help
uv run --locked pytest
uv run --locked pytest tests/test_agent.py -q
uv run --locked pytest tests/test_agent.py::test_agent_plans_patches_and_verifies -q
uv run --locked ruff check src tests scripts migrations
uv run --locked ruff format --check src tests scripts migrations
uv run --locked --env-file .env alembic upgrade head
uv run --locked --env-file .env alembic current
uv run --locked --env-file .env alembic check
uv run --locked --env-file .env python scripts/setup_checkpointer.py
uv run --locked --env-file .env uvicorn migration_agent.api.app:app --host 127.0.0.1 --port 8000
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app worker --pool=solo --loglevel=info -Q migration.start,migration.resume,migration.maintenance
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app beat --loglevel=info
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app inspect active
uv run --locked --env-file .env celery -A migration_agent.worker.celery_app inspect reserved
uv run --locked --env-file .env python scripts/run_fault_injection.py
```

数据库命令需要 `MIGRATION_AGENT_DATABASE_URL`；本机从被 Git 忽略的 `backend/.env` 加载，模板为 `backend/.env.example`。PostgreSQL 集成测试使用 `MIGRATION_AGENT_TEST_DATABASE_URL`，未设置时跳过；Redis 集成测试使用 `MIGRATION_AGENT_TEST_REDIS_URL`（建议独立 DB index `/15`），未设置时跳过。本地 Redis（`E:\App\Redis`）只监听 `127.0.0.1:6379`，`redis-server` 启动，`redis-cli ping` 应返回 `PONG`；队列键带 `migration_agent:` 前缀，不要对本机 Redis 执行 `FLUSHALL`。API 与 worker 必须加载同一个 `backend/.env`；API 不需要模型密钥，worker 需要 `DEEPSEEK_API_KEY`。Windows 本地 worker 必须用 `--pool=solo`（solo 下 `--concurrency` 无效，单任务串行）；本地没有 Docker CLI，本地 worker 只支持 `validation_mode=host`，docker 模式仍只在 Ubuntu VM 上验证。

CLI 入口和常用流程：

```powershell
uv run --locked migration-agent analyze-pydantic <source>
uv run --locked migration-agent select-context <source> --scope "pkg/**" --max-files 20 --max-bytes 80000
uv run --locked migration-agent tool list <task-root>
uv run --locked migration-agent task create <source> <workspace> --scope-include "pkg/**" --core-file "pkg/api.py"
uv run --locked --env-file .env migration-agent agent run <source> --acceptance <contract> --target-project <target>
uv run --locked --env-file .env migration-agent agent status <run_id> --preflight
uv run --locked --env-file .env migration-agent agent confirm <run_id>
uv run --locked --env-file .env migration-agent agent confirm <run_id> --reject
uv run --locked --env-file .env migration-agent agent resume <run_id>
```

`agent run` 默认停在 `awaiting_confirmation`（退出码 3），`--yes` 在同一进程内自动批准并 resume；批准/恢复需要 `DEEPSEEK_API_KEY`，`--reject` 和 `status` 不需要。

脚本：

```powershell
uv run --locked python scripts/run_sample_workflow.py          # host 样例完整流程
uv run --locked python scripts/run_agent_replay.py             # 脚本化模型 + 真实 target 契约，不需要密钥
uv run --locked python scripts/smoke_deepseek.py               # 需要 DEEPSEEK_API_KEY
uv run --locked python scripts/run_agent_sample.py --yes       # 真实模型，需要 DEEPSEEK_API_KEY
uv run --locked python scripts/package_vm_bundle.py            # 生成 Linux worker 部署包
```

模型默认 `deepseek-flash`，通过 `DEEPSEEK_API_KEY` 配置密钥，可用 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_TIMEOUT`、`DEEPSEEK_MAX_RETRIES` 覆盖。SDK 默认重试 3 次，不要把密钥写入仓库或文档。

Docker 验证只能在有 Docker Engine 的 Linux worker 上运行；Windows 本机没有 Docker CLI。镜像为 `migration-agent-runner:py312`，`--mode docker` 作用于样例流程和 Agent replay。

前端命令从 `frontend/` 执行（Node 24 / npm 11）：`npm run dev`、`npm run lint`（oxlint）、`npm run typecheck`（`tsc -b`）、`npm run test`（Vitest）、`npm run build`、`npm run test:e2e`（Playwright）。E2E 使用系统 Chrome/Edge（`PLAYWRIGHT_BROWSER_PATH` 可覆盖，不下载 Chromium），`playwright.config.ts` 自动启动 `backend/scripts/frontend_e2e_server.py`（8765）和 Vite（5173，`VITE_API_TARGET=http://127.0.0.1:8765`）。截图验收记录在 `docs/阶段7/截图/`。

## 架构

### 只读分析与上下文

- `analysis.py`：AST 提取 Pydantic V1 候选、位置、规则和不确定性，不导入或修改源码。
- `source_index.py`：解析本地导入、模型继承、调用证据和测试关联。
- `reference_index.py`：规则到固定 Pydantic 2.10 文档章节的索引。
- `context.py`：按文件数/字节预算读取上下文；支持 `scope` 过滤和 `core_files` 强制优先级，核心文件缺失、越界或超预算会报错。
- `repository.py`：读取固定 Git 提交和工作区状态。

### 任务副本与有界工具

`tools.py` 是工具层核心，所有面向调用方的操作返回统一的 `ToolResult`（`tool`、`ok`、`data`、`error`、`schema_version`），错误码稳定，例如 `path_escape`、`patch_mismatch`、`path_out_of_scope`、`test_infrastructure_change`。

- `create_task_workspace` 复制完整源仓库（跳过 `.git`、虚拟环境、缓存、构建目录和链接），初始化 Git，并把 `copy_mode`、`source_commit`、`scope`、`core_files` 写入 `task.json`。
- 文件工具只接受任务副本根目录内的 POSIX 相对路径；拒绝 `..`、绝对路径、符号链接和 junction。
- `scope.py` 定义 `TaskScope`；`read_file`、`search_text`、`list_files`、`apply_patch`、`replace_text` 读取 `task.json` 的 scope。写入越界直接拒绝；读取/search 默认也限制在 scope 内。
- `apply_patch` 使用统一 diff，先验证所有文件再原子写入；`replace_text` 做精确文本替换，默认要求唯一匹配，支持 `replace_all`，原子写入并保留文件模式。
- 测试基础设施路径（`conftest.py`、`pytest.ini`、`pytest.py`、`tox.ini`、`setup.cfg`、`sitecustomize.py`、`usercustomize.py`）既不能补丁也不能文本替换。
- `read_file` 以字符 `offset` 分页，`max_bytes` 是本次返回内容的编码字节预算；单文件读取上限 20,000,000 字节，多字节字符不会被截断。
- `FileSnapshot` 支持 `to_dict`/`from_dict`、`save_snapshot`/`load_snapshot`：base64 内容、SHA-256 校验、路径逃逸和大小限制；`run_agent` 会写入 `artifacts/initial-snapshot.json`。
- `run_validation` 用参数数组启动命令，并在 host 子进程中剥离 `DEEPSEEK_`、`MIGRATION_AGENT_` 前缀和常见密钥后缀；reader join 有 10 秒超时。`run_docker_validation` 增加网络禁用、只读挂载、内存/CPU/pids 限制、非 root 和容器清理。

### 持久化与任务状态

`storage/` 是阶段 6 的任务事实来源和事务性仓储；已由 `AgentService`、LangGraph checkpointer、worker 和 API 使用：

- `state.py`：`TaskStatus`、`RunStatus`、合法迁移表、活动 run 状态和终态判断；非法迁移抛 `InvalidTransitionError`。
- `models.py`：`tasks`、`runs`、`events`、`artifacts` 四张表；`tasks.run_config` 保存非密钥运行配置；`runs.recovery_attempts`/`recovery_not_before` 记录重排次数与退避；`events.dedup_key` + `uq_events_run_dedup` 防止 trace 投影重复；活动 run 由部分唯一索引 `uq_runs_active_task` 约束，PostgreSQL 使用 JSONB，SQLite 使用 JSON。
- `database.py`：只接受 `postgresql+psycopg://` 和 SQLite URL；从 `MIGRATION_AGENT_DATABASE_URL` 读取，SQLite 自动启用外键。
- `repository.py`：`TaskRepository` 用比较并交换（CAS）更新 run 状态，并在同一事务内更新 task 状态和追加事件；包含认领租约、心跳、确认后重排队、租约过期中断、取消、产物登记和 `record_artifact_file()`。第 4 步新增：`set_run_start_checkpoint`/`mark_awaiting_confirmation`/`finish_run` 接收 `worker_id` 时校验所有权与租约（`run_not_owned`/`lease_expired`）；`release_run` 按 worker_id CAS 把 running 放回 queued；`requeue_run` 记录恢复次数和退避；`fail_interrupted_run` 处理重试耗尽/不可恢复；`append_trace_event` 幂等投影 trace 事件；`list_runs_by_status` 供对账使用。`create_run` 可保存 `start_checkpoint`；`cancel_task` 的 task 状态 CAS 失败会抛 `ConflictError`，整体回滚 run 更新和事件，不留下部分提交。
- `migrations/versions/0002_run_config.py`：给 `tasks` 增加 `run_config` JSON 列；`0003_run_recovery.py`：给 `runs` 增加 `recovery_attempts`/`recovery_not_before`，给 `events` 增加 `dedup_key` 与唯一索引；SQLite 升降级与 PostgreSQL 应用均已通过。
- `migrations/` 与 `alembic.ini`：Alembic 管理业务表结构；不要在应用启动时自动建表。

修改 storage 错误码（如 `active_run_exists`、`invalid_transition`、`task_status_conflict`、`run_not_owned`、`lease_expired`）、状态迁移或表字段时，同步更新 `tests/test_storage.py`、`tests/test_storage_postgres.py`、`tests/test_migrations.py` 和 `docs/阶段6/持久化与任务模型.md`。

### 独立验收

`agent/validation.py::run_acceptance` 是验收独立性的关键：

- 外部契约、空 `pytest.ini` 和启动包装器放在任务副本的随机 `.agent_acceptance_*` 子目录；
- 运行前临时移出仓库中的 conftest/pytest/tox/setup/sitecustomize 等文件，结束后恢复，并记录 `stripped_infrastructure`；
- 使用 `-c <acceptance>/pytest.ini` 和 `--confcutdir`，避免加载仓库根配置；
- 包装器先导入 pytest，再把任务仓库加入 `sys.path`，防止仓库用 `pytest.py` 等模块劫持测试框架；
- 契约必须在任务副本之外登记，修改验收逻辑时要保留这些测试。

### Agent

`agent/` 目录：

- `model.py`：DeepSeek OpenAI 兼容客户端，返回内容、tool calls、usage 和 `finish_reason`；SDK 默认 3 次重试，可由 `DEEPSEEK_MAX_RETRIES` 覆盖。
- `budget.py`：模型/工具调用、修复轮数、token、时间、执行轮数、计划尝试、工具失败和上下文字符上限；`BudgetTracker.from_snapshot` 可恢复中断前的计数、token 和已用时间；停止原因稳定。
- `trace.py`：事件轨迹，导出 `agent-trace.json`；`TraceRecorder.load` 恢复已有 trace，`set_sink` 支持把事件按递增序号投影到 `events`，写入使用临时文件原子替换。
- `toolbox.py`：模型工具 JSON Schema 和分派（`list_files`、`read_file`、`search_text`、`replace_text`、`apply_patch`、`run_tests`、`generate_diff`、`create_checkpoint`）。
- `control.py`：`RunStopped`（协作停止原因 `cancelled`/`lease_lost`）与可重试数据库异常判定 `is_retryable_database_error`。
- `lease.py`：`LeaseHeartbeat` 后台线程按租约约 1/3 周期续租，失败设置 lost 标志。
- `graph.py`：LangGraph `plan → confirm → execute → verify → finalize`；`AgentDependencies.stop_check` 在节点边界、模型调用前后和工具执行前触发协作式停止；`confirm` 节点使用 `interrupt(..., response_schema=ConfirmationDecision)`，`ConfirmationDecision` 是严格 Pydantic 模型（`approved: bool`、额外字段拒绝），schema 会出现在 `Interrupt.response_schema` 和 preflight/status 的 `graph.response_schema`；`build_graph` 可注入 checkpointer，未注入时使用 `InMemorySaver`；计划阶段只提供 `submit_plan`，执行阶段才提供编辑工具；验收失败可在修复轮内回到 `execute`；`finish_reason=length` 会为每个 `tool_call_id` 回 `output_truncated` 工具消息而不执行调用。
- `checkpointer.py`：`postgres_dsn()`、`open_postgres_checkpointer()` 和 `setup_postgres_checkpointer()`；连接生命周期覆盖整个 `graph.invoke`，表由 `PostgresSaver.setup()` 管理。
- `service.py`：`AgentService.prepare_start/execute_start/request_confirmation/request_resume/execute_resume/start/confirm/resume/status/preflight_resume/reconcile_expired_leases/recover_interrupted_runs`；`prepare_start` 只落库，`execute_start` 作为 worker 入口 claim、启动心跳、创建工作区（或复用已记录的 `start_checkpoint`/清理半成品）并写入 `start_checkpoint` 后执行到 `awaiting_confirmation`；`request_confirmation` 只预检与 `record_confirmation`，`request_resume` 对 `queued` run 预检或直接返回 `start`/`resume` 动作，对 `interrupted` run 复用 `_recovery_decision`、设置恢复次数后重排（不等待退避），终态/运行中/待确认返回 `run_not_resumable`；`execute_resume` 作为 worker 入口恢复同一 `thread_id`；`start`/`confirm` 是同步兼容包装。confirm 后从 `run_config`、初始 snapshot、trace、budget 和 `start_checkpoint` 重建依赖，用同一 `thread_id` 执行 `Command(resume=...)`；图快照停在其它未完成节点时 `graph.invoke(None, config)` 续跑，已完成时直接收尾，不重复调用模型；**resume 不得重新 `create_task_workspace`**。claim 后的可重试数据库异常释放回 queued 后 re-raise，业务错误由 `_fail_run` 写 failed；`_finalize` 的状态落库错误纳入释放保护。`preflight_resume` 只读检查 DB 终态、图 `next`/interrupt、workspace/start checkpoint、初始 artifacts 和 plan；`confirm`/`resume` 在状态迁移前强制预检，DB plan 缺失时用 `set_run_plan` 回填；`resume` 的图检查为 `graph_resume`（有 checkpoint 即可，不再要求仍在确认 interrupt）。`_trace_for_run` 合并 trace 文件与已投影事件，并在投影查询成功时幂等回填 trace 文件中缺失的序号。`reconcile_expired_leases` 保持只标记 `interrupted`；`recover_interrupted_runs` 做过期中断、按 `start_checkpoint`/图快照选择 start/resume、退避与重试上限并返回待投递动作。真实 DeepSeek 的 CLI run → 新进程 status --preflight → 新进程 confirm 已于 2026-12-14 通过（9 次模型调用、9 次工具调用、50,637 tokens）。
- `runner.py`：保留进程内 `run_agent` 入口，供脚本和回归测试使用；创建任务、分析上下文、构造 prompt、注入模型/验收、保存 `agent-result.json`、`agent.diff`、轨迹和初始 snapshot；`run_config_payload()` 生成不含密钥的持久化配置；`run_agent` 在 `__interrupt__` 时默认用 `confirm` 回调自动 resume，`stop_at_confirmation=True` 时返回 `awaiting_confirmation` 而不 resume；结果包含 `thread_id` 和 `start_checkpoint`；任务范围、核心文件和 source commit 也写入 `task.json`。
- `cli.py`：`migration-agent agent run/confirm/resume/status` 和 `task`/`tool` 命令；`agent run` 使用 DB-backed `AgentService`，`agent status --preflight` 输出只读对账摘要。`--preflight` 会新建 saver 连接并编译图，是诊断路径，不适合轮询。

系统提示要求：小改动优先 `replace_text`，多 hunk 才用 `apply_patch`；不要重复读取已提供的文件；不得向源码添加调试代码、打印语句、自检或临时测试脚手架；验收契约就是完成标准。

### API 契约层

`api/` 是阶段 6 重新划分后第 1 步新增的 FastAPI 薄层：

- `app.py`：`create_app()` 工厂、异常处理器和模块级 `app`；导入时不连接数据库。
- `routes.py`：`POST /tasks`、`GET /tasks/{task_id}`、`GET /runs/{run_id}`、`GET /runs/{run_id}/status?preflight=`、`GET /runs/{run_id}/events?after_id=`、`GET /runs/{run_id}/events/stream`（SSE）、`GET /runs/{run_id}/artifacts`、`GET /runs/{run_id}/artifacts/{kind}`、`POST /runs/{run_id}/resume`、`POST /runs/{run_id}/confirm`、`POST /runs/{run_id}/cancel`。
- `schemas.py`：显式 Pydantic 请求/响应模型；响应不直接返回 ORM 对象。`BudgetRequest`/`TaskCreateRequest` 对调用次数、token、秒数、上下文文件/字节设置上下界，`image` 校验字符集并受 `MIGRATION_AGENT_ALLOWED_IMAGES` 白名单约束。
- `errors.py`：统一错误体 `{"error": {"code", "message"}}`，状态冲突类错误映射 409，内部详情只写日志。
- `deps.py`：普通 `def` 路由/依赖由 FastAPI 放入线程池；数据库引擎和惰性 `AgentService` 用锁双重检查创建，lifespan 释放框架创建的引擎和 service；`import migration_agent.api.app` 不连接数据库。
- `service_adapter.py`：路由只经它调用 `AgentService` / `TaskRepository` 既有方法；`POST /tasks` 落库并投递 start 任务，返回 202/`queued`；`confirm` 批准时预检 + `record_confirmation` + 投递 resume，返回 202/`queued`，拒绝返回 200/`plan_rejected`；`POST /runs/{run_id}/resume` 调用 `request_resume` 后按返回的 `start`/`resume` 动作投递，返回 202/`queued`，其他状态返回 409 `run_not_resumable`。派发抛错时补偿取消 queued run/task 并返回 503 `dispatch_failed`；`workspace_root` 位于源仓库内返回 422 `invalid_request`。
- `agent/service.py` 的 worker 入口为 `execute_start(run_id)` / `execute_resume(run_id)`；工作区由 `execute_start` 创建并写入初始 `start_checkpoint`；`start`/`confirm` 保留为同步兼容包装供 CLI 使用。
- `agent/dispatcher.py` 定义 `JobDispatcher`（`enqueue_start` / `enqueue_resume`）和默认 `NullDispatcher`（只记日志）；第 3 步在 `worker/dispatcher.py` 实现 `CeleryDispatcher`，`api/deps.py::get_dispatcher` 按 `MIGRATION_AGENT_REDIS_URL` 选择，未配置时退回 `NullDispatcher`。
- `security.py`：未设置 `MIGRATION_AGENT_API_TOKEN` 时只允许 loopback 客户端（非 loopback 返回 403），并拒绝代理头或非本机 `Host`（403 `proxy_access_requires_token`）；设置后按 `Authorization: Bearer <token>` 校验。全局 HTTP 中间件同时保护 `/docs`、`/openapi.json`、`/redoc`。`MIGRATION_AGENT_ALLOWED_ROOTS`（`os.pathsep` 分隔）限制路径根目录；`MIGRATION_AGENT_ALLOWED_IMAGES`（逗号分隔）限制镜像；`MIGRATION_AGENT_CORS_ORIGINS`（逗号分隔显式 origin，禁止 `*`）启用 CORS，未设置时不添加 `CORSMiddleware`（开发期推荐 Vite proxy 同源转发）；CORS 中间件位于鉴权中间件外层以处理预检和错误响应头。API 请求体不接受 `base_url`，模型端点只由服务端/worker 环境变量配置。

当前边界：`/events` 同时返回仓储事件和投影的 trace 事件（`dedup_key=trace:<seq>`）；`/events/stream` 提供 SSE（`id=<events.id>`、`Last-Event-ID` 优先于 `after_id`、空闲 heartbeat、在 `succeeded`/`failed`/`cancelled`/`interrupted` 且推完剩余事件后关闭，`poll_interval` 下限 0.25s，同步查询在 threadpool 中执行），全局鉴权中间件同样保护，前端应使用 `fetch` 流式读取以携带 `Authorization` header（原生 `EventSource` 不能设置请求头，且 `interrupted` 后需按 `Last-Event-ID` 重连）；`cancel` 是任务级，worker 在节点/模型/工具边界协作式观察取消，阻塞中的模型或验证调用需返回后才停止；`lease_lost` 的旧 worker 不写共享产物；`preflight_resume` 对 `queued` 且无 `start_checkpoint` 的 run 返回 `required_action="start"`、`resumable=false`、`errors=[]`；运行详情包含 `recovery_attempts`/`recovery_not_before`；API 默认按单用户本机使用设计，对外暴露前必须配置鉴权、路径白名单、镜像白名单与显式 CORS/反向代理。

### Worker 与 Celery/Redis 调度

`worker/` 是阶段 6 重新划分后第 3 步新增的调度执行层：

- `celery_app.py`：`create_celery_app()` 工厂、`get_celery_app()` 缓存、`redis_url_from_env()`、`build_celery_config()`；常量 `QUEUE_START="migration.start"`、`QUEUE_RESUME="migration.resume"`、`QUEUE_MAINTENANCE="migration.maintenance"`、任务名 `migration_agent.worker.tasks.execute_start` / `execute_resume` / `reconcile_runs`；模块级 `app` 通过 `__getattr__` 懒加载供 `celery -A migration_agent.worker.celery_app` 使用。配置固定 `task_serializer/accept_content=json`、`task_acks_late=True`、`worker_prefetch_multiplier=1`、`task_reject_on_worker_lost=True`、`broker_connection_retry_on_startup=True`、`broker_connection_timeout=4`、`broker_transport_options.socket_connect_timeout=4`/`socket_timeout=10`、`visibility_timeout=7200`、`global_keyprefix="migration_agent:"`、`task_publish_retry_policy={"max_retries":1,"interval_max":0.5}`、`result_backend=None`、`task_ignore_result=True`、`task_always_eager=False`、`task_routes` 指向三个队列、`beat_schedule` 每 60s 调度 `reconcile_runs`，不设 `task_time_limit`；创建 app 不连接 Redis/数据库。
- `tasks.py`：两个执行 `shared_task` 只接收 `run_id: str`，日志带 `kind/run_id/task_id/retries/status/claimed`；返回精简字段（`run_id`/`task_id`/`thread_id`/`status`/`claimed`/`stop_reason`）；对基础设施错误（与 `agent/control.py::DB_RETRYABLE_ERRORS` 共享的 SQLAlchemy/psycopg `OperationalError`/`InterfaceError`，以及 redis 的 `ConnectionError`/`TimeoutError`）做最多 3 次指数退避重试（上限 60s、jitter）；不重试 `IntegrityError`/`ProgrammingError` 等非瞬态数据库错误；业务错误与 `claimed=False` 不重试。claim 后的 `try` 覆盖 `get_task`/`_trace_for_run`/配置预算加载/工作区恢复/`_finalize`，其中可重试数据库错误由服务释放回 queued 后 re-raise 交给 Celery 重试；所有权/租约冲突（`run_not_owned`/`lease_expired`/`run_state_conflict` 及状态迁移冲突）按 `lease_lost` 返回 `claimed=False` 且不写共享产物/事件；`_fail_run` 在写入 trace/summary/artifacts 前后均校验所有权，避免旧 worker 写共享产物/事件；非重试业务错误由 `_fail_run` 写 failed。`reconcile_runs` 调用 `recover_interrupted_runs`，用当前 app 的 `CeleryDispatcher` 重投 start/resume；重投失败时写 `reconcile_dispatch_failed` 并补偿取消 queued run/task。
- `runtime.py`：每进程一个数据库引擎和 `AgentService`（`get_service()` 按 pid 懒创建、锁保护），`worker_process_init` 重置（保留注入的测试/故障注入工厂以支持进程级实验），`worker_shutdown`/`worker_process_shutdown` 调用 `dispose_runtime`（清除缓存的 service 和 `_service_factory`）；`AgentService` 不传 `checkpointer_url`，由 `postgres_dsn()` 从 `MIGRATION_AGENT_DATABASE_URL` 推导；`configure_service_factory()` 仅供测试注入。
- `dispatcher.py`：`CeleryDispatcher` 实现 `JobDispatcher`，`apply_async(args=[run_id], task_id="start:<run_id>" / "resume:<run_id>", queue=..., retry=False)`；消息里只有 `run_id`，不含路径、配置或模型对象。`task_id` 仅用于日志关联与排查，Celery 在无 result backend 时不按 task_id 去重，幂等依赖数据库 CAS；`retry=False` 跳过发布层重试，但连接建立仍受 `socket_connect_timeout=4s` 约束（Windows 连接拒绝实测约 6s、连接超时约 4s），失败后走 503 补偿。
- `api/deps.py::get_dispatcher`：配置了 `MIGRATION_AGENT_REDIS_URL` 返回 `CeleryDispatcher`，否则返回 `NullDispatcher`；worker 模块在首次请求时惰性导入，`import migration_agent.api.app` 不导入 Celery/worker、不连接 Redis/数据库。`create_app(dispatcher=...)` 注入、`NullDispatcher`、CLI 同步包装均保留。
- 投递失败补偿仍由 `service_adapter._enqueue_or_cancel` 负责（取消 queued run/task 并返回 503 `dispatch_failed`）；补偿取消失败只记日志，无 outbox。`_fail_run` 会容忍 `finish_run`/`get_task`/`_record_artifacts` 的数据库失败，不再抛二次异常；claim 前基础设施重试耗尽后消息被 ack、run 可能停在 queued；claim 后的可重试数据库错误（含 `get_task`/`_trace_for_run`/`_finalize`）释放回 queued 并由 Celery 重试或租约对账接管；陈旧 worker 遇所有权冲突只返回 `lease_lost`、不写共享产物。
- 6.5 故障注入：`AgentState.workspace_checkpoint` 在图节点返回前记录工作区 Git commit（`execute_node` 包装器提交，失败即抛错不推进不一致状态，`verify_node` 成功后同步更新）；恢复入口按 checkpoint 对齐工作区（含 `--untracked-files=all` 检查，必要时 `restore_checkpoint` 并记 `workspace_restored`），保证“工具已改文件但 checkpoint 未写”时重放在干净工作区上。测试 `tests/test_fault_injection.py` 覆盖工具执行前/工具生效后状态写入前/状态写入后三类中断及新文件/验证 checkpoint 场景；`scripts/fault_worker.py` + `scripts/run_fault_injection.py` 用真实 worker 子进程崩溃 + 租约过期 + 对账恢复做进程级实验，结果写入项目根目录 `docs/阶段6/故障注入验收结果.json`，脱敏日志与验收摘要归档到 `docs/阶段6/故障注入证据/`。实验用故障钩子只在 scripts 中，生产代码不含。复核修复包括所有权竞态、未跟踪文件、trace 显式序号合并、心跳停止超时、reconcile 投递失败补偿，以及 PostgresSaver 下 `next=()` 但 `tasks` 非空的 pending writes 续跑判定。
- 已知限制：outbox / 事务消息尚未实现，reconcile 投递失败会记录事件并补偿取消 queued run/task；`visibility_timeout=7200s` 仅作为 unacked 消息重投后备，DB 恢复依赖心跳 + 每 60s 对账；Windows solo pool 下 `task_reject_on_worker_lost` 不生效；不做跨机器路径映射（worker 与 API 必须同机、路径本地可见）；本地 worker 不支持 docker 模式；Windows solo pool 下 Redis 重启后 worker 能重连，但日志会有一条 kombu Gossip `AttributeError` 噪声；取消为协作式，阻塞中的模型/验证调用需返回后才停止；未复跑真实 Celery beat + Windows solo worker 的第 4 步链路。

### 前端与端到端交互

`frontend/` 是阶段 7 的独立 Vite + React 19 + TypeScript 应用，Ant Design 通过 `src/theme.ts` 配置主题，设计 token 在 `src/styles/tokens.css`：

- 路由与页面：`App.tsx` 注册 `/tasks`（`TaskListPage`）、`/tasks/new`（`TaskCreatePage`，`?from=` 预填）、`/tasks/:taskId`（`TaskDetailPage`）、`/tasks/:taskId/review`（`ReviewPage`）；`layout/AppLayout.tsx` 提供页头、导航与 `TokenSettings`。
- API：`src/api/client.ts` 统一错误体（兼容旧 `detail`）、`sessionStorage` Bearer token；`endpoints.ts` 封装所有 REST/产物下载；`events.ts` 使用 `fetch` SSE 解析、`Last-Event-ID` 游标、事件补取与退避重连，`succeeded/failed/cancelled/interrupted` 为流终态不重连。
- 状态与动作：`hooks/useTaskDetail.ts` 驱动详情加载、150ms 防抖刷新、5 秒轮询兜底、终态事件回填、单一动作锁（确认/拒绝/取消/恢复）；`components/CancelRunModal.tsx` 为受控取消确认弹窗；失败 run 提供 `/tasks/new?from=` 预填入口。
- Diff：`utils/diff.ts` 解析 unified diff 并按文件应用 hunk 重建左右两侧（单文件失败仅该文件回退原始 patch）；`components/DiffViewer.tsx` 使用本地打包 `monaco-editor`（`src/monaco.ts`）与自定义 `migration-paper` 中性浅色主题（`src/monacoTheme.ts`），支持并排/内联、未更改区域折叠、`diffWordWrap`，≤920px 默认内联。
- 响应式与可访问性：任务表格 1280+ 正常显示，≤1024px 改用 `TaskListMobile` 堆叠记录；页面统一 `:focus-visible` 2px 墨绿外环；无内联 style/`!important`/新增 UI 图标依赖。
- 测试：Vitest + Testing Library 覆盖 API/SSE/Diff/页面/组件；Playwright E2E 使用真实 FastAPI + SQLite + InMemorySaver + 脚本化模型 + 真实 host 验收（`e2e/support.ts`），`create-run` helper 只经脚本访问仓储构造 queued/interrupted run。
- 说明文档：`docs/阶段7/前端与端到端交互.md` 与 `frontend/README.md`。

### 环境与评测资产

- 后端 Agent 环境是 `backend/.venv`（Python 3.12.15，含 openai/langgraph）。
- 迁移验证使用独立的 target 环境 `backend/benchmarks/pydantic-v2/environments/target`（pydantic 2.10.6、fastapi 0.103.2、pytest 9.2.0）。不要在 backend venv 里运行 target 契约。
- 样例源和行为契约在 `backend/benchmarks/pydantic-v2/source` 与 `.../acceptance/test_sample_contract.py`。
- fastapi-pagination 固定提交为 `9c47b84e2af9dcca70c349e7567808d7ea5fc9c6`，契约是 `.../acceptance/test_pagination_contract.py`。历史源码归档在 `backend/.cache/sources/`，本地实验副本可能在 `backend/work/pagination-source`（被 gitignore；不存在时从归档重建）。
- 任务产物位于 `work/agent-tasks/` 和 `artifacts/`，均为忽略目录。验收记录和阶段说明在 `docs/`。

## 必须保持的边界

- 源仓库只读；所有写入只能发生在 `task create` 创建的副本中。
- FastAPI 契约层是薄层：业务逻辑只经 `service_adapter.py` 调用既有 `AgentService` / `TaskRepository`；同步 `def` 路由/依赖由 FastAPI 线程池执行；API 请求不执行模型，worker 入口负责工作区创建与图运行；API 默认本机使用，对外暴露前必须配置 `MIGRATION_AGENT_API_TOKEN`、`MIGRATION_AGENT_ALLOWED_ROOTS`，并按需配置 `MIGRATION_AGENT_ALLOWED_IMAGES` 与显式 `MIGRATION_AGENT_CORS_ORIGINS`（禁止通配符），请求体不接受 `base_url`。
- 路径和 scope 检查在工具层强制执行，不能只靠 prompt。
- 验收契约独立于被验收代码；不要简化隔离包装器、`-c`/`--confcutdir` 或 conftest 剥离逻辑。
- 修改 `ToolResult` 错误码、`task.json` 字段、Agent 停止原因时同步更新测试和阶段文档。
- `source_unchanged` 哈希源目录所有常规文件（排除 `.git`、虚拟环境、缓存、`work`、`artifacts` 等）；不可读文件会记录并使结果保守为 false。
- 数据库凭据只通过 `MIGRATION_AGENT_DATABASE_URL` 注入；`backend/.env` 已被忽略，`backend/.env.example` 只保留占位符。业务表结构由 Alembic 管理，不在应用启动时自动执行迁移；LangGraph checkpointer 表由 `PostgresSaver.setup()` 管理，`migrations/env.py` 必须继续排除这些表。host 验证子进程会剥离 `MIGRATION_AGENT_` 前缀，数据库连接串不得传给被验证仓库的测试进程。
- Celery 消息只传 `run_id`，不传路径、配置、密钥或模型对象；worker 从数据库重建任务，不复制 API 鉴权逻辑；不配置 result backend，状态只查数据库；`task_always_eager` 只允许出现在测试中。worker 必须通过心跳续租，状态写入传入认领的 `worker_id`；`running→queued` 释放、完成/暂停/失败都必须按所有权 CAS；trace 事件投影使用 `trace:<seq>` 去重；取消只能在协作边界停止，旧 worker 检测到 `lease_lost` 不得写共享产物。Redis 只做本地 broker（`127.0.0.1`、`migration_agent:` 前缀），不得对本机 Redis 执行 `FLUSHALL`，集成测试只用独立 DB index 与唯一前缀并清理自己的键；Redis 是信任边界的一部分。不要删除历史 E2E 任务 `5d02131c-dbb2-4c18-a4b0-f85989acaf98` 及其关联数据。
- `execute_node` 返回前必须把工作区提交为 Git commit 并写入 `workspace_checkpoint`（`verify_node` 成功 checkpoint 也同步更新）；恢复时用 `--untracked-files=all` 检查并先对齐工作区到 checkpoint 版本（含清理新建未跟踪文件），再继续图执行，不能让“工具已改文件、图状态未写”的脏工作区直接重放工具。
- `AgentService.resume` 必须以 DB run/`thread_id`、初始 snapshot、trace、budget 和同一工作区恢复，不能重新创建任务副本；拒绝计划后图停在 interrupt，数据库 run 状态是权威，不能把图快照停在 `confirm` 当作可恢复信号。
- `preflight_resume` 必须保持只读：先对 DB 终态短路，再检查图/工作区/plan；不在 preflight 中 claim、requeue 或改 plan；`reconcile_expired_leases` 只标记 `interrupted`，自动重排由 `recover_interrupted_runs` / `reconcile_runs` 负责；HTTP `POST /runs/{run_id}/resume` 只在 `request_resume` 中处理 `queued`/`interrupted`，不得绕过确认 interrupt 自动批准计划。
- 前端不新增模型密钥/base_url 字段；Token 仅存 `sessionStorage`；SSE 必须用 `fetch` 携带 Bearer 与 `Last-Event-ID`；Monaco 使用本地 workers 与 `migration-paper` 主题，不引入 CDN 字体/图标或新 UI 库；单文件保持 ≤300 行，样式走 token/类名，不使用内联 style、`!important` 或魔法数字。
- 不在仓库、文档或提交信息中写入密钥；`.env*`、`work/`、`artifacts/`、缓存和虚拟环境已忽略。
- 当前 `uv.lock` 由本机 `UV_DEFAULT_INDEX` 解析为清华镜像（`pyproject.toml` 不写入 `[[tool.uv.index]]`；每次 `uv add` 后检查是否被写回，若出现需删除并运行 `uv lock --check`）；公开 GitHub 前按 `docs/环境与模型配置记录.md` 的清单用公网 PyPI 重新锁定。

## 文档入口

- `docs/阶段计划与待确认事项.md`：阶段范围、验收和学习检查的权威来源。
- `docs/阶段7/前端与端到端交互.md`：前端页面、设计语言、SSE/动作锁/Diff 实现、E2E 与视觉验收结果和已知局限；截图在 `docs/阶段7/截图/`；`frontend/README.md` 为前端命令说明。
- `docs/阶段6/持久化与任务模型.md`：任务/运行/事件/产物表、状态机、CAS 事务、租约、Alembic 迁移、LangGraph interrupt/checkpointer、2B 恢复持久化、2C 跨进程 AgentService/CLI、2D preflight 对账、FastAPI 契约层、第 2 步服务边界拆分、第 3 步 Celery/Redis 调度和第 4 步心跳/恢复/trace 入库/协作取消。
- `docs/阶段5/单任务Agent完整流程.md`：Agent 设计、真实运行、验收隔离、范围、工具和已知局限。
- `docs/阶段5/阶段5第一步验收结果.json`：确定性回放、DeepSeek 运行、人工接管、预算和真实仓库诊断。
- `docs/阶段4/`：工具接口、任务副本、Docker 验收和部署记录。
- `docs/阶段3/`：分析、跨文件索引、文档索引和上下文预算。
- `docs/阶段2/`：可复现基线和迁移实验报告。
