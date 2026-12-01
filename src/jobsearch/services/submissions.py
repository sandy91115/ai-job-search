"""Archive the explicitly selected files from a submitted application."""

import hashlib
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from jobsearch.core.config import Settings
from jobsearch.core.database import make_engine, session_factory
from jobsearch.core.exceptions import DatabaseError, JobSearchError
from jobsearch.models import (
    Application,
    ApplicationDocument,
    ApplicationEvent,
    ApplicationStatus,
    Job,
)
from jobsearch.services.outcomes import _archive_dir

SUBMISSION_EXTENSIONS = {".pdf", ".docx", ".tex", ".typ", ".md", ".txt"}
MAX_FILE_BYTES = 15 * 1024 * 1024


def submission_bytes(path: Path) -> bytes:
    try:
        if not path.is_file():
            raise OSError
        with path.open("rb") as stream:
            payload = stream.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise JobSearchError("A selected submission file cannot be read.") from None
    if not payload or len(payload) > MAX_FILE_BYTES:
        raise JobSearchError("Submission files must be nonempty and no larger than 15 MB each.")
    return payload


def _write_once(path: Path, payload: bytes) -> None:
    created = False
    try:
        with path.open("xb") as stream:
            created = True
            stream.write(payload)
    except FileExistsError:
        if path.is_symlink() or submission_bytes(path) != payload:
            raise JobSearchError(
                "An archived submission already exists with different bytes."
            ) from None
    except OSError:
        if created:
            path.unlink(missing_ok=True)
        raise


def archive_submission(
    settings: Settings,
    application_id: str,
    *,
    cv: Path | None = None,
    letter: Path | None = None,
    approve: bool = False,
) -> list[dict]:
    selected = {
        kind: path
        for kind, path in (("cv_submitted", cv), ("cover_letter_submitted", letter))
        if path is not None
    }
    if not selected:
        raise JobSearchError("Select the file actually submitted with --cv or --letter.")
    root = settings.workspace.resolve()
    engine = make_engine(settings)
    try:
        with session_factory(engine).begin() as session:
            application = session.get(Application, application_id)
            if application is None:
                raise JobSearchError("Application ID not found. Run `jobsearch outcome list`.")
            if application.status == ApplicationStatus.DRAFTED:
                raise JobSearchError("Record the actual submission before archiving its files.")
            job = session.get(Job, application.job_id)
            if job is None:
                raise DatabaseError("The tracked job record is missing.")
            parent = _archive_dir(settings, job) / "submitted"
            folder = parent / application.id
            if (
                folder.is_symlink()
                or parent.is_symlink()
                or not folder.resolve().is_relative_to(root)
            ):
                raise JobSearchError("Submission archive must stay inside the workspace.")
            existing = dict(
                (doc.kind, doc)
                for doc in session.scalars(
                    select(ApplicationDocument)
                    .where(
                        ApplicationDocument.application_id == application.id,
                        ApplicationDocument.kind.in_(selected),
                    )
                    .order_by(ApplicationDocument.version)
                )
            )
            planned = []
            for kind, path in selected.items():
                extension = path.suffix.lower()
                if extension not in SUBMISSION_EXTENSIONS:
                    raise JobSearchError(
                        "Choose a PDF, DOCX, TEX, TYP, MD, or TXT submission file."
                    )
                source = path if path.is_absolute() else root / path
                payload = submission_bytes(source)
                sha256 = hashlib.sha256(payload).hexdigest()
                basename = "cv" if kind == "cv_submitted" else "cover_letter"
                target = folder / f"{basename}{extension}"
                recorded = existing.get(kind)
                if recorded and (
                    recorded.sha256 != sha256
                    or recorded.file_path != target.relative_to(root).as_posix()
                ):
                    raise JobSearchError(
                        "A different file is already recorded for this submitted document."
                    )
                if target.is_symlink() or (target.exists() and submission_bytes(target) != payload):
                    raise JobSearchError(
                        "An existing submitted file has different bytes or is unsafe."
                    )
                planned.append((kind, target, payload, sha256, recorded))

            if approve:
                folder.mkdir(parents=True, exist_ok=True)
                for kind, target, payload, sha256, recorded in planned:
                    if recorded is not None:
                        continue
                    session.add(
                        ApplicationDocument(
                            application_id=application.id,
                            kind=kind,
                            version=1,
                            file_path=target.relative_to(root).as_posix(),
                            source_extension=target.suffix,
                            sha256=sha256,
                            keywords=[],
                            context={},
                        )
                    )
                    session.add(
                        ApplicationEvent(
                            application_id=application.id,
                            event_type="submission_archived",
                            event_date=date.today(),
                            note=f"Archived the submitted {target.stem.replace('_', ' ')}.",
                        )
                    )
                session.flush()
                for _kind, target, payload, _sha256, _recorded in planned:
                    _write_once(target, payload)
            return [
                {
                    "kind": kind,
                    "path": target,
                    "sha256": sha256,
                    "already_recorded": recorded is not None,
                }
                for kind, target, _payload, sha256, recorded in planned
            ]
    except SQLAlchemyError:
        raise DatabaseError(
            "Submission records could not be saved. "
            "Retry with the same files to register any completed copies."
        ) from None
    except OSError:
        raise JobSearchError("Could not write the submitted files to the archive.") from None
    finally:
        engine.dispose()
