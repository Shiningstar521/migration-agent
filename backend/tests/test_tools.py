"""Safety and behavior tests for the bounded migration tools."""

import base64
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from migration_agent.cli import main
from migration_agent.tools import (
    FileSnapshot,
    ToolError,
    ToolResult,
    apply_patch,
    build_docker_validation_command,
    capture_snapshot,
    create_checkpoint,
    create_task_workspace,
    generate_diff,
    load_snapshot,
    read_file,
    replace_text,
    restore_checkpoint,
    run_docker_validation,
    run_validation,
    sanitized_env,
    save_snapshot,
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
    prefix = _data(read_file(tmp_path, "app.py", max_bytes=2))
    assert prefix["content"] == "cl"
    assert prefix["next_offset"] == 2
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


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits are not portable to Windows")
def test_patch_preserves_existing_file_mode(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"old = 1\n")
    os.chmod(target, 0o640)
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old = 1\n+new = 2\n"
    _data(apply_patch(tmp_path, patch))
    assert stat.S_IMODE(target.stat().st_mode) == 0o640

    added_patch = "--- /dev/null\n+++ b/added.py\n@@ -0,0 +1 @@\n+created\n"
    _data(apply_patch(tmp_path, added_patch))
    assert stat.S_IMODE((tmp_path / "added.py").stat().st_mode) == 0o644


def test_patch_rejects_test_infrastructure_changes(tmp_path: Path):
    _mark_managed_task(tmp_path)
    existing = tmp_path / "conftest.py"
    existing.write_bytes(b"original\n")
    for name in (
        "tests/conftest.py",
        "pytest.ini",
        "pytest.py",
        "tox.ini",
        "setup.cfg",
        "sitecustomize.py",
    ):
        patch = f"--- /dev/null\n+++ b/{name}\n@@ -0,0 +1 @@\n+created\n"
        result = apply_patch(tmp_path, patch)
        assert not result.ok
        assert result.error.code == "test_infrastructure_change"
        assert not (tmp_path / name).exists()

    modify = "--- a/conftest.py\n+++ b/conftest.py\n@@ -1 +1 @@\n-original\n+changed\n"
    result = apply_patch(tmp_path, modify)
    assert not result.ok
    assert result.error.code == "test_infrastructure_change"
    assert existing.read_bytes() == b"original\n"


def test_patch_pure_insertion_after_line_one(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"line1\nline2\n")
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1,0 +2 @@\n+INSERTED\n"

    _data(apply_patch(tmp_path, patch))

    assert target.read_bytes() == b"line1\nINSERTED\nline2\n"


def test_patch_pure_insertion_at_start(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"line1\nline2\n")
    patch = "--- a/app.py\n+++ b/app.py\n@@ -0,0 +1 @@\n+INSERTED\n"

    _data(apply_patch(tmp_path, patch))

    assert target.read_bytes() == b"INSERTED\nline1\nline2\n"


def test_patch_pure_insertion_after_nth_line(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"a\nb\nc\n")
    patch = "--- a/app.py\n+++ b/app.py\n@@ -2,0 +3 @@\n+INSERTED\n"

    _data(apply_patch(tmp_path, patch))

    assert target.read_bytes() == b"a\nb\nINSERTED\nc\n"


def test_patch_added_line_without_trailing_newline_stays_separate(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"a\nb\nc\n")
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1,1 +1,2 @@\n a\n+INSERTED"

    _data(apply_patch(tmp_path, patch))

    assert target.read_bytes() == b"a\nINSERTED\nb\nc\n"


def test_patch_added_line_with_crlf_has_one_carriage_return(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"a\r\nb\r\nc\r\n")
    patch = "--- a/app.py\r\n+++ b/app.py\r\n@@ -1,1 +1,2 @@\r\n a\r\n+X"

    _data(apply_patch(tmp_path, patch))

    assert target.read_bytes() == b"a\r\nX\r\nb\r\nc\r\n"


def test_read_file_supports_offset(tmp_path: Path):
    _mark_managed_task(tmp_path)
    (tmp_path / "text.txt").write_bytes(b"0123456789")

    data = _data(read_file(tmp_path, "text.txt", max_bytes=100, offset=4))
    assert data["content"] == "456789"
    assert data["content_offset"] == 4
    assert data["total_chars"] == 10
    assert data["next_offset"] is None


def test_read_file_pages_files_larger_than_max_bytes(tmp_path: Path):
    (tmp_path / "large.txt").write_text("a" * 500_000, encoding="utf-8")

    first = _data(read_file(tmp_path, "large.txt", max_bytes=1_000))
    assert first["content"] == "a" * 1_000
    assert first["content_bytes"] == 1_000
    assert first["content_offset"] == 0
    assert first["total_chars"] == 500_000
    assert first["next_offset"] == 1_000

    last = _data(read_file(tmp_path, "large.txt", max_bytes=1_000, offset=499_000))
    assert last["content"] == "a" * 1_000
    assert last["next_offset"] is None


def test_read_file_does_not_split_multibyte_characters(tmp_path: Path):
    (tmp_path / "unicode.txt").write_text("你好世界", encoding="utf-8")

    first = _data(read_file(tmp_path, "unicode.txt", max_bytes=7))
    assert first["content"] == "你好"
    assert first["content_bytes"] == 6
    assert first["next_offset"] == 2

    second = _data(read_file(tmp_path, "unicode.txt", max_bytes=7, offset=2))
    assert second["content"] == "世界"
    assert second["next_offset"] is None


def test_read_file_rejects_byte_budget_smaller_than_next_character(tmp_path: Path):
    (tmp_path / "unicode.txt").write_text("你", encoding="utf-8")

    result = read_file(tmp_path, "unicode.txt", max_bytes=1)
    assert result.ok is False
    assert result.error.code == "byte_limit"


def test_read_file_rejects_file_over_internal_cap(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("migration_agent.tools.MAX_INTERNAL_FILE_BYTES", 5)
    (tmp_path / "large.txt").write_text("0123456789", encoding="utf-8")

    result = read_file(tmp_path, "large.txt", max_bytes=2)
    assert result.ok is False
    assert result.error.code == "byte_limit"


def test_snapshot_round_trip_and_hash_validation(tmp_path: Path):
    payload = "hello 你好".encode()
    snapshot = FileSnapshot(
        files={"a.txt": hashlib.sha256(payload).hexdigest()},
        contents={"a.txt": payload},
    )
    path = tmp_path / "snapshot.json"
    save_snapshot(path, snapshot)

    assert load_snapshot(path) == snapshot

    data = json.loads(path.read_text(encoding="utf-8"))
    data["contents"]["a.txt"] = base64.b64encode(b"tampered").decode("ascii")
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ToolError) as captured:
        load_snapshot(path)
    assert captured.value.code == "invalid_snapshot"


def test_run_validation_strips_sensitive_environment(tmp_path: Path, monkeypatch):
    _mark_managed_task(tmp_path)
    monkeypatch.setenv("REVIEW_SECRET_TOKEN", "secret-value")
    monkeypatch.setenv("MIGRATION_AGENT_DATABASE_URL", "database-url-secret")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "stripe-secret-value")
    monkeypatch.setenv("ORDINARY_VALUE", "ordinary-value")

    result = _data(
        run_validation(
            tmp_path,
            [
                sys.executable,
                "-c",
                "import os; "
                "print(os.environ.get('REVIEW_SECRET_TOKEN')); "
                "print(os.environ.get('MIGRATION_AGENT_DATABASE_URL')); "
                "print(os.environ.get('STRIPE_SECRET_KEY')); "
                "print(os.environ.get('ORDINARY_VALUE'))",
            ],
            env={"PYTHONPATH": None},
        )
    )

    assert result["passed"] is True
    assert "secret-value" not in result["stdout"]
    assert "database-url-secret" not in result["stdout"]
    assert "stripe-secret-value" not in result["stdout"]
    assert "ordinary-value" in result["stdout"]


