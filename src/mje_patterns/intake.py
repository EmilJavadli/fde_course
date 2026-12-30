"""Cloud-ready file intake.

Files live in a FileStorage (local folder or Azure Blob Storage).
Exactly-once and the audit trail live in the database.
So any number of replicas can scan the same inbox safely.
"""
import csv
import hashlib
import io
import logging
from collections.abc import Callable
from pathlib import PurePosixPath

import pandas as pd

from mje_patterns.file_storage import (DUPLICATES, FAILED, MARKER_SUFFIX, PROCESSED,
                                       FileStorage, ready_files)
from mje_patterns.formats import CustomerFormat
from mje_patterns.intake_store import IntakeRecord, SqlIntakeStore
from mje_patterns.normalize import MappingError, NormalizedData, normalize, read_excel_rows

logger = logging.getLogger(__name__)

Handler = Callable[[NormalizedData, str, str], None]  # (clean data, file name, sha256)


def read_rows(name: str, content: bytes, fmt: CustomerFormat) -> pd.DataFrame:
    if name.lower().endswith(".xlsx"):
        return read_excel_rows(content, fmt)
    try:
        return pd.read_csv(io.BytesIO(content), dtype=str, encoding="utf-8-sig",
                           sep=None, engine="python")
    except (pd.errors.ParserError, pd.errors.EmptyDataError, csv.Error, UnicodeDecodeError) as e:
        raise MappingError(f"Could not read CSV file: {e}") from None


def _evaluate(name: str, content: bytes, sha: str, fmt: CustomerFormat, handler: Handler,
              store: SqlIntakeStore) -> IntakeRecord:
    """Decide the outcome for a NEW file. Same checks as Lesson 4B."""
    short = PurePosixPath(name).name

    def outcome(status, message, rows=0, issues=0) -> IntakeRecord:
        return IntakeRecord(short, sha, status, rows, issues, message, store.now())

    try:
        data = normalize(read_rows(name, content, fmt), fmt)
    except MappingError as e:
        return outcome("failed", str(e))

    if data.issues:  # policy: all-or-nothing
        first = data.issues[0]
        return outcome("failed", f"{len(data.issues)} row issue(s); first: row {first.row}, "
                                 f"{first.column}: {first.problem}", issues=len(data.issues))
    try:
        handler(data, short, sha)
    except Exception:
        logger.exception("Handler failed for %s", short)
        return outcome("failed", "Processing failed; see server logs", rows=len(data.df))

    return outcome("processed", "OK", rows=len(data.df))


def process_file(name: str, storage: FileStorage, store: SqlIntakeStore, fmt: CustomerFormat,
                 handler: Handler, max_bytes: int) -> IntakeRecord | None:
    """Handle one ready file. Returns None if another worker is (or was) handling it."""
    short = PurePosixPath(name).name

    # Step 1. Too big: reject without reading. Whoever moves it first records it.
    try:
        too_big = storage.size(name) > max_bytes
    except FileNotFoundError:  # already moved by another worker
        return None
    if too_big:
        if storage.move(name, FAILED) is None:
            return None
        record = IntakeRecord(short, "", "failed", 0, 0,
                              f"File is larger than {max_bytes} bytes", store.now())
        store.add_record(record)
        storage.delete(name + MARKER_SUFFIX)
        return record

    # Step 2. Read and fingerprint.
    try:
        content = storage.read(name)
    except FileNotFoundError:  # already moved by another worker
        return None
    sha = hashlib.sha256(content).hexdigest()

    # Step 3. Ask the database who handles this content.
    claim = store.claim(sha, name)
    if claim == "processing":  # another worker is busy with it: leave it for now
        return None
    if claim == "processed":  # same content was already processed: duplicate
        if storage.move(name, DUPLICATES) is None:
            return None
        record = IntakeRecord(short, sha, "duplicate", 0, 0,
                              "Same content was already processed", store.now())
        store.add_record(record)
        storage.delete(name + MARKER_SUFFIX)
        return record

    # Steps 4-7. We own it: process, move out of the inbox, finish claim + register, clean up.
    record = _evaluate(name, content, sha, fmt, handler, store)
    storage.move(name, PROCESSED if record.status == "processed" else FAILED)
    store.complete(record)
    storage.delete(name + MARKER_SUFFIX)
    logger.info("%s -> %s (%s)", short, record.status, record.message)
    return record


def scan_inbox(storage: FileStorage, store: SqlIntakeStore, fmt: CustomerFormat,
               handler: Handler, max_bytes: int = 50_000_000) -> list:
    records = []
    for name in ready_files(storage):
        record = process_file(name, storage, store, fmt, handler, max_bytes)
        if record is not None:
            records.append(record)
    return records