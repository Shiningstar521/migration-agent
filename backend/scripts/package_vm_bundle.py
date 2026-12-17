"""Create a small, hash-verifiable deployment bundle for the Ubuntu Docker worker."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import tarfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from tarfile import TarInfo

BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = BACKEND / "work" / "vm-deployment" / "migration-agent-backend.tar.gz"

PACKAGE_ROOT = Path("src/migration_agent")

REQUIRED_FILES = (
    Path(".dockerignore"),
    Path("README.md"),
    Path("pyproject.toml"),
    Path("uv.lock"),
    Path("docker/migration-runner.Dockerfile"),
    Path("scripts/run_agent_replay.py"),
    Path("scripts/run_agent_sample.py"),
    Path("scripts/run_sample_workflow.py"),
    Path("scripts/smoke_deepseek.py"),
    Path("benchmarks/pydantic-v2/acceptance/test_sample_contract.py"),
    Path("benchmarks/pydantic-v2/source/sample_app/__init__.py"),
    Path("benchmarks/pydantic-v2/source/sample_app/models.py"),
    Path("benchmarks/pydantic-v2/source/sample_app/service.py"),
    Path("benchmarks/pydantic-v2/environments/target/pyproject.toml"),
    Path("benchmarks/pydantic-v2/environments/target/uv.lock"),
)


def included_files() -> tuple[Path, ...]:
    """Return explicit deployment assets plus the complete package tree."""

    package_files = sorted(
        path.relative_to(BACKEND)
        for path in (BACKEND / PACKAGE_ROOT).rglob("*.py")
        if "__pycache__" not in path.parts
    )
    return (*REQUIRED_FILES, *package_files)


def _check_declared_readme(payloads: dict[str, bytes]) -> None:
    """Fail at packaging time if pyproject declares a readme the bundle omits.

    Hatchling validates ``project.readme`` while building metadata, so a missing
    README only surfaces when ``uv sync`` runs on the target host. Catching it
    here turns a remote build failure into a local packaging error.
    """
    declared = tomllib.loads(payloads["pyproject.toml"].decode("utf-8"))["project"].get("readme")
    if declared is None:
        return
    relative = declared["file"] if isinstance(declared, dict) else declared
    if relative not in payloads:
        raise RuntimeError(
            f"pyproject declares readme = {relative!r} but the bundle omits it; "
            "add it to INCLUDED_FILES"
        )


def create_bundle(output: Path) -> dict[str, object]:
    output = output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    payloads: dict[str, bytes] = {}
    for relative in included_files():
        source = BACKEND / relative
        if not source.is_file():
            raise FileNotFoundError(f"Required deployment file is missing: {source}")
        payloads[relative.as_posix()] = source.read_bytes()

    _check_declared_readme(payloads)

    checksums = "".join(
        f"{hashlib.sha256(content).hexdigest()}  {name}\n"
        for name, content in sorted(payloads.items())
    ).encode("utf-8")
    metadata = {
        "schema_version": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "python": "3.12.15",
        "pydantic_target": "2.10.6",
        "pytest_target": "9.2.0",
        "files": len(payloads),
        "files_sha256": {
            name: hashlib.sha256(content).hexdigest() for name, content in payloads.items()
        },
    }
    payloads["BUNDLE-MANIFEST.json"] = (
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    payloads["SHA256SUMS"] = checksums

    with tarfile.open(output, mode="w:gz", format=tarfile.PAX_FORMAT) as archive:
        for name, content in sorted(payloads.items()):
            info = TarInfo(name)
            info.size = len(content)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(content))

    archive_hash = hashlib.sha256(output.read_bytes()).hexdigest()
    return {
        "archive": str(output),
        "archive_sha256": archive_hash,
        "payload_files": len(metadata["files_sha256"]),
        "payload_bytes": sum(len(content) for content in payloads.values()),
        "manifest": metadata,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    print(json.dumps(create_bundle(args.output), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