def test_patch_can_remove_line_starting_with_double_dash(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "dash.txt"
    target.write_bytes(b"-- foo\nbar\n")
    patch = "--- a/dash.txt\n+++ b/dash.txt\n@@ -1,2 +1,1 @@\n--- foo\n bar\n"

    _data(apply_patch(tmp_path, patch))

    assert target.read_bytes() == b"bar\n"


def test_apply_patch_returns_write_error(tmp_path: Path, monkeypatch):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"value = 1\n")
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n"

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("migration_agent.tools.os.replace", fail)
    result = apply_patch(tmp_path, patch)

    assert not result.ok
    assert result.error.code == "write_error"
    assert target.read_bytes() == b"value = 1\n"


def test_apply_patch_rolls_back_written_files_on_later_failure(tmp_path: Path, monkeypatch):
    _mark_managed_task(tmp_path)
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"
    first.write_bytes(b"first = 1\n")
    second.write_bytes(b"second = 1\n")
    patch = (
        "--- a/first.py\n"
        "+++ b/first.py\n"
        "@@ -1 +1 @@\n"
        "-first = 1\n"
        "+first = 2\n"
        "--- a/second.py\n"
        "+++ b/second.py\n"
        "@@ -1 +1 @@\n"
        "-second = 1\n"
        "+second = 2\n"
    )
    real_replace = os.replace

    def fail_second(source, destination):
        if Path(destination).name == "second.py":
            raise OSError("disk full")
        return real_replace(source, destination)

    monkeypatch.setattr("migration_agent.tools.os.replace", fail_second)

    result = apply_patch(tmp_path, patch)

    assert not result.ok
    assert result.error.code == "write_error"
    assert result.error.details["path"] == "second.py"
    assert result.error.details["written"] == ["first.py"]
    assert first.read_bytes() == b"first = 1\n"
    assert second.read_bytes() == b"second = 1\n"


