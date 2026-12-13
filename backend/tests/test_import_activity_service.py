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
