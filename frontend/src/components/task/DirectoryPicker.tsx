import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { ArrowUp, FileText, Folder, LoaderCircle, MonitorUp } from "lucide-react";

import { browseDirectories, resolveNativePick } from "../../api/endpoints";
import { Button, Modal } from "../ui";

const join = (base: string, name: string) =>
  `${base.replace(/[\\/]+$/, "")}${base.includes("\\") ? "\\" : "/"}${name}`;

const MAX_SAMPLES = 8;

function supportsDirectoryUpload(): boolean {
  if (typeof document === "undefined") {
    return false;
  }
  return "webkitdirectory" in document.createElement("input");
}

function parentDirectory(path: string): string {
  const trimmed = path.replace(/[\\/]+$/, "");
  const index = Math.max(trimmed.lastIndexOf("\\"), trimmed.lastIndexOf("/"));
  if (index < 0) {
    return "";
  }
  if (index === 0) {
    return "/";
  }
  if (index === 2 && /^[A-Za-z]:[\\/]/.test(trimmed)) {
    return trimmed.slice(0, 3);
  }
  return trimmed.slice(0, index);
}

/** Relative child paths of a native directory pick, capped for the fingerprint. */
function fingerprint(files: FileList | null): { name: string; samples: string[] } {
  const entries = Array.from(files ?? []);
  const paths = entries
    .map((entry) => {
      const relative = (entry as File & { webkitRelativePath?: string }).webkitRelativePath;
      return relative || entry.name;
    })
    .filter(Boolean);
  const name = paths[0]?.split(/[\\/]/)[0] ?? "";
  const samples = paths
    .map((path) => path.split(/[\\/]/).slice(1).join("/"))
    .filter(Boolean)
    .slice(0, MAX_SAMPLES);
  return { name, samples };
}

