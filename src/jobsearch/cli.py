"""Implemented standalone job-search commands."""

import csv
import io
import logging
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from jobsearch import __version__
from jobsearch.core.config import Settings, load_settings
from jobsearch.core.database import database_status, initialize_database
from jobsearch.core.exceptions import JobSearchError
from jobsearch.core.logging import configure_logging
from jobsearch.core.workspace import WORKFLOWS, missing_sources, validate_workspace
from jobsearch.integrations.greenhouse import GreenhouseSource
from jobsearch.services.application_drafts import (
    compile_application,
    draft_application,
    evaluate_application,
)
from jobsearch.services.external_sync import (
    decide_gmail_proposals,
    pending_gmail_proposals,
    scan_gmail,
    sync_notion,
)
from jobsearch.services.interview_prep import (
    answer_mock,
    prepare_interview,
    resume_mock,
    start_mock,
)
from jobsearch.services.job_discovery import (
    import_job_records,
    list_jobs,
    list_source_runs,
    read_job_file,
    search_sources,
)
from jobsearch.services.job_evaluator import rank_jobs
from jobsearch.services.job_sources import SourceRegistry
from jobsearch.services.legacy_tracker import import_legacy_tracker
from jobsearch.services.outcomes import (
    followup_candidates,
    list_applications,
    log_followup,
    track_job,
    update_outcome,
)
from jobsearch.services.phase9 import (
    apply_expansion,
    expand_proposal,
    save_expansion_proposal,
    save_upskill_report,
    upskill_report,
)
from jobsearch.services.profile_extractor import extract_profile_sync
from jobsearch.services.profile_repository import latest_profile, save_approved_profile
from jobsearch.services.profile_reset import build_profile_reset
from jobsearch.services.resume_parser import parse_resume
from jobsearch.services.submissions import archive_submission

