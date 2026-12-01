"""Normalize, deduplicate, import and search job postings."""

import csv
import hashlib
import json
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from jobsearch.core.config import Settings
from jobsearch.core.database import make_engine, session_factory
from jobsearch.core.exceptions import DatabaseError, JobSearchError
from jobsearch.models import Job, JobSourceRun, now
from jobsearch.schemas import JobListing, JobSearchFilters
from jobsearch.services.job_sources import AdapterLoadFailure, SourceRegistry

TRACKER_PATH = "job_search_tracker.csv"
SEEN_PATH = Path("job_scraper/seen_jobs.json")
TRACKING_PARAMS = {"fbclid", "gclid", "msclkid"}


@dataclass(frozen=True)
class ImportSummary:
    source_name: str
    status: str
    result_count: int
    added_count: int
    duplicate_count: int
    filtered_count: int
    stale_count: int
    invalid: tuple[str, ...]
    added_jobs: tuple[Job, ...]
    error_type: str | None = None


@dataclass(frozen=True)
class SearchSummary:
    sources_found: int
    results: tuple[ImportSummary, ...]
    load_failures: tuple[AdapterLoadFailure, ...]


def _norm(value: str | None) -> str:
    normalized = unicodedata.normalize("NFC", str(value or "").casefold())
    return "".join(
        char
        for char in normalized
        if char.isalnum() or char in "+#" or unicodedata.category(char).startswith("M")
    )


def normalize_url(value: str) -> str:
    try:
        parsed = urlsplit(value.strip())
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ValueError("invalid posting URL") from None
    if parsed.scheme.lower() not in {"http", "https"} or not host or parsed.username:
        raise ValueError("posting URL must be an HTTP or HTTPS link without credentials")
    host = host.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default_port = (parsed.scheme.lower() == "http" and port == 80) or (
        parsed.scheme.lower() == "https" and port == 443
    )
    netloc = host if port is None or default_port else f"{host}:{port}"
    query = [
        (key, val)
        for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.casefold().startswith("utm_") and key.casefold() not in TRACKING_PARAMS
    ]
    return urlunsplit(
        (parsed.scheme.lower(), netloc, parsed.path or "/", urlencode(sorted(query)), "")
    )


