"""Exercise cross-file evidence and counterexamples through the public analyzer."""

import hashlib
import json
from pathlib import Path

import pytest

from migration_agent.analysis import analyze_directory
from migration_agent.cli import main


def write(root: Path, path: str, text: str):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    write(tmp_path, "sample_app/__init__.py", "")
    write(
        tmp_path,
        "sample_app/models.py",
        """from pydantic import BaseModel
class Customer(BaseModel):
    name: str
class Plain:
    pass
""",
    )
    return tmp_path


def methods(report):
    return [hit for hit in report.findings if hit.rule == "model-method"]


@pytest.mark.parametrize(
    "statement,receiver",
    [
        ("from sample_app.models import Customer as Client", "Client"),
        ("import sample_app.models as schemas", "schemas.Customer"),
        ("import sample_app.models", "sample_app.models.Customer"),
        ("from .models import Customer", "Customer"),
        ("from . import models", "models.Customer"),
    ],
)
def test_absolute_relative_and_module_aliases_have_definition_evidence(
    project, statement, receiver
):
    write(project, "sample_app/service.py", f"{statement}\n{receiver}.parse_obj({{}}).dict()\n")
    report = analyze_directory(project)
    hits = methods(report)
    assert report.complete
    assert len(hits) == 2
    assert all(
        hit.path == "sample_app/service.py" and hit.confidence == "resolved_model" for hit in hits
    )
    assert all(
        any(
            item.path == "sample_app/models.py" and item.line == 2 and item.role == "definition"
            for item in hit.evidence
        )
        for hit in hits
    )
    assert all(
        any(
            item.path == "sample_app/service.py" and item.line == 1 and item.role == "import"
            for item in hit.evidence
        )
        for hit in hits
    )


def test_reexport_inheritance_and_test_context_are_linked(project):
    write(project, "sample_app/__init__.py", "from .models import Customer as PublicCustomer\n")
    write(
        project,
        "sample_app/child.py",
        """from . import PublicCustomer as Parent
class Child(Parent):
    nickname: str | None
    class Config:
        pass
""",
    )
    write(
        project,
        "sample_app/service.py",
        """from .child import Child
def payload(data):
    return Child.parse_obj(data).dict()
""",
    )
    write(
        project,
        "tests/test_service.py",
        """from sample_app.service import payload
def test_behavior():
    assert payload({})
""",
    )
    write(project, "tests/test_unrelated.py", "def test_other(): pass\n")
    report = analyze_directory(project)
    hit = methods(report)[0]
    evidence = {(item.path, item.role) for item in hit.evidence}
    assert ("sample_app/child.py", "definition") in evidence
    assert ("sample_app/models.py", "definition") in evidence
    assert ("sample_app/__init__.py", "import") in evidence
    assert any(
        hit.rule == "optional-required" and hit.path == "sample_app/child.py"
        for hit in report.findings
    )
    assert any(
        hit.rule == "model-config" and hit.path == "sample_app/child.py" for hit in report.findings
    )
    context = {item.path: item for item in report.context_files}
    assert context["tests/test_service.py"].role == "test"
    assert context["tests/test_service.py"].related_paths == ("sample_app/service.py",)
    assert "tests/test_unrelated.py" not in context
    assert any(
        link.path == "sample_app/service.py" and link.target == "sample_app/child.py"
        for link in report.import_links
    )


@pytest.mark.parametrize(
    "body",
    [
        "from sample_app.models import Plain as Customer\nCustomer.parse_obj({})\n",
        "from sample_app.models import Customer\ndef run(Customer):\n    Customer.parse_obj({})\n",
        "from sample_app.models import Customer\nCustomer = object()\nCustomer.parse_obj({})\n",
        "from sample_app.models import Customer\ndef run():\n    Customer.parse_obj({})\n    Customer = object()\n",
        "from sample_app.models import Customer\n[Customer.parse_obj({}) for Customer in []]\n",
        "from sample_app.models import Customer\nfrom elsewhere import *\nCustomer.parse_obj({})\n",
        "if condition:\n    from sample_app.models import Customer\nCustomer.parse_obj({})\n",
        "from sample_app.models import Customer\nCustomer.unknown_factory().dict()\n",
    ],
)
def test_plain_models_shadowing_and_unknown_factories_are_not_resolved(project, body):
    write(project, "sample_app/service.py", body)
    report = analyze_directory(project)
    assert not methods(report)


