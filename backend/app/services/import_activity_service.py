"""Transient measured progress for existing import writers.

Only authenticated, server-derived owner scopes may be read by API callers.
No receipt IDs, credentials, labels or contents enter this telemetry.
Absence or staleness never proves a writer has stopped, succeeded or failed.
The canonical database evidence remains authoritative across processes/restarts.
"""
from contextlib import contextmanager
from threading import Lock
from time import monotonic

_LOCK = Lock()
_ACTIVE = {}
_PHASES = frozenset({
    "listing", "receipts", "documents", "preflight", "receipt_lines",
    "replay", "stock_positions", "cadences", "finalizing",
})


@contextmanager
def observe_import_activity(scope):
    token = object()

    def report(phase, checked=None, total=None):
        if (phase not in _PHASES
                or (checked is not None and (type(checked) is not int or checked < 0))
                or (total is not None and (type(total) is not int or total < 0))
                or (checked is not None and total is not None and checked > total)):
            return
        with _LOCK:
            current = _ACTIVE.get(scope)
            if current is None or current[0] is not token:
                return
            _ACTIVE[scope] = (token, monotonic(), {
                "phase": phase, "checked": checked, "total": total,
            })

    with _LOCK:
        _ACTIVE[scope] = (token, monotonic(), None)
    try:
        yield report
    finally:
        with _LOCK:
            current = _ACTIVE.get(scope)
            if current is not None and current[0] is token:
                del _ACTIVE[scope]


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
