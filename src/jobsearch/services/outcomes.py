"""Database-backed application pipeline, append-only history and local outcome archives."""

import re
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import select

from jobsearch.core.config import Settings
from jobsearch.core.database import make_engine, session_factory
from jobsearch.core.exceptions import ConfigurationError, DatabaseError, JobSearchError
from jobsearch.models import (
    Application,
    ApplicationEvent,
    ApplicationStatus,
    Job,
    now,
)
from jobsearch.services.job_evaluator import _guard as guard_posting_text
from jobsearch.services.profile_repository import latest_profile

FINAL_STATUSES = {
    ApplicationStatus.HIRED,
    ApplicationStatus.REJECTED,
    ApplicationStatus.NO_RESPONSE,
    ApplicationStatus.OFFER_DECLINED,
    ApplicationStatus.WITHDRAWN,
}
ARCHIVE_STATUS = {
    ApplicationStatus.DRAFTED: "in_progress",
    ApplicationStatus.APPLIED: "in_progress",
    ApplicationStatus.INTERVIEW: "in_progress",
    ApplicationStatus.OFFER: "in_progress",
    ApplicationStatus.HIRED: "hired",
    ApplicationStatus.REJECTED: "rejected",
    ApplicationStatus.NO_RESPONSE: "no_response",
    ApplicationStatus.OFFER_DECLINED: "offer_declined",
    ApplicationStatus.WITHDRAWN: "withdrawn",
}
STAGES = {
    "phone_screen": "Phone screen",
    "technical_interview": "Technical interview",
    "case_interview": "Case interview",
    "final_round": "Final round",
    "offer_received": "Offer received",
}


def _events(session, application_id: str) -> list[ApplicationEvent]:
    return list(
        session.scalars(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == application_id)
            .order_by(ApplicationEvent.event_date, ApplicationEvent.created_at)
        )
    )


def _slug(value: str) -> str:
    text = "_".join(value.casefold().split())
    text = "".join(char for char in text if char.isalnum() or char == "_")
    return re.sub(r"_+", "_", text).strip("_")


def _archive_dir(settings: Settings, job: Job) -> Path:
    slug = f"{_slug(job.company)}_{_slug(job.title)}".strip("_")
    if not slug:
        raise ConfigurationError("Job company or title is required to name its archive folder.")
    root = (settings.workspace / "documents" / "applications").resolve()
    folder = (root / slug).resolve()
    if not folder.is_relative_to(root):
        raise ConfigurationError(
            "Application archive path must stay inside documents/applications."
        )
    return folder


