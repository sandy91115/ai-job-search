"""Read-only Gmail signal discovery and one-way Notion pipeline publishing."""

import base64
import json
import re
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import select

from jobsearch.core.config import Settings
from jobsearch.core.database import make_engine, session_factory
from jobsearch.core.exceptions import (
    ConfigurationError,
    DatabaseError,
    IntegrationError,
    JobSearchError,
)
from jobsearch.models import (
    Application,
    ApplicationDocument,
    Job,
    JobEvaluation,
)
from jobsearch.services.outcomes import FINAL_STATUSES, update_outcome

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2026-03-11"
ATS_DOMAINS = (
    "greenhouse.io",
    "lever.co",
    "myworkday.com",
    "ashbyhq.com",
    "smartrecruiters.com",
    "icims.com",
    "bamboohr.com",
)
FINAL_NOTION = {"hired", "rejected", "no_response", "offer_declined", "withdrawn"}


def _state_path(settings: Settings, name: str) -> Path:
    return settings.data_dir / name


def _read_state(path: Path, default: dict) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else default.copy()
    except FileNotFoundError:
        return default.copy()
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ConfigurationError(f"Cannot safely read private sync state: {path.name}.") from None


def _write_state(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def _gmail_token(settings: Settings, client: httpx.Client) -> str:
    if settings.gmail_access_token:
        return settings.gmail_access_token.get_secret_value()
    required = (
        settings.gmail_refresh_token,
        settings.gmail_client_id,
        settings.gmail_client_secret,
    )
    if not all(required):
        raise ConfigurationError(
            "Gmail sync is optional. Configure JOBSEARCH_GMAIL_ACCESS_TOKEN or the Gmail "
            "refresh token/client ID/client secret environment variables."
        )
    try:
        response = client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": settings.gmail_refresh_token.get_secret_value(),
                "client_id": settings.gmail_client_id.get_secret_value(),
                "client_secret": settings.gmail_client_secret.get_secret_value(),
            },
        )
    except httpx.RequestError:
        raise IntegrationError("Google OAuth could not be reached. Check network access.") from None
    if response.is_error:
        raise IntegrationError("Gmail OAuth token refresh failed; reconnect Gmail credentials.")
    try:
        return response.json()["access_token"]
    except (ValueError, KeyError, TypeError):
        raise IntegrationError("Google OAuth returned an invalid access-token response.") from None


def _gmail_request(client: httpx.Client, token: str, method: str, path: str, **kwargs):
    try:
        response = client.request(
            method,
            f"{GMAIL_API}{path}",
            headers={"Authorization": f"Bearer {token}"},
            **kwargs,
        )
    except httpx.RequestError:
        raise IntegrationError(
            "Gmail could not be reached. Check network access and retry."
        ) from None
    if response.status_code == 401:
        raise IntegrationError("Gmail access token expired; refresh the configured credentials.")
    if response.status_code == 429 or response.status_code >= 500:
        time.sleep(1)
        try:
            response = client.request(
                method,
                f"{GMAIL_API}{path}",
                headers={"Authorization": f"Bearer {token}"},
                **kwargs,
            )
        except httpx.RequestError:
            raise IntegrationError(
                "Gmail could not be reached. Check network access and retry."
            ) from None
    if response.is_error:
        raise IntegrationError(f"Gmail API request failed (HTTP {response.status_code}).")
    return response.json()


def _company_key(value: str) -> str:
    value = value.casefold()
    value = re.sub(r"\b(incorporated|inc|llc|ltd|limited|a/s|corp|corporation|group)\b", " ", value)
    return "".join(char for char in value if char.isalnum())


def _company_matches(company: str, message_text: str) -> bool:
    without_suffix = re.sub(
        r"\b(incorporated|inc|llc|ltd|limited|a/s|corp|corporation|group)\b",
        " ",
        company,
        flags=re.IGNORECASE,
    )
    words = re.findall(r"[a-z0-9]+", without_suffix.casefold())
    if not words:
        return False
    pattern = r"(?<![a-z0-9])" + r"[\W_]+".join(map(re.escape, words)) + r"(?![a-z0-9])"
    return re.search(pattern, message_text, flags=re.IGNORECASE) is not None


