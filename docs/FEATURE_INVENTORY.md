# Feature inventory

Status describes the **standalone Python runtime**, not the original guided workflow.
Canonical specifications remain at the paths below; this inventory does not replace them.

| Workflow | Canonical source | Reuse / new execution | Target phase | Status |
|---|---|---|---|---|
| Setup | `.claude/commands/setup.md` | PDF/DOCX/TXT resume import/proposal, approved profile and source versioning; interview/search paths still pending | 2 | Partial |
| Scrape | `.claude/skills/job-scraper/SKILL.md` | Public Greenhouse employer boards, JSON import, date/location filters, normalization, dedup and source-run logs | 3 | Greenhouse search and detail verified |
| Rank | `.claude/commands/rank.md` | Strict evidence schema, weighted scores and fit gates, cache by profile/posting/rubric/model | 4 | Live Greenhouse-to-OpenAI ranking verified |
| Outcome | `.claude/commands/outcome.md` | Database pipeline, history, interview scheduling, reminders, reviewed legacy CSV import | 5 | Verified with a sample tracker |
| Apply | `.claude/commands/apply.md` | Fit-gated drafting, factual review, versioned LaTeX, compile and ATS checks, per-application archive of submitted files | 6 | Verified on a synthetic application |
| Interview | `.claude/commands/interview.md` | Stage-specific prep with cited research, consistency review, verified submitted-file lookup, resumable mock interviews | 7 | Verified on a synthetic application |
| Gmail sync | `.claude/commands/gmail-sync.md` | Read-only full-message scan, deduplicated application proposals and explicit approval | 8 | Mock API verified; live authorization pending |
| Notion sync | `.claude/commands/notion-sync.md` | Key-first upsert, skip unchanged rows, preserve personal blocks during summary rebuild | 8 | Mock API verified; live authorization pending |
| HTML report | `.claude/commands/html-report.md` | `workspace report` renders the legacy tracker CSV or the configured database, with explicit source selection. | 9 | Verified locally |
| Expand | `.claude/commands/expand.md` | Source scan, web-researched private proposal, selected-category approved append | 9 | Available; profile fields need review |
| Upskill | `.claude/skills/upskill/SKILL.md` | Tracker/ranked merge, vetoes/weights, web resources and dated report | 9 | Live targeted report verified |
| Add template | `.claude/commands/add-template.md` | List and switch registered manifests. Python drafting uses compatible LaTeX CV templates and records their compile settings. | 9 | Verified for `single-column` |
| Add portal | `.claude/commands/add-portal.md` | List configured Greenhouse boards and installed portal skills. Manual Naukri postings import through the normal JSON job intake. | 9 | Greenhouse verified; automated Naukri search disallowed |
| Reset | `.claude/commands/reset.md` | Private SQLite backup/restore and previewed profile/document resets with explicit confirmation | 9 | Available; profile scope excludes canonical resume DB snapshot |
| OpenAI usage | Shared Python OpenAI integration | `workspace usage` groups recorded token counts and optional rate-based estimates by model and workflow. | 10 | Available |
| Python package release | `.github/workflows/jobsearch-package-release.yml` | Build and verify the versioned wheel, check both workflows on the exact upstream master commit, and attach wheel/source assets to a GitHub Release | 10 | Locally validated; upstream CI and run pending |

Additional methodology includes application form answers and character-limited pitches
(`08-application-forms.md`); preserve this during the application generation phase.
No existing feature is removed by Phase 1. Expanded reset scopes, alternate scoring
rubrics and additional statuses are product changes, not automatic parity assumptions.

Foundation capabilities: executable CLI, YAML/environment configuration, local readiness
checks, explicit OpenAI client configuration, initial models/input schemas, Alembic
initialization and schema status. See the migration checklist for validation evidence.
