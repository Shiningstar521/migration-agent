# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目定位

面向 Python 仓库的依赖升级与迁移 Agent 平台，第一项任务是 Pydantic V1 → V2。项目包含只读静态分析、按预算和范围选择上下文、有界文件/补丁/验证工具、独立验收隔离，以及 DeepSeek + LangGraph 的单任务 Agent。

八个阶段的计划和当前范围以 `docs/阶段计划与待确认事项.md` 为准；不要在本文推断阶段完成状态。fastapi-pagination 真实仓库的 8 项契约已通过端到端迁移，Docker 模式回放已在 Ubuntu VM 历史阶段通过（最终版本未重新做 Ubuntu Docker 验收）；阶段 6 已完成持久化与任务模型、interrupt、跨进程服务、preflight 对账、FastAPI 契约层、服务边界拆分、Celery/Redis 调度与 worker 可靠性、心跳租约、幂等恢复、对账重排、trace 入库、协作式取消和 6.5 故障注入验收；阶段 7 已完成 React/TypeScript 前端（任务列表/创建/详情/审查）、SSE 事件时间线、计划确认/取消/恢复、Monaco Diff 审查与补丁导出、7 项 Playwright E2E 与 375/768/1280/1440 视觉验收。阶段 6 与阶段 7 均已全部完成；随后按全量改版实施方案（v1.6）完成 P0–P3 全量改版：后端新增模型设置（Alembic `0004_model_settings`）、任务草稿与暂停/继续（`0005_drafts_and_pause`）、对话消息（`0006_chat_messages`）与审查汇总接口；前端基于页面原型重建（原型目录已在改版完成后移除，保留在 Git 历史；真实 API/SSE/对话流、响应式三栏与窄屏抽屉、本地 Monaco Diff、模型设置、草稿编辑/删除、暂停/继续、结果审查覆盖层/全页、旧路由重定向），并完成单测、24 项 Playwright E2E、375/768/1024/1280/1440 深浅主题视觉验收与文档更新。改版 P0–P3 已完成；阶段 8 已完成固定任务集扩充与评测（`sample`/`ledger`/`catalog`/`pagination`，`scripts/run_evaluation.py` 对比直接升级、`bump-pydantic`、一次性模型与完整 Agent，独立验收通过率 0/4、1/4、8/12、12/12）、真实 PostgreSQL + Redis + Celery + API + 前端部署业务流验收、11 张表逻辑备份与临时 schema 恢复校验、演示脚本与部署文档（`docs/阶段8/`）。完成状态以阶段文档为准。

## 常用命令

所有 Python 命令从 `backend/` 执行。

```powershell
uv sync --locked
uv run --locked migration-agent --help
uv run --locked pytest
uv run --locked pytest tests/test_agent.py -q
uv run --locked pytest tests/test_agent.py::test_agent_plans_patches_and_verifies -q
uv run --locked ruff check
uv run --locked ruff format --check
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

数据库命令需要 `MIGRATION_AGENT_DATABASE_URL`；本机从被 Git 忽略的 `backend/.env` 加载，模板为 `backend/.env.example`。PostgreSQL 集成测试使用 `MIGRATION_AGENT_TEST_DATABASE_URL`，未设置时跳过；Redis 集成测试使用 `MIGRATION_AGENT_TEST_REDIS_URL`（建议独立 DB index `/15`），未设置时跳过。本地 Redis（`<LOCAL_REDIS_DIR>`）只监听 `127.0.0.1:6379`，`redis-server` 启动，`redis-cli ping` 应返回 `PONG`；队列键带 `migration_agent:` 前缀，不要对本机 Redis 执行 `FLUSHALL`。API 与 worker 必须加载同一个 `backend/.env`；API 不需要模型密钥，worker 需要 `DEEPSEEK_API_KEY`。Windows 本地 worker 必须用 `--pool=solo`（solo 下 `--concurrency` 无效，单任务串行）；本地没有 Docker CLI，本地 worker 只支持 `validation_mode=host`；Docker 模式设计支持（validation_mode=docker），已在 Ubuntu VM 历史阶段验证；最终版本未重新做 Ubuntu Docker 验收。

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
uv run --locked --env-file .env python scripts/run_evaluation.py --repeats 3  # 阶段8固定任务评测（真实模型）
uv run --locked python scripts/run_evaluation.py --methods direct_upgrade,codemod  # 确定性基线/转换工具
uv run --locked python scripts/summarize_evaluation.py artifacts/evaluation/<run_id>/report.json
uv run --locked --env-file .env python scripts/backup_restore_check.py --output-dir work/backups/stage8  # PostgreSQL 备份恢复校验
```

模型默认 `deepseek-flash`，通过 `DEEPSEEK_API_KEY` 配置密钥，可用 `DEEPSEEK_MODEL`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_TIMEOUT`、`DEEPSEEK_MAX_RETRIES` 覆盖。SDK 默认重试 3 次，不要把密钥写入仓库或文档。

Docker 验证只能在有 Docker Engine 的 Linux worker 上运行；Windows 本机没有 Docker CLI。镜像为 `migration-agent-runner:py312`，`--mode docker` 作用于样例流程和 Agent replay。

前端命令从 `frontend/` 执行（本机实测 Node 22.23.4 / npm 11，Vite 8 与 React Router 8 要求 Node ≥20.19 或 ≥22.12）：`npm run dev`、`npm run lint`（oxlint）、`npm run typecheck`（`tsc --noEmit`）、`npm run test`（Vitest，41 files / 227 tests；2026-12-17 全量运行结果，以 CI 为准）、`npm run build`、`npm run test:e2e`（Playwright，24 tests；2026-12-17 复跑 24 passed，flow 8 已通过，以 CI 为准）。E2E 使用系统 Chrome/Edge（`PLAYWRIGHT_BROWSER_PATH` 可覆盖，不下载 Chromium），`playwright.config.ts` 自动启动 `backend/scripts/frontend_e2e_server.py`（8765）和 Vite（5173，`VITE_API_TARGET=http://127.0.0.1:8765`）。改版视觉验收截图在 `docs/改版说明/截图/`（38 张：30 张浅色 375/768/1024/1280/1440 × 6 页面 + 8 张深色 1280/1440 × 4 页面），可用 `CAPTURE_SCREENSHOTS=1 npx playwright test e2e/visual.spec.ts` 重新生成；`docs/阶段7/截图/` 仅保留为改版前历史。

## 架构

### 只读分析与上下文

