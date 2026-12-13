"""Transient measured progress for existing import writers.

Only authenticated, server-derived owner scopes may be read by API callers.
No receipt IDs, credentials, labels or contents enter this telemetry.
Absence or staleness never proves a writer has stopped, succeeded or failed.
The canonical database evidence remains authoritative across processes/restarts.
"""
from contextlib import contextmanager
import logging
from threading import Lock
from time import monotonic

# Use the normal runtime log channel configured by Uvicorn (INFO).
_LOG = logging.getLogger("uvicorn.error")
_LOCK = Lock()
_ACTIVE = {}
_PHASES = frozenset({
    "listing", "receipts", "documents", "preflight", "receipt_lines",
    "replay", "stock_positions", "cadences", "finalizing",
})


_TIMED_STEPS = _PHASES | {"details", "ingestion", "queue_processing", "classification", "duplicate_repair"}
_TIMED_KINDS = {"ah", "jumbo", "lidl", "stock"}


def log_import_timing(kind, phase, seconds, count, outcome):
    """Fixed numeric evidence, never owner, payload or exception text.

    A timing is not proof of success. Counts describe measured work.
    """
    if (kind in _TIMED_KINDS and phase in _TIMED_STEPS
            and outcome in {"returned", "interrupted", "observed"}
            and type(count) is int and count >= 0 and seconds >= 0):
        _LOG.info("inhuis_import_timing kind=%s phase=%s seconds=%.3f count=%d outcome=%s",
                  kind, phase, seconds, count, outcome)


@contextmanager
def measure_import_step(totals, phase):
    """Accumulate elapsed time including failed attempts in a caller-owned map."""
    started = monotonic()
    try:
        yield
    finally:
        seconds, count = totals.get(phase, (0.0, 0))
        totals[phase] = (seconds + max(0.0, monotonic() - started), count + 1)


@contextmanager
def observe_import_activity(scope):
    token = object()
    phase_started = monotonic()
    phase_name = None
    phase_counts = {}
    phase_seconds = {}
    outcome = "interrupted"

    def report(phase, checked=None, total=None):
        nonlocal phase_started, phase_name
        if (phase not in _PHASES
                or (checked is not None and (type(checked) is not int or checked < 0))
                or (total is not None and (type(total) is not int or total < 0))
                or (checked is not None and total is not None and checked > total)):
            return
        with _LOCK:
            current = _ACTIVE.get(scope)
            if current is None or current[0] is not token:
                return
            now = monotonic()
            if phase != phase_name:
                if phase_name is not None:
                    phase_seconds[phase_name] = phase_seconds.get(phase_name, 0.0) + max(0.0, now - phase_started)
                phase_name, phase_started = phase, now
            if checked is not None:
                phase_counts[phase] = max(phase_counts.get(phase, 0), checked)
            _ACTIVE[scope] = (token, now, {
                "phase": phase, "checked": checked, "total": total,
            })

    with _LOCK:
        _ACTIVE[scope] = (token, monotonic(), None)
    try:
        yield report
        outcome = "returned"
    finally:
        owned = False
        with _LOCK:
            current = _ACTIVE.get(scope)
            if current is not None and current[0] is token:
                del _ACTIVE[scope]
                owned = True
                if phase_name is not None:
                    phase_seconds[phase_name] = phase_seconds.get(phase_name, 0.0) + max(0.0, monotonic() - phase_started)
        if owned:
            for phase, seconds in phase_seconds.items():
                log_import_timing(scope[0], phase, seconds, phase_counts.get(phase, 0), outcome)


def read_import_activity(scope):
    with _LOCK:
        current = _ACTIVE.get(scope)
        if current is None or current[2] is None:
            return None
        return {**current[2], "age_seconds": max(0, int(monotonic() - current[1]))}


def has_recent_ah_receipt_transfer(household_id):
    """Private scheduling hint, never a proof of import or stock completion.

    Only defer expensive historical work during measured, incomplete receipt
    transfer in this process. A stalled or finished transfer must not starve
    the existing periodic worker. No user identity is returned.
    """
    owner = str(household_id)
    with _LOCK:
        now = monotonic()
        return any(
            len(scope) == 3 and scope[:2] == ("ah", owner)
            and measurement is not None
            and measurement["phase"] == "receipts"
            and now - measured_at <= 30
            and type(measurement["checked"]) is int
            and type(measurement["total"]) is int
            and measurement["checked"] < measurement["total"]
            for scope, (_, measured_at, measurement) in _ACTIVE.items()
        )