/** Path picker: opens the native OS chooser first, with manual browsing as fallback. */
export function DirectoryPicker({
  onSelect,
  label = "浏览文件",
  mode = "dir",
  extensions,
}: {
  value: string;
  onSelect: (path: string) => void;
  label?: string;
  mode?: "dir" | "file";
  extensions?: string[];
}) {
  const [open, setOpen] = useState(false);
  const [current, setCurrent] = useState("");
  const [roots, setRoots] = useState<string[]>([]);
  const [directories, setDirectories] = useState<string[]>([]);
  const [files, setFiles] = useState<string[]>([]);
  const [candidates, setCandidates] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [resolving, setResolving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const requestSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const directoryUploadSupported = mode === "dir" && supportsDirectoryUpload();

  useEffect(
    () => () => {
      abortRef.current?.abort();
    },
    [],
  );

  const load = useCallback(async (path: string) => {
    requestSeqRef.current += 1;
    const seq = requestSeqRef.current;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setError(null);
    setCandidates([]);
    try {
      const result = await browseDirectories(path || undefined, controller.signal);
      if (requestSeqRef.current !== seq || controller.signal.aborted) {
        return;
      }
      setRoots(result.roots);
      setDirectories(result.directories);
      setFiles(result.files);
      setCurrent(result.path);
    } catch (caught) {
      if (requestSeqRef.current !== seq || controller.signal.aborted) {
        return;
      }
      setError(caught instanceof Error ? caught.message : "读取目录失败");
      setDirectories([]);
      setFiles([]);
    } finally {
      if (requestSeqRef.current === seq) {
        setLoading(false);
      }
    }
  }, []);

  const openManual = useCallback(
    async (path: string, message: string | null = null) => {
      setOpen(true);
      await load(path);
      if (message) {
        setError(message);
      }
    },
    [load],
  );

  const handleNative = async (event: ChangeEvent<HTMLInputElement>) => {
    const picked = event.target.files;
    setResolving(true);
    setError(null);
    try {
      if (mode === "file") {
        const file = picked?.[0];
        if (!file) return;
        const result = await resolveNativePick({
          name: file.name,
          kind: "file",
          samples: [],
          file_size: file.size,
        });
        finishResolve(result.candidates);
        return;
      }
      if (mode === "dir" && !directoryUploadSupported) {
        const entries = Array.from(picked ?? []);
        const hasRelativePaths = entries.some((entry) =>
          Boolean((entry as File & { webkitRelativePath?: string }).webkitRelativePath),
        );
        if (!hasRelativePaths) {
          const file = entries[0];
          if (!file) return;
          const result = await resolveNativePick({
            name: file.name,
            kind: "file",
            samples: [],
            file_size: file.size,
          });
          const directories = Array.from(
            new Set(result.candidates.map((candidate) => parentDirectory(candidate))),
          ).filter(Boolean);
          finishResolve(directories);
          return;
        }
      }
      const { name, samples } = fingerprint(picked);
      if (!name) {
        await openManual("", "空文件夹无法定位，请改用「手动浏览」选择。");
        return;
      }
      const result = await resolveNativePick({ name, kind: "dir", samples, file_size: null });
      finishResolve(result.candidates);
    } catch (caught) {
      await openManual("", caught instanceof Error ? caught.message : "定位所选位置失败");
    } finally {
      setResolving(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const finishResolve = (found: string[]) => {
    if (found.length === 1) {
      onSelect(found[0]);
      setOpen(false);
    } else if (found.length > 1) {
      setCandidates(found);
      setOpen(true);
      setError("找到多个同名位置，请选择正确的一项：");
    } else {
      void openManual("", "未能定位所选位置，请确认它在允许的目录内，或改用「手动浏览」。");
    }
  };

  const visibleFiles = extensions
    ? files.filter((name) => extensions.some((ext) => name.toLowerCase().endsWith(ext)))
    : files;

  const parent = () => {
    const trimmed = current.replace(/[\\/]+$/, "");
    const index = Math.max(trimmed.lastIndexOf("\\"), trimmed.lastIndexOf("/"));
    if (index > 0) {
      void load(trimmed.slice(0, index));
    }
  };

  const chooseDir = () => {
    if (current) {
      onSelect(current);
      setOpen(false);
    }
  };

  const chooseFile = (name: string) => {
    onSelect(join(current, name));
    setOpen(false);
  };

  return (
    <>
      <span className="inline-flex flex-wrap items-center gap-1.5">
        <Button
          type="button"
          variant="secondary"
          size="sm"
          disabled={resolving}
          onClick={() => inputRef.current?.click()}
          title={
            mode === "dir" && !directoryUploadSupported
              ? "当前浏览器不支持选择文件夹，将按所选文件名定位其所在目录"
              : "从本机选择，自动定位到允许目录内的完整路径"
          }
        >
          {resolving ? (
            <LoaderCircle size={14} className="animate-spin" />
          ) : (
            <MonitorUp size={14} />
          )}
          {resolving ? "定位中…" : label}
        </Button>
        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={() => void openManual(current || "")}
          title="在允许目录内手动浏览"
        >
          <Folder size={14} />
          手动浏览
        </Button>
        {mode === "dir" && !directoryUploadSupported ? (
          <span className="w-full text-xs text-ink3">
            当前浏览器不支持直接选择文件夹，将按所选文件名定位所在目录，或使用手动浏览。
          </span>
        ) : null}
      </span>
      <input
        ref={inputRef}
        type="file"
        className="hidden"
        aria-hidden="true"
        tabIndex={-1}
        multiple={directoryUploadSupported}
        accept={mode === "file" ? extensions?.join(",") : undefined}
        onChange={(event) => void handleNative(event)}
        {...(directoryUploadSupported ? { webkitdirectory: "", directory: "" } : {})}
      />
      <Modal open={open} onClose={() => setOpen(false)} title={mode === "file" ? "选择文件" : "选择文件夹"}>
        <div className="space-y-3">
          {candidates.length > 0 ? (
            <div className="max-h-64 space-y-1 overflow-y-auto rounded-lg border border-line p-2">
              {candidates.map((path) => (
                <button
                  key={path}
                  type="button"
                  onClick={() => {
                    onSelect(path);
                    setOpen(false);
                  }}
                  className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left font-mono text-xs text-ink hover:bg-muted"
                  title={path}
                >
                  <Folder size={14} className="shrink-0 text-ink3" />
                  <span className="min-w-0 flex-1 truncate">{path}</span>
                </button>
              ))}
            </div>
          ) : (
            <>
              <div className="flex flex-wrap gap-1.5">
                {roots.map((root) => (
                  <button
                    key={root}
                    type="button"
                    onClick={() => void load(root)}
                    className="rounded-lg border border-line px-2.5 py-1 text-xs text-ink2 transition-colors hover:bg-muted hover:text-ink"
                    title={root}
                  >
                    <Folder size={12} className="mr-1 inline" />
                    {root.length > 28 ? `${root.slice(0, 25)}…` : root}
                  </button>
                ))}
              </div>

              <div className="flex items-center gap-2 rounded-lg border border-line bg-muted px-3 py-2">
                <span className="min-w-0 flex-1 truncate font-mono text-xs text-ink2" title={current}>
                  {current || "选择一个根目录开始浏览"}
                </span>
                {current ? (
                  <button
                    type="button"
                    aria-label="返回上级目录"
                    title="返回上级"
                    onClick={parent}
                    className="rounded p-1 text-ink2 hover:bg-surface"
                  >
                    <ArrowUp size={14} />
                  </button>
                ) : null}
              </div>

              <div className="max-h-64 min-h-32 overflow-y-auto rounded-lg border border-line">
                {loading ? (
                  <div className="flex items-center justify-center gap-2 py-10 text-xs text-ink3">
                    <LoaderCircle size={14} className="animate-spin" /> 读取中…
                  </div>
                ) : directories.length === 0 && visibleFiles.length === 0 ? (
                  <p className="py-10 text-center text-xs text-ink3">此目录没有可选内容</p>
                ) : (
                  <>
                    {directories.map((name) => (
                      <button
                        key={`d-${name}`}
                        type="button"
                        onClick={() => void load(join(current, name))}
                        className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[13px] text-ink transition-colors hover:bg-muted"
                      >
                        <Folder size={14} className="shrink-0 text-ink3" />
                        <span className="min-w-0 flex-1 truncate">{name}</span>
                      </button>
                    ))}
                    {mode === "file"
                      ? visibleFiles.map((name) => (
                          <button
                            key={`f-${name}`}
                            type="button"
                            onClick={() => chooseFile(name)}
                            className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[13px] text-ink transition-colors hover:bg-muted"
                          >
                            <FileText size={14} className="shrink-0 text-ink3" />
                            <span className="min-w-0 flex-1 truncate">{name}</span>
                          </button>
                        ))
                      : null}
                  </>
                )}
              </div>

              <div className="flex items-center justify-between gap-2 border-t border-line pt-3">
                <span className="text-xs text-ink3">
                  {mode === "file" ? "点击文件即选中；只在允许目录内浏览" : "点击「选择当前目录」确认"}
                </span>
                {mode === "dir" ? (
                  <Button type="button" variant="primary" size="sm" disabled={!current || loading} onClick={chooseDir}>
                    选择当前目录
                  </Button>
                ) : null}
              </div>
            </>
          )}
          {error ? (
            <p className="rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">{error}</p>
          ) : null}
        </div>
      </Modal>
    </>
  );
}
