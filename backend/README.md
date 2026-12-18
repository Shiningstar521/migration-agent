# 后端工程

Python 后端、Agent 核心与相关工具放在 `src/migration_agent/`，自动化测试放在 `tests/`。

当前实现了仓库检查、迁移基线驱动器、只读 Pydantic 影响分析、阶段 4 的文件工具与隔离验证、阶段 5 的 DeepSeek 客户端、工具协议和 LangGraph 单任务流程、阶段 6 的任务/运行/事件/产物持久化与 Alembic 迁移、LangGraph interrupt、PostgreSQL checkpointer 工厂、`AgentService`/CLI 与 worker 入口、`preflight_resume` 对账、Celery/Redis 调度、心跳租约、幂等恢复、定期对账、trace 入库和协作式取消；阶段 7 交付原版前端与端到端交互；2026-12-16 完成全量改版 P0–P3：迁移 `0004_model_settings`/`0005_drafts_and_pause`/`0006_chat_messages`，新增模型设置（`agent/model_settings.py`、`/settings/model`，逐字段合并页面覆盖 > 环境变量 > 默认值，Key 仅回掩码）、草稿 CRUD 与开始草稿、`paused` 状态与协作式暂停/继续、对话 Agent（`agent/chat*.py`、`/tasks/{id}/messages` 分页与 SSE、进程内单任务锁）、审查汇总（`agent/diff_stats.py`、`GET /runs/{id}/review`）、基于原型重建的 `frontend/`（React 19 + TypeScript + Vite 8 + Tailwind v4 + 本地 Monaco，真实 API/SSE 接入）与测试用 `scripts/frontend_e2e_server.py`（确定性模型、对话模型与多状态 helper）；前端说明见 `../docs/改版说明/全量改版说明.md`。阶段 8 新增 `scripts/run_evaluation.py`（四个固定任务、直接升级/转换工具/一次性模型/完整 Agent 对照与重复实验）、`scripts/summarize_evaluation.py`（报告摘要）与 `scripts/backup_restore_check.py`（PostgreSQL 逻辑备份与临时 schema 恢复校验），固定任务与独立契约位于 `benchmarks/pydantic-v2/sources/` 与 `acceptance/`；评测与部署记录见 `../docs/阶段8/`。`deepseek-flash` 固定样例已通过真实运行。项目使用 Python 3.12.15，通过 uv 管理依赖与虚拟环境。

## 安装和检查

在本目录的本地 PowerShell 中运行。

```powershell
uv sync --locked
uv run --locked migration-agent --help
uv run --locked pytest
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
uv run --locked --env-file .env pytest tests/test_fault_injection.py
uv run --locked --env-file .env pytest tests/test_worker.py
uv run --locked pytest tests/test_storage.py tests/test_migrations.py
uv run --locked --env-file .env pytest tests/test_storage_postgres.py tests/test_checkpointer.py
uv run --locked migration-agent analyze-pydantic benchmarks/pydantic-v2/source
uv run --locked migration-agent migration-docs
uv run --locked migration-agent select-context benchmarks/pydantic-v2/source --max-files 12 --max-bytes 40000
uv run --locked migration-agent tool --help
uv run --locked migration-agent task --help
uv run --locked migration-agent tool validate-docker --help
uv run --locked migration-agent tool list --help
uv run --locked python scripts/run_sample_workflow.py
uv run --locked pytest tests/test_agent.py
uv run --locked migration-agent agent run --help
uv run --locked migration-agent agent status --help
uv run --locked migration-agent agent status <run_id> --preflight
uv run --locked migration-agent agent confirm --help
uv run --locked migration-agent agent resume --help
uv run --locked python scripts/run_agent_replay.py
uv run --locked python scripts/smoke_deepseek.py
uv run --locked python scripts/run_agent_sample.py --yes
uv run --locked --env-file .env python scripts/run_evaluation.py --repeats 3
uv run --locked python scripts/summarize_evaluation.py artifacts/evaluation/<run_id>/report.json
uv run --locked --env-file .env python scripts/backup_restore_check.py --output-dir work/backups/stage8
```

