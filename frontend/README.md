# 前端工程

阶段 7 前端：React 19 + TypeScript + Vite + Ant Design + React Router + 本地打包 Monaco Diff Editor。

## 命令

在 `frontend/` 目录执行：

```powershell
npm install
npm run dev
npm run lint
npm run typecheck
npm run test
npm run build
npm run test:e2e
```

- `npm run dev`：默认将 `/api` 代理到 `VITE_API_TARGET`（默认 `http://127.0.0.1:8000`），可在 `.env` 或命令环境中覆盖。
- `VITE_API_BASE` 默认 `/api`。
- E2E 使用系统 Chrome/Edge 作为浏览器（`PLAYWRIGHT_BROWSER_PATH` 可覆盖，自动探测 Chrome/Edge 常见路径），不需要 `npx playwright install chromium`。
- E2E 的 `webServer` 会启动 `backend/scripts/frontend_e2e_server.py`（端口 8765，SQLite + 脚本化模型 + 真实 host 验收）和 Vite（端口 5173），临时目录为 `e2e/.tmp/`（已忽略）。

## 页面

- `/tasks` 任务列表
- `/tasks/new` 新建任务（支持 `?from=<task_id>` 预填）
- `/tasks/:taskId` 任务详情（计划确认、取消、恢复、SSE 事件）
- `/tasks/:taskId/review` 结果审查（Monaco Diff、验证结果、产物下载/导出补丁）

访问令牌只保存在当前标签页 `sessionStorage`；后端未配置 `MIGRATION_AGENT_API_TOKEN` 时留空即可。

完整说明与验证结果见 `../docs/阶段7/前端与端到端交互.md`。
