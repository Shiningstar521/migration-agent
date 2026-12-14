# 阶段 5 第 1 步 模型接入与 LangGraph 骨架

更新日期为 2026-12-11。阶段 5 的目标是完成一个命令行可运行的单任务迁移 Agent：模型读取结构化工具结果，提出计划，等待人工确认，执行修改，依据独立验收结果修复或结束，并记录调用预算与完整轨迹。

本步已完成模型客户端、工具协议、LangGraph 图和本地确定性回放，并使用 `deepseek-flash` 完成真实鉴权、工具调用和固定样例迁移。计划拒绝、预算耗尽和工具失败场景也已记录，阶段 5 验收完成。

## 已实现内容

实现位于 `backend/src/migration_agent/agent/`：

| 文件 | 职责 |
| --- | --- |
| `model.py` | DeepSeek OpenAI 兼容客户端、消息与工具调用类型、token 用量 |
| `budget.py` | 模型调用、工具调用、修复轮数、token 与时间预算，返回稳定停止原因 |
| `trace.py` | 事件轨迹与 JSON 导出 |
| `state.py` | LangGraph 状态结构 |
| `toolbox.py` | 工具 JSON Schema、参数校验、有界结果和工具分派 |
| `validation.py` | host / Docker 两种独立验收执行方式 |
| `graph.py` | `plan → confirm → execute → verify → finalize` 图与条件边 |
| `runner.py` | 任务副本、分析上下文、模型/确认/验收注入、产物持久化 |

命令行入口为 `migration-agent agent run`，固定样例脚本为 `scripts/run_agent_sample.py`，无需模型的确定性回放为 `scripts/run_agent_replay.py`。

## 图结构

```text
START
  │
  ▼
plan       模型只能调用 submit_plan，提交迁移计划
  │
  ├─ 无效/预算耗尽 ──────────────────────────────► finalize
  ▼
confirm    LangGraph interrupt（严格 ConfirmationDecision schema）；CLI 兼容模式自动展示并 resume
  │
  ├─ 拒绝 ─────────────────────────────────────► finalize
  ▼
execute   模型可 read_file/search_text/apply_patch/run_tests/
  │       generate_diff/create_checkpoint，多轮工具调用
  ▼
verify    系统复制外部验收契约，独立执行；成功后创建检查点
  │
  ├─ 失败且未超过修复轮数 ──► execute（把失败输出反馈给模型）
  └─ 成功/达到上限 ────────► finalize
```

关键边界：

- 计划阶段不提供编辑工具，模型无法在确认前修改代码。
- 验收契约在 `verify` 时才临时复制进任务副本，执行后立即删除；模型不能修改契约。
- `run_tests` 调用同一契约供模型自查，但最终 `verify` 会重新执行一次。
- 工具结果单条最多 20,000 字符；消息总长超过 120,000 字符时，旧的工具结果会被替换为占位文本，保留最近结果。
- 预算耗尽、计划拒绝、模型格式错误、工具连续失败、修复轮数用尽都有独立状态和停止原因。

## 工具协议

计划阶段：`submit_plan`。

执行阶段：

| 工具 | 约束 |
| --- | --- |
| `read_file` | 任务根目录内相对路径；单文件上限 20 MB；默认返回 200 KB，结果再受 20,000 字符预算限制；用 `offset` 继续 |
| `search_text` | 默认 `**/*.py`，最多 200 条 |
| `apply_patch` | 统一 diff，所有文件匹配后原子写入，保留原文件权限 |
| `run_tests` | 运行注册的外部验收命令，不执行模型提供的任意命令 |
| `generate_diff` | 相对初始快照生成业务 diff |
| `create_checkpoint` | 在任务副本中创建本地 Git 检查点 |

所有工具仍复用阶段 4 的 `ToolResult` 错误结构和路径/补丁安全限制。

## 本步验证

测试使用脚本化模型注入 `run_agent`，不访问网络：

