"""Lidl import periods: personal settings and retained historical household helpers."""
import json
from hashlib import sha256
from uuid import uuid4
from datetime import date, datetime
from zoneinfo import ZoneInfo
from sqlalchemy import text


def _date(value):
    return date.fromisoformat(value) if isinstance(value, str) else value


def get_window(engine, household_id, *, force_automatic=False):
    with engine.connect() as conn:
        row = conn.execute(text("SELECT from_date, to_date, last_imported_date FROM household_lidl_import_windows WHERE household_id=:id"), {"id": household_id}).mappings().first()
    return _window_payload(dict(row or {}), force_automatic=force_automatic)


def _window_payload(data, *, force_automatic=False):
    # Mobile onboarding uses the canonical rolling range even if an old
    # desktop-specific manual range remains saved for this household.
    start = None if force_automatic else _date(data.get("from_date"))
    end = None if force_automatic else _date(data.get("to_date"))
    last = _date(data.get("last_imported_date"))
    today = datetime.now(ZoneInfo('Europe/Amsterdam')).date()
    return {
        "from_date": (start or last or date(today.year - 1, 1, 1)).isoformat(),
        "to_date": (end or today).isoformat(),
        "configured_from_date": start.isoformat() if start else None,
        "configured_to_date": end.isoformat() if end else None,
        "last_imported_date": last.isoformat() if last else None,
        "automatic_from": start is None,
        "automatic_to": end is None,
    }


def _validate_window(start, end):
    if start and end and start > end:
        raise ValueError("Van-datum ligt na tot-datum.")
    if (start is None) != (end is None) and start is None:
        raise ValueError("Kies een van-datum bij een vaste tot-datum.")
    if start and not end and start > datetime.now(ZoneInfo('Europe/Amsterdam')).date():
        raise ValueError("Van-datum ligt in de toekomst.")


def save_window(engine, household_id, start, end):
    _validate_window(start, end)
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO household_lidl_import_windows(household_id, from_date, to_date)
            VALUES (:id, :start, :end)
            ON CONFLICT(household_id) DO UPDATE
            SET from_date=EXCLUDED.from_date, to_date=EXCLUDED.to_date,
                updated_at=CURRENT_TIMESTAMP
        """), {"id": household_id, "start": start, "end": end})
    return get_window(engine, household_id)


def complete_import(engine, household_id, last_day, expected_start, expected_end):
    """Advance only after the browser confirmed a complete, acknowledged history scan.

    A manual date window/backfill must never skip receipts in automatic mode.
    The inclusive last date is re-scanned on the next run for idempotent recovery.
    """
    window = get_window(engine, household_id)
    if (window["from_date"], window["to_date"]) != (expected_start.isoformat(), expected_end.isoformat()):
        raise ValueError("Lidl-importperiode is tijdens het ophalen gewijzigd; start de import opnieuw.")
    if not window["automatic_from"] or not window["automatic_to"] or last_day is None:
        return window
    today = datetime.now(ZoneInfo("Europe/Amsterdam")).date()
    if not (expected_start <= last_day <= expected_end <= today):
        raise ValueError("Lidl-checkpoint valt buiten de gecontroleerde importperiode.")
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO household_lidl_import_windows(household_id, last_imported_date)
            VALUES (:id, :day)
            ON CONFLICT(household_id) DO UPDATE SET
            last_imported_date=CASE
                WHEN household_lidl_import_windows.last_imported_date IS NULL
                    OR household_lidl_import_windows.last_imported_date < EXCLUDED.last_imported_date
                THEN EXCLUDED.last_imported_date
                ELSE household_lidl_import_windows.last_imported_date END,
            updated_at=CURRENT_TIMESTAMP
        """), {"id": household_id, "day": last_day})
    return get_window(engine, household_id)


def personal_window_key(user_id):
    if not str(user_id or "").strip():
        raise ValueError("Gebruikersidentiteit ontbreekt")
    return "lidl_personal_import_window_v1:" + sha256(str(user_id).encode("utf-8")).hexdigest()


def get_personal_window(engine, household_id, user_id, *, force_automatic=False):
    from app.services.retailer_account_secure_store import _credential_scope
    from app.services.personal_retailer_history_service import personal_history_dates

    key = personal_window_key(user_id)
    with engine.connect() as conn:
        _credential_scope(conn, household_id, user_id)
        raw = conn.execute(text("""
            SELECT setting_value FROM household_settings
            WHERE household_id=:household_id AND setting_key=:setting_key
        """), {"household_id": household_id, "setting_key": key}).scalar_one_or_none()
    data = json.loads(raw) if raw is not None else {}
    if not isinstance(data, dict) or set(data) - {"from_date", "to_date"}:
        raise ValueError("Ongeldige opgeslagen persoonlijke Lidl-periode")
    data["last_imported_date"] = personal_history_dates(engine, household_id, user_id)["lidl"]
    return _window_payload(data, force_automatic=force_automatic)


def save_personal_window(engine, household_id, user_id, start, end):
    from app.services.retailer_account_secure_store import _credential_scope

    _validate_window(start, end)
    today = datetime.now(ZoneInfo("Europe/Amsterdam")).date()
    if (start and start > today) or (end and end > today):
        raise ValueError("Importperiode ligt in de toekomst.")
    key = personal_window_key(user_id)
    with engine.begin() as conn:
        _credential_scope(conn, household_id, user_id)
        conn.execute(text("""
            INSERT INTO household_settings
              (id, household_id, setting_key, setting_value, updated_at)
            VALUES (:id, :household_id, :setting_key, :setting_value, CURRENT_TIMESTAMP)
            ON CONFLICT (household_id, setting_key) DO UPDATE SET
              setting_value=EXCLUDED.setting_value, updated_at=CURRENT_TIMESTAMP
        """), {"id": uuid4().hex, "household_id": household_id, "setting_key": key,
                "setting_value": json.dumps({"from_date": start.isoformat() if start else None,
                                            "to_date": end.isoformat() if end else None})})
    return get_personal_window(engine, household_id, user_id)
