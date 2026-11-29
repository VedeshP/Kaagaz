from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from common.spec import load_specs_dir  # noqa: E402

PERSONAS = json.loads((ROOT / "data" / "personas.json").read_text(encoding="utf-8"))
DOC_INDEX = json.loads((ROOT / "data" / "documents" / "index.json").read_text(encoding="utf-8"))
TODAY = date.fromisoformat(PERSONAS["reference_date"])


@pytest.fixture(scope="session")
def specs():
    return load_specs_dir(ROOT / "specs")


@pytest.fixture()
def gov_client(tmp_path, monkeypatch):
    """A TestClient on a fresh govapi database."""
    from fastapi.testclient import TestClient

    from govapi import db
    from govapi.main import app

    db.configure(tmp_path / "govapi.db")
    monkeypatch.delenv("GOVAPI_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOVAPI_API_KEY", raising=False)
    with TestClient(app) as client:
        yield client
    db.configure(None)
