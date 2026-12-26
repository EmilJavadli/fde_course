"""Things endpoints need, provided through FastAPI's Depends."""
from dataclasses import dataclass
import logging
import secrets
from typing import Annotated
import time

from mje_patterns.webhooks import EventStore

from fastapi import Depends, Query, HTTPException, Header

from mje_patterns.config import Settings, get_settings
from mje_patterns.storage import JobStore, ResultStore

logger = logging.getLogger(__name__)

_store = ResultStore()
_jobs = JobStore()                 

@dataclass
class Page:
    limit: int
    offset: int

def pagination(limit: int = Query(default=10, ge=1, le=100), 
               offset: int = Query(default=0, ge=0)) -> Page:
    return Page(limit=limit, offset=offset)


def get_store() -> ResultStore:
    return _store


def get_job_store() -> JobStore:
    return _jobs


JobsDep = Annotated[JobStore, Depends(get_job_store)]
StoreDep = Annotated[ResultStore, Depends(get_store)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
PageDep = Annotated[Page, Depends(pagination)]

def require_api_key(settings: SettingsDep,
                    x_api_key: Annotated[str | None, Header()] = None) -> None:
    expected = settings.api_key
    if expected is None:                                              # 1. Check configuration FIRST
        logger.error("MJE_API_KEY is not configured; rejecting request")   # 2. Log at ERROR level
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    if x_api_key is None or not secrets.compare_digest(x_api_key, expected.get_secret_value()):
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

    


_events = EventStore()


def get_event_store() -> EventStore:
    return _events


def get_now() -> float:
    return time.time()


EventsDep = Annotated[EventStore, Depends(get_event_store)]
NowDep = Annotated[float, Depends(get_now)]