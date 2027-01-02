import json

import anyio
import pytest
from sqlalchemy import event, select
from sqlalchemy.pool import QueuePool

from backend import database, main


def test_the_latest_run_is_the_last_started_even_in_the_same_second(
    client, monkeypatch
):
    monkeypatch.setattr(main, "now", lambda: "2026-10-01T09:00:00+00:00")
    client.post("/api/runs", json={"cap": 1})
    second = client.post("/api/runs", json={"cap": 2}).json()
    assert client.get("/api/runs/latest").json()["run_id"] == second["run_id"]


class Stop(Exception):
    """Stops a connection before it reaches the network."""


def test_a_postgres_address_gets_our_schema_and_at_most_four_connections():
    url = "postgresql://postgres.ref:secret@pooler.supabase.com:5432/postgres"
    engine = database.engine_for(url)
    assert engine.url.drivername == "postgresql+psycopg"
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == database.POOL_SIZE
    assert database.POOL_SIZE + database.MAX_OVERFLOW <= 4

    seen = {}

    def capture(dialect, record, args, params):
        seen.update(params)
        raise Stop

    event.listen(engine, "do_connect", capture)
    with pytest.raises(Stop):
        engine.connect()
    event.remove(engine, "do_connect", capture)
    assert seen["options"] == "-c search_path=undercover"


def test_supabase_is_used_when_database_url_is_set(monkeypatch):
    url = "postgresql://postgres.ref:secret@pooler.supabase.com:5432/postgres"
    monkeypatch.setenv("DATABASE_URL", url)
    assert database.database_url() == url
    assert database.database_name() == "the undercover schema"


def status_when_the_response_starts(claim_id):
    """Start a claim through the app, and read its status from a second connection
    at the moment the response starts."""
    body = json.dumps({"thread_id": "t-1"}).encode()
    seen = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            query = select(database.claims.c.status).where(
                database.claims.c.claim_id == claim_id
            )
            with database.engine().connect() as other:
                seen.append(other.execute(query).scalar_one())

    scope = {
        "type": "http",
        "method": "POST",
        "path": f"/api/claims/{claim_id}/start",
        "headers": [(b"content-type", b"application/json")],
        "query_string": b"",
    }
    anyio.run(main.app, scope, receive, send)
    return seen[0]


def test_a_change_is_committed_before_the_response_is_sent():
    assert status_when_the_response_starts("CLM-1001") == "in_progress"
