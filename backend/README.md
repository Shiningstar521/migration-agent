# 后端工程

Python 后端、Agent 核心与相关工具放在 `src/migration_agent/`，自动化测试放在 `tests/`。

当前实现了仓库检查、迁移基线驱动器、只读 Pydantic 影响分析，以及阶段 4 的文件工具、补丁、验证和任务副本检查点。项目使用 Python 3.12.15，通过 uv 管理依赖与虚拟环境。

## 安装和检查

在本目录的本地 PowerShell 中运行。

```powershell
uv sync --locked
uv run --locked migration-agent --help
uv run --locked pytest
uv run --locked ruff check src tests scripts
uv run --locked ruff format --check src tests scripts
uv run --locked migration-agent analyze-pydantic benchmarks/pydantic-v2/source
uv run --locked migration-agent migration-docs
uv run --locked migration-agent select-context benchmarks/pydantic-v2/source --max-files 12 --max-bytes 40000
uv run --locked migration-agent tool --help
uv run --locked migration-agent task --help
uv run --locked migration-agent tool validate-docker --help
uv run --locked python scripts/run_sample_workflow.py
```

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
- [阶段 4 第二步容器执行与样例流程](../docs/阶段4/阶段4第二步执行与验收.md)说明 Docker worker 准备、容器限制、完整迁移流程和真实容器验收边界。
- [基线实验](../docs/阶段2/迁移基线实验报告.md)提供双任务复现与实际结果。
- `src/migration_agent/cli.py` 处理命令行参数和输出。
- `src/migration_agent/repository.py` 读取仓库根目录、提交和修改状态。
- `tests/test_repository.py` 使用临时仓库验证正常与失败情况。
- [阶段 2 学习说明](../docs/阶段2/工程基础与学习检查.md)提供完整阅读顺序与检查问题。
- [项目说明](../README.md)提供项目背景与全部文档入口。