- `analysis.py`：AST 提取 Pydantic V1 候选、位置、规则和不确定性，不导入或修改源码。
- `source_index.py`：解析本地导入、模型继承、调用证据和测试关联。
- `reference_index.py`：规则到固定 Pydantic 2.10 文档章节的索引。
- `context.py`：按文件数/字节预算读取上下文（`MAX_FILES_LIMIT=100`、`MAX_BYTES_LIMIT=1_000_000`，API/前端校验与之一致）；支持 `scope` 过滤和 `core_files` 强制优先级，核心文件缺失、越界或超预算会报错。
- `api/fs_browser.py`：只读目录浏览/原生选择指纹反查；未设置 `MIGRATION_AGENT_ALLOWED_ROOTS` 时 `/fs/browse` 与 `/fs/resolve-native` 默认限制在用户 home，过滤点目录并默认隐藏点文件，拒绝符号链接/Windows junction 与越界解析结果。
- `repository.py`：读取固定 Git 提交和工作区状态。

### 任务副本与有界工具

`tools.py` 是工具层核心，所有面向调用方的操作返回统一的 `ToolResult`（`tool`、`ok`、`data`、`error`、`schema_version`），错误码稳定，例如 `path_escape`、`patch_mismatch`、`path_out_of_scope`、`test_infrastructure_change`、`invalid_task_scope`、`workspace_exists`；`task.json` 损坏或 scope 非法时工具层 fail-closed 返回 `invalid_task_scope`，不会静默放开范围限制。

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
- `models.py`：`tasks`、`runs`、`events`、`artifacts`、`app_settings`、`chat_messages` 六张表；`tasks.run_config` 保存非密钥运行配置，`tasks.title`/`description` 保存展示标题与说明（0005 回填）；`runs.recovery_attempts`/`recovery_not_before` 记录重排次数与退避，`runs.pause_requested`/`pause_requested_at` 记录暂停请求；`events.dedup_key` + `uq_events_run_dedup` 防止 trace 投影重复；`app_settings` 单行保存页面模型覆盖（`provider`/`base_url`/`model`/`api_key`/`timeout_seconds`/`max_retries`）；`chat_messages` 保存任务对话与 metadata（ORM 字段 `message_metadata` 映射为 `metadata`）；活动 run 由部分唯一索引 `uq_runs_active_task` 约束，PostgreSQL 使用 JSONB，SQLite 使用 JSON。
- `database.py`：只接受 `postgresql+psycopg://` 和 SQLite URL；从 `MIGRATION_AGENT_DATABASE_URL` 读取，SQLite 自动启用外键。
- `repository.py`：`TaskRepository` 用比较并交换（CAS）更新 run 状态，并在同一事务内更新 task 状态和追加事件；包含认领租约、心跳、确认后重排队、租约过期中断、取消、产物登记和 `record_artifact_file()`。第 4 步新增：`set_run_start_checkpoint`/`mark_awaiting_confirmation`/`finish_run` 接收 `worker_id` 时校验所有权与租约（`run_not_owned`/`lease_expired`）；`release_run` 按 worker_id CAS 把 running 放回 queued；`requeue_run` 记录恢复次数和退避；`fail_interrupted_run` 处理重试耗尽/不可恢复；`append_trace_event` 幂等投影 trace 事件；`list_runs_by_status` 供对账使用。`create_run` 可保存 `start_checkpoint`；`cancel_task` 的 task 状态 CAS 失败会抛 `ConflictError`，整体回滚 run 更新和事件，不留下部分提交。改版新增：草稿 `_editable_draft_in_session`/`is_editable_draft`/`update_draft`/`delete_draft`（可编辑草稿 = 任务 `pending` 且不存在非 `cancelled` run）；模型设置 `get_app_settings`/`upsert_app_settings`/`delete_app_settings`；暂停 `request_pause`/`mark_paused`/`requeue_paused`/`revert_paused_resume`（暂停请求幂等、清理 `pause_requested`、失败回退 paused 并写 `run_resume_dispatch_failed`）；`create_chat_message`/`list_chat_messages`（升序分页与 `has_more`）；`list_recent_events`（对话上下文取最近 30 条事件）；`mark_paused` 在 CAS 前停心跳、失败不写共享产物/事件。
- `migrations/versions/0002_run_config.py`：给 `tasks` 增加 `run_config` JSON 列；`0003_run_recovery.py`：给 `runs` 增加 `recovery_attempts`/`recovery_not_before`，给 `events` 增加 `dedup_key` 与唯一索引；`0004_model_settings.py`：新增单行 `app_settings` 表；`0005_drafts_and_pause.py`：`tasks.title`/`description` 回填，新增 `paused` 状态、索引与 `runs.pause_requested`/`pause_requested_at`；`0006_chat_messages.py`：新增 `chat_messages` 表。SQLite 升降级与 PostgreSQL 应用均已通过，`alembic upgrade head` 当前为 `0006_chat_messages (head)`。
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

