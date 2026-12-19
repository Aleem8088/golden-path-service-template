"""`copier update` must bring template changes into an existing service
without clobbering the service team's own edits."""

from pathlib import Path

import yaml
from copier import run_update

from .conftest import git, load_preset, render

RUNBOOK_ADDITION = "\n## Added in template v0.2.0\n\nNew runbook section.\n"
SERVICE_EDIT = '\n\n@router.get("/ping")\nasync def ping() -> dict[str, str]:\n    return {"pong": "yes"}\n'


def _scaffold(template: Path, dest: Path, preset: str) -> Path:
    render(template, dest, load_preset(preset), vcs_ref="v0.1.0")
    git(dest, "init", "-q")
    git(dest, "add", "-A")
    git(dest, "commit", "-q", "-m", "scaffold")
    return dest


def _release_v020(template: Path) -> None:
    runbook = template / "template/docs/runbook.md.jinja"
    runbook.write_text(runbook.read_text(encoding="utf-8") + RUNBOOK_ADDITION, encoding="utf-8")
    git(template, "commit", "-q", "-am", "template v0.2.0")
    git(template, "tag", "v0.2.0")


def test_update_merges_template_change_and_keeps_local_edits(private_template_repo: Path, tmp_path: Path) -> None:
    service = _scaffold(private_template_repo, tmp_path / "svc", "minimal")
    api = service / "src/hello_api/api.py"
    api.write_text(api.read_text(encoding="utf-8") + SERVICE_EDIT, encoding="utf-8")
    git(service, "commit", "-q", "-am", "add ping endpoint")

    _release_v020(private_template_repo)
    run_update(service, defaults=True, overwrite=True, quiet=True)

    assert "Added in template v0.2.0" in (service / "docs/runbook.md").read_text(encoding="utf-8")
    assert '@router.get("/ping")' in api.read_text(encoding="utf-8")
    answers = yaml.safe_load((service / ".copier-answers.yml").read_text(encoding="utf-8"))
    assert answers["_commit"] == "v0.2.0"
    assert not list(service.rglob("*.rej"))


def test_update_can_change_answers(private_template_repo: Path, tmp_path: Path) -> None:
    service = _scaffold(private_template_repo, tmp_path / "svc", "minimal")
    assert not (service / "src/hello_api/db.py").exists()

    run_update(service, data={"use_postgres": True}, defaults=True, overwrite=True, quiet=True)

    assert (service / "src/hello_api/db.py").is_file()
    assert "psycopg" in (service / "requirements.txt").read_text(encoding="utf-8")
    values = yaml.safe_load((service / "chart/values.yaml").read_text(encoding="utf-8"))
    assert values["database"]["existingSecret"] == "hello-api-database"
