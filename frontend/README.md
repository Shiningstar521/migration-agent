# Migration Agent 前端

基于 `原型/` 重建的 React 19 + TypeScript + Vite 8 + Tailwind CSS v4 前端，接入真实 FastAPI/SSE/对话流接口。详细设计与验收记录见 `../docs/改版说明/全量改版说明.md`。

## 技术栈

- React 19、TypeScript、Vite 8、React Router 8
- Tailwind CSS v4（设计 token 在 `src/styles/theme.css`，离线系统字体栈，不加载外部字体/CDN）
- Radix Dialog / DropdownMenu / Collapsible / Tooltip 原语 + 自定义 UI 包装
- 本地打包 `monaco-editor`（`src/monaco.ts`、`src/monacoTheme.ts`，主题 `migration-paper`）
- Vitest + Testing Library、Playwright（使用系统 Chrome/Edge）

## 命令

```powershell
npm install
npm run dev        # http://localhost:5173，/api 代理到 VITE_API_TARGET
npm run lint       # oxlint
npm run typecheck  # tsc --noEmit
npm run test       # Vitest（25 files / 138 tests）
npm run build      # tsc --noEmit && vite build
npm run test:e2e   # Playwright（20 tests；自动启动 8765 确定性后端与 5173 Vite）
```

环境变量见 `.env.example`：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `VITE_API_BASE` | `/api` | API 路径前缀 |
| `VITE_API_TARGET` | `http://127.0.0.1:8000` | Vite `/api` 代理目标 |

本地联调确定性后端：

```powershell
cd ../backend
uv run --locked python scripts/frontend_e2e_server.py serve --port 8765 --work-dir ../frontend/e2e/.tmp
cd ../frontend
$env:VITE_API_TARGET = "http://127.0.0.1:8765"; npm run dev -- --host 127.0.0.1 --port 5173
```

## 路由

| 路由 | 页面 |
| --- | --- |
| `/` | Landing |
| `/app` | 工作区欢迎页 |
| `/app/settings/model` | 模型设置 |
| `/app/tasks/new` | 新建草稿（`?from=&retryReason=` 预算重试预填） |
| `/app/tasks/:taskId/edit` | 编辑草稿 |
| `/app/tasks/:taskId` | 三栏任务页（`?run=`、`?review=1`） |
| `/app/tasks/:taskId/review` | 结果审查全页（`?run=`） |
| `/tasks*` | 旧路由重定向到 `/app/*` 并保留查询参数 |

## 目录

```text
src/
  api/            client.ts、endpoints.ts、mappers.ts、events.ts、chatStream.ts、types.ts
  providers/      ModelSettingsProvider.tsx（仅挂载在 /app 布局路由）
  hooks/          useTaskWorkspace、useTaskRunData、useTaskActions、useRunEventStream、
                  useChatStream、useReviewData、useTaskList、useModelSettings 等
  lib/            纯逻辑：diff、diffStats、validation、runActions、composerAction、
                  budgetRetry、eventLabels、preflightMessages、taskForm、modelPresets 等
  components/     ui/、layout/、chat/、events/、review/、settings/、task/
  pages/          Landing、Welcome、ModelSettings、TaskCreate、TaskWorkspace、Review、NotFound
  styles/theme.css  设计 token、字体栈、focus-visible、reduced-motion、滚动条
  monaco.ts、monacoTheme.ts
e2e/              support.ts、flows.spec.ts、controls.spec.ts、resilience.spec.ts、visual.spec.ts
tests/            Vitest + Testing Library 单测与 fixtures
```

## 关键约定

- 颜色/尺寸使用 `theme.css` token 与 Tailwind 类名，不在组件内写原始十六进制色值（Monaco 主题除外）。
- 页面与组件文件保持 ≤300 行（`src/api/types.ts` 为纯类型定义，单独例外）。
- 访问令牌只保存在 `sessionStorage`（键 `migration-agent-token`）；不在前端保存模型 API Key。
- SSE 使用 `fetch` 流式读取携带 Bearer 与 `Last-Event-ID`，断线退避重连并补取漏掉事件；对话流与任务事件流均在切换任务时做会话隔离。
- 视觉验收截图生成：`CAPTURE_SCREENSHOTS=1 npx playwright test e2e/visual.spec.ts`，输出到 `../docs/改版说明/截图/`。