def test_docker_command_rejects_comma_in_task_path(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_bytes(b"value = 1\n")
    created = _data(create_task_workspace(source, tmp_path / "workspace,comma"))
    repository = Path(created["repository"])

    with pytest.raises(ToolError) as error:
        build_docker_validation_command(repository, ["python", "-c", "print(1)"])

    assert error.value.code == "invalid_mount"


def test_replace_text_returns_write_error(tmp_path: Path, monkeypatch):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"value = 1\n")

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("migration_agent.tools.os.replace", fail)
    result = replace_text(tmp_path, "app.py", "value = 1\n", "value = 2\n")

    assert not result.ok
    assert result.error.code == "write_error"
    assert target.read_bytes() == b"value = 1\n"


def test_patch_error_suggests_correct_hunk_header(tmp_path: Path):
    _mark_managed_task(tmp_path)
    (tmp_path / "app.py").write_bytes(b"value = 1\n")
    patch = "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n-value = 1\n+value = 2\n"

    result = apply_patch(tmp_path, patch)

    assert not result.ok
    assert result.error.code == "invalid_patch"
    assert result.error.details["suggested_header"] == "@@ -1,1 +1,1 @@"
    assert "@@ -1,1 +1,1 @@" in result.error.message
    assert (tmp_path / "app.py").read_bytes() == b"value = 1\n"


