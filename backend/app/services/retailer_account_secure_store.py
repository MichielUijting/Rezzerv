"""Encrypted retailer account storage: legacy household and explicit personal scopes."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.integrations.retailer_accounts.ah import AHAccountSession

_PROVIDER = "ah"
_KEY_ENV = "REZZERV_RETAILER_ACCOUNT_KEY"
_KEY_PATH_ENV = "REZZERV_RETAILER_ACCOUNT_KEY_PATH"
_DEFAULT_KEY_PATH = "/app/secrets/retailer_accounts.key"
_key_lock = RLock()
_cached_fernet: Fernet | None = None


def _fernet() -> Fernet:
    global _cached_fernet
    with _key_lock:
        if _cached_fernet is not None:
            return _cached_fernet

        configured = str(os.getenv(_KEY_ENV, "") or "").strip().encode("ascii")
        if configured:
            key = configured
        else:
            path = Path(os.getenv(_KEY_PATH_ENV, _DEFAULT_KEY_PATH))
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                path.parent.chmod(0o700)
            except OSError:
                pass
            if path.exists():
                key = path.read_bytes().strip()
            else:
                key = Fernet.generate_key()
                temp = path.with_suffix(path.suffix + ".tmp")
                temp.write_bytes(key + b"\n")
                try:
                    temp.chmod(0o600)
                except OSError:
                    pass
                os.replace(temp, path)
                try:
                    path.chmod(0o600)
                except OSError:
                    pass

        try:
            _cached_fernet = Fernet(key)
        except (ValueError, TypeError) as exc:
            raise RuntimeError("REZZERV_RETAILER_ACCOUNT_KEY is geen geldige Fernet-sleutel") from exc
        return _cached_fernet


def _session_payload(session: AHAccountSession) -> bytes:
    return json.dumps(
        {
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
            "expires_at": session.expires_at.isoformat() if session.expires_at else None,
            "member_id": session.member_id,
        },
        separators=(",", ":"),
    ).encode("utf-8")


def _decode_session(ciphertext: str) -> AHAccountSession:
    try:
        raw = _fernet().decrypt(str(ciphertext).encode("ascii"))
    except InvalidToken as exc:
        raise RuntimeError("Opgeslagen AH-accountkoppeling kan niet worden ontsleuteld") from exc
    payload = json.loads(raw.decode("utf-8"))
    expires_at = None
    if payload.get("expires_at"):
        expires_at = datetime.fromisoformat(str(payload["expires_at"]))
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
    return AHAccountSession(
        access_token=str(payload["access_token"]),
        refresh_token=str(payload["refresh_token"]),
        expires_at=expires_at,
        member_id=str(payload.get("member_id") or "").strip() or None,
    )


def _credential_scope(conn, household_id: str, user_id: str | None):
    """Use only the explicitly selected scope; never fall back to another owner."""
    household_id = str(household_id or "").strip()
    if not household_id or household_id == "0":
        if user_id is not None:
            raise ValueError("Regulier huishouden vereist voor persoonlijke winkelkoppeling")
    params = {"household_id": household_id, "provider": _PROVIDER}
    if user_id is None:
        return "retailer_account_credentials", "", params
    user_id = str(user_id).strip()
    if not user_id:
        raise ValueError("Gebruikersidentiteit ontbreekt")
    from app.services.server_session_service import (
        membership_active_condition, membership_user_join_condition,
        resolve_session_context_type,
    )
    if resolve_session_context_type(conn, household_id) != "regular":
        raise ValueError("Regulier huishouden vereist voor persoonlijke winkelkoppeling")
    join = membership_user_join_condition(conn)
    active = membership_active_condition(conn)
    membership = conn.execute(text(f"""
        SELECT 1 FROM app_users u JOIN household_memberships hm ON {join}
        WHERE u.id = :user_id AND hm.household_id = :household_id AND {active}
        LIMIT 1
    """), {"user_id": user_id, "household_id": household_id}).scalar_one_or_none()
    if membership is None:
        raise ValueError("Actief huishoudlidmaatschap ontbreekt voor winkelkoppeling")
    params["user_id"] = user_id
    return "personal_retailer_account_credentials", " AND user_id = :user_id", params


def save_ah_session(
    engine: Engine, household_id: str, session: AHAccountSession, *,
    user_id: str | None = None, new_connection: bool = False,
) -> None:
    """Store rotating tokens without resetting history; explicit re-link starts a fresh import."""
    ciphertext = _fernet().encrypt(_session_payload(session)).decode("ascii")
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        owner_column = ", user_id" if user_id is not None else ""
        owner_value = ", :user_id" if user_id is not None else ""
        conn.execute(
            text(
                f"""
                INSERT INTO {table}(
                    household_id, provider, credential_ciphertext, expires_at, updated_at{owner_column}
                )
                VALUES (:household_id, :provider, :credential_ciphertext, :expires_at, CURRENT_TIMESTAMP{owner_value})
                ON CONFLICT(household_id, provider{owner_column}) DO UPDATE SET
                    credential_ciphertext = excluded.credential_ciphertext,
                    expires_at = excluded.expires_at,
                    updated_at = CURRENT_TIMESTAMP,
                    pdf_backfill_state_json = CASE WHEN :new_connection THEN :empty_pdf_state ELSE {table}.pdf_backfill_state_json END
                """
            ),
            {
                **params,
                "credential_ciphertext": ciphertext,
                "expires_at": session.expires_at,
                "new_connection": bool(new_connection),
                "empty_pdf_state": "{}",
            },
        )
        if new_connection and user_id is not None:
            # An explicit OAuth re-link may be a different AH account. Its old
            # personal receipt checkpoint and onboarding proof must never apply.
            # A token refresh/sync does not use this flag.
            conn.execute(text(f"""
                UPDATE {table}
                SET known_receipt_ids_json = '[]', last_sync_at = NULL
                WHERE household_id = :household_id AND provider = :provider{owner_predicate}
            """), params)
            from app.services.store_onboarding_progress_service import _personal_ah_sync_key
            conn.execute(text("""
                DELETE FROM household_settings
                WHERE household_id = :household_id AND setting_key = :setting_key
            """), {
                "household_id": household_id,
                "setting_key": _personal_ah_sync_key(user_id),
            })


def get_ah_session(engine: Engine, household_id: str, *, user_id: str | None = None) -> AHAccountSession | None:
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        row = conn.execute(
            text(
                f"""
                SELECT credential_ciphertext
                FROM {table}
                WHERE household_id = :household_id AND provider = :provider{owner_predicate}
                LIMIT 1
                """
            ),
            params,
        ).mappings().first()
    if not row:
        return None
    return _decode_session(str(row["credential_ciphertext"]))


def delete_ah_session(engine: Engine, household_id: str, *, user_id: str | None = None) -> bool:
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        result = conn.execute(
            text(
                f"""
                DELETE FROM {table}
                WHERE household_id = :household_id AND provider = :provider{owner_predicate}
                """
            ),
            params,
        )
        return bool(result.rowcount)


def get_known_ah_receipt_ids(engine: Engine, household_id: str, *, user_id: str | None = None) -> set[str]:
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        value = conn.execute(
            text(
                f"""
                SELECT known_receipt_ids_json
                FROM {table}
                WHERE household_id = :household_id AND provider = :provider{owner_predicate}
                LIMIT 1
                """
            ),
            params,
        ).scalar_one_or_none()
    try:
        values = json.loads(str(value or "[]"))
    except json.JSONDecodeError:
        values = []
    return {str(item) for item in values if str(item).strip()}


def mark_ah_receipts_synced(engine: Engine, household_id: str, receipt_ids: set[str], *, user_id: str | None = None) -> None:
    existing = get_known_ah_receipt_ids(engine, household_id, user_id=user_id)
    merged = sorted(existing | {str(item) for item in receipt_ids if str(item).strip()})
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        conn.execute(
            text(
                f"""
                UPDATE {table}
                SET known_receipt_ids_json = :known_receipt_ids_json,
                    last_sync_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE household_id = :household_id AND provider = :provider{owner_predicate}
                """
            ),
            {
                **params,
                "known_receipt_ids_json": json.dumps(merged, separators=(",", ":")),
            },
        )


def load_ah_pdf_backfill_checkpoint(engine: Engine, household_id: str, session: AHAccountSession, *,
                                    user_id: str | None = None) -> tuple[str, str]:
    """Read only the exact active credential; never create or fall back."""
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        row = conn.execute(text(f"""
            SELECT credential_ciphertext, pdf_backfill_state_json FROM {table}
            WHERE household_id=:household_id AND provider=:provider{owner_predicate}
        """), params).mappings().first()
    if row is None or _decode_session(str(row["credential_ciphertext"])) != session:
        raise ValueError("AH-herstelkoppeling is gewijzigd")
    return str(row["pdf_backfill_state_json"]), str(row["credential_ciphertext"])


def save_ah_pdf_backfill_checkpoint(engine: Engine, household_id: str, *,
                                    previous_json: str, next_json: str, ciphertext: str,
                                    user_id: str | None = None) -> None:
    """Compare-and-set existing scope. Relink/disconnect stops stale progress."""
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        result = conn.execute(text(f"""
            UPDATE {table} SET pdf_backfill_state_json=:next_json
            WHERE household_id=:household_id AND provider=:provider{owner_predicate}
              AND credential_ciphertext=:ciphertext AND pdf_backfill_state_json=:previous_json
        """), {**params, "previous_json": previous_json, "next_json": next_json,
               "ciphertext": ciphertext})
        if result.rowcount != 1:
            raise ValueError("AH-herstelvoortgang is inmiddels gewijzigd")


def touch_ah_sync(engine: Engine, household_id: str, *, user_id: str | None = None) -> None:
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        conn.execute(
            text(
                f"""
                UPDATE {table}
                SET last_sync_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
                WHERE household_id = :household_id AND provider = :provider{owner_predicate}
                """
            ),
            params,
        )


def ah_session_status(engine: Engine, household_id: str, *, user_id: str | None = None) -> dict[str, object]:
    with engine.begin() as conn:
        table, owner_predicate, params = _credential_scope(conn, household_id, user_id)
        row = conn.execute(
            text(
                f"""
                SELECT expires_at, last_sync_at
                FROM {table}
                WHERE household_id = :household_id AND provider = :provider{owner_predicate}
                LIMIT 1
                """
            ),
            params,
        ).mappings().first()
    if not row:
        return {"provider": "ah", "connected": False, "persistence": "encrypted_database"}
    expires_at = row.get("expires_at")
    last_sync_at = row.get("last_sync_at")
    return {
        "provider": "ah",
        "connected": True,
        "persistence": "encrypted_database",
        "expires_at": expires_at.isoformat() if hasattr(expires_at, "isoformat") else expires_at,
        "last_sync_at": last_sync_at.isoformat() if hasattr(last_sync_at, "isoformat") else last_sync_at,
    }


def reset_retailer_account_key_cache_for_tests() -> None:
    global _cached_fernet
    with _key_lock:
        _cached_fernet = None
