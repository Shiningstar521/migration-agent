"""Model settings resolution, validation and HTTP contract tests."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from migration_agent.agent.model import ModelConfig, ModelError
from migration_agent.agent.model_settings import (
    ModelSettingsValidationError,
    ModelTestError,
    classify_model_test_error,
    mask_api_key,
    resolve_model_config,
    validate_base_url,
    validate_override_fields,
)
from migration_agent.agent.model_settings import (
    test_model_connection as probe_model,
)
from migration_agent.agent.service import AgentService
from migration_agent.api import service_adapter as adapter_module
from migration_agent.api.app import create_app
from migration_agent.storage import TaskRepository, open_database
from migration_agent.storage.models import Base

ENV_KEYS = (
    "DEEPSEEK_API_KEY",
    "DEEPSEEK_MODEL",
    "DEEPSEEK_BASE_URL",
    "DEEPSEEK_TIMEOUT",
    "DEEPSEEK_MAX_RETRIES",
)


@pytest.fixture()
def clean_env(monkeypatch):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture()
def repository(tmp_path):
    database = open_database(f"sqlite+pysqlite:///{(tmp_path / 'settings.db').as_posix()}")
    Base.metadata.create_all(database.engine)
    try:
        yield TaskRepository(database.sessions)
    finally:
        database.engine.dispose()


@pytest.fixture()
def client(repository):
    service = AgentService(repository)
    with TestClient(create_app(service=service)) as test_client:
        yield test_client


def test_resolve_without_database_or_env_reports_unconfigured(clean_env, repository) -> None:
    resolved = resolve_model_config(repository)

    assert resolved.configured is False
    assert resolved.source == "none"
    assert resolved.api_key == ""
    assert resolved.api_key_hint == ""
    assert resolved.provider == "deepseek"
    assert resolved.model == "deepseek-flash"
    assert resolved.base_url == "https://api.deepseek.com"
    assert resolved.timeout_seconds == 120.0
    assert resolved.max_retries == 3
    assert resolved.updated_at is None


def test_resolve_uses_environment_layer_and_fixed_hint(clean_env, monkeypatch, repository) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-secret-key-9876")
    monkeypatch.setenv("DEEPSEEK_MODEL", "env-model")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.example/v1")
    monkeypatch.setenv("DEEPSEEK_TIMEOUT", "45")
    monkeypatch.setenv("DEEPSEEK_MAX_RETRIES", "5")

    resolved = resolve_model_config(repository)

    assert resolved.configured is True
    assert resolved.source == "env"
    assert resolved.api_key == "env-secret-key-9876"
    assert resolved.api_key_hint == "****"
    assert resolved.model == "env-model"
    assert resolved.base_url == "https://env.example/v1"
    assert resolved.timeout_seconds == 45.0
    assert resolved.max_retries == 5


def test_resolve_database_overrides_per_field_and_falls_back_for_null(
    clean_env, monkeypatch, repository
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-secret-key-9876")
    monkeypatch.setenv("DEEPSEEK_MODEL", "env-model")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.example/v1")
    monkeypatch.setenv("DEEPSEEK_TIMEOUT", "not-a-number")
    repository.upsert_app_settings(
        {
            "provider": "openai",
            "model": "db-model",
            "timeout_seconds": 30.0,
        }
    )

    resolved = resolve_model_config(repository)

    # Invalid inherited DEEPSEEK_TIMEOUT is skipped because the DB overrides it.
    assert resolved.provider == "openai"
    assert resolved.model == "db-model"
    assert resolved.base_url == "https://env.example/v1"
    assert resolved.timeout_seconds == 30.0
    assert resolved.max_retries == 3
    assert resolved.api_key == "env-secret-key-9876"
    assert resolved.source == "env"
    assert resolved.updated_at is not None


def test_resolve_database_api_key_marks_source_settings(clean_env, monkeypatch, repository) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-secret-key-9876")
    repository.upsert_app_settings({"api_key": "sk-database-secret-1234"})

    resolved = resolve_model_config(repository)

    assert resolved.source == "settings"
    assert resolved.api_key == "sk-database-secret-1234"
    assert resolved.api_key_hint == "sk-…1234"


def test_mask_api_key_rules() -> None:
    assert mask_api_key("", "none") == ""
    assert mask_api_key("anything", "env") == "****"
    assert mask_api_key("short", "settings") == "****"
    assert mask_api_key("12345678", "settings") == "****"
    assert mask_api_key("123456789", "settings") == "123…6789"
    assert mask_api_key("abc-def-key-xyz", "settings") == "abc…-xyz"


def test_model_config_from_env_can_skip_required_key(clean_env) -> None:
    config = ModelConfig.from_env(require_key=False)
    assert config.api_key == ""
    assert config.model == "deepseek-flash"
    with pytest.raises(ModelError):
        ModelConfig.from_env()


def test_validate_base_url_rules() -> None:
    assert validate_base_url(" https://api.example.com/v1/ ") == "https://api.example.com/v1"
    assert validate_base_url("http://localhost:8000/v1/") == "http://localhost:8000/v1"
    assert validate_base_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    assert validate_base_url("http://[::1]:8000/v1") == "http://[::1]:8000/v1"

    for invalid in (
        "http://api.example.com/v1",
        "ftp://api.example.com",
        "https://user:pass@api.example.com/v1",
        "https://api.example.com/v1?x=1",
        "https://api.example.com/v1#frag",
        "https://api.example.com/v1?",
        "https://",
        "not-a-url",
        "",
        "https://api.example.com/" + "a" * 600,
    ):
        with pytest.raises(ModelSettingsValidationError):
            validate_base_url(invalid)


def test_validate_override_fields_only_validates_submitted_fields() -> None:
    assert validate_override_fields({"provider": "custom", "model": "org/model-v2.1"}) == {
        "provider": "custom",
        "model": "org/model-v2.1",
    }
    with pytest.raises(ModelSettingsValidationError):
        validate_override_fields({"provider": "unknown"})
    with pytest.raises(ModelSettingsValidationError):
        validate_override_fields({"model": "has space"})
    with pytest.raises(ModelSettingsValidationError):
        validate_override_fields({"api_key": ""})
    with pytest.raises(ModelSettingsValidationError):
        validate_override_fields({"api_key": "sk-abc def"})
    with pytest.raises(ModelSettingsValidationError):
        validate_override_fields({"timeout_seconds": 4})
    with pytest.raises(ModelSettingsValidationError):
        validate_override_fields({"timeout_seconds": 601})
    with pytest.raises(ModelSettingsValidationError):
        validate_override_fields({"max_retries": 11})


def test_classify_model_test_error_reasons() -> None:
    class FakeError(Exception):
        def __init__(self, message: str, status_code: int | None = None) -> None:
            super().__init__(message)
            self.status_code = status_code

    assert (
        classify_model_test_error(FakeError("invalid api key", 401), "sk-secret") == "invalid_key"
    )
    assert classify_model_test_error(FakeError("model not found", 404)) == "model_not_found"
    assert (
        classify_model_test_error(FakeError("The model does not exist", 400)) == "model_not_found"
    )
    assert classify_model_test_error(FakeError("request timed out")) == "timeout"
    assert classify_model_test_error(FakeError("connection refused")) == "unreachable"


def test_model_connection_disables_redirects_uses_five_second_timeout_and_redacts_key(
    monkeypatch, caplog
) -> None:
    captured: dict = {}

    class FakeHttpClient:
        def __init__(self, **kwargs) -> None:
            captured["http_client"] = kwargs

        def close(self) -> None:
            pass

    class FakeCompletions:
        def create(self, **kwargs):
            raise FakeStatusError("Incorrect API key provided: sk-super-secret", 401)

    class FakeChat:
        completions = FakeCompletions()

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            captured["openai"] = kwargs
            self.chat = FakeChat()

        def close(self) -> None:
            pass

    class FakeStatusError(Exception):
        def __init__(self, message: str, status_code: int) -> None:
            super().__init__(message)
            self.status_code = status_code

    import httpx
    import openai

    monkeypatch.setattr(httpx, "Client", FakeHttpClient)
    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    config = ModelConfig(
        api_key="sk-super-secret",
        base_url="https://api.example.com/v1",
        model="test-model",
    )
    with caplog.at_level(logging.WARNING):
        with pytest.raises(ModelTestError) as raised:
            probe_model(config)

    assert raised.value.reason == "invalid_key"
    assert captured["http_client"]["follow_redirects"] is False
    assert captured["http_client"]["timeout"] == 5.0
    assert captured["openai"]["max_retries"] == 0
    assert captured["openai"]["timeout"] == 5.0
    assert "sk-super-secret" not in caplog.text


def test_api_get_unconfigured_and_put_partial_preserves_env(
    clean_env, monkeypatch, client, repository
) -> None:
    response = client.get("/settings/model")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["source"] == "none"
    assert body["api_key_hint"] == ""

    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-secret-key-9876")
    monkeypatch.setenv("DEEPSEEK_MODEL", "env-model")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://env.example/v1")

    response = client.put(
        "/settings/model",
        json={
            "provider": "deepseek",
            "model": "db-model",
            "base_url": "https://db.example/v1/",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "env"
    assert body["api_key_hint"] == "****"
    assert body["model"] == "db-model"
    assert body["base_url"] == "https://db.example/v1"
    row = repository.get_app_settings()
    assert row is not None
    assert row["api_key"] is None
    assert row["timeout_seconds"] is None
    assert row["max_retries"] is None

    response = client.put("/settings/model", json={"api_key": "sk-database-secret-1234"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "settings"
    assert body["api_key_hint"] == "sk-…1234"
    assert "sk-database-secret-1234" not in response.text
    assert body["model"] == "db-model"
    assert body["base_url"] == "https://db.example/v1"

    response = client.put("/settings/model", json={"model": "next-model"})
    assert response.status_code == 200
    row = repository.get_app_settings()
    assert row is not None
    assert row["api_key"] == "sk-database-secret-1234"
    assert row["base_url"] == "https://db.example/v1"
    assert row["model"] == "next-model"


def test_api_put_rejects_invalid_fields_without_changing_config(
    clean_env, client, repository
) -> None:
    assert client.put("/settings/model", json={"model": "saved-model"}).status_code == 200

    cases = [
        {"api_key": ""},
        {"base_url": "http://remote.example.com/v1"},
        {"base_url": "https://user:pass@example.com/v1"},
        {"base_url": "https://example.com/v1?x=1"},
        {"provider": "invalid"},
        {"model": "bad model name"},
        {"timeout_seconds": 4},
        {"timeout_seconds": 601},
        {"max_retries": -1},
        {"max_retries": 11},
        {"unknown": "field"},
    ]
    for payload in cases:
        response = client.put("/settings/model", json=payload)
        assert response.status_code == 422, (payload, response.text)
        assert response.json()["error"]["code"] == "invalid_request"

    row = repository.get_app_settings()
    assert row is not None
    assert row["model"] == "saved-model"
    assert row["api_key"] is None


def test_api_put_ignores_invalid_environment_when_database_overrides(
    clean_env, monkeypatch, client
) -> None:
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "http://intranet.local/v1")
    monkeypatch.setenv("DEEPSEEK_TIMEOUT", "not-a-number")

    response = client.put(
        "/settings/model",
        json={"api_key": "sk-database-secret-1234", "timeout_seconds": 30},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "settings"
    assert body["base_url"] == "http://intranet.local/v1"
    assert body["timeout_seconds"] == 30.0


def test_api_delete_removes_overrides_and_falls_back(
    clean_env, monkeypatch, client, repository
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env-secret-key-9876")
    assert (
        client.put("/settings/model", json={"api_key": "sk-database-secret-1234"}).status_code
        == 200
    )
    assert client.get("/settings/model").json()["source"] == "settings"

    response = client.delete("/settings/model")
    assert response.status_code == 204
    assert response.content == b""
    assert repository.get_app_settings() is None
    body = client.get("/settings/model").json()
    assert body["source"] == "env"
    assert body["api_key_hint"] == "****"


def test_api_model_test_uses_merged_config_without_persisting(
    clean_env, monkeypatch, client, repository
) -> None:
    captured: list[ModelConfig] = []

    def fake_probe(config: ModelConfig) -> int:
        captured.append(config)
        return 42

    monkeypatch.setattr(adapter_module, "test_model_connection", fake_probe)
    assert (
        client.put(
            "/settings/model",
            json={
                "api_key": "sk-saved-secret-1234",
                "model": "saved-model",
                "base_url": "https://saved.example/v1",
            },
        ).status_code
        == 200
    )

    response = client.post("/settings/model/test", json={"model": "probe-model"})
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "model": "probe-model", "latency_ms": 42}
    assert captured[-1].api_key == "sk-saved-secret-1234"
    assert captured[-1].model == "probe-model"
    assert captured[-1].base_url == "https://saved.example/v1"
    row = repository.get_app_settings()
    assert row is not None
    assert row["model"] == "saved-model"

    response = client.post("/settings/model/test", json={"api_key": "sk-new-secret-5678"})
    assert response.status_code == 200
    assert captured[-1].api_key == "sk-new-secret-5678"

    invalid = client.post("/settings/model/test", json={"base_url": "http://remote.example.com"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_request"


def test_api_model_test_failure_returns_reason_detail(clean_env, monkeypatch, client) -> None:
    def fake_probe(_config: ModelConfig) -> int:
        raise ModelTestError("timeout")

    monkeypatch.setattr(adapter_module, "test_model_connection", fake_probe)
    response = client.post("/settings/model/test", json={"api_key": "sk-test-secret"})
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "model_test_failed"
    assert body["error"]["detail"] == {"reason": "timeout"}


def test_app_settings_repository_upsert_get_delete(repository) -> None:
    assert repository.get_app_settings() is None
    first = repository.upsert_app_settings({"model": "m1"})
    assert first["model"] == "m1"
    assert first["api_key"] is None
    assert first["updated_at"] is not None
    second = repository.upsert_app_settings({"api_key": "sk-12345678"})
    assert second["model"] == "m1"
    assert second["api_key"] == "sk-12345678"
    repository.delete_app_settings()
    assert repository.get_app_settings() is None