def test_replace_text_is_exact_ambiguous_and_protected(tmp_path: Path):
    _mark_managed_task(tmp_path)
    target = tmp_path / "app.py"
    target.write_bytes(b"value = 1\nvalue = 1\n")

    ambiguous = replace_text(tmp_path, "app.py", "value = 1\n", "value = 2\n")
    assert not ambiguous.ok
    assert ambiguous.error.code == "ambiguous_match"
    assert target.read_bytes() == b"value = 1\nvalue = 1\n"

    replaced = _data(
        replace_text(
            tmp_path,
            "app.py",
            "value = 1\n",
            "value = 2\n",
            replace_all=True,
        )
    )
    assert replaced["replacements"] == 2
    assert target.read_bytes() == b"value = 2\nvalue = 2\n"

    missing = replace_text(tmp_path, "app.py", "not present", "x")
    assert not missing.ok
    assert missing.error.code == "text_not_found"

    conftest = tmp_path / "conftest.py"
    conftest.write_bytes(b"value = 1\n")
    protected = replace_text(tmp_path, "conftest.py", "value = 1\n", "value = 2\n")
    assert not protected.ok
    assert protected.error.code == "test_infrastructure_change"
    assert conftest.read_bytes() == b"value = 1\n"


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
    if os.name == "nt" and shutil.which("git") is None:
        return
    ordinary = tmp_path / "ordinary"
    ordinary.mkdir()
    (ordinary / ".git").mkdir()
    assert create_checkpoint(ordinary).error.code == "not_task_repository"


def test_task_workspace_checkpoints_cover_gitignored_files(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / ".gitignore").write_text("generated.py\n*.secret\n", encoding="utf-8")
    (source / "app.py").write_bytes(b"value = 1\n")
    (source / "generated.py").write_bytes(b"generated = 1\n")

    created = _data(create_task_workspace(source, tmp_path / "tasks"))
    repository = Path(created["repository"])
    (repository / "generated.py").write_bytes(b"generated = 2\n")
    checkpoint = _data(create_checkpoint(repository, message="After ignored edit"))["checkpoint"]
    (repository / "generated.py").write_bytes(b"generated = 3\n")
    (repository / "new.secret").write_bytes(b"new\n")

    _data(restore_checkpoint(repository, checkpoint))

    assert (repository / "generated.py").read_bytes() == b"generated = 2\n"
    assert not (repository / "new.secret").exists()


def test_cli_exposes_structured_tool_results(tmp_path: Path, capsys, monkeypatch):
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

    monkeypatch.setattr(
        "migration_agent.cli.run_docker_validation",
        lambda root, command, **kwargs: ToolResult(
            "run_docker_validation",
            True,
            data={"command": list(command), "image": kwargs["image"]},
        ),
    )
    assert (
        main(
            [
                "tool",
                "validate-docker",
                "--root",
                str(tmp_path),
                "--image",
                "migration-agent-runner:py312",
                "--",
                "python",
                "-m",
                "pytest",
            ]
        )
        == 0
    )
    docker = json.loads(capsys.readouterr().out)
    assert docker["data"]["image"] == "migration-agent-runner:py312"
    assert docker["data"]["command"] == ["python", "-m", "pytest"]


def test_docker_command_has_isolation_and_resource_limits(tmp_path: Path):
    _mark_managed_task(tmp_path)
    command = build_docker_validation_command(
        tmp_path,
        ["python", "-m", "pytest"],
        image="migration-agent-runner:py312",
        container_name="migration-agent-test",
        memory="768m",
        cpus=1.5,
        pids_limit=64,
    )
    assert command[0:2] == ["docker", "run"]
    assert "--network" in command and command[command.index("--network") + 1] == "none"
    assert "--memory" in command and command[command.index("--memory") + 1] == "768m"
    assert "--cpus" in command and command[command.index("--cpus") + 1] == "1.5"
    assert "--pids-limit" in command and command[command.index("--pids-limit") + 1] == "64"
    assert "--read-only" in command
    assert "--cap-drop=ALL" in command
    assert "--security-opt=no-new-privileges:true" in command
    assert any("target=/workspace,readonly" in value for value in command)