- `model.py`：DeepSeek OpenAI 兼容客户端，返回内容、tool calls、usage 和 `finish_reason`；SDK 默认 3 次重试，可由 `DEEPSEEK_MAX_RETRIES` 覆盖；`OpenAICompatibleChatModel.stream_chat` 用于对话流，开启 `stream_options.include_usage`，服务端不支持时自动降级，并在退出时关闭底层流。
- `model_settings.py`：模型设置逐字段解析（数据库页面覆盖值 > 环境变量 > 内置默认值）；`resolve_model_config`、`validate_override_fields`、`validate_provider`/`validate_base_url`（仅 https，本机 localhost/127.0.0.1/::1 可用 http，禁止凭据/查询/片段）、`mask_api_key`（页面保存值显示前 3 位与末 4 位，环境变量来源固定 `****`）、`test_model_connection`（最小请求、5 秒超时、禁用重定向、稳定 reason：`invalid_key`/`model_not_found`/`unreachable`/`timeout`/`invalid_url`，错误脱敏不回显 Key）。
- `chat.py`、`chat_context.py`、`chat_guide.py`：任务对话 Agent；`ChatService.begin` 校验任务与模型配置、进程内按任务加锁（409 `chat_busy`）、读取最近 20 条历史（字符上限 24,000）、构造任务/最新 run/最近 30 条事件摘要与静态使用指南上下文；`ChatSession.iter_events` 产出 `user_message`/`delta`/`done`/`error` SSE 事件，超时（`MIGRATION_AGENT_CHAT_TIMEOUT`，默认 120s）、模型错误或客户端断开时保存已生成内容并标记 `metadata.aborted`（`client_closed`/`chat_timeout`/`chat_error`），`release` 释放锁；`MIGRATION_AGENT_CHAT_MODEL` 可覆盖对话模型，`MIGRATION_AGENT_CHAT_MAX_TOKENS` 默认 1024，`stream_options` 降级见 `model.py`。
- `diff_stats.py`：解析 unified diff 输出按文件增删统计；跟踪 hunk 行数，正确处理 `---`/`+++` 开头的内容行、新增/删除/重命名/二进制/无换行；与前端共用 `tests/fixtures/diff_stats_cases.json` 单份 fixture。
- `budget.py`：模型/工具调用、修复轮数、token、时间、执行轮数、计划尝试、工具失败和上下文字符上限；默认档 40 模型调用 / 80 工具调用 / 25 修复轮 / 1_300_000 token / 900s，`max_repeated_calls=3`；`-1` 表示不限（`0` 仍为立即停止）；`BudgetTracker.from_snapshot` 可恢复中断前的计数、token 和已用时间（无 persisted usage 时不用首尾时间跨停顿估算 elapsed）；停止原因稳定。
- `trace.py`：事件轨迹，导出 `agent-trace.json`；`TraceRecorder.load` 恢复已有 trace，`set_sink` 支持把事件按递增序号投影到 `events`，写入使用临时文件原子替换。
- `toolbox.py`：模型工具 JSON Schema 和分派（`list_files`、`read_file`、`search_text`、`replace_text`、`apply_patch`、`run_tests`、`generate_diff`、`create_checkpoint`）。
- `control.py`：`RunStopped`（协作停止原因 `cancelled`/`lease_lost`）与可重试数据库异常判定 `is_retryable_database_error`。
- `lease.py`：`LeaseHeartbeat` 后台线程按租约约 1/3 周期续租，失败设置 lost 标志。
- `graph.py`：LangGraph `plan → confirm → execute → verify → finalize`；上下文无损压缩 `_shrink_messages` 用可重读占位符替换旧工具结果（`context_trimmed`）；循环检测 `LOOP_TRACKED_TOOLS` 为 `read_file`/`list_files`/`search_text`/`run_tests`，连续重复同一调用触发 `tool_loop`/`tool_loop_limit`；`AgentDependencies.stop_check` 在节点边界、模型调用前后和工具执行前触发协作式停止；`confirm` 节点使用 `interrupt(..., response_schema=ConfirmationDecision)`，`ConfirmationDecision` 是严格 Pydantic 模型（`approved: bool`、额外字段拒绝），schema 会出现在 `Interrupt.response_schema` 和 preflight/status 的 `graph.response_schema`；`build_graph` 可注入 checkpointer，未注入时使用 `InMemorySaver`；计划阶段只提供 `submit_plan`，执行阶段才提供编辑工具；验收失败可在修复轮内回到 `execute`；`finish_reason=length` 会为每个 `tool_call_id` 回 `output_truncated` 工具消息而不执行调用。
- `checkpointer.py`：`postgres_dsn()`、`open_postgres_checkpointer()` 和 `setup_postgres_checkpointer()`；连接生命周期覆盖整个 `graph.invoke`，表由 `PostgresSaver.setup()` 管理。
- `service.py`：`AgentService.prepare_start/execute_start/request_confirmation/request_resume/execute_resume/start/confirm/resume/status/preflight_resume/reconcile_expired_leases/recover_interrupted_runs`；`prepare_start` 只落库，`execute_start` 作为 worker 入口 claim、启动心跳、创建工作区（或复用已记录的 `start_checkpoint`/清理半成品）并写入 `start_checkpoint` 后执行到 `awaiting_confirmation`；`request_confirmation` 只预检与 `record_confirmation`，`request_resume` 对 `queued` run 预检或直接返回 `start`/`resume` 动作，对 `paused` run 走 `_pause_resume_decision` 独立预检并 `requeue_paused`（投递失败回退 paused），对 `interrupted` run 复用 `_recovery_decision`、设置恢复次数后重排（不等待退避），终态/运行中/待确认返回 `run_not_resumable`；`execute_resume` 作为 worker 入口恢复同一 `thread_id`；`start`/`confirm` 是同步兼容包装。confirm 后从 `run_config`、初始 snapshot、trace、budget 和 `start_checkpoint` 重建依赖，用同一 `thread_id` 执行 `Command(resume=...)`；图快照停在其它未完成节点时 `graph.invoke(None, config)` 续跑，已完成时直接收尾，不重复调用模型；**resume 不得重新 `create_task_workspace`**。claim 后的可重试数据库异常释放回 queued 后 re-raise，业务错误由 `_fail_run` 写 failed；`_finalize` 的状态落库错误纳入释放保护。`preflight_resume` 只读检查 DB 终态、图 `next`/interrupt、workspace/start checkpoint、初始 artifacts 和 plan；`confirm`/`resume` 在状态迁移前强制预检，DB plan 缺失时用 `set_run_plan` 回填；`resume` 的图检查为 `graph_resume`（有 checkpoint 即可，不再要求仍在确认 interrupt）。`_trace_for_run` 合并 trace 文件与已投影事件，并在投影查询成功时幂等回填 trace 文件中缺失的序号。`reconcile_expired_leases` 保持只标记 `interrupted`；`recover_interrupted_runs` 做过期中断、按 `start_checkpoint`/图快照选择 start/resume、退避与重试上限并返回待投递动作，`reconcile_runs` 按 `recovery_not_before` 剩余时间以 Celery `countdown` 延迟投递。真实 DeepSeek 的 CLI run → 新进程 status --preflight → 新进程 confirm 已于 2026-12-14 通过（9 次模型调用、9 次工具调用、50,637 tokens）。
- `service.py` 改版增量（P1）：`start_draft` 校验可编辑草稿、source 目录与 acceptance 文件存在（缺失 422 `invalid_request`）与模型配置后创建首个 run（`task_already_started`/`model_not_configured`）；`request_resume` 同时处理 `queued`/`paused`/`interrupted`（paused 用 `_pause_resume_decision` 独立检查 start_checkpoint/workspace/task.json/initial-snapshot/source-fingerprint/checkpoint 一致性并给出 `required_action`，不调用 `_recovery_decision`；缺项时保持 paused 并返回 `preflight_failed`；queued approved 分支也校验 `model_configured`）；`preflight_resume` 的 `paused_recoverable` 检查记录 `action`/`reason`，interrupted 分支复用 `_recovery_decision`，`required_action` 统一为 `start`/`resume`/`failed`/`exhausted`；paused 恢复不入 `_finalize`、保留预算计数/token/已用时间、暂停期间不计时间预算；`status()` 返回运行 `attempt`，`_live_usage` 通过 SQL 按 `run_id`/`type` 聚合事件（不依赖最近 1000 条事件）；`_restore_budget` 无 persisted usage 时不再用首尾时间跨停顿估算 elapsed；`_finalize` 历史兼容：`status_override="awaiting_confirmation"` 仍写 `run_paused`（表示等待人工确认）。worker 未配置模型时以通用中文提示失败；`POST /tasks` 为兼容旧入口不校验模型，草稿启动/计划确认/queued approved 恢复未配置返回 409 `model_not_configured`。
- `runner.py`：保留进程内 `run_agent` 入口，供脚本和回归测试使用；创建任务、分析上下文、构造 prompt、注入模型/验收、保存 `agent-result.json`、`agent.diff`、轨迹和初始 snapshot；`run_config_payload()` 生成不含密钥的持久化配置；`run_agent` 在 `__interrupt__` 时默认用 `confirm` 回调自动 resume，`stop_at_confirmation=True` 时返回 `awaiting_confirmation` 而不 resume；结果包含 `thread_id` 和 `start_checkpoint`；任务范围、核心文件和 source commit 也写入 `task.json`。
- `cli.py`：`migration-agent agent run/confirm/resume/status` 和 `task`/`tool` 命令；`agent run` 使用 DB-backed `AgentService`，`agent status --preflight` 输出只读对账摘要。`--preflight` 会新建 saver 连接并编译图，是诊断路径，不适合轮询。