app = typer.Typer(
    help="AI Job Search: standalone OpenAI runtime and job-discovery tools.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)
db_app = typer.Typer(help="Inspect or upgrade the configured database.", no_args_is_help=True)
app.add_typer(db_app, name="db")
candidate_app = typer.Typer(
    help="Import and review candidate profile information.", no_args_is_help=True
)
app.add_typer(candidate_app, name="profile")
jobs_app = typer.Typer(help="Search, import, and inspect job postings.", no_args_is_help=True)
app.add_typer(jobs_app, name="jobs")
outcome_app = typer.Typer(
    help="Track applications, outcomes, and follow-up reminders.", no_args_is_help=True
)
app.add_typer(outcome_app, name="outcome")
apply_app = typer.Typer(
    help="Evaluate fit and draft reviewed application documents.", no_args_is_help=True
)
app.add_typer(apply_app, name="apply")
interview_app = typer.Typer(
    help="Prepare for tracked interviews and practice with resumable mock sessions.",
    no_args_is_help=True,
)
app.add_typer(interview_app, name="interview")
mock_app = typer.Typer(
    help="Start, resume, and answer mock interview questions.", no_args_is_help=True
)
interview_app.add_typer(mock_app, name="mock")
gmail_app = typer.Typer(
    help="Read Gmail for application signals; apply changes only after approval.",
    no_args_is_help=True,
)
app.add_typer(gmail_app, name="gmail")
notion_app = typer.Typer(
    help="Publish a one-way view of tracked jobs to Notion.", no_args_is_help=True
)
app.add_typer(notion_app, name="notion")
template_app = typer.Typer(
    help="List and activate registered document templates.",
    no_args_is_help=True,
)
app.add_typer(template_app, name="template")
portal_app = typer.Typer(help="Inspect installed portal search skills.", no_args_is_help=True)
app.add_typer(portal_app, name="portal")
workspace_app = typer.Typer(
    help="Generate reports, back up/restore data, and inspect reset scopes.",
    no_args_is_help=True,
)
app.add_typer(workspace_app, name="workspace")
console = Console()


def _jobs_table(jobs, *, title: str) -> Table:
    table = Table(title=title)
    table.add_column("ID", overflow="fold")
    table.add_column("Title", overflow="fold")
    table.add_column("Company", overflow="fold")
    table.add_column("Location", overflow="fold")
    table.add_column("Posted")
    table.add_column("Portal")
    table.add_column("URL", overflow="fold")
    for job in jobs:
        table.add_row(
            Text(job.id),
            Text(job.title),
            Text(job.company or "unknown"),
            Text(job.location or "unknown"),
            Text(job.posted_date.isoformat() if job.posted_date else "unknown"),
            Text(job.source_portal),
            Text(job.url),
        )
    return table


@contextmanager
def friendly_errors() -> Iterator[None]:
    try:
        yield
    except JobSearchError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from None
    except OSError:
        typer.echo("Error: Cannot access the requested file or directory.", err=True)
        raise typer.Exit(1) from None


def show_version(value: bool) -> None:
    if value:
        console.print(f"jobsearch {__version__}")
        raise typer.Exit()


@app.callback()
def configure(
    ctx: typer.Context,
    workspace: Path | None = typer.Option(None, "--workspace", "-w", help="Workspace checkout."),
    config: Path | None = typer.Option(None, "--config", "-c", help="Non-secret YAML settings."),
    version: bool = typer.Option(False, "--version", callback=show_version, is_eager=True),
) -> None:
    with friendly_errors():
        settings = load_settings(workspace, config)
        secret = settings.openai_api_key.get_secret_value() if settings.openai_api_key else None
        configure_logging(settings.log_level, secret)
        ctx.obj = settings


@app.command("init")
def initialize(ctx: typer.Context) -> None:
    """Validate canonical sources and create/upgrade the database; no API call."""
    settings: Settings = ctx.obj
    with friendly_errors():
        validate_workspace(settings.workspace)
        status = initialize_database(settings)
        logging.getLogger("jobsearch").info("Database initialized at revision %s", status.revision)
        target = "configured MySQL database" if settings.database_url else settings.database_path
        console.print(f"Database ready: {target}", markup=False)
        console.print(f"Revision: {status.revision}", markup=False)
        console.print(
            "Profile import, job collection, ranking, application tracking, and fit-gated "
            "drafting are available; full document use needs posting_text and OpenAI access."
        )


@db_app.command("upgrade")
def upgrade(ctx: typer.Context) -> None:
    """Apply packaged migrations to head without resetting existing data."""
    initialize(ctx)


@db_app.command("status")
def status(ctx: typer.Context) -> None:
    """Read database revision without creating or upgrading any files."""
    with friendly_errors():
        result = database_status(ctx.obj)
        console.print(
            f"Database: {result.state}\nRevision: {result.revision or '-'}\nHead: {result.head}",
            markup=False,
        )
        if result.state != "current":
            raise typer.Exit(1)


@app.command()
def doctor(
    ctx: typer.Context,
    check_openai: bool = typer.Option(
        False,
        "--check-openai",
        help="Opt in to an authenticated model-metadata GET; no generation.",
    ),
) -> None:
    """Check local readiness; network access only with --check-openai."""
    settings: Settings = ctx.obj
    with friendly_errors():
        missing = missing_sources(settings.workspace)
        result = database_status(settings)
        table = Table("Check", "Result")
        table.add_row("Canonical sources", "OK" if not missing else f"Missing: {len(missing)}")
        table.add_row("Database", result.state)
        table.add_row(
            "OpenAI API key", "configured" if settings.openai_api_key else "not configured"
        )
        table.add_row("OpenAI model", settings.openai_model or "not configured")
        for executable in ("bun", "lualatex", "xelatex", "pdftotext"):
            table.add_row(executable, "available" if shutil.which(executable) else "not on PATH")
        console.print(table)
        if check_openai:
            from jobsearch.integrations.openai import check_model_access

            model = check_model_access(settings)
            console.print(f"OpenAI model metadata accessible: {model}", markup=False)
            console.print("This check does not run inference or send candidate data.")
        else:
            console.print("OpenAI access not tested. Use doctor --check-openai to opt in.")
        if missing or result.state != "current":
            raise typer.Exit(1)


@app.command()
def workflows(ctx: typer.Context) -> None:
    """List migration coverage and the canonical sources for future workflows."""
    settings: Settings = ctx.obj
    with friendly_errors():
        validate_workspace(settings.workspace)
        table = Table("Workflow", "Phase", "Standalone status", "Canonical specification")
        for name, (source, phase) in WORKFLOWS.items():
            status = {
                "setup": "available",
                "scrape": "Greenhouse API and installed adapters",
                "rank": "available; approved profile and OpenAI required",
                "outcome": "partial",
                "apply": "partial",
                "interview": "partial",
                "gmail-sync": "partial",
                "notion-sync": "partial",
                "html-report": "available",
                "reset": "available; scopes are separate",
                "expand": "available; reviewed apply",
                "upskill": "available; web research",
                "add-template": "list/switch available; source required to register",
                "add-portal": "external live portal required",
            }.get(name, "pending")
            table.add_row(name, str(phase), status, source)
        console.print(table)


@workspace_app.command("usage")
def workspace_usage(ctx: typer.Context) -> None:
    """Summarize recorded OpenAI tokens and optional token-cost estimates."""
    from jobsearch.integrations.openai import usage_summary

    with friendly_errors():
        rows = usage_summary(ctx.obj)
    if not rows:
        console.print("No OpenAI usage recorded yet.")
        return
    table = Table("Model", "Workflow", "Calls", "Input", "Cached", "Output", "Estimated USD")
    for model, workflow, calls, inputs, cached, outputs, priced, estimate in rows:
        cost = "Rate unavailable" if estimate is None else f"{estimate:.6f}"
        if 0 < priced < calls:
            cost += f" ({priced}/{calls} calls)"
        table.add_row(
            Text(model), Text(workflow), str(calls), str(inputs), str(cached), str(outputs), cost
        )
    console.print(table)
    console.print("Estimates cover token charges for recorded responses with configured rates.")


@workspace_app.command("report")
def application_report(
    ctx: typer.Context,
    output: Path = typer.Option(
        Path("reports/application-dashboard.html"), "--out", help="Output HTML dashboard."
    ),
    source: str = typer.Option("auto", "--source", help="Use auto, database, or legacy."),
) -> None:
    """Generate the canonical self-contained application dashboard."""
    settings: Settings = ctx.obj
    script = settings.workspace / "tools" / "html_report.py"
    target = output if output.is_absolute() else settings.workspace / output
    if target.suffix.lower() != ".html":
        raise typer.BadParameter("Output path must end in .html.")
    if not script.is_file():
        raise JobSearchError("Canonical HTML report generator is missing.")
    with friendly_errors():
        if source not in {"auto", "database", "legacy"}:
            raise JobSearchError("Report source must be auto, database, or legacy.")
        args = [
            sys.executable,
            str(script),
            "--root",
            str(settings.workspace),
            "--out",
            str(target),
        ]
        tracker = None
        legacy_exists = (settings.workspace / "job_search_tracker.csv").is_file()
        if source == "database" or (source == "auto" and not legacy_exists):
            tracker = io.StringIO(newline="")
            writer = csv.writer(tracker)
            writer.writerow(
                ["date", "company", "role", "status", "channel", "contact_person", "deadline"]
            )
            if database_status(settings).state != "current":
                raise JobSearchError("Run `jobsearch init` before generating a database report.")
            for record in list_applications(settings):
                application, job = record["application"], record["job"]
                writer.writerow(
                    [
                        application.applied_at.date() if application.applied_at else "",
                        job.company,
                        job.title,
                        application.status.value,
                        application.channel,
                        application.contact_person,
                        job.deadline,
                    ]
                )
            args.append("--tracker-stdin")
        result = subprocess.run(
            args,
            cwd=settings.workspace,
            input=tracker.getvalue() if tracker is not None else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if result.returncode:
            message = (result.stderr or result.stdout).strip().splitlines()
            raise JobSearchError(message[-1] if message else "HTML report generation failed.")
        if result.stdout.strip():
            console.print(result.stdout.strip(), markup=False)
        console.print(f"Report: {target}", markup=False)


@workspace_app.command("upskill")
def workspace_upskill(
    ctx: typer.Context,
    url: str | None = typer.Argument(None, help="Optional target job posting URL."),
) -> None:
    """Research skill gaps and save a sourced learning plan."""
    with friendly_errors():
        report, context = upskill_report(ctx.obj, url)
        console.print(report.markdown, markup=False)
        destination = save_upskill_report(ctx.obj, report)
        console.print(f"Saved: {destination}", markup=False)
        counts = context.get("excluded_counts", {})
        if counts.get("vetoed"):
            console.print(
                f"{counts['vetoed']} ranked jobs failed location/language gates and were excluded."
            )
        if counts.get("missing_gap_records"):
            console.print(
                f"{counts['missing_gap_records']} ranked jobs lack persisted gaps "
                "and were excluded."
            )
        if counts.get("missing_tracker_weights"):
            console.print(
                f"{counts['missing_tracker_weights']} tracker jobs lack a usable fit score "
                "and were excluded."
            )


@workspace_app.command("backup")
def workspace_backup(
    ctx: typer.Context,
    output: Path | None = typer.Option(None, "--out", help="Optional .zip destination."),
) -> None:
    """Create a private ZIP backup of candidate/workflow files and the SQLite database."""
    settings: Settings = ctx.obj
    with friendly_errors():
        if settings.database_url:
            raise JobSearchError(
                "Automatic backup currently supports SQLite only. Back up MySQL with mysqldump."
            )
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        destination = output or (settings.data_dir / "backups" / f"jobsearch-{timestamp}.zip")
        if not destination.is_absolute():
            destination = settings.workspace / destination
        if output is None and destination.exists():
            suffix = 2
            while destination.exists():
                destination = destination.with_name(f"jobsearch-{timestamp}-{suffix}.zip")
                suffix += 1
        if destination.suffix.lower() != ".zip":
            raise JobSearchError("Backup destination must end in .zip.")
        if destination.is_symlink():
            raise JobSearchError("Backup destination cannot be a symbolic link.")
        if destination.exists():
            raise JobSearchError("Backup destination already exists. Choose a new ZIP path.")
        selected = [
            "CLAUDE.md",
            "job_search_tracker.csv",
            "job_scraper",
            ".claude/skills/job-application-assistant",
            ".claude/skills/job-scraper/search-queries.md",
            "documents",
            "templates",
            "upskill",
            "cv/main_example.tex",
            "cover_letters/cover_example.tex",
        ]
        destination = destination.resolve()
        protected_roots = [settings.workspace / rel for rel in selected]
        if any(
            destination == path.resolve() or path.resolve() in destination.parents
            for path in protected_roots
            if path.exists()
        ):
            raise JobSearchError("Choose a backup destination outside the source data folders.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        db_exists = settings.database_path.is_file()
        with tempfile.TemporaryDirectory(prefix="jobsearch-backup-") as temp_dir:
            temp_db = Path(temp_dir) / "jobsearch.sqlite3"
            if db_exists:
                with (
                    closing(sqlite3.connect(settings.database_path)) as source,
                    closing(sqlite3.connect(temp_db)) as copy,
                ):
                    source.backup(copy)
            with zipfile.ZipFile(destination, "x", zipfile.ZIP_DEFLATED) as archive:
                for rel in selected:
                    path = settings.workspace / rel
                    if path.is_file() and not path.is_symlink():
                        archive.write(path, rel)
                    elif path.is_dir() and not path.is_symlink():
                        for item in path.rglob("*"):
                            if (
                                item.is_file()
                                and not item.is_symlink()
                                and not any(
                                    part in {".git", "node_modules", "__pycache__"}
                                    for part in item.parts
                                )
                            ):
                                archive.write(item, item.relative_to(settings.workspace))
                if db_exists:
                    archive.write(temp_db, "database/jobsearch.sqlite3")
        console.print(f"Backup created: {destination}", markup=False)
        console.print("Contains private candidate data; store the ZIP securely.", markup=False)


@workspace_app.command("restore")
def workspace_restore(
    ctx: typer.Context,
    archive_path: Path = typer.Argument(..., help="A ZIP created by `workspace backup`."),
    confirm: str = typer.Option("", "--confirm", help="Must be exactly RESTORE to apply."),
) -> None:
    """Preview then restore allowlisted workspace files from a private backup ZIP."""
    settings: Settings = ctx.obj
    source = archive_path.expanduser().resolve()
    root = settings.workspace.resolve()
    if settings.database_url:
        raise typer.BadParameter(
            "Restore currently supports SQLite only; use a reviewed mysqldump process for MySQL."
        )
    if not source.is_file() or source.suffix.lower() != ".zip":
        raise typer.BadParameter("Choose an existing .zip backup file.")
    allowed_roots = (
        "CLAUDE.md",
        "job_search_tracker.csv",
        "job_scraper/",
        ".claude/skills/job-application-assistant/",
        ".claude/skills/job-scraper/search-queries.md",
        "documents/",
        "templates/",
        "upskill/",
        "cv/main_example.tex",
        "cover_letters/cover_example.tex",
    )
    try:
        with zipfile.ZipFile(source) as backup:
            members = []
            total_size = 0
            seen = set()
            for info in backup.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                member = PurePosixPath(name)
                mode = info.external_attr >> 16
                is_database = name == "database/jobsearch.sqlite3"
                identity = name.casefold() if os.name == "nt" else name
                if (
                    identity in seen
                    or "\\" in name
                    or member.is_absolute()
                    or member.as_posix() != name
                    or any(
                        part in {"", ".", ".."}
                        or ":" in part
                        or part.endswith((" ", "."))
                        or re.fullmatch(
                            r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part, re.I
                        )
                        for part in member.parts
                    )
                    or stat.S_ISLNK(mode)
                    or not (
                        is_database
                        or any(
                            name.startswith(item) if item.endswith("/") else name == item
                            for item in allowed_roots
                        )
                    )
                ):
                    raise JobSearchError("Backup contains an unsafe or unsupported file path.")
                if is_database and len(member.parts) != 2:
                    raise JobSearchError("Backup database entry has an invalid path.")
                if info.file_size > 100 * 1024 * 1024:
                    raise JobSearchError(
                        "Backup contains a file larger than the 100 MB restore limit."
                    )
                total_size += info.file_size
                if total_size > 500 * 1024 * 1024:
                    raise JobSearchError("Backup exceeds the 500 MB restore limit.")
                seen.add(identity)
                members.append((info, is_database))
            if not members:
                raise JobSearchError("Backup contains no restorable files.")
            if any(is_database for _, is_database in members):
                db_entry = next(info for info, is_database in members if is_database)
                with backup.open(db_entry) as stream:
                    if stream.read(16) != b"SQLite format 3\x00":
                        raise JobSearchError("Backup database is not a valid SQLite file.")
            destinations = []
            for info, is_database in members:
                target = (
                    settings.database_path
                    if is_database
                    else root.joinpath(*PurePosixPath(info.filename).parts)
                )
                if is_database:
                    parent = target.parent
                    while parent != parent.parent:
                        if parent.is_symlink():
                            raise JobSearchError(
                                "Restore stopped: a database path folder is a symbolic link."
                            )
                        parent = parent.parent
                else:
                    resolved_target = target.resolve()
                    if not resolved_target.is_relative_to(root):
                        raise JobSearchError("Backup path resolves outside the workspace.")
                    parent = target.parent
                    while parent != root and parent.is_relative_to(root):
                        if parent.is_symlink():
                            raise JobSearchError(
                                "Restore stopped: a destination folder is a symbolic link."
                            )
                        parent = parent.parent
                if target.is_dir() or target.is_symlink():
                    raise JobSearchError(
                        "Restore target is a directory or symbolic link; refusing to replace it."
                    )
                destinations.append((info, target))
            console.print("Backup entries to restore:", markup=False)
            for info, target in destinations:
                label = (
                    "database/jobsearch.sqlite3"
                    if info.filename.startswith("database/")
                    else str(target.relative_to(root))
                )
                console.print(f"  {label}", markup=False)
            if confirm != "RESTORE":
                console.print("Preview only. Repeat with --confirm RESTORE to apply.", markup=False)
                return
            # Preserve the current workspace before replacing any file.
            workspace_backup(ctx, None)
            settings.data_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix="jobsearch-restore-", dir=settings.data_dir
            ) as stage:
                staged = []
                for info, target in destinations:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    stage_file = Path(stage) / f"{len(staged)}.restore"
                    with backup.open(info) as incoming, stage_file.open("wb") as outgoing:
                        shutil.copyfileobj(incoming, outgoing, length=1024 * 1024)
                    if info.filename == "database/jobsearch.sqlite3":
                        with closing(
                            sqlite3.connect(f"{stage_file.as_uri()}?mode=ro", uri=True)
                        ) as db:
                            check = db.execute("PRAGMA quick_check").fetchone()
                        if not check or check[0] != "ok":
                            raise JobSearchError(
                                "Backup database failed SQLite integrity validation."
                            )
                    staged.append((stage_file, target))
                for stage_file, target in staged:
                    os.replace(stage_file, target)
    except zipfile.BadZipFile:
        raise JobSearchError("The selected backup is not a valid ZIP archive.") from None
    except sqlite3.Error:
        raise JobSearchError("The backup database could not be validated as SQLite.") from None
    except OSError:
        raise JobSearchError(
            "Cannot read the backup or safely write the restore targets."
        ) from None
    console.print(
        "Workspace restored. Review profile files, application documents, and database state."
    )


@workspace_app.command("reset-profile")
def reset_profile(
    ctx: typer.Context,
    confirm: str = typer.Option("", "--confirm", help="Must be exactly RESET to apply."),
) -> None:
    """Preview and reset personalized profile fields while preserving framework rules."""
    settings: Settings = ctx.obj
    with friendly_errors():
        changes = build_profile_reset(settings.workspace)
        if not changes:
            console.print("Profile files already match the blank templates; nothing to reset.")
            return
        console.print("Profile fields that will be reset:", markup=False)
        for relative in changes:
            console.print(f"  {relative}", markup=False)
        console.print(
            "The framework scoring/rules stay. CLAUDE.md, cv/main_example.tex, documents, "
            "and the database profile snapshot are outside this reset scope.",
            markup=False,
        )
        if confirm != "RESET":
            console.print("Preview only. Repeat with --confirm RESET to apply.", markup=False)
            return
        workspace_backup(ctx, None)
        staged: list[tuple[Path, Path]] = []
        try:
            for relative, content in changes.items():
                target = settings.workspace / relative
                handle, tmp_name = tempfile.mkstemp(
                    prefix=".jobsearch-profile-reset-", dir=target.parent
                )
                staged.append((Path(tmp_name), target))
                with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
                    stream.write(content)
            for temp_path, target in staged:
                os.replace(temp_path, target)
        finally:
            for temp_path, _target in staged:
                temp_path.unlink(missing_ok=True)
        console.print(
            f"Reset {len(changes)} profile files. Pre-reset backup is in .jobsearch/backups."
        )


@workspace_app.command("reset-documents")
def reset_documents(
    ctx: typer.Context,
    confirm: str = typer.Option("", "--confirm", help="Must be exactly RESET to delete."),
) -> None:
    """Preview or explicitly clear user files under documents/; scaffold stays intact."""
    settings: Settings = ctx.obj
    root = settings.workspace / "documents"
    folders = ("cv", "linkedin", "diplomas", "references", "projects", "postings", "applications")
    with friendly_errors():
        if root.is_symlink():
            raise JobSearchError("Reset stopped: documents/ is a symbolic link.")
        inventory: list[Path] = []
        for name in folders:
            folder = root / name
            if folder.is_symlink():
                raise JobSearchError(f"Reset stopped: documents/{name} is a symbolic link.")
            if folder.is_dir():
                inventory.extend(item for item in folder.rglob("*") if item.name != ".gitkeep")
        if not inventory:
            console.print("All document subfolders are already empty; nothing to delete.")
            return
        console.print("Documents that will be cleared:", markup=False)
        for item in inventory:
            console.print(f"  {item.relative_to(settings.workspace)}", markup=False)
        if confirm != "RESET":
            console.print(
                "Preview only. Repeat with --confirm RESET to permanently delete these entries."
            )
            return
        for name in folders:
            folder = root / name
            if folder.is_dir():
                for item in sorted(folder.iterdir(), reverse=True):
                    if item.name == ".gitkeep":
                        continue
                    if item.is_dir() and not item.is_symlink():
                        shutil.rmtree(item)
                    else:
                        item.unlink(missing_ok=True)
        console.print(
            "Document entries cleared; folders, .gitkeep files, and documents/README.md preserved."
        )


def _active_template_name(guidance: Path) -> str | None:
    if not guidance.is_file():
        return None
    content = guidance.read_text(encoding="utf-8-sig")
    match = re.search(r"<!-- BEGIN ACTIVE-TEMPLATE.*?\n.*?override: `([^`]+)`", content, re.S)
    return match.group(1) if match else None


@template_app.command("list")
def template_list(ctx: typer.Context) -> None:
    """List registered CV and cover-letter templates and active selections."""
    root = ctx.obj.workspace
    table = Table("Name", "Type", "Extension", "Toolchain", "Active")
    found = 0
    for folder, kind, guidance_rel in (
        ("cv", "CV", ".claude/skills/job-application-assistant/05-cv-templates.md"),
        (
            "cover_letters",
            "Cover letter",
            ".claude/skills/job-application-assistant/06-cover-letter-templates.md",
        ),
    ):
        guidance = root / guidance_rel
        active = _active_template_name(guidance)
        base = root / "templates" / folder
        if not base.is_dir():
            continue
        for manifest in sorted(base.glob("*/TEMPLATE.md")):
            content = manifest.read_text(encoding="utf-8-sig")
            ext = re.search(r"(?m)^- \*\*Source extension:\*\*\s*(\S+)", content)
            engine = re.search(r"(?m)^- \*\*Engine/toolchain:\*\*\s*(.+)$", content)
            table.add_row(
                manifest.parent.name,
                kind,
                ext.group(1) if ext else "unknown",
                engine.group(1).strip() if engine else "unknown",
                "yes" if active == manifest.parent.name else "no",
            )
            found += 1
    console.print(table)
    if not found:
        console.print(
            "No custom templates registered. Registration needs a source file and "
            "successful compile verification."
        )


@template_app.command("use")
def template_use(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="Registered template name, or default."),
) -> None:
    """Switch to a registered custom template or restore the shipped default."""
    root = ctx.obj.workspace
    if name != "default" and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise typer.BadParameter("Template name must be a registered kebab-case name.")
    candidates = []
    for folder, kind, guidance_rel in (
        ("cv", "CV", ".claude/skills/job-application-assistant/05-cv-templates.md"),
        (
            "cover_letters",
            "Cover letter",
            ".claude/skills/job-application-assistant/06-cover-letter-templates.md",
        ),
    ):
        base = root / "templates" / folder
        candidates.extend(
            (folder, kind, guidance_rel, manifest)
            for manifest in base.glob(f"{name}/TEMPLATE.md")
            if base.is_dir()
        )
    if name != "default" and len(candidates) != 1:
        raise typer.BadParameter("Template name is missing or ambiguous; run `template list`.")
    marker = re.compile(
        r"(?ms)(?:^\n)?^<!-- BEGIN ACTIVE-TEMPLATE[^\n]*\n.*?"
        r"^<!-- END ACTIVE-TEMPLATE -->\n?"
    )
    if name == "default":
        touched = 0
        for rel in (
            ".claude/skills/job-application-assistant/05-cv-templates.md",
            ".claude/skills/job-application-assistant/06-cover-letter-templates.md",
        ):
            path = root / rel
            current = path.read_text(encoding="utf-8-sig")
            updated, count = marker.subn("", current)
            if count:
                path.write_text(updated, encoding="utf-8")
                touched += 1
        console.print(f"Default template restored ({touched} guidance files updated).")
        return
    folder, kind, guidance_rel, manifest = candidates[0]
    if manifest.is_symlink() or not manifest.resolve().is_relative_to(root.resolve()):
        raise JobSearchError("Template manifest must be a local file inside the workspace.")
    content = manifest.read_text(encoding="utf-8-sig")
    values = {}
    for key in ("Source extension", "Engine/toolchain", "Page limit", "Fonts"):
        match = re.search(rf"(?m)^- \*\*{re.escape(key)}:\*\*\s*(.+)$", content)
        if not match:
            raise JobSearchError("Template manifest lacks required metadata.")
        values[key] = match.group(1).strip()
    ext = values["Source extension"]
    template_file = manifest.parent / f"template{ext}"
    if (
        template_file.is_symlink()
        or not template_file.is_file()
        or not template_file.resolve().is_relative_to(root.resolve())
    ):
        raise JobSearchError("Template manifest exists but template source is missing.")
    compile_match = re.search(r"(?m)^## Compile command\s*\n\s*\n\s{4}(.+)", content)
    if not compile_match:
        raise JobSearchError("Template manifest lacks a declared compile command.")
    skeleton = f"templates/{folder}/{name}/template{ext}"
    manifest_rel = f"templates/{folder}/{name}/TEMPLATE.md"
    filename_prefix = "main" if folder == "cv" else "cover"
    block = (
        "<!-- BEGIN ACTIVE-TEMPLATE (managed by /add-template - do not edit by hand) -->\n"
        f"> **Active template override: `{name}`**\n>\n"
        "> A custom template takes precedence over conflicting stock guidance.\n>\n"
        f"> - **Template skeleton:** `{skeleton}`\n"
        f"> - **Manifest:** `{manifest_rel}`\n"
        f"> - **Source extension:** `{ext}`\n"
        f"> - **Compile command:** `{compile_match.group(1).strip()}`\n"
        f"> - **Fonts:** {values['Fonts']}\n"
        f"> - **Page limit:** exactly {values['Page limit']}\n"
        f"> - **Output file:** `{folder}/{filename_prefix}_<company>_<role>{ext}`\n"
        "<!-- END ACTIVE-TEMPLATE -->\n"
    )
    guidance = root / guidance_rel
    current = guidance.read_text(encoding="utf-8-sig")
    without = marker.sub("", current)
    frontmatter = re.match(r"\A---\n.*?\n---\n", without, re.S)
    heading_start = frontmatter.end() if frontmatter else 0
    heading = re.match(r"\n*#[ \t]+[^\n]+\n", without[heading_start:])
    if heading is None:
        raise JobSearchError("Template guidance has no top-level title after its frontmatter.")
    title_end = heading_start + heading.end()
    updated = without[:title_end] + "\n" + block + without[title_end:]
    if updated != current:
        guidance.write_text(updated, encoding="utf-8")
    console.print(f"Activated {kind.lower()} template `{name}` in {guidance_rel}.")
    console.print("Activation assumes this template was already compiled and visually reviewed.")


@portal_app.command("list")
def portal_list(ctx: typer.Context) -> None:
    """Show configured employer boards and installed portal skills."""
    root = ctx.obj.workspace
    table = Table("Portal", "Description")
    base = root / ".agents/skills"
    count = 0
    for board in ctx.obj.greenhouse_boards:
        table.add_row(f"greenhouse:{board}", "Public employer board via the Job Board API")
        count += 1
    if base.is_dir():
        for skill in sorted(base.glob("*/SKILL.md")):
            if "search" not in skill.parent.name:
                continue
            first = next(
                (
                    line[13:].strip()
                    for line in skill.read_text(encoding="utf-8-sig").splitlines()
                    if line.startswith("description:")
                ),
                "",
            )
            table.add_row(skill.parent.name, Text(first or "See SKILL.md", overflow="fold"))
            count += 1
    console.print(table)
    if count == 0:
        console.print("No employer boards are configured and no portal skills are installed.")


@jobs_app.command("sources")
def job_sources(ctx: typer.Context) -> None:
    """List installed job-source adapters."""
    with friendly_errors():
        registry = SourceRegistry.discover(ctx.obj)
        if not registry.adapters and not registry.failures:
            console.print(
                "No job-source adapters installed. Import portal JSON "
                "or install an adapter plugin.",
                markup=False,
            )
        for adapter in registry.adapters:
            console.print(f"{adapter.name}: available", markup=False)
        for failure in registry.failures:
            console.print(f"{failure.name}: failed to load ({failure.error_type})", markup=False)


@jobs_app.command("search")
def jobs_search(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Search terms for installed adapters."),
    location: str | None = typer.Option(None, "--location", help="Filter by job location."),
    posted_after: date = typer.Option(
        date.today() - timedelta(days=14),
        "--posted-after",
        help="Keep dated postings on or after this date; unknown dates remain visible.",
    ),
    limit: int = typer.Option(20, "--limit", min=1, max=100),
) -> None:
    """Search all installed adapters; one adapter failure does not stop others."""
    from jobsearch.schemas import JobSearchFilters

    with friendly_errors():
        if not query.strip() or len(query) > 512:
            raise JobSearchError("Search query must contain 1 to 512 characters.")
        if location is not None and len(location) > 300:
            raise JobSearchError("Location filter cannot exceed 300 characters.")
        filters = JobSearchFilters(
            query=query, location=location, posted_after=posted_after, limit=limit
        )
        result = search_sources(ctx.obj, filters)
        if result.sources_found == 0 and not result.load_failures:
            console.print(
                "No job-source adapters installed. Add a portal adapter or import JSON results.",
                markup=False,
            )
            return
        for summary in result.results:
            console.print(
                f"{summary.source_name}: {summary.status}; {summary.result_count} received, "
                f"{summary.added_count} added, {summary.duplicate_count} duplicates, "
                f"{summary.filtered_count} filtered.",
                markup=False,
            )
            for message in summary.invalid[:20]:
                console.print(f"  {message}", markup=False)
        new_jobs = [job for summary in result.results for job in summary.added_jobs]
        if new_jobs:
            console.print(_jobs_table(new_jobs, title="Newly collected jobs"))


@jobs_app.command("detail")
def jobs_detail(
    ctx: typer.Context,
    board: str = typer.Argument(..., help="Public Greenhouse board token, such as nexla."),
    job_id: int = typer.Argument(..., help="Numeric Greenhouse posting ID."),
    save: bool = typer.Option(
        False, "--save", help="Import or refresh the posting in the database."
    ),
) -> None:
    """Read the full text of a public Greenhouse posting."""
    with friendly_errors():
        source = GreenhouseSource(ctx.obj.workspace, board)
        record = source.detail(job_id)
        console.print(
            f"{record['title']} at {record['company'] or 'Unknown company'}", markup=False
        )
        console.print(f"{record['location'] or 'Unknown location'} | {record['url']}", markup=False)
        console.print(record["posting_text"] or "No readable posting text returned.", markup=False)
        if save:
            summary = import_job_records(ctx.obj, [record], source_name=source.name)
            if summary.invalid:
                for message in summary.invalid:
                    console.print(message, markup=False)
                if not (summary.added_count or summary.duplicate_count):
                    raise JobSearchError("The posting could not be saved.")
            console.print(
                f"{summary.added_count} added, {summary.duplicate_count} already seen.",
                markup=False,
            )


@jobs_app.command("import")
def jobs_import(
    ctx: typer.Context,
    results: Path = typer.Argument(..., help="UTF-8 JSON array or object with a results array."),
    portal: str = typer.Option("manual-import", "--portal"),
    source: str = typer.Option("cli", "--source", help="Source mechanism: cli or websearch."),
) -> None:
    """Import job results from a portal/search JSON export."""
    with friendly_errors():
        if not portal.strip() or len(portal) > 100:
            raise JobSearchError("Portal name must contain 1 to 100 characters.")
        records = read_job_file(results)
        summary = import_job_records(ctx.obj, records, source_name=portal, source_kind=source)
        console.print(
            f"{summary.source_name}: {summary.status}; {summary.result_count} received, "
            f"{summary.added_count} added, {summary.duplicate_count} duplicates, "
            f"{summary.filtered_count} filtered.",
            markup=False,
        )
        if summary.added_jobs:
            console.print(_jobs_table(summary.added_jobs, title="Imported jobs"))
        for message in summary.invalid[:20]:
            console.print(f"  {message}", markup=False)


@jobs_app.command("list")
def jobs_list(
    ctx: typer.Context,
    query: str | None = typer.Option(None, "--query", help="Match title, company, or description."),
    location: str | None = typer.Option(None, "--location"),
    limit: int = typer.Option(20, "--limit", min=1, max=100),
) -> None:
    """List stored jobs with optional local filters."""
    with friendly_errors():
        jobs = list_jobs(ctx.obj, query=query, location=location, limit=limit)
        console.print(_jobs_table(jobs, title="Stored jobs"))


@jobs_app.command("rank")
def jobs_rank(
    ctx: typer.Context,
    focus: str | None = typer.Argument(None, help="Optional title/description focus filter."),
    all_jobs: bool = typer.Option(False, "--all", help="Re-score any non-applied stored job."),
    limit: int = typer.Option(10, "--limit", min=1, max=100),
    top: int = typer.Option(5, "--top", min=1, max=100),
) -> None:
    """Score stored jobs with full posting text and show an evidence-backed shortlist."""
    with friendly_errors():
        if focus is not None and (not focus.strip() or len(focus) > 300):
            raise JobSearchError("Focus must contain 1 to 300 characters.")
        result = rank_jobs(ctx.obj, focus=focus, all_jobs=all_jobs, limit=limit, top=top)
        console.print(
            f"Ranked {len(result['ranked'])}; cached {result['cached']}; "
            f"expired {len(result['expired'])}; missing full posting text "
            f"{len(result['missing_posting'])}; tracked jobs excluded "
            f"{result['excluded_by_tracker']}; deferred {result['deferred']}."
        )
        if result["missing_posting"]:
            console.print(
                "Some jobs have only a snippet. Import their full fetched text in the "
                "JSON field `posting_text` before ranking.",
                markup=False,
            )
        table = Table(title="Ranked job shortlist")
        for column in ("#", "Score", "Verdict", "Title", "Company", "Gates", "URL"):
            table.add_column(column, overflow="fold")
        for index, row in enumerate(result["shortlist"], 1):
            job, evaluation = row["job"], row["evaluation"]
            gates = (
                f"eligibility {evaluation.eligibility_gate}; "
                f"location {evaluation.location_verdict}; "
                f"language {evaluation.language_gate}"
            )
            table.add_row(
                str(index),
                str(evaluation.overall),
                evaluation.verdict,
                Text(job.title),
                Text(job.company or "unknown"),
                Text(gates),
                Text(job.url),
            )
        console.print(table)
        for row in result["shortlist"]:
            job, evaluation = row["job"], row["evaluation"]
            console.print(
                f"\n{job.title} — {job.company or 'unknown'} ({evaluation.overall})",
                markup=False,
            )
            console.print(
                f"Scores: technical {evaluation.technical}, experience {evaluation.experience}, "
                f"behavioral {evaluation.behavioral}, career {evaluation.career}.",
                markup=False,
            )
            console.print("Strengths: " + "; ".join(evaluation.strengths), markup=False)
            console.print("Gaps: " + "; ".join(evaluation.gaps), markup=False)
            console.print(
                f"Eligibility: {evaluation.eligibility_gate} {evaluation.eligibility_note}; "
                f"location: {evaluation.location_verdict} {evaluation.location_note}; "
                f"language: {evaluation.language_gate} {evaluation.language_note}.",
                markup=False,
            )
            if evaluation.guard != "clean":
                console.print(f"Posting guard: {evaluation.guard}", markup=False)
            console.print(f"Evidence: {evaluation.evidence}", markup=False)
            console.print(f"URL: {job.url}", markup=False)
        if result["below_threshold"]:
            console.print("Below threshold or vetoed:", markup=False)
            for row in result["below_threshold"]:
                job, evaluation = row["job"], row["evaluation"]
                console.print(
                    f"- {evaluation.overall} {evaluation.verdict}: {job.title} at "
                    f"{job.company or 'unknown'}; eligibility {evaluation.eligibility_gate}, "
                    f"location {evaluation.location_verdict}, language {evaluation.language_gate}; "
                    f"{job.url}",
                    markup=False,
                )
        if result["closing_soon"]:
            console.print("Closing in the next 7 days:", markup=False)
            for job in result["closing_soon"]:
                console.print(
                    f"- {job.deadline.isoformat()}: {job.title} at "
                    f"{job.company or 'unknown'}; {job.url}",
                    markup=False,
                )


@jobs_app.command("runs")
def jobs_runs(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", min=1, max=100),
) -> None:
    """Show recent job collection runs and isolated source errors."""
    with friendly_errors():
        runs = list_source_runs(ctx.obj, limit=limit)
        table = Table(title="Recent source runs")
        table.add_column("Started")
        table.add_column("Source")
        table.add_column("Status")
        table.add_column("Received", justify="right")
        table.add_column("Added", justify="right")
        table.add_column("Duplicates", justify="right")
        table.add_column("Filtered", justify="right")
        table.add_column("Invalid", justify="right")
        table.add_column("Error")
        for run in runs:
            table.add_row(
                Text(run.started_at.isoformat()),
                Text(run.source_name),
                Text(run.status),
                str(run.result_count),
                str(run.added_count),
                str(run.duplicate_count),
                str(run.filtered_count),
                str(run.invalid_count),
                Text(run.error_type or ""),
            )
        console.print(table)


@outcome_app.command("import-legacy")
def outcome_import_legacy(
    ctx: typer.Context,
    tracker: Path = typer.Argument(
        Path("job_search_tracker.csv"), help="UTF-8 legacy tracker CSV."
    ),
    approve: bool = typer.Option(False, "--approve", help="Commit the migration to the database."),
) -> None:
    """Preview or import legacy tracker rows into the current candidate's database."""
    settings: Settings = ctx.obj
    path = tracker if tracker.is_absolute() else settings.workspace / tracker
    with friendly_errors():
        result = import_legacy_tracker(settings, path, approve=approve)
        prefix = "Imported" if approve else "Preview"
        console.print(
            f"{prefix}: {result['new']} new, {result['linked']} linked, "
            f"{result['seen']} already imported, {len(result['issues'])} skipped.",
            markup=False,
        )
        for issue in result["issues"][:50]:
            console.print(issue, markup=False)
        if not approve:
            console.print("Review the preview and repeat with --approve to save it.", markup=False)


@outcome_app.command("list")
def outcome_list(ctx: typer.Context) -> None:
    """List tracked applications, current status, quiet days, and due dates."""
    with friendly_errors():
        records = list_applications(ctx.obj)
        if not records:
            console.print(
                "No tracked applications. Start with `jobsearch outcome track <job-id>`. "
            )
            return
        table = Table(title="Application pipeline")
        for heading in (
            "Application ID",
            "Status",
            "Company",
            "Role",
            "Applied",
            "Deadline",
            "Quiet days",
            "Follow-ups",
            "Channel",
            "Contact",
        ):
            table.add_column(heading, overflow="fold")
        for row in records:
            application, job = row["application"], row["job"]
            table.add_row(
                Text(application.id),
                Text(application.status.value),
                Text(job.company),
                Text(job.title),
                Text(application.applied_at.date().isoformat() if application.applied_at else ""),
                Text(job.deadline.isoformat() if job.deadline else ""),
                Text(str(row["quiet_days"]) if row["quiet_days"] is not None else ""),
                str(row["followups"]),
                Text(application.channel or ""),
                Text(application.contact_person or ""),
            )
        console.print(table)


@outcome_app.command("track")
def outcome_track(
    ctx: typer.Context,
    job_id: str = typer.Argument(..., help="Stored job ID or exact posting URL."),
    status: str = typer.Option("drafted", "--status", help="Initial state: drafted or applied."),
    applied_on: date | None = typer.Option(None, "--applied-on", help="Actual submission date."),
    channel: str | None = typer.Option(
        None, "--channel", help="Email, LinkedIn, portal, or other."
    ),
    contact: str | None = typer.Option(None, "--contact", help="Recruiter or contact person."),
) -> None:
    """Create one application record from a stored job."""
    with friendly_errors():
        application, job, created = track_job(
            ctx.obj,
            job_id,
            status=status,
            applied_on=applied_on,
            channel=channel,
            contact_person=contact,
        )
        state = "created" if created else "already tracked"
        console.print(
            f"Application {state}: {application.id} | {job.title} at {job.company} "
            f"| status {application.status.value}",
            markup=False,
        )


@outcome_app.command("update")
def outcome_update(
    ctx: typer.Context,
    application_id: str = typer.Argument(..., help="Application ID from outcome list."),
    status: str | None = typer.Option(None, "--status", help="Canonical application status."),
    stage: str | None = typer.Option(
        None,
        "--stage",
        help="phone_screen, technical_interview, case_interview, final_round, or offer_received.",
    ),
    stage_state: str = typer.Option("completed", "--stage-state", help="scheduled or completed."),
    scheduled_at: datetime | None = typer.Option(
        None, "--scheduled-at", help="Timezone-aware ISO datetime, e.g. 2026-12-01T14:00:00+05:30."
    ),
    applied_on: date | None = typer.Option(None, "--applied-on", help="Actual submission date."),
    event_date: date | None = typer.Option(None, "--date", help="Date of this update."),
    note: str = typer.Option("", "--note", help="Feedback or a concise outcome note."),
) -> None:
    """Update status or interview stage and append an audit event."""
    with friendly_errors():
        application, job, events, files = update_outcome(
            ctx.obj,
            application_id,
            status=status,
            applied_on=applied_on,
            stage=stage,
            stage_state=stage_state,
            scheduled_at=scheduled_at,
            note=note,
            event_date=event_date,
        )
        console.print(
            f"Recorded {application.status.value} for {job.title} at {job.company}. "
            f"History events: {len(events)}; archive: {', '.join(files)}.",
            markup=False,
        )


@outcome_app.command("history")
def outcome_history(ctx: typer.Context, application_id: str = typer.Argument(...)) -> None:
    """Show the append-only status, interview, feedback, and follow-up events."""
    with friendly_errors():
        row = next(
            (
                item
                for item in list_applications(ctx.obj)
                if item["application"].id == application_id
            ),
            None,
        )
        if row is None:
            raise JobSearchError("Application ID not found. Run `jobsearch outcome list`.")
        table = Table(title=f"History: {row['job'].title} at {row['job'].company}")
        table.add_column("Date")
        table.add_column("Event")
        table.add_column("Stage")
        table.add_column("Status change")
        table.add_column("Scheduled at")
        table.add_column("Note", overflow="fold")
        for event in row["events"]:
            transition = (
                f"{event.old_status or ''} -> {event.new_status or ''}"
                if event.old_status or event.new_status
                else ""
            )
            table.add_row(
                event.event_date.isoformat(),
                Text(event.event_type),
                Text(event.stage or ""),
                Text(transition),
                Text(event.scheduled_at.isoformat() if event.scheduled_at else ""),
                Text(event.note),
            )
        console.print(table)


@outcome_app.command("followups")
def outcome_followups(
    ctx: typer.Context,
    days: int = typer.Option(10, "--days", min=1, max=3650),
) -> None:
    """Show submitted applications quiet for the selected days and under the two-follow-up cap."""
    with friendly_errors():
        rows = followup_candidates(ctx.obj, days=days)
        if not rows:
            console.print(f"No submitted open applications are quiet for {days}+ days.")
            return
        table = Table(title=f"Follow-up reminders ({days}+ quiet days)")
        for heading in (
            "Application ID",
            "Company",
            "Role",
            "Status",
            "Quiet days",
            "Follow-ups",
            "Channel",
        ):
            table.add_column(heading, overflow="fold")
        for row in rows:
            app_record, job = row["application"], row["job"]
            table.add_row(
                Text(app_record.id),
                Text(job.company),
                Text(job.title),
                Text(app_record.status.value),
                str(row["quiet_days"]),
                str(row["followups"]),
                Text(app_record.channel or ""),
            )
        console.print(table)
        console.print(
            "After you send a follow-up, log it with `outcome followup <application-id> --sent`."
        )


@outcome_app.command("followup")
def outcome_followup(
    ctx: typer.Context,
    application_id: str = typer.Argument(...),
    sent: bool = typer.Option(False, "--sent", help="Confirm that you sent it; this only logs it."),
    note: str = typer.Option("", "--note", help="Optional note about the sent follow-up."),
) -> None:
    """Log a follow-up only after the user confirms it was sent."""
    with friendly_errors():
        if not sent:
            raise JobSearchError(
                "This command only logs sent follow-ups. Add --sent after sending it yourself."
            )
        application, job, events = log_followup(ctx.obj, application_id, note=note)
        count = sum(event.event_type == "followup_sent" for event in events)
        console.print(
            f"Follow-up logged for {job.title} at {job.company}; {count}/2 recorded.",
            markup=False,
        )


@outcome_app.command("stale")
def outcome_stale(
    ctx: typer.Context,
    days: int = typer.Option(60, "--days", min=1, max=3650),
    ids: str | None = typer.Option(
        None, "--ids", help="Comma-separated application IDs to resolve."
    ),
    resolve: bool = typer.Option(
        False, "--resolve", help="Ask confirmation, then mark selected rows no_response."
    ),
) -> None:
    """Preview stale applications; update statuses only with --resolve and confirmation."""
    with friendly_errors():
        rows = followup_candidates(ctx.obj, days=days, stale=True)
        if ids:
            requested = {item.strip() for item in ids.split(",") if item.strip()}
            rows = [row for row in rows if row["application"].id in requested]
        if not rows:
            console.print(f"No submitted open applications exceed the {days}-day quiet threshold.")
            return
        console.print(f"Stale applications ({days}+ quiet days):")
        for index, row in enumerate(rows, 1):
            app_record, job = row["application"], row["job"]
            console.print(
                f"{index}. {app_record.id} | {job.company} | {job.title} | "
                f"{row['quiet_days']} days | {app_record.status.value}",
                markup=False,
            )
        if not resolve:
            console.print("Preview only. Add --resolve to confirm a no_response update.")
            return
        if not typer.confirm(
            f"Mark these {len(rows)} application(s) as no_response?", default=False
        ):
            console.print("No changes made.")
            return
        for row in rows:
            application = row["application"]
            note = f"Stale resolution: marked no_response after {row['quiet_days']} days quiet"
            updated, job, _events, _files = update_outcome(
                ctx.obj,
                application.id,
                status="no_response",
                note=note,
                event_date=date.today(),
                event_type="stale_resolution",
            )
            console.print(f"Resolved {updated.id}: {job.company} - {job.title}", markup=False)


@apply_app.command("evaluate")
def apply_evaluate(
    ctx: typer.Context,
    job_id: str = typer.Argument(..., help="Stored job ID or exact posting URL."),
) -> None:
    """Show the current fit score and hard gates before drafting."""
    with friendly_errors():
        job, evaluation = evaluate_application(ctx.obj, job_id)
        console.print(f"Fit evaluation: {job.title} at {job.company}", markup=False)
        console.print(
            f"{evaluation.overall}/100 — {evaluation.verdict}; "
            f"eligibility {evaluation.eligibility_gate}; location {evaluation.location_verdict}; "
            f"language {evaluation.language_gate}.",
            markup=False,
        )
        console.print(
            f"Technical {evaluation.technical}; experience {evaluation.experience}; "
            f"behavioral {evaluation.behavioral}; career {evaluation.career}.",
            markup=False,
        )
        console.print("Strengths: " + "; ".join(evaluation.strengths), markup=False)
        console.print("Gaps: " + "; ".join(evaluation.gaps), markup=False)
        if evaluation.guard != "clean":
            console.print(f"Posting guard: {evaluation.guard}", markup=False)
        if any(
            gate == "FAIL"
            for gate in (
                evaluation.eligibility_gate,
                evaluation.location_verdict,
                evaluation.language_gate,
            )
        ):
            console.print("A failed gate blocks drafting.", markup=False)
        else:
            console.print(
                "After reviewing the fit, run "
                f"`jobsearch apply draft {job.id} --approve-fit` to proceed.",
                markup=False,
            )


@apply_app.command("draft")
def apply_draft(
    ctx: typer.Context,
    job_id: str = typer.Argument(..., help="Stored job ID or exact posting URL."),
    approve_fit: bool = typer.Option(
        False, "--approve-fit", help="Confirm the fit evaluation and permit drafting."
    ),
    forms: bool = typer.Option(
        False, "--forms", help="Also draft form answers if the posting explicitly asks for them."
    ),
) -> None:
    """Generate CV and cover letter sources only after fit approval and AI review."""
    with friendly_errors():
        result = draft_application(ctx.obj, job_id, approve_fit=approve_fit, include_forms=forms)
        console.print(
            f"AI reviewer approved fit {result['evaluation'].overall}/100 "
            f"({result['evaluation'].verdict}). Review these source files before compiling:",
            markup=False,
        )
        console.print(f"CV: {result['cv_path']}", markup=False)
        console.print(f"Cover letter: {result['cover_letter_path']}", markup=False)
        if result["form_answers_path"]:
            console.print(f"Form answers: {result['form_answers_path']}", markup=False)
        console.print(f"Application ID: {result['application_id']}", markup=False)
        console.print("Tailoring decisions:", markup=False)
        for decision in result["tailoring_decisions"]:
            console.print(f"- {decision}", markup=False)
        console.print(f"Reviewer: {result['review_summary']}", markup=False)
        console.print(
            "Company research was not performed. Review all claims and sources before compiling.",
            markup=False,
        )


@apply_app.command("archive-submission")
def apply_archive_submission(
    ctx: typer.Context,
    application_id: str = typer.Argument(..., help="ID from outcome list."),
    cv: Path | None = typer.Option(None, "--cv", help="Exact submitted CV file."),
    letter: Path | None = typer.Option(None, "--letter", help="Exact submitted cover letter file."),
    approve: bool = typer.Option(False, "--approve", help="Copy and register the selected files."),
) -> None:
    """Preview or archive exact files from a recorded application submission."""
    with friendly_errors():
        for item in archive_submission(
            ctx.obj, application_id, cv=cv, letter=letter, approve=approve
        ):
            status = (
                "Already recorded"
                if item["already_recorded"]
                else "Archived"
                if approve
                else "Preview"
            )
            console.print(f"{status}: {item['path']} (SHA-256 {item['sha256']})", markup=False)
        if not approve:
            console.print("Confirm the exact files and repeat with --approve.", markup=False)


@apply_app.command("compile")
def apply_compile(
    ctx: typer.Context,
    application_id: str = typer.Argument(..., help="Application ID from outcome list."),
) -> None:
    """Compile reviewed CV/letter sources and check page count and extractable keywords."""
    with friendly_errors():
        result = compile_application(ctx.obj, application_id)
        for output in result["outputs"]:
            console.print(f"PDF: {output['path']} ({output['pages']} pages)", markup=False)
        if result["keyword_coverage"]:
            table = Table(title="ATS keyword coverage")
            table.add_column("Keyword")
            table.add_column("Priority")
            table.add_column("Status")
            for row in result["keyword_coverage"]:
                table.add_row(
                    Text(row["term"]),
                    Text(row["priority"]),
                    Text(row["status"]),
                )
            console.print(table)
        console.print(
            "Page counts and extractable PDF text passed. "
            "Visually inspect both PDFs before sending.",
            markup=False,
        )


@interview_app.command("prepare")
def interview_prepare(
    ctx: typer.Context,
    application_id: str = typer.Argument(..., help="Application ID from outcome list."),
    stage: str = typer.Option(
        ..., "--stage", help="phone_screen, technical_interview, case_interview, final_round."
    ),
    interview_date: date | None = typer.Option(None, "--date", help="Interview date, YYYY-MM-DD."),
    interview_format: str = typer.Option(
        "unknown", "--format", help="phone, video, onsite, or unknown."
    ),
    interviewer: list[str] = typer.Option(
        [], "--interviewer", help="Interviewer name; repeat for multiple names."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Use only a fresh company research cache."
    ),
) -> None:
    """Research the company, create a reviewed stage-specific prep pack, and save it."""
    with friendly_errors():
        result = prepare_interview(
            ctx.obj,
            application_id,
            stage=stage,
            interview_date=interview_date,
            interview_format=interview_format,
            interviewers=interviewer,
            offline=offline,
        )
        console.print(result["markdown"], markup=False)
        console.print(f"Saved: {result['path']}", markup=False)
        console.print(f"Research: {result['research_status']}", markup=False)
        console.print(f"Reviewer: {result['review']}", markup=False)


@mock_app.command("start")
def interview_mock_start(
    ctx: typer.Context,
    application_id: str = typer.Argument(..., help="Application ID from outcome list."),
    stage: str = typer.Option(..., "--stage", help="Stage with an existing prep pack."),
) -> None:
    """Create a mock session and show its first question."""
    with friendly_errors():
        result = start_mock(ctx.obj, application_id, stage)
        console.print(f"Session: {result['session_id']}", markup=False)
        console.print(
            f"Question {result['question_number']}/{result['total']}: {result['question']}",
            markup=False,
        )


@mock_app.command("resume")
def interview_mock_resume(
    ctx: typer.Context,
    session_id: str = typer.Argument(..., help="Session ID shown by mock start."),
) -> None:
    """Resume an active session and show its current question and recorded turns."""
    with friendly_errors():
        result = resume_mock(ctx.obj, session_id)
        console.print(f"Session {result['session_id']}: {result['status']}", markup=False)
        if result["question"]:
            console.print(
                f"Question {result['question_number']}/{result['total']}: {result['question']}",
                markup=False,
            )
        for turn in result["turns"]:
            console.print(f"Q{turn.sequence}: {turn.question}", markup=False)
            console.print(f"Your answer: {turn.answer}", markup=False)
            console.print(f"Feedback: {turn.feedback.get('concise_coaching', '')}", markup=False)


@mock_app.command("answer")
def interview_mock_answer(
    ctx: typer.Context,
    session_id: str = typer.Argument(..., help="Session ID shown by mock start."),
    answer: str = typer.Option(..., "--answer", help="Your answer to the current question."),
) -> None:
    """Save an answer, receive coaching, and advance the mock interview."""
    with friendly_errors():
        result = answer_mock(ctx.obj, session_id, answer)
        feedback = result["feedback"]
        console.print("What worked: " + "; ".join(feedback.worked), markup=False)
        console.print("Improve: " + "; ".join(feedback.improve), markup=False)
        console.print(f"STAR example: {feedback.star_example}", markup=False)
        console.print(f"Coaching: {feedback.concise_coaching}", markup=False)
        if result["next_question"]:
            console.print(
                f"Next question {result['question_number']}/{result['total']}: "
                f"{result['next_question']}",
                markup=False,
            )
        else:
            console.print(
                "Mock interview complete. Run mock resume to review all turns.", markup=False
            )


@gmail_app.command("scan")
def gmail_scan(
    ctx: typer.Context,
    since: date | None = typer.Option(None, "--since", help="Only search mail after YYYY-MM-DD."),
    company: str | None = typer.Option(None, "--company", help="Limit to one tracked company."),
) -> None:
    """Read full Gmail messages and save suggestions without changing application records."""
    with friendly_errors():
        result = scan_gmail(ctx.obj, since=since, company=company)
        console.print(f"Read {result['messages_scanned']} new Gmail messages.", markup=False)
        rows = result["proposals"]
        if rows:
            table = Table(title="Pending Gmail proposals (nothing written yet)")
            for heading in (
                "Proposal",
                "Company",
                "Role",
                "Signal",
                "Current → Proposed",
                "Email date",
                "Subject",
            ):
                table.add_column(heading, overflow="fold")
            for row in rows:
                table.add_row(
                    Text(row["proposal_id"]),
                    Text(row["company"]),
                    Text(row["role"]),
                    Text(row["signal"]),
                    Text(f"{row['current_status']} → {row['new_status']}"),
                    row["event_date"],
                    Text(row["subject"]),
                )
            console.print(table)
            console.print(
                "Review, then run `gmail approve <proposal-id>` or `gmail skip <proposal-id>`.",
                markup=False,
            )
            if any(row["current_status"] == "drafted" for row in rows):
                console.print(
                    "Drafted applications need the actual date: `gmail approve <proposal-id> "
                    "--applied-on YYYY-MM-DD`.",
                    markup=False,
                )
            if any(row["new_status"] == "offer" for row in rows):
                console.print(
                    "Offer signals record `offer` only; accepting or declining stays "
                    "your decision.",
                    markup=False,
                )
        else:
            console.print(
                "No new status proposals. Run `gmail proposals` to see saved pending items.",
                markup=False,
            )
        for item in result["unmatched"]:
            console.print(f"Unmatched: {item['subject']} — {item['reason']}", markup=False)
        for item in result["conflicts"]:
            console.print(
                f"Manual review: {item['company']} / {item['role']} — {item['signal']} "
                "conflicts with current status.",
                markup=False,
            )


@gmail_app.command("proposals")
def gmail_proposals(ctx: typer.Context) -> None:
    """List saved pending Gmail proposals."""
    with friendly_errors():
        rows = pending_gmail_proposals(ctx.obj)
        if not rows:
            console.print("No pending Gmail proposals.", markup=False)
            return
        table = Table(title="Pending Gmail proposals")
        for heading in (
            "Proposal",
            "Company",
            "Role",
            "Signal",
            "Current → Proposed",
            "Date",
            "Subject",
        ):
            table.add_column(heading, overflow="fold")
        for row in rows:
            table.add_row(
                Text(row["proposal_id"]),
                Text(row["company"]),
                Text(row["role"]),
                Text(row["signal"]),
                Text(f"{row['current_status']} → {row['new_status']}"),
                row["event_date"],
                Text(row["subject"]),
            )
        console.print(table)


@gmail_app.command("approve")
def gmail_approve(
    ctx: typer.Context,
    proposal_ids: list[str] = typer.Argument(..., help="Proposal IDs to approve."),
    applied_on: date | None = typer.Option(
        None, "--applied-on", help="Actual submission date for one drafted application."
    ),
) -> None:
    """Apply selected status updates and append a source-email note."""
    with friendly_errors():
        for row in decide_gmail_proposals(
            ctx.obj, proposal_ids, approve=True, applied_on=applied_on
        ):
            console.print(
                f"Approved {row['proposal_id']}: {row['company']} — {row['status']}",
                markup=False,
            )


@gmail_app.command("skip")
def gmail_skip(
    ctx: typer.Context,
    proposal_ids: list[str] = typer.Argument(..., help="Proposal IDs to skip."),
) -> None:
    """Dismiss selected proposals without changing application records."""
    with friendly_errors():
        for row in decide_gmail_proposals(ctx.obj, proposal_ids, approve=False):
            console.print(f"Skipped {row['proposal_id']}: {row['company']}", markup=False)


@notion_app.command("sync")
def notion_sync(
    ctx: typer.Context,
    min_score: int = typer.Option(60, "--min-score", min=0, max=100),
    all_jobs: bool = typer.Option(False, "--all", help="Include every evaluated job."),
    rebuild: bool = typer.Option(False, "--rebuild", help="Replace generated Notion page bodies."),
    parent_page_id: str | None = typer.Option(
        None, "--parent-page-id", help="Create the destination database under this page."
    ),
) -> None:
    """Upsert ranked and tracked jobs to the connected Notion database."""
    with friendly_errors():
        result = sync_notion(
            ctx.obj,
            min_score=min_score,
            all_jobs=all_jobs,
            rebuild=rebuild,
            parent_page_id=parent_page_id,
        )
        if not result["items"]:
            if result["skipped"]:
                console.print(
                    f"Skipped {result['skipped']} expired-only job(s); "
                    "no Notion rows were created.",
                    markup=False,
                )
                return
            console.print("Nothing to sync. Run jobs search/import and rank first.", markup=False)
            return
        console.print(
            f"Notion: {result.get('database_url') or result.get('database_id')}", markup=False
        )
        console.print(
            f"Created {result['created']}, updated {result['updated']}, "
            f"skipped {result['skipped']}."
        )
        table = Table(title="Pipeline sync")
        for heading in ("Result", "Company", "Role", "Status", "Score"):
            table.add_column(heading, overflow="fold")
        for row in result["items"]:
            table.add_row(
                Text(row["result"]),
                Text(row.get("company", "")),
                Text(row.get("role", "")),
                Text(row["status"]),
                str(row.get("score") if row.get("score") is not None else ""),
            )
        console.print(table)
        console.print(
            "Notion is a read-only view; application records remain in this workspace database.",
            markup=False,
        )


@candidate_app.command("import")
def profile_import(
    ctx: typer.Context,
    resume: Path = typer.Argument(..., help="PDF, DOCX, or text resume."),
    approve: bool = typer.Option(
        False, "--approve", help="Save the displayed proposal as a new version."
    ),
) -> None:
    """Extract resume facts and show a proposal; persistence requires --approve."""
    settings: Settings = ctx.obj
    with friendly_errors():
        validate_workspace(settings.workspace)
        if database_status(settings).state != "current":
            raise JobSearchError("Run `jobsearch init` before importing a candidate profile.")
        parsed = parse_resume(resume)
        console.print(f"Extracted {len(parsed.text):,} characters from {parsed.source_name}.")
        profile = extract_profile_sync(settings, parsed)
        console.print("\nCandidate profile proposal — review every fact before approval\n")
        console.print_json(profile.model_dump_json(indent=2, exclude_none=True))
        if not approve:
            console.print(
                "\nNothing saved. Review the proposal, then rerun with --approve to save a version."
            )
            return
        if profile.name is None and not typer.confirm(
            "Name is missing. Add it now?", default=False
        ):
            console.print("Nothing saved. Add the candidate name and import again.")
            return
        if profile.name is None:
            profile.name = typer.prompt("Candidate full name")
        candidate, saved_resume, created = save_approved_profile(settings, profile, parsed)
        if not created:
            console.print(
                f"Resume already imported as version {saved_resume.version}; no duplicate saved."
            )
            return
        console.print(
            f"Approved candidate profile version {candidate.profile_version} saved; "
            f"resume version {saved_resume.version}."
        )


@candidate_app.command("expand")
def profile_expand(ctx: typer.Context) -> None:
    """Research competency signals and save a reviewable private proposal."""
    settings: Settings = ctx.obj
    with friendly_errors():
        proposal, sources = expand_proposal(settings)
        destination = save_expansion_proposal(settings, proposal)
        console.print(
            f"Competency proposal: {len(proposal.items)} additions from {len(sources)} files",
            markup=False,
        )
        for item in proposal.items:
            console.print(
                f"[{item.category}] {item.name} — {item.detail} ({item.source}; {item.approach})",
                markup=False,
            )
        for item in proposal.skipped_sources:
            console.print(f"Skipped: {item}", markup=False)
        for item in proposal.manual_review:
            console.print(f"Review: {item}", markup=False)
        console.print(f"Saved privately: {destination}", markup=False)
        console.print(
            "After reviewing, apply selected categories with `profile expand-apply --proposal "
            f"{destination} --category technical_primary --approve`.",
            markup=False,
        )


@candidate_app.command("expand-apply")
def profile_expand_apply(
    ctx: typer.Context,
    proposal: Path = typer.Option(..., "--proposal", help="Saved private expansion proposal."),
    category: list[str] = typer.Option(
        ..., "--category", help="Category to approve; repeat as needed."
    ),
    approve: bool = typer.Option(False, "--approve", help="Apply these reviewed additions."),
) -> None:
    """Append only selected proposal categories after review and explicit approval."""
    if not approve:
        raise typer.BadParameter("Review the proposal first, then pass --approve.")
    with friendly_errors():
        added = apply_expansion(ctx.obj, proposal, set(category))
        console.print(
            f"Added {len(added)} profile entries: {', '.join(added) or 'no new entries'}",
            markup=False,
        )


@candidate_app.command("show")
def profile_show(ctx: typer.Context) -> None:
    """Display the latest approved candidate snapshot and resume versions."""
    settings: Settings = ctx.obj
    with friendly_errors():
        record = latest_profile(settings) if database_status(settings).state == "current" else None
        if record is None:
            console.print(
                "No approved candidate profile found. Run `jobsearch profile import <resume>`."
            )
            raise typer.Exit(1)
        candidate, resumes = record
        console.print(f"Approved profile v{candidate.profile_version}: {candidate.name}")
        console.print_json(data=candidate.profile_snapshot)
        table = Table("Resume version", "Source", "SHA-256", "Imported")
        for resume in resumes:
            table.add_row(
                str(resume.version),
                resume.source_name,
                resume.source_sha256[:12],
                resume.created_at.isoformat(),
            )
        console.print(table)


def main() -> None:
    try:
        app()
    except JobSearchError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(1) from None
    except OSError:
        typer.echo("Error: Cannot access the requested file or directory.", err=True)
        raise typer.Exit(1) from None
