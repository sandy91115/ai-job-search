"""Preview and import the canonical CSV tracker without changing the source file."""

import csv
import hashlib
import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from jobsearch.core.config import Settings
from jobsearch.core.database import database_status, make_engine, session_factory
from jobsearch.core.exceptions import DatabaseError, JobSearchError
from jobsearch.models import (
    Application,
    ApplicationEvent,
    ApplicationStatus,
    Job,
    LegacyTrackerEntry,
)
from jobsearch.services.job_discovery import canonical_job_key, normalize_url
from jobsearch.services.profile_repository import latest_profile

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
FOLLOWUP = re.compile(r"\bfollowed up\s+(\d{4}-\d{2}-\d{2})\b", re.I)


@dataclass(frozen=True)
class LegacyRow:
    line: int
    fields: dict[str, str]
    status: ApplicationStatus
    recorded_on: date | None
    row_key: str

    @property
    def job_key(self) -> str:
        return canonical_job_key(self.fields["company"], self.fields["role"], "")


def _date(value: str) -> date | None:
    if not re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", value):
        return None
    try:
        return date(*map(int, re.split(r"[-/]", value)))
    except ValueError:
        return None


def _rows(path: Path) -> tuple[list[LegacyRow], list[str]]:
    rows = []
    issues = []
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise JobSearchError("Tracker CSV exceeds the 5 MB import limit.")
        stream = io.StringIO(data.decode("utf-8-sig"), newline="")
        reader = csv.DictReader(stream, strict=True)
        headers = [header.strip().lower() for header in reader.fieldnames or []]
        if (
            not {"company", "role", "status"} <= set(headers)
            or len(headers) != len(set(headers))
            or not all(headers)
        ):
            raise JobSearchError("Tracker CSV needs unique company, role, and status columns.")
        reader.fieldnames = headers
        for index, source in enumerate(reader, start=1):
            if index > MAX_ROWS:
                raise JobSearchError("Tracker CSV exceeds the 5,000 row import limit.")
            line = reader.line_num
            if None in source:
                issues.append(f"Line {line}: extra values. Check the CSV quoting.")
                continue
            fields = {key: value or "" for key, value in source.items()}
            if not any(value.strip() for value in fields.values()):
                continue
            company, role = fields["company"].strip(), fields["role"].strip()
            if not company or not role or len(company) > 300 or len(role) > 500:
                issues.append(f"Line {line}: company or role is missing or too long.")
                continue
            try:
                status = ApplicationStatus(fields["status"].strip().casefold().replace(" ", "_"))
            except ValueError:
                issues.append(f"Line {line}: unknown tracker status.")
                continue
            raw_date = fields.get("date", "").strip()
            recorded_on = _date(raw_date)
            period = recorded_on.isoformat() if recorded_on else raw_date.replace("/", "-")
            job_key = canonical_job_key(company, role, "")
            row_key = hashlib.sha256(f"{job_key}\0{period}".encode()).hexdigest()
            rows.append(LegacyRow(line, fields, status, recorded_on, row_key))
    except (OSError, UnicodeError, csv.Error):
        raise JobSearchError(
            "Could not read the tracker. Use a valid comma-separated UTF-8 CSV."
        ) from None
    return rows, issues


def _posting_url(fields: dict[str, str]) -> str:
    for name in ("url", "source"):
        value = fields.get(name, "").strip()
        if not value or len(value) > 2048 or any(char.isspace() for char in value):
            continue
        try:
            return normalize_url(value)
        except ValueError:
            pass
    return ""


def _when(value: date) -> datetime:
    return datetime.combine(value, datetime.min.time(), tzinfo=UTC)


def _new_application(row: LegacyRow, candidate_id: str, job_id: str) -> Application:
    return Application(
        id=str(uuid4()),
        candidate_id=candidate_id,
        job_id=job_id,
        status=row.status,
        applied_at=_when(row.recorded_on)
        if row.recorded_on and row.status != ApplicationStatus.DRAFTED
        else None,
        created_at=_when(row.recorded_on) if row.recorded_on else None,
        channel=(row.fields.get("channel", "").strip() or None),
        contact_person=(row.fields.get("contact_person", "").strip() or None),
    )