- 全量测试 106 项：105 项通过、1 项跳过（POSIX 权限测试在 Windows 跳过），其中 28 项为本步新增的 Agent 与验收隔离测试。
- 覆盖：计划 → 补丁 → 独立验收成功、计划拒绝、模型调用预算耗尽、验收失败后修复成功、工具连续失败终止、模型不调用工具时的格式错误、上下文无法裁剪时停止、内部错误分类、非 Python 源文件哈希、仓库 `conftest.py` 和 `pytest.py` 劫持拦截、`missing_path` 探测不消耗失败预算、成功工具调用重置连续失败、范围过滤与核心文件、`list_files`、hunk 正确 header、输出截断逐 call 回错误、`replace_text` 精确替换和歧义/越界拒绝。
- `uv run --locked ruff check src tests scripts` 与格式检查通过。

真实目标环境的确定性回放：

```powershell
uv run --locked python scripts/run_agent_replay.py
```

本轮结果：

- `status=success`，`stop_reason=validation_passed`；
- 独立契约 `10 passed`，退出码 0；
- 变更 `sample_app/models.py`、`sample_app/service.py`；
- 创建检查点 `21bd7a4f…`（任务目录 `backend/work/agent-tasks/302e39e8…`）；
- `source_unchanged=true`；
- 3 次模型调用、1 次工具调用、315 tokens。

该回放不调用 DeepSeek，只用脚本化模型验证图、工具、任务副本、真实 target 环境和独立契约能够串通；它已在验收隔离加固后重新运行通过。

## 真实 DeepSeek 验证

### 已运行结果

2026-12-11 使用 `deepseek-flash` 完成真实运行：

- smoke：`finish_reason=tool_calls`，调用 `echo`，354 tokens；
- 固定样例：`status=success`、`stop_reason=validation_passed`；
- 独立契约 `10 passed`，退出码 0；
- 变更 `sample_app/models.py`、`sample_app/service.py`，检查点 `41af3350…`；
- `source_unchanged=true`；
- 9 次模型调用、10 次工具调用、55,520 tokens（50,238 prompt + 5,282 completion），耗时 156 秒。

轨迹展示了完整的工具反馈循环：先读取两个源文件，两次搜索，第一次 `apply_patch` 因 hunk 行数不匹配被拒绝，模型在下一轮修正后应用成功；随后重新读取文件、运行 `run_tests`（10 passed）、生成 diff。`execute` 节点达到 8 轮上限后进入独立验收，验收通过。预算剩余 4,480 tokens，余量很小。

模型提交的计划覆盖了 `Optional` 默认值、可变默认值、alias 配置、`each_item` 验证器语义和错误类型差异；补丁通过独立契约。结构化记录见[阶段 5 第一步验收结果](阶段5第一步验收结果.json)，轨迹位于任务目录 `backend/work/agent-tasks/a17b69f8fe7b4cf199a73850206dcef8/artifacts/agent-trace.json`。

该真实运行发生在验收隔离加固前，并使用旧的 60,000 token / 8 轮执行默认值。加固后的确定性回放已通过。

加固后的第一次真实重跑（任务 `3c30b814…`）没有成功：模型读取了仓库中不存在的 `requirements.txt`、`pyproject.toml`、`setup.py`，3 次 `missing_path` 加上 1 次补丁格式错误被累计成 4 次工具失败，模型还没来得及修正补丁就被终止。最终 `status=tool_failure`，独立验收 `2 failed, 8 passed`，仓库没有产生补丁。

修复为只统计**连续的非探索型失败**：

- 任何成功的工具调用重置计数；
- `missing_path` 视为正常探测，不计入失败；
- 补丁格式错误、未知工具、无效参数和策略拒绝仍然计数。

新增了“缺失文件探测不消耗失败预算”和“成功工具调用重置连续失败”两个测试。修复后重跑成功（任务 `0d554ba1…`）：

- `status=success`、`stop_reason=validation_passed`；
- 独立契约 `10 passed`，检查点 `d3f79fc2…`，`source_unchanged=true`；
- 11 次模型调用、18 次工具调用、98,753 tokens、44 秒；
- 模型在第 10 个执行轮返回无工具调用后自然停止，没有因轮数上限被截断；模型调用为 11/12，余量较小；
- 补丁使用 `Annotated[str, AfterValidator(...)]` 保持 per-item 标签规范化语义，并通过全部验收。

### 重新运行

密钥只通过环境变量配置，不写入仓库或文档。Windows PowerShell 中执行：

