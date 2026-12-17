"""Tests for the read-only directory browsing endpoint used by the path picker."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from migration_agent.api import fs_browser
from migration_agent.api.app import create_app
from migration_agent.api.security import ALLOWED_ROOTS_ENV


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv(ALLOWED_ROOTS_ENV, str(tmp_path))
    with TestClient(create_app()) as test_client:
        yield test_client


def test_empty_path_returns_allowed_roots(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/fs/browse")
    assert response.status_code == 200
    body = response.json()
    assert body["path"] == ""
    assert body["directories"] == []
    assert body["files"] == []
    assert str(tmp_path.resolve()) in body["roots"]


def test_lists_only_directories(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "repo").mkdir()
    (tmp_path / "target").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / "note.txt").write_text("hello", encoding="utf-8")
    response = client.get("/fs/browse", params={"path": str(tmp_path)})
    assert response.status_code == 200
    body = response.json()
    assert body["path"] == str(tmp_path.resolve())
    assert sorted(body["directories"]) == ["repo", "target"]
    assert ".git" not in body["directories"]
    assert body["files"] == ["note.txt"]


@pytest.mark.skipif(
    os.name == "nt",
    reason="creating symlinks requires elevated privileges on Windows",
)
def test_symlinked_directory_is_not_listed(client: TestClient, tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside-dir"
    outside.mkdir(exist_ok=True)
    try:
        (tmp_path / "link").symlink_to(outside, target_is_directory=True)
        response = client.get("/fs/browse", params={"path": str(tmp_path)})
        assert response.status_code == 200
        assert "link" not in response.json()["directories"]
    finally:
        outside.rmdir()


def test_path_outside_allowed_roots_is_rejected(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/fs/browse", params={"path": str(tmp_path.parent)})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "path_not_allowed"


def test_parent_traversal_is_rejected(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/fs/browse", params={"path": str(tmp_path / "..")})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "path_not_allowed"


def test_missing_directory_is_rejected(client: TestClient, tmp_path: Path) -> None:
    response = client.get("/fs/browse", params={"path": str(tmp_path / "no-such-dir")})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_path"


def test_nested_directory_inside_root_is_allowed(client: TestClient, tmp_path: Path) -> None:
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    (nested / "child").mkdir()
    response = client.get("/fs/browse", params={"path": str(nested)})
    assert response.status_code == 200
    assert response.json()["directories"] == ["child"]


def test_resolve_native_dir_by_name_and_fingerprint(client: TestClient, tmp_path: Path) -> None:
    source = tmp_path / "workspace" / "pydantic-v2" / "source"
    source.mkdir(parents=True)
    (source / "pyproject.toml").write_text("[project]", encoding="utf-8")
    (source / "app").mkdir()
    (source / "app" / "main.py").write_text("x = 1", encoding="utf-8")
    response = client.post(
        "/fs/resolve-native",
        json={
            "name": "source",
            "kind": "dir",
            "samples": ["pyproject.toml", "app/main.py"],
            "file_size": None,
        },
    )
    assert response.status_code == 200
    assert response.json()["candidates"] == [str(source)]


def test_resolve_native_dir_disambiguates_by_fingerprint(
    client: TestClient, tmp_path: Path
) -> None:
    first = tmp_path / "a" / "source"
    second = tmp_path / "b" / "source"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    (first / "pyproject.toml").write_text("a", encoding="utf-8")
    (second / "setup.py").write_text("b", encoding="utf-8")
    response = client.post(
        "/fs/resolve-native",
        json={"name": "source", "kind": "dir", "samples": ["pyproject.toml"], "file_size": None},
    )
    assert response.status_code == 200
    assert response.json()["candidates"] == [str(first)]


def test_resolve_native_prefers_shallowest_match(client: TestClient, tmp_path: Path) -> None:
    canonical = tmp_path / "source"
    canonical.mkdir()
    (canonical / "app.py").write_text("x = 1", encoding="utf-8")
    duplicate = tmp_path / "artifacts" / "run" / "source"
    duplicate.mkdir(parents=True)
    (duplicate / "app.py").write_text("x = 1", encoding="utf-8")
    response = client.post(
        "/fs/resolve-native",
        json={"name": "source", "kind": "dir", "samples": ["app.py"]},
    )
    assert response.status_code == 200
    assert response.json()["candidates"] == [str(canonical)]


def test_resolve_native_file_uses_name_and_size(client: TestClient, tmp_path: Path) -> None:
    contract = tmp_path / "acceptance" / "test_contract.py"
    contract.parent.mkdir()
    contract.write_text("def test_ok(): pass", encoding="utf-8")
    response = client.post(
        "/fs/resolve-native",
        json={
            "name": "test_contract.py",
            "kind": "file",
            "samples": [],
            "file_size": len(contract.read_bytes()),
        },
    )
    assert response.status_code == 200
    assert response.json()["candidates"] == [str(contract)]

    wrong_size = client.post(
        "/fs/resolve-native",
        json={"name": "test_contract.py", "kind": "file", "samples": [], "file_size": 999999},
    )
    assert wrong_size.json()["candidates"] == []


def test_resolve_native_never_returns_paths_outside_roots(
    client: TestClient, tmp_path: Path
) -> None:
    outside = tmp_path.parent / "outside-source"
    outside.mkdir(exist_ok=True)
    try:
        (outside / "pyproject.toml").write_text("x", encoding="utf-8")
        response = client.post(
            "/fs/resolve-native",
            json={"name": "outside-source", "kind": "dir", "samples": ["pyproject.toml"]},
        )
        assert response.status_code == 200
        assert response.json()["candidates"] == []
    finally:
        (outside / "pyproject.toml").unlink(missing_ok=True)
        outside.rmdir()


def _make_dir_link(link: Path, target: Path) -> bool:
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode == 0
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        return False
    return True


def _remove_dir_link(link: Path) -> None:
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        link.rmdir()


def test_browse_filters_hidden_directories_and_files(client: TestClient, tmp_path: Path) -> None:
    (tmp_path / "visible").mkdir()
    (tmp_path / ".hidden-dir").mkdir()
    (tmp_path / "visible.txt").write_text("x", encoding="utf-8")
    (tmp_path / ".hidden.txt").write_text("x", encoding="utf-8")

    response = client.get("/fs/browse", params={"path": str(tmp_path)})

    assert response.status_code == 200
    body = response.json()
    assert body["directories"] == ["visible"]
    assert body["files"] == ["visible.txt"]

    hidden = fs_browser.browse(str(tmp_path), include_hidden=True)
    assert hidden["directories"] == ["visible"]
    assert ".hidden.txt" in hidden["files"]


@pytest.mark.skipif(os.name != "nt", reason="Windows junctions require mklink /J")
def test_windows_junction_is_filtered_from_browse_and_resolve(
    client: TestClient, tmp_path: Path
) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside-junction"
    target = outside / "project"
    target.mkdir(parents=True)
    (target / "marker.txt").write_text("x", encoding="utf-8")
    link = tmp_path / "link"
    if not _make_dir_link(link, outside):
        shutil.rmtree(outside, ignore_errors=True)
        pytest.skip("could not create junction")
    try:
        listing = client.get("/fs/browse", params={"path": str(tmp_path)})
        assert listing.status_code == 200
        assert "link" not in listing.json()["directories"]

        direct = client.get("/fs/browse", params={"path": str(link)})
        assert direct.status_code == 422
        assert direct.json()["error"]["code"] == "path_not_allowed"

        response = client.post(
            "/fs/resolve-native",
            json={"name": "project", "kind": "dir", "samples": ["marker.txt"]},
        )
        assert response.status_code == 200
        assert response.json()["candidates"] == []
    finally:
        _remove_dir_link(link)
        shutil.rmtree(outside, ignore_errors=True)


def test_resolve_native_rejects_candidate_resolved_outside_roots(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside-resolve"
    target = outside / "project"
    target.mkdir(parents=True)
    (target / "marker.txt").write_text("x", encoding="utf-8")
    link = tmp_path / "link"
    if not _make_dir_link(link, outside):
        shutil.rmtree(outside, ignore_errors=True)
        pytest.skip("could not create directory link")
    try:
        lexical = link / "project"
        with monkeypatch.context() as patcher:
            patcher.setattr(
                fs_browser.os,
                "walk",
                lambda _root, followlinks=False: [(str(lexical), [], ["marker.txt"])],
            )
            response = client.post(
                "/fs/resolve-native",
                json={"name": "project", "kind": "dir", "samples": ["marker.txt"]},
            )
        assert response.status_code == 200
        assert response.json()["candidates"] == []
    finally:
        _remove_dir_link(link)
        shutil.rmtree(outside, ignore_errors=True)
