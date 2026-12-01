# Standalone OpenAI runtime: implementation guide

This package adds a Python CLI to the existing AI Job Search checkout. It provides
the standalone runtime and the implemented phase workflows; several workflows are
still partial or depend on user data and external services. Run `jobsearch workflows`
to see each workflow's current status and canonical source path.

## Install on Windows

Requires Python 3.12 or newer. From the checkout:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\jobsearch.exe --help
.\.venv\Scripts\jobsearch.exe init
.\.venv\Scripts\jobsearch.exe db status
.\.venv\Scripts\jobsearch.exe doctor
```

Linux/macOS: use `.venv/bin/python` and `.venv/bin/jobsearch` instead.
Activation is optional; using the environment's executable avoids changing your shell.
`python -m jobsearch` is equivalent to `jobsearch` in the installed environment.

The default database is `.jobsearch/jobsearch.db`, ignored by Git. Initialization
is repeatable and preserves existing records. It refuses unmanaged/incompatible
databases; no legacy CSV/JSON import or destructive reset runs in Phase 1.
MySQL is also supported with the `mysql+pymysql` driver. Set
`JOBSEARCH_DATABASE_URL` to a database that already exists, then run `jobsearch init`
to apply the packaged migrations. Switching from SQLite leaves the SQLite file
untouched and does not copy its records to MySQL.

For XAMPP, start MySQL and create the target database first, for example in
phpMyAdmin or the MySQL console:

    CREATE DATABASE ai_job_search CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

Add your MySQL username and URL-encoded password to the connection URL if needed.

## Configuration

Precedence: built-in defaults, `config/settings.yaml` (or `--config`), then process
environment variables. The checkout is found by walking up from the current directory;
use `jobsearch --workspace 'C:\xampp\htdocs\ai-job-search' doctor` from elsewhere.
Relative config and storage paths resolve against the workspace, never the shell's
current subdirectory. An explicit missing config file is an error.

Supported environment variables are documented in `.env.example`. The CLI deliberately
does **not** auto-load `.env` or modify your persistent environment. Set values in
the shell which launches the CLI:

```powershell
$env:JOBSEARCH_DATABASE_URL = 'mysql+pymysql://root:@127.0.0.1:3306/ai_job_search?charset=utf8mb4'
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\jobsearch.exe init
.\.venv\Scripts\jobsearch.exe doctor
```

Normal init/help/status/doctor commands make no OpenAI calls and require no key.
`doctor --check-openai` explicitly performs an authenticated model-metadata GET;
it does not run generation or send profile data. Success checks authentication/model
metadata access, not Responses inference, billing readiness, or end-to-end agent behavior.
Select a Responses-capable model available to your API project; no model or cost is assumed.
OpenAI's endpoint is fixed; ambient `OPENAI_BASE_URL` is not used.

The future agent runtime's provided `create_agent_run_config` disables SDK tracing,
excludes sensitive trace content, and sets Responses `store=False`. These settings
do not mean the inference request stays local. API keys are excluded from settings
serialization; errors do not echo OpenAI response bodies. Only metadata is logged.

Candidate source files remain canonical under `AGENTS.md`. Phase 2 adds an explicit
resume import proposal; only after `--approve` does the configured database store a
versioned approved snapshot and the source text/hash. Import never rewrites the tracked
profile/template files. `profile show` displays the approved database snapshot and
imported source history.
The profile is private in the configured database. `init` never extracts or populates
a profile.

## Candidate profile import

Initialize the database, then set the API key and an available model in the current
PowerShell session. Import first displays a typed proposal and does not save it:

```powershell
.\.venv\Scripts\jobsearch.exe init
$env:OPENAI_API_KEY = 'your-api-key'
$env:JOBSEARCH_OPENAI_MODEL = 'your-available-responses-model'
.\.venv\Scripts\jobsearch.exe profile import 'C:\path\to\resume.pdf'
```

Review the full proposal, then repeat the command with `--approve` to store an
immutable profile version and the source resume text locally. If the name was
missing, the command prompts for it after approval. `jobsearch profile show`
displays the current approved snapshot and resume versions. Reimporting the same
resume is idempotent. Supported formats are selectable-text PDF, DOCX and UTF-8
TXT. Scanned PDFs, OCR, LinkedIn exports and interview-based onboarding are not
implemented in this phase. Resume extraction sends the resume text to the configured
OpenAI API; the CLI always shows the proposal before persistence.

## Search and rank public job postings

`jobs search` queries the public Greenhouse Job Board API for each configured
employer and imports the results with their full posting text. It matches all
search terms against job titles. Use `--location` to narrow the list. The
published date filter defaults to the past 14 days. Older posts may still be
open, so choose an earlier `--posted-after` date when needed. Undated results
remain visible.

The workspace starts with `nexla` as an example board in `config/settings.yaml`.
Add employer board tokens under `greenhouse_boards`, or set the comma-separated
`JOBSEARCH_GREENHOUSE_BOARDS` process environment variable. A board token is
the employer segment in its public Greenhouse careers URL. Search covers only
those employer boards. See the [Greenhouse Job Board API](https://docs.greenhouse.io/job-board).

```powershell
.\.venv\Scripts\jobsearch.exe jobs sources
.\.venv\Scripts\jobsearch.exe jobs search "Python" --location "Bengaluru" --posted-after 2026-08-01 --limit 5
.\.venv\Scripts\jobsearch.exe jobs detail nexla 4727753005 --save
.\.venv\Scripts\jobsearch.exe jobs rank --focus "Python" --limit 5 --top 3
```

The detail example uses a specific posting ID. Use a current ID from a
Greenhouse posting URL if that listing closes. `jobs detail` displays the
text and `--save` imports it or refreshes a stored posting with the same URL.
Ranking requires an approved profile and OpenAI credentials. Use `jobs rank
--all` to reconsider already ranked jobs after a model, profile, or rubric change.
The [manual Naukri import](drafts/naukri-search/README.md) also feeds ranking.

## Application tracking and outcomes

The local application pipeline uses the latest approved profile and stored jobs.
`jobs list` shows the job IDs needed to start tracking. Drafted applications do not
have an applied date; set `--applied-on` when marking one as submitted. Status changes,
interview stages, recruiter feedback and follow-ups are kept in append-only event
history. Outcome updates maintain `documents/applications/<company>_<role>/outcome.md`.

```powershell
.\.venv\Scripts\jobsearch.exe jobs list
.\.venv\Scripts\jobsearch.exe outcome track <job-id> --status drafted --channel email --contact "Recruiter Name"
.\.venv\Scripts\jobsearch.exe outcome update <application-id> --status applied --applied-on 2026-11-25
.\.venv\Scripts\jobsearch.exe outcome update <application-id> --status interview --stage technical_interview --stage-state scheduled --scheduled-at 2026-12-01T14:00:00+05:30
.\.venv\Scripts\jobsearch.exe outcome list
.\.venv\Scripts\jobsearch.exe outcome history <application-id>
.\.venv\Scripts\jobsearch.exe outcome followups --days 10
```

After you send a follow-up yourself, log it with `outcome followup <application-id>
--sent`; the CLI does not send messages. `outcome stale --days 60` previews quiet
applications, while `--resolve` asks before changing them to `no_response`.

### Move a legacy tracker into the Python database

Upgrade the database and approve a candidate profile before importing. Start with
a preview, which reports new rows, rows that match an existing application, and
ambiguous or invalid rows. Confirm the import when the preview matches your records.

```powershell
.\.venv\Scripts\jobsearch.exe db upgrade
.\.venv\Scripts\jobsearch.exe outcome import-legacy .\job_search_tracker.csv
.\.venv\Scripts\jobsearch.exe outcome import-legacy .\job_search_tracker.csv --approve
.\.venv\Scripts\jobsearch.exe workspace report --source database
```

The Python workflow retains original CSV field values, including dates without day
precision and document references. A month or year alone leaves the actual submission
date blank. Add a confirmed date later with `outcome update <application-id>
--applied-on YYYY-MM-DD`. Imports preserve existing database statuses and leave the
CSV as a source record. Use the Python database for future application updates after
cutover. Correct any skipped rows and review the preview again before importing them.

## Application documents

Rank the full posting first, review its score and gates, then explicitly approve drafting.
The separate drafter and reviewer agents send the approved candidate material and posting
to the configured OpenAI model. Drafts are versioned in `cv/`, `cover_letters/`, and the
application archive. No application is submitted automatically.

```powershell
.\.venv\Scripts\jobsearch.exe jobs list
.\.venv\Scripts\jobsearch.exe apply evaluate <job-id>
.\.venv\Scripts\jobsearch.exe apply draft <job-id> --approve-fit
.\.venv\Scripts\jobsearch.exe apply draft <job-id> --approve-fit --forms
.\.venv\Scripts\jobsearch.exe apply compile <application-id>
```

Inspect the source and both compiled PDFs yourself before sending. `compile` checks
LaTeX success, the recorded CV page limit and one-page letter, extractable PDF text,
and exact keyword coverage. It cannot assess visual
layout automatically. Add the selected CV engine and XeLaTeX to PATH before compiling.

After you record submission, select the exact versions you sent. The preview gives
the destination and SHA-256 for each file. Add `--approve` after reviewing it.

```powershell
.\.venv\Scripts\jobsearch.exe outcome list
$applicationId = 'paste-the-application-id-here'
.\.venv\Scripts\jobsearch.exe apply archive-submission $applicationId --cv .\sent-cv.pdf --letter .\sent-letter.pdf
.\.venv\Scripts\jobsearch.exe apply archive-submission $applicationId --cv .\sent-cv.pdf --letter .\sent-letter.pdf --approve
```

Either document can be archived on its own. The command records one immutable
copy per document and application. Interview prep uses these copies before any
draft and verifies the stored hashes. PDF or DOCX text must be extractable for
consistency review. For a legacy application, use the tracker references to find
the exact files and confirm them before invoking the archive command.

## Interview preparation and mock practice

Track the application first, then prepare for a specific interview stage. The prep command
uses the stored or archived full job posting, approved candidate profile, recorded
application feedback and available submitted document copies. It researches company
information with web search, reviews the generated pack for grounded claims, then saves a
versioned Markdown file under `documents/applications/`. The research cache lives in
`company_research/` and is reused offline only when it is no more than 30 days old.

```powershell
.\.venv\Scripts\jobsearch.exe outcome list
.\.venv\Scripts\jobsearch.exe interview prepare <application-id> --stage technical_interview --date 2026-12-01 --format video --interviewer "Interviewer Name"
.\.venv\Scripts\jobsearch.exe interview prepare <application-id> --stage phone_screen --offline
.\.venv\Scripts\jobsearch.exe interview mock start <application-id> --stage technical_interview
.\.venv\Scripts\jobsearch.exe interview mock answer <session-id> --answer "Your answer here"
.\.venv\Scripts\jobsearch.exe interview mock resume <session-id>
```

Stage values are `phone_screen`, `technical_interview`, `case_interview`, and `final_round`;
formats are `phone`, `video`, `onsite`, and `unknown`. Only names passed with
`--interviewer` are researched. Answers and coaching are stored in the configured database
so an active mock session can resume. Review the prep file and coaching before relying on
them. Live search/model results and their factual quality have not been verified locally.

## Gmail and Notion sync

Gmail sync reads incoming messages only. It classifies full messages against open tracked
applications and saves proposals locally; no application record changes until `gmail approve`.
Configure a Google OAuth refresh token granted the `gmail.readonly` scope, plus that OAuth
client's ID and secret, in process environment variables. A short-lived access token can be
used for a quick run. Do not put credentials in YAML or commit them.

```powershell
$env:JOBSEARCH_GMAIL_REFRESH_TOKEN = '...'
$env:JOBSEARCH_GMAIL_CLIENT_ID = '...'
$env:JOBSEARCH_GMAIL_CLIENT_SECRET = '...'
.\.venv\Scripts\jobsearch.exe gmail scan
.\.venv\Scripts\jobsearch.exe gmail proposals
.\.venv\Scripts\jobsearch.exe gmail approve <proposal-id>
.\.venv\Scripts\jobsearch.exe gmail approve <proposal-id> --applied-on 2026-11-20
.\.venv\Scripts\jobsearch.exe gmail skip <proposal-id>
```

The explicit date is required for proposals that move a `drafted` application to a submitted
status. Offers are recorded as `offer`; accepting or declining remains a manual outcome.
Proposal state is stored under the private `.jobsearch/` directory.

Notion sync is also optional and one-way. Create an internal Notion integration, share the
destination page/database with it, and set `JOBSEARCH_NOTION_TOKEN`. The command finds a
database named `Job Search Pipeline`; if it cannot find one, pass `--parent-page-id` to create
it under a page you chose. It upserts ranked jobs and all tracked applications by stable key,
refreshes properties, and writes only a small summary and source URL to new page bodies.
CV and cover-letter filenames may sync. Their contents stay local. Repeat sync skips
unchanged properties. Use `--rebuild` to refresh the managed summary while preserving
other page blocks.

```powershell
$env:JOBSEARCH_NOTION_TOKEN = 'secret_...'
.\.venv\Scripts\jobsearch.exe notion sync
.\.venv\Scripts\jobsearch.exe notion sync --parent-page-id <notion-page-id>
.\.venv\Scripts\jobsearch.exe notion sync --min-score 75
.\.venv\Scripts\jobsearch.exe notion sync --all --rebuild
```

Automated checks use mock Gmail and Notion API responses. Live verification requires
authorized credentials and access to the selected mailbox and destination.

`doctor` exits 1 for missing canonical files or a database which is not current.

## OpenAI usage

`jobsearch workspace usage` shows returned OpenAI calls and counts for input, cached
input, and output tokens, grouped by model and workflow. The usage table stores
counts and estimate metadata in the configured database. Prompt and response
contents are excluded.

To enable estimated USD costs, add this mapping to `config/settings.yaml` and
replace the example model and rates with the ones for your API project. Rates
are USD per million tokens and apply to new responses. Leave out the cached
rate when it is unknown. Responses with cached tokens will show an estimate
only when a cached rate was configured at recording time.

```yaml
openai_token_rates:
  example-model:
    input_usd_per_million: 2.00
    cached_input_usd_per_million: 0.20
    output_usd_per_million: 8.00