```powershell
$env:DEEPSEEK_API_KEY = "<你的密钥>"
uv run --locked python scripts/smoke_deepseek.py
```

`smoke_deepseek.py` 只验证鉴权、模型访问和一次工具调用，不修改任务目录。通过后再运行固定样例：

```powershell
uv run --locked python scripts/run_agent_sample.py --yes
```

默认使用 `deepseek-flash`。可用 `DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL`、`DEEPSEEK_TIMEOUT` 覆盖。先用 `smoke_deepseek.py` 确认该型号支持工具调用；如果返回格式或工具调用不符合预期，记录实际行为后再决定是否回退到 `deepseek-chat`。

## 人工接管与预算失败演示

### 人工拒绝计划

执行 `scripts/run_agent_sample.py` 时不加 `--yes`，CLI 打印计划、`plan.validation` 的说明和实际验收配置；输入 `n` 后：

- `status=plan_rejected`，`stop_reason=plan_rejected`；
- `confirmed=false`，未进入执行或验收；
- `changed_files=[]`，`source_unchanged=true`；
- 1 次模型调用、2,385 tokens，任务目录 `backend/work/agent-tasks/a01f07a8…`。

该场景演示了人工确认拒绝后不修改代码的接管路径。

### 预算耗尽

执行 `scripts/run_agent_sample.py --yes --max-model-calls 0`：

- `status=budget_exhausted`，`stop_reason=model_call_limit`；
- 0 次模型调用、0 次工具调用，未发起网络请求；
- `changed_files=[]`，`source_unchanged=true`；
- 任务目录 `backend/work/agent-tasks/68d03fa3…`。

预算在第一次模型请求前生效，证明调用上限是硬停止条件。

## 产物与失败处理

每个任务目录下的 `artifacts/` 包含：

- `analysis.json`、`context.json`：初始分析与上下文；
- `agent-trace.json`：计划、模型响应、工具调用、确认、验收、修复与预算事件；
- `agent-result.json`：最终状态、计划、验收结果、diff、用量与停止原因；
- `agent.diff`：业务差异；
- `agent-validation-host/` 或 `migration-agent-*/`：验收日志与容器记录。

失败时保留完整任务副本、轨迹和未提交改动，便于人工接管。

## 验收与运行加固

针对真实运行后的审查，补了以下边界：

### 验收独立性

- 补丁层拒绝修改 `conftest.py`、`pytest.ini`、`pytest.py`、`tox.ini`、`setup.cfg`、`sitecustomize.py`、`usercustomize.py`，按文件名匹配任意层级。
- 契约、空 `pytest.ini` 和启动包装器放在任务副本的随机 `.agent_acceptance_*` 子目录；pytest 使用 `-c` 和 `--confcutdir`，不会加载仓库根 conftest 或配置。
- 运行前把仓库中的 `conftest.py`、`pytest.ini`、`tox.ini`、`setup.cfg`、`sitecustomize.py`、`usercustomize.py` 移到任务外备份目录，运行后恢复；被移动的路径记录在 `validation.stripped_infrastructure`。
- 启动包装器先导入 pytest，再把仓库加入 `sys.path`，防止仓库用 `pytest.py`、`pluggy.py` 等模块劫持测试框架。
- 测试直接复现了 `conftest.py` 和 `pytest.py` 劫持：旧方式通过，隔离方式失败。

### 预算与上下文

- `max_tokens` 默认 200,000；`max_execute_turns`、`max_plan_attempts`、`max_tool_failures`、`max_context_chars` 全部进入 `AgentBudget` 和 CLI/样例脚本。
- `_shrink_messages` 不再用更长的占位符替换短结果；无法降到上限时返回 `over_limit`，图以 `context_limit` 停止，不发送超限请求。

### 错误分类与完整性

- 输入/环境错误仍是 `workflow_error`；模型错误是 `model_error`；未预期异常是 `internal_error`，traceback 写入 `agent-trace.json`。
- `source_unchanged` 现在哈希源目录下所有常规文件，排除 `.git`、`.venv`、缓存、`work` 等生成目录。
- 计划确认界面标注 `plan.validation` 仅供参考，并显示实际验收配置；结果 JSON 带 `acceptance` 字段。

### 范围、提示与补丁诊断

