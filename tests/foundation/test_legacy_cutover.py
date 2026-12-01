import csv
import shutil
from datetime import date
from pathlib import Path

import pytest
from docx import Document
from sqlalchemy import select
from typer.testing import CliRunner

from jobsearch.cli import app
from jobsearch.core.database import initialize_database, make_engine, session_factory
from jobsearch.core.exceptions import JobSearchError
from jobsearch.models import Application, ApplicationDocument, LegacyTrackerEntry
from jobsearch.schemas import CandidateProfile
from jobsearch.services.interview_prep import _fetch_application_sources
from jobsearch.services.outcomes import list_applications, update_outcome
from jobsearch.services.profile_repository import save_approved_profile
from jobsearch.services.resume_parser import ParsedResume

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def local_pipeline(settings):
    for name in ("posting_guard.py", "page_decode.py", "html_report.py", "report_data.py"):
        tools = settings.workspace / "tools"
        tools.mkdir(exist_ok=True)
        shutil.copyfile(REPO / "tools" / name, tools / name)
    initialize_database(settings)
    save_approved_profile(
        settings,
        CandidateProfile(name="Alex Example"),
        ParsedResume("example.txt", "1" * 64, "Alex Example works with Python."),
    )
    return settings


def run(settings, *args):
    result = CliRunner().invoke(app, ["--workspace", str(settings.workspace), *args])
    assert result.exit_code == 0, (result.output, result.exception)
    return result.output


def write_tracker(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["date", "company", "role", "status", "source", "notes", "extra_column"])
        writer.writerows(rows)


def test_csv_preview_import_repeat_and_unknown_submission_date(local_pipeline):
    settings = local_pipeline
    path = settings.workspace / "job_search_tracker.csv"
    write_tracker(
        path,
        [
            ["2025-02-03", "Example", "Engineer", "no response", "", "followed up 2025-03-06", "x"],
            [
                "2026-06",
                "Example",
                "Designer",
                "interview",
                "",
                "Spoke with a recruiter, once",
                "y",
            ],
            ["2026/07/08", "Another", "Intern", "drafted", "", "", "z"],
        ],
    )
    content = path.read_bytes()
    assert "Preview: 3 new" in run(settings, "outcome", "import-legacy")
    assert list_applications(settings) == []
    assert "Imported: 3 new" in run(settings, "outcome", "import-legacy", "--approve")
    assert "3 already imported" in run(settings, "outcome", "import-legacy", "--approve")
    assert path.read_bytes() == content
    roles = {row["job"].title: row for row in list_applications(settings)}
    assert roles["Engineer"]["application"].status.value == "no_response"
    assert roles["Engineer"]["followups"] == 1
    assert roles["Designer"]["application"].applied_at is None
    assert roles["Designer"]["quiet_days"] is None
    assert roles["Intern"]["application"].applied_at is None
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            entry = session.scalar(
                select(LegacyTrackerEntry).where(
                    LegacyTrackerEntry.application_id == roles["Designer"]["application"].id
                )
            )
            assert entry.fields["date"] == "2026-06"
            assert entry.fields["extra_column"] == "y"
    finally:
        engine.dispose()
    application, *_ = update_outcome(
        settings, roles["Designer"]["application"].id, applied_on=date(2026, 6, 4)
    )
    assert application.applied_at.date() == date(2026, 6, 4)
    run(settings, "workspace", "report", "--source", "database")
    assert "the jobsearch database" in (
        settings.workspace / "reports/application-dashboard.html"
    ).read_text(encoding="utf-8")


def test_exact_archive_is_idempotent_and_preferred_for_interview(local_pipeline):
    settings = local_pipeline
    path = settings.workspace / "job_search_tracker.csv"
    write_tracker(path, [["2026-11-02", "Example", "Engineer", "applied", "", "", ""]])
    run(settings, "outcome", "import-legacy", "--approve")
    row = list_applications(settings)[0]
    application_id = row["application"].id
    archive = settings.workspace / "documents/applications/example_engineer"
    archive.mkdir(parents=True)
    (archive / "job_posting.md").write_text("Build APIs and review tests.", encoding="utf-8")
    (archive / "cv_draft.txt").write_text("Older shared CV.", encoding="utf-8")
    cv = settings.workspace / "submitted.docx"
    doc = Document()
    doc.add_paragraph("Exact application CV content.")
    doc.save(cv)
    letter = settings.workspace / "submitted.txt"
    letter.write_text("Exact submitted cover letter.", encoding="utf-8")
    command = (
        "apply",
        "archive-submission",
        application_id,
        "--cv",
        cv.name,
        "--letter",
        letter.name,
    )
    assert "Preview:" in run(settings, *command)
    assert not (archive / "submitted").exists()
    assert "Archived:" in run(settings, *command, "--approve")
    copied_cv = archive / "submitted" / application_id / "cv.docx"
    assert copied_cv.read_bytes() == cv.read_bytes()
    assert "Already recorded:" in run(settings, *command, "--approve")
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            assert len(list(session.scalars(select(ApplicationDocument)))) == 2
            assert session.get(Application, application_id).applied_at.date() == date(2026, 11, 2)
    finally:
        engine.dispose()
    sources = _fetch_application_sources(settings, application_id)
    assert sources["cv"] == "Exact application CV content."
    assert sources["cover_letter"] == "Exact submitted cover letter."
    assert sources["document_provenance"] == dict.fromkeys(
        ("cv", "cover_letter"), "Confirmed submitted file, verified against its archived SHA-256"
    )
    copied_cv.write_bytes(b"tampered")
    with pytest.raises(JobSearchError, match="file hash"):
        _fetch_application_sources(settings, application_id)
