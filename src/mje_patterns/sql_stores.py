"""Database-backed stores. Same behaviour as the in-memory ones, but shared and durable."""
import json
from collections.abc import Callable
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import Engine, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from mje_patterns.db import analyses, webhook_events, jobs
from mje_patterns.models import CoverageResult


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SqlResultStore:
    def __init__(self, engine: Engine, new_id: Callable[[], str] = lambda: uuid4().hex,
                 clock: Callable[[], datetime] = utc_now):
        self._engine = engine
        self._new_id = new_id
        self._clock = clock

    def save(self, result: CoverageResult, idempotency_key: str | None = None) -> str:
        """Store a result and return its analysis_id.

        If the idempotency key was already used, return the EXISTING id.
        The database's unique constraint decides, even for simultaneous requests.
        """
        analysis_id = self._new_id()
        try:
            with self._engine.begin() as conn:
                conn.execute(insert(analyses).values(
                    analysis_id=analysis_id,
                    idempotency_key=idempotency_key,
                    result_json=result.model_dump_json(),
                    created_at=self._clock(),
                ))
            return analysis_id
        except IntegrityError:
            if idempotency_key is None:
                raise
            existing_id = self.find_by_key(idempotency_key)
            if existing_id is None:
                raise
            return existing_id

    def get(self, analysis_id: str) -> CoverageResult | None:
        with self._engine.connect() as conn:
            result_json = conn.execute(
                select(analyses.c.result_json).where(analyses.c.analysis_id == analysis_id)
            ).scalar_one_or_none()
        if result_json is None:
            return None
        return CoverageResult.model_validate_json(result_json)

    def find_by_key(self, idempotency_key: str) -> str | None:
        with self._engine.connect() as conn:
            return conn.execute(
                select(analyses.c.analysis_id).where(analyses.c.idempotency_key == idempotency_key)
            ).scalar_one_or_none()

    def list_ids(self, limit: int = 20, offset: int = 0) -> list:
        query = (select(analyses.c.analysis_id)
                 .order_by(analyses.c.created_at, analyses.c.analysis_id)
                 .limit(limit).offset(offset))
        with self._engine.connect() as conn:
            return list(conn.execute(query).scalars())

    def delete(self, analysis_id: str) -> bool:
        with self._engine.begin() as conn:
            result = conn.execute(delete(analyses).where(analyses.c.analysis_id == analysis_id))
        return result.rowcount == 1

class SqlEventStore:
    def __init__(self, engine: Engine, clock: Callable[[], datetime] = utc_now):
        self._engine = engine
        self._clock = clock

    def try_claim(self, event_id: str) -> bool:
        """Atomically register a new event. True = first time seen, False = duplicate."""
        now = self._clock()
        try:
            with self._engine.begin() as conn:
                conn.execute(insert(webhook_events).values(
                    event_id=event_id, status="received", received_at=now, updated_at=now))
            return True
        except IntegrityError:
            return False

    def mark(self, event_id: str, status: str) -> None:
        with self._engine.begin() as conn:
            conn.execute(update(webhook_events)
                         .where(webhook_events.c.event_id == event_id)
                         .values(status=status, updated_at=self._clock()))

    def is_known(self, event_id: str) -> bool:
        return self.status(event_id) is not None

    def mark_processed(self, event_id: str) -> None:
        self.mark(event_id, "processed")

    def mark_failed(self, event_id: str) -> None:
        self.mark(event_id, "failed")

    def status(self, event_id: str) -> str | None:
        with self._engine.connect() as conn:
            return conn.execute(select(webhook_events.c.status)
                                .where(webhook_events.c.event_id == event_id)).scalar_one_or_none()


JOB_STATUSES = {"pending", "running", "done", "failed"}


class SqlJobStore:
    def __init__(self, engine: Engine, new_id: Callable[[], str] = lambda: uuid4().hex,
                 clock: Callable[[], datetime] = utc_now):
        self._engine = engine
        self._new_id = new_id
        self._clock = clock

    def create(self) -> str:
        job_id = self._new_id()
        now = self._clock()
        with self._engine.begin() as conn:
            conn.execute(insert(jobs).values(
                job_id=job_id, status="pending", created_at=now, updated_at=now))
        return job_id

    def mark_running(self, job_id: str) -> None:
        self._update(job_id, status="running")

    def mark_done(self, job_id: str, analysis_id: str | None = None) -> None:
        self._update(job_id, status="done", analysis_id=analysis_id, error=None)

    def mark_failed(self, job_id: str, error: str | None = None) -> None:
        self._update(job_id, status="failed", error=error)

    def get_status(self, job_id: str) -> str | None:
        job = self.get(job_id)
        return None if job is None else job["status"]

    def get(self, job_id: str) -> dict | None:
        with self._engine.connect() as conn:
            row = conn.execute(select(jobs).where(jobs.c.job_id == job_id)).first()
        if row is None:
            return None
        return {"job_id": row.job_id, "status": row.status,
                "analysis_id": row.analysis_id, "error": row.error}

    def _update(self, job_id: str, **values) -> None:
        if values["status"] not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {values['status']}")
        with self._engine.begin() as conn:
            result = conn.execute(update(jobs).where(jobs.c.job_id == job_id)
                                  .values(**values, updated_at=self._clock()))
        if result.rowcount == 0:
            raise KeyError(f"unknown job: {job_id}")