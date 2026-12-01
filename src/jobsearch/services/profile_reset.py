"""Prepare a reversible, canonical reset of candidate-personalized methodology fields."""

import re
from pathlib import Path

from jobsearch.core.exceptions import ConfigurationError

FILES = {
    "profile": ".claude/skills/job-application-assistant/01-candidate-profile.md",
    "behavior": ".claude/skills/job-application-assistant/02-behavioral-profile.md",
    "writing": ".claude/skills/job-application-assistant/03-writing-style.md",
    "evaluation": ".claude/skills/job-application-assistant/04-job-evaluation.md",
    "cv": ".claude/skills/job-application-assistant/05-cv-templates.md",
    "letter": ".claude/skills/job-application-assistant/06-cover-letter-templates.md",
    "interview": ".claude/skills/job-application-assistant/07-interview-prep.md",
    "queries": ".claude/skills/job-scraper/search-queries.md",
}

PROFILE_BODY = """# Candidate Profile

<!-- Run /setup to populate this file -->

## Identity

### Languages

| Language | Level | Notes |
|----------|-------|-------|

## Education

## Professional Experience

## Independent Projects

## Technical Skills

## Publications

## Awards

## References
"""
BEHAVIOR_BODY = """# Behavioral Profile

<!-- Run /setup to populate this file -->

## Overview

## Core Behavioral Drives

## Strongest Behaviors

## How You Work Best

## Growth Areas (frame positively in applications)

## Mapping to Job Posting Language

## Management Style Preferences

## Using This in Applications
"""
FENCE = chr(96) * 3


def _frontmatter(text: str) -> tuple[str, str]:
    match = re.match(r"\A(---\r?\n.*?\r?\n---\r?\n)(.*)\Z", text, re.S)
    if not match:
        raise ConfigurationError("Profile reset stopped: missing framework-version frontmatter.")
    return match.group(1), match.group(2)


def _replace_section(text: str, heading: str, replacement: str, next_heading: str) -> str:
    pattern = rf"(?ms)^## {re.escape(heading)}[^\n]*\n.*?(?=^## {re.escape(next_heading)}\b)"
    updated, count = re.subn(pattern, replacement, text, count=1)
    if count != 1:
        raise ConfigurationError(f"Profile reset stopped: section not found: {heading}.")
    return updated


def _remove_section(text: str, heading: str) -> str:
    return re.sub(rf"(?ms)^## {re.escape(heading)}[^\n]*\n.*?(?=^## |\Z)", "", text)


def _reset_evaluation(text: str) -> str:
    replacements = {
        r"(?m)^\*\*Strong match areas:\*\*.*$": "**Strong match areas:** [YOUR_PRIMARY_SKILLS]",
        r"(?m)^\*\*Moderate match areas:\*\*.*$": (
            "**Moderate match areas:** [YOUR_SECONDARY_SKILLS]"
        ),
        r"(?m)^\*\*Weak match areas:\*\*.*$": "**Weak match areas:** [SKILLS_YOU_LACK]",
        r"(?m)^\*\*Strong:\*\*.*$": "**Strong:** [YOUR_DIRECT_EXPERIENCE_DOMAINS]",
        r"(?m)^\*\*Moderate:\*\*.*$": "**Moderate:** [YOUR_ADJACENT_EXPERIENCE]",
        r"(?m)^\*\*Entry-level:\*\*.*$": "**Entry-level:** [ROLES_WITH_LIMITED_EXPERIENCE]",
        r"(?m)^- Tasks that energize:.*$": "- Tasks that energize: [YOUR_ENERGIZING_TASKS]",
        r"(?m)^- Tasks that drain:.*$": "- Tasks that drain: [YOUR_DRAINING_TASKS]",
        r"(?m)^- \*\*Security\*\*:.*$": "- **Security**: [YOUR_FINANCIAL_SITUATION_CONTEXT]",
        r"(?m)^- \*\*Flexibility\*\*:.*$": "- **Flexibility**: [YOUR_SCHEDULE_CONSTRAINTS]",
        r"(?m)^- \*\*Professional development\*\*:.*$": (
            "- **Professional development**: [YOUR_GROWTH_PRIORITIES]"
        ),
    }
    for pattern, replacement in replacements.items():
        text = re.sub(pattern, replacement, text)
    text = re.sub(
        r"(?ms)(^\*\*Career goals:\*\*\s*\n)(?:- .*\n){0,3}",
        r"\1- [YOUR_CAREER_GOAL_1]\n- [YOUR_CAREER_GOAL_2]\n- [YOUR_CAREER_GOAL_3]\n",
        text,
    )
    return _remove_section(text, "Calibration from Past Applications")


