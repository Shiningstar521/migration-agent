import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { browseDirectories } from "../../src/api/endpoints";
import { DirectoryPicker } from "../../src/components/task/DirectoryPicker";

vi.mock("../../src/api/endpoints", () => ({
  browseDirectories: vi.fn(),
}));

const listing = (path: string) => ({
  path,
  roots: ["C:\\work"],
  directories: ["repo", "target"],
  files: ["contract.py", "notes.txt"],
});

describe("DirectoryPicker", () => {
  beforeEach(() => vi.mocked(browseDirectories).mockReset());

  it("picks the current directory in dir mode", async () => {
    vi.mocked(browseDirectories).mockResolvedValue(listing("C:\\work\\repo"));
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<DirectoryPicker value="C:\\work\\repo" onSelect={onSelect} />);

    await user.click(screen.getByRole("button", { name: /浏览文件夹/ }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "选择当前目录" })).toBeEnabled(),
    );
    await user.click(screen.getByRole("button", { name: "选择当前目录" }));
    expect(onSelect).toHaveBeenCalledWith("C:\\work\\repo");
  });

  it("navigates into a child directory", async () => {
    vi.mocked(browseDirectories)
      .mockResolvedValueOnce(listing("C:\\work"))
      .mockResolvedValueOnce(listing("C:\\work\\repo"));
    const user = userEvent.setup();
    render(<DirectoryPicker value="" onSelect={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: /浏览文件夹/ }));
    await waitFor(() => expect(screen.getByText("repo")).toBeInTheDocument());
    await user.click(screen.getByText("repo"));
    await waitFor(() =>
      expect(browseDirectories).toHaveBeenCalledWith("C:\\work\\repo"),
    );
  });

  it("filters files by extension and selects a file path in file mode", async () => {
    vi.mocked(browseDirectories).mockResolvedValue(listing("C:\\work\\acceptance"));
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(
      <DirectoryPicker
        value="C:\\work\\acceptance"
        onSelect={onSelect}
        mode="file"
        extensions={[".py"]}
      />,
    );

    await user.click(screen.getByRole("button", { name: /浏览文件/ }));
    await waitFor(() => expect(screen.getByText("contract.py")).toBeInTheDocument());
    expect(screen.queryByText("notes.txt")).not.toBeInTheDocument();
    await user.click(screen.getByText("contract.py"));
    expect(onSelect).toHaveBeenCalledWith("C:\\work\\acceptance\\contract.py");
  });
});
