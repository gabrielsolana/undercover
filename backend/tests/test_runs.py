from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from fastapi.testclient import TestClient

from backend.db import connect
from backend.main import app
from backend.seed import seed


def start(client, limit=0, ids=None):
    response = client.post("/api/runs", json={"limit": limit, "claim_ids": ids or []})
    assert response.status_code == 200, response.text
    return response.json()


def test_publish_plan_and_enforce_target(client):
    assert client.get("/api/runs/latest").json() is None
    run = start(client, limit=2)
    assert len(run["eligible"]) == 25
    url = f"/api/runs/{run['run_id']}"
    planned = ["CLM-1004", "CLM-1001"]
    items = client.put(f"{url}/plan", json={"claim_ids": planned}).json()["items"]
    assert [item["claim_id"] for item in items] == planned
    assert all(item["state"] == "to_do" for item in items)
    for ids in [["CLM-1001"] * 2, ["outside"], ["CLM-1001", "CLM-1002", "CLM-1003"]]:
        assert client.put(f"{url}/plan", json={"claim_ids": ids}).status_code == 422
    assert client.get("/api/runs/latest").json()["items"] == items
    assert client.post(f"{url}/finish").status_code == 409


def test_concurrent_starts_and_empty_finished_run(client):
    with closing(connect()) as db, db:
        db.execute("UPDATE claims SET status = 'decided'")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: client.post("/api/runs", json={"limit": 0, "claim_ids": []}),
                range(2),
            )
        )
    assert sorted(response.status_code for response in results) == [200, 409]
    run = client.get("/api/runs/latest").json()
    result = client.post(f"/api/runs/{run['run_id']}/finish").json()
    assert result["state"] == "finished"
    assert client.get("/api/runs/latest").json() == result
    assert client.get("/api/runs/unknown").status_code == 404


def test_upgrade_existing_database_and_explicit_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "pilot.db"))
    with closing(connect()) as db:
        seed(db)
        with db:
            db.execute(
                "UPDATE claims SET status = 'decided', decision = 'decline' "
                "WHERE claim_id = 'CLM-1001'"
            )
            db.execute(
                "INSERT INTO steps (claim_id, kind, text, created_at) "
                "VALUES ('CLM-1001', 'message', 'pilot history', '2026-01-01')"
            )
            for table in ("attempts", "work_items", "runs"):
                drop = f"DROP TABLE {table}"  # noqa: S608 -- fixed test-only table names
                db.execute(drop)
    with TestClient(app) as client:
        assert client.get("/api/claims/CLM-1001").json()["decision"] == "decline"
        assert (
            client.get("/api/claims/CLM-1001/steps").json()[0]["text"]
            == "pilot history"
        )
        assert start(client)["target"] == 24
        with closing(connect()) as db:
            seed(db)
        assert client.get("/api/runs/latest").json() is None
        assert len(client.get("/api/claims").json()) == 25
        assert start(client)["target"] == 25
