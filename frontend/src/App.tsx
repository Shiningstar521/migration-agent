import { createBrowserRouter, Navigate, useLocation, useParams } from "react-router";
import { RouterProvider } from "react-router/dom";

import { WorkspaceLayout } from "./components/layout/WorkspaceLayout";
import { LandingPage } from "./pages/LandingPage";
import { ModelSettingsPage } from "./pages/ModelSettingsPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { ReviewPage } from "./pages/ReviewPage";
import { TaskCreatePage } from "./pages/TaskCreatePage";
import { TaskWorkspacePage } from "./pages/TaskWorkspacePage";
import { WelcomePage } from "./pages/WelcomePage";
import { ModelSettingsProvider } from "./providers/ModelSettingsProvider";

/** Legacy route redirects preserve query parameters. */
function LegacyNewRedirect() {
  const { search } = useLocation();
  return <Navigate replace to={`/app/tasks/new${search}`} />;
}

function LegacyTaskRedirect() {
  const { taskId } = useParams();
  const { search } = useLocation();
  return <Navigate replace to={`/app/tasks/${taskId ?? ""}${search}`} />;
}

function LegacyReviewRedirect() {
  const { taskId } = useParams();
  const { search } = useLocation();
  return <Navigate replace to={`/app/tasks/${taskId ?? ""}/review${search}`} />;
}

const router = createBrowserRouter([
  { path: "/", element: <LandingPage /> },
  {
    path: "/app",
    element: (
      <ModelSettingsProvider>
        <WorkspaceLayout />
      </ModelSettingsProvider>
    ),
    children: [
      { index: true, element: <WelcomePage /> },
      { path: "settings/model", element: <ModelSettingsPage /> },
      { path: "tasks/new", element: <TaskCreatePage /> },
      { path: "tasks/:taskId/edit", element: <TaskCreatePage /> },
      { path: "tasks/:taskId", element: <TaskWorkspacePage /> },
      { path: "tasks/:taskId/review", element: <ReviewPage /> },
    ],
  },
  { path: "/tasks", element: <Navigate replace to="/app" /> },
  { path: "/tasks/new", element: <LegacyNewRedirect /> },
  { path: "/tasks/:taskId", element: <LegacyTaskRedirect /> },
  { path: "/tasks/:taskId/review", element: <LegacyReviewRedirect /> },
  { path: "*", element: <NotFoundPage /> },
]);

function App() {
  return <RouterProvider router={router} />;
}

export default App;
