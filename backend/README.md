# 后端工程

Python 后端、Agent 核心与相关工具放在 `src/migration_agent/`，自动化测试放在 `tests/`。

当前实现了仓库检查、迁移基线驱动器、只读 Pydantic 影响分析、阶段 4 的文件工具与隔离验证、阶段 5 的 DeepSeek 客户端、工具协议和 LangGraph 单任务流程、阶段 6 第一步的任务/运行/事件/产物持久化与 Alembic 迁移、第二步 2A 的 LangGraph interrupt、PostgreSQL checkpointer 工厂和自动 resume 适配器，2B 的 `run_config`、初始 snapshot、budget/trace 恢复和产物登记接口、2C 的 `AgentService`/CLI 跨进程 run → 确认 → resume，以及 2D 的 `preflight_resume` 对账；`deepseek-flash` 固定样例已通过真实运行。项目使用 Python 3.12.15，通过 uv 管理依赖与虚拟环境。

## 安装和检查

在本目录的本地 PowerShell 中运行。

```powershell
uv sync --locked
uv run --locked migration-agent --help
uv run --locked pytest
uv run --locked ruff check src tests scripts migrations
uv run --locked ruff format --check src tests scripts migrations
uv run --locked --env-file .env alembic upgrade head
uv run --locked --env-file .env alembic current
uv run --locked --env-file .env alembic check
uv run --locked --env-file .env python scripts/setup_checkpointer.py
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
```

`smoke_deepseek.py` 和 `run_agent_sample.py` 需要环境变量 `DEEPSEEK_API_KEY`，不把密钥写入仓库。数据库命令需要 `MIGRATION_AGENT_DATABASE_URL`，本机从被 Git 忽略的 `.env` 加载，模板见 `.env.example`。

真实仓库任务可以用 `--scope-include`、`--scope-exclude`、`--core-file` 和 `--source-commit` 限定范围；范围会写入 `task.json`，并由 `list_files`、`read_file`、`search_text` 和 `apply_patch` 执行。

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
- [阶段 6 持久化、任务模型与 interrupt](../docs/阶段6/持久化与任务模型.md)说明任务、运行、事件、产物表、状态机、租约、PostgreSQL 迁移、LangGraph interrupt、checkpointer、2B 恢复持久化、2C 跨进程 AgentService/CLI 和 2D `preflight_resume` 对账。
- `src/migration_agent/storage/` 包含状态机、SQLAlchemy 模型、数据库配置和事务性仓储。
- `src/migration_agent/agent/checkpointer.py` 提供 PostgreSQL saver 的 DSN 转换、连接生命周期和显式 setup。
- `src/migration_agent/agent/` 包含模型、工具分派、图、预算、验收和任务编排模块。
- [基线实验](../docs/阶段2/迁移基线实验报告.md)提供双任务复现与实际结果。
- `src/migration_agent/cli.py` 处理命令行参数和输出。
- `src/migration_agent/repository.py` 读取仓库根目录、提交和修改状态。
- `tests/test_repository.py` 使用临时仓库验证正常与失败情况。
- [阶段 2 学习说明](../docs/阶段2/工程基础与学习检查.md)提供完整阅读顺序与检查问题。
- [项目说明](../README.md)提供项目背景与全部文档入口。
