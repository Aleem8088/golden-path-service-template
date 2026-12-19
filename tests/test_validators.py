"""Bad answers must be rejected before anything is written."""

from pathlib import Path
from typing import Any

import pytest

from .conftest import load_preset, render

BASE = load_preset("minimal")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("service_name", "Payments"),  # uppercase
        ("service_name", "ab"),  # too short
        ("service_name", "1st-service"),  # leading digit
        ("service_name", "trailing-"),
        ("service_name", "double--hyphen"),
        ("service_name", "a" * 41),
        ("service_name", "under_score"),
        ("owner_team", "Platform Team"),
        ("github_org", "-bad-org"),
        ("port", 80),
        ("port", 70000),
    ],
)
def test_invalid_answers_are_rejected(template_repo: Path, tmp_path: Path, field: str, value: Any) -> None:
    dest = tmp_path / "svc"
    with pytest.raises(ValueError):  # noqa: PT011 - copier reports validator failures as ValueError
        render(template_repo, dest, {**BASE, field: value})
    assert not (dest / "Dockerfile").exists()


@pytest.mark.parametrize("name", ["abc", "payments-api", "svc-2", "a" * 40])
def test_valid_service_names_are_accepted(template_repo: Path, tmp_path: Path, name: str) -> None:
    dest = render(template_repo, tmp_path / "svc", {**BASE, "service_name": name})
    assert (dest / "src" / name.replace("-", "_") / "app.py").is_file()