- 任务副本仍复制完整仓库，`task.json` 记录 `copy_mode: "full"`、`source_commit`、`scope` 和 `core_files`；审计时可以还原任务范围。
- `select_context` 先按 scope 过滤，再按优先级排序；`list_files`、`read_file`、`search_text` 和 `apply_patch` 都读取 task.json 的 scope。读取/search 默认只访问 scope 内文件，补丁越界返回 `path_out_of_scope`。
- `--core-file` 保证契约入口文件进入上下文；当前先用 CLI 参数，后续可以从契约 import 反推。
- 在 fastapi-pagination 的 `original` 上执行 scoped select-context：20 个文件、38,881 字节、0 个 examples、`api.py` 已进入；未加 scope 时 examples 占 11 个名额。
- prompt 现在列出已提供完整内容的文件，要求不要重复读取，并明确用 `list_files` 而不是 `search_text('.')` 枚举文件。
- hunk 计数错误会返回正确的 `suggested_header`；`finish_reason=length` 时不执行工具调用，但为每个 `tool_call_id` 返回 `output_truncated` 的工具消息，避免协议损坏。
- 新增 `replace_text(path, old, new, replace_all)`：精确文本替换，默认要求唯一匹配，越界和测试基础设施路径硬拒绝，写入原子并保留文件模式。系统提示要求小改动优先使用它，`apply_patch` 错误也提示这一选项。

### 审查修复（P0）

- `apply_patch` 对新增行统一使用 `rstrip("\r\n") + newline`，修复无尾换行时两行粘连和 CRLF 时多出 `\r` 的静默损坏；新增两种回归测试。
- 工具结果超过 20,000 字符时不再截断 JSON 字符串，而是返回合法 JSON，带 `truncated`、内容/输出尾部、`next_offset` 等字段。`read_file` 支持 `offset`，可分段读取；`run_tests` 保留 stdout/stderr 尾部；图只按解析后的 `ok` 计数，不再把截断误判为工具失败。
- host 验证启动子进程时剥离 `*_API_KEY`、`*_TOKEN`、`*_SECRET` 等敏感环境变量；`DEEPSEEK_*` 也全部移除。host 模式仍不是安全沙箱，只适用于可信仓库；Docker 模式仍是隔离路径。
- 新增测试覆盖：无尾换行/CRLF 补丁、read_file offset、敏感环境剥离、大结果合法 JSON、run_tests 尾部截断、连续截断读取不计失败。

### 审查修复（P1）

- `_parse_patch` 的文件头判定改为 `--- ` 且下一行 `+++ ` 的双条件；hunk 内层循环也只在双条件成立时结束。删除一行 `-- foo` 的合法补丁不再被误判为文件头，新增回归测试。
- 文件数上限统一为 `MAX_TASK_FILES = 20_000`，`create_task_workspace`、`capture_snapshot` 和 `_iter_files` 使用同一常量；`list_files` 仍按 `max_files` 返回有界结果。
- runner 的精确异常捕获加入 `ToolError`，映射为 `workflow_error`，并在结果中写入 `error_code`；文件数超限不再表现为 `internal_error`。
- `apply_patch` 和 `replace_text` 捕获 `OSError`/`UnicodeError`，返回 `write_error`/`encode_error` 并保留路径；`apply_patch` 记录已写入文件列表，避免部分写入后丢失定位信息。
- 新增测试覆盖：删除 `-- foo` 行、apply_patch/replace_text 写入失败、runner 将 ToolError 映射为 workflow_error。

### 审查修复（P2）

- 删除 `_shrink_messages` 中不可达的第二遍字符截断；第一遍整体替换已保证不会把 JSON 从中间切断。
- OpenAI SDK 显式设置 `max_retries=3`，可通过 `DEEPSEEK_MAX_RETRIES` 覆盖；配置值记入 `run_start` trace 和结果 JSON。SDK 自身负责 429/5xx 的指数退避。
- Docker bind-mount 源路径包含逗号时明确返回 `invalid_mount`，不再让 `--mount` 参数在 daemon 侧解析失败。
- `_source_fingerprint` 记录不可读文件；任一哈希错误都会使 `source_unchanged=false`，不再静默跳过。
- `create_task_workspace` 使用 `stat` 计数后直接复制，避免每个文件读两次。
- `Toolbox` 接受与图相同的 validation runner；`run_tests` 与最终 `verify` 使用同一注入实现，便于测试和保持一致。
- 新增测试覆盖：Docker 逗号路径、默认/环境重试数、不可读源文件指纹、Toolbox 注入验收。

