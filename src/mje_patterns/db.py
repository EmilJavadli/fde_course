"""Database tables and engine creation (SQLite locally/tests, Postgres in the cloud)."""
from sqlalchemy import Column, DateTime, Engine, MetaData, String, Table, Text, create_engine, Integer
from sqlalchemy.pool import StaticPool

metadata = MetaData()

analyses = Table(
    "analyses",
    metadata,
    Column("analysis_id", String(32), primary_key=True),
    Column("idempotency_key", String(200), unique=True, nullable=True),
    Column("result_json", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

webhook_events = Table(
    "webhook_events",
    metadata,
    Column("event_id", String(200), primary_key=True),  # primary key = unique
    Column("status", String(20), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

jobs = Table(
    "jobs",
    metadata,
    Column("job_id", String(32), primary_key=True),
    Column("status", String(20), nullable=False),
    Column("analysis_id", String(32), nullable=True),  # set when done
    Column("error", Text, nullable=True),               # set when failed (safe message only)
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

intake_claims = Table(  # exactly-once: one row per file CONTENT (sha256)
    "intake_claims",
    metadata,
    Column("sha256", String(64), primary_key=True),
    Column("status", String(20), nullable=False),  # processing | processed
    Column("file_name", String(500), nullable=False),
    Column("claimed_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

intake_register = Table(  # audit trail: one row per file HANDLED (append-only)
    "intake_register",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("file_name", String(500), nullable=False),
    Column("sha256", String(64), nullable=False, index=True),
    Column("status", String(20), nullable=False),  # processed | failed | duplicate
    Column("row_count", Integer, nullable=False),
    Column("issue_count", Integer, nullable=False),
    Column("message", Text, nullable=False),
    Column("handled_at", DateTime(timezone=True), nullable=False),
)


def make_engine(url: str) -> Engine:
    """Create an engine for a SQLite or Postgres URL."""
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    if url.startswith("sqlite"):
        options: dict = {"connect_args": {"check_same_thread": False}}
        if url in ("sqlite://", "sqlite:///:memory:"):
            options["poolclass"] = StaticPool  # one shared in-memory database
        return create_engine(url, **options)
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)


def create_tables(engine: Engine) -> None:
    metadata.create_all(engine)
