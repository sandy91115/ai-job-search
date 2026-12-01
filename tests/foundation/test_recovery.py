import zipfile

import pytest
from typer.testing import CliRunner

from jobsearch.cli import app
from jobsearch.core.database import initialize_database
from jobsearch.core.exceptions import JobSearchError


def run(settings, *arguments):
    return CliRunner().invoke(app, ["--workspace", str(settings.workspace), *arguments])


@pytest.mark.parametrize(
    "entry", ["CLAUDE.md.exe", "documents//other.txt", "documents/notes.txt:alt"]
)
def test_restore_rejects_noncanonical_paths(settings, entry):
    path = settings.workspace / "unsafe.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(entry, "example")
    result = run(settings, "workspace", "restore", str(path))
    assert isinstance(result.exception, JobSearchError)
    assert "unsafe or unsupported" in str(result.exception)


def test_backup_preserves_existing_zip_and_restores_database(settings):
    initialize_database(settings)
    path = settings.workspace / "backup.zip"
    source = settings.workspace / "CLAUDE.md"
    original = source.read_bytes()
    result = run(settings, "workspace", "backup", "--out", str(path))
    assert result.exit_code == 0, result.output
    zip_bytes = path.read_bytes()
    assert run(settings, "workspace", "backup", "--out", str(path)).exit_code != 0
    assert path.read_bytes() == zip_bytes
    source.write_text("Edited after backup.", encoding="utf-8")
    result = run(settings, "workspace", "restore", str(path), "--confirm", "RESTORE")
    assert result.exit_code == 0, (result.output, result.exception)
    assert source.read_bytes() == original
    assert len(list((settings.data_dir / "backups").glob("*.zip"))) == 1
