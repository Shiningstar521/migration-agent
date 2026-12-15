import { createBrowserRouter, Navigate } from "react-router";
import { RouterProvider } from "react-router/dom";

import { AppLayout } from "./layout/AppLayout";
import { RoutePlaceholder } from "./pages/RoutePlaceholder";
import { TaskListPage } from "./pages/TaskListPage";

const router = createBrowserRouter([
  {
    path: "/",
    element: <AppLayout />,
    children: [
      { index: true, element: <Navigate to="/tasks" replace /> },
      { path: "tasks", element: <TaskListPage /> },
      {
        path: "tasks/new",
        element: (
          <RoutePlaceholder
            index="02"
            title="新建迁移任务"
            description="提交仓库来源、独立验收契约与运行预算。"
          />
        ),
      },
      {
        path: "tasks/:taskId",
        element: (
          <RoutePlaceholder
            index="03"
            title="任务详情"
            description="查看迁移计划、执行事件与人工确认点。"
          />
        ),
      },
      {
        path: "tasks/:taskId/review",
        element: (
          <RoutePlaceholder
            index="04"
            title="结果审查"
            description="审查代码差异、验证结果并导出补丁。"
          />
        ),
      },
    ],
  },
]);

function App() {
  return <RouterProvider router={router} />;
}

export default App;
