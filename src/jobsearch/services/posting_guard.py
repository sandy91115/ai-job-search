"""Run the workspace's canonical posting integrity guard."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Literal

from jobsearch.core.exceptions import IntegrationError


def inspect_posting(
    workspace: Path,
    raw: str,
    *,
    mode: Literal["text", "html"] = "text",
    allow_empty: bool = False,
) -> tuple[str, str]:
    script = workspace / "tools/posting_guard.py"
    try:
        result = subprocess.run(
            [sys.executable, str(script), f"--{mode}", "--json"],
            input=raw,
            capture_output=True,
            encoding="utf-8",
            timeout=30,
            cwd=workspace,
            check=False,
        )
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        raise IntegrationError(
            "Posting text could not be checked by the integrity guard."
        ) from None
    if result.returncode not in (0, 1):
        raise IntegrationError("Posting text could not be checked by the integrity guard.")
    try:
        first, rest = result.stdout.split("--- findings ---\n", 1)
        findings_text, cleaned_part = rest.split("--- text ---\n", 1)
        findings = json.loads(findings_text)
        verdict = first.strip().removeprefix("posting_guard:").strip()
        cleaned = cleaned_part.strip()
    except ValueError:
        raise IntegrationError("Posting integrity guard returned an unreadable result.") from None
    if not cleaned and not allow_empty:
        raise IntegrationError("Posting has no readable text after integrity checks.")
    return cleaned, verdict or str(findings.get("verdict", "review"))
