"""Safety and behavior tests for the bounded migration tools."""

import hashlib
import json
import os
import sys
from pathlib import Path

from migration_agent.cli import main
from migration_agent.tools import (
    apply_patch,
    capture_snapshot,
    create_checkpoint,
    create_task_workspace,
    generate_diff,
    read_file,
    restore_checkpoint,
    run_validation,
    search_text,
)


def _data(result):
    assert result.ok, result.to_json()
    assert result.data is not None
    return result.data


def _mark_managed_task(root: Path) -> Path:
    (root / ".git").mkdir(exist_ok=True)
    (root.parent / "task.json").write_text('{"task_id":"test"}', encoding="utf-8")
    return root


def test_read_and_search_are_bounded_and_path_safe(tmp_path: Path):
    (tmp_path / "app.py").write_bytes(b"class User:\n    pass\n")

    read = _data(read_file(tmp_path, "app.py", max_bytes=100))
    assert read["content"] == "class User:\n    pass\n"
    assert read["sha256"] == hashlib.sha256(b"class User:\n    pass\n").hexdigest()
    assert read_file(tmp_path, "app.py", max_bytes=2).error.code == "byte_limit"
    assert read_file(tmp_path, "../outside.py").error.code == "path_escape"

    search = _data(search_text(tmp_path, "User", max_matches=1))
    assert search["matches"] == [{"path": "app.py", "line": 1, "column": 7, "text": "class User:"}]
    assert search_text(tmp_path, "[", regex=True).error.code == "invalid_regex"


