"""Check version-pinned references and hard budgets on selected source context."""

import json

import pytest

from migration_agent.analysis import analyze_directory
from migration_agent.cli import main
from migration_agent.context import ContextError, select_context
from migration_agent.reference_index import VERSION, documentation_index
from migration_agent.scope import TaskScope
from migration_agent.source_index import ContextFile


def test_docs_are_pinned_to_target_version_with_rule_specific_sections():
    entries = documentation_index()
    assert entries and {item["version"] for item in entries} == {VERSION}
    assert {rule for item in entries for rule in item["rules"]} >= {
        "model-method",
        "model-config",
        "validator",
        "optional-required",
        "generic-model",
        "base-settings",
        "compatibility-layer",
    }
    assert all(
        item["url"].startswith("https://docs.pydantic.dev/2.10/") and item["url"].count("#") == 1
        for item in entries
    )


def test_rules_link_to_the_specific_versioned_section(tmp_path):
    path = tmp_path / "models.py"
    path.write_text(
        """from pydantic import BaseModel, validator
class Customer(BaseModel):
    name: str | None
    @validator('name')
    def check(cls, value): return value
    class Config: pass
Customer.parse_obj({})
""",
        encoding="utf-8",
    )
    report = analyze_directory(tmp_path)
    references = {finding.rule: finding.reference for finding in report.findings}
    assert references["model-method"].endswith("#changes-to-pydanticbasemodel")
    assert references["model-config"].endswith("#changes-to-config")
    assert references["validator"].endswith("#changes-to-validators")
    assert references["optional-required"].endswith("#changes-to-pydanticfield")


def test_context_prioritizes_candidate_then_model_then_tests_and_honors_budgets(tmp_path):
    (tmp_path / "service.py").write_text(
        "from models import Customer\nCustomer.parse_obj({})\n", encoding="utf-8"
    )
    (tmp_path / "models.py").write_text("class Customer: pass\n", encoding="utf-8")
    (tmp_path / "tests.py").write_text("assert True\n", encoding="utf-8")
    report = analyze_directory(tmp_path)
    report.context_files = [
        ContextFile("tests.py", "test", ("imports_related_file",), ("service.py",)),
        ContextFile("models.py", "source", ("model_definition",), ()),
        ContextFile("service.py", "source", ("migration_candidate",), ()),
    ]
    bundle = select_context(tmp_path, report, max_files=2, max_bytes=1000)
    assert [item.path for item in bundle.sources] == ["service.py", "models.py"]
    assert bundle.omitted == [{"path": "tests.py", "reason": "file_limit"}]
    assert bundle.used_files == 2
    assert bundle.used_bytes == sum(item.byte_count for item in bundle.sources)
    assert all(len(item.sha256) == 64 for item in bundle.sources)
    assert bundle.complete is False

    one_file = select_context(tmp_path, report, max_files=2, max_bytes=60)
    assert one_file.sources[0].path == "service.py"
    assert all(item.byte_count <= 60 for item in one_file.sources)
    assert one_file.used_bytes <= 60
    assert {item["reason"] for item in one_file.omitted} == {"byte_limit"}


def test_context_scope_and_core_files_take_priority(tmp_path):
    (tmp_path / "fastapi_pagination").mkdir()
    (tmp_path / "examples").mkdir()
    (tmp_path / "fastapi_pagination" / "api.py").write_text("value = 1\n", encoding="utf-8")
    (tmp_path / "fastapi_pagination" / "bases.py").write_text("value = 2\n", encoding="utf-8")
    (tmp_path / "examples" / "demo.py").write_text("value = 3\n", encoding="utf-8")
    report = analyze_directory(tmp_path)
    report.context_files = [
        ContextFile("examples/demo.py", "source", ("migration_candidate",), ()),
        ContextFile("fastapi_pagination/bases.py", "source", ("model_definition",), ()),
    ]

    bundle = select_context(
        tmp_path,
        report,
        max_files=2,
        max_bytes=1000,
        scope=TaskScope(include=("fastapi_pagination/**",)),
        core_files=("fastapi_pagination/api.py",),
    )

    assert [item.path for item in bundle.sources] == [
        "fastapi_pagination/api.py",
        "fastapi_pagination/bases.py",
    ]
    assert bundle.omitted == []
    assert all("examples/" not in item.path for item in bundle.sources)

    limited = select_context(
        tmp_path,
        report,
        max_files=1,
        max_bytes=1000,
        scope=TaskScope(include=("fastapi_pagination/**",)),
        core_files=("fastapi_pagination/api.py",),
    )
    assert [item.path for item in limited.sources] == ["fastapi_pagination/api.py"]
    assert limited.omitted == [{"path": "fastapi_pagination/bases.py", "reason": "file_limit"}]
    assert limited.complete is False

    with pytest.raises(ContextError):
        select_context(
            tmp_path,
            report,
            scope=TaskScope(include=("fastapi_pagination/**",)),
            core_files=("examples/demo.py",),
        )
    with pytest.raises(ContextError):
        select_context(
            tmp_path,
            report,
            scope=TaskScope(include=("fastapi_pagination/**",)),
            core_files=("fastapi_pagination/missing.py",),
        )


def test_context_empty_report_uses_candidate_paths_and_exposes_doc_index(tmp_path):
    (tmp_path / "models.py").write_text(
        "from pydantic import BaseModel\nclass Model(BaseModel): pass\n", encoding="utf-8"
    )
    report = analyze_directory(tmp_path)
    report.context_files = []
    bundle = select_context(tmp_path, report)
    assert bundle.sources == []
    assert bundle.complete
    assert len(bundle.documentation) == len(documentation_index())


def test_context_limits_and_escaping_paths_are_rejected_or_omitted(tmp_path):
    report = analyze_directory(tmp_path)
    for kwargs in (
        {"max_files": 0},
        {"max_files": 101},
        {"max_bytes": 0},
        {"max_bytes": 1_000_001},
    ):
        try:
            select_context(tmp_path, report, **kwargs)
        except ContextError:
            pass
        else:
            raise AssertionError(f"Invalid budget accepted: {kwargs}")
    report.context_files = [ContextFile("../outside.py", "source", ("migration_candidate",), ())]
    bundle = select_context(tmp_path, report)
    assert bundle.sources == []
    assert bundle.omitted[0]["reason"] == "missing_or_unsafe_path"


def test_context_cli_returns_bounded_machine_readable_content(tmp_path, capsys):
    (tmp_path / "models.py").write_text(
        "from pydantic import BaseModel\nclass Model(BaseModel): pass\n", encoding="utf-8"
    )
    (tmp_path / "service.py").write_text(
        "from models import Model\nModel.parse_obj({})\n", encoding="utf-8"
    )
    assert main(["migration-docs"]) == 0
    references = json.loads(capsys.readouterr().out)
    assert all(item["version"] == "2.10" for item in references)
    assert main(["select-context", str(tmp_path), "--max-files", "1", "--max-bytes", "200"]) == 2
    bundle = json.loads(capsys.readouterr().out)
    assert bundle["used_files"] <= 1
    assert bundle["used_bytes"] <= 200
    assert bundle["sources"][0]["path"] == "service.py"
