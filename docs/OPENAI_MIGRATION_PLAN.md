# OpenAI migration plan and checklist

Approved sequence: audit followed by ten incremental implementation phases. Each
phase needs executable output and relevant checks before being marked complete.
Phase 1 implementation was authorized after the read-only audit.

| Phase | Scope | Completion gate | State |
|---|---|---|---|
| 1 | Package, CLI, config, OpenAI client boundary, SQLite/models/schemas, migrations, logs | Editable and wheel installation, safe init/status, contracts, regression checks | Complete locally |
| 2 | Candidate resume parsing, typed extraction, reviewed approval and versioning | Approved facts persist and reload; rejected claims do not | Complete locally |
| 3 | Job import/search, adapters, normalization, dedup, source errors | Idempotent collection and isolated source failures | Complete with Greenhouse |
| 4 | Eligibility, evaluation, scoring, cache, evidence | Expected scores/vetoes and versioned cache invalidation | Complete with live Greenhouse posting and OpenAI |
| 5 | Application tracker, history, follow-ups, deadlines | Draft/submission distinction, preserved legacy records | Implemented and verified with a sample legacy tracker |
| 6 | Fit approval, CV/letter, review, compile, ATS, archives, form answers | Grounded content, declared page limits, mechanical and visual PDF checks | Implemented and verified on a synthetic application |
| 7 | Verified research, stage-specific prep, STAR and mock sessions | Consistency with submitted documents and resumable practice | Verified on a synthetic application |
| 8 | Gmail suggestions/approved updates and Notion upserts | Authorized live verification, ambiguity handling, no duplicate sync | Mock API checks passed; live credentials pending |
| 9 | Report CLI, enrichment, learning plans, template/portal registration, reset/backup | Working and checked output per remaining workflow | Supported workflows verified; Naukri automated access unavailable |
| 10 | Recovery/security review, installation, documentation, release | Fresh-install end-to-end acceptance | Local checks pass; GitHub CI and package release workflow pending upstream access |

## Phase 1 checklist

- [x] Isolated `openai-migration` branch and local virtual environment.
- [x] `pyproject.toml`, installable src package and console/module entry points.
- [x] Validated non-secret YAML with environment overrides; API key in environment only.
- [x] Explicit OpenAI client, bounded timeouts/retries and privacy-conscious agent config.
- [x] SQLite/MySQL SQLAlchemy candidate snapshots, jobs and application models.
- [x] Pydantic input contracts and canonical status compatibility.
- [x] Packaged Alembic migration, foreign keys, unique job identity, safe repeated upgrade.
- [x] Help, version, init, doctor, workflow coverage and database status/upgrade commands.
- [x] Safe error messages and redacted application logging.
- [x] Final tests, regression totals and installation evidence recorded below.

## Compatibility decisions

- `AGENTS.md` continues to point to `.claude/` and existing candidate sources.
  Runtime adapters use those sources rather than copying methodology into new prompts.
- The existing technical/experience/behavioral/career weights remain the default.
  The blueprint's alternate six-dimension rubric is a later configurable option.
- Preserve canonical tracker statuses. Additional assessment/round details belong
  in events until a deliberate compatible status extension is designed.
- Candidate facts remain canonical in the existing source files; SQLite stores
  approved versioned snapshots. Legacy job/tracker storage stays authoritative
  until backed-up import/cutover. Do not maintain uncontrolled dual writers.
- No automatic applications are submitted. External changes and profile changes
  retain their review/approval steps in their corresponding workflows.
- Model selection is explicit. Budgets, versioned caching, bounded agent turns and
  generation usage/cost records arrive with the first actual AI workflows.
- HTTP checks, prompt-injection boundaries, restricted paths and no model-controlled
  shell execution must survive the migration. Existing Claude settings remain intact;
  they are not treated as the standalone runtime's enforcement layer.

## Initial audit evidence

Original unittest run: 1,024 tests, 41 skipped, no failures. Security guard passed.
Original skill lint could not run without PyYAML. Python 3.14 was available;
LuaLaTeX/XeLaTeX were not on PATH. Bun and pdftotext were available. No portals installed.

## Phase 1 validation

Validated locally on Windows with Python 3.14.6:

