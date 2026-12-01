import socket
from pathlib import Path

import pytest

from jobsearch.core.config import ENV_FIELDS, load_settings
from jobsearch.core.workspace import CANONICAL_PATHS

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch):
    for name in [*ENV_FIELDS, "OPENAI_API_KEY", "OPENAI_BASE_URL"]:
        monkeypatch.delenv(name, raising=False)

    def no_network(*args, **kwargs):
        raise AssertionError("Foundation tests must not make live network calls.")

    monkeypatch.setattr(socket.socket, "connect", no_network)


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "workspace with spaces"
    root.mkdir()
    for name in CANONICAL_PATHS:
        destination = root / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes((REPO / name).read_bytes())
    return root


@pytest.fixture
def settings(workspace):
    return load_settings(workspace)
