from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.integrations.retailer_accounts.ah import AHAccountSession
from app.services import retailer_account_secure_store as store


def test_ah_session_ciphertext_and_key_survive_runtime_cache_reset(tmp_path, monkeypatch):
    key_path = tmp_path / "retailer.key"
    monkeypatch.delenv("REZZERV_RETAILER_ACCOUNT_KEY", raising=False)
    monkeypatch.setenv("REZZERV_RETAILER_ACCOUNT_KEY_PATH", str(key_path))
    store.reset_retailer_account_key_cache_for_tests()

    session = AHAccountSession(
        access_token="access-secret-value",
        refresh_token="refresh-secret-value",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        member_id="member-1",
    )

    ciphertext = store._fernet().encrypt(store._session_payload(session)).decode("ascii")
    assert "access-secret-value" not in ciphertext
    assert "refresh-secret-value" not in ciphertext
    assert key_path.exists()
    original_key = key_path.read_bytes()

    store.reset_retailer_account_key_cache_for_tests()
    loaded = store._decode_session(ciphertext)

    assert loaded.access_token == session.access_token
    assert loaded.refresh_token == session.refresh_token
    assert loaded.member_id == session.member_id
    assert loaded.expires_at == session.expires_at
    assert key_path.read_bytes() == original_key


def test_personal_credential_scope_never_falls_back_to_household(monkeypatch):
    from app.services import server_session_service as sessions
    import pytest

    class Result:
        def scalar_one_or_none(self):
            return 1 if self.allowed else None

    class Connection:
        def execute(self, statement, params):
            assert params["household_id"] == "household-a"
            assert "u.id = :user_id" in str(statement)
            result = Result()
            result.allowed = params["user_id"] in {"member-a", "member-b"}
            return result

    monkeypatch.setattr(sessions, "resolve_session_context_type", lambda *_: "regular")
    monkeypatch.setattr(sessions, "membership_user_join_condition", lambda *_: "hm.user_email = u.email")
    monkeypatch.setattr(sessions, "membership_active_condition", lambda *_: "1 = 1")
    conn = Connection()
    legacy = store._credential_scope(conn, "household-a", None)
    a = store._credential_scope(conn, "household-a", "member-a")
    b = store._credential_scope(conn, "household-a", "member-b")
    assert legacy[0] == "retailer_account_credentials"
    assert a[0] == b[0] == "personal_retailer_account_credentials"
    assert a[1] == b[1] == " AND user_id = :user_id"
    assert a[2]["user_id"] != b[2]["user_id"]
    for invalid in ("outsider", ""):
        with pytest.raises(ValueError):
            store._credential_scope(conn, "household-a", invalid)
    with pytest.raises(ValueError):
        store._credential_scope(conn, "0", "member-a")


def test_explicit_personal_relink_clears_old_receipt_checkpoint_and_sync_proof(monkeypatch):
    from contextlib import contextmanager

    class Connection:
        def __init__(self):
            self.calls = []

        def execute(self, statement, params):
            self.calls.append((" ".join(str(statement).split()).upper(), params))

    class Engine:
        def __init__(self):
            self.conn = Connection()

        @contextmanager
        def begin(self):
            yield self.conn

    class Encryptor:
        def encrypt(self, _payload):
            return b"encrypted-session"

    monkeypatch.setattr(store, "_fernet", lambda: Encryptor())
    monkeypatch.setattr(store, "_credential_scope", lambda _conn, owner, user: (
        "personal_retailer_account_credentials" if user is not None else "retailer_account_credentials",
        " AND user_id = :user_id" if user is not None else "",
        {"household_id": owner, "provider": "ah", **({"user_id": user} if user is not None else {})},
    ))
    session = AHAccountSession(
        access_token="fresh", refresh_token="secret", expires_at=None, member_id="member",
    )
    engine = Engine()
    store.save_ah_session(engine, "home-1", session, user_id="member-a", new_connection=True)
    statements = [sql for sql, _ in engine.conn.calls]
    assert len(statements) == 3
    assert "PERSONAL_RETAILER_ACCOUNT_CREDENTIALS" in statements[0]
    assert "KNOWN_RECEIPT_IDS_JSON = '[]'" in statements[1]
    assert "HOUSEHOLD_ID = :HOUSEHOLD_ID" in statements[1]
    assert "USER_ID = :USER_ID" in statements[1]
    assert statements[2].startswith("DELETE FROM HOUSEHOLD_SETTINGS")
    proof_params = engine.conn.calls[2][1]
    assert proof_params["household_id"] == "home-1"
    assert "member-a" not in proof_params["setting_key"]
    assert proof_params["setting_key"].endswith(":ah_sync_complete")

    # Automatic token refresh and routine scanning must not clear proof/history.
    engine.conn.calls.clear()
    store.save_ah_session(engine, "home-1", session, user_id="member-a")
    assert len(engine.conn.calls) == 1
    # The existing administrator/household credential is never repurposed.
    engine.conn.calls.clear()
    store.save_ah_session(engine, "home-1", session, new_connection=True)
    assert len(engine.conn.calls) == 1


def test_explicit_ah_connection_resets_pdf_recovery_for_exact_owner(monkeypatch):
    from app.services import ah_receipt_sync_service as sync

    session = AHAccountSession(
        access_token="new", refresh_token="token", expires_at=None, member_id="member",
    )
    class Client:
        def exchange_code(self, _code):
            return session

    saved = []
    monkeypatch.setattr(sync, "save_ah_session", lambda *_args, **kwargs: saved.append(kwargs))
    monkeypatch.setattr(sync, "ah_session_status", lambda *_args, **kwargs: {"connected": True})
    sync.connect_ah_account(None, household_id="home", code_or_redirect="oauth-code", client=Client(), user_id="member-a")
    assert saved.pop() == {"user_id": "member-a", "new_connection": True}
    sync.connect_ah_account(None, household_id="home", code_or_redirect="oauth-code", client=Client())
    assert saved.pop() == {"new_connection": True}


def test_pdf_checkpoint_compare_and_set_is_owner_and_session_bound(monkeypatch):
    from contextlib import contextmanager
    import pytest
    calls = []
    class Result:
        rowcount = 1
    class Conn:
        def execute(self, query, params):
            calls.append((str(query), params))
            return result
    class Engine:
        @contextmanager
        def begin(self):
            yield Conn()
    result = Result()
    monkeypatch.setattr(store, "_credential_scope", lambda conn, house, user: (
        "personal_retailer_account_credentials", " AND user_id = :user_id",
        {"household_id": house, "provider": "ah", "user_id": user},
    ))
    kwargs = dict(previous_json="{}", next_json='{"offset":100,"attempts":[]}',
                  ciphertext="opaque", user_id="member-a")
    store.save_ah_pdf_backfill_checkpoint(Engine(), "home", **kwargs)
    sql, params = calls[0]
    assert "UPDATE personal_retailer_account_credentials" in sql
    assert "user_id = :user_id" in sql
    assert "credential_ciphertext=:ciphertext" in sql
    assert "pdf_backfill_state_json=:previous_json" in sql
    assert "INSERT" not in sql
    assert params["user_id"] == "member-a"
    result.rowcount = 0
    with pytest.raises(ValueError, match="gewijzigd"):
        store.save_ah_pdf_backfill_checkpoint(Engine(), "home", **kwargs)
