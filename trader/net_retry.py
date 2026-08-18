"""Issue #35 Phase 1: short bounded local retry for verified safe reads.

Two-level retry model (ChatGPT scope comment 5314621544):

* safe read call
  -> very short bounded local retry (transient packet/TLS/DNS jitter only)
  -> still failing
  -> persist durable retry-later state (``network_retries`` table)
  -> end this Agent/session and return scheduler control
  -> fixed recurring recovery dispatcher retries later

Absolute safety boundary: this module only wraps idempotent read-only
network operations. Order POST/submission, cancel, replace/reprice, and
any other side-effecting remote write must NEVER receive this generic
retry wrapper — a write timeout is ambiguous and remains owned by the
existing idempotency + ``unknown_remote`` + reconciliation model.

Retry classification is structural from real ``httpx`` exception classes
plus HTTP status codes, not string prefixes.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

import httpx

#: Local retry schedule: attempt 1 -> fail -> ~1s -> attempt 2 -> fail
#: -> ~3s -> attempt 3 -> fail -> STOP. Total in-process wall-clock
#: budget stays in single-digit seconds, never minutes.
DEFAULT_LOCAL_RETRY_DELAYS: tuple[float, float] = (1.0, 3.0)

#: Jitter fraction applied to each delay (±20%).
DEFAULT_JITTER_FRACTION = 0.2

#: Transient 5xx statuses that are safe-read retryable (500 kept from the
#: pre-#35 behavior which retried all >=500; 501 Not Implemented is a
#: deterministic server error and never retried).
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class RetryOutcome:
    """Result of a short-bounded safe-read retry loop.

    ``succeeded`` carries the read result; otherwise ``transient_failure``
    is set and the caller must persist durable retry-later state and
    return scheduler control (never sleep for minutes).
    """

    succeeded: bool
    value: object | None = None
    transient_failure: BaseException | None = None
    attempts: int = 0


def is_retryable_http_status(status_code: int) -> bool:
    """Transient HTTP statuses safe to retry for idempotent reads."""
    return status_code in RETRYABLE_STATUS_CODES


def is_retryable_exception(exc: BaseException) -> bool:
    """Structural classification of transient safe-read exceptions.

    Uses real ``httpx`` exception classes, not string prefixes:

    * the full timeout family (``httpx.TimeoutException`` covers
      Connect/Read/Write/Pool timeouts)
    * transport/connect/DNS failures (``httpx.TransportError`` where the
      request was not confirmed delivered — connect errors and pool
      issues; write-timeout ambiguity is irrelevant for reads because a
      GET has no side effect)
    * Issue #35 R5 (review P1-5): read-side proxy/network transport
      failures — ``httpx.ProxyError`` (the issue's core failure mode:
      upstream proxy instability) and ``httpx.NetworkError`` reads that
      died mid-response — are transient for safe reads ONLY. They must
      never be retried on execution write paths (order submit/cancel/
      replace/reprice stay zero-generic-retry).
    """
    if isinstance(exc, httpx.TimeoutException):
        return True
    # ConnectError / ConnectTimeout / PoolTimeout / read-side protocol
    # errors are safe to retry for reads.
    if isinstance(exc, (httpx.ConnectError, httpx.PoolTimeout)):
        return True
    if isinstance(exc, httpx.RemoteProtocolError):
        return True
    # Issue #35 R5 (review P1-5): read-side proxy/network transport
    # failures are transient for safe reads only (see docstring).
    if isinstance(exc, (httpx.ProxyError, httpx.NetworkError)):
        return True
    return False


def retry_safe_read(
    perform: Callable[[], object],
    *,
    sleep: Callable[[float], None],
    delays: tuple[float, ...] = DEFAULT_LOCAL_RETRY_DELAYS,
    jitter_fraction: float = DEFAULT_JITTER_FRACTION,
    rand: random.Random | None = None,
) -> RetryOutcome:
    """Run ``perform`` with a short bounded local retry budget.

    ``perform`` must be a verified safe read (no order POST/cancel/
    replace). When every attempt fails with a retryable transient error,
    the loop terminates deterministically — no multi-minute sleeps — and
    the caller persists durable retry-later state instead.

    Tests inject ``sleep`` (record calls, no wall-clock wait) and a
    seeded ``rand`` for deterministic jitter.
    """
    rng = rand or random
    last_exc: BaseException | None = None
    attempts = 0
    for index in range(len(delays) + 1):
        attempts += 1
        try:
            return RetryOutcome(succeeded=True, value=perform(), attempts=attempts)
        except Exception as exc:  # noqa: BLE001 - classified below
            if not is_retryable_exception(exc):
                raise
            last_exc = exc
            if index < len(delays):
                delay = delays[index]
                jitter = delay * jitter_fraction
                sleep(max(0.0, delay + rng.uniform(-jitter, jitter)))
    assert last_exc is not None
    return RetryOutcome(
        succeeded=False, transient_failure=last_exc, attempts=attempts
    )