- Editable install into the repository's `.venv`: passed; `pip check` found no broken requirements.
- Foundation tests: **40 passed**, with live sockets blocked by the test fixture.
- Original unittest suite: **1,024 run, 1,015 passed, 9 skipped**, no failures.
  Installing the documented development dependencies reduced the original 41 skips.
- Ruff lint and formatting: passed for runtime, foundation tests and wheel verifier.
- Existing security guard and skill/command lint: passed.
- `git diff --check`: passed; private database, .env and virtual environment remain ignored.
- Actual checkout: `jobsearch init`, `db status`, and offline `doctor` passed;
  database revision is `0001_foundation`. Repeated initialization preserved test records.
- Both sdist and wheel built successfully. `scripts/verify_wheel.py` installed the
  wheel into a temporary target, verified imports came from that installed package,
  and ran init/status/doctor against a fresh workspace outside the source checkout.
- Versions exercised: Typer 0.29.2, SQLAlchemy 2.1.9, Alembic 1.20.1,
  Pydantic 2.14.4, OpenAI 2.54.0 and OpenAI Agents SDK 0.20.0.

The new CI matrix is configured for Windows/Linux and Python 3.12/3.14; remote
Actions runs have not been executed or observed. Model inference, live portals,
Gmail/Notion and PDF compilation are outside the completed foundation scope and
must not be inferred from passing local or mocked tests. No OpenAI key/model was
configured for live verification. Nine original tests were skipped; optional
tool/environment-dependent coverage is not claimed as passed.

## Phase 2 validation

- [x] Local PDF, DOCX and UTF-8 text parsing with file type/size/page/text bounds.
- [x] Typed profile extraction with explicit untrusted-resume boundary and bounded agent turns.
- [x] Review-before-save CLI (`profile import`; persistence only with `--approve`).
- [x] Immutable candidate profile/resume version history and repeat-import idempotency.
- [x] Alembic migration backfills existing Phase 1 candidate snapshots.
- [x] Added 6 foundation tests for parsers, guards, approval, versions and missing credentials.
- [x] Existing canonical profile/template files are not rewritten during resume import.
- [x] Live OpenAI extraction and approval were verified on Windows using a synthetic
  resume and an isolated SQLite database.

## Phase 3 implementation

- [x] Entry-point based job-source adapter contract and registry.
- [x] JSON job import, HTTP(S) URL normalization, date/location search filters and local job listing.
- [x] Idempotent deduplication against the new database, legacy seen-job state, tracker and current batch.
- [x] Per-source run history with isolated adapter failures and privacy-safe error types.
- [x] Add a Python adapter for configured public Greenhouse employer boards.
  The live Nexla search and detail API returned posting `4727753005`, and a
  re-import of that detail deduplicated against the search result. The full
  description goes through the canonical HTML posting guard before storage.
- [x] Source isolation was checked with one failed board and one successful
  board in the same search. Community portal skills remain a separate workflow.

## Phase 4 implementation

- [x] Store explicit full posting text separately from search-result descriptions; changed
  full text on a duplicate URL refreshes the posting and makes it eligible for re-ranking.
- [x] Run `tools/posting_guard.py` before evaluation and score only its cleaned output.
- [x] Add typed OpenAI evaluation output with evidence, strengths/gaps and eligibility,
  location and language gates; compute weighted totals and verdict bands deterministically.
- [x] Veto eligibility, location or language FAIL results from the shortlist; retain FLAGs
  with notes for the user's review.
- [x] Cache by profile fingerprint, original posting fingerprint, canonical rubric hash,
  configured model and evaluator version; score only guard-cleaned text and persist evidence.
- [x] Add `jobs rank` with focus, `--all`, `--limit` and `--top` options; applied jobs
  are excluded and expired stored deadlines are swept.
- [x] Live scoring and cache reuse were verified against a GlobalLogic Python Developer
  posting and a synthetic candidate.
- [x] Live Greenhouse search-to-rank was verified on the Nexla posting in a
  temporary SQLite database using a synthetic profile. The second ranking reused
  the cached evaluation. The evaluator uses a strict evidence schema and a
  new cache version. Use `jobs rank --all` to refresh earlier evaluations.
