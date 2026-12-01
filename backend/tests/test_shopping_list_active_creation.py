"""Regression for a competing insert between active-list lookup and creation."""
from sqlalchemy import create_engine, event, text

from app.services.shopping_list_service import get_or_create_active_list
from shopping_list_release1_selftest import _create_shopping_list_fixture


def test_competing_active_list_insert_returns_persisted_winner():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as conn:
        _create_shopping_list_fixture(conn)
        fired = False

        def competing_insert(connection, cursor, statement, params, context, many):
            nonlocal fired
            if not fired and "INSERT INTO shopping_lists(id, household_id, status, created_at)" in statement:
                fired = True
                cursor.execute(
                    "INSERT INTO shopping_lists(id,household_id,status,created_at) VALUES (?,?,?,?)",
                    ("winner", "test-household", "active", "2026-01-01"),
                )

        event.listen(conn, "before_cursor_execute", competing_insert)
        try:
            row = get_or_create_active_list(conn, "test-household")
        finally:
            event.remove(conn, "before_cursor_execute", competing_insert)
        assert fired
        assert row["id"] == "winner"
        assert conn.execute(text("SELECT COUNT(*) FROM shopping_lists")).scalar_one() == 1
        assert get_or_create_active_list(conn, "other-household")["id"] != "winner"
    engine.dispose()
