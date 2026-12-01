"""Validated input contracts for the foundation records."""

from datetime import date
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, model_validator

from jobsearch.models import ApplicationStatus


class InputSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CandidateCreate(InputSchema):
    name: str = Field(min_length=1, max_length=200)
    profile_version: int = Field(default=1, ge=1)
    source_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    profile_snapshot: dict[str, Any]


class CandidateProfile(InputSchema):
    """Conservative profile facts extracted from candidate-provided material."""

    name: str | None = Field(default=None, max_length=200)
    contact: dict[str, str | None] = Field(default_factory=dict)
    location: str | None = None
    employment_status: str | None = None
    languages: list[dict[str, str | None]] = Field(default_factory=list)
    education: list[dict[str, str | list[str] | None]] = Field(default_factory=list)
    experience: list[dict[str, str | list[str] | None]] = Field(default_factory=list)
    projects: list[dict[str, str | list[str] | None]] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    certifications: list[dict[str, str | None]] = Field(default_factory=list)
    publications: list[str] = Field(default_factory=list)
    awards: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def reject_blank_claims(self):
        if self.name is not None and not self.name.strip():
            raise ValueError("Name cannot be blank.")
        return self


class JobCreate(InputSchema):
    canonical_key: str = Field(min_length=1, max_length=512)
    company: str = Field(min_length=1, max_length=300)
    title: str = Field(min_length=1, max_length=500)
    url: HttpUrl
    description: str = ""


class JobSearchFilters(InputSchema):
    query: str = Field(min_length=1, max_length=512)
    location: str | None = Field(default=None, max_length=300)
    posted_after: date | None = None
    limit: int = Field(default=20, ge=1, le=100)


