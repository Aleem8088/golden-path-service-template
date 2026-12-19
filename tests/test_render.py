"""Structural checks on rendered services, one run per preset.

The heavier checks (the service's own pytest/ruff/mypy, helm lint,
kubeconform, docker build, actionlint) run per preset in CI; see
.github/workflows/ci.yml.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from .conftest import PRESET_NAMES, load_preset

ALWAYS = [
    ".copier-answers.yml",
    ".dockerignore",
    ".gitignore",
    ".github/CODEOWNERS",
    ".github/dependabot.yml",
    ".github/workflows/ci.yml",
    "Dockerfile",
    "Makefile",
    "README.md",
    "catalog-info.yaml",
    "chart/Chart.yaml",
    "chart/values.yaml",
    "chart/values.schema.json",
    "chart/templates/deployment.yaml",
    "chart/templates/hpa.yaml",
    "chart/templates/pdb.yaml",
    "chart/templates/networkpolicy.yaml",
    "chart/templates/servicemonitor.yaml",
    "docs/runbook.md",
    "pyproject.toml",
    "requirements.txt",
    "requirements-dev.txt",
    "slo.yaml",
    "tests/test_http.py",
    "tests/test_shutdown.py",
]
SHA_PINNED = re.compile(r"^[\w.-]+/[\w.-]+(/[\w./-]+)?@[0-9a-f]{40}$")
LEFTOVER_DELIMITERS = re.compile(r"\[\[ |\[% |\[#")


def text_files(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts]


@pytest.fixture(params=PRESET_NAMES)
def case(request: pytest.FixtureRequest, rendered: dict[str, Path]) -> tuple[Path, dict[str, Any]]:
    return rendered[request.param], load_preset(request.param)


def test_expected_files(case: tuple[Path, dict[str, Any]]) -> None:
    root, answers = case
    pkg = root / "src" / answers["service_name"].replace("-", "_")
    for rel in ALWAYS:
        assert (root / rel).is_file(), rel
    for module in ("__init__", "__main__", "app", "api", "config", "health", "logs", "metrics", "middleware"):
        assert (pkg / f"{module}.py").is_file(), module
    assert (pkg / "tracing.py").exists() == answers["enable_tracing"]
    assert (root / "tests/test_tracing.py").exists() == answers["enable_tracing"]
    assert (pkg / "db.py").exists() == answers["use_postgres"]
    assert (root / "tests/test_db.py").exists() == answers["use_postgres"]


def test_no_unrendered_template_syntax(case: tuple[Path, dict[str, Any]]) -> None:
    root, _ = case
    for path in text_files(root):
        assert "[[" not in path.name, path
        assert "[%" not in path.name, path
        assert not LEFTOVER_DELIMITERS.search(path.read_text(encoding="utf-8")), path


def test_python_compiles(case: tuple[Path, dict[str, Any]]) -> None:
    root, _ = case
    for path in root.rglob("*.py"):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_yaml_and_json_parse(case: tuple[Path, dict[str, Any]]) -> None:
    root, _ = case
    yaml_files = (
        ".github/workflows/ci.yml",
        ".github/dependabot.yml",
        "slo.yaml",
        "chart/Chart.yaml",
        "chart/values.yaml",
        ".copier-answers.yml",
    )
    for rel in yaml_files:
        assert yaml.safe_load((root / rel).read_text(encoding="utf-8")) is not None, rel
    docs = list(yaml.safe_load_all((root / "catalog-info.yaml").read_text(encoding="utf-8")))
    assert docs[0]["kind"] == "Component"
    json.loads((root / "chart/values.schema.json").read_text(encoding="utf-8"))


def test_answers_flow_into_artifacts(case: tuple[Path, dict[str, Any]]) -> None:
    root, answers = case
    name, port, team = answers["service_name"], answers["port"], answers["owner_team"]
    values = yaml.safe_load((root / "chart/values.yaml").read_text(encoding="utf-8"))
    assert values["containerPort"] == port
    assert values["team"] == team
    assert values["image"]["repository"] == f"ghcr.io/{answers['github_org'].lower()}/{name}"
    assert ("database" in values) == answers["use_postgres"]
    assert ("tracing" in values) == answers["enable_tracing"]

    chart = yaml.safe_load((root / "chart/Chart.yaml").read_text(encoding="utf-8"))
    assert chart["name"] == name

    dockerfile = (root / "Dockerfile").read_text(encoding="utf-8")
    assert f"EXPOSE {port}" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert re.search(r"^FROM \S+@sha256:[0-9a-f]{64} AS runtime$", dockerfile, re.M)

    catalog = next(yaml.safe_load_all((root / "catalog-info.yaml").read_text(encoding="utf-8")))
    assert catalog["spec"]["owner"] == f"group:{team}"
    assert catalog["metadata"]["annotations"]["backstage.io/kubernetes-id"] == name

    codeowners = (root / ".github/CODEOWNERS").read_text(encoding="utf-8")
    assert f"@{answers['github_org']}/{team}" in codeowners

    slo = yaml.safe_load((root / "slo.yaml").read_text(encoding="utf-8"))
    assert slo["service"] == name
    assert all(f'job="{name}"' in s["sli"]["events"]["total_query"] for s in slo["slos"])

    requirements = (root / "requirements.txt").read_text(encoding="utf-8")
    assert ("psycopg" in requirements) == answers["use_postgres"]
    assert ("opentelemetry-sdk" in requirements) == answers["enable_tracing"]
    for line in requirements.splitlines():
        if line and not line.startswith("#"):
            assert "==" in line, f"unpinned requirement: {line}"


def test_generated_workflow_is_hardened(case: tuple[Path, dict[str, Any]]) -> None:
    root, answers = case
    workflow = yaml.safe_load((root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    assert workflow["permissions"] == {}
    assert "concurrency" in workflow
    for job_id, job in workflow["jobs"].items():
        assert "timeout-minutes" in job, job_id
        assert "permissions" in job, job_id
        assert job["permissions"].get("contents") == "read", job_id
        for step in job["steps"]:
            if "uses" in step:
                assert SHA_PINNED.match(step["uses"]), f"{job_id}: {step['uses']} is not SHA-pinned"
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False, job_id
            # No ${{ }} expressions inside shell; values go through env.
            assert "${{" not in step.get("run", ""), f"{job_id}: expression in run"

    publish = workflow["jobs"]["publish"]
    assert publish["if"] == "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert publish["permissions"].get("packages") == "write"
    assert ("id-token" in publish["permissions"]) == answers["enable_signing"]
    assert any("cosign sign" in s.get("run", "") for s in publish["steps"]) == answers["enable_signing"]
    for job_id in ("test", "chart", "image"):
        assert set(workflow["jobs"][job_id]["permissions"]) == {"contents"}, job_id

    test_job = workflow["jobs"]["test"]
    assert ("services" in test_job) == answers["use_postgres"]


def test_answers_file_records_source(case: tuple[Path, dict[str, Any]]) -> None:
    root, answers = case
    recorded = yaml.safe_load((root / ".copier-answers.yml").read_text(encoding="utf-8"))
    assert recorded["_commit"] == "v0.1.0"
    for key, value in answers.items():
        assert recorded[key] == value
    assert "package_name" not in recorded  # derived values are not stored
