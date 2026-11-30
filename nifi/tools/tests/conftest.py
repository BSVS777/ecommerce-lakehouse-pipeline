"""Shared helpers for the NiFi tooling tests."""
import os
from pathlib import Path

import pytest

DEFAULT_FLOW = Path(__file__).resolve().parents[2] / "flows" / "ingest-to-raw.json"


@pytest.fixture(scope="session")
def flow_file() -> Path:
    return Path(os.environ.get("FLOW_FILE", DEFAULT_FLOW))