系统提示要求：小改动优先 `replace_text`，多 hunk 才用 `apply_patch`；不要重复读取已提供的文件；不得向源码添加调试代码、打印语句、自检或临时测试脚手架；验收契约就是完成标准。

### API 契约层

`api/` 是阶段 6 重新划分后第 1 步新增的 FastAPI 薄层：

- `app.py`：`create_app()` 工厂、异常处理器和模块级 `app`；导入时不连接数据库。
- `routes.py`：`POST /tasks`（兼容旧入口）、`POST /tasks/drafts`、`PATCH/DELETE /tasks/{task_id}`、`POST /tasks/{task_id}/start`、`GET /tasks`、`GET /tasks/{task_id}`、`GET /fs/browse`、`POST /fs/resolve-native`、`GET /runs/{run_id}`、`GET /runs/{run_id}/status?preflight=`、`GET /runs/{run_id}/events?after_id=`、`GET /runs/{run_id}/events/stream`（SSE）、`GET /runs/{run_id}/artifacts`、`GET /runs/{run_id}/artifacts/{kind}`、`POST /runs/{run_id}/resume`、`POST /runs/{run_id}/confirm`、`POST /runs/{run_id}/budget-topup`、`POST /runs/{run_id}/pause`（幂等，新建 202 / 已存在 200）、`POST /runs/{run_id}/cancel`、`GET /runs/{run_id}/review`、`GET/PUT/DELETE /settings/model`、`POST /settings/model/test`、`GET/POST /tasks/{task_id}/messages`（POST 为 SSE 对话流）。
- `schemas.py`：显式 Pydantic 请求/响应模型；响应不直接返回 ORM 对象。`BudgetRequest`/`TaskCreateRequest` 对调用次数、token、秒数、上下文文件/字节设置上下界（文件 100、字节 1_000_000，且 `max_context_bytes <= budget.max_context_chars` 返回 422），`image` 校验字符集并受 `MIGRATION_AGENT_ALLOWED_IMAGES` 白名单约束；`TaskDraftCreateRequest`/`TaskDraftUpdateRequest`（PATCH 部分字段）、`BudgetTopupRequest`、`DirectoryBrowseResponse`、`NativePickResolveRequest/Response`、`ModelSettingsUpdateRequest`（`extra="forbid"`，省略或 null 字段保持原值；空字符串按校验失败返回 422）、`ModelSettingsResponse`（只返回 `api_key_hint`）、`ModelTestResponse`、`ChatMessageRequest`（去除首尾空白后 1–4000 字符）、`ChatMessageListResponse`（升序分页 + `has_more`）、`ReviewSummaryResponse`、`PauseResponse`；`RunDetail`/`RunListItem` 包含 `attempt`。
- `errors.py`：统一错误体 `{"error": {"code", "message"}}`，状态冲突类错误映射 409，内部详情只写日志；错误码含 `task_not_editable`/`task_not_deletable`/`task_already_started`/`model_not_configured`/`chat_busy`（409）、`chat_unavailable`（503）、`model_test_failed`（400，`error.detail.reason` 为稳定原因码）。
- `deps.py`：普通 `def` 路由/依赖由 FastAPI 放入线程池；数据库引擎和惰性 `AgentService` 用锁双重检查创建，lifespan 释放框架创建的引擎和 service；`import migration_agent.api.app` 不连接数据库。
- `service_adapter.py`：路由只经它调用 `AgentService` / `TaskRepository` 既有方法；`POST /tasks` 落库并投递 start 任务，返回 202/`queued`（兼容例外：不校验模型配置，未配置时 worker 以 `DEEPSEEK_API_KEY is not set` 失败）；草稿创建/PATCH 不校验模型，`start` 未配置返回 409 `model_not_configured`；`confirm` 批准时预检 + `record_confirmation` + 投递 resume，返回 202/`queued`，拒绝返回 200/`plan_rejected`；`POST /runs/{run_id}/resume` 调用 `request_resume` 后按返回的 `start`/`resume` 动作投递，返回 202/`queued`，paused 恢复投递失败补偿回退 paused 并写 `run_resume_dispatch_failed`，其他状态返回 409 `run_not_resumable`；`GET /settings/model` 返回解析后的有效配置与掩码，`PUT` 只写入提交且非 null 字段并校验，`DELETE` 清除页面覆盖，`test` 用提交值覆盖当前解析值后探测；`GET /tasks/{id}/messages` 返回分页，`POST` 先 `ChatService.begin`（503/409 在用户消息落库前失败）再返回 StreamingResponse SSE，后台任务释放会话锁；`GET /runs/{id}/review` 用 `optional_artifact_path` 容忍缺失产物（200 空统计，路径逃逸仍 400），统计来自共享 `parse_diff_stats`。派发抛错时补偿取消 queued run/task 并返回 503 `dispatch_failed`；`workspace_root` 位于源仓库内返回 422 `invalid_request`。
- `agent/service.py` 的 worker 入口为 `execute_start(run_id)` / `execute_resume(run_id)`；工作区由 `execute_start` 创建并写入初始 `start_checkpoint`；`start`/`confirm` 保留为同步兼容包装供 CLI 使用。
- `agent/dispatcher.py` 定义 `JobDispatcher`（`enqueue_start` / `enqueue_resume`，均可选 `countdown` 延迟投递）和默认 `NullDispatcher`（只记日志）；第 3 步在 `worker/dispatcher.py` 实现 `CeleryDispatcher`，`api/deps.py::get_dispatcher` 按 `MIGRATION_AGENT_REDIS_URL` 选择，未配置时退回 `NullDispatcher`。
- `security.py`：未设置 `MIGRATION_AGENT_API_TOKEN` 时只允许 loopback 客户端（非 loopback 返回 403），并拒绝代理头或非本机 `Host`（403 `proxy_access_requires_token`）；设置后按 `Authorization: Bearer <token>` 校验。全局 HTTP 中间件同时保护 `/docs`、`/openapi.json`、`/redoc`。`MIGRATION_AGENT_ALLOWED_ROOTS`（`os.pathsep` 分隔）限制路径根目录（未设置时任务路径不做限制，但 `/fs/browse`、`/fs/resolve-native` 默认限制在用户 home）；`MIGRATION_AGENT_ALLOWED_IMAGES`（逗号分隔）限制镜像；`MIGRATION_AGENT_CORS_ORIGINS`（逗号分隔显式 origin，禁止 `*`）启用 CORS，未设置时不添加 `CORSMiddleware`（开发期推荐 Vite proxy 同源转发）；CORS 中间件位于鉴权中间件外层以处理预检和错误响应头。任务创建与运行配置请求体不接受 `base_url`；模型地址只能由服务端/worker 环境变量或 `/settings/model` 页面设置（服务端校验并持久化到 `app_settings`）决定。