def _decode_part(payload: dict) -> str:
    chunks = []
    body = payload.get("body", {}).get("data")
    if body:
        try:
            chunks.append(base64.urlsafe_b64decode(body + "==").decode("utf-8", "replace"))
        except (ValueError, TypeError):
            pass
    for child in payload.get("parts", []):
        if child.get("mimeType") in {"text/plain", "text/html"}:
            chunks.append(_decode_part(child))
        else:
            chunks.append(_decode_part(child))
    return "\n".join(chunks)


def _message_date(message: dict) -> date:
    try:
        millis = int(message.get("internalDate", "0"))
        return datetime.fromtimestamp(millis / 1000, tz=UTC).date()
    except (ValueError, TypeError, OSError):
        headers = {
            h.get("name", "").casefold(): h.get("value", "")
            for h in message.get("payload", {}).get("headers", [])
        }
        try:
            parsed = parsedate_to_datetime(headers.get("date", ""))
            return (parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed).date()
        except (TypeError, ValueError, OverflowError):
            return date.today()


def _signal(subject: str, first_lines: str) -> tuple[str, str | None, str | None] | None:
    text = f"{subject}\n{first_lines[:1600]}".casefold()
    if re.search(r"(pleased to offer|extend you an offer|offer letter|formal offer)", text):
        return "offer", "offer", None
    if re.search(
        r"(moving forward with other candidates|not selected|unable to proceed|"
        r"decided not to continue|will not be moving forward)",
        text,
    ):
        return "rejection", "rejected", None
    stage = None
    for pattern, value in (
        (r"(phone screen|screening call|recruiter call)", "phone_screen"),
        (r"(technical interview|technical round|coding interview)", "technical_interview"),
        (r"(case interview|case study interview)", "case_interview"),
        (r"(final round|final interview|onsite interview)", "final_round"),
    ):
        if re.search(pattern, text):
            stage = value
            break
    if stage or re.search(
        r"(schedule a call|interview invite|interview invitation|next round|"
        r"interview availability)",
        text,
    ):
        return "interview invite", "interview", stage
    if re.search(
        r"(online assessment|coding challenge|complete your assessment|hackerrank|codility)", text
    ):
        return "assessment", "interview", None
    if re.search(
        r"(we('ve| have) received your application|application has been received|"
        r"thank you for applying)",
        text,
    ):
        return "application acknowledgement", "applied", None
    return None


def _open_applications(settings: Settings) -> list[dict]:
    from jobsearch.services.profile_repository import latest_profile

    profile = latest_profile(settings)
    if profile is None:
        raise DatabaseError("Import an approved candidate profile before Gmail sync.")
    candidate, _ = profile
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            return [
                {
                    "application_id": app.id,
                    "status": app.status.value,
                    "company": job.company,
                    "role": job.title,
                    "job_id": job.id,
                }
                for app, job in session.execute(
                    select(Application, Job)
                    .join(Job, Application.job_id == Job.id)
                    .where(Application.candidate_id == candidate.id)
                    .order_by(Application.created_at.desc())
                ).all()
                if app.status not in FINAL_STATUSES
            ]
    except Exception as error:
        if isinstance(error, DatabaseError):
            raise
        raise DatabaseError("Open applications could not be loaded for Gmail sync.") from None
    finally:
        engine.dispose()


