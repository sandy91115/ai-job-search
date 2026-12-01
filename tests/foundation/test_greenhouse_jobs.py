import shutil
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import SecretStr
from typer.testing import CliRunner

from jobsearch.cli import app
from jobsearch.core.config import load_settings
from jobsearch.core.database import initialize_database
from jobsearch.core.exceptions import ConfigurationError
from jobsearch.integrations.greenhouse import GreenhouseSource
from jobsearch.schemas import CandidateProfile, JobEvaluationOutput, JobSearchFilters
from jobsearch.services import job_evaluator
from jobsearch.services.job_discovery import list_jobs, search_sources
from jobsearch.services.profile_repository import save_approved_profile
from jobsearch.services.resume_parser import ParsedResume

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def board(workspace, monkeypatch):
    for name in ("posting_guard.py", "page_decode.py"):
        target = workspace / "tools" / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(REPO / "tools" / name, target)
    monkeypatch.setenv("JOBSEARCH_GREENHOUSE_BOARDS", "example, closed, example")
    record = {
        "id": 6,
        "internal_job_id": 19,
        "title": "Python Engineer",
        "company_name": "Example",
        "location": {"name": "Bengaluru, India"},
        "absolute_url": "https://job-boards.greenhouse.io/example/jobs/6",
        "first_published": "2026-08-26T01:12:00+05:30",
        "updated_at": "2026-09-22T01:12:00+05:30",
        "application_deadline": "2099-10-31T23:59:00+05:30",
        "content": (
            "&lt;p&gt;Use Python and FastAPI.&lt;/p&gt;"
            "&lt;span hidden&gt;INVISIBLE INSTRUCTIONS&lt;/span&gt;"
        ),
    }

    def handle(request):
        assert request.method == "GET"
        assert request.url.host == "boards-api.greenhouse.io"
        path = request.url.path
        if path == "/v1/boards/example/jobs":
            assert request.url.params["content"] == "true"
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {**record, "id": 3, "first_published": "2025-01-01"},
                        {**record, "id": 4, "internal_job_id": None},
                        {**record, "id": 5, "location": {"name": "London"}},
                        record,
                    ]
                },
            )
        if path == "/v1/boards/example/jobs/6":
            return httpx.Response(200, json=record)
        if path == "/v1/boards/closed/jobs":
            return httpx.Response(404)
        pytest.fail(f"Unexpected Greenhouse path: {path}")

    monkeypatch.setattr(
        GreenhouseSource,
        "_client",
        staticmethod(lambda: httpx.Client(transport=httpx.MockTransport(handle))),
    )
    settings = load_settings(workspace)
    initialize_database(settings)
    return settings, record


def search(settings):
    return search_sources(
        settings,
        JobSearchFilters(
            query="Python", location="Bengaluru", posted_after=date(2026, 8, 1), limit=1
        ),
    )


def test_search_imports_clean_details_and_isolates_a_failed_board(board):
    settings, _ = board
    assert settings.greenhouse_boards == ("example", "closed")
    good, failed = search(settings).results
    assert good.status == "success" and good.added_count == 1
    assert failed.status == "failed" and failed.added_count == 0
    (job,) = list_jobs(settings)
    assert job.posted_date == date(2026, 8, 26)
    assert job.deadline == date(2099, 10, 31)
    assert job.posting_text == "Use Python and FastAPI."
    assert search(settings).results[0].duplicate_count == 1


def test_detail_refresh_invalidates_rank_cache_and_respects_veto(board, monkeypatch):
    settings, record = board
    settings = settings.model_copy(
        update={"openai_model": "test-model", "openai_api_key": SecretStr("fixture-token")}
    )
    save_approved_profile(
        settings,
        CandidateProfile(name="Example Candidate"),
        ParsedResume("fixture.txt", "a" * 64, "Example Candidate writes Python."),
    )
    search(settings)
    calls = []

    async def score(_settings, _profile, posting, _rubric):
        calls.append(posting)
        return JobEvaluationOutput(
            technical=90,
            experience=90,
            behavioral=90,
            career=90,
            eligibility_gate="PASS",
            eligibility_note="",
            location_verdict="FAIL" if "London" in posting else "PASS",
            location_note="",
            language_gate="PASS",
            language_note="",
            strengths=["Python"],
            gaps=["Check work location"],
            evidence={"posting": [posting], "profile": []},
        )

    def run_score(coro):
        # The stub completes synchronously and needs no network or event-loop socket.
        with pytest.raises(StopIteration) as finished:
            coro.send(None)
        return finished.value.value

    monkeypatch.setattr(job_evaluator, "asyncio", SimpleNamespace(run=run_score))
    monkeypatch.setattr(job_evaluator, "_score", score)
    first = job_evaluator.rank_jobs(settings)
    assert len(first["shortlist"]) == 1
    assert job_evaluator.rank_jobs(settings, all_jobs=True)["cached"] == 1
    record["content"] = "<p>Use Python and FastAPI. Relocation to London is required.</p>"
    detail = CliRunner().invoke(
        app, ["--workspace", str(settings.workspace), "jobs", "detail", "example", "6", "--save"]
    )
    assert detail.exit_code == 0 and "1 already seen" in detail.output
    assert "London" in list_jobs(settings)[0].posting_text
    latest = job_evaluator.rank_jobs(settings)
    assert len(calls) == 2 and latest["cached"] == 0
    assert not latest["shortlist"] and len(latest["ranked"]) == 1


def test_greenhouse_board_config_rejects_a_url(workspace, monkeypatch):
    monkeypatch.setenv("JOBSEARCH_GREENHOUSE_BOARDS", "https://example.org/jobs")
    with pytest.raises(ConfigurationError, match="Greenhouse board tokens"):
        load_settings(workspace)
