import re
import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from jobsearch.core.workspace import WORKFLOWS, read_source
from jobsearch.models import ApplicationStatus
from jobsearch.schemas import ApplicationCreate, CandidateCreate, JobCreate


def test_status_contract_matches_canonical_specification(workspace):
    source = read_source(workspace, ".claude/commands/outcome.md")
    section = source.split("Canonical spellings", 1)[1].split("\n- **Final**", 1)[0]
    assert set(re.findall(r"`([a-z_]+)`", section)) - {"status"} == {
        value.value for value in ApplicationStatus
    }
    assert len(WORKFLOWS) == 14


def test_profile_contract_rejects_unverified_shape():
    with pytest.raises(ValidationError):
        CandidateCreate(name="", profile_snapshot={}, source_fingerprint="not-a-hash")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "not a URL"])
def test_job_url_must_be_http(url):
    with pytest.raises(ValidationError):
        JobCreate(canonical_key="key", company="Example", title="Developer", url=url)


def test_draft_and_submission_dates_are_distinct():
    ids = {"candidate_id": uuid.uuid4(), "job_id": uuid.uuid4()}
    assert ApplicationCreate(**ids).applied_at is None
    with pytest.raises(ValidationError, match="requires"):
        ApplicationCreate(**ids, status="applied")
    with pytest.raises(ValidationError, match="not been submitted"):
        ApplicationCreate(**ids, applied_at=datetime.now(UTC))
    with pytest.raises(ValidationError):
        ApplicationCreate(**ids, status="applied", applied_at=datetime(2026, 1, 1))
    submitted = ApplicationCreate(**ids, status="applied", applied_at=datetime.now(UTC))
    assert submitted.status == ApplicationStatus.APPLIED
