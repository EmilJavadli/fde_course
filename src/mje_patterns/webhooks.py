"""Verify and handle webhooks. Pure Python: no FastAPI here."""
import hashlib
import hmac
import logging
from datetime import datetime
import threading

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

TOLERANCE_SECONDS = 300                        # Accept timestamps up to 5 minutes old


class WebhookVerificationError(Exception):
    """The call is not provably from our partner. Never process it."""


class ExportReadyEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=100)
    file_name: str = Field(min_length=1, max_length=255)
    created_at: datetime


def sign(secret: str, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 of '<timestamp>.<body>', as a hex string."""
    message = timestamp.encode() + b"." + body
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify(secret: str, timestamp: str | None, signature: str | None, body: bytes,
           now: float, tolerance: int = TOLERANCE_SECONDS) -> None:
    if not timestamp or not signature:
        raise WebhookVerificationError("missing signature headers")
    try:
        sent_at = int(timestamp)
    except ValueError:
        raise WebhookVerificationError("timestamp is not a number") from None

    # TODO Task 2: reject if sent_at is more than `tolerance` seconds away from `now`
    if abs(now - sent_at) > tolerance:
        raise WebhookVerificationError("timestamp outside of tolerance")

    expected = sign(secret, timestamp, body)
    if not hmac.compare_digest(expected, signature):
        raise WebhookVerificationError("signature mismatch")


class EventStore:
    """Remembers which events we've seen, so retried deliveries are processed once."""

    def __init__(self) -> None:
        self._statuses: dict[str, str] = {}
        self._lock = threading.Lock()

    def try_claim(self, event_id: str) -> bool:
        with self._lock:                       
            if event_id in self._statuses:
                return False
            self._statuses[event_id] = "received"
            return True

    def is_known(self, event_id: str) -> bool:
        return event_id in self._statuses

    def mark_received(self, event_id: str) -> None:
        self._statuses[event_id] = "received"

    def mark_processed(self, event_id: str) -> None:
        self._statuses[event_id] = "processed"

    def status(self, event_id: str) -> str | None:
        return self._statuses.get(event_id)

    def mark(self, event_id: str, status: str) -> None:
        self._statuses[event_id] = status


def handle_export_ready(event: ExportReadyEvent, events: EventStore) -> None:
    """Runs in the background AFTER we answered 202. Real version: fetch the file into the inbox."""
    logger.info("Export %s ready (event %s)", event.file_name, event.event_id)
    events.mark_processed(event.event_id)