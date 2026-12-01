from decimal import Decimal
from unittest.mock import Mock

import httpx
import pytest
from agents.usage import Usage
from openai import OpenAI
from pydantic import SecretStr
from typer.testing import CliRunner

from jobsearch.cli import app
from jobsearch.core.config import OpenAITokenRates
from jobsearch.core.database import initialize_database
from jobsearch.core.exceptions import ConfigurationError, IntegrationError
from jobsearch.integrations import openai as integration


def configured(settings):
    return settings.model_copy(
        update={
            "openai_api_key": SecretStr("unit-test-key"),
            "openai_model": "test-model",
        }
    )


def test_client_configuration_and_run_privacy(settings, monkeypatch):
    settings = configured(settings)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://untrusted.invalid")
    with integration.create_client(settings) as client:
        assert str(client.base_url) == "https://api.openai.com/v1/"
        assert client.max_retries == 2
        assert client.timeout == 30
        config = integration.create_agent_run_config(settings, client)
        assert config.tracing_disabled is True
        assert config.trace_include_sensitive_data is False
        assert config.model_settings.store is False


def test_missing_key_does_not_construct_a_client(settings, monkeypatch):
    constructor = Mock()
    monkeypatch.setattr(integration, "OpenAI", constructor)
    with pytest.raises(ConfigurationError, match="OPENAI_API_KEY"):
        integration.create_client(settings)
    constructor.assert_not_called()


def test_model_check_is_only_a_metadata_get(settings, monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "id": "test-model",
                "object": "model",
                "created": 1,
                "owned_by": "fixture",
            },
        )

    client = OpenAI(
        api_key="unit-test-key", http_client=httpx.Client(transport=httpx.MockTransport(respond))
    )
    monkeypatch.setattr(integration, "create_client", lambda settings: client)
    assert integration.check_model_access(configured(settings)) == "test-model"
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert requests[0].url.path == "/v1/models/test-model"
    assert requests[0].content == b""


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
def test_provider_error_bodies_do_not_escape(settings, monkeypatch, status):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            status, json={"error": {"message": "private-key-or-profile-do-not-echo"}}
        )
    )
    client = OpenAI(
        api_key="unit-test-key", max_retries=0, http_client=httpx.Client(transport=transport)
    )
    monkeypatch.setattr(integration, "create_client", lambda settings: client)
    with pytest.raises(IntegrationError) as result:
        integration.check_model_access(configured(settings))
    assert "private-key-or-profile" not in str(result.value)


def test_records_returned_tokens_and_optional_cost(settings):
    settings = configured(settings)
    initialize_database(settings)
    usage = Usage(requests=1, input_tokens=1_000, output_tokens=200)
    usage.input_tokens_details.cached_tokens = 250
    hooks = integration.OpenAIUsageHooks(settings)
    hooks.record("Example Workflow", usage)
    settings.openai_token_rates["test-model"] = OpenAITokenRates(
        input_usd_per_million=2, cached_input_usd_per_million=1, output_usd_per_million=4
    )
    hooks.record("Example Workflow", usage)
    summary = integration.usage_summary(settings)
    assert summary == [
        ("test-model", "Example Workflow", 2, 2_000, 500, 400, 1, Decimal("0.00255"))
    ]
    result = CliRunner().invoke(app, ["--workspace", str(settings.workspace), "workspace", "usage"])
    assert result.exit_code == 0, result.output
    assert "0.002550" in result.output
    assert "1/2" in result.output
