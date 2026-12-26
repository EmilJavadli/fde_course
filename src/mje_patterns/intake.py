"""Pick up customer files dropped into a folder and process each one exactly once."""
import csv
import hashlib
import io
import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import pandas as pd

from mje_patterns.formats import CustomerFormat
from mje_patterns.normalize import MappingError, NormalizedData, normalize, read_excel_rows

logger = logging.getLogger(__name__)

ALLOWED_SUFFIXES = {".csv", ".xlsx"}
MARKER_SUFFIX = ".done"                       # Sender writes journals.csv, THEN journals.csv.done

Handler = Callable[[NormalizedData, Path], None]


# ---------------------------------------------------------------- folders
@dataclass(frozen=True)
class IntakeFolders:
    root: Path

    @property
    def inbox(self) -> Path:
        return self.root / "inbox"

    @property
    def processed(self) -> Path:
        return self.root / "processed"

    @property
    def failed(self) -> Path:
        return self.root / "failed"

    @property
    def duplicates(self) -> Path:
        return self.root / "duplicates"

    @property
    def register_file(self) -> Path:
        return self.root / "register.jsonl"

    def create(self) -> None:
        for folder in (self.inbox, self.processed, self.failed, self.duplicates):
            folder.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- the audit trail
@dataclass
class IntakeRecord:
    file_name: str
    sha256: str
    status: Literal["processed", "failed", "duplicate"]
    rows: int
    issues: int
    message: str
    handled_at: str


class Register:
    """Append-only log of every file handled (one JSON object per line)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def records(self) -> list:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as f:
            return [IntakeRecord(**json.loads(line)) for line in f if line.strip()]

    def already_processed(self, sha256: str) -> bool:
        return any(r.sha256 == sha256 and r.status == "processed" for r in self.records())

    def append(self, record: IntakeRecord) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(record)) + "\n")


# ---------------------------------------------------------------- helpers
def file_sha256(path: Path) -> str:
    """Fingerprint of the file's CONTENT: same bytes → same hash, whatever the name."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):     # 1 MB at a time
            digest.update(chunk)
    return digest.hexdigest()


def marker_for(path: Path) -> Path:
    return path.with_name(path.name + MARKER_SUFFIX)


def ready_files(inbox: Path) -> list:
    """Data files the sender has FINISHED writing (their .done marker exists)."""
    return sorted(p for p in inbox.iterdir()
                  if p.suffix.lower() in ALLOWED_SUFFIXES and marker_for(p).exists())


def read_rows(path: Path, fmt: CustomerFormat) -> pd.DataFrame:
    content = path.read_bytes()
    if path.suffix.lower() == ".xlsx":
        return read_excel_rows(content, fmt)
    try:
        return pd.read_csv(io.BytesIO(content), dtype=str, encoding="utf-8-sig",
                           sep=None, engine="python")
    except (pd.errors.ParserError, pd.errors.EmptyDataError, csv.Error, UnicodeDecodeError) as e:
        raise MappingError(f"Could not read CSV file: {e}") from None


def move_to(path: Path, folder: Path) -> Path:
    """Move without overwriting: journals.csv → journals_1.csv if the name is taken."""
    target = folder / path.name
    n = 1
    while target.exists():
        target = folder / f"{path.stem}_{n}{path.suffix}"
        n += 1
    path.replace(target)
    return target


# ---------------------------------------------------------------- processing
def _handle_new_file(path: Path, sha: str, fmt: CustomerFormat, handler: Handler,
                     stamp: str, max_bytes: int) -> IntakeRecord:
    def failed(message: str, rows: int = 0, issues: int = 0) -> IntakeRecord:
        return IntakeRecord(path.name, sha, "failed", rows, issues, message, stamp)

    # TODO Task 1: fail files larger than max_bytes BEFORE reading them
    if path.stat().st_size > max_bytes:
        return failed(f"File is larger than {max_bytes} bytes")

    try:
        data = normalize(read_rows(path, fmt), fmt)
    except MappingError as e:
        return failed(str(e))

    if data.issues:                                       # Policy: all-or-nothing
        first = data.issues[0]
        return failed(f"{len(data.issues)} row issue(s); first: row {first.row}, "
                      f"{first.column}: {first.problem}", issues=len(data.issues))

    try:
        handler(data, path)
    except Exception:
        logger.exception("Handler failed for %s", path.name)
        return failed("Processing failed; see server logs", rows=len(data.df))

    return IntakeRecord(path.name, sha, "processed", len(data.df), 0, "OK", stamp)


def process_file(path: Path, fmt: CustomerFormat, folders: IntakeFolders, register: Register,
                 handler: Handler, now: Callable[[], datetime], max_bytes: int) -> IntakeRecord:
    sha = file_sha256(path)
    stamp = now().isoformat(timespec="seconds")

    if register.already_processed(sha):
        record = IntakeRecord(path.name, sha, "duplicate", 0, 0,
                              "Same content was already processed", stamp)
        target_folder = folders.duplicates
    else:
        record = _handle_new_file(path, sha, fmt, handler, stamp, max_bytes)
        target_folder = folders.processed if record.status == "processed" else folders.failed

    register.append(record)                    # 1. Write the audit record FIRST…
    move_to(path, target_folder)               # 2. …THEN move the file out of the inbox
    marker_for(path).unlink(missing_ok=True)
    logger.info("%s → %s (%s)", path.name, record.status, record.message)
    return record


def scan_inbox(folders: IntakeFolders, fmt: CustomerFormat, handler: Handler,
               now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
               max_bytes: int = 50_000_000) -> list:
    folders.create()
    register = Register(folders.register_file)
    return [process_file(path, fmt, folders, register, handler, now, max_bytes)
            for path in ready_files(folders.inbox)]