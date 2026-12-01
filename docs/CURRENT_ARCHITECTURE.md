# Current architecture and migration boundary

Audit baseline: upstream commit `4e021e5`; inspected locally on 2026-11-25.
The original checkout is a Claude Code workflow framework, not a Python web app
or a direct Anthropic API client. No Anthropic SDK call site was identified in
the audited runtime tools. Most product behavior is specified as Markdown.

## Canonical inputs

`AGENTS.md` points all agent runtimes to `CLAUDE.md` and `.claude/`. The numbered
methodology files define candidate facts, behavioral preferences, writing style,
evaluation, templates, interview preparation, form answers, and web research.
These remain authoritative. The Python workspace loader uses fixed registered
paths, refuses traversal and escaping symlinks, and reads source text without
executing frontmatter, shell instructions, or tool grants.

## Existing execution and persistence

- Twelve `.claude/commands/*.md` files define guided commands. Scrape and upskill
  are two additional skill entry points. The application-assistant skill is shared
  methodology rather than a fifteenth standalone product workflow.
- Three `.claude/agents/*.md` files specify posting fetching, posting scoring,
  and application review. Claude's runtime supplies actual execution/tools.
- `tools/job_key.py`, `scrape_state.py`, and `rank_state.py` implement deterministic
  identity, deduplication, selection, state changes, expiry/retry handling and scoring math.
- `tools/posting_guard.py`, `robots_check.py`, `fetch_page.py` and `page_decode.py`
  implement posting sanitization and bounded retrieval. The security policy and
  tests describe their limits; migration must preserve these boundaries.
- `salary_lookup.py` and `tools/convert_salary_excel.py` implement optional salary
  benchmarking. They do not need an LLM provider conversion.
- Jobs live in `job_scraper/seen_jobs.json`; applications in `job_search_tracker.csv`
  and `documents/applications/<company>_<role>/`. Gmail and Notion have JSON sync state.
- Stock CVs use LuaLaTeX/moderncv; letters use XeLaTeX/cover.cls and bundled fonts.
  Registered custom templates can use other declared toolchains.
- `verify_pdf.py` and `verify_layout.py` provide mechanical checks. Visual inspection
  remains an additional requirement, not something mechanical checks prove.
- `report_data.py` computes report metrics; `html_report.py` renders an offline page.
- No portal CLI is shipped or installed in this checkout. Community adapters are
  reviewed and installed separately under `.agents/skills/`, generally using Bun.

## Standalone Python runtime

`src/jobsearch` adds Typer CLI commands, validated settings, core input schemas,
SQLAlchemy candidate/resume/job/application models and packaged Alembic migrations.
OpenAI integration provides an explicit client and privacy-conscious agent run
configuration. Diagnostics are offline unless the user selects `--check-openai`.
The CLI now includes profile import/expansion, job collection and ranking, application
tracking/drafting, interview preparation, Gmail/Notion sync, reporting, backup and
document-reset workflows. AI and web-search commands require explicit user execution;
profile and external-state updates retain review/approval gates.

SQLite remains the default database; an explicit MySQL URL can select a MySQL
database instead. A new database starts empty. Switching from SQLite does not copy,
replace, or write back to existing jobs, trackers, candidate sources, or documents.
Any data migration must be explicit, backed up and verified; this runtime is not a
second active tracker.

`jobsearch workflows` lists per-command coverage and its canonical source. Phases 3-9
remain partial where live portal integrations, profile-reset/template inputs, external
credentials, legacy data cutover, or human document review are still required. Phase 10
documents installation, recovery boundaries, and local release checks; a successful
build or static check does not establish live API, browser, or production behavior.