`smoke_deepseek.py` 和 `run_agent_sample.py` 需要环境变量 `DEEPSEEK_API_KEY`，不把密钥写入仓库。数据库命令需要 `MIGRATION_AGENT_DATABASE_URL`，本机从被 Git 忽略的 `.env` 加载，模板见 `.env.example`。PostgreSQL 集成测试通过 `MIGRATION_AGENT_TEST_DATABASE_URL` 指定**独立的测试库**（模板中为 `migration_agent_test`，不要与主业务库同名）；未设置时相关测试跳过。

FastAPI 契约层在首次请求时惰性创建数据库引擎，导入 `migration_agent.api.app` 不会连接数据库；`get_service` 和数据库初始化使用锁避免并发重复创建，lifespan 关闭时释放由框架创建的引擎和 service。

第 2 步已拆分服务边界：`POST /tasks` 只创建 task/run（`queued`）并通过 `JobDispatcher` 投递 start 任务，返回 202；`POST /runs/{run_id}/confirm` 批准时预检并 `record_confirmation` 后投递 resume 任务，返回 202，拒绝时直接完成取消。worker 侧入口为 `AgentService.execute_start(run_id)` 和 `execute_resume(run_id)`；工作区由 worker 创建，初始 `start_checkpoint` 在复制完成后写入。派发失败时会补偿取消 queued run/task 并返回 503 `dispatch_failed`；`workspace_root` 位于源仓库内返回 422 `invalid_request`；刚入队尚未执行的 run 在 preflight 中返回 `required_action="start"`。CLI 的 `agent run` / `confirm` 保留同步兼容入口。

第 3 步已接入 Celery/Redis：`worker/` 包提供 `celery_app.py`（配置、队列 `migration.start`/`migration.resume`/`migration.maintenance`、`migration_agent:` 前缀、`visibility_timeout=7200s`、`acks_late`、`prefetch=1`、无 result backend、每 60s reconcile 的 `beat_schedule`）、`runtime.py`（每进程一个数据库引擎和 `AgentService`，worker 退出时 dispose）、`tasks.py`（start/resume 只接收 `run_id`，日志带 `run_id`/`task_id`，基础设施错误最多 3 次退避重试；`reconcile_runs` 重排投递）和 `dispatcher.py`（`CeleryDispatcher`）。6.5 已完成故障注入验收：`AgentState.workspace_checkpoint` 在 `execute_node` 返回前记录工作区 Git commit，恢复入口先对齐工作区再执行图，避免“工具已生效但 checkpoint 未写”时重放补丁冲突。`scripts/run_fault_injection.py` 启动真实 Celery solo worker 子进程，在工具执行前/工具生效后状态写入前/状态写入后三个位置 `os._exit(137)`，等待租约过期后由 `reconcile_runs` 重排恢复；模型回复由实验目录中的确定性脚本提供，独立契约仍是真实 target 环境 pytest。结果写入项目根目录 `docs/阶段6/故障注入验收结果.json`，脱敏后的日志和验收摘要归档在 `docs/阶段6/故障注入证据/`，生产代码不含故障钩子。复核修复包括：所有权冲突（含 `run_state_conflict`/非法状态迁移）不再写共享产物与事件、工作区对齐检查未跟踪文件、验证通过的 checkpoint 同步为 `workspace_checkpoint`、trace 序号显式保存并按序号合并、心跳停止超时有界、reconcile 投递失败记录 `reconcile_dispatch_failed` 并补偿取消（瞬时 broker 故障保留 queued run 不取消）。

`api/deps.py::get_dispatcher` 在配置 `MIGRATION_AGENT_REDIS_URL` 时返回 `CeleryDispatcher`，否则保留 `NullDispatcher`；`import migration_agent.api.app` 不导入 worker、不连接 Redis 或数据库。本地 Redis 只监听 `127.0.0.1:6379`（`maxmemory-policy noeviction`），只做 broker，状态仍以 PostgreSQL 为准；Windows 本地 worker 必须 `--pool=solo`，本地只支持 `validation_mode=host`；Docker 模式设计支持（validation_mode=docker），已在 Ubuntu VM 历史阶段验证；最终版本未重新做 Ubuntu Docker 验收。Redis 集成测试用 `MIGRATION_AGENT_TEST_REDIS_URL`（建议独立 DB index `/15`）opt-in，使用唯一前缀并只清理自己的键，不执行 `FLUSHALL`。

