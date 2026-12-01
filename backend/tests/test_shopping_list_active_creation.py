"""Prove competing active-list creation against the migrated PostgreSQL CI database."""
import os
from uuid import uuid4
from sqlalchemy import event, text
from app.testing.postgresql_acceptance_foundation import create_postgresql_runtime_test_engine
from app.services.shopping_list_service import get_or_create_active_list


def verify_competing_active_list_creation():
    if not (os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_OS") == "Linux"
            and os.environ.get("IOS_CI_STARTUP_ONLY") == "true"
            and os.environ.get("REZZERV_ENV") == "test"
            and os.environ.get("POSTGRES_DB") == "inhuis_ios_ci"
            and "127.0.0.1:15432/inhuis_ios_ci" in os.environ.get("DATABASE_URL", "")):
        raise RuntimeError("Only isolated iOS PostgreSQL CI is allowed")
    engine = create_postgresql_runtime_test_engine()
    household = "ios-ci-shopping-race-" + uuid4().hex
    winner = uuid4().hex
    fired = False
    try:
        with engine.begin() as conn:
            assert conn.execute(text("SELECT current_database()")).scalar_one() == "inhuis_ios_ci"
            def competing_insert(connection, cursor, statement, params, context, many):
                nonlocal fired
                if not fired and "INSERT INTO shopping_lists(id, household_id, status, created_at)" in statement:
                    fired = True
                    # A second committed transaction wins after the first lookup.
                    with engine.begin() as rival:
                        rival.execute(text("""
                            INSERT INTO shopping_lists(id,household_id,status,created_at)
                            VALUES (:id,:h,'active','2026-01-01')
                        """), {"id": winner, "h": household})
            event.listen(conn, "before_cursor_execute", competing_insert)
            try:
                row = get_or_create_active_list(conn, household)
            finally:
                event.remove(conn, "before_cursor_execute", competing_insert)
            assert fired
            assert row["id"] == winner
            assert conn.execute(text("SELECT COUNT(*) FROM shopping_lists WHERE household_id=:h AND status='active'"), {"h": household}).scalar_one() == 1
        print("INHUIS_IOS_POSTGRESQL_SHOPPING_CREATION_RACE_GREEN")
    finally:
        engine.dispose()
