"""Verify evidence, shadowing, partial reports and read-only source traversal."""

import hashlib
import json
from pathlib import Path

from migration_agent.analysis import analyze_directory
from migration_agent.cli import main


def write(root: Path, text: str, name="models.py") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_import_aliases_model_fields_config_and_uncertain_methods(tmp_path):
    write(
        tmp_path,
        """from pydantic import BaseModel as Model, validator as check
from typing import Optional as Maybe
class Customer(Model):
    nickname: Maybe[str]
    description: str | None
    @check('tags', each_item=True)
    def normalize(cls, value):
        return value
    class Config:
        allow_population_by_field_name = True
Customer.parse_obj({}).dict()
""",
    )
    report = analyze_directory(tmp_path)
    assert report.complete
    assert report.scanned_files == 1
    assert [(hit.rule, hit.line) for hit in report.findings] == [
        ("validator", 1),
        ("optional-required", 4),
        ("optional-required", 5),
        ("validator-each-item", 6),
        ("model-config", 9),
        ("model-method", 11),
        ("model-method", 11),
    ]
    assert all(hit.path == "models.py" and hit.column > 0 for hit in report.findings)
    methods = [hit for hit in report.findings if hit.rule == "model-method"]
    assert all(hit.confidence == "resolved_model" for hit in methods)
    assert all(any(item.symbol == "models.Customer" for item in hit.evidence) for hit in methods)


def test_module_alias_and_shadowed_function_parameter(tmp_path):
    write(
        tmp_path,
        """import pydantic as pd
@pd.validator('value', each_item=True)
def outside(value):
    return value
def local(pd):
    return pd.validator('value', each_item=True)
""",
    )
    hits = analyze_directory(tmp_path).findings
    assert {(hit.rule, hit.line) for hit in hits} == {("validator", 2), ("validator-each-item", 2)}


def test_rebinding_comprehensions_and_unrelated_symbols(tmp_path):
    write(
        tmp_path,
        """import pydantic as pd
import json
def local():
    pd.validator('x', each_item=True)
    pd = object()
[pd.validator('x', each_item=True) for pd in []]
json.dict()
class Plain:
    name: str | None
    class Config:
        pass
""",
    )
    assert analyze_directory(tmp_path).findings == []


def test_class_namespace_is_not_a_closure_and_local_annotations_are_not_fields(tmp_path):
    write(
        tmp_path,
        """import pydantic as pd
class Model(pd.BaseModel):
    pd = object()
    def method(self):
        name: str | None
        pd.validator('x', each_item=True)
""",
    )
    hits = analyze_directory(tmp_path).findings
    assert {(hit.rule, hit.line) for hit in hits} == {("validator", 6), ("validator-each-item", 6)}


def test_unrelated_file_does_not_produce_method_candidates(tmp_path):
    write(
        tmp_path,
        """def validator(value): return value
value.dict()
""",
    )
    assert analyze_directory(tmp_path).findings == []


def test_star_import_is_reported_and_prevents_assuming_a_binding(tmp_path):
    write(
        tmp_path,
        """import pydantic as pd
from unknown import *
pd.validator('x', each_item=True)
""",
    )
    hits = analyze_directory(tmp_path).findings
    assert [hit.rule for hit in hits] == ["wildcard-import"]
    assert hits[0].confidence == "uncertain"


def test_source_is_not_executed_and_all_bytes_and_names_are_preserved(tmp_path):
    write(
        tmp_path,
        """import pydantic
raise RuntimeError('must not execute')
""",
    )
    write(tmp_path, "not python !!!", ".venv/ignored.py")
    write(tmp_path, "preserve me", "data.txt")

    def snapshot():
        return {
            path.relative_to(tmp_path).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in tmp_path.rglob("*")
            if path.is_file()
        }

    before = snapshot()
    report = analyze_directory(tmp_path)
    assert report.complete and report.scanned_files == 1
    assert snapshot() == before


def test_syntax_errors_and_size_limits_leave_a_partial_report(tmp_path, capsys):
    write(
        tmp_path,
        """def broken(:
""",
        "bad.py",
    )
    write(
        tmp_path,
        """from pydantic.generics import GenericModel
""",
        "good.py",
    )
    assert main(["analyze-pydantic", str(tmp_path)]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["complete"] is False
    assert report["scanned_files"] == 1
    assert report["diagnostics"][0]["path"] == "bad.py"
    assert report["findings"][0]["rule"] == "generic-model"
    limited = analyze_directory(tmp_path, max_file_bytes=1)
    assert limited.skipped_files == 2 and not limited.complete


def test_pep263_encoding_and_missing_directory(tmp_path, capsys):
    path = tmp_path / "encoded.py"
    path.write_bytes(
        """# coding: latin-1
# café
from pydantic import validator
""".encode("latin-1")
    )
    assert analyze_directory(tmp_path).findings[0].rule == "validator"
    assert main(["analyze-pydantic", str(tmp_path / "missing")]) == 1
    assert "does not exist" in capsys.readouterr().err
