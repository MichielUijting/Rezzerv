from app.services import import_activity_service as activity


def test_progress_is_scoped_measured_and_removed_after_writer(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(activity, "monotonic", lambda: clock[0])
    scope = ("ah", "home", "member")
    with activity.observe_import_activity(scope) as report:
        report("listing", 100)
        assert activity.read_import_activity(scope) == {
            "phase": "listing", "checked": 100, "total": None, "age_seconds": 0}
        assert activity.read_import_activity(("ah", "home", "admin")) is None
        assert activity.read_import_activity(("ah", "other", "member")) is None
        report("receipts", 423, 431)
        clock[0] += 12
        assert activity.read_import_activity(scope) == {
            "phase": "receipts", "checked": 423, "total": 431, "age_seconds": 12}
        report("receipts", 432, 431)
        assert activity.read_import_activity(scope)["checked"] == 423
    assert activity.read_import_activity(scope) is None


def test_old_reporter_cannot_clear_or_overwrite_newer_measurement():
    scope = ("stock", "home")
    with activity.observe_import_activity(scope) as old:
        old("preflight")
        with activity.observe_import_activity(scope) as new:
            new("receipt_lines", 2, 10)
            old("finalizing")
            assert activity.read_import_activity(scope)["phase"] == "receipt_lines"
    assert activity.read_import_activity(scope) is None


def test_only_recent_incomplete_ah_transfer_defers_same_household(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(activity, "monotonic", lambda: clock[0])
    with activity.observe_import_activity(("ah", "home", "member")) as report:
        report("listing", 100)
        assert not activity.has_recent_ah_receipt_transfer("home")
        report("receipts", 20, 100)
        assert activity.has_recent_ah_receipt_transfer("home")
        assert not activity.has_recent_ah_receipt_transfer("other")
        clock[0] += 31
        assert not activity.has_recent_ah_receipt_transfer("home")
        report("receipts", 99, 100)
        assert activity.has_recent_ah_receipt_transfer("home")
        report("receipts", 100, 100)
        assert not activity.has_recent_ah_receipt_transfer("home")
        report("documents")
        assert not activity.has_recent_ah_receipt_transfer("home")
    assert not activity.has_recent_ah_receipt_transfer("home")


def test_phase_timing_counts_elapsed_not_poll_ticks_and_never_logs_scope(monkeypatch, caplog):
    import logging
    clock = [100.0]
    monkeypatch.setattr(activity, "monotonic", lambda: clock[0])
    with caplog.at_level(logging.INFO, logger=activity._LOG.name):
        with activity.observe_import_activity(("stock", "private-household")) as report:
            report("preflight")
            clock[0] += 2
            report("receipt_lines", 0, 10)
            clock[0] += 3
            report("receipt_lines", 5, 10)
            clock[0] += 4
            report("replay")
            clock[0] += 1
            report("receipt_lines", 10, 10)
            clock[0] += 2
    assert "kind=stock phase=preflight seconds=2.000 count=0 outcome=returned" in caplog.text
    assert "kind=stock phase=receipt_lines seconds=9.000 count=10 outcome=returned" in caplog.text
    assert "kind=stock phase=replay seconds=1.000 count=0 outcome=returned" in caplog.text
    assert "private-household" not in caplog.text
    assert activity.read_import_activity(("stock", "private-household")) is None


def test_timing_accumulates_failed_steps_without_exposing_exception(monkeypatch, caplog):
    import logging
    import pytest
    clock = [0.0]
    monkeypatch.setattr(activity, "monotonic", lambda: clock[0])
    totals = {}
    with activity.measure_import_step(totals, "details"):
        clock[0] += 1
    with pytest.raises(ValueError):
        with activity.measure_import_step(totals, "details"):
            clock[0] += 2
            raise ValueError("private-receipt")
    assert totals == {"details": (3.0, 2)}
    with caplog.at_level(logging.INFO, logger=activity._LOG.name):
        activity.log_import_timing("ah", "details", *totals["details"], "observed")
        activity.log_import_timing("private-household", "details", 3, 2, "observed")
        activity.log_import_timing("ah", "private-receipt", 3, 2, "observed")
    assert "kind=ah phase=details seconds=3.000 count=2 outcome=observed" in caplog.text
    assert "private-" not in caplog.text


def test_interrupted_observer_does_not_claim_success(caplog):
    import logging
    import pytest
    with caplog.at_level(logging.INFO, logger=activity._LOG.name):
        with pytest.raises(RuntimeError):
            with activity.observe_import_activity(("ah", "private-owner", "private-member")) as report:
                report("receipts", 2, 10)
                raise RuntimeError("private-receipt")
    assert "kind=ah phase=receipts" in caplog.text
    assert "outcome=interrupted" in caplog.text
    assert "private-" not in caplog.text