def test_docker_validation_saves_logs_and_metadata(tmp_path: Path, monkeypatch):
    _mark_managed_task(tmp_path)

    class FakeProcess:
        def __init__(self):
            self.stdout = io.BytesIO(b"2 passed in 0.1s\n")
            self.stderr = io.BytesIO(b"")
            self.returncode = 0

        def wait(self, timeout=None):
            return self.returncode

        def poll(self):
            return self.returncode

    captured = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        return FakeProcess()

    monkeypatch.setattr("migration_agent.tools.subprocess.Popen", fake_popen)
    result = run_docker_validation(tmp_path, ["python", "-m", "pytest"])
    data = _data(result)
    assert data["passed"] is True
    artifacts = Path(data["artifact_directory"])
    assert (artifacts / "stdout.log").read_text(encoding="utf-8") == "2 passed in 0.1s\n"
    record = json.loads((artifacts / "result.json").read_text(encoding="utf-8"))
    assert record["limits"]["network"] == "none"
    assert record["limits"]["read_only_root_and_source"] is True
    assert captured["command"][0:2] == ["docker", "run"]
    assert data["stdout"].startswith("2 passed")


def test_docker_validation_rejects_source_tree_without_writing_artifacts(tmp_path: Path):
    raw_source = tmp_path / "raw-source"
    raw_source.mkdir()
    result = run_docker_validation(raw_source, ["python", "-m", "pytest"])
    assert not result.ok
    assert result.error.code == "not_task_repository"
    assert not (tmp_path / "artifacts").exists()


def test_docker_timeout_removes_container_and_records_timeout(tmp_path: Path, monkeypatch):
    _mark_managed_task(tmp_path)

    class TimeoutProcess:
        def __init__(self):
            self.stdout = io.BytesIO(b"starting tests\n")
            self.stderr = io.BytesIO(b"")
            self.returncode = None
            self.wait_calls = 0
            self.pid = 12345

        def wait(self, timeout=None):
            self.wait_calls += 1
            if self.wait_calls == 1:
                raise subprocess.TimeoutExpired("docker run", timeout)
            return self.returncode

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -9

    cleanup_calls = []
    process = TimeoutProcess()
    monkeypatch.setattr("migration_agent.tools.subprocess.Popen", lambda *a, **k: process)
    monkeypatch.setattr(
        "migration_agent.tools.subprocess.run",
        lambda command, **kwargs: cleanup_calls.append(command),
    )
    result = run_docker_validation(tmp_path, ["python", "-m", "pytest"], timeout_seconds=0.1)
    data = _data(result)
    assert data["timed_out"] is True
    assert data["passed"] is False
    assert cleanup_calls[0][:3] == ["docker", "rm", "--force"]
    record = json.loads(
        (Path(data["artifact_directory"]) / "result.json").read_text(encoding="utf-8")
    )
    assert record["timed_out"] is True


def test_sanitized_env_removes_credential_like_variables():
    env = sanitized_env(
        {
            "PATH": "/bin",
            "DEEPSEEK_API_KEY": "secret",
            "MIGRATION_AGENT_DATABASE_URL": "db",
            "DATABASE_URL": "postgresql://user:pass@host/db",
            "REDIS_URL": "redis://host:6379/0",
            "PGPASSWORD": "secret",
            "CUSTOM_TOKEN": "token",
            "OTHER_SECRET": "secret",
            "NORMAL": "ok",
        }
    )
    assert env == {"PATH": "/bin", "NORMAL": "ok"}


def test_create_task_workspace_refuses_existing_directory_without_deleting(tmp_path: Path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_bytes(b"value = 1\n")
    workspace_root = tmp_path / "tasks"
    task_id = "11111111-1111-1111-1111-111111111111"
    existing = workspace_root / task_id
    existing.mkdir(parents=True)
    sentinel = existing / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    result = create_task_workspace(source, workspace_root, task_id=task_id)

    assert not result.ok
    assert result.error is not None and result.error.code == "workspace_exists"
    assert sentinel.read_text(encoding="utf-8") == "keep"
