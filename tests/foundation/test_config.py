import logging
from io import StringIO

import pytest

from jobsearch.core.config import load_settings
from jobsearch.core.exceptions import ConfigurationError
from jobsearch.core.logging import RedactingFormatter
from jobsearch.core.workspace import canonical_path, read_source


def test_settings_precedence_and_no_implicit_dotenv(workspace, monkeypatch):
    (workspace / "settings.yaml").write_text(
        "data_dir: private\nopenai_model: from-yaml\nopenai_timeout_seconds: 20\n",
        encoding="utf-8",
    )
    (workspace / ".env").write_text("OPENAI_API_KEY=do-not-load\n", encoding="utf-8")
    monkeypatch.setenv("JOBSEARCH_OPENAI_MODEL", "from-env")
    monkeypatch.setenv("OPENAI_API_KEY", "secret-for-test")
    settings = load_settings(workspace, workspace / "settings.yaml")
    assert settings.openai_model == "from-env"
    assert settings.openai_timeout_seconds == 20
    assert settings.database_path == workspace / "private/jobsearch.db"
    assert "secret-for-test" not in repr(settings)
    assert "openai_api_key" not in settings.model_dump()
    monkeypatch.delenv("OPENAI_API_KEY")
    assert load_settings(workspace).openai_api_key is None
    assert not (workspace / ".jobsearch").exists()


def test_workspace_discovery_from_subdirectory(workspace, monkeypatch):
    nested = workspace / "documents/postings"
    nested.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(nested)
    assert load_settings().workspace == workspace
    assert load_settings().database_path == workspace / ".jobsearch/jobsearch.db"


@pytest.mark.parametrize(
    "content",
    [
        "- a\n- b\n",
        "broken: [\n",
        "api_key: leaked-secret\n",
        "workspace: leaked-secret\n",
        "data_dir: [a, b]\n",
        "openai_timeout_seconds: .inf\n",
        "openai_max_retries: 99\n",
    ],
)
def test_invalid_configuration_fails_without_echoing_input(workspace, content):
    path = workspace / "bad.yaml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigurationError) as result:
        load_settings(workspace, path)
    assert "leaked-secret" not in str(result.value)


def test_explicit_missing_config_is_not_silently_ignored(workspace):
    with pytest.raises(ConfigurationError, match="does not exist"):
        load_settings(workspace, workspace / "missing.yaml")


def test_canonical_loader_refuses_arbitrary_paths(workspace):
    with pytest.raises(ConfigurationError, match="registered"):
        canonical_path(workspace, "../.env")
    assert "Candidate" in read_source(workspace, "CLAUDE.md")


def test_logging_redacts_secret_in_message_and_exception():
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(RedactingFormatter("test-secret"))
    logger = logging.Logger("test-only")
    logger.addHandler(handler)
    try:
        raise ValueError("test-secret")
    except ValueError:
        logger.exception("failed with %s", "test-secret")
    assert "test-secret" not in stream.getvalue()
    assert "[REDACTED]" in stream.getvalue()