第 4 步已补齐心跳续租与 `running→queued` 释放、worker 所有权校验、工作区/start_checkpoint/图快照幂等恢复、Celery beat 定期对账重排（重试上限与退避）、trace 关键事件投影到 `events`（`trace:<seq>` 去重）和节点/模型/工具边界的协作式取消；Alembic `0003_run_recovery` 已应用。阶段 7 前置 SSE 端点 `GET /runs/{run_id}/events/stream` 已实现（`after_id`/`Last-Event-ID`、heartbeat、终态或 `interrupted` 关闭、全局鉴权），`run_in_threadpool` 执行同步仓储查询；新增 `POST /runs/{run_id}/resume`（`queued` 预检后投递 start/resume，`paused` 预检后重排并支持投递失败回退 paused，`interrupted` 按恢复决策重排，其他状态 409 `run_not_resumable`）、请求预算/超时/上下文上限、`MIGRATION_AGENT_ALLOWED_IMAGES` 镜像白名单与 `MIGRATION_AGENT_CORS_ORIGINS` 显式 CORS 配置。outbox、硬超时和跨机器路径映射仍未实现。

API 默认按单用户本机使用设计：uvicorn 未指定 `--host` 时只监听 `127.0.0.1`；任务创建/运行配置请求体不接受 `base_url`，模型地址只由服务端/worker 环境变量或 `/settings/model` 页面设置（服务端校验后存入本机数据库）决定。`MIGRATION_AGENT_API_TOKEN` 设置后要求 `Authorization: Bearer <token>`（全局中间件同时保护 `/docs`、`/openapi.json`、`/redoc`）；未设置时只允许 loopback 客户端，非 loopback 返回 403，且拒绝带代理头或非本机 `Host` 的请求（403 `proxy_access_requires_token`）。`MIGRATION_AGENT_ALLOWED_ROOTS` 用 `os.pathsep` 分隔允许根目录，未设置时任务路径不做限制，但 `/fs/browse`、`/fs/resolve-native` 默认限制在用户 home（过滤点目录/隐藏文件并拒绝符号链接与 Windows junction）；`MIGRATION_AGENT_ALLOWED_IMAGES` 用逗号分隔允许镜像；`MIGRATION_AGENT_CORS_ORIGINS` 用逗号分隔显式 origin（`*` 被拒绝），未设置时不启用 CORS，本地开发推荐使用 Vite proxy 同源转发；SSE 在前端使用 `fetch` 流式读取以携带 Bearer header（原生 `EventSource` 不能设置请求头）。对外暴露前必须配置 token、路径/镜像白名单，并保持 `--host 127.0.0.1` 或放在受信反向代理后。

真实仓库任务可以用 `--scope-include`、`--scope-exclude`、`--core-file` 和 `--source-commit` 限定范围；范围会写入 `task.json`，并由 `list_files`、`read_file`、`search_text` 和 `apply_patch` 执行。

收尾增量（C1–C12）：新增只读目录浏览 `GET /fs/browse`、原生选择指纹反查 `POST /fs/resolve-native`（`api/fs_browser.py`，未配置白名单时默认 home，过滤点目录/点文件、symlink/junction，共享 `paths.is_link`）；默认预算 40 模型调用 / 80 工具调用 / 25 修复轮 / 1_300_000 token / 900s，`max_repeated_calls` 默认 3，HTTP API 接受 2–50。模型调用次数、工具调用次数、修复轮数与 Token 预算可设为 `-1` 以取消对应限制。Token 预算在每次模型调用前检查，单次调用可能超额；`max_context_files<=100`、`max_context_bytes<=1_000_000` 且 schema 校验 `max_context_bytes <= budget.max_context_chars`；预算耗尽转 `paused`（`stop_reason=budget_topup:<reason>`）并通过 `POST /runs/{run_id}/budget-topup` 在同一事务中校验后累加预算并 requeue；工具循环检测 `LOOP_TRACKED_TOOLS=read_file/list_files/search_text/run_tests`（`tool_loop`/`tool_loop_limit`）；上下文无损压缩 `_shrink_messages`（`context_trimmed`）；trace `tool_call` 参数裁剪（`patch_chars`/`old_chars`/`new_chars`，长字符串 `<N chars>`）；`status()` 实时用量改为 SQL 按 run/type 聚合，`_restore_budget` 无 persisted usage 时不再跨停顿估算 elapsed；`apply_patch` 多文件写入失败时回滚已写文件；C9 `aggregate_run_usage` 的聚合 SQL 已用 SQLAlchemy PostgreSQL 方言做不连库编译检查（生成 `CAST((events.payload -> 'usage') ->> '…' AS INTEGER)`），实库 JSON 聚合行为待带 `.env` 集成/CI 确认。模型校验差异：兼容入口 `POST /tasks` 不校验模型，草稿启动、计划批准与 queued approved 恢复校验模型（未配置 409 `model_not_configured`），worker 未配置时以通用中文提示失败；worker 执行前校验 allowlist，resume 要求 `confirmation=approved` 且存在 `confirmed_at`。interrupted preflight 复用 `_recovery_decision`，`required_action` 为 `start`/`resume`/`failed`/`exhausted`。

