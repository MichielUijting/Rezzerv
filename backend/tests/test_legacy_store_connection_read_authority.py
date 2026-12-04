"""Legacy shared store connection status must not leak via direct API reads."""
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app import main


def _deny(*_args, **_kwargs):
    raise HTTPException(status_code=403, detail="Beheerder vereist")


def test_regular_member_cannot_list_legacy_household_store_connections(monkeypatch):
    monkeypatch.setattr(main, "require_household_admin_context", _deny)
    with pytest.raises(HTTPException) as exc:
        main.get_store_connections(householdId="home", authorization="member")
    assert exc.value.status_code == 403


def test_regular_member_cannot_read_legacy_import_batch_even_with_uuid(monkeypatch):
    monkeypatch.setattr(main, "require_household_admin_context", _deny)
    with pytest.raises(HTTPException) as exc:
        main.get_latest_purchase_import_batch_for_connection(
            connection_id="found-in-browser", authorization="member",
        )
    assert exc.value.status_code == 403


def test_admin_batch_lookup_is_bound_to_own_household(monkeypatch):
    monkeypatch.setattr(main, "require_household_admin_context", lambda *_args, **_kw: {
        "active_household_id": "home-1",
    })
    conn = MagicMock()
    conn.execute.return_value.mappings.return_value.first.return_value = None
    engine = MagicMock()
    engine.begin.return_value.__enter__.return_value = conn
    monkeypatch.setattr(main, "engine", engine)

    result = main.get_latest_purchase_import_batch_for_connection(
        connection_id="external-connection", authorization="admin",
    )
    assert result == {"batch_id": None, "import_status": None, "created_at": None}
    sql = " ".join(str(conn.execute.call_args.args[0]).split()).upper()
    params = conn.execute.call_args.args[1]
    assert "AND HOUSEHOLD_ID = :HOUSEHOLD_ID" in sql
    assert params == {"connection_id": "external-connection", "household_id": "home-1"}
