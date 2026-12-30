"""Exactly-once claims and the audit register for the file intake, in the database."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import Engine, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from mje_patterns.db import intake_claims, intake_register

ClaimResult = Literal["claimed", "processing", "processed"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class IntakeRecord:
    file_name: str
    sha256: str
    status: Literal["processed", "failed", "duplicate"]
    rows: int
    issues: int
    message: str
    handled_at: datetime


class SqlIntakeStore:
    def __init__(self, engine: Engine, clock: Callable[[], datetime] = utc_now,
                 stale_after: timedelta = timedelta(minutes=15)) -> None:
        self._engine = engine
        self._clock = clock
        self._stale_after = stale_after

    def now(self) -> datetime:
        return self._clock()

    def claim(self, sha256: str, file_name: str) -> ClaimResult:
        """Try to become THE worker for this file content. The database decides, atomically."""
        now = self._clock()

        # 1. Normal case: insert a new claim. The primary key allows only one winner.
        try:
            with self._engine.begin() as conn:
                conn.execute(insert(intake_claims).values(
                    sha256=sha256, status="processing", file_name=file_name,
                    claimed_at=now, updated_at=now))
            return "claimed"
        except IntegrityError:
            pass

        # 2. Already claimed. Take it over only if that worker seems dead (claim too old).
        cutoff = now - self._stale_after
        with self._engine.begin() as conn:
            taken = conn.execute(
                update(intake_claims)
                .where(intake_claims.c.sha256 == sha256,
                       intake_claims.c.status == "processing",
                       intake_claims.c.claimed_at < cutoff)
                .values(file_name=file_name, claimed_at=now, updated_at=now))
            if taken.rowcount == 1:
                return "claimed"
            status = conn.execute(select(intake_claims.c.status)
                                  .where(intake_claims.c.sha256 == sha256)).scalar_one_or_none()

        # 3. Released in the meantime (a failed file): try once more.
        if status is None:
            return self.claim(sha256, file_name)
        return status

    def complete(self, record: IntakeRecord) -> None:
        """Finish a claimed file: update the claim AND write the register line in ONE transaction."""
        with self._engine.begin() as conn:
            if record.status == "processed":
                conn.execute(update(intake_claims)
                             .where(intake_claims.c.sha256 == record.sha256)
                             .values(status="processed", updated_at=self._clock()))
            else:  # failed: release the claim, so the same content can be sent again later
                conn.execute(delete(intake_claims).where(intake_claims.c.sha256 == record.sha256))
            conn.execute(insert(intake_register).values(**self._row(record)))

    def add_record(self, record: IntakeRecord) -> None:
        """Register line for files that were never claimed (duplicates, too large)."""
        with self._engine.begin() as conn:
            conn.execute(insert(intake_register).values(**self._row(record)))

    def records(self) -> list:
        with self._engine.connect() as conn:
            rows = conn.execute(select(intake_register).order_by(intake_register.c.id)).all()
        return [IntakeRecord(r.file_name, r.sha256, r.status, r.row_count, r.issue_count,
                             r.message, r.handled_at) for r in rows]

    @staticmethod
    def _row(record: IntakeRecord) -> dict:
        return {"file_name": record.file_name, "sha256": record.sha256, "status": record.status,
                "row_count": record.rows, "issue_count": record.issues,
                "message": record.message, "handled_at": record.handled_at}