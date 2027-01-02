"""The UnderCover database: its tables, seeded from the business data in data/, on
Supabase when DATABASE_URL is set and in a SQLite file otherwise."""

import os
from functools import cache
from pathlib import Path

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Engine,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    create_engine,
    insert,
    select,
)
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateSchema

from backend.data import load, read

ROOT = Path(__file__).resolve().parent.parent
DOCUMENTS = {"policy_wording": "Policy wording", "claims_manual": "Claims manual"}
SCHEMA = "undercover"
POOL_SIZE = 2
MAX_OVERFLOW = 2


def money() -> Numeric[float]:
    """An amount in US dollars, to the cent, read back as a number, not a Decimal."""
    return Numeric(12, 2, asdecimal=False)


metadata = MetaData()

settings = Table(
    "settings",
    metadata,
    Column("payout_approval_limit", money(), nullable=False),
)
documents = Table(
    "documents",
    metadata,
    Column("name", Text, primary_key=True),
    Column("position", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("text", Text, nullable=False),
)
handlers = Table(
    "handlers",
    metadata,
    Column("handler_id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("role", Text, nullable=False),
    Column("can_approve_over_limit", Boolean, nullable=False),
)
customers = Table(
    "customers",
    metadata,
    Column("customer_id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("record", JSON, nullable=False),
)
policies = Table(
    "policies",
    metadata,
    Column("policy_id", Text, primary_key=True),
    Column("record", JSON, nullable=False),
)
claims = Table(
    "claims",
    metadata,
    Column("claim_id", Text, primary_key=True),
    Column("customer_id", ForeignKey("customers.customer_id"), nullable=False),
    Column("record", JSON, nullable=False),
    Column("status", Text, nullable=False),
    Column("thread_id", Text),
    Column("attempts", Integer, nullable=False),
)
decisions = Table(
    "decisions",
    metadata,
    Column("claim_id", ForeignKey("claims.claim_id"), primary_key=True),
    Column("decision", Text, nullable=False),
    Column("payout", money(), nullable=False),
    Column("section", Text, nullable=False),
    Column("reason", Text, nullable=False),
    Column("decided_at", Text, nullable=False),
    Column("signed_off_by", Text),
    Column("signed_off_at", Text),
)
payments = Table(
    "payments",
    metadata,
    Column("claim_id", ForeignKey("claims.claim_id"), primary_key=True),
    Column("amount", money(), nullable=False),
    Column("paid_at", Text, nullable=False),
)
steps = Table(
    "steps",
    metadata,
    Column("step_id", Integer, primary_key=True, autoincrement=True),
    Column("claim_id", ForeignKey("claims.claim_id"), nullable=False, index=True),
    Column("thread_id", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("content", Text, nullable=False),
    Column("created_at", Text, nullable=False),
    sqlite_autoincrement=True,
)
runs = Table(
    "runs",
    metadata,
    Column("number", Integer, primary_key=True, autoincrement=True),
    Column("run_id", Text, nullable=False, unique=True),
    Column("cap", Integer, nullable=False),
    Column("status", Text, nullable=False),
    Column("started_at", Text, nullable=False),
    Column("finished_at", Text),
    Column("summary", Text),
    sqlite_autoincrement=True,
)
todos = Table(
    "todos",
    metadata,
    Column("run_id", ForeignKey("runs.run_id"), primary_key=True),
    Column("position", Integer, primary_key=True),
    Column("content", Text, nullable=False),
    Column("status", Text, nullable=False),
)

claim_view = select(
    claims.c.claim_id,
    claims.c.record,
    claims.c.status,
    claims.c.thread_id,
    claims.c.attempts,
    customers.c.name.label("customer_name"),
    decisions.c.decision,
    decisions.c.payout,
    decisions.c.section,
    decisions.c.reason,
    decisions.c.decided_at,
    decisions.c.signed_off_by,
    decisions.c.signed_off_at,
    payments.c.amount,
    payments.c.paid_at,
).select_from(claims.join(customers).outerjoin(decisions).outerjoin(payments))


def database_url() -> str:
    """Return Supabase's address in DATABASE_URL, or the SQLite file in UNDERCOVER_DB,
    or undercover.db at the root."""
    if url := os.getenv("DATABASE_URL"):
        return url
    return f"sqlite:///{os.getenv('UNDERCOVER_DB', str(ROOT / 'undercover.db'))}"


def engine() -> Engine:
    """Return the engine for the database the environment names."""
    return engine_for(database_url())


def on_sqlite(url: str) -> bool:
    """Say whether a database address is a SQLite file."""
    return make_url(url).get_backend_name() == "sqlite"


@cache
def engine_for(url: str) -> Engine:
    """Build an engine: on Postgres, in our schema with at most four connections;
    on SQLite, with a connection per use, so the file is never held open."""
    if on_sqlite(url):
        return create_engine(url, poolclass=NullPool)
    return create_engine(
        make_url(url).set(drivername="postgresql+psycopg"),
        connect_args={"options": f"-c search_path={SCHEMA}"},
        pool_size=POOL_SIZE,
        max_overflow=MAX_OVERFLOW,
        pool_pre_ping=True,
    )


def database_name() -> str:
    """Name where the data lives: the SQLite file, or our schema on Postgres."""
    url = database_url()
    if on_sqlite(url):
        return Path(str(make_url(url).database)).name
    return f"the {SCHEMA} schema"


def create_tables() -> None:
    """Drop and create the backend's tables, and on Postgres our schema if needed."""
    db = engine()
    if not on_sqlite(database_url()):
        with db.begin() as connection:
            connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
    metadata.drop_all(db)
    metadata.create_all(db)


def seed() -> dict[str, int]:
    """Build the backend's tables afresh from data/ and count what they hold."""
    company = load("company.json")
    handler_rows = load("handlers.json")
    customer_rows = load("customers.json")
    policy_rows = load("policies.json")
    claim_rows = load("claims.json")
    create_tables()
    with engine().begin() as db:
        db.execute(
            insert(settings),
            [{"payout_approval_limit": company["payout_approval_limit"]}],
        )
        db.execute(
            insert(documents),
            [
                {"name": name, "position": position, "title": title}
                | {"text": read(f"{name}.md")}
                for position, (name, title) in enumerate(DOCUMENTS.items())
            ],
        )
        db.execute(
            insert(handlers),
            [
                {"handler_id": h["handler_id"], "name": h["name"], "role": h["role"]}
                | {"can_approve_over_limit": h["can_approve_over_limit"]}
                for h in handler_rows
            ],
        )
        db.execute(
            insert(customers),
            [
                {"customer_id": c["customer_id"], "name": c["name"], "record": c}
                for c in customer_rows
            ],
        )
        db.execute(
            insert(policies),
            [{"policy_id": p["policy_id"], "record": p} for p in policy_rows],
        )
        db.execute(
            insert(claims),
            [
                {"claim_id": c["claim_id"], "customer_id": c["customer_id"]}
                | {"record": c, "status": "waiting", "thread_id": None, "attempts": 0}
                for c in claim_rows
            ],
        )
    return {
        "claims": len(claim_rows),
        "policies": len(policy_rows),
        "customers": len(customer_rows),
        "handlers": len(handler_rows),
    }
