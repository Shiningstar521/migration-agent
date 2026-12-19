"""Public APIModel and APISettings behavior at the pinned fastapi-utils release."""

from types import SimpleNamespace

import pytest
from fastapi_utils.api_model import APIMessage, APIModel
from pydantic import BaseModel, ValidationError


class User(APIModel):
    user_name: str


@pytest.mark.parametrize("field", ["user_name", "userName"])
def test_api_model_accepts_field_names_and_aliases(field):
    assert User(**{field: "Ada"}).user_name == "Ada"


def test_schema_uses_camel_case():
    schema = User.model_json_schema() if hasattr(User, "model_json_schema") else User.schema()
    assert set(schema["properties"]) == {"userName"}


def test_loads_from_object_attributes():
    source = SimpleNamespace(user_name="Ada")
    user = User.model_validate(source) if hasattr(User, "model_validate") else User.from_orm(source)
    assert user.user_name == "Ada"


def test_message_is_native_to_the_installed_pydantic_version():
    assert issubclass(APIMessage, BaseModel)
    assert APIMessage(detail="ok").detail == "ok"
    with pytest.raises(ValidationError):
        APIMessage()


@pytest.fixture
def settings_api(monkeypatch):
    from fastapi_utils.api_settings import APISettings, get_api_settings

    for field in ("title", "docs_url", "redoc_url", "openapi_url", "disable_docs", "debug"):
        monkeypatch.delenv(f"API_{field.upper()}", raising=False)
        monkeypatch.delenv(f"api_{field}", raising=False)
    get_api_settings.cache_clear()
    try:
        yield APISettings, get_api_settings
    finally:
        get_api_settings.cache_clear()


def test_reads_prefixed_environment_with_native_models(settings_api, monkeypatch):
    api_settings, _ = settings_api
    monkeypatch.setenv("API_TITLE", "Environment")
    monkeypatch.setenv("API_DEBUG", "true")

    assert issubclass(api_settings, BaseModel)
    assert api_settings().title == "Environment"
    assert api_settings().debug is True
    assert api_settings(title="Override").title == "Override"


def test_settings_validates_assignment(settings_api):
    api_settings, _ = settings_api
    settings = api_settings()
    settings.debug = "true"
    assert settings.debug is True
    with pytest.raises(ValidationError):
        settings.debug = "invalid"


def test_settings_can_disable_documentation(settings_api, monkeypatch):
    api_settings, _ = settings_api
    monkeypatch.setenv("API_DISABLE_DOCS", "true")
    kwargs = api_settings().fastapi_kwargs
    assert [kwargs[key] for key in ("docs_url", "redoc_url", "openapi_url")] == [None] * 3


def test_settings_are_cached_until_invalidated(settings_api, monkeypatch):
    _, get_api_settings = settings_api
    monkeypatch.setenv("API_TITLE", "First")
    first = get_api_settings()
    monkeypatch.setenv("API_TITLE", "Second")
    assert get_api_settings() is first
    assert first.title == "First"
    get_api_settings.cache_clear()
    assert get_api_settings().title == "Second"