def _write_archive(
    settings: Settings, app: Application, job: Job, events: list[ApplicationEvent]
) -> list[str]:
    folder = _archive_dir(settings, job)
    folder.mkdir(parents=True, exist_ok=True)
    changed: list[str] = []
    posting_path = folder / "job_posting.md"
    if job.posting_text and not posting_path.exists():
        cleaned_posting, guard_verdict = guard_posting_text(settings, job.posting_text)
        posting_path.write_text(
            f"# {job.title} at {job.company}\n\n{cleaned_posting}\n\n"
            f"## posting_guard\n\n**Verdict:** {guard_verdict}\n",
            encoding="utf-8",
        )
        changed.append("job_posting.md")

    outcome_path = folder / "outcome.md"
    if outcome_path.exists():
        content = outcome_path.read_text(encoding="utf-8")
    else:
        content = (
            f"# Outcome: {job.company} - {job.title}\n\n"
            "**Status:** in_progress\n\n"
            "## Interview stages reached\n"
            + "".join(f"- [ ] {label}\n" for label in STAGES.values())
            + "\n## Notes\n"
        )
    archive_status = ARCHIVE_STATUS[app.status]
    status_pattern = re.compile(r"(?m)^\*\*Status:\*\*.*$")
    if status_pattern.search(content):
        content = status_pattern.sub(f"**Status:** {archive_status}", content, count=1)
    else:
        content = content.rstrip() + f"\n\n**Status:** {archive_status}\n"
    resolved_pattern = re.compile(r"(?m)^\*\*Date resolved:\*\*.*\n?")
    content = resolved_pattern.sub("", content)
    if app.status in FINAL_STATUSES:
        resolved_event = next(
            (
                event
                for event in reversed(events)
                if event.event_type in {"status_change", "stale_resolution"}
                and event.new_status == app.status.value
            ),
            None,
        )
        resolved_date = resolved_event.event_date if resolved_event else date.today()
        status_match = status_pattern.search(content)
        insert_at = status_match.end() if status_match else 0
        content = (
            content[:insert_at]
            + f"\n\n**Date resolved:** {resolved_date.isoformat()}"
            + content[insert_at:]
        )

    for stage_key, label in STAGES.items():
        stage_events = [
            event
            for event in events
            if event.stage == stage_key and event.event_type == "stage_completed"
        ]
        if not stage_events:
            continue
        stage_date = stage_events[0].event_date.isoformat()
        unchecked = f"- [ ] {label}"
        checked = f"- [x] {label} ({stage_date})"
        if unchecked in content:
            content = content.replace(unchecked, checked, 1)
        elif f"- [x] {label}" not in content:
            notes_heading = "\n## Notes"
            if notes_heading in content:
                content = content.replace(
                    notes_heading,
                    f"\n- [x] {label} ({stage_date})\n{notes_heading}",
                    1,
                )
            else:
                content = content.rstrip() + f"\n- [x] {label} ({stage_date})\n"
        elif f"- [x] {label} ({stage_date})" not in content:
            content = re.sub(rf"(?m)^- \[x\] {re.escape(label)}.*$", checked, content, count=1)

    for event in events:
        if not event.note:
            continue
        if event.event_type == "followup_sent":
            prefix = "Follow-up sent"
        elif event.event_type == "feedback":
            prefix = "Feedback"
        elif event.event_type == "stale_resolution":
            prefix = "Stale resolution"
        else:
            prefix = "Update"
        line = f"- {prefix} ({event.event_date.isoformat()}): {event.note.strip()}"
        if line not in content:
            content = content.rstrip() + "\n" + line + "\n"
    outcome_path.write_text(content.rstrip() + "\n", encoding="utf-8")
    changed.append("outcome.md")
    return changed


def track_job(
    settings: Settings,
    job_id: str,
    *,
    status: str = "drafted",
    applied_on: date | None = None,
    channel: str | None = None,
    contact_person: str | None = None,
) -> tuple[Application, Job, bool]:
    try:
        parsed_status = ApplicationStatus(status)
    except ValueError:
        raise JobSearchError("Initial status must be drafted or applied.") from None
    if parsed_status not in {ApplicationStatus.DRAFTED, ApplicationStatus.APPLIED}:
        raise JobSearchError("New applications must start as drafted or applied.")
    if parsed_status == ApplicationStatus.APPLIED and applied_on is None:
        raise JobSearchError("Provide --applied-on when tracking a submitted application.")
    if parsed_status == ApplicationStatus.DRAFTED and applied_on is not None:
        raise JobSearchError("A drafted application does not have a submission date.")
    if channel and len(channel) > 50:
        raise JobSearchError("Channel cannot exceed 50 characters.")
    if contact_person and len(contact_person) > 200:
        raise JobSearchError("Contact person cannot exceed 200 characters.")
    profile = latest_profile(settings)
    if profile is None:
        raise DatabaseError("Import and approve a candidate profile before tracking applications.")
    candidate, _ = profile
    engine = make_engine(settings)
    try:
        with session_factory(engine).begin() as session:
            job = session.get(Job, job_id)
            if job is None:
                job = session.scalar(select(Job).where(Job.url == job_id))
            if job is None:
                raise JobSearchError("Job not found. Use its stored job ID or exact URL.")
            existing = session.scalar(
                select(Application)
                .where(
                    Application.candidate_id == candidate.id,
                    Application.job_id == job.id,
                )
                .order_by(Application.created_at.desc())
            )
            if existing and existing.status not in FINAL_STATUSES:
                session.expunge(existing)
                session.expunge(job)
                return existing, job, False
            applied_at = (
                datetime.combine(applied_on, datetime.min.time(), tzinfo=UTC)
                if applied_on
                else None
            )
            application = Application(
                candidate_id=candidate.id,
                job_id=job.id,
                status=parsed_status,
                applied_at=applied_at,
                channel=channel.strip() if channel else None,
                contact_person=contact_person.strip() if contact_person else None,
                created_at=now(),
            )
            session.add(application)
            session.flush()
            session.add(
                ApplicationEvent(
                    application_id=application.id,
                    event_type="tracked",
                    new_status=parsed_status.value,
                    event_date=applied_on or date.today(),
                    note="",
                )
            )
            session.flush()
            session.expunge(application)
            session.expunge(job)
            return application, job, True
    except JobSearchError:
        raise
    except Exception:
        raise DatabaseError("Application could not be tracked.") from None
    finally:
        engine.dispose()


