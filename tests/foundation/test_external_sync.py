import base64
import json
from datetime import date

import httpx
import pytest
from pydantic import SecretStr

from jobsearch.core.database import initialize_database, make_engine, session_factory
from jobsearch.core.exceptions import JobSearchError
from jobsearch.models import Application, Job
from jobsearch.schemas import CandidateProfile
from jobsearch.services import external_sync
from jobsearch.services.outcomes import list_applications
from jobsearch.services.profile_repository import save_approved_profile
from jobsearch.services.resume_parser import ParsedResume


@pytest.fixture
def application_settings(settings):
    initialize_database(settings)
    candidate, *_ = save_approved_profile(
        settings,
        CandidateProfile(name="Example Candidate"),
        ParsedResume("example.txt", "c" * 64, "Example Candidate has Python experience."),
    )
    engine = make_engine(settings)
    try:
        with session_factory(engine).begin() as session:
            job = Job(
                canonical_key="example-role",
                company="Acme",
                title="Data Engineer",
                url="https://example.org/jobs/1",
            )
            session.add(job)
            session.flush()
            session.add(Application(candidate_id=candidate.id, job_id=job.id))
    finally:
        engine.dispose()
    return settings


def use_transport(monkeypatch, handle):
    real_client = httpx.Client

    def mock_client(*args, **kwargs):
        return real_client(*args, **kwargs, transport=httpx.MockTransport(handle))

    monkeypatch.setattr(external_sync.httpx, "Client", mock_client)


def test_gmail_read_only_preview_conflict_skip_and_approve(application_settings, monkeypatch):
    settings = application_settings.model_copy(update={"gmail_access_token": SecretStr("fake")})
    messages_read = []

    def handle(request):
        assert request.method == "GET"
        assert request.url.host == "gmail.googleapis.com"
        route = request.url.path.split("/messages", 1)[1]
        if not route:
            assert "pageToken" not in request.url.params
            return httpx.Response(200, json={"messages": [{"id": "1"}, {"id": "2"}]})
        identifier = route.strip("/")
        messages_read.append(identifier)
        return httpx.Response(
            200,
            json={
                "payload": {
                    "mimeType": "text/plain",
                    "headers": [{"name": "Subject", "value": "Acme: Thank you for applying"}],
                    "body": {
                        "data": base64.urlsafe_b64encode(b"Acme received the application").decode()
                    },
                }
            },
        )

    use_transport(monkeypatch, handle)
    first = external_sync.scan_gmail(settings)["proposals"]
    assert len(first) == 2
    assert len(external_sync.scan_gmail(settings)["proposals"]) == 2
    assert messages_read == ["1", "2"]
    first_id, second_id = (proposal["proposal_id"] for proposal in first)
    with pytest.raises(JobSearchError, match="one proposal per application"):
        external_sync.decide_gmail_proposals(settings, [first_id, second_id], approve=True)
    external_sync.decide_gmail_proposals(settings, [first_id], approve=False)
    assert list_applications(settings)[0]["application"].status == "drafted"
    with pytest.raises(JobSearchError, match="actual submission date"):
        external_sync.decide_gmail_proposals(settings, [second_id], approve=True)
    external_sync.decide_gmail_proposals(
        settings, [second_id], approve=True, applied_on=date(2026, 11, 20)
    )
    assert list_applications(settings)[0]["application"].status == "applied"
    assert not external_sync.pending_gmail_proposals(settings)


def test_notion_rerun_is_unchanged_and_rebuild_preserves_user_notes(
    application_settings, monkeypatch
):
    settings = application_settings.model_copy(
        update={
            "notion_token": SecretStr("fake"),
            "notion_database_id": "database",
        }
    )
    schema = {
        key: {"type": next(iter(value))} for key, value in external_sync._notion_schema().items()
    }
    page = {}
    blocks = [
        {
            "id": "user-note",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"plain_text": "Personal notes"}]},
        }
    ]
    writes = []

    def handle(request):
        assert request.url.host == "api.notion.com"
        assert request.headers["Notion-Version"] == external_sync.NOTION_VERSION
        verb, route = request.method, request.url.path
        payload = json.loads(request.content) if request.content else {}
        if verb in {"PATCH", "DELETE"} or route == "/v1/pages":
            writes.append((verb, route))
        match verb, route:
            case "GET", "/v1/databases/database":
                result = {"id": "database", "data_sources": [{"id": "data-source"}]}
            case "GET", "/v1/data_sources/data-source":
                result = {"properties": schema}
            case "POST", "/v1/data_sources/data-source/query":
                result = {"results": [page] if page else []}
            case "POST", "/v1/pages":
                page.update(id="page", properties=payload["properties"])
                result = page
            case "PATCH", "/v1/blocks/page/children":
                blocks.append({"id": "managed-summary", **payload["children"][0]})
                result = {"results": blocks}
            case "GET", "/v1/blocks/page/children":
                result = {"results": blocks}
            case "PATCH", "/v1/blocks/managed-summary":
                blocks[1].update(payload)
                result = blocks[1]
            case _:
                pytest.fail(f"Unexpected Notion request: {verb} {route}")
        return httpx.Response(200, json=result)

    use_transport(monkeypatch, handle)
    assert external_sync.sync_notion(settings)["created"] == 1
    assert external_sync.sync_notion(settings)["unchanged"] == 1
    assert external_sync.sync_notion(settings, rebuild=True)["updated"] == 1
    assert writes == [
        ("POST", "/v1/pages"),
        ("PATCH", "/v1/blocks/page/children"),
        ("PATCH", "/v1/blocks/managed-summary"),
    ]
    assert blocks[0]["paragraph"]["rich_text"][0]["plain_text"] == "Personal notes"