- [x] Regression checks cover cache invalidation when the fetched description
  changes and exclusion of a high-scoring job with a failed location gate.

## Phase 5 implementation

- [x] Track stored jobs as drafted or submitted applications; actual submission date is
  required when leaving drafted status.
- [x] Add append-only events for status changes, interview stages, feedback, and follow-ups;
  store scheduled interview times, recruiter/contact, and application channel.
- [x] Keep current status and history in the relational database; preserve the canonical
  outcome archive format and write a local `outcome.md` without overwriting submitted files.
- [x] List pipeline activity, show follow-up reminders after the selected quiet interval,
  and enforce a maximum of two logged follow-ups.
- [x] Preview stale applications and require explicit CLI confirmation before setting
  `no_response` and updating the archive.
- [x] Preview and approve a legacy CSV import through `outcome import-legacy`. Preserve
  the original row values, link existing applications where unambiguous, and skip an
  unchanged row on re-import. Historical applications can retain an unknown date.
- [x] Verify sample CSV import, repeat import, correction of an unknown date, and
  database-backed reporting. The workspace currently has no legacy tracker to migrate.

## Phase 6 implementation

- [x] Require a current Phase 4 fit evaluation and explicit `--approve-fit`; hard-failed
  eligibility, location, or language gates stop drafting.
- [x] Draft from the approved profile snapshot/resume and canonical candidate files, with
  separate Drafter and factual Reviewer agents; no unsupported company research claims.
- [x] Produce versioned stock moderncv/XeLaTeX source files, record SHA-256/document
  versions, archive guarded posting text, and optionally create grounded form answers.
- [x] Provide separate compile command with shell escape disabled, required page-count
  checks, extractable-text minimums, and keyword coverage from PDF text.
- [x] MiKTeX is installed for the Windows user. Python drafting and compilation can use
  the registered `single-column` CV layout and its recorded compiler and page count.
- [x] Verified the live import, rank, fit evaluation, draft, review, compile, and
  local tracking flow on Windows using a synthetic profile and the employer's
  GlobalLogic posting IRC307305. Both generated PDFs fit on one page and were
  visually inspected. The tracker recorded the draft and a simulated submission
  in the isolated database for interview verification.
- [x] `apply archive-submission` previews and records copies of the files actually sent,
  keyed by application ID and protected by SHA-256. Repeat approval of the same bytes is
  safe. The workspace has no actual submitted CV or letter to archive.

## Phase 7 implementation

- [x] Require an open tracked application and archived or stored full posting text; use
  submitted CV/cover-letter copies where available and clearly flag missing archives.
- [x] Add stage/date/format/interviewer-specific prep with company research, source-linked
  hooks, fit gaps, prior feedback, STAR mapping and consistency review.
- [x] Save versioned prep packs in the application archive and record their source context
  and mock questions in the database; preserve newly assembled STAR examples in the pack.
- [x] Add resumable mock sessions with append-only answers and per-answer AI coaching.
- [x] Add migration 0007 for prep context and mock sessions/turns.
- [x] Live research returned company sources for the synthetic application. The
  final acceptance run reused that research cache and generated an approved prep
  pack. Mock start, live coaching, answer persistence, and resume at the second
  question passed against the generated pack.
- [x] Prep prioritizes the verified archive for the selected application and flags
  missing or damaged copies. Both archived PDFs passed byte and source checks. The
  live OpenAI reviewer approved a prep pack generated from the synthetic submitted files.
  The automated regression check also verifies modified-file detection.

## Phase 8 implementation

- [x] Add optional Gmail read-only API search with full-message fetch, company matching,
  conservative signal classification, deduplicated pending proposals, and explicit approve/skip.
- [x] Require the actual submission date before approving a signal for a drafted application;
  approved changes append application history through the Phase 5 outcome service.
- [x] Add one-way Notion database discovery/creation, schema extension, key-first and exact-URL
  upsert, status precedence, property refresh, expired-only updates, and opt-in body rebuild.
- [x] Keep sync state in the private `.jobsearch/` data directory; never sync CV/letter contents.
- [x] Mock API checks cover Gmail repeat scans and conflicting proposals, and Notion
  create/sync, unchanged rows, and summary rebuild with personal notes preserved.
