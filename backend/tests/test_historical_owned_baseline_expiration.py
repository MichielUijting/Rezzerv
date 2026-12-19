"""Historical baseline invalidation is transaction-bound and fail-closed.

A prior safe stock projection must not survive invalidated source lines.
Actual PostgreSQL chain proof remains required by the release gate.
"""
from datetime import date
from unittest.mock import patch

import pytest

from app.services import historical_household_stock_writer as writer


BASELINE = {
    "inventory_id": "inv-1",
    "inventory_event_id": "event-1",
    "quantity": 3,
    "source_fingerprint": "a" * 64,
}


class Result:
    def __init__(self, *, rows=None, count=0):
        self.rows = list(rows or [])
        self.rowcount = count

    def mappings(self):
        return self

    def first(self):
        return self.rows[0] if self.rows else None


class Conn:
    def __init__(self, *, event_source="historical_auto_stock", failed_delete=None):
        self.events = []
        self.event_source = event_source
        self.failed_delete = failed_delete

    def execute(self, query, params):
        sql = str(query)
        self.events.append((sql, params))
        assert params["household_id"] == "home-1"
        if "FROM inventory_events" in sql:
            return Result(rows=[{
                "id": "event-1", "event_type": "baseline",
                "source": self.event_source, "quantity": 3,
                "effective_at": "2026-11-20T00:00:00+00:00",
            }])
        if sql.lstrip().startswith("DELETE FROM"):
            assert params["article_id"] == "ha-1"
            return Result(count=0 if self.failed_delete in sql else 1)
        raise AssertionError("Unexpected SQL: " + sql)


def _expire(conn, *, has_manual=False, has_article=True, stock=True):
    with patch.object(
        writer, "_lock_owned_article",
        return_value={"id": "ha-1", "naam": "Product"} if has_article else None,
    ), patch.object(
        writer, "_block_existing_business_history", return_value=has_manual,
    ), patch.object(
        writer, "_existing_baseline_stock",
        return_value={"id": "inv-1", "aantal": 3} if stock else None,
    ):
        return writer._expire_unreferenced_owned_baseline(
            conn, owner="home-1", article_id="ha-1",
            baseline=BASELINE, cutoff=date(2026, 11, 20),
        )


def test_expiration_removes_only_proven_owned_stock_event_and_baseline():
    conn = Conn()
    assert _expire(conn) is True
    deletions = [(sql, params) for sql, params in conn.events if sql.lstrip().startswith("DELETE")]
    assert len(deletions) == 3
    assert "DELETE FROM inventory\n" in deletions[0][0]
    assert "DELETE FROM inventory_events" in deletions[1][0]
    assert "DELETE FROM household_historical_auto_stock_baselines" in deletions[2][0]
    assert all(params["article_id"] == "ha-1" for _, params in deletions)
    assert all("DELETE FROM raw_receipts" not in sql for sql, _ in deletions)


@pytest.mark.parametrize("has_manual,has_article", [(True, True), (False, False)])
def test_custom_history_or_inactive_article_preserves_stock(has_manual, has_article):
    conn = Conn()
    assert _expire(conn, has_manual=has_manual, has_article=has_article) is False
    assert not conn.events


def test_changed_baseline_event_is_not_deleted():
    conn = Conn(event_source="manual")
    with pytest.raises(ValueError, match="niet meer intact"):
        _expire(conn)
    assert all("DELETE" not in sql for sql, _ in conn.events)


def test_changed_inventory_blocks_transaction_and_rolls_back_in_caller():
    conn = Conn(failed_delete="DELETE FROM inventory\n")
    with pytest.raises(ValueError, match="mag niet"):
        _expire(conn)
    assert not any("DELETE FROM inventory_events" in sql for sql, _ in conn.events)


def test_zero_quantity_baseline_has_no_stock_row_to_remove():
    conn = Conn()
    zero = {**BASELINE, "inventory_id": None, "quantity": 0}
    with patch.object(writer, "_lock_owned_article", return_value={"id": "ha-1"}), \
         patch.object(writer, "_block_existing_business_history", return_value=False), \
         patch.object(writer, "_existing_baseline_stock", return_value=None):
        # Mocked event's saved quantity must match; no destructive SQL follows.
        with pytest.raises(ValueError, match="niet meer intact"):
            writer._expire_unreferenced_owned_baseline(
                conn, owner="home-1", article_id="ha-1",
                baseline=zero, cutoff=date(2026, 11, 20),
            )
    assert all("DELETE" not in sql for sql, _ in conn.events)


def test_incomplete_historical_source_stops_before_any_repair_or_write():
    conn = object()
    with patch.object(writer, "_locked_cutover", return_value=date(2026, 11, 20)), \
         patch.object(writer, "load_automatic_historical_stock",
                      return_value={"status": "source_limit_reached"}) as preflight, \
         patch.object(writer, "_prepare_historical_article_links") as repair, \
         patch.object(writer, "_owned_baselines") as baselines, \
         patch("app.services.household_onboarding_service.ensure_store_onboarding_prediction_defaults_if_missing") as defaults:
        outcome = writer.refresh_automatic_historical_stock(conn, household_id="home-1")
    assert outcome["status"] == "not_ready"
    assert outcome["source_status"] == "source_limit_reached"
    preflight.assert_called_once_with(conn, household_id="home-1")
    repair.assert_not_called()
    baselines.assert_not_called()
    defaults.assert_not_called()