### fastapi-pagination 首次真实运行

2026-12-11 在 `pagination/original` 上执行了完整副本 + scope 的首次真实运行（任务 `5d98d429…`）：

- 计划覆盖 `GenericModel`、`root_validator(pre=True)`、`Config`、`__fields__`、`Field(example=...)` 等问题，范围正确；
- 模型调用 10 次、工具调用 10 次、178,076 tokens、90 秒；
- 前 6 轮完成了读文件、`list_files`、搜索，没有越界读取；
- 之后连续 4 次 `apply_patch` 格式失败：没有统一 diff 头、hunk 行缺少空格/`+`/`-` 前缀、hunk 计数错误、再次缺少前缀；
- 4 次连续失败触发 `tool_failure_limit`，模型没有得到第 5 次修正机会；
- 仓库未产生补丁，独立验收报的是未修改代码的 V2 `GenericModel` 崩溃。

这不是 token 或模型调用预算问题（10/30、178k/800k），而是 unified diff 格式能力不足。`replace_text` 因此从后备工具变为必需工具。下一次真实运行应显式使用：

```powershell
--max-tool-failures 8
```

并依赖 `replace_text` 做逐文件小改动。

### 第二次真实运行：核心补丁正确，调试代码与 token 上限导致失败

加入 `replace_text` 后再次运行（任务 `d824e866…`）：

- 模型改用 `replace_text` 完成了 9 个文件的修改，`max_tool_failures=8` 没有被触发；
- 29 次模型调用、49 次工具调用、811,385 tokens，超过 800,000 的 token 上限；
- 模型在修复轮里把一段调试自检写进 `fastapi_pagination/__init__.py`，导入 `fastapi.testclient` 时因 target 环境缺少 `httpx` 失败；token 上限在它删除调试代码之前触发；
- 最终 `status=budget_exhausted`、`stop_reason=token_limit`，独立验收失败。

诊断时仅移除 `__init__.py` 的调试自检，保留模型另外 8 个文件的迁移改动，独立契约 **8 项全部通过**。这说明核心迁移补丁是正确的，失败来自调试脚手架和实验预算，而不是迁移逻辑。

已加入系统提示：不得向仓库添加调试代码、打印语句、自检或临时测试脚手架；验收契约即完成标准，不要添加额外的自检或可选测试客户端。下一次运行建议：

```text
max_model_calls 40
max_execute_turns 25
max_tokens 1,200,000
max_tool_failures 8
```

### 第三次真实运行：端到端成功

2026-12-12 使用稳定源码 `backend/work/pagination-source` 和上述预算重跑（任务 `10adafd9…`）：

- `status=success`、`stop_reason=validation_passed`；
- 独立契约 **8 passed**，检查点 `b18ec885…`，`source_unchanged=true`；
- 26 次模型调用（计划 1 + 执行 25），57 次工具调用：`replace_text` 38、`run_tests` 9、`list_files` 3、`read_file` 4、`search_text` 2、`apply_patch` 1；
- 812,377 tokens（prompt 777,630 + completion 34,747），251.9 秒；
- 只有 1 次 `apply_patch` 格式失败和 1 次越界 `read_file(pyproject.toml)`；没有留下调试代码；
- 8 个文件被修改，约 39 次编辑操作（4.9 次/文件）；
- 执行轮数达到 25 轮上限，但独立验收通过；模型调用 26/40、token 812k/1.2M；
- prompt token 斜率约 1,526/轮，和此前估算同量级。

这是第一个无需人工清理、由 Agent 自己完成的真实仓库端到端成功。轮数上限仍是瓶颈：模型用满 25 轮，靠独立验收收尾；更大仓库应考虑分批执行或提高执行轮数。

### 第四次真实运行：审查修复后复跑

2026-12-12 在 P0/P1/P2 修复后，使用相同源码、scope、core files 和预算复跑（任务 `ecc05c50…`）：