def scan_gmail(
    settings: Settings, *, since: date | None = None, company: str | None = None
) -> dict:
    applications = _open_applications(settings)
    if company:
        applications = [
            a for a in applications if _company_key(company) == _company_key(a["company"])
        ]
        if not applications:
            raise JobSearchError("No open tracked application matches that company.")
    if not applications:
        return {"messages_scanned": 0, "proposals": [], "unmatched": [], "conflicts": []}
    path = _state_path(settings, "gmail_sync/state.json")
    state = _read_state(path, {"last_sync": None, "processed_message_ids": [], "proposals": []})
    processed = set(state.get("processed_message_ids", []))
    try:
        last_sync = date.fromisoformat(state["last_sync"]) if state.get("last_sync") else None
    except (ValueError, TypeError):
        last_sync = None
    since = since or last_sync or date.today() - timedelta(days=30)
    names = sorted({a["company"] for a in applications})
    safe_names = [re.sub(r"[^\w .&'-]", "", name).strip() for name in names]
    safe_names = [name for name in safe_names if name]
    company_query = "{" + " ".join('"' + name + '"' for name in safe_names) + "}"
    ats_query = "{" + " ".join("from:" + domain for domain in ATS_DOMAINS) + "}"
    query = (
        f"after:{since.strftime('%Y/%m/%d')} -in:sent -in:drafts ({company_query} OR {ats_query})"
    )
    proposals = state.setdefault("proposals", [])
    existing_ids = {p.get("message_id") for p in proposals}
    unmatched = []
    conflicts = []
    scanned = 0
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        token = _gmail_token(settings, client)
        page_token = None
        ids = []
        for _ in range(5):
            params = {"q": query, "maxResults": 100}
            if page_token:
                params["pageToken"] = page_token
            result = _gmail_request(
                client,
                token,
                "GET",
                "/messages",
                params=params,
            )
            ids.extend(item["id"] for item in result.get("messages", []))
            page_token = result.get("nextPageToken")
            if not page_token or len(ids) >= 500:
                break
        for message_id in dict.fromkeys(ids[:500]):
            if message_id in processed or message_id in existing_ids:
                continue
            message = _gmail_request(
                client, token, "GET", f"/messages/{quote(message_id)}", params={"format": "full"}
            )
            scanned += 1
            headers = {
                h.get("name", "").casefold(): h.get("value", "")
                for h in message.get("payload", {}).get("headers", [])
            }
            subject = headers.get("subject", "")[:500]
            sender = headers.get("from", "")[:500]
            body = _decode_part(message.get("payload", {}))
            hit = _signal(subject, body[:2000])
            if not hit:
                processed.add(message_id)
                continue
            sender_and_signal = f"{sender}\n{subject}\n{body[:1600]}".casefold()
            matches = [a for a in applications if _company_matches(a["company"], sender_and_signal)]
            if len(matches) != 1:
                unmatched.append(
                    {
                        "subject": subject,
                        "sender": sender,
                        "reason": "no confident company match"
                        if not matches
                        else "multiple tracked companies match",
                    }
                )
                processed.add(message_id)
                continue
            application = matches[0]
            signal, new_status, stage = hit
            current_status = application["status"]
            conflict = (
                current_status in FINAL_STATUSES
                or (current_status == "offer" and new_status != "offer")
                or (current_status == "interview" and new_status == "applied")
            )
            if conflict:
                conflicts.append(
                    {
                        "company": application["company"],
                        "role": application["role"],
                        "signal": signal,
                        "subject": subject,
                    }
                )
                processed.add(message_id)
                continue
            if new_status == "applied" and application["status"] != "drafted":
                processed.add(message_id)
                continue
            if message_id not in existing_ids:
                proposal = {
                    "proposal_id": str(uuid.uuid4())[:8],
                    "message_id": message_id,
                    "application_id": application["application_id"],
                    "company": application["company"],
                    "role": application["role"],
                    "current_status": application["status"],
                    "new_status": new_status,
                    "signal": signal,
                    "stage": stage,
                    "event_date": _message_date(message).isoformat(),
                    "subject": subject,
                    "sender": sender,
                    "state": "pending",
                }
                proposals.append(proposal)
                existing_ids.add(message_id)
    state["processed_message_ids"] = sorted(processed)
    state["last_scan"] = date.today().isoformat()
    _write_state(path, state)
    return {
        "messages_scanned": scanned,
        "proposals": [p for p in proposals if p.get("state") == "pending"],
        "unmatched": unmatched,
        "conflicts": conflicts,
    }


