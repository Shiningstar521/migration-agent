import { useCallback, useState } from "react";
import { ArrowUp, FileText, Folder, FolderOpen, LoaderCircle } from "lucide-react";

import { browseDirectories } from "../../api/endpoints";
import { Button, Modal } from "../ui";

const join = (base: string, name: string) =>
  `${base.replace(/[\\/]+$/, "")}${base.includes("\\") ? "\\" : "/"}${name}`;

/** Browser-safe path picker: lists entries via the backend within the allowed roots. */
export function DirectoryPicker({
  value,
  onSelect,
  label = "浏览文件夹",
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
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (path: string) => {
    setLoading(true);
    setError(null);
    try {
      const result = await browseDirectories(path || undefined);
      setRoots(result.roots);
      setDirectories(result.directories);
      setFiles(result.files);
      setCurrent(result.path);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "读取目录失败");
      setDirectories([]);
      setFiles([]);
    } finally {
      setLoading(false);
    }
  }, []);

  const openPicker = () => {
    setOpen(true);
    void load(value.trim());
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
      <Button type="button" variant="secondary" size="sm" onClick={openPicker}>
        <FolderOpen size={14} /> {label}
      </Button>
      <Modal open={open} onClose={() => setOpen(false)} title={mode === "file" ? "选择文件" : "选择文件夹"}>
        <div className="space-y-3">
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

          {error ? (
            <p className="rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">{error}</p>
          ) : null}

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
        </div>
      </Modal>
    </>
  );
}
