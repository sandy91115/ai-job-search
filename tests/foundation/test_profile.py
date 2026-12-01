import hashlib

import pytest
from docx import Document
from pypdf import PdfWriter
from sqlalchemy import select

from jobsearch.core.database import initialize_database, make_engine, session_factory
from jobsearch.core.exceptions import DatabaseError
from jobsearch.models import Candidate, CandidateProfileVersion, Resume
from jobsearch.schemas import CandidateProfile
from jobsearch.services.profile_extractor import extract_profile_sync
from jobsearch.services.profile_repository import latest_profile, save_approved_profile
from jobsearch.services.resume_parser import ResumeParseError, parse_resume


def test_txt_parsing_and_normalization(tmp_path):
    source = tmp_path / "resume.txt"
    raw = "José García\r\n\r\nPython  Developer  \r\n".encode()
    source.write_bytes(raw)
    result = parse_resume(source)
    assert result.text == "José García\n\nPython  Developer"
    assert result.source_sha256 == hashlib.sha256(raw).hexdigest()


def test_docx_parsing_includes_tables(tmp_path):
    source = tmp_path / "resume.docx"
    doc = Document()
    doc.add_paragraph("Candidate Name")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Education"
    table.cell(0, 1).text = "Example University"
    doc.save(source)
    parsed = parse_resume(source)
    assert "Candidate Name" in parsed.text
    assert "Education | Example University" in parsed.text


def test_pdf_parsing_and_invalid_pdf(tmp_path):
    path = tmp_path / "resume.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    with path.open("wb") as output:
        writer.write(output)
    with pytest.raises(ResumeParseError, match="No selectable text"):
        parse_resume(path)
    path.write_bytes(b"not pdf")
    with pytest.raises(ResumeParseError, match="signature"):
        parse_resume(path)


def test_rejects_unsupported_oversize_and_path_traversal(tmp_path):
    unsupported = tmp_path / "resume.exe"
    unsupported.write_bytes(b"abc")
    with pytest.raises(ResumeParseError, match="existing PDF"):
        parse_resume(unsupported)
    oversize = tmp_path / "large.txt"
    oversize.write_bytes(b"a" * (15 * 1024 * 1024 + 1))
    with pytest.raises(ResumeParseError, match="15 MB"):
        parse_resume(oversize)
    with pytest.raises(ResumeParseError):
        parse_resume(tmp_path / "missing.txt")


def test_approval_gate_and_immutable_profile_versions(settings):
    initialize_database(settings)
    parsed1 = parse_resume(_text_file(settings.workspace, "one.txt", "First resume"))
    profile1 = CandidateProfile(name="Candidate One", skills=["Python"])
    with pytest.raises(DatabaseError, match="candidate name"):
        save_approved_profile(settings, CandidateProfile(skills=["Python"]), parsed1)
    candidate1, resume1, created = save_approved_profile(settings, profile1, parsed1)
    assert created and candidate1.profile_version == resume1.version == 1
    _, _, duplicate_created = save_approved_profile(settings, profile1, parsed1)
    assert not duplicate_created

    parsed2 = parse_resume(_text_file(settings.workspace, "two.txt", "Second resume"))
    profile2 = CandidateProfile(name="Candidate One", skills=["Python", "SQL"])
    candidate2, resume2, created = save_approved_profile(settings, profile2, parsed2)
    assert created and candidate2.id == candidate1.id
    assert candidate2.profile_version == 2 and resume2.version == 2
    saved = latest_profile(settings)
    assert saved[0].profile_snapshot["skills"] == ["Python", "SQL"]
    assert len(saved[1]) == 2

    engine = make_engine(settings)
    try:
        with session_factory(engine)() as session:
            history = list(
                session.scalars(
                    select(CandidateProfileVersion).order_by(CandidateProfileVersion.version)
                )
            )
            resumes = list(session.scalars(select(Resume).order_by(Resume.version)))
            assert [row.version for row in history] == [1, 2]
            assert history[0].profile_snapshot["skills"] == ["Python"]
            assert [row.version for row in resumes] == [1, 2]
            assert (
                session.scalar(select(Candidate).where(Candidate.id == candidate1.id)).name
                == "Candidate One"
            )
    finally:
        engine.dispose()


def test_extraction_requires_api_configuration(settings):
    parsed = parse_resume(_text_file(settings.workspace, "resume.txt", "Candidate resume"))
    with pytest.raises(Exception, match="OPENAI_API_KEY"):
        extract_profile_sync(settings, parsed)


def _text_file(root, name, value):
    path = root / name
    path.write_text(value, encoding="utf-8")
    return path
