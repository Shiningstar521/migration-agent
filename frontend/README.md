# Migration Agent 前端

基于页面原型重建的 React 19 + TypeScript + Vite 8 + Tailwind CSS v4 前端（原型目录已在改版完成后移除，保留在 Git 历史），接入真实 FastAPI/SSE/对话流接口。详细设计与验收记录见 `../docs/改版说明/全量改版说明.md`。

## 技术栈

- React 19、TypeScript、Vite 8、React Router 8
- Tailwind CSS v4（设计 token 在 `src/styles/theme.css`，浅/深双主题，离线系统字体栈，不加载外部字体/CDN）
- Radix Dialog / DropdownMenu / Collapsible / Tooltip 原语 + 自定义 UI 包装
- 本地打包 `monaco-editor`（`src/monaco.ts`、`src/monacoTheme.ts`，主题 `migration-paper` / `migration-paper-dark` 随外观切换）
- Vitest + Testing Library、Playwright（使用系统 Chrome/Edge）

## 命令

```powershell
npm install
npm run dev        # http://localhost:5173，/api 代理到 VITE_API_TARGET
npm run lint       # oxlint
npm run typecheck  # tsc --noEmit
npm run test       # Vitest（41 files / 227 tests；2026-12-17 全量运行结果，以 CI 为准）
npm run build      # tsc --noEmit && vite build
npm run test:e2e   # Playwright（24 tests；历史记录 23 passed / 1 failed，flow 8 固定预算数据已修复待重跑，来源待确认，本轮未复跑，以 CI 为准）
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
| `/tasks` | 重定向到 `/app`（不保留查询参数） |
| `/tasks/new`、`/tasks/:taskId`、`/tasks/:taskId/review` | 重定向到 `/app/*` 并保留查询参数 |

## 目录

```text
src/
  api/            client.ts、endpoints.ts、mappers.ts、events.ts、chatStream.ts、types.ts
  providers/      ModelSettingsProvider.tsx（仅挂载在 /app 布局路由）、ThemeProvider.tsx（全局外观主题）
  hooks/          useTaskWorkspace、useTaskRunData、useTaskActions、useRunEventStream、
                  useChatStream、useReviewData、useTaskList、useModelSettings、useInView、useMediaQuery 等
  lib/            纯逻辑：diff、diffStats、validation、runActions、composerAction、
                  budgetRetry、eventLabels、preflightMessages、taskForm、modelPresets、theme 等
  components/     ui/、layout/、landing/（Landing 分区）、chat/、events/、review/、settings/、task/
  pages/          Landing、Welcome、ModelSettings、TaskCreate、TaskWorkspace、Review、NotFound
  styles/theme.css  设计 token、字体栈、focus-visible、reduced-motion、滚动条
  monaco.ts、monacoTheme.ts
e2e/              support.ts、flows.spec.ts、controls.spec.ts、resilience.spec.ts、theme.spec.ts、visual.spec.ts
tests/            Vitest + Testing Library 单测与 fixtures
```

## 关键约定

- 颜色/尺寸使用 `theme.css` token 与 Tailwind 类名，不在组件内写原始十六进制色值（Monaco 主题除外）。浅/深主题复用同名 token，`.dark` 作用域统一覆盖，组件无需感知主题；新增颜色须同时在 `:root` 与 `.dark` 定义。
- 外观偏好（`system`/`light`/`dark`）存 `localStorage` 键 `ma.theme`，由 `ThemeProvider` 全局管理；`ThemeMenu` 在 Landing 顶部导航与侧栏底部各有一个入口；深色下 Monaco 切到 `migration-paper-dark`。
- 页面与组件文件保持 ≤300 行（`src/api/types.ts` 为纯类型定义，单独例外）。
- `Field` 采用 `htmlFor` + `id` 关联：原生单控件自动注入 id，复合控件（含按钮/选择器的字段）必须显式传 `htmlFor` 并给可标记控件设置 `id`。
- 侧栏与事件栏支持拖拽/键盘调宽（`ma.sidebar.width`、`ma.events.width`），折叠状态 `ma.sidebar`、`ma.events` 持久化并做类型校验；`usePersistentState` 读取时校验值类型。
- 模型徽标在任务级 `model_name` 覆盖时只读展示并提示去模型设置页/草稿编辑清空；未配置时跳模型设置；快捷切换只作用于全局默认模型。模型校验入口差异：`POST /tasks` 兼容入口不校验模型，草稿启动/计划确认/queued approved 恢复由后端返回 409 `model_not_configured`。
- 草稿态允许与任务对话；`useChatStream` 在历史加载完成前禁用发送，EOF 无终态帧标记 aborted 并提示，响应头前 abort 按主动停止保留乐观消息。
- `BudgetTopupCard` 用于 `paused` 且 `stop_reason=budget_topup:*`，按触顶项追加预算（增量受后端上界约束）；`BudgetFailureCard` 支持 `time_limit`；模型任务指定时快捷切换不会显示误导勾选。
- `DirectoryPicker` 含 `webkitdirectory` 能力探测（不支持时按所选文件名匹配父目录并提示）与独立「手动浏览」入口，浏览请求使用序号 + `AbortController`；`ReviewPage` 对缺失 `?run=` 显示提示并回退。
- `TaskResultCard` 在 review 首次加载失败或已有旧 review 刷新失败时显示可重试错误条（不替换旧内容）；`useReviewData` 使用 `AbortController` 并避免首帧空白。
- `events.ts` 按游标去重（无界 `seen` 集合已移除），空 200 流指数退避，4xx（含 429）不重试；`useRunEventStream` 支持 `onClosed` 刷新。
- `LifecycleShowcase` 支持方向键/Home/End、roving tabindex、`aria-controls`/`tabpanel` 与焦点暂停；全局 `:focus-visible` 覆盖 textarea。
- 访问令牌只保存在 `sessionStorage`（键 `migration-agent-token`）；不在前端保存模型 API Key。
- SSE 使用 `fetch` 流式读取携带 Bearer 与 `Last-Event-ID`，断线退避重连并补取漏掉事件；对话流与任务事件流均在切换任务时做会话隔离。
- 视觉验收截图生成：`CAPTURE_SCREENSHOTS=1 npx playwright test e2e/visual.spec.ts`，输出到 `../docs/改版说明/截图/`。
- 已知后续项：仍有若干 `text-[Npx]` 等任意值工具类未统一收敛；`Sidebar`/`EventPanel` 的动态面板宽度保留内联 `--panel-w` CSS 变量。
