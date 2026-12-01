"""Atomic, approval-gated candidate snapshot and source-document persistence."""

import hashlib

from sqlalchemy import select

from jobsearch.core.config import Settings
from jobsearch.core.database import make_engine, session_factory
from jobsearch.core.exceptions import DatabaseError
from jobsearch.models import Candidate, CandidateProfileVersion, Resume
from jobsearch.schemas import CandidateProfile
from jobsearch.services.resume_parser import ParsedResume


def _canonical_fingerprint(profile: CandidateProfile) -> str:
    payload = profile.model_dump_json(exclude_none=True, exclude_unset=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def save_approved_profile(
    settings: Settings, profile: CandidateProfile, parsed: ParsedResume
) -> tuple[Candidate, Resume, bool]:
    """Save an approved immutable profile version and original extracted source atomically."""
    if profile.name is None or not profile.name.strip():
        raise DatabaseError("Add the candidate name to the reviewed proposal before approval.")
    engine = make_engine(settings)
    try:
        with session_factory(engine).begin() as session:
            candidate = session.scalar(select(Candidate).order_by(Candidate.created_at).limit(1))
            fingerprint = _canonical_fingerprint(profile)
            if candidate:
                latest_resume = session.scalar(
                    select(Resume)
                    .where(Resume.candidate_id == candidate.id)
                    .order_by(Resume.version.desc())
                    .limit(1)
                )
                if latest_resume and latest_resume.source_sha256 == parsed.source_sha256:
                    return candidate, latest_resume, False
                version = candidate.profile_version + 1
                resume_version = (latest_resume.version + 1) if latest_resume else 1
                candidate.name = profile.name.strip()
                candidate.profile_version = version
                candidate.source_fingerprint = fingerprint
                candidate.profile_snapshot = profile.model_dump(mode="json", exclude_none=True)
            else:
                candidate = Candidate(
                    name=profile.name.strip(),
                    profile_version=1,
                    source_fingerprint=_canonical_fingerprint(profile),
                    profile_snapshot=profile.model_dump(mode="json", exclude_none=True),
                )
                session.add(candidate)
                session.flush()
                version = 1
                resume_version = 1
            session.add(
                CandidateProfileVersion(
                    candidate_id=candidate.id,
                    version=version,
                    source_fingerprint=fingerprint,
                    profile_snapshot=profile.model_dump(mode="json", exclude_none=True),
                )
            )
            resume = Resume(
                candidate_id=candidate.id,
                version=resume_version,
                source_name=parsed.source_name[:255],
                source_sha256=parsed.source_sha256,
                extracted_text=parsed.text,
            )
            session.add(resume)
            session.flush()
            session.expunge(candidate)
            session.expunge(resume)
            return candidate, resume, True
    finally:
        engine.dispose()


def latest_profile(settings: Settings) -> tuple[Candidate, list[Resume]] | None:
    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            candidate = session.scalar(select(Candidate).order_by(Candidate.created_at).limit(1))
            if candidate is None:
                return None
            resumes = list(
                session.scalars(
                    select(Resume)
                    .where(Resume.candidate_id == candidate.id)
                    .order_by(Resume.version)
                )
            )
            session.expunge(candidate)
            for resume in resumes:
                session.expunge(resume)
            return candidate, resumes
    finally:
        engine.dispose()
