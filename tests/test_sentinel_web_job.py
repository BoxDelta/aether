"""Sentinel's web job and Dependabot's npm entry (#243, #282).

Checks the shape of the files, since the job itself only runs on GitHub: every check
the owner asked for is there, none of them can be made to pass on error, and the npm
updates wait 14 days.
"""

from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parent.parent


def load(name: str) -> dict[str, Any]:
    loaded = yaml.safe_load((REPO / name).read_text())
    assert isinstance(loaded, dict)
    return loaded


def web_steps() -> list[dict[str, Any]]:
    return list(load(".github/workflows/sentinel.yml")["jobs"]["web"]["steps"])


def commands() -> list[str]:
    return [str(step["run"]) for step in web_steps() if "run" in step]


def test_the_web_job_runs_every_check() -> None:
    joined = "\n".join(commands())
    for needed in (
        "npm ci --ignore-scripts",
        "npm run lint",
        "npm run typecheck",
        "npm test",
        "npm run build",
        "npm audit --audit-level=high",
        "python3 scripts/web_licences.py web/package-lock.json",
    ):
        assert needed in joined, needed


def test_no_web_step_can_pass_on_error() -> None:
    job = load(".github/workflows/sentinel.yml")["jobs"]["web"]
    assert "continue-on-error" not in job
    for step in job["steps"]:
        assert "continue-on-error" not in step, step.get("name")
        assert "|| true" not in str(step.get("run", "")), step.get("name")


def test_nothing_skips_the_web_checks() -> None:
    """No presence gate: a pull request that deletes web/ must fail the job, not pass it."""
    job = load(".github/workflows/sentinel.yml")["jobs"]["web"]
    assert "if" not in job
    for step in job["steps"]:
        assert "if" not in step, step.get("name")
        assert "id" not in step, step.get("name")


def test_install_comes_first_and_uses_the_lockfile() -> None:
    names = [str(step["run"]) for step in web_steps() if str(step.get("run", "")).startswith("npm")]
    assert names[0] == "npm ci --ignore-scripts"
    assert not any("npm install" in c for c in commands())


def test_the_web_job_keeps_the_workflow_permissions_and_has_a_timeout() -> None:
    workflow = load(".github/workflows/sentinel.yml")
    assert workflow["permissions"] == {"contents": "read", "pull-requests": "read"}
    assert workflow["jobs"]["web"]["timeout-minutes"] <= 10
    assert "permissions" not in workflow["jobs"]["web"]


def test_dependabot_covers_the_web_app_with_a_14_day_cooldown() -> None:
    entries = [
        e for e in load(".github/dependabot.yml")["updates"] if e["package-ecosystem"] == "npm"
    ]
    assert len(entries) == 1
    entry = entries[0]
    assert entry["directory"] == "/web"
    assert entry["cooldown"]["default-days"] >= 14
    assert entry["groups"]["web-minor-and-patch"]["update-types"] == ["minor", "patch"]
    ignored = {i["dependency-name"]: i["update-types"] for i in entry["ignore"]}
    assert ignored["typescript"] == ["version-update:semver-major"]


def test_install_scripts_are_off_in_the_workflow_and_in_the_project() -> None:
    """The control must not live only in a file a pull request can edit quietly."""
    assert "ignore-scripts=true" in (REPO / "web/.npmrc").read_text().splitlines()
    assert any(c == "npm ci --ignore-scripts" for c in commands())


def test_the_web_scripts_are_the_real_checks() -> None:
    """`"lint": "true"` would make ESLint pass while checking nothing."""
    import json

    scripts = json.loads((REPO / "web/package.json").read_text())["scripts"]
    assert scripts["lint"] == "eslint ."
    assert scripts["typecheck"] == "tsc --noEmit"
    assert scripts["test"] == "vitest run"
    assert scripts["build"] == "tsc --noEmit && vite build"
    assert not any(name.startswith(("pre", "post")) for name in scripts)
