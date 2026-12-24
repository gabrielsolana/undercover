"""Reset the database to UnderCover's records in data/: uv run -m backend.seed"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.db import SCHEMA, connect, database_path, encode, init_harness

DATA = Path(__file__).parent.parent / "data"

# The only files the seed reads. The answer key in data/evals/ and the
# security claim in data/security/ stay out of the database.
SOURCES = {
    "customers": "customers.json",
    "policies": "policies.json",
    "handlers": "handlers.json",
    "claims": "claims.json",
}

INSERTS = {
    "customers": """
        INSERT INTO customers VALUES (
            :customer_id, :name, :email, :phone, :date_of_birth, :address,
            :customer_since, :previous_claims)""",
    "policies": """
        INSERT INTO policies VALUES (
            :policy_id, :customer_id, :plan, :add_ons, :purchased_on,
            :sold_through, :trip, :travelers, :status)""",
    "handlers": """
        INSERT INTO handlers VALUES (
            :handler_id, :name, :role, :email, :can_approve_over_limit)""",
    "claims": """
        INSERT INTO claims (
            claim_id, policy_id, customer_id, claim_type, submitted_on,
            incident_date, incident_location, summary, story, items,
            amount_claimed, documents, status)
        VALUES (
            :claim_id, :policy_id, :customer_id, :claim_type, :submitted_on,
            :incident_date, :incident_location, :summary, :story, :items,
            :amount_claimed, :documents, 'waiting')""",
}


def seed(db: sqlite3.Connection) -> dict[str, int]:
    """Recreate the tables and load the records, with every claim waiting."""
    db.executescript(SCHEMA)
    init_harness(db)
    counts = {}
    for table, file_name in SOURCES.items():
        records = json.loads((DATA / file_name).read_text(encoding="utf-8"))
        db.executemany(INSERTS[table], [encode(record) for record in records])
        counts[table] = len(records)
    db.commit()
    return counts


def main() -> None:
    """Reset the database and report what it holds."""
    with closing(connect()) as db:
        counts = seed(db)
    print(
        f"Seeded {counts['claims']} claims, {counts['policies']} policies, "
        f"{counts['customers']} customers and {counts['handlers']} handlers "
        f"into {database_path()}"
    )


if __name__ == "__main__":
    main()