def test_source_becoming_incomplete_after_repair_aborts_outer_transaction():
    conn = object()
    with patch.object(writer, "_locked_cutover", return_value=date(2026, 11, 20)), \
         patch.object(writer, "load_automatic_historical_stock",
                      side_effect=[{"status": "calculated"}, {"status": "source_limit_reached"}]), \
         patch.object(writer, "_prepare_historical_article_links") as repair, \
         patch("app.services.household_onboarding_service.ensure_store_onboarding_prediction_defaults_if_missing"):
        with pytest.raises(ValueError, match="transactie afgebroken"):
            writer.refresh_automatic_historical_stock(conn, household_id="home-1")
    repair.assert_called_once()


def test_expiring_historical_member_preserves_stock_when_confirmed_synonym_has_current_history():
    conn = object()
    calculated = {
        "status": "calculated", "quantities": {},
        "source_fingerprint": "a" * 64, "synonym_groups": {},
    }
    with patch.object(writer, "_locked_cutover", return_value=date(2026, 11, 20)), \
         patch.object(writer, "load_automatic_historical_stock", return_value=calculated), \
         patch.object(writer, "_prepare_historical_article_links"), \
         patch("app.services.household_onboarding_service.ensure_store_onboarding_prediction_defaults_if_missing"), \
         patch("app.services.historical_household_duplicate_repair.repair_proven_historical_household_duplicates", return_value={"merged": 0}), \
         patch("app.services.household_consumable_review.fill_unknown_catalog_consumables", return_value=0), \
         patch.object(writer, "_owned_baselines", return_value={"ha-1": BASELINE}), \
         patch.object(writer, "ensure_locationless_inventory_identity_guard"), \
         patch.object(writer, "confirmed_household_synonym_group", return_value=("ha-1", "ha-2")), \
         patch.object(writer, "_block_existing_business_history", return_value=True) as blocked, \
         patch.object(writer, "_expire_unreferenced_owned_baseline") as expire, \
         patch.object(writer, "_sync_historical_purchase_cadences", return_value={}):
        report = writer.refresh_automatic_historical_stock(conn, household_id="home-1")
    blocked.assert_called_once_with(conn, "home-1", ("ha-1", "ha-2"))
    expire.assert_not_called()
    assert report["skipped"] == 1
    assert report["expired"] == 0


@pytest.mark.parametrize("quantity", [0, 3])
def test_opening_stock_event_and_baseline_are_one_dependent_statement(quantity):
    class CreationConn:
        def __init__(self):
            self.calls = []
        def execute(self, query, params):
            self.calls.append((str(query), params))
            return self
        def scalar_one(self):
            return self.calls[-1][1]["event_id"]

    conn = CreationConn()
    with patch.object(writer, "apply_inventory_purchase_by_identity", return_value="inv-1") as purchase:
        writer._create_baseline(
            conn, owner="home-1", article_id="ha-1", article_name="Melk",
            qty=quantity, fingerprint="a" * 64, cutoff=date(2026, 11, 20),
        )
    assert len(conn.calls) == 1
    sql, params = conn.calls[0]
    assert "WITH inserted_event AS (" in sql
    assert "INSERT INTO inventory_events" in sql
    assert "INSERT INTO household_historical_auto_stock_baselines" in sql
    assert "FROM inserted_event" in sql
    assert "RETURNING inventory_event_id" in sql
    assert params["household_id"] == "home-1"
    assert params["article_id"] == "ha-1"
    assert params["quantity"] == quantity
    assert params["source"] == writer.SOURCE
    assert params["inventory_id"] == ("inv-1" if quantity else None)
    if quantity:
        purchase.assert_called_once_with(conn, household_id="home-1",
            household_article_id="ha-1", quantity=quantity, space_id=None, sublocation_id=None)
    else:
        purchase.assert_not_called()


def test_synonym_component_locks_owned_active_articles_in_one_ordered_read():
    class LockConn:
        def __init__(self):
            self.calls = []
        def execute(self, query, params):
            self.calls.append((str(query), params))
            return self
        def mappings(self):
            return self
        def all(self):
            return [{"id": "a", "naam": "Melk"}]

    conn = LockConn()
    result = writer._lock_owned_articles(conn, "home-1", ("b", "a"))
    assert set(result) == {"a"}  # the writer must skip an incomplete component
    assert len(conn.calls) == 1
    sql, params = conn.calls[0]
    assert "household_id = :household_id" in sql
    assert "COALESCE(status, 'active') = 'active'" in sql
    assert "ORDER BY id" in sql and "FOR UPDATE" in sql
    assert params == {"household_id": "home-1", "article_ids": ["a", "b"]}
