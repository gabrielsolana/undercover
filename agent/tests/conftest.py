import pytest
from fastapi.testclient import TestClient

from agent import tools
from backend.main import app


@pytest.fixture
def api(tmp_path, monkeypatch):
    """Point the agent at a backend on a freshly seeded database of its own."""
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(tools, "backend", lambda: TestClient(app))
    with TestClient(app) as client:
        yield client