编辑器解释器选择本目录的 `.venv/Scripts/python.exe`。

在仓库根目录也可以执行 `uv run --directory backend --locked pytest`，uv 会切换工作目录后运行对应命令。

## 代码与说明

- [模块索引](src/migration_agent/source_index.py)解析本地导入、模型继承和测试上下文关系。
- [文档索引](src/migration_agent/reference_index.py)把候选规则关联到固定 Pydantic 2.10 文档章节。
- [上下文读取](src/migration_agent/context.py)按文件数与字节预算安全读取已选源码。
- [阶段 3 第 3 步](../docs/阶段3/文档索引与上下文预算.md)提供使用方式、边界及验收结果。
- [模块索引](src/migration_agent/source_index.py)解析本地导入、模型继承和测试上下文关系。
- [阶段 3 跨文件说明](../docs/阶段3/跨文件引用分析与上下文组织.md)提供报告新增字段、阅读顺序与实测结果。
- [分析模块](src/migration_agent/analysis.py)提取静态候选、位置、依据与诊断。
- [阶段 3 说明](../docs/阶段3/只读影响分析与学习检查.md)提供分析范围与命令用法。
- [阶段 4 工具接口与任务隔离](../docs/阶段4/工具接口与任务隔离.md)提供工具命令、任务副本和检查点说明，并记录尚未实现的操作系统沙箱边界。
- [阶段 4 第二步容器执行与样例流程](../docs/阶段4/阶段4第二步执行与验收.md)说明 Docker worker 准备、容器限制、完整迁移流程和真实容器验收结果。
- [阶段 5 单任务 Agent](../docs/阶段5/单任务Agent完整流程.md)说明模型客户端、工具协议、LangGraph 图、预算、轨迹和确定性回放。
- [阶段 6 持久化、任务模型与 interrupt](../docs/阶段6/持久化与任务模型.md)说明任务、运行、事件、产物表、状态机、租约、PostgreSQL 迁移、LangGraph interrupt、checkpointer、2B 恢复持久化、2C 跨进程 AgentService/CLI、2D `preflight_resume` 对账，以及第 3～4 步的 Celery/Redis 调度、心跳恢复、trace 入库与协作取消。
- `src/migration_agent/storage/` 包含状态机、SQLAlchemy 模型、数据库配置和事务性仓储。
- `src/migration_agent/agent/checkpointer.py` 提供 PostgreSQL saver 的 DSN 转换、连接生命周期和显式 setup。
- `src/migration_agent/agent/` 包含模型、工具分派、图、预算、验收和任务编排模块。
- [基线实验](../docs/阶段2/迁移基线实验报告.md)提供双任务复现与实际结果。
- [阶段 8 系统评测报告](../docs/阶段8/系统评测报告.md)与[评测结果](../docs/阶段8/评测结果.json)记录固定任务集、方案对照、失败分类与费用口径；[部署与运维](../docs/阶段8/部署与运维.md)、[部署验收结果](../docs/阶段8/部署验收结果.json)、[演示操作脚本](../docs/阶段8/演示操作脚本.md)记录部署、备份恢复和演示材料。
- `src/migration_agent/cli.py` 处理命令行参数和输出。
- `src/migration_agent/repository.py` 读取仓库根目录、提交和修改状态。
- `tests/test_repository.py` 使用临时仓库验证正常与失败情况。
- [阶段 2 学习说明](../docs/阶段2/工程基础与学习检查.md)提供完整阅读顺序与检查问题。
- [项目说明](../README.md)提供项目背景与全部文档入口。