当前边界：`/events` 同时返回仓储事件和投影的 trace 事件（`dedup_key=trace:<seq>`）；`/events/stream` 提供 SSE（`id=<events.id>`、`Last-Event-ID` 优先于 `after_id`、空闲 heartbeat、在 `succeeded`/`failed`/`cancelled`/`interrupted` 且推完剩余事件后关闭，`poll_interval` 下限 0.25s，同步查询在 threadpool 中执行），全局鉴权中间件同样保护，前端应使用 `fetch` 流式读取以携带 `Authorization` header（原生 `EventSource` 不能设置请求头，且 `interrupted` 后需按 `Last-Event-ID` 重连）；`cancel` 是任务级，worker 在节点/模型/工具边界协作式观察取消，阻塞中的模型或验证调用需返回后才停止；`lease_lost` 的旧 worker 不写共享产物；`preflight_resume` 对 `queued` 且无 `start_checkpoint` 的 run 返回 `required_action="start"`、`resumable=false`、`errors=[]`；运行详情包含 `attempt`/`recovery_attempts`/`recovery_not_before`；`paused` 运行由 `POST /runs/{run_id}/pause` 请求协作暂停、`POST /runs/{run_id}/resume` 恢复，`preflight_resume` 对 paused 使用 `_pause_resume_decision` 并以 `paused_recoverable` 暴露 `action`/`reason`；API 默认按单用户本机使用设计，对外暴露前必须配置鉴权、路径白名单、镜像白名单与显式 CORS/反向代理。

### Worker 与 Celery/Redis 调度

`worker/` 是阶段 6 重新划分后第 3 步新增的调度执行层：

- `celery_app.py`：`create_celery_app()` 工厂、`get_celery_app()` 缓存、`redis_url_from_env()`、`build_celery_config()`；常量 `QUEUE_START="migration.start"`、`QUEUE_RESUME="migration.resume"`、`QUEUE_MAINTENANCE="migration.maintenance"`、任务名 `migration_agent.worker.tasks.execute_start` / `execute_resume` / `reconcile_runs`；模块级 `app` 通过 `__getattr__` 懒加载供 `celery -A migration_agent.worker.celery_app` 使用。配置固定 `task_serializer/accept_content=json`、`task_acks_late=True`、`worker_prefetch_multiplier=1`、`task_reject_on_worker_lost=True`、`broker_connection_retry_on_startup=True`、`broker_connection_timeout=4`、`broker_transport_options.socket_connect_timeout=4`/`socket_timeout=10`、`visibility_timeout=7200`、`global_keyprefix="migration_agent:"`、`task_publish_retry_policy={"max_retries":1,"interval_max":0.5}`、`result_backend=None`、`task_ignore_result=True`、`task_always_eager=False`、`task_routes` 指向三个队列、`beat_schedule` 每 60s 调度 `reconcile_runs`，不设 `task_time_limit`；创建 app 不连接 Redis/数据库。
- `tasks.py`：两个执行 `shared_task` 只接收 `run_id: str`，日志记录真实 DB `task_id` 并单独保留 Celery `request_id`；返回精简字段（`run_id`/`task_id`/`thread_id`/`status`/`claimed`/`stop_reason`）；对基础设施错误（与 `agent/control.py::DB_RETRYABLE_ERRORS` 共享的 SQLAlchemy/psycopg `OperationalError`/`InterfaceError`，以及 redis 的 `ConnectionError`/`TimeoutError`）做最多 3 次指数退避重试（上限 60s、jitter）；不重试 `IntegrityError`/`ProgrammingError` 等非瞬态数据库错误；业务错误与 `claimed=False` 不重试。worker 领取执行前调用 `validate_allowed_task`，`_execute_claimed_resume` 还要求 `confirmation == "approved"` 且 `confirmed_at` 存在。claim 后的 `try` 覆盖 `get_task`/`_trace_for_run`/配置预算加载/工作区恢复/`_finalize`，其中可重试数据库错误由服务释放回 queued 后 re-raise 交给 Celery 重试；所有权/租约冲突（`run_not_owned`/`lease_expired`/`run_state_conflict` 及状态迁移冲突）按 `lease_lost` 返回 `claimed=False` 且不写共享产物/事件；`_fail_run` 在写入 trace/summary/artifacts 前后均校验所有权，避免旧 worker 写共享产物/事件；非重试业务错误由 `_fail_run` 写 failed。`reconcile_runs` 调用 `recover_interrupted_runs`，用当前 app 的 `CeleryDispatcher` 按 `recovery_not_before` 剩余退避时间 `countdown` 延迟重投 start/resume；重投瞬时 broker 故障（redis/kombu OperationalError/ConnectionError/TimeoutError）只记录 `reconcile_dispatch_failed`（`transient=true`）并保留 queued run，不取消任务；永久失败写事件并补偿取消 queued run/task。
- `runtime.py`：每进程一个数据库引擎和 `AgentService`（`get_service()` 按 pid 懒创建、锁保护），`worker_process_init` 重置（保留注入的测试/故障注入工厂以支持进程级实验），`worker_shutdown`/`worker_process_shutdown` 调用 `dispose_runtime`（清除缓存的 service 和 `_service_factory`）；`AgentService` 不传 `checkpointer_url`，由 `postgres_dsn()` 从 `MIGRATION_AGENT_DATABASE_URL` 推导；`configure_service_factory()` 仅供测试注入。
- `dispatcher.py`：`CeleryDispatcher` 实现 `JobDispatcher`，`apply_async(args=[run_id], task_id="start:<run_id>" / "resume:<run_id>", queue=..., retry=False)`；消息里只有 `run_id`，不含路径、配置或模型对象。`task_id` 仅用于日志关联与排查，Celery 在无 result backend 时不按 task_id 去重，幂等依赖数据库 CAS；`retry=False` 跳过发布层重试，但连接建立仍受 `socket_connect_timeout=4s` 约束（Windows 连接拒绝实测约 6s、连接超时约 4s），失败后走 503 补偿。
- `api/deps.py::get_dispatcher`：配置了 `MIGRATION_AGENT_REDIS_URL` 返回 `CeleryDispatcher`，否则返回 `NullDispatcher`；worker 模块在首次请求时惰性导入，`import migration_agent.api.app` 不导入 Celery/worker、不连接 Redis/数据库。`create_app(dispatcher=...)` 注入、`NullDispatcher`、CLI 同步包装均保留。
- 投递失败补偿仍由 `service_adapter._enqueue_or_cancel` 负责（取消 queued run/task 并返回 503 `dispatch_failed`）；补偿取消失败只记日志，无 outbox。`_fail_run` 会容忍 `finish_run`/`get_task`/`_record_artifacts` 的数据库失败，不再抛二次异常；claim 前基础设施重试耗尽后消息被 ack、run 可能停在 queued；claim 后的可重试数据库错误（含 `get_task`/`_trace_for_run`/`_finalize`）释放回 queued 并由 Celery 重试或租约对账接管；陈旧 worker 遇所有权冲突只返回 `lease_lost`、不写共享产物。
- 6.5 故障注入：`AgentState.workspace_checkpoint` 在图节点返回前记录工作区 Git commit（`execute_node` 包装器提交，失败即抛错不推进不一致状态，`verify_node` 成功后同步更新）；恢复入口按 checkpoint 对齐工作区（含 `--untracked-files=all` 检查，必要时 `restore_checkpoint` 并记 `workspace_restored`），保证“工具已改文件但 checkpoint 未写”时重放在干净工作区上。测试 `tests/test_fault_injection.py` 覆盖工具执行前/工具生效后状态写入前/状态写入后三类中断及新文件/验证 checkpoint 场景；`scripts/fault_worker.py` + `scripts/run_fault_injection.py` 用真实 worker 子进程崩溃 + 租约过期 + 对账恢复做进程级实验，结果写入项目根目录 `docs/阶段6/故障注入验收结果.json`，脱敏日志与验收摘要归档到 `docs/阶段6/故障注入证据/`。实验用故障钩子只在 scripts 中，生产代码不含。复核修复包括所有权竞态、未跟踪文件、trace 显式序号合并、心跳停止超时、reconcile 投递失败补偿，以及 PostgresSaver 下 `next=()` 但 `tasks` 非空的 pending writes 续跑判定。
- 已知限制：outbox / 事务消息尚未实现，reconcile 投递失败会记录事件并补偿取消 queued run/task；`visibility_timeout=7200s` 仅作为 unacked 消息重投后备，DB 恢复依赖心跳 + 每 60s 对账；Windows solo pool 下 `task_reject_on_worker_lost` 不生效；不做跨机器路径映射（worker 与 API 必须同机、路径本地可见）；本地 worker 不支持 docker 模式；Windows solo pool 下 Redis 重启后 worker 能重连，但日志会有一条 kombu Gossip `AttributeError` 噪声；取消为协作式，阻塞中的模型/验证调用需返回后才停止；未复跑真实 Celery beat + Windows solo worker 的第 4 步链路。

