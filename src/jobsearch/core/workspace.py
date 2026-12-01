"""Pointers to canonical specifications, never copies or executable shell instructions."""

from pathlib import Path

from jobsearch.core.exceptions import ConfigurationError

WORKFLOWS = {
    "setup": (".claude/commands/setup.md", 2),
    "scrape": (".claude/skills/job-scraper/SKILL.md", 3),
    "rank": (".claude/commands/rank.md", 4),
    "outcome": (".claude/commands/outcome.md", 5),
    "apply": (".claude/commands/apply.md", 6),
    "interview": (".claude/commands/interview.md", 7),
    "gmail-sync": (".claude/commands/gmail-sync.md", 8),
    "notion-sync": (".claude/commands/notion-sync.md", 8),
    "html-report": (".claude/commands/html-report.md", 9),
    "expand": (".claude/commands/expand.md", 9),
    "upskill": (".claude/skills/upskill/SKILL.md", 9),
    "add-template": (".claude/commands/add-template.md", 9),
    "add-portal": (".claude/commands/add-portal.md", 9),
    "reset": (".claude/commands/reset.md", 9),
}
PROFILE_SOURCES = (
    "CLAUDE.md",
    ".claude/skills/job-application-assistant/01-candidate-profile.md",
    "cv/main_example.tex",
)
PROFILE_TARGETS = (
    ".claude/skills/job-application-assistant/01-candidate-profile.md",
    ".claude/skills/job-application-assistant/02-behavioral-profile.md",
    ".claude/skills/job-application-assistant/04-job-evaluation.md",
    ".claude/skills/job-application-assistant/05-cv-templates.md",
    ".claude/skills/job-application-assistant/06-cover-letter-templates.md",
    ".claude/skills/job-application-assistant/07-interview-prep.md",
    "CLAUDE.md",
    "cv/main_example.tex",
    ".claude/skills/job-scraper/search-queries.md",
)
METHODOLOGY = tuple(
    f".claude/skills/job-application-assistant/{filename}.md"
    for filename in (
        "02-behavioral-profile",
        "03-writing-style",
        "04-job-evaluation",
        "05-cv-templates",
        "06-cover-letter-templates",
        "07-interview-prep",
        "08-application-forms",
        "09-web-research",
    )
)
CANONICAL_PATHS = frozenset(
    [*PROFILE_SOURCES, *METHODOLOGY, *(value[0] for value in WORKFLOWS.values())]
)


def canonical_path(root: Path, relative: str) -> Path:
    if relative not in CANONICAL_PATHS:
        raise ConfigurationError("Path is not a registered canonical specification.")
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ConfigurationError("Canonical sources must remain inside the workspace.")
    return path


def missing_sources(root: Path) -> list[str]:
    return [name for name in sorted(CANONICAL_PATHS) if not canonical_path(root, name).is_file()]


def validate_workspace(root: Path) -> None:
    if missing_sources(root):
        raise ConfigurationError(
            "Canonical workspace files are missing. "
            "Use --workspace with the AI Job Search checkout."
        )


def read_source(root: Path, relative: str) -> str:
    try:
        return canonical_path(root, relative).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        raise ConfigurationError("Cannot read the selected canonical source.") from None