def list_applications(settings: Settings) -> list[dict]:
    profile = latest_profile(settings)
    if profile is None:
        return []
    candidate, _ = profile
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            records = []
            rows = session.execute(
                select(Application, Job)
                .join(Job, Application.job_id == Job.id)
                .where(Application.candidate_id == candidate.id)
                .order_by(Application.created_at.desc())
            ).all()
            today = date.today()
            for application, job in rows:
                events = _events(session, application.id)
                activity = [
                    event.event_date
                    for event in events
                    if event.event_type
                    not in {"stage_scheduled", "legacy_import", "submission_archived"}
                ]
                if application.applied_at:
                    activity.append(application.applied_at.date())
                latest_activity = max(activity) if activity else None
                quiet_days = (
                    (today - latest_activity).days
                    if latest_activity and application.status != ApplicationStatus.DRAFTED
                    else None
                )
                records.append(
                    {
                        "application": application,
                        "job": job,
                        "events": events,
                        "quiet_days": quiet_days,
                        "followups": sum(e.event_type == "followup_sent" for e in events),
                    }
                )
            return records
    except Exception:
        raise DatabaseError("Applications could not be loaded.") from None
    finally:
        engine.dispose()


def update_outcome(
    settings: Settings,
    application_id: str,
    *,
    status: str | None = None,
    applied_on: date | None = None,
    stage: str | None = None,
    stage_state: str = "completed",
    scheduled_at: datetime | None = None,
    note: str = "",
    event_date: date | None = None,
    event_type: str = "update",
) -> tuple[Application, Job, list[ApplicationEvent], list[str]]:
    note = " ".join(note.split())
    if len(note) > 4000:
        raise JobSearchError("Outcome note cannot exceed 4,000 characters.")
    if stage and stage not in STAGES:
        raise JobSearchError("Unknown interview stage. Use the listed canonical stage names.")
    if stage_state not in {"scheduled", "completed"}:
        raise JobSearchError("Stage state must be scheduled or completed.")
    if stage and stage_state == "scheduled" and scheduled_at is None:
        raise JobSearchError("Provide --scheduled-at when scheduling an interview stage.")
    if scheduled_at and (not stage or stage_state != "scheduled"):
        raise JobSearchError("--scheduled-at requires a stage with --stage-state scheduled.")
    if not status and not stage and not note and applied_on is None:
        raise JobSearchError("Provide a status, interview stage, or note to record.")
    if scheduled_at and (scheduled_at.tzinfo is None or scheduled_at.utcoffset() is None):
        raise JobSearchError("Scheduled time must include a timezone offset.")
    parsed_status = None
    if status:
        try:
            parsed_status = ApplicationStatus(status)
        except ValueError:
            raise JobSearchError(
                "Unknown application status. Use the canonical status values."
            ) from None
    engine = make_engine(settings)
    saved_id = application_id
    try:
        factory = session_factory(engine)
        factory.configure(expire_on_commit=False)
        with factory.begin() as session:
            application = session.get(Application, application_id)
            if application is None:
                raise JobSearchError("Application ID not found. Run `jobsearch outcome list`.")
            job = session.get(Job, application.job_id)
            if job is None:
                raise DatabaseError("The tracked job record is missing.")
            old_status = application.status
            if parsed_status and old_status in FINAL_STATUSES and parsed_status != old_status:
                raise JobSearchError("A final application status cannot be reopened or changed.")
            if (
                parsed_status or old_status
            ) == ApplicationStatus.DRAFTED and applied_on is not None:
                raise JobSearchError("A drafted application does not have a submission date.")
            if (
                old_status != ApplicationStatus.DRAFTED
                and parsed_status == ApplicationStatus.DRAFTED
            ):
                raise JobSearchError("A submitted application cannot be changed back to drafted.")
            if (
                applied_on
                and application.applied_at
                and application.applied_at.date() != applied_on
            ):
                raise JobSearchError(
                    "This application already has a different recorded submission date."
                )
            if (
                applied_on
                and old_status != ApplicationStatus.DRAFTED
                and application.applied_at is None
            ):
                application.applied_at = datetime.combine(
                    applied_on, datetime.min.time(), tzinfo=UTC
                )
                session.add(
                    ApplicationEvent(
                        application_id=application.id,
                        event_type="submission_date_recorded",
                        event_date=applied_on,
                        note="Recorded the confirmed submission date.",
                    )
                )
            if parsed_status and parsed_status != old_status:
                if (
                    old_status == ApplicationStatus.DRAFTED
                    and parsed_status != ApplicationStatus.DRAFTED
                ):
                    if applied_on is None:
                        raise JobSearchError(
                            "Provide --applied-on when moving a drafted application "
                            "to a submitted status."
                        )
                    application.applied_at = datetime.combine(
                        applied_on, datetime.min.time(), tzinfo=UTC
                    )
                application.status = parsed_status
                session.add(
                    ApplicationEvent(
                        application_id=application.id,
                        event_type=(
                            event_type if event_type == "stale_resolution" else "status_change"
                        ),
                        old_status=old_status.value,
                        new_status=parsed_status.value,
                        event_date=event_date or date.today(),
                        note=note,
                    )
                )
            if stage:
                existing = session.scalar(
                    select(ApplicationEvent).where(
                        ApplicationEvent.application_id == application.id,
                        ApplicationEvent.stage == stage,
                        ApplicationEvent.event_type == f"stage_{stage_state}",
                    )
                )
                if existing is None:
                    session.add(
                        ApplicationEvent(
                            application_id=application.id,
                            event_type=f"stage_{stage_state}",
                            stage=stage,
                            scheduled_at=scheduled_at,
                            event_date=event_date
                            or (scheduled_at.date() if scheduled_at else date.today()),
                            note=note,
                        )
                    )
            elif (note or event_type == "followup_sent") and (
                not parsed_status or parsed_status == old_status
            ):
                session.add(
                    ApplicationEvent(
                        application_id=application.id,
                        event_type=event_type,
                        event_date=event_date or date.today(),
                        note=note,
                    )
                )
            session.flush()
        with session_factory(engine)() as session:
            application = session.get(Application, saved_id)
            job = session.get(Job, application.job_id)
            events = _events(session, application.id)
            session.expunge(application)
            session.expunge(job)
            for event in events:
                session.expunge(event)
        archive_files = _write_archive(settings, application, job, events)
        return application, job, events, archive_files
    except JobSearchError:
        raise
    except (OSError, UnicodeError):
        raise JobSearchError(
            "Application status saved, but the local archive could not be updated."
        ) from None
    except Exception:
        raise DatabaseError("Application outcome could not be saved.") from None
    finally:
        engine.dispose()