def test_search_does_not_follow_symlink(tmp_path: Path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside.py"
    outside.write_text("secret = True\n", encoding="utf-8")
    try:
        (tmp_path / "linked.py").symlink_to(outside)
    except OSError:
        outside.unlink(missing_ok=True)
        return
    result = _data(search_text(tmp_path, "secret"))
    assert result["matches"] == []


def test_patch_modifies_adds_deletes_and_rejects_mismatch_atomically(tmp_path: Path):
    _mark_managed_task(tmp_path)
    (tmp_path / "app.py").write_bytes(b"old = 1\nkeep = True\n")
    (tmp_path / "remove.txt").write_bytes(b"gone\n")
    patch = (
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,2 +1,2 @@\n"
        "-old = 1\n"
        "+new = 2\n"
        " keep = True\n"
        "--- a/remove.txt\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-gone\n"
        "--- /dev/null\n"
        "+++ b/added.txt\n"
        "@@ -0,0 +1 @@\n"
        "+created\n"
    )
    result = _data(apply_patch(tmp_path, patch))
    assert result["changed_files"] == ["app.py", "remove.txt", "added.txt"]
    assert (tmp_path / "app.py").read_bytes() == b"new = 2\nkeep = True\n"
    assert not (tmp_path / "remove.txt").exists()
    assert (tmp_path / "added.txt").read_bytes() == b"created\n"

    before = (tmp_path / "app.py").read_bytes()
    bad_patch = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-wrong\n+broken\n"
    failed = apply_patch(tmp_path, bad_patch)
    assert not failed.ok
    assert failed.error.code == "patch_mismatch"
    assert (tmp_path / "app.py").read_bytes() == before


def test_patch_rejects_parent_traversal(tmp_path: Path):
    assert apply_patch(tmp_path, "--- a/file\n+++ b/file\n@@ -1 +1 @@\n-x\n+y\n").error.code == (
        "not_task_repository"
    )
    _mark_managed_task(tmp_path)
    patch = "--- a/../escape.py\n+++ b/../escape.py\n@@ -1 +1 @@\n-old\n+new\n"
    result = apply_patch(tmp_path, patch)
    assert not result.ok
    assert result.error.code == "path_escape"


def test_validation_reports_exit_output_and_timeout(tmp_path: Path):
    assert run_validation(tmp_path, [sys.executable, "-c", "pass"]).error.code == (
        "not_task_repository"
    )
    _mark_managed_task(tmp_path)
    passed = _data(run_validation(tmp_path, [sys.executable, "-c", "print('ok')"]))
    assert passed["passed"] is True
    assert passed["returncode"] == 0
    assert passed["stdout"].splitlines() == ["ok"]

    failed = _data(run_validation(tmp_path, [sys.executable, "-c", "raise SystemExit(7)"]))
    assert failed["passed"] is False
    assert failed["returncode"] == 7

    noisy = _data(
        run_validation(
            tmp_path,
            [sys.executable, "-c", "print('x' * 100)"],
            max_output_bytes=5,
        )
    )
    assert noisy["stdout_truncated"] is True
    assert len(noisy["stdout"]) == 5

    timeout = _data(
        run_validation(
            tmp_path,
            [sys.executable, "-c", "import time; time.sleep(10)"],
            timeout_seconds=0.2,
        )
    )
    assert timeout["timed_out"] is True
    assert timeout["passed"] is False


def test_diff_tracks_changes_and_new_files(tmp_path: Path):
    (tmp_path / "app.py").write_bytes(b"value = 1\n")
    before = capture_snapshot(tmp_path)
    (tmp_path / "app.py").write_bytes(b"value = 2\n")
    (tmp_path / "new.py").write_bytes(b"pass\n")
    result = _data(generate_diff(tmp_path, before))
    assert result["changed_files"] == ["app.py", "new.py"]
    assert "-value = 1" in result["patch"]
    assert "+value = 2" in result["patch"]
    assert "+++ b/new.py" in result["patch"]


def test_task_workspace_checkpoint_and_restore_leave_source_unchanged(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    original = source / "app.py"
    original.write_bytes(b"value = 1\n")
    original_hash = hashlib.sha256(original.read_bytes()).hexdigest()
    (source / ".venv").mkdir()
    (source / ".venv" / "large.txt").write_text("ignored", encoding="utf-8")

    created = _data(create_task_workspace(source, tmp_path / "tasks"))
    repository = Path(created["repository"])
    assert created["copied_files"] == 1
    assert (repository / "app.py").read_bytes() == b"value = 1\n"
    assert not (repository / ".venv").exists()

    (repository / "app.py").write_bytes(b"value = 2\n")
    checkpoint = _data(create_checkpoint(repository, message="After edit"))["checkpoint"]
    (repository / "app.py").write_bytes(b"value = 3\n")
    (repository / "untracked.py").write_bytes(b"pass\n")
    _data(restore_checkpoint(repository, checkpoint))
    assert (repository / "app.py").read_bytes() == b"value = 2\n"
    assert not (repository / "untracked.py").exists()
    assert hashlib.sha256(original.read_bytes()).hexdigest() == original_hash


def test_checkpoint_refuses_non_task_repository(tmp_path: Path):
    if os.name == "nt" and not Path("E:/App/git/Git/bin/git.exe").exists():
        return
    ordinary = tmp_path / "ordinary"
    ordinary.mkdir()
    (ordinary / ".git").mkdir()
    assert create_checkpoint(ordinary).error.code == "not_task_repository"


def test_cli_exposes_structured_tool_results(tmp_path: Path, capsys):
    _mark_managed_task(tmp_path)
    (tmp_path / "app.py").write_bytes(b"value = 1\n")
    assert main(["tool", "read", str(tmp_path), "app.py"]) == 0
    read = json.loads(capsys.readouterr().out)
    assert read["tool"] == "read_file"
    assert read["ok"] is True

    assert (
        main(
            [
                "tool",
                "validate",
                "--timeout",
                "5",
                str(tmp_path),
                "--",
                sys.executable,
                "-c",
                "print('validated')",
            ]
        )
        == 0
    )
    validation = json.loads(capsys.readouterr().out)
    assert validation["data"]["passed"] is True
