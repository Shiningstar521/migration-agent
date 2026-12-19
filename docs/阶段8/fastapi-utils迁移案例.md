# fastapi-utils 0.2.1 迁移案例

本案例固定到上游提交 `af95ff4a8195caaa9edaa3dbd5b6eeb09691d9c7`。验收范围是 `APIModel` 和 `APISettings`，覆盖别名、对象属性加载、环境变量优先级、赋值校验、文档开关和配置缓存。SQLAlchemy 集成和历史 Poetry 打包流程超出本次验收范围。 [上游固定提交](https://github.com/fastapiutils/fastapi-utils/tree/af95ff4a8195caaa9edaa3dbd5b6eeb09691d9c7) · [验收契约](../../backend/benchmarks/pydantic-v2/acceptance/test_fastapi_utils_contract.py)

## 实测结果

同一份 9 项独立契约在锁定的环境中运行。源环境使用 Pydantic 1.10.21，目标环境使用 Pydantic 2.10.6 和 pydantic-settings 2.16.4。

| 方案 | 独立验收 | 观察 |
| --- | --- | --- |
| V1 源代码与源环境 | 9 通过 | 建立行为基线 |
| 直接切到 V2 | 3 通过、2 失败、4 错误 | 字段名输入与对象加载失败，`BaseSettings` 导入触发错误 |
| `bump-pydantic 0.8.0` | 7 通过、2 失败 | 设置功能通过，字段名输入和对象加载仍失败 |
| 应用真实 Agent 生成的补丁 | 9 通过 | 两个模块均在目标环境通过验收 |

转换工具保留了继承 `BaseConfig` 的旧配置。Agent 在 `APIModel` 改用 `ConfigDict`，保留别名生成并启用字段名输入与对象属性加载。在 `APISettings` 改用 `pydantic_settings.BaseSettings` 和 `SettingsConfigDict`，保留环境变量前缀和赋值校验。 [实际补丁](../../backend/benchmarks/pydantic-v2/patches/fastapi-utils.patch) · [Pydantic V2 迁移指南](https://docs.pydantic.dev/2.10/migration/)

## 模型运行与后验核验

使用 `deepseek-flash` 运行一次，实际记录 **10 次模型调用、10 次工具调用、74,939 Token、23.95 秒**。运行结束时已生成上述补丁，源目录指纹保持一致。原始运行在 Windows 上创建验收文件时因路径过长返回 `validation_error`。缩短随机验收文件名后，在同一任务工作区复跑独立契约，9 项全部通过。随后从固定上游归档重新应用原始补丁，得到相同的验收结论。这组数据记录的是一次候选补丁和后验核验，无法估计真实模型通过率。

| 记录 | 运行 ID |
| --- | --- |
| 源环境、直接升级、转换工具 | `20261219T035041Z-e1f894d4` |
| 真实模型生成补丁 | `20261219T035051Z-f65c7f1c` |

## 无密钥复现

在 `backend/` 执行。评测脚本会校验上游归档的 SHA-256，复制独立候选目录并验证源快照和契约完整性。

```sh
uv run --locked --default-index https://pypi.org/simple python scripts/run_evaluation.py --tasks fastapi_utils --methods source_baseline,direct_upgrade,codemod,reference_patch
```

运行报告存放在 `backend/artifacts/evaluation/<run_id>/report.json`。GitHub CI 执行源环境和补丁复验，任一验收失败都会使该步骤失败。
