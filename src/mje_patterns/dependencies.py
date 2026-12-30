"""Things endpoints need, provided through FastAPI's Depends."""
import logging
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy import Engine

from mje_patterns.config import Settings, get_settings
from mje_patterns.db import create_tables, make_engine
from mje_patterns.sql_stores import SqlEventStore, SqlResultStore, SqlJobStore
from mje_patterns.storage import JobStore
from mje_patterns.file_storage import BlobFileStorage, FileStorage, LocalFileStorage
from mje_patterns.intake_store import SqlIntakeStore

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- database
@lru_cache
def get_engine() -> Engine:
    """Create the database engine once, on first use (not at import time)."""
    settings = get_settings()
    engine = make_engine(settings.database_url.get_secret_value())
    create_tables(engine)
    logger.info("Database engine ready")
    return engine

@lru_cache
def get_file_storage() -> FileStorage:
    """Created once per process, on first use. Local folder or Blob, depending on settings."""
    settings = get_settings()
    if settings.intake_backend == "blob":
        return BlobFileStorage.from_connection_string(
            settings.blob_connection_string.get_secret_value(), settings.blob_container)
    return LocalFileStorage(settings.data_dir / "intake")

EngineDep = Annotated[Engine, Depends(get_engine)]


# ---------------------------------------------------------------- stores
def get_store(engine: EngineDep) -> SqlResultStore:
    return SqlResultStore(engine)


def get_event_store(engine: EngineDep) -> SqlEventStore:
    return SqlEventStore(engine)

def get_intake_store(engine: EngineDep) -> SqlIntakeStore:
    return SqlIntakeStore(engine)

def get_job_store() -> SqlJobStore:
    return SqlJobStore(get_engine())


# ---------------------------------------------------------------- other dependencies
@dataclass
class Page:
    limit: int
    offset: int


def pagination(limit: int = Query(default=10, ge=1, le=100),
               offset: int = Query(default=0, ge=0)) -> Page:
    return Page(limit=limit, offset=offset)


def get_now() -> float:
    return time.time()


def require_api_key(settings: Settings = Depends(get_settings),
                    x_api_key: Annotated[str | None, Header()] = None) -> None:
    if x_api_key is None or not settings.is_valid_api_key(x_api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")


# ---------------------------------------------------------------- shortcuts for endpoints
StoreDep = Annotated[SqlResultStore, Depends(get_store)]
EventsDep = Annotated[SqlEventStore, Depends(get_event_store)]
JobsDep = Annotated[SqlJobStore, Depends(get_job_store)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
PageDep = Annotated[Page, Depends(pagination)]
NowDep = Annotated[float, Depends(get_now)]
FileStorageDep = Annotated[FileStorage, Depends(get_file_storage)]
IntakeStoreDep = Annotated[SqlIntakeStore, Depends(get_intake_store)]