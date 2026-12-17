import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { browseDirectories, resolveNativePick } from "../../src/api/endpoints";
import { DirectoryPicker } from "../../src/components/task/DirectoryPicker";

vi.mock("../../src/api/endpoints", () => ({
  browseDirectories: vi.fn(),
  resolveNativePick: vi.fn(),
}));

const listing = (path: string) => ({
  path,
  roots: ["C:\\work"],
  directories: ["repo", "target"],
  files: ["contract.py", "notes.txt"],
});

const nativeInput = () => document.querySelector('input[aria-hidden="true"]') as HTMLInputElement;

/** A native pick that resolves nowhere opens the manual-browse modal as fallback. */
async function openManualFallback() {
  vi.mocked(resolveNativePick).mockResolvedValue({ path: "", roots: [], candidates: [] });
  vi.mocked(browseDirectories).mockResolvedValue(listing("C:\\work"));
  const file = new File(["x"], "unknown.tmp");
  Object.defineProperty(file, "webkitRelativePath", { value: "unknown-dir/unknown.tmp" });
  fireEvent.change(nativeInput(), { target: { files: [file] } });
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "选择当前目录" })).toBeInTheDocument(),
  );
}

describe("DirectoryPicker", () => {
  beforeEach(() => {
    vi.mocked(browseDirectories).mockReset();
    vi.mocked(resolveNativePick).mockReset();
  });

  it("picks the current directory via manual browse fallback", async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<DirectoryPicker value="" onSelect={onSelect} />);

    await openManualFallback();
    await user.click(screen.getByRole("button", { name: "选择当前目录" }));
    expect(onSelect).toHaveBeenCalledWith("C:\\work");
  });

  it("navigates into a child directory in manual browse fallback", async () => {
    vi.mocked(resolveNativePick).mockResolvedValue({ path: "", roots: [], candidates: [] });
    vi.mocked(browseDirectories)
      .mockResolvedValueOnce(listing("C:\\work"))
      .mockResolvedValueOnce(listing("C:\\work"))
      .mockResolvedValueOnce(listing("C:\\work\\repo"));
    const user = userEvent.setup();
    render(<DirectoryPicker value="" onSelect={vi.fn()} />);

    const file = new File(["x"], "unknown.tmp");
    Object.defineProperty(file, "webkitRelativePath", { value: "unknown-dir/unknown.tmp" });
    fireEvent.change(nativeInput(), { target: { files: [file] } });
    await waitFor(() => expect(screen.getByText("repo")).toBeInTheDocument());
    await user.click(screen.getByText("repo"));
    await waitFor(() =>
      expect(browseDirectories).toHaveBeenCalledWith("C:\\work\\repo", expect.any(AbortSignal)),
    );
  });

  it("opens manual browse from the dedicated button", async () => {
    vi.mocked(browseDirectories).mockResolvedValue(listing("C:\\work"));
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<DirectoryPicker value="" onSelect={onSelect} />);

    await user.click(screen.getByRole("button", { name: /手动浏览/ }));
    await waitFor(() =>
      expect(browseDirectories).toHaveBeenCalledWith(undefined, expect.any(AbortSignal)),
    );
    await user.click(await screen.findByRole("button", { name: "选择当前目录" }));
    expect(onSelect).toHaveBeenCalledWith("C:\\work");
  });

  it("falls back to allowed roots instead of browsing an unresolved field value", async () => {
    vi.mocked(resolveNativePick).mockResolvedValue({ path: "", roots: [], candidates: [] });
    vi.mocked(browseDirectories).mockImplementation(async (path?: string) => {
      if (path) {
        throw new Error("path is outside the allowed roots");
      }
      return listing("C:\\work");
    });
    render(
      <DirectoryPicker
        value="C:\\outside\\notes.txt"
        onSelect={vi.fn()}
        mode="file"
        extensions={[".py"]}
      />,
    );
    const file = new File(["x"], "unknown.tmp");
    Object.defineProperty(file, "webkitRelativePath", { value: "unknown-dir/unknown.tmp" });

    fireEvent.change(nativeInput(), { target: { files: [file] } });

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /C:\\work/ })).toBeInTheDocument(),
    );
    expect(browseDirectories).toHaveBeenCalledWith(undefined, expect.any(AbortSignal));
    expect(browseDirectories).not.toHaveBeenCalledWith(
      "C:\\outside\\notes.txt",
      expect.anything(),
    );
  });

  it("aborts the previous browse request when a new one starts", async () => {
    let resolveFirst: ((value: ReturnType<typeof listing>) => void) | null = null;
    let firstSignal: AbortSignal | undefined;
    vi.mocked(browseDirectories)
      .mockImplementationOnce((_path?: string, signal?: AbortSignal) => {
        firstSignal = signal;
        return new Promise((resolve) => {
          resolveFirst = resolve;
        });
      })
      .mockResolvedValueOnce(listing("C:\\work\\repo"));
    vi.mocked(resolveNativePick).mockResolvedValue({ path: "", roots: [], candidates: [] });
    const user = userEvent.setup();
    render(<DirectoryPicker value="" onSelect={vi.fn()} />);

    await user.click(screen.getByRole("button", { name: /手动浏览/ }));
    await waitFor(() => expect(browseDirectories).toHaveBeenCalledTimes(1));
    const file = new File(["x"], "unknown.tmp");
    Object.defineProperty(file, "webkitRelativePath", { value: "unknown-dir/unknown.tmp" });
    fireEvent.change(nativeInput(), { target: { files: [file] } });
    await waitFor(() => expect(browseDirectories).toHaveBeenCalledTimes(2));
    expect(firstSignal?.aborted).toBe(true);

    (resolveFirst as ((value: ReturnType<typeof listing>) => void) | null)?.(
      listing("C:\\work\\stale"),
    );
    await waitFor(() => expect(screen.getByTitle("C:\\work\\repo")).toBeInTheDocument());
    expect(screen.queryByTitle("C:\\work\\stale")).not.toBeInTheDocument();
  });

  it("filters files by extension and selects a file path via manual browse fallback", async () => {
    vi.mocked(resolveNativePick).mockResolvedValue({ path: "", roots: [], candidates: [] });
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

    const file = new File(["x"], "unknown.tmp");
    fireEvent.change(nativeInput(), { target: { files: [file] } });
    await waitFor(() => expect(screen.getByText("contract.py")).toBeInTheDocument());
    expect(screen.queryByText("notes.txt")).not.toBeInTheDocument();
    await user.click(screen.getByText("contract.py"));
    expect(onSelect).toHaveBeenCalledWith("C:\\work\\acceptance\\contract.py");
  });

  it("falls back to file-name matching when directory upload is unsupported", async () => {
    vi.mocked(resolveNativePick).mockResolvedValue({
      path: "",
      roots: [],
      candidates: ["D:\\repo\\source\\pyproject.toml"],
    });
    const onSelect = vi.fn();
    render(<DirectoryPicker value="" onSelect={onSelect} />);

    expect(
      screen.getByText(/当前浏览器不支持直接选择文件夹，将按所选文件名定位所在目录/),
    ).toBeInTheDocument();
    const file = new File(["x"], "pyproject.toml");
    fireEvent.change(nativeInput(), { target: { files: [file] } });

    await waitFor(() => expect(onSelect).toHaveBeenCalledWith("D:\\repo\\source"));
    expect(resolveNativePick).toHaveBeenCalledWith({
      name: "pyproject.toml",
      kind: "file",
      samples: [],
      file_size: file.size,
    });
  });

  it("resolves a native directory pick to the absolute path", async () => {
    vi.mocked(resolveNativePick).mockResolvedValue({
      path: "",
      roots: [],
      candidates: ["D:\\repos\\source"],
    });
    const onSelect = vi.fn();
    render(<DirectoryPicker value="" onSelect={onSelect} />);

    const file = new File(["x"], "pyproject.toml");
    Object.defineProperty(file, "webkitRelativePath", {
      value: "source/pyproject.toml",
    });
    fireEvent.change(nativeInput(), { target: { files: [file] } });

    await waitFor(() => expect(onSelect).toHaveBeenCalledWith("D:\\repos\\source"));
    expect(resolveNativePick).toHaveBeenCalledWith({
      name: "source",
      kind: "dir",
      samples: ["pyproject.toml"],
      file_size: null,
    });
  });

  it("lists ambiguous native matches for the user to choose", async () => {
    vi.mocked(resolveNativePick).mockResolvedValue({
      path: "",
      roots: [],
      candidates: ["D:\\a\\source", "D:\\b\\source"],
    });
    const onSelect = vi.fn();
    render(<DirectoryPicker value="" onSelect={onSelect} />);

    const file = new File(["x"], "main.py");
    Object.defineProperty(file, "webkitRelativePath", { value: "source/main.py" });
    fireEvent.change(nativeInput(), { target: { files: [file] } });

    const choice = await screen.findByTitle("D:\\b\\source");
    await userEvent.setup().click(choice);
    expect(onSelect).toHaveBeenCalledWith("D:\\b\\source");
  });

  it("resolves a native file pick by name and size", async () => {
    vi.mocked(resolveNativePick).mockResolvedValue({
      path: "",
      roots: [],
      candidates: ["D:\\repo\\test_contract.py"],
    });
    const onSelect = vi.fn();
    render(<DirectoryPicker value="" onSelect={onSelect} mode="file" extensions={[".py"]} />);

    const file = new File(["def test(): pass"], "test_contract.py");
    fireEvent.change(nativeInput(), { target: { files: [file] } });

    await waitFor(() =>
      expect(onSelect).toHaveBeenCalledWith("D:\\repo\\test_contract.py"),
    );
    expect(resolveNativePick).toHaveBeenCalledWith({
      name: "test_contract.py",
      kind: "file",
      samples: [],
      file_size: file.size,
    });
  });
});