- `status=success`、`stop_reason=validation_passed`；
- 独立契约 **8 passed**，检查点 `d8abf768…`，`source_unchanged=true`；
- `model_retries=3` 已记录；
- 26 次模型调用（计划 1 + 执行 25），51 次工具调用：`replace_text` 36、`run_tests` 10、`list_files` 1、`read_file` 2、`search_text` 1、`apply_patch` 1；
- 881,371 tokens（prompt 850,484 + completion 30,887），149.5 秒；
- 1 次 `missing_path`、1 次 `invalid_patch`；没有调试代码；
- 8 个文件被修改，37 次编辑操作（约 4.6 次/文件）；prompt token 斜率约 1,606/轮；
- 执行轮数再次达到 25 轮上限，但独立验收通过。

这次复跑证明 P0/P1/P2 修复没有破坏真实迁移：补丁换行、结构化截断、host 环境、文件头判定、文件上限、写入错误和显式重试均在实际运行中生效，且仍无需人工清理。

## Docker 回放结果（2026-12-12）

已生成包含 P0/P1/P2 修复、scope、`list_files`、`replace_text` 和 Agent 模块的 stage-5 部署包：

```text
backend/work/vm-deployment/migration-agent-backend-stage5.tar.gz
SHA-256: e42eea049a19617b3429a031d7004394199c1603ce5d900a9e83f5962655b460
payload files: 34
```

包内 34 个文件与当前工作区逐字节一致，`scope.py` 和 `run_agent_replay.py` 已包含。该归档哈希只用于传输校验；内容一致性以包内 `SHA256SUMS` 为准。

上传到 `~/migration-agent-upload/migration-agent-backend-stage5.tar.gz` 后，在 Ubuntu 执行：

```bash
cd "$HOME/migration-agent-project/backend"
sha256sum "$HOME/migration-agent-upload/migration-agent-backend-stage5.tar.gz"
tar -xzf "$HOME/migration-agent-upload/migration-agent-backend-stage5.tar.gz" -C .
sha256sum -c SHA256SUMS
uv sync --locked --python 3.12.3
uv run --locked python scripts/run_agent_replay.py --mode docker
```

不需要密钥；runner 镜像不包含 Agent 代码，不需要重建。2026-12-12 实际执行结果：

- `status=success`、`validation.mode=docker`；
- 10 项样例契约通过（`10 passed in 0.17s`），`returncode=0`，stderr 为空；
- `source_unchanged=true`，检查点 `78d04b17…`；
- 任务目录 `backend/work/agent-tasks/f76146c9…`，容器 `migration-agent-f569e72a21dd`；
- 容器耗时 1.886 秒；
- 容器命令使用 `/workspace/.agent_acceptance_624d016e…/acceptance_runner.py`、`-c …/pytest.ini` 和 `--confcutdir …/.agent_acceptance_624d016e…`；
- 资源限制：`network=none`、`memory=1g`、`cpus=1.0`、`pids=128`、`read_only_root_and_source=true`；
- `stripped_infrastructure=[]`，因为样例仓库没有 conftest/pytest.ini；剥离逻辑由单元测试覆盖；
- 产物包含 `result.json`、`stdout.log`、`stderr.log`、`analysis.json`、`context.json`、`agent.diff`、`agent-trace.json`、`agent-result.json`。

该回放使用脚本化模型，验证的是隔离验收路径，不是真实模型行为；真实模型 host 运行已在上一节通过。

真实仓库复跑使用稳定源码 `backend/work/pagination-source`，scope 为 `fastapi_pagination/**`，排除 `fastapi_pagination/ext/**`，core files 为 `__init__.py`、`api.py`、`bases.py`、`default.py`；预算为 1.2M tokens、40 次模型调用、25 个执行轮、8 次工具失败。完整命令记录在本次会话和阶段计划中。

## 当前局限