### 前端与端到端交互

`frontend/` 是改版 P0–P3 基于页面原型重建的独立 Vite 8 + React 19 + TypeScript 应用（原型目录已移除并保留在 Git 历史；旧 Ant Design 前端已删除），真实接入 FastAPI/SSE/对话流：

- 技术栈：React 19、TypeScript、Vite 8、React Router 8、Tailwind CSS v4（`@tailwindcss/vite`）、Radix Dialog/DropdownMenu/Collapsible/Tooltip 原语 + 自定义 `components/ui/*` 包装、lucide-react、本地打包 Monaco（`@monaco-editor/react` + `monaco-editor`，`src/monaco.ts` 与 `src/monacoTheme.ts` 的 `migration-paper`/`migration-paper-dark` 主题，随外观切换）；不加载外部字体/CDN，不引入其他 UI 库。
- 路由与页面：`App.tsx` 注册 `/`（Landing，不请求模型设置）、`/app`（Welcome）、`/app/settings/model`（`ModelSettingsPage`）、`/app/tasks/new`（新建草稿，`?from=&retryReason=` 预填）、`/app/tasks/:taskId/edit`（编辑草稿）、`/app/tasks/:taskId`（三栏任务页，`?run=`、`?review=1`）、`/app/tasks/:taskId/review`（审查全页，`?run=`）；旧路由 `/tasks/new`、`/tasks/:taskId`、`/tasks/:taskId/review` 重定向到 `/app/*` 并保留查询参数，`/tasks` 重定向到 `/app`（不保留查询参数）。`ModelSettingsProvider` 只挂载在 `/app` 布局路由，暴露 `status/settings/configured/modelName/error/refresh/apply`，focus/visibilitychange 刷新有 10 秒节流（请求序号丢弃旧响应）。
- API 层：`api/client.ts` 统一 `ApiClientError`（status/code/message/detail）、`sessionStorage` Bearer token（键 `migration-agent-token`）与 401 中文提示；`api/endpoints.ts` 封装 REST/产物/对话/模型设置/审查/`/fs/browse`/`/fs/resolve-native`/`/runs/{id}/budget-topup` 接口；`api/mappers.ts` 映射 snake_case DTO 为 camelCase 视图模型；`api/events.ts` 解析 SSE 帧、重连退避、`Last-Event-ID`/`after_id` 游标补取、按游标去重（无界 seen 集合已移除）；收到事件才重置退避，空 200 流指数退避；4xx（含 429）不重试，`succeeded/failed/cancelled/interrupted` 为流终态不重连，`paused` 保持连接；`api/chatStream.ts` 解析对话 SSE（`user_message`/`delta`/`done`/`error`），返回是否收到 `done`/`error` 终态帧。
- 状态与动作：`hooks/useTaskWorkspace.ts` 组合 `useTaskRunData`（任务/run/事件/审查并行加载，审查失败不遮蔽 run 并暴露 `reviewError`；150ms 防抖刷新；5 秒轮询仅页面可见时执行，覆盖 `queued/running/awaiting_confirmation/paused/interrupted`；终态事件回填；切换任务/run 清理旧数据并丢弃过期任务响应；`pageError` 成功后清除）与 `useTaskActions`（批准/拒绝/暂停/继续/取消/开始草稿共用单一 busy 锁；`preflight_failed` 拉取 preflight 并将检查项映射中文；`model_not_configured` 给出设置入口；`startDraft` 按当前 taskId 校验，切换任务后旧回调不触发 reload）；`lib/composerAction.ts` 定义 Composer 主按钮全状态机，`lib/runActions.ts` 定义可见操作能力表；Composer 额外提供“取消任务”二次确认；侧栏草稿项提供编辑/删除菜单，删除二次确认并处理 409/404。`TaskResultCard` 在 review 加载失败或有旧 review 刷新失败时显示可重试提示条（保留旧内容）。
- 对话与模型：`useChatStream` 用会话编号隔离任务切换竞态，历史加载完成前禁用发送，支持分页加载更早消息、乐观发送、流式 delta、停止生成与失败/中止态（EOF 无 `done`/`error` 标记 aborted 并提示，响应头前 abort 按主动停止保留乐观消息）；`ChatMessageList` 用户上翻时暂停自动跟随、加载更早消息时补偿滚动位置；`ComposerModelBadge` 显示当前模型，未配置时跳模型设置，任务级 `model_name` 覆盖时只读展示并提示去设置页/草稿编辑清空，全局快捷切换同时提交 `provider`/`model`/`base_url` 完整覆盖字段且不覆盖已保存 Key；草稿态允许与任务助手对话；`BudgetTopupCard` 在 `paused` 且 `stop_reason=budget_topup:*` 时按触顶项追加预算并原地续跑（增量 clamp 到后端上界）。
- 布局与样式：断点 `≥1280` 左 260/右 340、`1024–1279` 左 240/右 300、`<1024` 侧栏与事件栏改为抽屉且审查走全页；侧栏/事件栏支持拖拽调整宽度（`ma.sidebar.width`/`ma.events.width`，双击或 Enter 恢复默认，方向键/Home/End 键盘调整与 separator ARIA）；折叠状态持久化 `ma.sidebar`/`ma.events`；token 在 `src/styles/theme.css`（含 `--lifecycle-*` 动画 token 与全局 `:focus-visible` 焦点环），展示标题使用 sans 600，正文/等宽字体使用离线系统栈，颜色尺寸只走 token/类名，不使用 `!important`（仅动态面板宽度的 `--panel-w` 内联 CSS 变量保留）；外观主题 `system`/`light`/`dark` 由 `ThemeProvider` + `lib/theme.ts` 管理（`localStorage` 键 `ma.theme`，`main.tsx` 首屏前应用，跟随系统时监听 `matchMedia`），深色由 `.dark` 覆盖同名 token，`ThemeMenu` 在 Landing 顶栏与工作台侧栏提供入口；Landing 位于 `components/landing/`，包含 Hero/原则带/`LifecycleShowcase` 轮播/Bento/场景与技术栈/CTA/页脚，`LifecycleShowcase` 支持方向键/Home/End roving tabIndex 与 focus 暂停、`aria-controls`/`tabpanel`，`Reveal` + `useInView` 做滚动揭示、Canvas 粒子使用主题 token 且离屏暂停、`prefers-reduced-motion` 降级；`EventTimeline` 用 `scrollend`（含 1.5s 兜底）避免自动跟随闪烁；审查 `useReviewData` 用 `AbortController` 并行读取产物，损坏 JSON 降级 warning，`lib/validation.ts` 的 `validationPassed` 被完成卡片与审查页共用；`DiffViewer` 尺寸/字号使用 `monacoTheme.ts` 常量。`Field` 采用 `htmlFor` + `id` 关联，复合控件调用方必须显式传 `htmlFor` 并给可标记控件 `id`。`DirectoryPicker` 有 `webkitdirectory` 能力探测（不支持时按文件名匹配定位父目录并提示）与独立「手动浏览」入口，浏览请求使用序号 + `AbortController`。`useRunEventStream` 透传 `onClosed` 触发刷新；`ReviewPage` 对缺失的 `?run=` 显示提示并回退。
- 测试与 E2E：Vitest + Testing Library 共 41 files / 227 tests（`tests/lib`、`api`、`providers`、`layout`、`settings`、`chat`、`events`、`review`、`pages`、`hooks`、`components`；2026-12-17 全量运行结果，以 CI 为准）；Playwright E2E 24 tests（`e2e/flows.spec.ts` 13 条含 flow 10b 多断点溢出、`controls.spec.ts` 2 条、`resilience.spec.ts` 4 条 SSE 重连/双击锁/外部恢复、`theme.spec.ts` 3 条外观切换/持久化/跟随系统、`visual.spec.ts` 2 条 5 宽度 × 6 页面与深色 1280/1440 × 4 页面溢出及 console 检查；2026-12-17 复跑 24 passed，flow 8 已通过，以 CI 为准）；`backend/scripts/frontend_e2e_server.py` 提供真实 FastAPI + SQLite + InMemorySaver + 脚本化模型/对话模型 + 真实 host 验收 + `create-run` helper（paused/interrupted/budget_exhausted/queued，固定 fixture 预算）。
- 说明文档：`docs/改版说明/全量改版说明.md`（路由、断点、设计 token、事件标签、实现、E2E 清单、截图清单与验证结果；截图在 `docs/改版说明/截图/`）与 `frontend/README.md`；`docs/阶段7/前端与端到端交互.md` 保留为改版前历史记录。

