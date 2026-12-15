import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { DiffViewer } from "../../src/components/DiffViewer";

vi.mock("@monaco-editor/react", () => ({
  DiffEditor: (props: {
    original?: string;
    modified?: string;
    language?: string;
    theme?: string;
    options?: { renderSideBySide?: boolean; hideUnchangedRegions?: { enabled?: boolean } };
  }) => (
    <div data-testid="monaco-diff">
      {`${String(props.original).replace(/\n/g, "\\n")}|${String(props.modified).replace(/\n/g, "\\n")}|${String(props.language)}|${String(props.options?.renderSideBySide)}|${String(props.options?.hideUnchangedRegions?.enabled)}`}
    </div>
  ),
}));

it("shows a per-file fallback for a broken patch", () => {
  render(
    <DiffViewer
      file={{ path: "a.py", patch: "bad", original: "x", modified: null, error: "bad hunk" }}
      mode="sideBySide"
      onModeChange={vi.fn()}
    />,
  );
  expect(screen.getByText(/无法重建/)).toBeInTheDocument();
  expect(screen.getByText("bad")).toBeInTheDocument();
  expect(screen.queryByTestId("monaco-diff")).not.toBeInTheDocument();
});

it("passes both sides, language and diff options to Monaco DiffEditor", async () => {
  const user = userEvent.setup();
  render(
    <DiffViewer
      file={{ path: "pkg/a.py", patch: "", original: "a = 1\n", modified: "a = 2\n", error: null }}
      mode="inline"
      onModeChange={vi.fn()}
    />,
  );
  expect(screen.getByTestId("monaco-diff")).toHaveTextContent(
    "a = 1\\n|a = 2\\n|python|false|true",
  );

  await user.click(screen.getByRole("button", { name: "展开全部区域" }));
  expect(screen.getByTestId("monaco-diff")).toHaveTextContent("|false|false");
});

it("switches diff mode through the segmented control", async () => {
  const onModeChange = vi.fn();
  const user = userEvent.setup();
  render(
    <DiffViewer
      file={{ path: "pkg/a.py", patch: "", original: "a\n", modified: "b\n", error: null }}
      mode="sideBySide"
      onModeChange={onModeChange}
    />,
  );
  await user.click(screen.getByText("内联视图"));
  expect(onModeChange).toHaveBeenCalledWith("inline");
});