- 人工确认已改为 LangGraph interrupt；`run_agent` 为兼容 CLI/测试会自动 resume，阶段 6 第二步 2C 已通过 `AgentService`/CLI 完成跨进程恢复和 `PostgresSaver` 接线。
- `deepseek-flash` 的真实工具调用、样例迁移和 fastapi-pagination 真实仓库迁移均已验证；计划质量目前来自一个样例和一个真实仓库。
- 加固后的样例重跑已成功：11/12 模型调用、10/10 执行轮、98,753 tokens；模型调用上限接近用满，更大任务应显式提高 `--max-model-calls` 或 `--max-execute-turns`。
- fastapi-pagination 第三次真实运行和 P0/P1/P2 后的第四次复跑均端到端成功：8/8 契约、无调试代码、无需人工清理；两次都用满 25 个执行轮，靠独立验收收尾。真实仓库仍只有一个，跨仓库泛化未验证。
- 真实运行的编辑操作约 4.6–4.9 次/文件，prompt token 斜率约 1,526–1,606/轮；更大仓库需要评估分批执行、上下文裁剪和预算默认值。
- host 验收会输出无害的 `VIRTUAL_ENV` 不匹配警告，因为后端虚拟环境处于激活状态，而 `uv run --project` 使用 target 环境。
- Docker 回放已通过：10 项样例契约、只读挂载、非 root、无网络和资源限制均已确认；回放使用脚本化模型，真实模型仍在 host 模式验证。
- 上下文裁剪只替换旧工具结果，没有模型摘要；无法降到上限时会以 `context_limit` 停止。
- 单个任务只登记一个验收契约，尚未支持多命令验收和环境安装步骤。
- `read_file` 单个文件上限为 20,000,000 字节；超过上限仍返回 `byte_limit`，需要拆分文件或使用检索工具。

## 复核修正（2026-12-13）

- `read_file` 原先只能读取不超过 `max_bytes` 的文件。现在文件读取上限为 20,000,000 字节，`max_bytes` 改为“本次返回内容的编码字节预算”，`offset` 仍是解码后的字符偏移，可用 `next_offset` 继续读取大文件；新增 `content_bytes` 表示本次返回的编码字节数。
- 多字节字符按编码边界截断，不会返回半个字符；如果 `max_bytes` 小于下一个字符的编码长度，返回 `byte_limit` 而不是原地循环。
- host 验证子进程会剥离 `MIGRATION_AGENT_` 前缀和 `_KEY` 后缀；`MIGRATION_AGENT_DATABASE_URL` 等数据库连接串不再进入被验证仓库的测试进程。`run_validation` 的 reader `join` 增加 10 秒超时，与 Docker 路径一致。
- 新增测试覆盖 500KB 文件分页、UTF-8 多字节边界、过小字节预算、内部文件上限和敏感环境变量剥离。
- 2026-12-14：`confirm` 节点改为 LangGraph interrupt；新增 PostgreSQL checkpointer 工厂、`stop_at_confirmation` 暂停路径和自动 resume 适配器，现有 CLI/测试行为保持不变。
- 2026-12-14：confirm interrupt 增加严格 `ConfirmationDecision` response schema（`approved: bool`、额外字段拒绝），schema 暴露给 preflight/status，非法 resume 作为 `ValidationError` 失败。

## 公开仓库前

当前 `uv.lock` 为便于本机安装使用清华镜像。公开 GitHub 前执行：

```powershell
cd backend
$env:UV_DEFAULT_INDEX = "https://pypi.org/simple"
uv lock
uv sync --locked
uv run --locked pytest
```

确认 `uv.lock` 中不再包含 `tsinghua`，并检查 `.env`、密钥、`work/` 产物和文档中的本机绝对路径没有进入版本库。

## 学习检查

1. 为什么计划阶段只给模型 `submit_plan`，而不是同时给编辑工具？
2. `run_tests` 和 `verify` 都执行验收契约，为什么要保留两次？
3. 预算耗尽时图为什么仍可能进入 `verify` 并返回成功？
4. 工具结果超过上限时，当前裁剪策略保留了哪些信息、丢失了哪些信息？
5. 如果模型连续返回无效工具参数，图会在什么时候停止，记录了什么状态？

## 下一步

1. 阶段 5 验收完成：host 样例、真实 fastapi-pagination 和 Docker 回放均已通过；
2. 根据真实 trace 评估执行轮数、分批执行、上下文裁剪和默认预算；
3. 阶段 6 正在进行：2A/2B/2C/2D 已完成 interrupt、checkpointer、恢复持久化、跨进程 AgentService/CLI 和 `preflight_resume` 对账；下一步 FastAPI、Celery/Redis 与故障注入。