def _add_history(session, row: LegacyRow, application_id: str) -> None:
    notes = row.fields.get("notes", "").strip()
    session.add(
        ApplicationEvent(
            application_id=application_id,
            event_type="legacy_import",
            new_status=row.status.value,
            event_date=row.recorded_on or date.today(),
            note=notes[:4000],
        )
    )
    for day in sorted({_date(value) for value in FOLLOWUP.findall(notes)} - {None}):
        session.add(
            ApplicationEvent(
                application_id=application_id,
                event_type="followup_sent",
                event_date=day,
                note="Imported from the legacy tracker.",
            )
        )


def _match_application(row: LegacyRow, applications: list[Application]) -> list[Application]:
    if row.status == ApplicationStatus.DRAFTED:
        return [
            app
            for app in applications
            if app.status == ApplicationStatus.DRAFTED
            and (
                row.recorded_on is None
                or app.created_at
                and app.created_at.date() == row.recorded_on
            )
        ]
    return [
        app
        for app in applications
        if app.status != ApplicationStatus.DRAFTED
        and row.recorded_on is not None
        and app.applied_at
        and app.applied_at.date() == row.recorded_on
    ]


def import_legacy_tracker(settings: Settings, path: Path, *, approve: bool = False) -> dict:
    rows, issues = _rows(path)
    if database_status(settings).state != "current":
        raise JobSearchError("Run `jobsearch db upgrade` before importing the legacy tracker.")
    profile = latest_profile(settings)
    if profile is None:
        raise JobSearchError("Import and approve a candidate profile first.")
    candidate, _ = profile
    identities = Counter(row.row_key for row in rows)
    result = {"new": 0, "linked": 0, "seen": 0, "issues": issues}
    engine = make_engine(settings)
    try:
        with session_factory(engine).begin() as session:
            migrated = {
                entry.row_key: entry
                for entry in session.scalars(
                    select(LegacyTrackerEntry).where(
                        LegacyTrackerEntry.candidate_id == candidate.id
                    )
                )
            }
            jobs = {}
            urls = set()
            for job in session.scalars(select(Job)):
                if job.company:
                    jobs.setdefault(canonical_job_key(job.company, job.title, ""), job)
                if job.url:
                    urls.add(job.url)
            applications = defaultdict(list)
            for application in session.scalars(
                select(Application).where(Application.candidate_id == candidate.id)
            ):
                applications[application.job_id].append(application)

            for row in rows:
                previous = migrated.get(row.row_key)
                if previous is not None:
                    if previous.fields == row.fields:
                        result["seen"] += 1
                    else:
                        issues.append(f"Line {row.line}: already imported with different values.")
                    continue
                if identities[row.row_key] != 1:
                    issues.append(f"Line {row.line}: multiple rows share the same role and date.")
                    continue
                fields = row.fields
                if (
                    len(fields.get("channel", "").strip()) > 50
                    or len(fields.get("contact_person", "").strip()) > 200
                ):
                    issues.append(f"Line {row.line}: channel or contact person is too long.")
                    continue
                job = jobs.get(row.job_key)
                if job is None:
                    url = _posting_url(fields)
                    if url and url in urls:
                        issues.append(
                            f"Line {row.line}: posting URL belongs to another stored role."
                        )
                        continue
                    job = Job(
                        id=str(uuid4()),
                        canonical_key=row.job_key,
                        company=fields["company"].strip(),
                        title=fields["role"].strip(),
                        url=url,
                        source_portal="legacy",
                        deadline=_date(fields.get("deadline", "").strip()),
                    )
                    jobs[row.job_key] = job
                    if url:
                        urls.add(url)
                    if approve:
                        session.add(job)
                        session.flush()
                choices = _match_application(row, applications[job.id])
                if len(choices) > 1 or (
                    not choices and row.recorded_on is None and applications[job.id]
                ):
                    issues.append(
                        f"Line {row.line}: cannot match this row to one existing application."
                    )
                    continue
                if choices:
                    application = choices[0]
                    result["linked"] += 1
                else:
                    application = _new_application(row, candidate.id, job.id)
                    applications[job.id].append(application)
                    result["new"] += 1
                    if approve:
                        session.add(application)
                        session.flush()
                        _add_history(session, row, application.id)
                if approve:
                    session.add(
                        LegacyTrackerEntry(
                            candidate_id=candidate.id,
                            application_id=application.id,
                            row_key=row.row_key,
                            fields=fields,
                        )
                    )
    except SQLAlchemyError:
        raise DatabaseError(
            "Legacy tracker import failed. No tracker rows were committed."
        ) from None
    finally:
        engine.dispose()
    return result