def _reset_cv(text: str) -> str:
    begin = "**Create 2-3 profile statement templates for your main role types:**"
    end = "Statements labeled *[Used for: <company>_<role>]*"
    first, last = text.find(begin), text.find(end)
    if first < 0 or last < first:
        raise ConfigurationError(
            "Profile reset stopped: CV profile statement boundaries are missing."
        )
    text = (
        text[:first]
        + begin
        + "\n\n<!-- SETUP: These are populated based on your background -->\n\n"
        + text[last:]
    )
    for pattern, value in (
        (r"(?m)^\s*pdftitle=.*$", "    pdftitle={[YOUR_NAME] - CV},"),
        (r"(?m)^\\name\{.*$", r"\name{[FIRST_NAME]}{[LAST_NAME]}"),
        (r"(?m)^\\address\{.*$", r"\address{[YOUR_ADDRESS]}{}{}"),
        (r"(?m)^\\phone\[mobile\]\{.*$", r"\phone[mobile]{[YOUR_PHONE]}"),
        (r"(?m)^\\email\{.*$", r"\email{[YOUR_EMAIL]}"),
        (
            r"(?m)^\\extrainfo\{.*$",
            r"\extrainfo{\href{[YOUR_LINKEDIN_URL]}{LinkedIn}, \href{[YOUR_GITHUB_URL]}{GitHub}}",
        ),
    ):
        text = re.sub(pattern, lambda _match, replacement=value: replacement, text)
    return text


def _query_blocks() -> str:
    return f"""### Priority 1: [YOUR_PRIMARY_ROLE_TYPE]

These match your strongest and most desired career direction.

#### Plain terms (portal CLIs)

{FENCE}
[YOUR_PRIMARY_JOB_TITLE_1]
[YOUR_PRIMARY_JOB_TITLE_2]
[YOUR_KEY_SKILL]
{FENCE}

#### WebSearch-only (site fallback)

{FENCE}
site:[YOUR_JOB_BOARD] "[YOUR_PRIMARY_JOB_TITLE_1]" [YOUR_CITY]
site:[YOUR_JOB_BOARD] "[YOUR_PRIMARY_JOB_TITLE_2]" [YOUR_CITY]
site:[YOUR_JOB_BOARD] "[YOUR_KEY_SKILL]" [YOUR_CITY]
site:linkedin.com/jobs "[YOUR_PRIMARY_JOB_TITLE_1]" [YOUR_COUNTRY]
{FENCE}

### Priority 2: [YOUR_DOMAIN_EXPERTISE]

These match your domain expertise.

#### Plain terms (portal CLIs)

{FENCE}
[YOUR_DOMAIN_KEYWORD_1]
[YOUR_DOMAIN_KEYWORD_2]
{FENCE}

#### WebSearch-only (site fallback)

{FENCE}
site:[YOUR_JOB_BOARD] [YOUR_DOMAIN_KEYWORD_1] [YOUR_CITY] OR [YOUR_REGION]
site:[YOUR_JOB_BOARD] [YOUR_DOMAIN_KEYWORD_2] [YOUR_COUNTRY]
site:linkedin.com/jobs [YOUR_DOMAIN_KEYWORD_1] [YOUR_CITY] [YOUR_COUNTRY]
{FENCE}

### Priority 3: [YOUR_ADJACENT_ROLE_TYPE]

Adjacent roles you could pivot into.

#### Plain terms (portal CLIs)

{FENCE}
[YOUR_ADJACENT_TITLE_1]
[YOUR_ADJACENT_TITLE_2]
{FENCE}

#### WebSearch-only (site fallback)

{FENCE}
site:[YOUR_JOB_BOARD] "[YOUR_ADJACENT_TITLE_1]" [YOUR_KEY_SKILL] [YOUR_CITY]
site:[YOUR_JOB_BOARD] "[YOUR_ADJACENT_TITLE_2]" [YOUR_KEY_SKILL] [YOUR_CITY]
{FENCE}

### Priority 4: Broader Technical / Consulting

Wider net for general technical roles.

#### Plain terms (portal CLIs)

{FENCE}
[YOUR_KEY_SKILL] developer
technical consultant
{FENCE}

#### WebSearch-only (site fallback)

{FENCE}
site:[YOUR_JOB_BOARD] [YOUR_KEY_SKILL] developer [YOUR_CITY]
site:linkedin.com/jobs "[YOUR_KEY_SKILL] developer" [YOUR_CITY]
site:[YOUR_JOB_BOARD] "technical consultant" [YOUR_DOMAIN] [YOUR_CITY]
{FENCE}

"""


