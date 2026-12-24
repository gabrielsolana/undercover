import pytest

from backend.tests.test_workflow import CLAIM, begin, plan


@pytest.mark.parametrize(
    ("phrase", "source", "section"),
    [
        ("wild animals", "manual", 7),
        ("meals without receipts", "manual", 10),
        ("repeat claims", "manual", 9),
        ("trip delay", "wording", 3),
    ],
)
def test_search(phrase, source, section, client):
    results = client.get("/api/guidance/search", params={"q": phrase}).json()
    assert (source, section) in [
        (result["source"], result["section_id"]) for result in results
    ]
    assert all("text" not in result for result in results)
    assert len(results) <= 6


def test_read_is_scoped_and_records_exact_evidence(client):
    run = plan(client, CLAIM)
    attempt = begin(client, run).json()["attempt_id"]
    claim = f"/api/claims/{CLAIM}"
    data = {"attempt_id": attempt}
    sections = client.get("/api/guidance/manual/sections").json()
    assert len(sections) == 14
    assert all("text" not in section for section in sections)
    assert client.get("/api/guidance/evals/sections").status_code == 422
    assert client.post(f"{claim}/guidance/wording/99", json=data).status_code == 404
    other = client.post("/api/claims/CLM-1002/guidance/wording/3", json=data)
    assert other.status_code == 409
    item = client.post(f"{claim}/guidance/manual/10", json=data).json()
    assert item["version"] == "2026.2"
    assert item["title"] == "Meals without receipts"
    assert "$35" in item["text"]
    assert "Customer data" not in item["text"]
    issued = client.get(f"{claim}/steps").json()
    assert len(issued) == 1
    assert issued[0]["evidence"] == item
    assert issued[0]["kind"] == "section_read"


def test_decision_requires_both_sources_and_opened_citation(client):
    run = plan(client, CLAIM)
    attempt = begin(client, run).json()["attempt_id"]
    claim = f"/api/claims/{CLAIM}"
    data = {"attempt_id": attempt}
    decision = dict(
        data,
        decision="refer",
        payout=0,
        reason="Missing receipt.",
        policy_section="Section 3. Trip Delay",
        calculation="",
    )
    assert client.post(f"{claim}/decision", json=decision).status_code == 422
    assert client.post(f"{claim}/guidance/wording/3", json=data).is_success
    assert client.post(f"{claim}/decision", json=decision).status_code == 422
    assert client.post(f"{claim}/guidance/manual/5", json=data).is_success
    assert (
        client.post(
            f"{claim}/decision",
            json=dict(decision, policy_section="Section 7. Emergency Medical"),
        ).status_code
        == 422
    )
    result = client.post(f"{claim}/decision", json=decision).json()
    assert result["manual_version"] == "2026.2"
    assert result["policy_section"] == decision["policy_section"]
