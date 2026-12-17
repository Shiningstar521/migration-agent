"""Parse unified diff text into per-file addition/deletion statistics."""

from __future__ import annotations

import re

_FILE_HEADER_FLAGS = (
    "index ",
    "new file mode",
    "deleted file mode",
    "similarity index",
    "dissimilarity index",
    "rename from ",
    "rename to ",
    "copy from ",
    "copy to ",
    "\\ No newline at end of file",
)
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_ESCAPES = {
    "a": 7,
    "b": 8,
    "t": 9,
    "n": 10,
    "v": 11,
    "f": 12,
    "r": 13,
    '"': 34,
    "\\": 92,
}


def _decode_git_quoted(body: str) -> str:
    data = bytearray()
    index = 0
    while index < len(body):
        char = body[index]
        if char != "\\":
            data.extend(char.encode("utf-8"))
            index += 1
            continue
        index += 1
        if index >= len(body):
            data.append(92)
            break
        escape = body[index]
        index += 1
        if escape in _ESCAPES:
            data.append(_ESCAPES[escape])
        elif escape in "01234567":
            digits = escape
            while len(digits) < 3 and index < len(body) and body[index] in "01234567":
                digits += body[index]
                index += 1
            data.append(int(digits, 8) & 0xFF)
        else:
            data.extend(("\\" + escape).encode("utf-8"))
    return data.decode("utf-8", errors="replace")


def _unquote_git_path(raw: str) -> str:
    token = raw.strip()
    if not token.startswith('"'):
        return token.split("\t", 1)[0]
    index = 1
    escaped = False
    while index < len(token):
        char = token[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            return _decode_git_quoted(token[1:index])
        index += 1
    return _decode_git_quoted(token[1:])


def _take_git_token(text: str) -> tuple[str, str]:
    value = text.lstrip()
    if not value:
        return "", ""
    if value.startswith('"'):
        escaped = False
        for index in range(1, len(value)):
            char = value[index]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                return value[: index + 1], value[index + 1 :].lstrip()
        return value, ""
    parts = value.split(None, 1)
    return (parts[0], parts[1] if len(parts) > 1 else "") if parts else ("", "")


def _strip_prefix(path: str, prefix: str) -> str:
    path = _unquote_git_path(path)
    if path == "/dev/null":
        return "/dev/null"
    if path.startswith(prefix):
        return path[len(prefix) :]
    return path


def _header_path(line: str, marker: str, prefix: str) -> str:
    return _strip_prefix(line[len(marker) :], prefix)


def parse_diff_stats(diff_text: str) -> list[dict[str, object]]:
    """Return ordered ``[{path, additions, deletions}]`` for each file in a diff.

    Hunk line counts from ``@@ -a,b +c,d @@`` are tracked so content lines such
    as ``--- foo`` / ``+++ bar`` inside a hunk are counted as deletions/additions
    instead of being mistaken for file headers.
    """
    lines = diff_text.splitlines()
    entries: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    old_left = 0
    new_left = 0

    def new_entry(path: str = "", from_git: bool = False) -> dict[str, object]:
        entry: dict[str, object] = {
            "path": path,
            "additions": 0,
            "deletions": 0,
            "_minus": None,
            "_plus": None,
            "_binary": False,
            "_from_git": from_git,
        }
        entries.append(entry)
        return entry

    index = 0
    while index < len(lines):
        line = lines[index]
        if line.startswith("diff --git "):
            left_token, remainder = _take_git_token(line[len("diff --git ") :])
            right_token, _rest = _take_git_token(remainder)
            left = _strip_prefix(left_token, "a/") if left_token else ""
            right = _strip_prefix(right_token, "b/") if right_token else ""
            current = new_entry(right or left, from_git=True)
            old_left = 0
            new_left = 0
            index += 1
            continue

        if current is not None and (old_left > 0 or new_left > 0):
            if line.startswith("\\ No newline at end of file"):
                index += 1
                continue
            if line.startswith("+"):
                current["additions"] = int(current["additions"]) + 1
                new_left = max(0, new_left - 1)
                index += 1
                continue
            if line.startswith("-"):
                current["deletions"] = int(current["deletions"]) + 1
                old_left = max(0, old_left - 1)
                index += 1
                continue
            if line.startswith(" ") or line == "":
                old_left = max(0, old_left - 1)
                new_left = max(0, new_left - 1)
                index += 1
                continue
            # Hunk counts exhausted or malformed; fall through to header handling.
            old_left = 0
            new_left = 0

        hunk_match = _HUNK_RE.match(line)
        if hunk_match:
            old_left = int(hunk_match.group(2) if hunk_match.group(2) is not None else 1)
            new_left = int(hunk_match.group(4) if hunk_match.group(4) is not None else 1)
            index += 1
            continue

        if (
            line.startswith("--- ")
            and index + 1 < len(lines)
            and lines[index + 1].startswith("+++ ")
        ):
            start_new = current is None
            if current is not None and not current.get("_from_git"):
                if (
                    current.get("_minus") is not None
                    or current.get("_plus") is not None
                    or current["additions"]
                    or current["deletions"]
                ):
                    start_new = True
            if start_new:
                current = new_entry()
            old_left = 0
            new_left = 0
            current["_minus"] = _header_path(line, "--- ", "a/")
            current["_plus"] = _header_path(lines[index + 1], "+++ ", "b/")
            index += 2
            continue

        if current is None:
            index += 1
            continue

        if line.startswith("+++ "):
            current["_plus"] = _header_path(line, "+++ ", "b/")
            index += 1
            continue
        if line.startswith("--- "):
            current["_minus"] = _header_path(line, "--- ", "a/")
            index += 1
            continue
        if line.startswith("rename to ") or line.startswith("copy to "):
            current["path"] = _unquote_git_path(line.split(" ", 2)[2])
            index += 1
            continue
        if line.startswith("rename from ") or line.startswith("copy from "):
            index += 1
            continue
        if line.startswith("Binary files ") and line.rstrip().endswith(" differ"):
            current["_binary"] = True
            index += 1
            continue
        if line.startswith(_FILE_HEADER_FLAGS):
            index += 1
            continue
        if line.startswith("+"):
            current["additions"] = int(current["additions"]) + 1
            index += 1
            continue
        if line.startswith("-"):
            current["deletions"] = int(current["deletions"]) + 1
            index += 1
            continue
        index += 1

    result: list[dict[str, object]] = []
    for entry in entries:
        minus = entry["_minus"]
        plus = entry["_plus"]
        path = str(entry["path"] or "")
        if plus and plus != "/dev/null":
            path = str(plus)
        elif minus and minus != "/dev/null":
            path = str(minus)
        if not path:
            continue
        binary = bool(entry["_binary"])
        result.append(
            {
                "path": path,
                "additions": 0 if binary else int(entry["additions"]),
                "deletions": 0 if binary else int(entry["deletions"]),
            }
        )
    return result
