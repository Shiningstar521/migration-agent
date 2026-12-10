"""Select and read a bounded, deterministic subset of analyzed source context."""

import hashlib
import io
import tokenize
from dataclasses import asdict, dataclass, field
from pathlib import Path

from migration_agent.analysis import AnalysisReport
from migration_agent.reference_index import documentation_index
from migration_agent.source_index import ContextFile

MAX_FILES_LIMIT = 100
MAX_BYTES_LIMIT = 1_000_000


class ContextError(Exception):
    """The context budget or source path is invalid."""


@dataclass(frozen=True)
class ContextContent:
    path: str
    role: str
    reasons: tuple[str, ...]
    byte_count: int
    sha256: str
    content: str


@dataclass
class ContextBundle:
    root: str
    complete: bool
    max_files: int
    max_bytes: int
    used_files: int = 0
    used_bytes: int = 0
    sources: list[ContextContent] = field(default_factory=list)
    omitted: list[dict] = field(default_factory=list)
    documentation: list[dict] = field(default_factory=documentation_index)
    schema_version: int = 1

    def to_dict(self):
        return asdict(self)


def _priority(item: ContextFile):
    reasons = set(item.reasons)
    if "migration_candidate" in reasons:
        rank = 0
    elif "model_definition" in reasons:
        rank = 1
    elif item.role == "source":
        rank = 2
    else:
        rank = 3
    return rank, item.path


def _inside(root: Path, relative: str):
    source = (root / relative).resolve()
    if not source.is_relative_to(root):
        return None
    current = root
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink() or current.is_junction():
            return None
    return source if source.is_file() else None


def select_context(
    root: Path,
    report: AnalysisReport,
    *,
    max_files: int = 12,
    max_bytes: int = 40_000,
) -> ContextBundle:
    """Read only report-selected Python files, with strict file and byte ceilings."""
    if not 1 <= max_files <= MAX_FILES_LIMIT:
        raise ContextError(f"max_files must be between 1 and {MAX_FILES_LIMIT}.")
    if not 1 <= max_bytes <= MAX_BYTES_LIMIT:
        raise ContextError(f"max_bytes must be between 1 and {MAX_BYTES_LIMIT}.")
    resolved_root = root.expanduser().resolve()
    if not resolved_root.is_dir():
        raise ContextError(f"Context directory does not exist: {resolved_root}")
    bundle = ContextBundle(
        root=str(resolved_root),
        complete=report.complete,
        max_files=max_files,
        max_bytes=max_bytes,
    )
    candidates = sorted(report.context_files, key=_priority)
    if not candidates:
        candidates = [
            ContextFile(hit.path, "source", ("migration_candidate",), ()) for hit in report.findings
        ]
        candidates.sort(key=_priority)
    for item in candidates:
        if bundle.used_files >= max_files:
            bundle.complete = False
            bundle.omitted.append({"path": item.path, "reason": "file_limit"})
            continue
        source = _inside(resolved_root, item.path)
        if source is None or source.suffix != ".py":
            bundle.complete = False
            bundle.omitted.append({"path": item.path, "reason": "missing_or_unsafe_path"})
            continue
        remaining = max_bytes - bundle.used_bytes
        try:
            with source.open("rb") as stream:
                payload = stream.read(min(MAX_BYTES_LIMIT, remaining) + 1)
            if len(payload) > remaining:
                bundle.complete = False
                bundle.omitted.append(
                    {
                        "path": item.path,
                        "reason": "byte_limit",
                        "required_bytes_at_least": len(payload),
                    }
                )
                continue
            encoding, _ = tokenize.detect_encoding(io.BytesIO(payload).readline)
            text = payload.decode(encoding)
        except (OSError, SyntaxError, UnicodeError, LookupError) as error:
            bundle.complete = False
            bundle.omitted.append(
                {"path": item.path, "reason": "read_error", "message": str(error)}
            )
            continue
        bundle.sources.append(
            ContextContent(
                path=item.path,
                role=item.role,
                reasons=item.reasons,
                byte_count=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
                content=text,
            )
        )
        bundle.used_files += 1
        bundle.used_bytes += len(payload)
    return bundle
