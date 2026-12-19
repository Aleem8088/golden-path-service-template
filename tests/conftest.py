"""Fixtures for testing the Copier template itself.

The template is copied into a throwaway git repo and tagged, so tests render
exactly what a user would get from a release tag, and `copier update` tests
can create a second tag without touching this checkout.
"""

import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from copier import run_copy

ROOT = Path(__file__).resolve().parents[1]
PRESETS = ROOT / "presets"
IGNORE = shutil.ignore_patterns(
    ".git", ".venv", ".tools", "out", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"
)
GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "template-tests",
    "GIT_AUTHOR_EMAIL": "template-tests@example.invalid",
    "GIT_COMMITTER_NAME": "template-tests",
    "GIT_COMMITTER_EMAIL": "template-tests@example.invalid",
}


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", *args],  # noqa: S607
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def load_preset(name: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((PRESETS / f"{name}.yml").read_text(encoding="utf-8"))
    return data


PRESET_NAMES = sorted(p.stem for p in PRESETS.glob("*.yml"))


@pytest.fixture(scope="session", autouse=True)
def _git_identity() -> Iterator[None]:
    saved = {key: os.environ.get(key) for key in GIT_IDENTITY}
    os.environ.update(GIT_IDENTITY)
    yield
    for key, value in saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def make_template_repo(dest: Path) -> Path:
    shutil.copytree(ROOT, dest, ignore=IGNORE)
    git(dest, "init", "-q")
    git(dest, "add", "-A")
    git(dest, "commit", "-q", "-m", "template v0.1.0")
    git(dest, "tag", "v0.1.0")
    return dest


@pytest.fixture(scope="session")
def template_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Read-only tagged template shared by render tests."""
    return make_template_repo(tmp_path_factory.mktemp("tpl") / "template")


@pytest.fixture
def private_template_repo(tmp_path: Path) -> Path:
    """Template repo a test may commit to (update tests)."""
    return make_template_repo(tmp_path / "template")


def render(src: Path, dest: Path, answers: dict[str, Any], vcs_ref: str | None = None) -> Path:
    run_copy(str(src), dest, data=answers, defaults=True, quiet=True, vcs_ref=vcs_ref)
    return dest


@pytest.fixture(scope="session")
def rendered(template_repo: Path, tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Every preset rendered once per test session."""
    out = tmp_path_factory.mktemp("rendered")
    return {name: render(template_repo, out / name, load_preset(name)) for name in PRESET_NAMES}
