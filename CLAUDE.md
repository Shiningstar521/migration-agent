# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目定位

面向 Python 仓库的依赖升级与迁移 Agent 平台，第一项任务是 Pydantic V1 → V2。项目包含只读静态分析、按预算和范围选择上下文、有界文件/补丁/验证工具、独立验收隔离，以及 DeepSeek + LangGraph 的单任务 Agent。

八个阶段的计划和当前范围以 `docs/阶段计划与待确认事项.md` 为准；不要在本文推断阶段完成状态。fastapi-pagination 真实仓库的 8 项契约已通过端到端迁移，Docker 模式回放也已在 Ubuntu worker 上通过；阶段 6 正在进行（持久化与任务模型、interrupt、后台调度），完成状态以阶段文档为准。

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
```

数据库命令需要 `MIGRATION_AGENT_DATABASE_URL`；本机从被 Git 忽略的 `backend/.env` 加载，模板为 `backend/.env.example`。PostgreSQL 集成测试使用 `MIGRATION_AGENT_TEST_DATABASE_URL`，未设置时跳过。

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

`storage/` 是阶段 6 的任务事实来源，当前只提供数据层，尚未与 LangGraph 图连接：

- `state.py`：`TaskStatus`、`RunStatus`、合法迁移表、活动 run 状态和终态判断；非法迁移抛 `InvalidTransitionError`。
- `models.py`：`tasks`、`runs`、`events`、`artifacts` 四张表；`tasks.run_config` 保存非密钥运行配置；活动 run 由部分唯一索引 `uq_runs_active_task` 约束，PostgreSQL 使用 JSONB，SQLite 使用 JSON。
- `database.py`：只接受 `postgresql+psycopg://` 和 SQLite URL；从 `MIGRATION_AGENT_DATABASE_URL` 读取，SQLite 自动启用外键。
- `repository.py`：`TaskRepository` 用比较并交换（CAS）更新 run 状态，并在同一事务内更新 task 状态和追加事件；包含认领租约、心跳、确认后重排队、租约过期中断、取消、产物登记和 `record_artifact_file()`。`create_run` 可保存 `start_checkpoint`；`cancel_task` 的 task 状态 CAS 失败会抛 `ConflictError`，整体回滚 run 更新和事件，不留下部分提交。
- `migrations/versions/0002_run_config.py`：给 `tasks` 增加 `run_config` JSON 列；SQLite 升降级与 PostgreSQL 应用均已通过。
- `migrations/` 与 `alembic.ini`：Alembic 管理业务表结构；不要在应用启动时自动建表。

修改 storage 错误码（如 `active_run_exists`、`invalid_transition`、`task_status_conflict`）、状态迁移或表字段时，同步更新 `tests/test_storage.py`、`tests/test_storage_postgres.py` 和 `docs/阶段6/持久化与任务模型.md`。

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
- `trace.py`：事件轨迹，导出 `agent-trace.json`；`TraceRecorder.load` 恢复已有 trace，写入使用临时文件原子替换。
- `toolbox.py`：模型工具 JSON Schema 和分派（`list_files`、`read_file`、`search_text`、`replace_text`、`apply_patch`、`run_tests`、`generate_diff`、`create_checkpoint`）。
- `graph.py`：LangGraph `plan → confirm → execute → verify → finalize`；`confirm` 节点使用 `interrupt(..., response_schema=ConfirmationDecision)`，`ConfirmationDecision` 是严格 Pydantic 模型（`approved: bool`、额外字段拒绝），schema 会出现在 `Interrupt.response_schema` 和 preflight/status 的 `graph.response_schema`；`build_graph` 可注入 checkpointer，未注入时使用 `InMemorySaver`；计划阶段只提供 `submit_plan`，执行阶段才提供编辑工具；验收失败可在修复轮内回到 `execute`；`finish_reason=length` 会为每个 `tool_call_id` 回 `output_truncated` 工具消息而不执行调用。
- `checkpointer.py`：`postgres_dsn()`、`open_postgres_checkpointer()` 和 `setup_postgres_checkpointer()`；连接生命周期覆盖整个 `graph.invoke`，表由 `PostgresSaver.setup()` 管理。
- `service.py`：`AgentService.start/confirm/resume/status/preflight_resume/reconcile_expired_leases`；创建 DB task/run、claim、写到 `awaiting_confirmation`，confirm 后从 `run_config`、初始 snapshot、trace、budget 和 `start_checkpoint` 重建依赖，用同一 `thread_id` 执行 `Command(resume=...)`；**resume 不得重新 `create_task_workspace`**。`preflight_resume` 只读检查 DB 终态、图 `next`/interrupt、workspace/start checkpoint、初始 artifacts 和 plan；`confirm`/`resume` 在状态迁移前强制预检，DB plan 缺失时用 `set_run_plan` 回填。`reconcile_expired_leases` 只标记 `interrupted`，不自动 requeue。真实 DeepSeek 的 CLI run → 新进程 status --preflight → 新进程 confirm 已于 2026-12-14 通过（9 次模型调用、9 次工具调用、50,637 tokens）。
- `runner.py`：保留进程内 `run_agent` 入口，供脚本和回归测试使用；创建任务、分析上下文、构造 prompt、注入模型/验收、保存 `agent-result.json`、`agent.diff`、轨迹和初始 snapshot；`run_config_payload()` 生成不含密钥的持久化配置；`run_agent` 在 `__interrupt__` 时默认用 `confirm` 回调自动 resume，`stop_at_confirmation=True` 时返回 `awaiting_confirmation` 而不 resume；结果包含 `thread_id` 和 `start_checkpoint`；任务范围、核心文件和 source commit 也写入 `task.json`。
- `cli.py`：`migration-agent agent run/confirm/resume/status` 和 `task`/`tool` 命令；`agent run` 使用 DB-backed `AgentService`，`agent status --preflight` 输出只读对账摘要。`--preflight` 会新建 saver 连接并编译图，是诊断路径，不适合轮询。

