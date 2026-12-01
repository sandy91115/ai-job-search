from typer.testing import CliRunner

from jobsearch.cli import app

runner = CliRunner()


def run(workspace, *args):
    return runner.invoke(app, ["--workspace", str(workspace), *args], env={"COLUMNS": "180"})


def test_help_version_and_readonly_checks_do_not_create_files(workspace):
    for args in [("--help",), ("--version",), ("db", "--help")]:
        assert run(workspace, *args).exit_code == 0
    assert run(workspace, "db", "status").exit_code == 1
    result = run(workspace, "doctor")
    assert result.exit_code == 1
    assert "not configured" in result.output
    assert not (workspace / ".jobsearch").exists()


def test_init_doctor_and_upgrade_work_without_api_key(workspace):
    assert run(workspace, "init").exit_code == 0
    assert run(workspace, "db", "upgrade").exit_code == 0
    assert "current" in run(workspace, "db", "status").output
    result = run(workspace, "doctor")
    assert result.exit_code == 0
    assert "not tested" in result.output
    result = run(workspace, "workflows")
    assert result.exit_code == 0
    assert "add-portal" in result.output
    assert "external live portal required" in result.output


def test_missing_workspace_sources_fail_before_writing(tmp_path):
    result = run(tmp_path, "init")
    assert result.exit_code == 1
    assert "Canonical workspace files are missing" in result.output
    assert not (tmp_path / ".jobsearch").exists()


def test_live_check_requires_explicit_configuration(workspace):
    result = run(workspace, "doctor", "--check-openai")
    assert result.exit_code == 1
    assert "JOBSEARCH_OPENAI_MODEL" in result.output
    assert "Traceback" not in result.output


def test_invalid_settings_are_actionable_without_echoing_secrets(workspace, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "do-not-echo-this-key")
    monkeypatch.setenv("JOBSEARCH_OPENAI_TIMEOUT_SECONDS", "invalid")
    result = run(workspace, "doctor")
    assert result.exit_code == 1
    assert "Invalid settings" in result.output
    assert "do-not-echo-this-key" not in result.output
    assert "Traceback" not in result.output


def test_future_workflow_is_not_a_fake_working_command(workspace):
    result = run(workspace, "apply")
    assert result.exit_code == 2
    assert not (workspace / ".jobsearch").exists()
