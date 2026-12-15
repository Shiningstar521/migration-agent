"""Exercise baseline discovery against real temporary Git repositories."""

import json
import subprocess
from pathlib import Path

import pytest

from migration_agent.cli import main
from migration_agent.repository import RepositoryError, inspect_repository


def git(path: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-C", str(path), *arguments],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout.strip()


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "sample repository"
    root.mkdir()
    git(root, "init", "--initial-branch=main")
    (root / "models.py").write_text("VALUE = 1\n", encoding="utf-8")
    git(root, "add", "models.py")
    git(
        root,
        "-c",
        "user.name=Test User",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-m",
        "Create baseline",
    )
    return root


def test_resolves_commit_from_nested_directory_without_changes(repository: Path) -> None:
    nested = repository / "nested"
    nested.mkdir()
    expected_commit = git(repository, "rev-parse", "HEAD")
    before = (repository / "models.py").read_bytes()

    snapshot = inspect_repository(nested)

    assert Path(snapshot.root) == repository.resolve()
    assert snapshot.commit == expected_commit
    assert snapshot.dirty is False
    assert (repository / "models.py").read_bytes() == before
    assert git(repository, "rev-parse", "HEAD") == expected_commit


def test_require_root_rejects_nested_directory(repository: Path) -> None:
    nested = repository / "nested"
    nested.mkdir()

    with pytest.raises(RepositoryError, match="not its root"):
        inspect_repository(nested, require_root=True)

    snapshot = inspect_repository(repository, require_root=True)
    assert Path(snapshot.root) == repository.resolve()


@pytest.mark.parametrize("change", ["tracked", "untracked", "staged"])
def test_detects_changes_without_modifying_them(repository: Path, change: str) -> None:
    target = repository / ("new.py" if change == "untracked" else "models.py")
    target.write_text("VALUE = 2\n", encoding="utf-8")
    if change == "staged":
        git(repository, "add", "models.py")
    before = git(repository, "status", "--porcelain=v1", "--untracked-files=all")

    assert inspect_repository(repository).dirty is True
    assert git(repository, "status", "--porcelain=v1", "--untracked-files=all") == before
    assert target.read_text(encoding="utf-8") == "VALUE = 2\n"


def test_rejects_repository_without_a_commit(tmp_path: Path) -> None:
    git(tmp_path, "init", "--initial-branch=main")
    with pytest.raises(RepositoryError, match="existing commit"):
        inspect_repository(tmp_path)


def test_rejects_non_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Guard against --basetemp being placed inside this project's Git worktree.
    ceiling = tmp_path
    for candidate in (tmp_path, *tmp_path.parents):
        if (candidate / ".git").exists():
            ceiling = candidate
            break
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(ceiling.resolve()))

    with pytest.raises(RepositoryError):
        inspect_repository(tmp_path)


def test_reports_missing_directory_to_stderr(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert main(["inspect-repo", str(tmp_path / "missing")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "does not exist" in captured.err


def test_cli_returns_machine_readable_snapshot(
    repository: Path, capsys: pytest.CaptureFixture
) -> None:
    assert main(["inspect-repo", str(repository)]) == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["commit"] == git(repository, "rev-parse", "HEAD")
    assert report["dirty"] is False
    assert captured.err == ""


def test_cli_require_root_rejects_nested_directory(
    repository: Path, capsys: pytest.CaptureFixture
) -> None:
    nested = repository / "nested"
    nested.mkdir()

    assert main(["inspect-repo", str(nested), "--require-root"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "not its root" in captured.err
