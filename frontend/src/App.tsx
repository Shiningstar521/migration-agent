import { createBrowserRouter, Navigate } from "react-router";
import { RouterProvider } from "react-router/dom";

import { AppLayout } from "./layout/AppLayout";
import { RoutePlaceholder } from "./pages/RoutePlaceholder";
import { TaskCreatePage } from "./pages/TaskCreatePage";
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
        element: <TaskCreatePage />,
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