def decide_gmail_proposals(
    settings: Settings,
    proposal_ids: list[str],
    *,
    approve: bool,
    applied_on: date | None = None,
) -> list[dict]:
    if not proposal_ids:
        raise JobSearchError("Specify one or more proposal IDs from `gmail proposals`.")
    if len(proposal_ids) != len(set(proposal_ids)):
        raise JobSearchError("Do not repeat a proposal ID.")
    path = _state_path(settings, "gmail_sync/state.json")
    state = _read_state(path, {"last_sync": None, "processed_message_ids": [], "proposals": []})
    proposals = state.get("proposals", [])
    selected = [
        p for p in proposals if p.get("proposal_id") in proposal_ids and p.get("state") == "pending"
    ]
    if len(selected) != len(set(proposal_ids)):
        raise JobSearchError("A proposal ID is missing, already handled, or duplicated.")
    if approve and len({proposal["application_id"] for proposal in selected}) != len(selected):
        raise JobSearchError("Approve at most one proposal per application at a time.")
    draft_updates = [
        p for p in selected if p["current_status"] == "drafted" and p["new_status"] != "drafted"
    ]
    if approve and draft_updates and applied_on is None:
        raise JobSearchError(
            "A drafted application needs its actual submission date. Rerun with "
            "--applied-on YYYY-MM-DD after checking the email date."
        )
    if applied_on and (len(selected) != 1 or len(draft_updates) != 1):
        raise JobSearchError("--applied-on can only be used for one drafted-application proposal.")
    current = (
        {a["application_id"]: a["status"] for a in _open_applications(settings)} if approve else {}
    )
    for proposal in selected:
        if approve and current.get(proposal["application_id"]) != proposal["current_status"]:
            raise JobSearchError(
                f"Application status changed since proposal {proposal['proposal_id']} was created. "
                "Rescan Gmail before applying any selected proposals."
            )
    results = []
    for proposal in selected:
        if approve:
            note_subject = re.sub(r'[,"\r\n]', "", proposal["subject"])
            note = f"Gmail sync: {proposal['signal']} ({note_subject}) from {proposal['sender']}"
            update_outcome(
                settings,
                proposal["application_id"],
                status=proposal["new_status"],
                applied_on=applied_on,
                event_date=date.fromisoformat(proposal["event_date"]),
                note=note,
            )
            proposal["state"] = "approved"
        else:
            proposal["state"] = "skipped"
        state.setdefault("processed_message_ids", []).append(proposal["message_id"])
        results.append(
            {
                "proposal_id": proposal["proposal_id"],
                "state": proposal["state"],
                "company": proposal["company"],
                "role": proposal["role"],
                "status": proposal["new_status"],
            }
        )
        _write_state(path, state)
    state["processed_message_ids"] = sorted(set(state["processed_message_ids"]))
    state["last_sync"] = date.today().isoformat()
    _write_state(path, state)
    return results


def pending_gmail_proposals(settings: Settings) -> list[dict]:
    state = _read_state(_state_path(settings, "gmail_sync/state.json"), {"proposals": []})
    return [
        proposal for proposal in state.get("proposals", []) if proposal.get("state") == "pending"
    ]


class NotionClient:
    def __init__(self, settings: Settings):
        if not settings.notion_token:
            raise ConfigurationError("Notion sync is optional. Set JOBSEARCH_NOTION_TOKEN first.")
        self.client = httpx.Client(
            base_url=NOTION_API,
            timeout=30,
            headers={
                "Authorization": f"Bearer {settings.notion_token.get_secret_value()}",
                "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json",
            },
        )

    def request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        params: dict | None = None,
    ) -> dict:
        try:
            response = self.client.request(method, path, json=payload, params=params)
            if response.status_code == 429:
                delay = response.headers.get("Retry-After", "1")
                time.sleep(min(int(delay), 10) if delay.isascii() and delay.isdecimal() else 1)
                response = self.client.request(method, path, json=payload, params=params)
        except httpx.RequestError:
            raise IntegrationError(
                "Notion could not be reached. Check network access and retry."
            ) from None
        if response.is_error:
            if response.status_code == 401:
                raise IntegrationError(
                    "Notion token is invalid or expired; update the integration token."
                )
            raise IntegrationError(f"Notion API request failed (HTTP {response.status_code}).")
        return response.json()

    def close(self):
        self.client.close()


