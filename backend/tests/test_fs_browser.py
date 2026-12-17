"""Tests for the read-only directory browsing endpoint used by the path picker."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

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
