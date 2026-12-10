"""Version-pinned Pydantic migration references keyed by analyzer rule."""

from dataclasses import dataclass

VERSION = "2.10"
BASE_URL = "https://docs.pydantic.dev/2.10/migration/"


@dataclass(frozen=True)
class DocumentationReference:
    source: str
    version: str
    section: str
    url: str
    rules: tuple[str, ...]


SECTIONS = {
    "base-model": (
        "Changes to pydantic.BaseModel",
        "#changes-to-pydanticbasemodel",
        ("model-method", "model-metadata"),
    ),
    "generics": (
        "Changes to pydantic.generics.GenericModel",
        "#changes-to-pydanticgenericsgenericmodel",
        ("generic-model",),
    ),
    "config": ("Changes to config", "#changes-to-config", ("model-config",)),
    "validators": (
        "Changes to validators",
        "#changes-to-validators",
        ("validator", "root-validator", "validator-each-item"),
    ),
    "fields": ("Changes to pydantic.Field", "#changes-to-pydanticfield", ("optional-required",)),
    "settings": (
        "BaseSettings moved to pydantic-settings",
        "#basesettings-has-moved-to-pydantic-settings",
        ("base-settings",),
    ),
    "v1-compatibility": (
        "Continue using Pydantic V1 features",
        "#continue-using-pydantic-v1-features",
        ("compatibility-layer",),
    ),
    "migration-overview": ("Migration guide", "#migration-guide", ("wildcard-import",)),
}

DOCUMENTATION = tuple(
    DocumentationReference(
        source="pydantic-migration-guide",
        version=VERSION,
        section=section,
        url=f"{BASE_URL}{fragment}",
        rules=rules,
    )
    for section, fragment, rules in SECTIONS.values()
)

REFERENCES_BY_RULE = {
    rule: reference.url for reference in DOCUMENTATION for rule in reference.rules
}


def documentation_index():
    """Return JSON-safe source records and their analyzer rules."""
    return [
        {
            "source": reference.source,
            "version": reference.version,
            "section": reference.section,
            "url": reference.url,
            "rules": reference.rules,
        }
        for reference in DOCUMENTATION
    ]
