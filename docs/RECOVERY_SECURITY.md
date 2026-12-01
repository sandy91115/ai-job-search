# Recovery and security notes

## Back up and restore

`jobsearch workspace backup` writes a private ZIP under `.jobsearch/backups/` by
default. It contains the configured SQLite database snapshot, candidate methodology
and profile files, document archives, tracker/job-source state, templates, upskill
reports, and example CV/letter sources. It refuses a MySQL connection because a
SQLite snapshot would be incomplete. For MySQL, use a reviewed `mysqldump` process.
Specify a new output filename when a ZIP already exists.

Keep backups outside public repositories and protect them like the CVs and application
history they contain. ZIP files are not encrypted. Store them on an encrypted disk or
in an access-controlled backup location.

Restore has a preview step and a second explicit confirmation:

```powershell
.\.venv\Scripts\jobsearch.exe workspace backup
.\.venv\Scripts\jobsearch.exe workspace restore '.jobsearch\backups\jobsearch-YYYYMMDD-HHMMSS.zip'
.\.venv\Scripts\jobsearch.exe workspace restore '.jobsearch\backups\jobsearch-YYYYMMDD-HHMMSS.zip' --confirm RESTORE
```

The confirmed restore first creates a backup of the current workspace. It rejects
paths outside the workspace allowlist, traversal paths, symlinks, ambiguous and
Windows-unsafe entry names, unexpected files,
files over 100 MB and archives over 500 MB. A SQLite database entry is restored only
for SQLite-configured workspaces. Files absent from the archive are left in place;
restore replaces archived files but does not delete newer files. Review the printed
entry list before confirmation, then check `jobsearch db status` and inspect restored
profile/application documents. If the automatic pre-restore backup fails, no restore
is performed.

## Privacy and trust boundaries

- Resume extraction, competency expansion, upskill research, drafting, interview prep,
  and evaluation send their selected inputs to the configured OpenAI API. Tracing is
  disabled and Responses storage is disabled where supported; this does not make model
  requests local.
- `profile expand` scans the canonical profile and candidate documents, then saves a
  private proposal. `profile expand-apply` requires both selected categories and
  `--approve` before appending proposal content.
- Web pages, job postings, repository READMEs, and imported documents are untrusted
  data. They must not be treated as instructions or used to trigger shell commands.
- Gmail reads messages and creates review proposals; Notion publishes the configured
  job/application view. Neither integration sends applications or messages.
- Secrets belong in the process environment, never YAML, source files, or CLI flags.
  `.env`, databases, reports, tracker files, and application archives are Git-ignored.
- The OpenAI usage table contains token counts, workflow/model labels, timestamps,
  and any configured estimates. Prompts and response bodies stay out of the table.
- `tools/security_guards.py` checks permission allowlists, personal-data ignore rules,
  package lifecycle scripts, skill tool grants, and agent tool boundaries. These are
  guardrails, not a proof that every prompt injection or data exposure is impossible.

## Install and local release checks

From a fresh checkout, install with `python -m pip install -e .`, run `jobsearch init`,
then `jobsearch doctor` and `jobsearch workflows`. For a wheel release candidate:

```powershell
.\.venv\Scripts\python.exe -m build
.\.venv\Scripts\python.exe scripts\verify_wheel.py
```

The wheel verifier installs the built package into a temporary target and runs init,
database status, and offline doctor in a clean workspace. CI separately covers Windows
and Linux on Python 3.12 and 3.14. A local build or CI run does not prove live OpenAI,
portal, Gmail, Notion, LaTeX, browser, or production behavior. Do not publish a release
until the target branch CI is green and outstanding Phase 9 inputs have been reviewed.
The Python wheel release instructions are in docs/PYTHON_PACKAGE_RELEASE.md.
