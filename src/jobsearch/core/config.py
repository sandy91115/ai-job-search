"""Load non-secret YAML, then process-environment overrides. No implicit .env reads."""

import os
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from jobsearch.core.exceptions import ConfigurationError
from jobsearch.integrations.greenhouse import BOARD_TOKEN

ENV_FIELDS = {
    "JOBSEARCH_DATA_DIR": "data_dir",
    "JOBSEARCH_DATABASE_PATH": "database_path",
    "JOBSEARCH_DATABASE_URL": "database_url",
    "JOBSEARCH_GREENHOUSE_BOARDS": "greenhouse_boards",
    "JOBSEARCH_OPENAI_MODEL": "openai_model",
    "JOBSEARCH_OPENAI_TIMEOUT_SECONDS": "openai_timeout_seconds",
    "JOBSEARCH_OPENAI_MAX_RETRIES": "openai_max_retries",
    "JOBSEARCH_LOG_LEVEL": "log_level",
    "JOBSEARCH_GMAIL_ACCESS_TOKEN": "gmail_access_token",
    "JOBSEARCH_GMAIL_REFRESH_TOKEN": "gmail_refresh_token",
    "JOBSEARCH_GMAIL_CLIENT_ID": "gmail_client_id",
    "JOBSEARCH_GMAIL_CLIENT_SECRET": "gmail_client_secret",
    "JOBSEARCH_NOTION_TOKEN": "notion_token",
    "JOBSEARCH_NOTION_DATABASE_ID": "notion_database_id",
}


TokenRate = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=6)]


class OpenAITokenRates(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_usd_per_million: TokenRate
    output_usd_per_million: TokenRate
    cached_input_usd_per_million: TokenRate | None = None


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    workspace: Path
    data_dir: Path
    database_path: Path
    database_url: SecretStr | None = Field(default=None, exclude=True, repr=False)
    greenhouse_boards: tuple[str, ...] = ()
    openai_model: str | None = Field(default=None, min_length=1)
    openai_api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    gmail_access_token: SecretStr | None = Field(default=None, exclude=True, repr=False)
    gmail_refresh_token: SecretStr | None = Field(default=None, exclude=True, repr=False)
    gmail_client_id: SecretStr | None = Field(default=None, exclude=True, repr=False)
    gmail_client_secret: SecretStr | None = Field(default=None, exclude=True, repr=False)
    notion_token: SecretStr | None = Field(default=None, exclude=True, repr=False)
    notion_database_id: str | None = Field(default=None, min_length=1)
    openai_timeout_seconds: float = Field(default=30, ge=1, le=300, allow_inf_nan=False)
    openai_max_retries: int = Field(default=2, ge=0, le=5)
    openai_token_rates: dict[str, OpenAITokenRates] = Field(default_factory=dict)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "WARNING"

    @field_validator("greenhouse_boards", mode="before")
    @classmethod
    def parse_greenhouse_boards(cls, value):
        if isinstance(value, str):
            value = [token.strip() for token in value.split(",") if token.strip()]
        if not isinstance(value, (list, tuple)) or not all(
            isinstance(token, str) and BOARD_TOKEN.fullmatch(token) for token in value
        ):
            raise ValueError("Use public Greenhouse board tokens.")
        boards = tuple(dict.fromkeys(value))
        if len(boards) > 10:
            raise ValueError("Configure at most 10 Greenhouse boards.")
        return boards


def find_workspace(start: Path) -> Path:
    current = start.resolve()
    for path in (current, *current.parents):
        if (path / "CLAUDE.md").is_file() and (path / ".claude").is_dir():
            return path
    return current


def _absolute(value: str | Path, workspace: Path) -> Path:
    path = Path(value).expanduser()
    return (path if path.is_absolute() else workspace / path).resolve()


def load_settings(workspace: Path | None = None, config: Path | None = None) -> Settings:
    root = workspace.expanduser().resolve() if workspace else find_workspace(Path.cwd())
    if not root.is_dir():
        raise ConfigurationError("Workspace must be an existing directory.")
    path = _absolute(config, root) if config is not None else root / "config/settings.yaml"
    values: dict = {}
    if config is not None and not path.is_file():
        raise ConfigurationError("The selected configuration file does not exist.")
    if path.is_file():
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, yaml.YAMLError):
            raise ConfigurationError(
                "Cannot read settings: expected a UTF-8 YAML mapping."
            ) from None
        if loaded is not None and not isinstance(loaded, dict):
            raise ConfigurationError("Settings must be a YAML mapping.")
        values = loaded or {}
        unknown = set(values) - (set(ENV_FIELDS.values()) | {"openai_token_rates"})
        if unknown:
            # Do not echo input: accidentally pasted secrets must not enter error logs.
            raise ConfigurationError(
                "Settings contain unsupported fields. Keep API keys in OPENAI_API_KEY only."
            )
    for name, field in ENV_FIELDS.items():
        if name in os.environ:
            values[field] = os.environ[name]
    if values.get("openai_model") == "":
        values["openai_model"] = None
    if values.get("database_url") == "":
        values["database_url"] = None
    try:
        data_dir = _absolute(values.pop("data_dir", ".jobsearch"), root)
        database_path = _absolute(values.pop("database_path", data_dir / "jobsearch.db"), root)
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        integration_secrets = {
            field: SecretStr(os.environ[name].strip())
            for name, field in ENV_FIELDS.items()
            if field
            in {
                "gmail_access_token",
                "gmail_refresh_token",
                "gmail_client_id",
                "gmail_client_secret",
                "notion_token",
            }
            and os.environ.get(name, "").strip()
        }
        for field in (
            "gmail_access_token",
            "gmail_refresh_token",
            "gmail_client_id",
            "gmail_client_secret",
            "notion_token",
        ):
            values.pop(field, None)
        return Settings(
            workspace=root,
            data_dir=data_dir,
            database_path=database_path,
            openai_api_key=SecretStr(api_key) if api_key else None,
            **integration_secrets,
            **values,
        )
    except (TypeError, ValueError, ValidationError):
        raise ConfigurationError(
            "Invalid settings. Check paths, Greenhouse board tokens, log level, "
            "timeout (1-300), retries (0-5), and optional OpenAI token rates."
        ) from None
