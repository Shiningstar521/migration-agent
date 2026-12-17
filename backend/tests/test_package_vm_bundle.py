"""Tests for the Linux worker deployment bundle manifest."""

import importlib.util
import os
import subprocess
import sys
import tarfile
from pathlib import Path


def load_packager():
    script = Path(__file__).resolve().parents[1] / "scripts" / "package_vm_bundle.py"
    spec = importlib.util.spec_from_file_location("package_vm_bundle", script)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_bundle_includes_complete_importable_package(tmp_path: Path) -> None:
    module = load_packager()
    output = tmp_path / "bundle.tar.gz"
    module.create_bundle(output)

    package_root = module.BACKEND / "src"
    expected_package_files = {
        path.relative_to(module.BACKEND).as_posix()
        for path in (package_root / "migration_agent").rglob("*.py")
        if "__pycache__" not in path.parts
    }
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    with tarfile.open(output) as archive:
        names = set(archive.getnames())
        assert expected_package_files <= names
        assert {"pyproject.toml", "uv.lock", "BUNDLE-MANIFEST.json", "SHA256SUMS"} <= names
        archive.extractall(extracted, filter="data")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(extracted / "src")
    imported = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import migration_agent.cli, migration_agent.agent.service, "
                "migration_agent.api.app, migration_agent.worker.tasks"
            ),
        ],
        cwd=extracted,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert imported.returncode == 0, imported.stderr