def _notion_schema() -> dict:
    return {
        "Name": {"title": {}},
        "Company": {"rich_text": {}},
        "Score": {"number": {"format": "number"}},
        "Verdict": {
            "select": {
                "options": [
                    {"name": name}
                    for name in ("Strong Fit", "Good Fit", "Moderate Fit", "Weak Fit", "Poor Fit")
                ]
            }
        },
        "Status": {
            "select": {
                "options": [
                    {"name": name}
                    for name in (
                        "ranked",
                        "drafted",
                        "applied",
                        "interview",
                        "offer",
                        "hired",
                        "rejected",
                        "no_response",
                        "offer_declined",
                        "withdrawn",
                        "expired",
                    )
                ]
            }
        },
        "Fit": {"select": {"options": [{"name": name} for name in ("high", "medium", "low")]}},
        "Deadline": {"date": {}},
        "First seen": {"date": {}},
        "Ranked": {"date": {}},
        "Applied on": {"date": {}},
        "Channel": {
            "select": {
                "options": [{"name": name} for name in ("portal", "email", "referral", "other")]
            }
        },
        "CV file": {"rich_text": {}},
        "Cover letter": {"rich_text": {}},
        "URL": {"url": {}},
        "Key": {"rich_text": {}},
    }


def _notion_rich(value: str | None) -> dict:
    return {"rich_text": [{"text": {"content": value[:2000]}}] if value else []}


def _notion_date(value) -> dict:
    return {"date": {"start": value.isoformat()} if value else None}


def _notion_properties(item: dict) -> dict:
    values = {
        "Name": {"title": [{"text": {"content": f"{item['role']} — {item['company']}"[:2000]}}]},
        "Company": _notion_rich(item["company"]),
        "Score": {"number": item["score"]},
        "Verdict": {"select": {"name": item["verdict"]} if item["verdict"] else None},
        "Status": {"select": {"name": item["status"]}},
        "Fit": {
            "select": {"name": item["fit"]} if item["fit"] in {"high", "medium", "low"} else None
        },
        "Deadline": _notion_date(item["deadline"]),
        "First seen": _notion_date(item["first_seen"]),
        "Ranked": _notion_date(item["ranked"]),
        "Applied on": _notion_date(item["applied_on"]),
        "Channel": {"select": {"name": item["channel"]} if item["channel"] else None},
        "CV file": _notion_rich(item["cv_file"]),
        "Cover letter": _notion_rich(item["cover_letter_file"]),
        "URL": {"url": item["url"] or None},
        "Key": _notion_rich(item["key"]),
    }
    return values


def _notion_text(parts: list[dict]) -> str:
    return "".join(
        part.get("plain_text", part.get("text", {}).get("content", "")) for part in parts
    )


def _notion_property_value(kind: str, value):
    if kind in {"title", "rich_text"}:
        return _notion_text(value or [])
    if kind == "select":
        return (value or {}).get("name")
    if kind == "date":
        return ((value or {}).get("start"), (value or {}).get("end"))
    return value


def _notion_changes(current: dict, desired: dict) -> dict:
    changes = {}
    for name, value in desired.items():
        kind, proposed = next(iter(value.items()))
        if name not in current or _notion_property_value(
            kind, current[name].get(kind)
        ) != _notion_property_value(kind, proposed):
            changes[name] = value
    return changes