def followup_candidates(settings: Settings, *, days: int = 10, stale: bool = False) -> list[dict]:
    if days < 1 or days > 3650:
        raise JobSearchError("Days must be between 1 and 3,650.")
    return [
        row
        for row in list_applications(settings)
        if row["application"].status not in FINAL_STATUSES
        and row["application"].status != ApplicationStatus.DRAFTED
        and row["quiet_days"] is not None
        and row["quiet_days"] >= days
        and row["followups"] < (2 if not stale else 999)
        and (
            not stale
            or row["application"].status in {ApplicationStatus.APPLIED, ApplicationStatus.INTERVIEW}
        )
    ]


def log_followup(settings: Settings, application_id: str, *, note: str = ""):
    rows = list_applications(settings)
    match = next((r for r in rows if r["application"].id == application_id), None)
    if match is None:
        raise JobSearchError("Application ID not found. Run `jobsearch outcome list`.")
    if match["application"].status in FINAL_STATUSES | {ApplicationStatus.DRAFTED}:
        raise JobSearchError("Follow-ups are only logged for submitted open applications.")
    if match["followups"] >= 2:
        raise JobSearchError("This application already has two follow-ups; do not send a third.")
    application, job, events, _files = update_outcome(
        settings,
        application_id,
        note=note,
        event_type="followup_sent",
        event_date=date.today(),
    )
    engine = make_engine(settings)
    try:
        with session_factory(engine).begin() as session:
            current = session.get(Application, application_id)
            current.followup_at = now()
    finally:
        engine.dispose()
    return application, job, events