def _reset_queries(text: str) -> str:
    sites = """## Search Sites

Primary (your market's job boards - scaffold one with /add-portal):
- **[YOUR_JOB_BOARD]** - your market's largest general job board
- **linkedin.com/jobs** - LinkedIn job listings (filter: [YOUR_COUNTRY] / [YOUR_CITY]); also
  covered by the community linkedin-search CLI once installed
- **[YOUR_INDUSTRY_JOB_BOARD]** - a niche/industry board for your field (optional)
- **[YOUR_ADDITIONAL_JOB_BOARD]** - another major board for your market (optional)

Secondary (company career pages via Google):
- Direct Google searches with site: filters for known target companies

"""
    text = _replace_section(text, "Search Sites", sites, "Query Categories")
    match = re.search(r"(?m)^### Priority 1:.*?(?=^## Location Filter\b)", text, re.S)
    if not match:
        raise ConfigurationError("Profile reset stopped: query category section was not found.")
    text = text[: match.start()] + _query_blocks() + text[match.end() :]
    location = """## Location Filter

When evaluating results, verify the job location is within reasonable commute distance from your
home. Define acceptable areas:
- [YOUR_CITY] and surrounding areas
- [ACCEPTABLE_AREA_1]
- [ACCEPTABLE_AREA_2]
- [BORDERLINE_AREA] (borderline - ~X min by transit)
- [TOO_FAR_AREA] (too far)

"""
    return _replace_section(text, "Location Filter", location, "Language Filter")


def build_profile_reset(root: Path) -> dict[str, str]:
    """Prepare all canonical profile reset changes without modifying any file."""
    current = {}
    workspace = root.resolve()
    for relative in FILES.values():
        path = root / relative
        if path.is_symlink() or not path.resolve().is_relative_to(workspace):
            raise ConfigurationError(
                "Profile reset stopped: a canonical target is a symlink or outside the workspace."
            )
        try:
            current[relative] = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            raise ConfigurationError(
                "Profile reset stopped: a canonical file cannot be read."
            ) from None
    updated = {}
    for relative, content in current.items():
        if relative == FILES["queries"] and not content.startswith("---\n"):
            front, body = "", content
        else:
            front, body = _frontmatter(content)
        if relative == FILES["profile"]:
            body = PROFILE_BODY
        elif relative == FILES["behavior"]:
            body = BEHAVIOR_BODY
        elif relative == FILES["writing"]:
            body = _remove_section(body, "Patterns Observed in Past Applications")
        elif relative == FILES["evaluation"]:
            body = _reset_evaluation(body)
        elif relative == FILES["cv"]:
            body = _reset_cv(body)
        elif relative == FILES["letter"]:
            body = re.sub(
                r"(?m)^\\namesection\{.*$",
                lambda _match: (
                    r"\namesection{}{\Huge{[YOUR_NAME]}}{  "
                    r"\href{mailto:[YOUR_EMAIL]}{[YOUR_EMAIL]} | [YOUR_PHONE] |  "
                    r"\urlstyle{same}\href{[YOUR_LINKEDIN_URL]}{LinkedIn}"
                ),
                body,
            )
            body = re.sub(r"(?m)^\\signature\{.*$", lambda _match: r"\signature{[YOUR_NAME]}", body)
        elif relative == FILES["interview"]:
            body = _replace_section(
                body,
                "Ready-Made STAR Examples",
                "## Ready-Made STAR Examples\n\n"
                "<!-- Run /setup to populate STAR examples from your actual experience -->\n\n",
                "Common Tough Questions",
            )
            body = _remove_section(body, "STAR Candidates (Complete Manually)")
        elif relative == FILES["queries"]:
            body = _reset_queries(body)
        updated[relative] = front + body
    return {
        relative: content for relative, content in updated.items() if content != current[relative]
    }
