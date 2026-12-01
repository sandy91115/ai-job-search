"""Public employer postings via the Greenhouse Job Board API."""

import html
import json
import re
import unicodedata
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

import httpx

from jobsearch.core.exceptions import IntegrationError, JobSearchError
from jobsearch.schemas import JobSearchFilters
from jobsearch.services.posting_guard import inspect_posting

API = "https://boards-api.greenhouse.io/v1/boards"
BOARD_TOKEN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}")
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_POSTING_BYTES = 65_535  # The posting fits the SQLite and MySQL schemas.


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _label(value: object) -> str:
    text = " ".join(_text(value).split())
    return "".join(char for char in text if unicodedata.category(char)[0] != "C")


def _date(value: object) -> date | None:
    try:
        return datetime.fromisoformat(_text(value)).date()
    except ValueError:
        return None


def _request(client: httpx.Client, url: str, **params: str) -> dict:
    try:
        with client.stream("GET", url, params=params) as response:
            if response.status_code == 404:
                raise IntegrationError("Greenhouse board or posting was not found or is closed.")
            if response.status_code == 429:
                raise IntegrationError("Greenhouse rate limit reached. Retry later.")
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes(chunk_size=65_536):
                body.extend(chunk)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise IntegrationError("Greenhouse response exceeds the supported size.")
        result = json.loads(body)
    except httpx.HTTPStatusError as error:
        raise IntegrationError(f"Greenhouse returned HTTP {error.response.status_code}.") from None
    except httpx.RequestError:
        raise IntegrationError("Could not reach the Greenhouse Job Board API.") from None
    except (ValueError, RecursionError):
        raise IntegrationError("Greenhouse returned unreadable data.") from None
    if not isinstance(result, dict):
        raise IntegrationError("Greenhouse returned an unexpected response format.")
    return result


class GreenhouseSource:
    def __init__(self, workspace: Path, board: str):
        if not BOARD_TOKEN.fullmatch(board):
            raise JobSearchError("Use a Greenhouse board token such as `nexla`.")
        self.workspace = workspace
        self.name = f"greenhouse:{board}"
        self.url = f"{API}/{board}"

    @staticmethod
    def _client() -> httpx.Client:
        return httpx.Client(
            timeout=15,
            follow_redirects=False,
            headers={"User-Agent": "ai-job-search/0.1 (Greenhouse Job Board API)"},
        )

    def _record(self, job: dict, client: httpx.Client, board_name: str) -> tuple[dict, str]:
        company = _label(job.get("company_name"))
        if not company and not board_name:
            board_name = _label(_request(client, self.url).get("name"))
        location = job.get("location")
        location_name = _label(location.get("name")) if isinstance(location, dict) else ""
        content = _text(job.get("content"))
        posting = None
        if content:
            # Greenhouse JSON wraps editor HTML in an extra layer of entity encoding.
            markup = html.unescape(content) if "<" not in content else content
            parsed, _ = inspect_posting(self.workspace, markup, mode="html", allow_empty=True)
            if len(parsed.encode("utf-8")) > MAX_POSTING_BYTES:
                raise IntegrationError("Greenhouse posting exceeds the supported text size.")
            posting = parsed or None
        return (
            {
                "title": _label(job.get("title")),
                "company": company or board_name or None,
                "url": _label(job.get("absolute_url")),
                "location": location_name or None,
                "posted_date": _date(job.get("first_published")),
                "deadline": _date(job.get("application_deadline")),
                "description": (posting or "")[:1000],
                "posting_text": posting,
                "portal": self.name,
            },
            board_name,
        )

    def search(self, filters: JobSearchFilters) -> Iterator[dict]:
        terms = filters.query.casefold().split()
        location = (filters.location or "").casefold()
        with self._client() as client:
            jobs = _request(client, f"{self.url}/jobs", content="true").get("jobs")
            if not isinstance(jobs, list):
                raise IntegrationError("Greenhouse returned an unexpected job list.")
            board_name = ""
            count = 0
            for job in jobs:
                if not isinstance(job, dict) or (
                    "internal_job_id" in job and job["internal_job_id"] is None
                ):
                    continue
                title = _label(job.get("title")).casefold()
                office = job.get("location")
                job_location = _label(office.get("name")) if isinstance(office, dict) else ""
                published = _date(job.get("first_published"))
                if not all(term in title for term in terms):
                    continue
                if location and location not in job_location.casefold():
                    continue
                if filters.posted_after and published and published < filters.posted_after:
                    continue
                record, board_name = self._record(job, client, board_name)
                yield record
                count += 1
                if count == filters.limit:
                    break

    def detail(self, job_id: int) -> dict:
        if job_id < 1:
            raise JobSearchError("Use a positive numeric Greenhouse posting ID.")
        with self._client() as client:
            job = _request(client, f"{self.url}/jobs/{job_id}")
            if job.get("id") != job_id or (
                "internal_job_id" in job and job["internal_job_id"] is None
            ):
                raise IntegrationError("Greenhouse did not return the requested live job posting.")
            record, _ = self._record(job, client, "")
        return record