class JobListing(BaseModel):
    """Normalized shape accepted from untrusted job-source adapters and JSON imports."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=500)
    company: str | None = Field(default=None, max_length=300)
    location: str | None = Field(default=None, max_length=300)
    url: HttpUrl
    posted_date: date | None = None
    deadline: date | None = None
    employment_type: Literal["full_time", "part_time", "contract", "freelance"] | None = None
    description: str = Field(default="", max_length=100_000)
    posting_text: str | None = Field(default=None, max_length=500_000)
    portal: str = Field(default="manual", min_length=1, max_length=100)
    source: Literal["cli", "websearch"] = "cli"

    @model_validator(mode="before")
    @classmethod
    def accept_portal_date_field(cls, value):
        if isinstance(value, dict) and "posted_date" not in value and "date" in value:
            value = {**value, "posted_date": value["date"]}
        return value


class JobEvaluationEvidence(InputSchema):
    posting: list[str] = Field(max_length=12)
    profile: list[str] = Field(max_length=12)


class JobEvaluationOutput(InputSchema):
    """Evidence-grounded triage result; weighted score is computed in Python."""

    technical: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    behavioral: int = Field(ge=0, le=100)
    career: int = Field(ge=0, le=100)
    eligibility_gate: Literal["PASS", "FAIL", "FLAG"]
    eligibility_note: str = Field(max_length=1200)
    location_verdict: Literal["PASS", "FAIL", "FLAG"]
    location_note: str = Field(max_length=1200)
    language_gate: Literal["PASS", "FAIL", "FLAG"]
    language_note: str = Field(max_length=1200)
    strengths: list[str] = Field(min_length=1, max_length=3)
    gaps: list[str] = Field(min_length=1, max_length=3)
    evidence: JobEvaluationEvidence


class ApplicationKeyword(InputSchema):
    term: str = Field(min_length=1, max_length=200)
    priority: str = Field(min_length=1, max_length=80)


class ApplicationDraftOutput(InputSchema):
    """Job-specific source documents; claims are checked before writing."""

    cv_source: str = Field(min_length=500, max_length=60_000)
    cover_letter_source: str = Field(min_length=300, max_length=30_000)
    tailoring_decisions: list[str] = Field(min_length=3, max_length=8)
    keywords: list[ApplicationKeyword] = Field(max_length=40)
    form_answers: str = Field(max_length=30_000)


class ApplicationReviewOutput(InputSchema):
    approved: bool
    issues: list[str] = Field(max_length=30)
    summary: str = Field(min_length=1, max_length=2000)


class ResearchSource(InputSchema):
    url: HttpUrl | None = None
    notes: str = Field(default="", max_length=3000)


class InterviewHook(InputSchema):
    fact: str = Field(min_length=5, max_length=500)
    relevance: str = Field(min_length=3, max_length=500)
    url: HttpUrl


class InterviewerAngle(InputSchema):
    name: str = Field(min_length=2, max_length=200)
    public_role: str = Field(default="", max_length=200)
    likely_focus: str = Field(min_length=3, max_length=500)
    url: HttpUrl


class InterviewResearchOutput(InputSchema):
    website: ResearchSource = Field(default_factory=ResearchSource)
    reviews: ResearchSource = Field(default_factory=ResearchSource)
    linkedin: ResearchSource = Field(default_factory=ResearchSource)
    media: ResearchSource = Field(default_factory=ResearchSource)
    network_contacts_note: str = Field(default="", max_length=2000)
    hooks: list[InterviewHook] = Field(default_factory=list, max_length=5)
    interviewer_angles: list[InterviewerAngle] = Field(default_factory=list, max_length=5)


class InterviewQuestion(InputSchema):
    question: str = Field(min_length=5, max_length=500)
    reason: str = Field(min_length=3, max_length=800)
    answer_outline: str = Field(min_length=5, max_length=1800)


class InterviewStarAnswer(InputSchema):
    title: str = Field(min_length=3, max_length=200)
    competency: str = Field(min_length=2, max_length=150)
    situation: str = Field(min_length=2, max_length=1000)
    task: str = Field(min_length=2, max_length=1000)
    action: str = Field(min_length=2, max_length=1600)
    result: str = Field(min_length=2, max_length=1000)
    source_refs: list[str] = Field(min_length=1, max_length=5)
    existing_example: bool


class InterviewConsistencyClaim(InputSchema):
    claim: str = Field(min_length=3, max_length=500)
    likely_probe: str = Field(min_length=3, max_length=500)
    source_document: str = Field(min_length=3, max_length=100)


class InterviewPrepOutput(InputSchema):
    likely_questions: list[InterviewQuestion] = Field(min_length=4, max_length=12)
    star_answers: list[InterviewStarAnswer] = Field(min_length=2, max_length=8)
    consistency_claims: list[InterviewConsistencyClaim] = Field(min_length=1, max_length=12)
    tough_questions: list[InterviewQuestion] = Field(min_length=2, max_length=6)
    questions_to_ask: list[str] = Field(min_length=4, max_length=6)
    logistics: list[str] = Field(max_length=8)
    mock_questions: list[str] = Field(min_length=5, max_length=8)


class MockInterviewFeedback(InputSchema):
    worked: list[str] = Field(min_length=1, max_length=4)
    improve: list[str] = Field(min_length=1, max_length=4)
    star_example: str = Field(min_length=2, max_length=300)
    concise_coaching: str = Field(min_length=5, max_length=1000)


class InterviewReviewOutput(InputSchema):
    approved: bool
    issues: list[str] = Field(max_length=20)
    summary: str = Field(min_length=1, max_length=1500)


class ApplicationCreate(InputSchema):
    candidate_id: UUID
    job_id: UUID
    status: ApplicationStatus = ApplicationStatus.DRAFTED
    applied_at: AwareDatetime | None = None
    followup_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_submission(self):
        if self.status == ApplicationStatus.DRAFTED and self.applied_at is not None:
            raise ValueError("A drafted application has not been submitted.")
        if self.status == ApplicationStatus.APPLIED and self.applied_at is None:
            raise ValueError("An applied application requires its actual submission date.")
        return self
