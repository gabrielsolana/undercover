"""Fixtures for the backend's and the agent's tests."""

import pytest
from fastapi.testclient import TestClient

from backend import agent_service
from backend.database import seed
from backend.main import app


@pytest.fixture(autouse=True)
def database(tmp_path, monkeypatch):
    """Give every test its own freshly seeded SQLite database, never Supabase,
    and send nothing to Langfuse."""
    path = tmp_path / "undercover.db"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.setenv("UNDERCOVER_DB", str(path))
    seed()
    return path


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def agent_told(monkeypatch):
    """Keep the claims the backend tells the agent's service to resume, in place
    of telling it."""
    told = []
    monkeypatch.setattr(agent_service, "resume_claim", told.append)
    return told
