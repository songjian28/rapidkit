"""Guard against leaking private files or publishing a mismatched release."""

import pytest

from scripts.release import check, distributions, safe_names


@pytest.mark.parametrize(
    "name",
    [
        "rapidkit/.env",
        "rapidkit.db",
        "../secret",
        "/absolute/path",
        "node_modules/package/index.js",
        ".uv-cache/wheel.whl",
        "script/private/admin_preview.py",
        "rapidkit/__pycache__/auth.pyc",
        "config/.pypirc",
        "config/credentials",
    ],
)
def test_release_rejects_private_or_unsafe_archive_entries(name):
    with pytest.raises(AssertionError):
        safe_names([name])


@pytest.mark.parametrize("name", ["app/main.py", "tests/test_auth.py", "migrations/env.py"])
def test_wheel_excludes_application_only_directories(name):
    with pytest.raises(AssertionError):
        safe_names([name], wheel=True)


def test_sdist_may_include_public_configuration_and_tests():
    safe_names(["rapidkit_orm-0.1.1/.env.example", "rapidkit_orm-0.1.1/tests/test_auth.py"])


def test_release_rejects_mixed_artifacts(tmp_path):
    for name in (
        "rapidkit_orm-0.1.1.whl",
        "rapidkit_orm-0.1.2.whl",
        "rapidkit_orm-0.1.1.tar.gz",
    ):
        (tmp_path / name).touch()
    with pytest.raises(AssertionError, match="exactly one"):
        distributions(tmp_path)


def test_release_requires_matching_tag():
    with pytest.raises(AssertionError, match="Git tag"):
        check("v999.0.0")