系统提示要求：小改动优先 `replace_text`，多 hunk 才用 `apply_patch`；不要重复读取已提供的文件；不得向源码添加调试代码、打印语句、自检或临时测试脚手架；验收契约就是完成标准。

### 环境与评测资产

- 后端 Agent 环境是 `backend/.venv`（Python 3.12.15，含 openai/langgraph）。
- 迁移验证使用独立的 target 环境 `backend/benchmarks/pydantic-v2/environments/target`（pydantic 2.10.6、fastapi 0.103.2、pytest 9.2.0）。不要在 backend venv 里运行 target 契约。
- 样例源和行为契约在 `backend/benchmarks/pydantic-v2/source` 与 `.../acceptance/test_sample_contract.py`。
- fastapi-pagination 固定提交为 `9c47b84e2af9dcca70c349e7567808d7ea5fc9c6`，契约是 `.../acceptance/test_pagination_contract.py`。历史源码归档在 `backend/.cache/sources/`，本地实验副本可能在 `backend/work/pagination-source`（被 gitignore；不存在时从归档重建）。
- 任务产物位于 `work/agent-tasks/` 和 `artifacts/`，均为忽略目录。验收记录和阶段说明在 `docs/`。

## 必须保持的边界

- 源仓库只读；所有写入只能发生在 `task create` 创建的副本中。
- 路径和 scope 检查在工具层强制执行，不能只靠 prompt。
- 验收契约独立于被验收代码；不要简化隔离包装器、`-c`/`--confcutdir` 或 conftest 剥离逻辑。
- 修改 `ToolResult` 错误码、`task.json` 字段、Agent 停止原因时同步更新测试和阶段文档。
- `source_unchanged` 哈希源目录所有常规文件（排除 `.git`、虚拟环境、缓存、`work`、`artifacts` 等）；不可读文件会记录并使结果保守为 false。
- 数据库凭据只通过 `MIGRATION_AGENT_DATABASE_URL` 注入；`backend/.env` 已被忽略，`backend/.env.example` 只保留占位符。业务表结构由 Alembic 管理，不在应用启动时自动执行迁移；LangGraph checkpointer 表由 `PostgresSaver.setup()` 管理，`migrations/env.py` 必须继续排除这些表。host 验证子进程会剥离 `MIGRATION_AGENT_` 前缀，数据库连接串不得传给被验证仓库的测试进程。
- `AgentService.resume` 必须以 DB run/`thread_id`、初始 snapshot、trace、budget 和同一工作区恢复，不能重新创建任务副本；拒绝计划后图停在 interrupt，数据库 run 状态是权威，不能把图快照停在 `confirm` 当作可恢复信号。
- `preflight_resume` 必须保持只读：先对 DB 终态短路，再检查图/工作区/plan；过期租约只由 `reconcile_expired_leases` 标记 `interrupted`，不自动 requeue，也不在 preflight 中 claim 或改 plan。
- 不在仓库、文档或提交信息中写入密钥；`.env*`、`work/`、`artifacts/`、缓存和虚拟环境已忽略。
- 当前 `uv.lock` 由本机 `UV_DEFAULT_INDEX` 解析为清华镜像；公开 GitHub 前按 `docs/环境与模型配置记录.md` 的清单用公网 PyPI 重新锁定。

## 文档入口

- `docs/阶段计划与待确认事项.md`：阶段范围、验收和学习检查的权威来源。
- `docs/阶段6/持久化与任务模型.md`：任务/运行/事件/产物表、状态机、CAS 事务、租约、Alembic 迁移、LangGraph interrupt/checkpointer、2B 恢复持久化和 2C 跨进程 AgentService/CLI。
- `docs/阶段5/单任务Agent完整流程.md`：Agent 设计、真实运行、验收隔离、范围、工具和已知局限。
- `docs/阶段5/阶段5第一步验收结果.json`：确定性回放、DeepSeek 运行、人工接管、预算和真实仓库诊断。
- `docs/阶段4/`：工具接口、任务副本、Docker 验收和部署记录。
- `docs/阶段3/`：分析、跨文件索引、文档索引和上下文预算。
- `docs/阶段2/`：可复现基线和迁移实验报告。
