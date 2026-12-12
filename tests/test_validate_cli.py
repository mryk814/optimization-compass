"""Contract tests for the task-oriented validation CLI (ADR 0012, phase 2)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from optimization_compass import cli as cli_module
from optimization_compass import validation_tasks
from optimization_compass.cli import app
from optimization_compass.validation_tasks import (
    CHECKS,
    CONTRACT_VERSION,
    TASKS,
    CheckResult,
    UnknownTaskError,
    ValidationCheck,
    find_repository_root,
    run_task,
    task_plan,
    validation_task_for_paths,
)

runner = CliRunner()
ROOT = Path(__file__).parents[1]


VALIDATE_RUN = 'uv run --frozen optimization-compass validate "$env:VALIDATION_TASK"'
DRIFT_RUN_LINES = [
    "$PSNativeCommandUseErrorActionPreference = $true",
    'uv run --frozen optimization-compass export-site-data --output "$env:RUNNER_TEMP/site-data"',
    'git diff --no-index --name-status -- site/public/data "$env:RUNNER_TEMP/site-data"',
    "uv run --frozen python scripts/sync_readme_facts.py --check",
    "uv run --frozen python scripts/repository_size.py --check",
    "git diff --exit-code -- data site/public/data src/optimization_compass/resources "
    "site/package-lock.json uv.lock",
]
STAMP_RUN_LINES = [
    "$PSNativeCommandUseErrorActionPreference = $true",
    "uv run --frozen python scripts/pages_artifact.py stamp `",
    '  --root site/dist --commit-sha "$env:COMMIT_SHA" --base-path /optimization-compass/',
    "uv run --frozen python scripts/pages_artifact.py verify-local `",
    '  --root site/dist --expected-commit-sha "$env:COMMIT_SHA"',
]


def _workflow_text(name: str) -> str:
    return (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")


def _pr_workflow() -> dict:
    return yaml.load(_workflow_text("ci.yml"), Loader=yaml.BaseLoader)


def test_pr_workflow_runs_the_required_check_for_every_main_push() -> None:
    workflow = _pr_workflow()
    assert workflow["on"] == {"push": {"branches": ["main"]}, "workflow_dispatch": ""}
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {"validate_pages_artifact"}
    job = workflow["jobs"]["validate_pages_artifact"]
    assert job["name"] == "Validate and build Pages artifact"
    assert "if" not in job and "strategy" not in job and "environment" not in job
    assert "permissions" not in job and "continue-on-error" not in job
    steps = job["steps"]
    assert all("continue-on-error" not in step for step in steps)
    conditional_steps = [step for step in steps if "if" in step]
    assert len(conditional_steps) == 1
    assert conditional_steps[0]["if"] == "steps.validation.outputs.needs_build == 'true'"
    assert conditional_steps[0]["run"] == "npm --prefix site run build"
    workflows = sorted((ROOT / ".github/workflows").glob("*.y*ml"))
    assert set(workflows) == {
        ROOT / ".github/workflows/ci.yml",
        ROOT / ".github/workflows/pages-deploy.yml",
    }


@pytest.mark.parametrize("name", ["ci.yml", "pages-deploy.yml"])
def test_workflows_run_only_trusted_code_on_the_self_hosted_runner(name: str) -> None:
    # The runner is the owner's PC and the repository is public: no fork code may reach it.
    workflow = yaml.load(_workflow_text(name), Loader=yaml.BaseLoader)
    assert set(workflow["on"]) <= {"push", "workflow_dispatch"}
    assert set(workflow["on"].get("push", {})) <= {"branches"}
    assert workflow["on"].get("push", {}).get("branches", ["main"]) == ["main"]
    assert "concurrency" in workflow
    for job in workflow["jobs"].values():
        assert job["runs-on"] == "self-hosted"
        assert "timeout-minutes" in job
        # The PC's PATH resolves bash to WSL, so every run step is PowerShell.
        assert job["defaults"]["run"]["shell"] == "pwsh"
        for step in job["steps"]:
            assert "shell" not in step


def _pages_deploy_workflow() -> dict:
    return yaml.load(_workflow_text("pages-deploy.yml"), Loader=yaml.BaseLoader)


def test_pages_deploy_workflow_is_dispatch_only_and_gates_publication() -> None:
    workflow = _pages_deploy_workflow()
    assert workflow["on"] == {"workflow_dispatch": ""}
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {
        "validate_pages_artifact",
        "browser_e2e",
        "deploy",
    }
    browser = workflow["jobs"]["browser_e2e"]
    deploy = workflow["jobs"]["deploy"]
    assert browser["needs"] == "validate_pages_artifact"
    assert browser["if"] == "github.ref == 'refs/heads/main'"
    assert deploy["needs"] == ["validate_pages_artifact", "browser_e2e"]
    assert deploy["if"] == "github.ref == 'refs/heads/main'"
    assert deploy["permissions"] == {"contents": "read", "pages": "write", "id-token": "write"}
    assert deploy["concurrency"] == {"group": "github-pages", "cancel-in-progress": "false"}
    assert deploy["environment"]["name"] == "github-pages"
    assert "secrets." not in _workflow_text("pages-deploy.yml")


def test_pages_deploy_workflow_validates_tier_b_before_publishing_the_artifact() -> None:
    steps = _pages_deploy_workflow()["jobs"]["validate_pages_artifact"]["steps"]
    validation = next(step for step in steps if step.get("name", "").startswith("Run the"))
    assert validation["env"] == {"VALIDATION_TASK": "tier-b"}
    assert validation["run"] == VALIDATE_RUN
    drift = next(step for step in steps if step.get("name", "").startswith("Verify generated"))
    assert drift["run"].splitlines() == DRIFT_RUN_LINES
    stamped = next(step for step in steps if step.get("name", "").startswith("Stamp"))
    assert stamped["env"] == {"COMMIT_SHA": "${{ github.sha }}"}
    assert stamped["run"].splitlines()[:5] == STAMP_RUN_LINES
    archived = next(step for step in steps if step.get("name", "").startswith("Archive"))
    assert archived["if"] == "github.ref == 'refs/heads/main'"
    # Same archive as actions/upload-pages-artifact: the dist root, without .git/.github/dotfiles.
    assert archived["run"].splitlines()[1] == (
        '& "$env:SystemRoot\\System32\\tar.exe" -cvf "$env:RUNNER_TEMP\\artifact.tar" '
        "-C site/dist --exclude=.git --exclude=.github --exclude='.[^/]*' ."
    )
    upload = next(
        step
        for step in steps
        if "uses" in step and step["uses"].startswith("actions/upload-artifact")
    )
    assert upload["if"] == "github.ref == 'refs/heads/main'"
    assert upload["with"]["name"] == "github-pages"
    assert upload["with"]["path"] == "${{ runner.temp }}/artifact.tar"
    assert upload["with"]["if-no-files-found"] == "error"
    assert (
        steps.index(validation)
        < steps.index(drift)
        < steps.index(stamped)
        < steps.index(archived)
        < steps.index(upload)
    )


def test_pages_deploy_workflow_browsers_and_smokes_the_validated_artifact() -> None:
    workflow = _pages_deploy_workflow()
    browser_steps = workflow["jobs"]["browser_e2e"]["steps"]
    downloaded = next(
        step
        for step in browser_steps
        if "uses" in step and step["uses"].startswith("actions/download-artifact")
    )
    assert downloaded["with"] == {"name": "github-pages", "path": ".pages-artifact"}
    extracted = next(step for step in browser_steps if step.get("name", "").startswith("Extract"))
    assert extracted["run"].splitlines() == [
        "$PSNativeCommandUseErrorActionPreference = $true",
        "Remove-Item -Recurse -Force site/dist -ErrorAction SilentlyContinue",
        "New-Item -ItemType Directory -Force site/dist | Out-Null",
        '& "$env:SystemRoot\\System32\\tar.exe" -xf .pages-artifact/artifact.tar -C site/dist',
        "if (-not (Test-Path site/dist/deployment.json)) "
        "{ throw 'site/dist/deployment.json is missing' }",
    ]
    journeys = next(
        step for step in browser_steps if step.get("name", "").startswith("Run critical")
    )
    assert journeys["run"].splitlines() == [
        "$PSNativeCommandUseErrorActionPreference = $true",
        "npm run test:e2e:critical",
        "npm run test:e2e:artifact -- e2e/accessibility.spec.ts --project=chromium-desktop",
    ]
    deploy_steps = workflow["jobs"]["deploy"]["steps"]
    deploy_actions = [step["uses"].split("@", 1)[0] for step in deploy_steps if "uses" in step]
    assert deploy_actions == [
        "actions/deploy-pages",
        "actions/checkout",
    ]
    smoke = next(step for step in deploy_steps if step.get("name", "").startswith("Smoke"))
    assert smoke["env"] == {
        "PAGE_URL": "${{ steps.deployment.outputs.page_url }}",
        "COMMIT_SHA": "${{ needs.validate_pages_artifact.outputs.commit_sha }}",
        "DATASET_VERSION": "${{ needs.validate_pages_artifact.outputs.dataset_version }}",
    }
    assert smoke["run"].splitlines() == [
        "uv run --no-project --python 3.12 python scripts/pages_artifact.py smoke-remote `",
        '  --base-url "$env:PAGE_URL" `',
        '  --expected-commit-sha "$env:COMMIT_SHA" `',
        '  --expected-dataset-version "$env:DATASET_VERSION" `',
        "  --attempts 10 `",
        "  --delay-seconds 6 `",
        "  --timeout-seconds 20",
    ]


def test_pr_workflow_uses_locked_dependencies_and_read_only_checkout() -> None:
    steps = _pr_workflow()["jobs"]["validate_pages_artifact"]["steps"]
    actions = [step for step in steps if "uses" in step]
    # The self-hosted runner uses the PC's uv and Node instead of setup-* actions.
    assert [step["uses"].split("@", 1)[0] for step in actions] == ["actions/checkout"]
    assert actions[0]["with"] == {"fetch-depth": "0", "persist-credentials": "false"}
    assert _pr_workflow()["jobs"]["validate_pages_artifact"]["env"] == {"UV_PYTHON": "3.12"}
    install = next(step["run"] for step in steps if step.get("name", "").startswith("Install"))
    assert install.splitlines() == [
        "$PSNativeCommandUseErrorActionPreference = $true",
        "uv lock --check",
        "uv sync --frozen --all-extras --all-groups",
        "npm --prefix site ci",
        "uv run --frozen python scripts/verify_workflow_pins.py",
    ]
    result = subprocess.run(
        [sys.executable, "scripts/verify_workflow_pins.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "secrets." not in _workflow_text("ci.yml")


def test_pr_workflow_selects_and_runs_the_authoritative_registry_task() -> None:
    steps = _pr_workflow()["jobs"]["validate_pages_artifact"]["steps"]
    selection = next(step for step in steps if step.get("id") == "validation")
    assert selection["env"] == {"BASE_REF": "${{ github.event.before || 'HEAD~1' }}"}
    assert (
        "uv run --frozen optimization-compass select-validation-task "
        '--base-ref "$env:BASE_REF" --format task'
    ) in selection["run"]
    validation = next(step for step in steps if step.get("name", "").startswith("Run the"))
    assert validation["env"] == {"VALIDATION_TASK": "${{ steps.validation.outputs.task }}"}
    assert validation["run"] == VALIDATE_RUN
    assert steps.index(selection) < steps.index(validation)


@pytest.mark.parametrize("task", sorted(TASKS))
def test_pr_workflow_build_fallback_follows_the_registry(task: str) -> None:
    steps = _pr_workflow()["jobs"]["validate_pages_artifact"]["steps"]
    selection = next(step for step in steps if step.get("id") == "validation")
    source = selection["run"].split("@'\n", 1)[1].rsplit("\n'@", 1)[0]
    result = subprocess.run(
        [sys.executable, "-c", source],
        cwd=ROOT,
        env={**os.environ, "TASK": task},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    expected = "site.build" not in TASKS[task].check_codes
    assert result.stdout.strip() == f"needs_build={str(expected).lower()}"


def test_pr_workflow_verifies_drift_and_the_actual_built_artifact() -> None:
    steps = _pr_workflow()["jobs"]["validate_pages_artifact"]["steps"]
    build = next(step for step in steps if "if" in step)
    drift = next(step for step in steps if step.get("name", "").startswith("Verify generated"))
    assert drift["run"].splitlines() == DRIFT_RUN_LINES
    artifact = steps[-1]
    assert artifact["env"] == {"COMMIT_SHA": "${{ github.sha }}"}
    assert artifact["run"].splitlines() == STAMP_RUN_LINES
    assert steps.index(build) < steps.index(drift) < steps.index(artifact)


def test_check_codes_are_unique_and_resolvable() -> None:
    codes = [check.code for check in CHECKS]
    assert len(codes) == len(set(codes))
    for task in TASKS.values():
        assert len(task.check_codes) == len(set(task.check_codes))
        for code in task.check_codes:
            assert code in codes, f"task {task.name} references unknown check {code}"


def test_every_task_names_a_known_gate() -> None:
    for task in TASKS.values():
        assert task.gate in TASKS, f"task {task.name} declares unknown gate {task.gate}"


def test_tier_compositions_keep_the_required_checks() -> None:
    assert TASKS["tier-a"].check_codes == ("content.pages", "content.licensing")
    assert TASKS["tier-b"].check_codes == (
        "python.lint",
        "python.format",
        "python.types",
        "python.tests",
        "data.integrity",
        "data.manifest",
        "content.pages",
        "content.licensing",
        "data.stage",
        "site.parity",
        "site.unit",
        "site.build",
    )
    assert TASKS["tier-c"].check_codes == (
        *TASKS["tier-b"].check_codes,
        "site.e2e-artifact",
    )
    assert TASKS["all"].check_codes == TASKS["tier-c"].check_codes


def test_tiers_are_strictly_nested() -> None:
    tier_a = set(TASKS["tier-a"].check_codes)
    tier_b = set(TASKS["tier-b"].check_codes)
    tier_c = set(TASKS["tier-c"].check_codes)
    assert tier_a < tier_b < tier_c


@pytest.mark.parametrize("task", ["tier-c", "all"])
@pytest.mark.parametrize("build_succeeds", [True, False])
def test_browser_gate_requires_this_runs_successful_build(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, task: str, build_succeeds: bool
) -> None:
    artifact = tmp_path / "site/dist/index.html"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("stale artifact", encoding="utf-8")
    commands: list[list[str]] = []
    original_execute = validation_tasks.execute_check

    def fake_subprocess(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs["cwd"] == tmp_path
        commands.append(argv[1:])
        if argv[-1] == "build":
            if not build_succeeds:
                return subprocess.CompletedProcess(argv, 1, "", "build failed")
            artifact.write_text("fresh artifact", encoding="utf-8")
        else:
            assert argv[-1] == "test:e2e:artifact"
            assert artifact.read_text(encoding="utf-8") == "fresh artifact"
        return subprocess.CompletedProcess(argv, 0, "", "")

    def execute(check: ValidationCheck, root: Path, capture: bool) -> CheckResult:
        if check.code.startswith("site.") and check.code not in {"site.unit", "site.parity"}:
            return original_execute(check, root, capture)
        return CheckResult(
            code=check.code,
            status="pass",
            command=check.display_command,
            duration_seconds=0.0,
            message="",
            next_action="",
        )

    monkeypatch.setattr(validation_tasks.shutil, "which", lambda _name: "/tools/npm")
    monkeypatch.setattr(validation_tasks.subprocess, "run", fake_subprocess)
    monkeypatch.setattr(validation_tasks, "execute_check", execute)
    result = run_task(task, tmp_path, capture=True)
    expected_commands = [["--prefix", "site", "run", "build"]]
    if build_succeeds:
        expected_commands.append(["--prefix", "site", "run", "test:e2e:artifact"])
    assert commands == expected_commands
    assert result.status == ("pass" if build_succeeds else "fail")
    assert result.checks[-1].status == ("pass" if build_succeeds else "skip")


def test_independent_browser_check_still_builds_and_build_still_typechecks() -> None:
    checks = {check.code: check for check in CHECKS}
    assert checks["site.e2e"].command == ("{npm}", "--prefix", "site", "run", "test:e2e")
    scripts = json.loads(
        (Path(__file__).parents[1] / "site/package.json").read_text(encoding="utf-8")
    )["scripts"]
    assert "--exclude=e2e/**" in scripts["test"]
    assert scripts["build"] == "npm run typecheck && vite build"
    assert scripts["test:e2e"] == "npm run build && npm run test:e2e:artifact"
    assert scripts["test:e2e:artifact"] == "playwright test"


@pytest.mark.parametrize("task", ["tier-c", "all"])
def test_cli_plan_exposes_the_commands_used_for_artifact_reuse(task: str) -> None:
    result = runner.invoke(app, ["validate", task, "--list", "--format", "json"])
    assert result.exit_code == 0
    checks = json.loads(result.stdout)["checks"]
    assert [check["code"] for check in checks][-2:] == ["site.build", "site.e2e-artifact"]
    assert checks[-2]["command"] == ["{npm}", "--prefix", "site", "run", "build"]
    assert checks[-1]["command"] == ["{npm}", "--prefix", "site", "run", "test:e2e:artifact"]


def test_main_fast_keeps_the_publishable_site_gate_without_full_python_regression() -> None:
    task = TASKS["main-fast"]
    assert task.check_codes == TASKS["pr-fast"].check_codes
    assert "site.build" in task.check_codes
    assert "python.tests" not in task.check_codes


def test_problem_task_gate_is_tier_c() -> None:
    assert TASKS["problem"].gate == "tier-c"


@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["README.md", "docs/pages-deployment.md"], "docs"),
        (["content/methods/example.md"], "tier-a"),
        (
            [
                "content/methods/example.md",
                "site/public/data/content.json",
                "site/public/media/example-figure.png",
            ],
            "content-ready",
        ),
        (["site/public/data/content.json"], "tier-b"),
        (["site/src/App.tsx", ".github/workflows/ci.yml"], "pr-fast"),
        (["tests/test_validate_cli.py", "tests/test_pages_checkpoint.py"], "pr-fast"),
        (
            [
                "scripts/pages_checkpoint.py",
                "src/optimization_compass/validation_tasks.py",
                "tests/test_pages_checkpoint.py",
            ],
            "pr-fast",
        ),
        (["tests/test_engine.py"], "tier-b"),
        (["src/optimization_compass/engine.py"], "tier-b"),
        (["data/seeds/site_gallery.json"], "tier-b"),
        (["unclassified.file"], "tier-b"),
    ],
)
def test_changed_paths_select_the_smallest_safe_pr_gate(paths: list[str], expected: str) -> None:
    plan = validation_task_for_paths(paths)
    assert plan.task == expected
    assert plan.gate == expected


def test_mixed_changes_escalate_to_the_highest_required_gate() -> None:
    plan = validation_task_for_paths(
        ["content/methods/example.md", "site/src/App.tsx", "src/optimization_compass/engine.py"]
    )
    assert plan.task == "tier-b"
    assert set(plan.reason_codes) == {
        "backend_or_data_authority",
        "content_authority",
        "site_or_repository_contract",
    }


@pytest.mark.parametrize(
    ("deleted_paths", "expected_task"),
    [
        (["content/methods/removed.md"], "tier-a"),
        (["src/optimization_compass/removed.py"], "tier-b"),
        (["content/methods/removed.md", "src/optimization_compass/removed.py"], "tier-b"),
    ],
)
def test_deleted_authority_paths_are_included_in_git_task_selection(
    tmp_path: Path, deleted_paths: list[str], expected_task: str
) -> None:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

    git("init")
    for path in deleted_paths:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("tracked input", encoding="utf-8")
    git("add", ".")
    identity = ("-c", "user.name=Validation Test", "-c", "user.email=test@example.invalid")
    git(*identity, "commit", "-m", "base")
    base = git("rev-parse", "HEAD")
    for path in deleted_paths:
        (tmp_path / path).unlink()
    git("add", "-u")
    git(*identity, "commit", "-m", "delete authority inputs")
    paths = validation_tasks.changed_paths_from_git(base, tmp_path)
    assert set(paths) == set(deleted_paths)
    assert validation_task_for_paths(paths).task == expected_task


def test_repository_contract_gate_runs_publication_checkpoint_tests() -> None:
    check = next(check for check in CHECKS if check.code == "repository.contract-tests")

    assert "tests/test_pages_checkpoint.py" in check.command
    assert check.command == (
        "{python}",
        "-m",
        "pytest",
        "tests/test_validate_cli.py",
        "tests/test_pages_checkpoint.py",
    )


def test_content_ready_task_owns_public_indexes_without_the_full_python_suite() -> None:
    task = TASKS["content-ready"]
    assert task.gate == "content-ready"
    assert task.check_codes == (
        "content.pages",
        "content.licensing",
        "content.publish-ready-tests",
    )
    assert "content.publish-ready-tests" in task.check_codes
    assert "site.build" not in task.check_codes
    assert "python.tests" not in task.check_codes


def test_select_validation_task_cli_is_machine_readable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        cli_module,
        "changed_paths_from_git",
        lambda _base_ref, _root: ["site/src/App.tsx"],
    )
    result = runner.invoke(
        app,
        ["select-validation-task", "--base-ref", "origin/main", "--format", "json"],
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["task"] == "pr-fast"
    assert payload["changed_paths"] == ["site/src/App.tsx"]


def test_manifest_task_is_a_focused_tier_b_check() -> None:
    assert TASKS["manifest"].check_codes == ("data.manifest",)
    assert TASKS["manifest"].gate == "tier-b"


def test_manifest_validation_returns_machine_readable_result() -> None:
    result = runner.invoke(app, ["validate", "manifest", "--format", "json"])

    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["contract_version"] == CONTRACT_VERSION
    assert payload["task"] == "manifest"
    assert payload["status"] == "pass"
    assert payload["checks"][0]["code"] == "data.manifest"
    assert payload["checks"][0]["status"] == "pass"
    assert '"schema_migrations"' in payload["checks"][0]["message"]


def test_unknown_task_raises_and_exits_with_usage_error() -> None:
    with pytest.raises(UnknownTaskError):
        task_plan("no-such-task")

    result = runner.invoke(app, ["validate", "no-such-task", "--list"])
    assert result.exit_code == 2


def test_list_outputs_machine_readable_plan() -> None:
    result = runner.invoke(app, ["validate", "tier-b", "--list", "--format", "json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["contract_version"] == CONTRACT_VERSION
    assert payload["task"] == "tier-b"
    assert payload["gate"] == "tier-b"
    assert [check["code"] for check in payload["checks"]] == list(TASKS["tier-b"].check_codes)
    for check in payload["checks"]:
        assert check["next_action"]
        assert check["description"]


def test_commands_are_platform_neutral() -> None:
    for check in CHECKS:
        if check.command is None:
            continue
        assert check.command[0] in {"{python}", "{npm}"}, check.code
        for token in check.command:
            assert "/tmp" not in token and token != "make", check.code


def test_find_repository_root_locates_checkout() -> None:
    root = find_repository_root(Path(__file__).parent)
    assert (root / "pyproject.toml").is_file()
    assert (root / "scripts" / "verify_content.py").is_file()


def test_run_task_stops_after_first_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    executed: list[str] = []

    def fake_execute(check: ValidationCheck, root: Path, capture: bool) -> CheckResult:
        executed.append(check.code)
        return CheckResult(
            code=check.code,
            status="fail" if check.code == "content.licensing" else "pass",
            command=check.display_command,
            duration_seconds=0.0,
            message="",
            next_action=check.next_action,
        )

    monkeypatch.setattr(validation_tasks, "execute_check", fake_execute)
    result = run_task("tier-a", Path.cwd())

    assert result.status == "fail"
    assert executed == ["content.pages", "content.licensing"]
    statuses = {check.code: check.status for check in result.checks}
    assert statuses == {
        "content.pages": "pass",
        "content.licensing": "fail",
    }


def test_cli_reports_failure_with_exit_code_one(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_execute(check: ValidationCheck, root: Path, capture: bool) -> CheckResult:
        return CheckResult(
            code=check.code,
            status="fail",
            command=check.display_command,
            duration_seconds=0.0,
            message="synthetic failure",
            next_action=check.next_action,
        )

    monkeypatch.setattr(validation_tasks, "execute_check", fake_execute)
    result = runner.invoke(app, ["validate", "content", "--format", "json"])

    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "fail"
    assert payload["checks"][0]["status"] == "fail"
    assert payload["checks"][0]["next_action"]
