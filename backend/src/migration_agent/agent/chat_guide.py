"""Static platform usage guide injected into the task chat assistant context."""

PLATFORM_GUIDE = """平台用途：本平台面向 Python 仓库的依赖升级与迁移（首项任务为 Pydantic V1 -> V2），通过只读分析生成计划，人工确认后在隔离任务副本中修改代码并执行独立验收，源仓库保持只读。

任务状态含义：
- pending：草稿，尚未开始执行，可编辑、删除或点击「开始任务」。
- queued：已入队，等待 worker 领取。
- running：正在执行；可请求协作式暂停或取消。
- awaiting_confirmation：迁移计划已生成，等待人工批准或拒绝。
- paused：任务已暂停（用户暂停或预算耗尽）；检查点与已用预算已保存，可原地继续或取消。
- interrupted：worker 租约过期或进程中断，已保留检查点，可恢复任务。
- succeeded：执行完成并通过独立验收。
- failed：执行失败（例如模型错误、验收失败等非预算原因）。
- cancelled：任务已取消。

使用流程：新建草稿 -> 填写来源仓库与验收契约 -> 开始任务 -> worker 生成迁移计划 -> 批准或拒绝计划 -> 执行与独立验收 -> 在结果审查中查看 Diff、验收结果与产物 -> 导出 agent.diff 补丁。运行中可在模型/工具边界协作式暂停与继续。
预算项：模型调用次数、工具调用次数、Token、执行时间、修复轮数、执行轮数、计划尝试、工具失败与上下文长度等；预算耗尽时任务进入 paused 状态（stop_reason 为 budget_topup:<触顶项>）并保留已生成改动与检查点，可在预算提示卡片中追加对应额度后在同一任务上从检查点原地续跑，或取消任务。
事件栏与审查页：右侧「执行事件」实时展示仓储事件与 trace 事件（例如 run_paused 表示等待人工确认，run_pause_requested 表示请求暂停，run_paused_by_user 表示任务已暂停，run_resumed_by_user 表示任务已继续）；结果审查覆盖层/审查页展示文件级 Diff 统计、Monaco Diff、验收结果与产物清单，并支持导出补丁。
部署与访问令牌：本平台默认单机部署，API 默认仅允许本机回环访问；如后端设置了 MIGRATION_AGENT_API_TOKEN，需要在前端「访问令牌」中填写同一令牌，令牌只保存在当前标签页会话中。不做用户登录与多用户隔离。
"""
