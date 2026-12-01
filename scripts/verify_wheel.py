"""Install a built wheel into a temporary target and smoke-test it outside the checkout."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from jobsearch.core.workspace import CANONICAL_PATHS

ROOT = Path(__file__).resolve().parents[1]


def main():
    wheels = sorted((ROOT / "dist").glob("ai_job_search_openai-*.whl"))
    if len(wheels) != 1:
        raise SystemExit("Expected exactly one built wheel under dist/; run python -m build first.")
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("JOBSEARCH_", "OPENAI_")) and key != "PYTHONPATH"
    }
    environment["PYTHONUTF8"] = "1"
    with tempfile.TemporaryDirectory(prefix="jobsearch-wheel-") as temporary:
        scratch = Path(temporary).resolve()
        target = scratch / "installed"
        workspace = scratch / "workspace with spaces"
        for relative in CANONICAL_PATHS:
            destination = workspace / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, destination)
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--no-deps",
                "--target",
                str(target),
                str(wheels[0]),
                "--disable-pip-version-check",
                "--quiet",
            ],
            check=True,
            env=environment,
            cwd=scratch,
        )
        program = """
import sys
from pathlib import Path
target = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(target))
import jobsearch
assert Path(jobsearch.__file__).resolve().is_relative_to(target), jobsearch.__file__
from jobsearch.cli import app
for arguments in (["init"], ["db", "status"], ["doctor"]):
    app(args=["--workspace", sys.argv[2], *arguments], standalone_mode=False)
print("Wheel installation and packaged migrations: OK")
"""
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                program,
                str(target),
                str(workspace),
            ],
            check=True,
            env=environment,
            cwd=scratch,
        )


if __name__ == "__main__":
    main()