def test_cycles_and_rebound_or_decorated_models_are_not_models(project):
    write(project, "sample_app/a.py", "from .b import Customer\n")
    write(project, "sample_app/b.py", "from .a import Customer\n")
    write(project, "sample_app/service.py", "from .a import Customer\nCustomer.parse_obj({})\n")
    write(
        project,
        "sample_app/rebound.py",
        """from pydantic import BaseModel
class Customer(BaseModel): pass
Customer = object()
""",
    )
    write(
        project,
        "sample_app/decorated.py",
        """from pydantic import BaseModel
@unknown_decorator
class Wrapped(BaseModel): pass
""",
    )
    write(
        project,
        "sample_app/consumer.py",
        """from .rebound import Customer
from .decorated import Wrapped
Customer.parse_obj({})
Wrapped.parse_obj({})
""",
    )
    report = analyze_directory(project)
    assert report.complete
    assert not methods(report)
    assert {item.symbol for item in report.model_definitions} == {"sample_app.models.Customer"}


def test_src_layout_ambiguous_modules_and_partial_syntax(project):
    write(
        project,
        "src/other/models.py",
        """from pydantic import BaseModel
class Entry(BaseModel): pass
""",
    )
    write(project, "src/other/service.py", "from .models import Entry\nEntry.parse_obj({})\n")
    report = analyze_directory(project)
    assert len(methods(report)) == 1
    write(project, "other/models.py", "class Entry: pass\n")
    write(project, "broken.py", "def bad(:\n")
    report = analyze_directory(project)
    assert not report.complete
    assert not methods(report)
    assert {item["kind"] for item in report.diagnostics} == {
        "parse_or_read_error",
        "ambiguous_module",
    }


def test_analyzing_package_itself_resolves_relative_imports(project):
    write(project, "sample_app/service.py", "from .models import Customer\nCustomer.schema()\n")
    report = analyze_directory(project / "sample_app")
    assert len(methods(report)) == 1
    assert methods(report)[0].evidence[-1].path == "models.py"


def test_local_module_named_pydantic_does_not_establish_a_model(tmp_path):
    write(tmp_path, "pydantic.py", "class BaseModel: pass\n")
    write(
        tmp_path,
        "models.py",
        """from pydantic import BaseModel
class Plain(BaseModel): pass
""",
    )
    write(tmp_path, "service.py", "from models import Plain\nPlain.parse_obj({})\n")
    report = analyze_directory(tmp_path)
    assert report.model_definitions == []
    assert not methods(report)


def test_expanding_reexport_cycle_terminates(tmp_path):
    write(tmp_path, "a.py", "import b as X\n")
    write(tmp_path, "b.py", "from a import X as Y\n")
    write(tmp_path, "service.py", "from a import X\nX.Y.parse_obj({})\n")
    assert not methods(analyze_directory(tmp_path))


def test_cli_is_deterministic_and_preserves_every_source_byte(project, capsys):
    write(
        project, "sample_app/service.py", "from .models import Customer\nCustomer.parse_obj({})\n"
    )
    write(project, "tests/test_service.py", "from sample_app.service import run\n")
    write(project, "raise_on_import.py", "raise RuntimeError('never execute me')\n")

    def snapshot():
        return {
            p.relative_to(project).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in project.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    assert main(["analyze-pydantic", str(project)]) == 0
    first = capsys.readouterr().out
    assert main(["analyze-pydantic", str(project)]) == 0
    assert first == capsys.readouterr().out
    assert json.loads(first)["schema_version"] == 2
    assert snapshot() == before


def test_registered_sample_exposes_all_three_service_calls():
    root = Path(__file__).resolve().parents[1] / "benchmarks/pydantic-v2/source"
    report = analyze_directory(root)
    assert report.complete
    assert {(hit.line, hit.symbol) for hit in methods(report)} == {
        (5, "Customer.parse_obj"),
        (5, "Customer.parse_obj(data).dict"),
        (9, "Purchase.parse_obj"),
    }
    assert {item.path for item in report.context_files} == {
        "sample_app/models.py",
        "sample_app/service.py",
    }


def test_metadata_and_direct_constructor_keep_evidence(project):
    write(
        project,
        "sample_app/service.py",
        """from .models import Customer
Customer.__fields__
Customer(name='Ada').json()
""",
    )
    report = analyze_directory(project)
    hits = [hit for hit in report.findings if hit.path == "sample_app/service.py"]
    assert {hit.rule for hit in hits} == {"model-metadata", "model-method"}
    assert all(hit.confidence == "resolved_model" and hit.evidence for hit in hits)