def canonical_job_key(company: str | None, title: str, url: str) -> str:
    identity = f"{_norm(company)}\0{_norm(title)}" if company else normalize_url(url)
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _read_legacy_identity(settings: Settings) -> tuple[set[str], set[tuple[str, str]], list[str]]:
    urls: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    warnings: list[str] = []

    seen_path = settings.workspace / SEEN_PATH
    if seen_path.is_file():
        try:
            document = json.loads(seen_path.read_text(encoding="utf-8-sig"))
            if not isinstance(document, dict):
                raise ValueError
            seen = document.get("seen", {})
            if not isinstance(seen, dict):
                raise ValueError
            for entry in seen.values():
                if not isinstance(entry, dict):
                    continue
                company, title = entry.get("company"), entry.get("title")
                if isinstance(entry.get("url"), str):
                    try:
                        urls.add(normalize_url(entry["url"]))
                    except ValueError:
                        pass
                if isinstance(title, str):
                    pairs.add((_norm(company if isinstance(company, str) else None), _norm(title)))
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
            warnings.append("legacy seen-jobs history could not be read")

    tracker = settings.workspace / TRACKER_PATH
    if tracker.is_file():
        try:
            with tracker.open("r", encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                if not {"company", "role"} <= set(reader.fieldnames or ()):
                    raise ValueError
                pairs.update(
                    (_norm(row.get("company")), _norm(row.get("role")))
                    for row in reader
                    if row.get("role")
                )
        except (OSError, UnicodeError, csv.Error, ValueError):
            warnings.append("legacy application tracker could not be read")
    return urls, pairs, warnings


def _normalize_record(raw: object, source_name: str, source_kind: str) -> JobListing:
    if not isinstance(raw, dict):
        raise ValueError("job record must be an object")
    record = dict(raw)
    record["portal"] = str(record.get("portal") or source_name)[:100]
    record["source"] = source_kind
    try:
        listing = JobListing.model_validate(record)
    except ValidationError as error:
        fields = sorted(
            {
                ".".join(str(part) for part in item["loc"])
                for item in error.errors(include_url=False, include_input=False)
            }
        )
        raise ValueError("invalid fields: " + ", ".join(fields)) from None
    try:
        url = normalize_url(str(listing.url))
    except ValueError as error:
        raise ValueError(str(error)) from None
    return listing.model_copy(update={"url": url})


def import_job_records(
    settings: Settings,
    records: list[object],
    *,
    source_name: str,
    source_kind: str = "cli",
    query: str = "",
    posted_after: date | None = None,
    location: str | None = None,
    source_error: Exception | None = None,
    source_error_type: str | None = None,
) -> ImportSummary:
    if source_kind not in {"cli", "websearch"}:
        raise JobSearchError("Job source kind must be cli or websearch.")
    started_at = now()
    valid: list[JobListing] = []
    invalid: list[str] = []
    stale_count = 0
    filtered_count = 0
    for index, raw in enumerate(records, start=1):
        try:
            listing = _normalize_record(raw, source_name, source_kind)
        except ValueError as error:
            invalid.append(f"record {index}: {error}")
            continue
        if posted_after and listing.posted_date and listing.posted_date < posted_after:
            stale_count += 1
            filtered_count += 1
            continue
        if location and listing.location and _norm(location) not in _norm(listing.location):
            filtered_count += 1
            continue
        valid.append(listing)

    legacy_urls, legacy_pairs, legacy_warnings = _read_legacy_identity(settings)
    engine = make_engine(settings)
    added_count = duplicate_count = 0
    added_jobs: list[Job] = []
    try:
        with session_factory(engine).begin() as session:
            existing = session.execute(select(Job.url, Job.company, Job.title)).all()
            known_urls = set(legacy_urls)
            known_pairs = set(legacy_pairs)
            for url, company, title in existing:
                try:
                    known_urls.add(normalize_url(url))
                except ValueError:
                    pass
                known_pairs.add((_norm(company), _norm(title)))

            for listing in valid:
                url = str(listing.url)
                pair = (_norm(listing.company), _norm(listing.title))
                if url in known_urls or pair in known_pairs:
                    existing_job = session.scalar(select(Job).where(Job.url == url))
                    if (
                        existing_job
                        and listing.posting_text
                        and listing.posting_text != existing_job.posting_text
                    ):
                        existing_job.posting_text = listing.posting_text
                        existing_job.posting_fetched_at = started_at
                        existing_job.status = "new"
                    duplicate_count += 1
                    continue
                job = Job(
                    canonical_key=canonical_job_key(listing.company, listing.title, url),
                    company=listing.company or "",
                    title=listing.title,
                    url=url,
                    description=listing.description,
                    posting_text=listing.posting_text,
                    posting_fetched_at=started_at if listing.posting_text else None,
                    location=listing.location,
                    posted_date=listing.posted_date,
                    deadline=listing.deadline,
                    employment_type=listing.employment_type,
                    source_portal=listing.portal,
                    source_kind=listing.source,
                    first_seen=started_at,
                    status="new",
                )
                try:
                    with session.begin_nested():
                        session.add(job)
                        session.flush()
                    known_urls.add(url)
                    known_pairs.add(pair)
                    added_count += 1
                    added_jobs.append(job)
                except IntegrityError:
                    duplicate_count += 1

            error_type = source_error_type or (
                type(source_error).__name__ if source_error else None
            )
            status = (
                "failed"
                if source_error and not valid
                else "partial"
                if source_error or invalid or legacy_warnings
                else "success"
            )
            session.add(
                JobSourceRun(
                    source_name=source_name[:100],
                    query=query[:512],
                    status=status,
                    result_count=len(records),
                    added_count=added_count,
                    duplicate_count=duplicate_count,
                    filtered_count=filtered_count,
                    invalid_count=len(invalid),
                    error_type=error_type[:160] if error_type else None,
                    started_at=started_at,
                    finished_at=now(),
                )
            )
    except Exception:
        raise DatabaseError(
            "Job collection could not be committed to the configured database."
        ) from None
    finally:
        engine.dispose()

    warnings = [*invalid, *legacy_warnings]
    if stale_count:
        warnings.append(f"{stale_count} posting(s) were older than the requested date window")
    if source_error:
        warnings.append(f"source failed: {error_type}")
    return ImportSummary(
        source_name=source_name,
        status=status,
        result_count=len(records),
        added_count=added_count,
        duplicate_count=duplicate_count,
        filtered_count=filtered_count,
        stale_count=stale_count,
        invalid=tuple(warnings),
        added_jobs=tuple(added_jobs),
        error_type=error_type,
    )


def read_job_file(path: Path) -> list[object]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise JobSearchError("Cannot read job results JSON. Expected a UTF-8 JSON array.") from None
    if isinstance(data, dict):
        data = data.get("results")
    if not isinstance(data, list):
        raise JobSearchError("Job results JSON must be an array or an object with a results array.")
    return data


def search_sources(settings: Settings, filters: JobSearchFilters) -> SearchSummary:
    registry = SourceRegistry.discover(settings)
    summaries: list[ImportSummary] = []
    for failure in registry.failures:
        summaries.append(
            import_job_records(
                settings,
                [],
                source_name=failure.name,
                query=filters.query,
                source_error=RuntimeError(failure.error_type),
                source_error_type=failure.error_type,
            )
        )
    for adapter in registry.adapters:
        records: list[object] = []
        error: Exception | None = None
        try:
            result = adapter.search(filters)
            if isinstance(result, dict):
                result = result.get("results", [])
            if not isinstance(result, Iterable) or isinstance(result, (str, bytes)):
                raise TypeError("adapter search() must return an iterable of job records")
            for record in result:
                if len(records) >= filters.limit:
                    break
                records.append(record)
        except Exception as source_exception:
            error = source_exception
        source_kind = getattr(adapter, "source_kind", "cli")
        if source_kind not in {"cli", "websearch"}:
            error = ValueError("adapter source_kind must be cli or websearch")
            source_kind = "cli"
        summaries.append(
            import_job_records(
                settings,
                records,
                source_name=adapter.name,
                source_kind=source_kind,
                query=filters.query,
                posted_after=filters.posted_after,
                location=filters.location,
                source_error=error,
            )
        )
    return SearchSummary(len(registry.adapters), tuple(summaries), registry.failures)


def list_jobs(
    settings: Settings, *, query: str | None = None, location: str | None = None, limit: int = 20
) -> list[Job]:
    engine = make_engine(settings)
    try:
        statement = select(Job).order_by(Job.first_seen.desc()).limit(limit)
        if query:
            pattern = f"%{query.strip().casefold()}%"
            statement = statement.where(
                or_(
                    func.lower(Job.title).like(pattern),
                    func.lower(Job.company).like(pattern),
                    func.lower(Job.description).like(pattern),
                )
            )
        if location:
            statement = statement.where(func.lower(Job.location).like(f"%{location.casefold()}%"))
        with session_factory(engine)() as session:
            return list(session.scalars(statement))
    except Exception:
        raise DatabaseError("Could not read jobs from the configured database.") from None
    finally:
        engine.dispose()


def list_source_runs(settings: Settings, *, limit: int = 20) -> list[JobSourceRun]:
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            return list(
                session.scalars(
                    select(JobSourceRun).order_by(JobSourceRun.started_at.desc()).limit(limit)
                )
            )
    except Exception:
        raise DatabaseError(
            "Could not read job-source history from the configured database."
        ) from None
    finally:
        engine.dispose()