- [ ] Verify Gmail OAuth and Notion permissions against authorized accounts. The
  workspace has no configured Gmail OAuth credentials or Notion integration token.

## Phase 9 implementation

- [x] `workspace report` calls the canonical offline HTML renderer and validates
  `.html` output paths. It can explicitly select the legacy CSV or Python database.
- [x] `workspace backup` creates a ZIP with candidate/workflow files and a
  consistent SQLite snapshot; it refuses to claim a complete MySQL backup.
- [x] `workspace restore` previews a ZIP restore, checks allowlisted paths and SQLite
  integrity, creates a pre-restore backup, and requires `--confirm RESTORE`.
- [x] `workspace reset-documents` inventories entries first and requires the
  literal `--confirm RESET` before deleting user files; folder scaffolding and
  `.gitkeep` files are preserved.
- [x] `workspace reset-profile` previews the eight canonical target files, preserves
  framework instructions/frontmatter, creates a pre-reset ZIP, and requires
  `--confirm RESET` before writing.
- [x] `profile expand` scans candidate profile/documents and builds a private,
  web-researched proposal; `profile expand-apply` writes only selected categories
  after explicit approval. Verified live proposal generation and idempotent
  application of two reviewed entries in an isolated workspace.
- [x] `workspace upskill` merges tracker/ranked jobs, applies score and veto
  exclusions, searches current resources, and writes a dated report. Verified
  the live targeted report path against the employer posting in the isolated workspace.
- [x] `template list/use` lists manifests and switches the managed activation block.
- [x] `portal list` shows configured public Greenhouse boards and installed community
  portal skills. The Nexla board was verified through search, detail, and ranking.
- [x] A profile-agnostic CV template based on the supplied PDF's first-page
    visual layout is registered and active at `templates/cv/single-column/`.
    A filled dummy-data fixture compiled to one A4 page and the rendered output
    was reviewed. The canonical `/apply` workflow and Python CV drafting read
    the activation block below the guide title.
- [x] The manual job import was checked with a temporary SQLite database.
    It persists full posting text and records import history. Re-importing
    the same posting is counted as a duplicate.
- [ ] Automated search for the selected Naukri India/English portal remains unavailable.
    The repository robots gate reports the `Python developer` search path disallowed.
    A manual posting import is documented in `docs/drafts/naukri-search/README.md`.

## Phase 10 implementation

- [x] Add allowlisted ZIP restore with path/symlink/size checks, preview, explicit
  confirmation, SQLite-only handling, and an automatic pre-restore backup.
- [x] Verified backup, restore preview, pre-restore backup, and actual restore on
  Windows against an isolated SQLite workspace. Backup refuses to overwrite an existing
  ZIP. Restore rejects ambiguous and unsafe entry names.
- [x] Update README, architecture, feature inventory, setup instructions, and add
  recovery/privacy/security and release-candidate guidance.
- [x] Preserve environment-only secrets and personal-data ignore rules; existing
  security guards and Windows/Linux CI cover repository permission, packaging, and
  install boundaries.
- [x] Record OpenAI token usage by model and workflow, with optional estimates based
  on configured token rates. No request or response body is stored in the usage table.
  A live synthetic request recorded 10 input and 5 output tokens. The costing test
  covers cached input and partial estimate coverage.
- [x] Final local Ruff lint/format, Python compile, security guard, skill lint and
  package build and `pip check` completed successfully.
- [x] Windows verification passed with 59 foundation tests and 1,127 legacy tests
  run (1,095 passed, 32 skipped) after merging the latest master commit.
- [x] The wheel installation smoke check covers package discovery and migrations
  through revision `0009_openai_usage` from the installed wheel.
- [x] Add the manual GitHub Release workflow for Python wheel/source assets. It
  restricts publishing to the personal repository's main branch, checks the
  manifest version, and requires successful legacy and Python foundation CI
  for the exact source commit. Workflow execution and publication remain
  pending a successful GitHub Actions run and release dispatch.
- [ ] Remote CI and release publication remain pending. Live portal, Gmail, and
  Notion verification still require permitted access or configured credentials.
