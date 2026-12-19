# fastapi-utils 0.2.1 迁移案例

本案例固定到上游提交 `af95ff4a8195caaa9edaa3dbd5b6eeb09691d9c7`。验收范围是 `APIModel` 和 `APISettings`，覆盖别名、对象属性加载、环境变量优先级、赋值校验、文档开关和配置缓存。下文分别记录模块行为对照和安装 wheel 后的验收。SQLAlchemy 集成与完整上游测试套件超出本案例的验证范围。 [上游固定提交](https://github.com/fastapiutils/fastapi-utils/tree/af95ff4a8195caaa9edaa3dbd5b6eeb09691d9c7) · [验收契约](../../backend/benchmarks/pydantic-v2/acceptance/test_fastapi_utils_contract.py)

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

## 可安装包验收闭环

安装交付由原始 [行为补丁](../../backend/benchmarks/pydantic-v2/patches/fastapi-utils.patch) 和配套 [打包补丁](../../backend/benchmarks/pydantic-v2/patches/fastapi-utils-packaging.patch) 组成。打包补丁把 `pydantic = "^1.0"` 改为 `>=2.10.6,<2.11`，将 `pydantic-settings >=2.16.4,<2.17` 声明为运行依赖，并把 FastAPI 下界设为目标基线验证过的 `0.103.2`。Python 范围是 `>=3.12,<3.13`，构建使用 `poetry-core==2.5.0`。SQLAlchemy 的声明仍是 `^1.3.12`，本案例按上游历史锁使用 `1.3.13`。 [Poetry 构建配置](https://python-poetry.org/docs/pyproject/#poetry-and-pep-517)

上游 `poetry.lock` 对应 V1，从一次性的打包副本中移除。V2 wheel 用 pip 安装，运行和测试依赖由本案例的 [安装约束](../../backend/benchmarks/pydantic-v2/patches/fastapi-utils-install.constraints.txt) 固定。安装流程使用单独的临时 venv，平台的 V2 环境仅用于上文的行为对照。 [pip 约束文件](https://pip.pypa.io/en/stable/user_guide/#constraints-files)

### 复现命令

从本仓库根目录用 PowerShell 7 执行，需要 Git、uv、Python 3.12 和可访问的 PyPI。

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$benchmark = (Resolve-Path 'backend/benchmarks/pydantic-v2').Path
$commit = 'af95ff4a8195caaa9edaa3dbd5b6eeb09691d9c7'
$work = Join-Path ([IO.Path]::GetTempPath()) ("fu-package-" + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $work | Out-Null
$archive = Join-Path $work 'source.zip'
$checkout = Join-Path $work "fastapi-utils-$commit"
$patch = Join-Path $benchmark 'patches/fastapi-utils.patch'
$packaging = Join-Path $benchmark 'patches/fastapi-utils-packaging.patch'
$constraints = Join-Path $benchmark 'patches/fastapi-utils-install.constraints.txt'
$contract = Join-Path $benchmark 'acceptance/test_fastapi_utils_contract.py'
curl.exe -fLsS "https://codeload.github.com/fastapiutils/fastapi-utils/zip/$commit" -o $archive
if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne
    '221feaf137720441a391a979f02b1c025b6e5e05ceaa9eea4f9eab48c70f99fb') {
    throw 'Unexpected upstream archive checksum'
}
tar.exe -xf $archive -C $work
git -C $checkout apply --ignore-space-change --check $patch $packaging
git -C $checkout apply --ignore-space-change $patch $packaging
Remove-Item -LiteralPath (Join-Path $checkout 'poetry.lock')

$base = (uv python find --system 3.12).Trim()
$venv = Join-Path $work 'verify'
$wheelhouse = Join-Path $work 'wheelhouse'
& $base -m venv $venv
$verify = Join-Path $venv 'Scripts/python.exe'
$wheel = Join-Path $wheelhouse 'fastapi_utils-0.2.1-py3-none-any.whl'

Push-Location $work
try {
    & $verify --version
    & $verify -I -m pip --isolated --version
    & $verify -I -m pip --isolated list
    & $verify -I -m pip --isolated wheel --no-deps --wheel-dir $wheelhouse --index-url https://pypi.org/simple $checkout
    & $verify -I -m pip --isolated install -c $constraints --index-url https://pypi.org/simple $wheel pytest
    & $verify -I -m pip --isolated check
    & $verify -I -c 'import sys; from importlib.metadata import version, requires; from pathlib import Path; import fastapi_utils; assert Path(fastapi_utils.__file__).is_relative_to(sys.prefix); assert version("pydantic").startswith("2."); print(fastapi_utils.__file__); print(version("pydantic"), version("pydantic-settings")); print(requires("fastapi-utils"))'
    & $verify -I -m pytest -q -p no:cacheprovider --import-mode=importlib $contract
} finally {
    Pop-Location
}
```

### 实际结果

在 Windows x64 上验证。解释器为 **Python 3.12.15**，新 venv 初始仅安装了 **pip 25.0.1**。解析结果为 **Pydantic 2.10.6**、**pydantic-settings 2.16.4**、FastAPI 0.103.2、SQLAlchemy 1.3.13，pytest 9.2.0。wheel 元数据的 `Requires-Dist` 与打包补丁声明一致。

| 命令 | 退出码 | 关键输出 |
| --- | ---: | --- |
| `git apply --ignore-space-change --check` 和 `git apply --ignore-space-change` | 0 / 0 | 两份补丁通过检查并应用 |
| `uv python find --system 3.12` 和 `python -m venv` | 0 / 0 | 从平台 venv 之外创建独立虚拟环境 |
| `python -I -m pip --isolated wheel --no-deps` | 0 | 构建出 `fastapi_utils-0.2.1-py3-none-any.whl` |
| `python -I -m pip --isolated install -c <约束文件> <wheel> pytest` | 0 | 成功安装 wheel 和锁定依赖 |
| `python -I -m pip --isolated check` | 0 | `No broken requirements found.` |
| `python -I -c <安装位置和版本检查>` | 0 | 从新 venv 的 `site-packages` 导入 |
| `python -I -m pytest -q -p no:cacheprovider --import-mode=importlib <契约文件>` | 0 | 9 项全部通过 |

契约从源码树之外运行，使用与行为对照相同的测试文件。实测覆盖上表中的版本组合；同一声明范围内的其他版本、Linux 容器和完整上游测试套件留待验证。
