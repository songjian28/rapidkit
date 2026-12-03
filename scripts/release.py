"""Local/CI release checks; this helper never uploads or reads credentials."""

import argparse
import ast
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import venv
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def project():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def check(tag=None):
    config = project()
    assert config.get("authors"), "Set project.authors"
    assert config.get("license"), "Choose project.license"
    assert (ROOT / "LICENSE").is_file(), "Add the chosen LICENSE text"
    assert re.fullmatch(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?", config["version"]), (
        "Use X.Y.Z or X.Y.ZrcN"
    )
    if tag:
        assert tag == f"v{config['version']}", "Git tag must match project.version"
    for path in ("docs/PYPI_README.md", "docs/INTEGRATION.zh-CN.md", "CHANGELOG.md"):
        assert (ROOT / path).is_file(), path
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{config['version']}]" in changelog, "Add this version to CHANGELOG.md"
    for filename in ("docs/PYPI_README.md", "docs/INTEGRATION.zh-CN.md"):
        body = (ROOT / filename).read_text(encoding="utf-8")
        for code in re.findall(r"```python\n(.*?)```", body, re.S):
            ast.parse(code, filename=filename)
    print(f"Release metadata OK: {config['name']} {config['version']}")
    if not config.get("urls"):
        print("NOTE: repository URLs are not configured yet; add them once the repository exists.")


def distributions(directory):
    wheels, sources = list(directory.glob("*.whl")), list(directory.glob("*.tar.gz"))
    assert len(wheels) == len(sources) == 1, (
        "Use a fresh directory with exactly one wheel and sdist"
    )
    return wheels[0], sources[0]


def safe_names(names, *, wheel=False):
    for name in names:
        parts = PurePosixPath(name).parts
        assert ".." not in parts and not name.startswith("/"), name
        assert not any(
            part in {".git", ".venv", "node_modules", ".uv-cache", ".npm-cache", "__pycache__"}
            for part in parts
        ), name
        assert not any(part in {".env", ".pypirc", "credentials"} for part in parts), name
        assert not name.endswith((".db", ".db-wal", ".db-shm", ".pyc")), name
        assert "script/private/" not in name, name
        if wheel:
            assert not name.startswith(("app/", "tests/", "migrations/")), name


def artifacts(directory, output=None):
    config = project()
    wheel, source = distributions(directory)
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        safe_names(names, wheel=True)
        metadata = [name for name in names if name.endswith(".dist-info/METADATA")]
        assert len(metadata) == 1
        headers = BytesParser().parsebytes(archive.read(metadata[0]))
        assert headers["Name"] == config["name"]
        assert headers["Version"] == config["version"]
        assert headers["License-Expression"] == config["license"]
        assert any(name.endswith("/licenses/LICENSE") for name in names)
        for name in ("docs/INTEGRATION.zh-CN.md", "docs/examples/notes_main.py", "README.md"):
            assert archive.read("rapidkit/" + name) == (ROOT / name).read_bytes(), name
        for path in (ROOT / "src/rapidkit/admin/static").rglob("*"):
            if path.is_file():
                relative = path.relative_to(ROOT / "src").as_posix()
                assert archive.read(relative) == path.read_bytes(), relative
    with tarfile.open(source) as archive:
        safe_names(archive.getnames())
        metadata = [
            member
            for member in archive.getmembers()
            if member.name.endswith("/PKG-INFO") and member.name.count("/") == 1
        ]
        assert len(metadata) == 1
        headers = BytesParser().parsebytes(archive.extractfile(metadata[0]).read())
        assert headers["Name"] == config["name"] and headers["Version"] == config["version"]
    report = {
        "name": config["name"],
        "version": config["version"],
        "author": config["authors"],
        "license": config["license"],
        "uploaded": False,
        "files": [
            {
                "filename": path.name,
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            for path in (wheel, source)
        ],
    }
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    if output:
        output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)


def smoke(directory):
    wheel, _ = distributions(directory)
    with tempfile.TemporaryDirectory(prefix="rapidkit-wheel-smoke-") as temporary:
        base = Path(temporary)
        environment = base / "venv"
        venv.EnvBuilder().create(environment)
        python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--python",
                str(python),
                str(wheel.resolve()) + "[users]",
                "httpx",
            ],
            check=True,
        )
        code = """
import asyncio
from importlib.resources import files
from pathlib import Path
import rapidkit
from httpx import ASGITransport, AsyncClient
from rapidkit import Settings, create_app
from rapidkit.cli import scaffold

assert Path(rapidkit.__file__).resolve().is_relative_to((Path.cwd() / "venv").resolve())
assert files("rapidkit").joinpath("docs/INTEGRATION.zh-CN.md").read_bytes()
assert files("rapidkit").joinpath("admin/static/app.js").read_bytes()
scaffold(Path("generated"))
assert "tool.uv.sources" not in Path("generated/pyproject.toml").read_text()
assert "PyPI" in Path("generated/README.md").read_text()

async def main():
    app = create_app(Settings(_env_file=None, database_url="sqlite+aiosqlite:///:memory:",
        auth_enabled=True, auth_secret_key="wheel-smoke-only-" * 4,
        users_enabled=True, permissions_enabled=True, admin_enabled=True))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            assert (await client.get("/health/ready")).status_code == 200
            assert (await client.get("/admin")).status_code == 200
            assert (await client.get("/admin/assets/app.js")).status_code == 200
            assert (await client.get("/admin/api/modules")).status_code == 401
asyncio.run(main())
print("PASS: installed wheel imports, CLI scaffold, resources, health and optional admin")
"""
        subprocess.run([str(python), "-I", "-c", code], cwd=base, check=True)
        executable = environment / (
            "Scripts/rapidkit.exe" if sys.platform == "win32" else "bin/rapidkit"
        )
        subprocess.run([str(executable), "--version"], cwd=base, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "artifacts", "smoke"])
    parser.add_argument("--tag")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.command == "check":
        check(args.tag)
    elif args.command == "artifacts":
        artifacts(args.dist, args.output)
    else:
        smoke(args.dist)


if __name__ == "__main__":
    main()
