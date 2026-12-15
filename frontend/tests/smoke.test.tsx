import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";

import { AppLayout } from "../src/layout/AppLayout";

it("renders the application shell", () => {
  render(
    <MemoryRouter initialEntries={["/tasks"]}>
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/tasks" element={<div>任务列表占位</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
  expect(screen.getByText("Migration Agent")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "任务列表" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "新建任务" })).toBeInTheDocument();
});