### 环境与评测资产

- 后端 Agent 环境是 `backend/.venv`（Python 3.12.15，含 openai/langgraph）。
- 迁移验证使用独立的 target 环境 `backend/benchmarks/pydantic-v2/environments/target`（pydantic 2.10.6、fastapi 0.103.2、pytest 9.2.0）。不要在 backend venv 里运行 target 契约。
- 样例源和行为契约在 `backend/benchmarks/pydantic-v2/source` 与 `.../acceptance/test_sample_contract.py`。
- fastapi-pagination 固定提交为 `9c47b84e2af9dcca70c349e7567808d7ea5fc9c6`，契约是 `.../acceptance/test_pagination_contract.py`。历史源码归档在 `backend/.cache/sources/`，本地实验副本可能在 `backend/work/pagination-source`（被 gitignore；不存在时从归档重建）。
- 任务产物位于 `work/agent-tasks/` 和 `artifacts/`，均为忽略目录。验收记录和阶段说明在 `docs/`。

## 必须保持的边界

- 源仓库只读；所有写入只能发生在 `task create` 创建的副本中。
- FastAPI 契约层是薄层：业务逻辑只经 `service_adapter.py` 调用既有 `AgentService` / `TaskRepository`；同步 `def` 路由/依赖由 FastAPI 线程池执行；API 请求不执行模型，worker 入口负责工作区创建与图运行；API 默认本机使用，对外暴露前必须配置 `MIGRATION_AGENT_API_TOKEN`、`MIGRATION_AGENT_ALLOWED_ROOTS`，并按需配置 `MIGRATION_AGENT_ALLOWED_IMAGES` 与显式 `MIGRATION_AGENT_CORS_ORIGINS`（禁止通配符）；任务创建与运行配置请求体不接受 `base_url`，模型地址只由服务端环境变量或 `/settings/model` 页面设置（服务端校验并持久化）决定。
- 路径和 scope 检查在工具层强制执行，不能只靠 prompt。
- 验收契约独立于被验收代码；不要简化隔离包装器、`-c`/`--confcutdir` 或 conftest 剥离逻辑。
- 修改 `ToolResult` 错误码、`task.json` 字段、Agent 停止原因时同步更新测试和阶段文档。
- `source_unchanged` 哈希源目录所有常规文件（排除 `.git`、虚拟环境、缓存、`work`、`artifacts` 等）；不可读文件会记录并使结果保守为 false。
- 数据库凭据只通过 `MIGRATION_AGENT_DATABASE_URL` 注入；`backend/.env` 已被忽略，`backend/.env.example` 只保留占位符。业务表结构由 Alembic 管理，不在应用启动时自动执行迁移；LangGraph checkpointer 表由 `PostgresSaver.setup()` 管理，`migrations/env.py` 必须继续排除这些表。host 验证子进程会剥离 `MIGRATION_AGENT_` 前缀，数据库连接串不得传给被验证仓库的测试进程。
- Celery 消息只传 `run_id`，不传路径、配置、密钥或模型对象；worker 从数据库重建任务，不复制 API 鉴权逻辑；不配置 result backend，状态只查数据库；`task_always_eager` 只允许出现在测试中。worker 必须通过心跳续租，状态写入传入认领的 `worker_id`；`running→queued` 释放、完成/暂停/失败都必须按所有权 CAS；trace 事件投影使用 `trace:<seq>` 去重；取消只能在协作边界停止，旧 worker 检测到 `lease_lost` 不得写共享产物。Redis 只做本地 broker（`127.0.0.1`、`migration_agent:` 前缀），不得对本机 Redis 执行 `FLUSHALL`，集成测试只用独立 DB index 与唯一前缀并清理自己的键；Redis 是信任边界的一部分。不要删除历史 E2E 任务 `5d02131c-dbb2-4c18-a4b0-f85989acaf98` 及其关联数据。
- `execute_node` 返回前必须把工作区提交为 Git commit 并写入 `workspace_checkpoint`（`verify_node` 成功 checkpoint 也同步更新）；恢复时用 `--untracked-files=all` 检查并先对齐工作区到 checkpoint 版本（含清理新建未跟踪文件），再继续图执行，不能让“工具已改文件、图状态未写”的脏工作区直接重放工具。
- `AgentService.resume` 必须以 DB run/`thread_id`、初始 snapshot、trace、budget 和同一工作区恢复，不能重新创建任务副本；拒绝计划后图停在 interrupt，数据库 run 状态是权威，不能把图快照停在 `confirm` 当作可恢复信号。
- `preflight_resume` 必须保持只读：先对 DB 终态短路，再检查图/工作区/plan；不在 preflight 中 claim、requeue 或改 plan；`reconcile_expired_leases` 只标记 `interrupted`，自动重排由 `recover_interrupted_runs` / `reconcile_runs` 负责；HTTP `POST /runs/{run_id}/resume` 只在 `request_resume` 中处理 `queued`/`paused`/`interrupted`（paused 使用 `_pause_resume_decision` 独立检查并保持缺失项时不可恢复），不得绕过确认 interrupt 自动批准计划。
- 前端任务创建/运行配置不新增模型密钥字段；模型密钥只在模型设置页提交到 `/settings/model`，不持久化到浏览器，接口返回只显示掩码；模型设置空字符串按校验失败返回 422，只有省略/null 保持原值；三个入口的模型校验差异：`POST /tasks` 为兼容旧入口不校验模型（保持兼容例外），草稿启动/计划确认/queued approved 恢复校验模型，未配置返回 409 `model_not_configured`；Token 仅存 `sessionStorage`；SSE 必须用 `fetch` 携带 Bearer 与 `Last-Event-ID`；Monaco 使用本地 workers 与 `migration-paper`/`migration-paper-dark` 主题，不引入 CDN 字体/图标或新 UI 库（Radix 原语与现有依赖除外）；组件/页面单文件保持 ≤300 行（`src/api/types.ts` 纯类型定义例外），样式走 token/类名，颜色只在 `theme.css`/`monacoTheme.ts` 定义，不使用内联 style、`!important` 或魔法数字；不引入用户登录/注册体系，沿用可选 `MIGRATION_AGENT_API_TOKEN`。
- 页面模型设置保存的 API Key 明文只存在本机数据库 `app_settings` 中，接口仅返回掩码（`source=env` 固定 `****`），不得写入日志、事件、trace、产物、前端存储或文档；`model_test_failed` 不携带请求头或密钥。
- 不在仓库、文档或提交信息中写入密钥；`.env*`、`work/`、`artifacts/`、缓存和虚拟环境已忽略。
- 当前 `uv.lock` 由本机 `UV_DEFAULT_INDEX` 解析为清华镜像（`pyproject.toml` 不写入 `[[tool.uv.index]]`；每次 `uv add` 后检查是否被写回，若出现需删除并运行 `uv lock --check`）；公开 GitHub 前按 `docs/环境与模型配置记录.md` 的清单用公网 PyPI 重新锁定。

