# 阶段 6.5 故障注入验收证据

本目录保存 `scripts/run_fault_injection.py` 三次真实 worker 进程崩溃实验中可公开复核的脱敏证据，对应汇总结果见 [`../故障注入验收结果.json`](../故障注入验收结果.json)。

## 文件

- `<mode>/worker-crash.log`：第一次 worker 进程在注入点被 `os._exit(137)` 终止前后的日志。
- `<mode>/worker-recovery.log`：租约过期后对账重排、重投并恢复完成的 worker 日志。
- `<mode>/validation.json`：真实 target 环境独立验收契约的结果摘要（passed、returncode、stdout/stderr）。

`mode` 对应三个注入点：

- `before_tool`：模型已返回工具调用、工具尚未产生效果。
- `after_tool`：工具已修改工作区、图 checkpoint 尚未写入。
- `after_checkpoint`：工作区与图 checkpoint 已写入、独立验收尚未运行。

## 脱敏与生成

- 原始日志和任务产物位于被 Git 忽略的 `backend/work/fault-injection/`；本目录只保留脱敏后的摘录。
- 生成脚本会替换项目/后端绝对路径、主机名和 Redis URL，并只把验证结果的关键字段写入 `validation.json`。
- 重新生成：

```powershell
cd backend
uv run --locked --env-file .env python scripts/run_fault_injection.py
```

脚本会同时更新根目录 `docs/阶段6/故障注入验收结果.json` 与本目录下的证据文件。请勿手工写入密钥、数据库连接串或本机绝对路径。
