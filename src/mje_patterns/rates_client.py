"""A resilient client for an external exchange-rate API."""
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import httpx
from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


# ---------- Errors callers can handle ----------
class RateClientError(Exception):
    """Base class for all errors from this client."""


class RateRequestError(RateClientError):
    """The service rejected our request (4xx). Retrying won't help."""


class RateServiceUnavailable(RateClientError):
    """The service kept failing; we gave up after retrying."""


class RateResponseError(RateClientError):
    """The service answered 200, but the body was not usable."""


# ---------- What a valid answer looks like ----------
class RateResponse(BaseModel):
    currency: str
    rate: Decimal = Field(gt=0)


# ---------- Retry settings and backoff ----------
@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 4          # 1 try + up to 3 retries
    base_delay: float = 0.5        # seconds before the 1st retry (before jitter)
    max_delay: float = 8.0         # never wait longer than this between attempts


def backoff_delay(attempt: int, policy: RetryPolicy, rand: Callable[[], float]) -> float:
    """Exponential backoff with full jitter: random wait between 0 and the cap."""
    cap = min(policy.max_delay, policy.base_delay * 2 ** (attempt - 1))
    return cap * rand()


def parse_retry_after(value: str | None) -> float | None:
    """Read a Retry-After header given in seconds. Returns None if absent or unreadable."""
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None                # HTTP-date format: ignore here, fall back to backoff
    return max(seconds, 0.0)


# ---------- The client ----------
class ExchangeRateClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        http: httpx.Client | None = None,
        timeout: httpx.Timeout = httpx.Timeout(10.0, connect=3.0),
        policy: RetryPolicy = RetryPolicy(),
        sleep: Callable[[float], None] = time.sleep,
        rand: Callable[[], float] = random.random,
    ) -> None:
        self._http = http or httpx.Client(timeout=timeout)
        self._base_url = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._policy = policy
        self._sleep = sleep
        self._rand = rand

    def get_rate(self, currency: str, on: date) -> Decimal:
        url = f"{self._base_url}/rates/{currency}"
        params = {"date": on.isoformat()}

        for attempt in range(1, self._policy.max_attempts + 1):
            last_attempt = attempt == self._policy.max_attempts

            # 1. Send the request; network problems become "retryable"
            try:
                response = self._http.get(url, params=params, headers=self._headers)
            except httpx.TransportError as e:            # Timeouts, connection errors, …
                reason = type(e).__name__
                delay = backoff_delay(attempt, self._policy, self._rand)
            else:
                # 2. Success
                if response.status_code == 200:
                    return self._parse(response)

                # 3. Our fault (4xx except 429): stop immediately
                if response.status_code not in RETRYABLE_STATUS:
                    raise RateRequestError(
                        f"Rate service rejected the request: HTTP {response.status_code}")

                # 4. Their fault or "slow down": retry
                reason = f"HTTP {response.status_code}"
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                # TODO Task 1: if retry_after is longer than policy.max_delay, give up now
                if retry_after is not None and retry_after > self._policy.max_delay:
                    raise RateServiceUnavailable(
                        f"Retry-After {retry_after} exceeds maximum allowed delay {self._policy.max_delay}")
                delay = (retry_after if retry_after is not None
                         else backoff_delay(attempt, self._policy, self._rand))

            if last_attempt:
                raise RateServiceUnavailable(
                    f"Rate service failed after {attempt} attempts (last: {reason})")

            logger.warning("Attempt %d/%d failed (%s); retrying in %.2f s",
                           attempt, self._policy.max_attempts, reason, delay)
            self._sleep(delay)

        raise AssertionError("unreachable")              # The loop always returns or raises

    def _parse(self, response: httpx.Response) -> Decimal:
        try:
            return RateResponse.model_validate_json(response.content).rate
        except ValidationError as e:
            raise RateResponseError("Rate service returned an unusable body") from e        # TODO Task 2: validate properly
    