## 文档入口

- `docs/阶段计划与待确认事项.md`：阶段范围、验收和学习检查的权威来源。
- `docs/阶段8/系统评测报告.md`、`docs/阶段8/评测结果.json`：固定任务集、四种方案对照、重复实验、失败分类、费用口径与已知局限；`docs/阶段8/部署与运维.md`、`docs/阶段8/部署验收结果.json`、`docs/阶段8/演示操作脚本.md` 记录部署、备份恢复与演示；新建 fixture 在 `backend/benchmarks/pydantic-v2/sources/{ledger,catalog}` 与 `acceptance/`。
- `docs/改版说明/全量改版说明.md`：改版 P0–P3 的前端实现（路由含旧路由重定向/`?run=`/`?review=1`、1280/1024 响应式与抽屉、设计 token、事件标签表含 `run_paused` 历史兼容说明、SSE/动作锁/对话流/审查实现、E2E 与截图清单、最终验证结果与已知局限）；截图在 `docs/改版说明/截图/`；`frontend/README.md` 为前端命令与目录说明；`docs/阶段7/前端与端到端交互.md` 与 `docs/阶段7/截图/` 为改版前历史记录。
- `docs/阶段6/持久化与任务模型.md`：任务/运行/事件/产物表、状态机、CAS 事务、租约、Alembic 迁移、LangGraph interrupt/checkpointer、2B 恢复持久化、2C 跨进程 AgentService/CLI、2D preflight 对账、FastAPI 契约层、第 2 步服务边界拆分、第 3 步 Celery/Redis 调度和第 4 步心跳/恢复/trace 入库/协作取消。
- `docs/阶段5/单任务Agent完整流程.md`：Agent 设计、真实运行、验收隔离、范围、工具和已知局限。
- `docs/阶段5/阶段5第一步验收结果.json`：确定性回放、DeepSeek 运行、人工接管、预算和真实仓库诊断。
- `docs/阶段4/`：工具接口、任务副本、Docker 验收和部署记录。
- `docs/阶段3/`：分析、跨文件索引、文档索引和上下文预算。
- `docs/阶段2/`：可复现基线和迁移实验报告。
