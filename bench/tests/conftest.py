"""Shared fixtures. Unit tests need no service; the `integration` ones need the stack running."""
import json
from pathlib import Path

import pytest

from bench.config import BenchConfig

DOCS = Path(__file__).resolve().parents[2] / "docs"


@pytest.fixture(scope="session")
def tiny_config():
    return BenchConfig.tiny()


@pytest.fixture(scope="session")
def committed_results():
    """The results file that is committed in the repository (the source of every figure in the docs)."""
    return json.loads((DOCS / "benchmarks" / "results.json").read_text(encoding="utf-8"))
