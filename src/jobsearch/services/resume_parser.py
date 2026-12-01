"""Bounded, local-only text extraction for candidate-provided PDF/DOCX/TXT files."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from jobsearch.core.exceptions import JobSearchError

MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 120_000
SUPPORTED = {".pdf", ".docx", ".txt"}


class ResumeParseError(JobSearchError):
    pass


@dataclass(frozen=True)
class ParsedResume:
    source_name: str
    source_sha256: str
    text: str


def _validate(path: Path) -> bytes:
    try:
        resolved = path.expanduser().resolve(strict=True)
        if not resolved.is_file() or resolved.suffix.lower() not in SUPPORTED:
            raise ResumeParseError("Choose an existing PDF, DOCX, or TXT resume.")
        if resolved.stat().st_size > MAX_FILE_BYTES:
            raise ResumeParseError("Resume exceeds the 15 MB import limit.")
        data = resolved.read_bytes()
    except OSError:
        raise ResumeParseError("Resume cannot be read.") from None
    if resolved.suffix.lower() == ".pdf" and not data.startswith(b"%PDF-"):
        raise ResumeParseError("The selected PDF file has an invalid signature.")
    if resolved.suffix.lower() == ".docx" and not data.startswith(b"PK"):
        raise ResumeParseError("The selected DOCX file has an invalid signature.")
    return data


def parse_resume(path: Path) -> ParsedResume:
    data = _validate(path)
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            import io

            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise ResumeParseError("Encrypted PDFs are not supported. Export an unlocked copy.")
            pages = reader.pages
            if len(pages) > 60:
                raise ResumeParseError("Resume PDF exceeds the 60 page import limit.")
            text = "\n\n".join(page.extract_text(extraction_mode="plain") or "" for page in pages)
        elif suffix == ".docx":
            import io

            document = Document(io.BytesIO(data))
            text = "\n".join(p.text for p in document.paragraphs)
            for table in document.tables:
                text += "\n" + "\n".join(
                    " | ".join(cell.text for cell in row.cells) for row in table.rows
                )
        else:
            text = data.decode("utf-8-sig")
    except ResumeParseError:
        raise
    except Exception:
        raise ResumeParseError(
            "Could not extract text. Check that the document is valid and readable."
        ) from None
    text = "\n".join(line.rstrip() for line in text.replace("\x00", "").splitlines()).strip()
    if not text:
        raise ResumeParseError("No selectable text found. Scanned image OCR is not supported yet.")
    if len(text) > MAX_TEXT_CHARS:
        raise ResumeParseError("Extracted resume exceeds the 120,000 character import limit.")
    return ParsedResume(path.name, hashlib.sha256(data).hexdigest(), text)