def _notion_query(client: NotionClient, data_source_id: str, filter_value: dict) -> list[dict]:
    results = []
    cursor = None
    for _ in range(20):
        payload = {"filter": filter_value, "page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor
        page = client.request("POST", f"/data_sources/{data_source_id}/query", payload)
        results.extend(page.get("results", []))
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            return results
    raise IntegrationError("Notion lookup exceeded the safe pagination limit.")


def _notion_find_database(
    client: NotionClient, target_id: str | None, preferred_source_id: str | None = None
) -> tuple[dict | None, str | None]:
    if target_id:
        database = client.request("GET", f"/databases/{quote(target_id)}")
        sources = database.get("data_sources", [])
        source_id = next(
            (source["id"] for source in sources if source.get("id") == preferred_source_id),
            sources[0].get("id") if sources else None,
        )
        return database, source_id
    result = client.request(
        "POST",
        "/search",
        {
            "query": "Job Search Pipeline",
            "filter": {"property": "object", "value": "database"},
            "page_size": 100,
        },
    )
    for database in result.get("results", []):
        title = "".join(p.get("plain_text", "") for p in database.get("title", []))
        if title.casefold() == "job search pipeline":
            sources = database.get("data_sources", [])
            source_id = next(
                (source["id"] for source in sources if source.get("id") == preferred_source_id),
                sources[0].get("id") if sources else None,
            )
            return database, source_id
    return None, None


def _notion_create_database(client: NotionClient, parent_page_id: str) -> tuple[dict, str]:
    database = client.request(
        "POST",
        "/databases",
        {
            "parent": {"type": "page_id", "page_id": parent_page_id},
            "title": [{"text": {"content": "Job Search Pipeline"}}],
            "initial_data_source": {"properties": _notion_schema()},
        },
    )
    sources = database.get("data_sources", [])
    if not sources or not sources[0].get("id"):
        raise IntegrationError("Notion created the database but returned no data source ID.")
    return database, sources[0]["id"]


def _notion_sync_items(settings: Settings, min_score: int, all_jobs: bool) -> list[dict]:
    from jobsearch.services.profile_repository import latest_profile

    profile = latest_profile(settings)
    if profile is None:
        raise DatabaseError("Import an approved candidate profile before Notion sync.")
    candidate, _ = profile
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            jobs = list(session.scalars(select(Job)))
            applications = list(
                session.scalars(select(Application).where(Application.candidate_id == candidate.id))
            )
            app_by_job = {}
            for application in sorted(applications, key=lambda row: row.created_at):
                app_by_job[application.job_id] = application
            document_names = {}
            if applications:
                for document in session.scalars(
                    select(ApplicationDocument)
                    .where(ApplicationDocument.application_id.in_([row.id for row in applications]))
                    .order_by(ApplicationDocument.version.desc())
                ):
                    key = (document.application_id, document.kind)
                    document_names.setdefault(key, Path(document.file_path).name)
            output = []
            for job in jobs:
                evaluation = session.scalar(
                    select(JobEvaluation)
                    .where(JobEvaluation.job_id == job.id)
                    .order_by(JobEvaluation.created_at.desc())
                    .limit(1)
                )
                application = app_by_job.get(job.id)
                if not application and not (
                    job.status == "expired"
                    or (evaluation and (all_jobs or evaluation.overall >= min_score))
                ):
                    continue
                status = (
                    application.status.value
                    if application
                    else ("expired" if job.status == "expired" else "ranked")
                )
                score = evaluation.overall if evaluation else None
                if not application and score is None and status != "expired":
                    continue
                output.append(
                    {
                        "job_id": job.id,
                        "company": job.company,
                        "role": job.title,
                        "key": job.canonical_key
                        or f"{job.company}_{job.title}".casefold().replace(" ", "_"),
                        "url": job.url if job.url.startswith(("http://", "https://")) else None,
                        "score": score,
                        "verdict": evaluation.verdict if evaluation else None,
                        "fit": "high"
                        if score and score >= 75
                        else "medium"
                        if score and score >= 60
                        else "low"
                        if score is not None
                        else None,
                        "status": status,
                        "strengths": evaluation.strengths if evaluation else [],
                        "gaps": evaluation.gaps if evaluation else [],
                        "deadline": job.deadline,
                        "first_seen": job.first_seen.date() if job.first_seen else None,
                        "ranked": evaluation.created_at.date() if evaluation else None,
                        "applied_on": application.applied_at.date()
                        if application and application.applied_at and status != "drafted"
                        else None,
                        "channel": application.channel if application else None,
                        "cv_file": (
                            document_names.get((application.id, "cv_submitted"))
                            or document_names.get((application.id, "cv_pdf"))
                            or document_names.get((application.id, "cv_source"))
                            if application
                            else None
                        ),
                        "cover_letter_file": (
                            document_names.get((application.id, "cover_letter_submitted"))
                            or document_names.get((application.id, "cover_letter_pdf"))
                            or document_names.get((application.id, "cover_letter_source"))
                            if application
                            else None
                        ),
                        "posting_available": bool(job.posting_text or job.description),
                    }
                )
            return output
    except Exception as error:
        if isinstance(error, (DatabaseError, JobSearchError)):
            raise
        raise DatabaseError("Notion sync data could not be loaded.") from None
    finally:
        engine.dispose()


def sync_notion(
    settings: Settings,
    *,
    min_score: int = 60,
    all_jobs: bool = False,
    rebuild: bool = False,
    parent_page_id: str | None = None,
) -> dict:
    if not 0 <= min_score <= 100:
        raise JobSearchError("Minimum score must be 0 to 100.")
    items = _notion_sync_items(settings, min_score, all_jobs)
    if not items:
        return {"items": [], "created": 0, "updated": 0, "unchanged": 0, "skipped": 0}
    state_path = _state_path(settings, "notion_sync.json")
    state = _read_state(
        state_path,
        {
            "database_id": None,
            "data_source_id": None,
            "database_url": None,
            "last_sync": None,
        },
    )
    target_id = settings.notion_database_id or state.get("database_id")
    preferred_source_id = state.get("data_source_id")
    client = NotionClient(settings)
    created = updated = unchanged = skipped = 0
    rows = []
    try:
        database, data_source_id = _notion_find_database(client, target_id, preferred_source_id)
        if database is None:
            if all(item["status"] == "expired" for item in items):
                return {
                    "items": [],
                    "created": 0,
                    "updated": 0,
                    "unchanged": 0,
                    "skipped": len(items),
                }
            if not parent_page_id:
                raise ConfigurationError(
                    "Notion database not found. Run with --parent-page-id <page-id> "
                    "to create Job Search Pipeline."
                )
            database, data_source_id = _notion_create_database(client, parent_page_id)
        if not data_source_id:
            raise IntegrationError("The selected Notion database has no accessible data source.")
        database_id = database["id"]
        data_source = client.request("GET", f"/data_sources/{quote(data_source_id)}")
        props_schema = data_source.get("properties", {})
        expected_schema = _notion_schema()
        wrong_types = [
            name
            for name, definition in expected_schema.items()
            if name in props_schema and props_schema[name].get("type") != next(iter(definition))
        ]
        if wrong_types:
            raise IntegrationError(
                "Notion database has incompatible properties: " + ", ".join(wrong_types)
            )
        missing_schema = {
            name: value for name, value in expected_schema.items() if name not in props_schema
        }
        if missing_schema:
            data_source = client.request(
                "PATCH",
                f"/data_sources/{quote(data_source_id)}",
                {"properties": missing_schema},
            )
            props_schema = data_source.get("properties", props_schema | missing_schema)
        channel_options = props_schema.get("Channel", {}).get("select", {}).get("options", [])
        known_channels = {option.get("name") for option in channel_options}
        new_channels = sorted(
            {item["channel"] for item in items if item["channel"]} - known_channels
        )
        if new_channels:
            data_source = client.request(
                "PATCH",
                f"/data_sources/{quote(data_source_id)}",
                {
                    "properties": {
                        "Channel": {
                            "select": {
                                "options": [
                                    {"name": name}
                                    for name in [*sorted(known_channels), *new_channels]
                                ]
                            }
                        }
                    }
                },
            )
        for item in items:
            key = item["key"]
            matches = _notion_query(
                client,
                data_source_id,
                {"property": "Key", "rich_text": {"equals": key}},
            )
            if len(matches) > 1:
                skipped += 1
                rows.append(
                    {
                        "key": key,
                        "status": item["status"],
                        "result": "duplicate Key match",
                    }
                )
                continue
            rekeyed = False
            if not matches and item["url"]:
                url_result = _notion_query(
                    client,
                    data_source_id,
                    {
                        "and": [
                            {"property": "URL", "url": {"equals": item["url"]}},
                            {"property": "Key", "rich_text": {"is_not_empty": True}},
                        ]
                    },
                )
                matches = url_result
                if len(matches) == 1:
                    rekeyed = True
                elif len(matches) > 1:
                    skipped += 1
                    rows.append(
                        {"key": key, "status": item["status"], "result": "ambiguous URL match"}
                    )
                    continue
            if item["status"] == "expired" and not matches:
                skipped += 1
                continue
            if matches:
                page = matches[0]
                if item["status"] == "expired":
                    props = {
                        "Status": {"select": {"name": "expired"}},
                        **({"Key": _notion_rich(key)} if rekeyed else {}),
                    }
                else:
                    props = _notion_properties(item)
                changes = _notion_changes(page.get("properties", {}), props)
                if changes:
                    client.request("PATCH", f"/pages/{page['id']}", {"properties": changes})
                if rebuild and item["status"] != "expired":
                    _notion_write_body(client, page["id"], item, rebuild=True)
                if changes or (rebuild and item["status"] != "expired"):
                    updated += 1
                    result_name = "re-keyed" if rekeyed else "updated"
                else:
                    unchanged += 1
                    result_name = "unchanged"
            else:
                page = client.request(
                    "POST",
                    "/pages",
                    {
                        "parent": {"data_source_id": data_source_id},
                        "properties": _notion_properties(item),
                    },
                )
                _notion_write_body(client, page["id"], item)
                created += 1
                result_name = "created"
            rows.append(
                {
                    "key": key,
                    "company": item["company"],
                    "role": item["role"],
                    "status": item["status"],
                    "score": item["score"],
                    "result": result_name,
                }
            )
        state.update(
            {
                "database_id": database_id,
                "data_source_id": data_source_id,
                "database_url": database.get("url"),
                "last_sync": date.today().isoformat(),
            }
        )
        _write_state(state_path, state)
        return {
            "items": rows,
            "created": created,
            "updated": updated,
            "unchanged": unchanged,
            "skipped": skipped,
            "database_url": database.get("url"),
        }
    finally:
        client.close()


NOTION_SUMMARY_HEADING = "AI Job Search summary\n"


def _notion_summary_id(client: NotionClient, page_id: str) -> str | None:
    ids = []
    cursor = None
    for _ in range(20):
        params = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        page = client.request("GET", f"/blocks/{page_id}/children", params=params)
        for block in page.get("results", []):
            rich_text = block.get("paragraph", {}).get("rich_text", [])
            if rich_text and _notion_text(rich_text[:1]) == NOTION_SUMMARY_HEADING:
                ids.append(block["id"])
        cursor = page.get("next_cursor")
        if not page.get("has_more") or not cursor:
            if len(ids) > 1:
                raise IntegrationError(
                    "Multiple generated summaries found. Review the page before rebuilding."
                )
            return ids[0] if ids else None
    raise IntegrationError("Notion summary lookup exceeded the safe pagination limit.")


def _notion_write_body(
    client: NotionClient, page_id: str, item: dict, *, rebuild: bool = False
) -> None:
    summary_id = _notion_summary_id(client, page_id) if rebuild else None
    score = item["score"] if item["score"] is not None else "not ranked"
    lines = [
        NOTION_SUMMARY_HEADING,
        f"{item['role']} at {item['company']} | score {score} | "
        f"{item['verdict'] or 'No verdict'} | status {item['status']}",
    ]
    for heading, field in (("Relevant strengths", "strengths"), ("Fit gaps to consider", "gaps")):
        values = item.get(field, [])[:3]
        if values:
            lines.append("\n" + heading)
            lines.extend("\n- " + str(value)[:1700] for value in values)
    rich_text = [{"type": "text", "text": {"content": line[:1800]}} for line in lines]
    if item["url"]:
        rich_text.append(
            {
                "type": "text",
                "text": {"content": "\nOpen the job posting", "link": {"url": item["url"]}},
            }
        )
    paragraph = {"paragraph": {"rich_text": rich_text}}
    if summary_id:
        client.request("PATCH", f"/blocks/{summary_id}", paragraph)
    else:
        client.request(
            "PATCH",
            f"/blocks/{page_id}/children",
            {"children": [{"object": "block", "type": "paragraph", **paragraph}]},
        )
