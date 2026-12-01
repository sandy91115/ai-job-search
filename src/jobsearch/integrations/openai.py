"""Explicit OpenAI clients. Creation is offline; model checking is an opt-in GET."""

import logging

from agents import Agent, ModelSettings, OpenAIResponsesModel, RunConfig, RunHooks, Runner
from openai import APIConnectionError, APIStatusError, AsyncOpenAI, OpenAI
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError

from jobsearch.core.config import Settings
from jobsearch.core.database import make_engine, session_factory
from jobsearch.core.exceptions import ConfigurationError, DatabaseError, IntegrationError
from jobsearch.models import OpenAIUsage


def create_client(settings: Settings) -> OpenAI:
    if settings.openai_api_key is None:
        raise ConfigurationError("Set OPENAI_API_KEY in your process environment first.")
    return OpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        # Ignore ambient OPENAI_BASE_URL to keep credentials on the official API endpoint.
        base_url="https://api.openai.com/v1",
        timeout=settings.openai_timeout_seconds,
        max_retries=settings.openai_max_retries,
    )


def create_async_client(settings: Settings) -> AsyncOpenAI:
    if settings.openai_api_key is None:
        raise ConfigurationError("Set OPENAI_API_KEY in your process environment first.")
    return AsyncOpenAI(
        api_key=settings.openai_api_key.get_secret_value(),
        # Ignore ambient OPENAI_BASE_URL to keep credentials on the official API endpoint.
        base_url="https://api.openai.com/v1",
        timeout=settings.openai_timeout_seconds,
        max_retries=settings.openai_max_retries,
    )


def require_model(settings: Settings) -> str:
    if settings.openai_model is None:
        raise ConfigurationError("Set JOBSEARCH_OPENAI_MODEL to a model your API project can use.")
    return settings.openai_model


def create_agent_run_config(settings: Settings, client: AsyncOpenAI) -> RunConfig:
    return RunConfig(
        model=OpenAIResponsesModel(model=require_model(settings), openai_client=client),
        model_settings=ModelSettings(store=False),
        tracing_disabled=True,
        trace_include_sensitive_data=False,
    )


class OpenAIUsageHooks(RunHooks):
    def __init__(self, settings: Settings):
        self.settings = settings

    async def on_llm_end(self, context, agent, response):
        self.record(agent.name, response.usage)

    def record(self, workflow, usage):
        if usage.requests == 0:
            return
        cached = min(usage.input_tokens, usage.input_tokens_details.cached_tokens or 0)
        model = require_model(self.settings)
        rates = self.settings.openai_token_rates.get(model)
        estimate = None
        if rates and (not cached or rates.cached_input_usd_per_million is not None):
            estimate = (
                (usage.input_tokens - cached) * rates.input_usd_per_million
                + cached * (rates.cached_input_usd_per_million or 0)
                + usage.output_tokens * rates.output_usd_per_million
            ) / 1_000_000
        try:
            engine = make_engine(self.settings)
            try:
                with session_factory(engine).begin() as session:
                    session.add(
                        OpenAIUsage(
                            model=model[:160],
                            operation=workflow[:100],
                            input_tokens=usage.input_tokens,
                            cached_input_tokens=cached,
                            output_tokens=usage.output_tokens,
                            estimated_usd=estimate,
                        )
                    )
            finally:
                engine.dispose()
        except (DatabaseError, SQLAlchemyError):
            logging.getLogger(__name__).warning(
                "Could not record OpenAI usage. Check database readiness with jobsearch db status."
            )


async def run_agent(
    settings: Settings, agent: Agent, prompt: str, *, client: AsyncOpenAI, max_turns: int
):
    return await Runner.run(
        agent,
        prompt,
        run_config=create_agent_run_config(settings, client),
        hooks=OpenAIUsageHooks(settings),
        max_turns=max_turns,
    )


def usage_summary(settings: Settings):
    if not settings.database_url and not settings.database_path.is_file():
        raise DatabaseError("Initialize the database with jobsearch init before reading usage.")
    usage = OpenAIUsage
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            return session.execute(
                select(
                    usage.model,
                    usage.operation,
                    func.count(),
                    func.sum(usage.input_tokens),
                    func.sum(usage.cached_input_tokens),
                    func.sum(usage.output_tokens),
                    func.count(usage.estimated_usd),
                    func.sum(usage.estimated_usd),
                )
                .group_by(usage.model, usage.operation)
                .order_by(usage.model, usage.operation)
            ).all()
    except SQLAlchemyError:
        raise DatabaseError("Cannot read OpenAI usage. Check jobsearch db status.") from None
    finally:
        engine.dispose()


def check_model_access(settings: Settings) -> str:
    model = require_model(settings)
    try:
        with create_client(settings) as client:
            return client.models.retrieve(model).id
    except APIConnectionError:
        raise IntegrationError("OpenAI connection failed or timed out.") from None
    except APIStatusError as error:
        messages = {
            401: "OpenAI authentication failed. Check OPENAI_API_KEY.",
            403: "This API project does not permit access to the selected model.",
            404: "The selected model was not found or is unavailable to this API project.",
            429: "OpenAI rate limit or quota reached. Check your API project limits.",
        }
        raise IntegrationError(
            messages.get(error.status_code, "OpenAI model access check failed. Try again later.")
        ) from None