```

```powershell
.\.venv\Scripts\jobsearch.exe db upgrade
.\.venv\Scripts\jobsearch.exe workspace usage
```

Token estimates exclude tool fees and provider billing adjustments. The API
project's billing view is the source for actual charges.

## Reports, backups, and document reset

Phase 9 adds a CLI entry to the canonical offline HTML report and private ZIP backups.
The report uses the legacy tracker CSV if present and the configured database otherwise.
Select `--source database` after an approved legacy tracker import.
Backups include candidate workflow files, document archives, tracker/job state when
present, and a consistent SQLite snapshot. MySQL backup must currently be made with
`mysqldump`; the CLI refuses to create an incomplete backup for a MySQL configuration.

```powershell
.\.venv\Scripts\jobsearch.exe workspace report
.\.venv\Scripts\jobsearch.exe workspace report --out 'C:\Users\Admin\Desktop\jobs.html'
.\.venv\Scripts\jobsearch.exe workspace backup
.\.venv\Scripts\jobsearch.exe workspace restore '.jobsearch\backups\jobsearch-YYYYMMDD-HHMMSS.zip'
.\.venv\Scripts\jobsearch.exe workspace restore '.jobsearch\backups\jobsearch-YYYYMMDD-HHMMSS.zip' --confirm RESTORE
.\.venv\Scripts\jobsearch.exe workspace reset-profile
.\.venv\Scripts\jobsearch.exe workspace reset-profile --confirm RESET
.\.venv\Scripts\jobsearch.exe workspace reset-documents
.\.venv\Scripts\jobsearch.exe workspace reset-documents --confirm RESET
```

Both reset commands first preview the exact changes. Applying either requires the
literal confirmation token and creates a pre-reset backup. `reset-profile` only resets
personalized fields in the eight candidate/profile methodology files; it preserves
framework rules and does not touch `CLAUDE.md`, `cv/main_example.tex`, documents, or the
database profile snapshot. `reset-documents` preserves the folder scaffold, `.gitkeep`
files, and `documents/README.md`.

Competency enrichment creates a private proposal first; review it, then approve selected
categories explicitly. Upskill research uses the configured OpenAI model with web search
and writes a dated Markdown report:

```powershell
.\.venv\Scripts\jobsearch.exe profile expand
.\.venv\Scripts\jobsearch.exe profile expand-apply --proposal '.jobsearch\proposals\expand-YYYY-MM-DD.json' --category technical_primary --approve
.\.venv\Scripts\jobsearch.exe workspace upskill
.\.venv\Scripts\jobsearch.exe workspace upskill https://example.com/jobs/role
```

Template commands list existing manifests and switch registered templates; template
registration still requires the actual source files and successful compilation. Portal
commands list installed search skills; generating one requires a selected public portal,
market/language, real endpoint investigation, and live search/detail validation:

```powershell
.\.venv\Scripts\jobsearch.exe template list
.\.venv\Scripts\jobsearch.exe template use default
.\.venv\Scripts\jobsearch.exe portal list
```

The canonical `/apply` workflow uses the selected template. Python
`jobsearch apply draft` also supports registered CV templates with a direct
`pdflatex`, `lualatex`, or `xelatex` command, including `single-column`.
`jobsearch apply compile` uses the compiler and page count recorded with that
draft. The Python cover letter continues to use the stock XeLaTeX template.
For Naukri listings found in your browser, use the
[manual job import](drafts/naukri-search/README.md).

See `jobsearch workflows` for the current per-workflow status.

Backup contents, restore safeguards, privacy boundaries, and local release checks are
documented in [Recovery and security](RECOVERY_SECURITY.md).
Missing optional tools/API configuration are reported but do not fail the local
foundation check. PDF generation later requires LuaLaTeX and XeLaTeX (or a registered
custom toolchain). Portal installation remains a separate reviewed operation.

## Verify

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check src tests/foundation scripts/verify_wheel.py
.\.venv\Scripts\python.exe -m ruff format --check src tests/foundation scripts/verify_wheel.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -t .
.\.venv\Scripts\python.exe tools/security_guards.py
.\.venv\Scripts\python.exe tools/lint_skills.py
.\.venv\Scripts\python.exe -m build
.\.venv\Scripts\python.exe scripts/verify_wheel.py
```

Pytest defaults to the new `tests/foundation` suite. The original unittest suite
remains separate and continues to support its original Python versions. CI also
checks Windows and Linux on Python 3.12 and 3.14 for the new runtime.

Official references: [OpenAI quickstart](https://developers.openai.com/api/docs/quickstart),
[Agents SDK](https://openai.github.io/openai-agents-python/),
[tracing controls](https://openai.github.io/openai-agents-python/tracing/).
