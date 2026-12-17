"""Scope metadata and hard scope enforcement tests."""

import json
from pathlib import Path

import pytest

from migration_agent.scope import ScopeError, TaskScope
from migration_agent.tools import (
    apply_patch,
    create_task_workspace,
    list_files,
    read_file,
    replace_text,
    search_text,
)


def _data(result):
    assert result.ok, result.to_json()
    assert result.data is not None
    return result.data


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    (source / "fastapi_pagination" / "ext").mkdir(parents=True)
    (source / "examples").mkdir()
    (source / "fastapi_pagination" / "api.py").write_bytes(b"value = 1\n")
    (source / "fastapi_pagination" / "__init__.py").write_bytes(b"")
    (source / "fastapi_pagination" / "ext" / "sqlalchemy.py").write_bytes(b"secret = 'ext'\n")
    (source / "examples" / "demo.py").write_bytes(b"secret = 'example'\n")
    (source / "pyproject.toml").write_bytes(b"[project]\n")
    return source


def _task(tmp_path: Path):
    source = _source(tmp_path)
    scope = TaskScope(
        include=("fastapi_pagination/**",),
        exclude=("fastapi_pagination/ext/**",),
    )
    created = _data(
        create_task_workspace(
            source,
            tmp_path / "tasks",
            scope=scope,
            source_commit="9c47b84",
            core_files=("fastapi_pagination/api.py",),
        )
    )
    repository = Path(created["repository"])
    metadata = json.loads(
        (Path(created["task_directory"]) / "task.json").read_text(encoding="utf-8")
    )
    return source, repository, metadata


def test_scope_patterns_and_precedence():
    scope = TaskScope(
        include=("fastapi_pagination/**",),
        exclude=("fastapi_pagination/ext/**",),
    )
    assert scope.allows("fastapi_pagination/api.py")
    assert not scope.allows("fastapi_pagination/ext/sqlalchemy.py")
    assert not scope.allows("examples/demo.py")
    assert TaskScope().allows("anything.py")
    with pytest.raises(ScopeError):
        TaskScope(include=("../escape/**",))
    with pytest.raises(ScopeError):
        TaskScope(include=("/absolute/**",))
    with pytest.raises(ScopeError):
        TaskScope(include=("",))


def test_scope_star_stays_within_a_path_segment():
    immediate = TaskScope(include=("pkg/*.py",))
    assert immediate.allows("pkg/api.py")
    assert not immediate.allows("pkg/sub/module.py")

    recursive = TaskScope(include=("**/*.py",))
    assert recursive.allows("root.py")
    assert recursive.allows("pkg/sub/module.py")
    assert not recursive.allows("pkg/data.json")

    directory = TaskScope(include=("pkg/**",))
    assert directory.allows("pkg/api.py")
    assert directory.allows("pkg/sub/module.py")
    assert not directory.allows("other/api.py")


def test_task_metadata_records_full_copy_scope_and_core_files(tmp_path: Path):
    _, repository, metadata = _task(tmp_path)

    assert metadata["copy_mode"] == "full"
    assert metadata["source_commit"] == "9c47b84"
    assert metadata["scope"] == {
        "include": ["fastapi_pagination/**"],
        "exclude": ["fastapi_pagination/ext/**"],
    }
    assert metadata["core_files"] == ["fastapi_pagination/api.py"]
    assert (repository / "examples" / "demo.py").is_file()
    assert (repository / "pyproject.toml").is_file()


def test_tools_enforce_scope(tmp_path: Path):
    _, repository, _ = _task(tmp_path)

    assert read_file(repository, "fastapi_pagination/api.py").ok
    assert read_file(repository, "examples/demo.py").error.code == "path_out_of_scope"
    assert (
        read_file(repository, "fastapi_pagination/ext/sqlalchemy.py").error.code
        == "path_out_of_scope"
    )

    search = _data(search_text(repository, "secret"))
    assert [item["path"] for item in search["matches"]] == []
    assert search["scope_excluded"] > 0

    listed = _data(list_files(repository, glob="**/*.py"))
    assert listed["files"] == ["fastapi_pagination/__init__.py", "fastapi_pagination/api.py"]
    assert listed["scope"]["include"] == ["fastapi_pagination/**"]

    patch = (
        "--- a/examples/demo.py\n"
        "+++ b/examples/demo.py\n"
        "@@ -1 +1 @@\n"
        "-secret = 'example'\n"
        "+secret = 'changed'\n"
    )
    result = apply_patch(repository, patch)
    assert not result.ok
    assert result.error.code == "path_out_of_scope"
    assert (repository / "examples" / "demo.py").read_text(
        encoding="utf-8"
    ) == "secret = 'example'\n"

    allowed_patch = (
        "--- a/fastapi_pagination/api.py\n"
        "+++ b/fastapi_pagination/api.py\n"
        "@@ -1 +1 @@\n"
        "-value = 1\n"
        "+value = 2\n"
    )
    _data(apply_patch(repository, allowed_patch))
    assert read_file(repository, "fastapi_pagination/api.py").data["content"] == "value = 2\n"

    out_of_scope_replace = replace_text(
        repository, "examples/demo.py", "secret = 'example'", "secret = 'changed'"
    )
    assert out_of_scope_replace.error.code == "path_out_of_scope"
    in_scope_replace = _data(
        replace_text(repository, "fastapi_pagination/api.py", "value = 2\n", "value = 3\n")
    )
    assert in_scope_replace["changed_files"] == ["fastapi_pagination/api.py"]
    assert read_file(repository, "fastapi_pagination/api.py").data["content"] == "value = 3\n"


def test_core_files_must_exist_and_be_in_scope(tmp_path: Path):
    source = _source(tmp_path)
    scope = TaskScope(include=("fastapi_pagination/**",))

    out_of_scope = create_task_workspace(
        source,
        tmp_path / "tasks-a",
        scope=scope,
        core_files=("examples/demo.py",),
    )
    assert not out_of_scope.ok
    assert out_of_scope.error.code == "core_file_out_of_scope"

    missing = create_task_workspace(
        source,
        tmp_path / "tasks-b",
        scope=scope,
        core_files=("fastapi_pagination/missing.py",),
    )
    assert not missing.ok
    assert missing.error.code == "missing_core_file"


def test_malformed_task_metadata_fails_closed(tmp_path: Path):
    _source, repository, _metadata = _task(tmp_path)
    (repository.parent / "task.json").write_text("{not json", encoding="utf-8")

    read = read_file(repository, "fastapi_pagination/api.py")
    assert read.ok is False
    assert read.error.code == "invalid_task_scope"

    patch = apply_patch(
        repository,
        "--- a/fastapi_pagination/api.py\n"
        "+++ b/fastapi_pagination/api.py\n"
        "@@ -1 +1 @@\n"
        "-value = 1\n"
        "+value = 2\n",
    )
    assert patch.ok is False
    assert patch.error.code == "invalid_task_scope"
