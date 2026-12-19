"""Durable, household-scoped first-store onboarding without retailer credentials.

Only new regular households are seeded by quick-start. A finished result
requires an AH credential or a completed household-scoped retailer import run;
receipt queue IDs must belong to that same run. Empty histories remain distinct
from persistent account connections.
This is separate from the canonical receipt-import status authority.
"""
from __future__ import annotations

import json
from uuid import uuid4

from sqlalchemy import text
from app.services.personal_retailer_history_service import read_personal_history_progress

STORE_CODES = ("ah", "jumbo", "lidl")
SETTING_KEY = "first_store_onboarding_v1"
RESULTS = frozenset({"success", "empty", "partial", "failed"})
FINISHED = frozenset({"success", "empty", "partial"})


def _empty_state(*, available: bool = False) -> dict:
    return {"available": available, "selected": [], "results": {}}


def _personal_key(user_id: str | None) -> str:
    if user_id is None:
        return SETTING_KEY
    from hashlib import sha256
    if not str(user_id).strip():
        raise ValueError("Gebruikersidentiteit ontbreekt")
    return SETTING_KEY + ":" + sha256(str(user_id).encode("utf-8")).hexdigest()


def _read(conn, household_id: str, user_id: str | None = None) -> dict:
    raw = conn.execute(text("""
        SELECT setting_value FROM household_settings
        WHERE household_id = :household_id AND setting_key = :setting_key
    """), {"household_id": household_id, "setting_key": _personal_key(user_id)}).scalar_one_or_none()
    if raw is None:
        return _empty_state()
    try:
        data = json.loads(raw)
        selected = data["selected"]
        results = data["results"]
        if not isinstance(selected, list) or not isinstance(results, dict):
            raise ValueError("Invalid store onboarding state")
        if len(set(selected)) != len(selected) or any(code not in STORE_CODES for code in selected):
            raise ValueError("Invalid store onboarding selection")
        if any(code not in selected or result not in RESULTS or (result == "empty" and code == "ah") or (result == "partial" and (code != "ah" or user_id is None)) for code, result in results.items()):
            raise ValueError("Invalid store onboarding result")
    except (TypeError, KeyError, ValueError) as exc:
        raise RuntimeError("Ongeldige opgeslagen winkelonboarding; geen automatische reset.") from exc
    state = {"available": True, "selected": selected, "results": results}
    if user_id is not None:
        state["personal"] = True
        state["pending"] = data.get("pending", True) is True
    return state


def read_store_onboarding(conn, household_id: str, *, user_id: str | None = None) -> dict:
    """Never seed legacy households or change data on a read."""
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("Regulier huishouden vereist")
    return _read(conn, owner, user_id)


def seed_store_onboarding(conn, household_id: str, *, user_id: str | None = None) -> None:
    """Called inside the same registration/quick-start transaction."""
    owner = str(household_id or "").strip()
    if not owner or owner == "0":
        raise ValueError("Regulier huishouden vereist")
    conn.execute(text("""
        INSERT INTO household_settings
          (id, household_id, setting_key, setting_value, updated_at)
        VALUES (:id, :household_id, :setting_key, :setting_value, CURRENT_TIMESTAMP)
        ON CONFLICT (household_id, setting_key) DO NOTHING
    """), {
        "id": uuid4().hex, "household_id": owner, "setting_key": _personal_key(user_id),
        "setting_value": json.dumps({"selected": [], "results": {}, **({"pending": True} if user_id is not None else {})}, sort_keys=True),
    })


def _write(conn, household_id: str, state: dict, user_id: str | None = None) -> dict:
    result = conn.execute(text("""
        UPDATE household_settings
        SET setting_value = :setting_value, updated_at = CURRENT_TIMESTAMP
        WHERE household_id = :household_id AND setting_key = :setting_key
    """), {
        "household_id": household_id, "setting_key": _personal_key(user_id),
        "setting_value": json.dumps({
            "selected": state["selected"], "results": state["results"],
            **({"pending": state["pending"]} if user_id is not None else {}),
        }, sort_keys=True, separators=(",", ":")),
    })
    if result.rowcount != 1:
        raise RuntimeError("Winkelonboarding kon niet veilig worden opgeslagen")
    return state


class HistoricalStockProcessing(ValueError):
    """Retryable processing state, not a completed import or a review error."""

    def __init__(self, status, *, proof=None, activity=None):
        self.status = status
        # Public, household-scoped counts only; no source identifiers or rows.
        self.progress = {key: proof[key] for key in
                         ("physical_lines", "linked_lines", "incomplete_baselines")
                         if proof and type(proof.get(key)) is int and proof[key] >= 0}
        if activity is not None:
            self.progress["activity"] = activity
        super().__init__("De historische voorraad wordt nog verwerkt." if status == "processing"
                         else "De historische voorraadverwerking is tijdelijk gepauzeerd wegens onderhoud.")


def _require_final_historical_stock(conn, household_id, state):
    # Store account/scan success is distinct from full opening-stock coverage.
    # Only the last selected result (or explicit skip after an actual import)
    # needs this read-only check. Never re-open a completed retailer scan.
    if state.get("pending") or not any(
        result in {"success", "partial"} for result in state["results"].values()
    ):
        return
    from app.services.historical_household_stock_writer import (
        read_historical_stock_completion, read_historical_stock_processing,
    )
    from app.services.import_activity_service import read_import_activity
    activity = read_import_activity(("stock", str(household_id)))
    # Recent measured work is a reason to defer confirmation, never proof
    # of success. Avoid replaying thousands of rows every browser poll.
    if activity is not None and activity["age_seconds"] <= 30:
        raise HistoricalStockProcessing("processing", activity=activity)
    proof = read_historical_stock_completion(conn, household_id=household_id)
    if proof["complete"]:
        return
    status = read_historical_stock_processing(conn, household_id=household_id, proof=proof)
    if status == "processing_failed":
        raise ValueError("De automatische historische voorraadverwerking is mislukt. De bonnen blijven bewaard. Controleer Historische aankopen.")
    if status != "review_required":
        raise HistoricalStockProcessing(status, proof=proof, activity=activity)
    if proof.get("reason") == "source_not_ready":
        raise ValueError(
            "Historische voorraad nog niet volledig verwerkt: "
            "de volledige historische bron kon nog niet betrouwbaar worden gecontroleerd. "
            "De bonnen blijven bewaard."
        )
    unlinked = int(proof.get("unresolved_identity_lines", 0))
    unknown = int(proof.get("unproven_quantity_lines", 0)) + int(proof.get("missing_source_lines", 0))
    baselines = int(proof.get("incomplete_baselines", 0))
    # The worker has committed this exact incomplete outcome. Do not retry
    # it as ordinary progress or expose receipt/identity data in the error.
    raise ValueError(
        "Historische voorraad nog niet volledig verwerkt: "
        f"{unlinked} artikelregels zonder geldige huishoudartikelkoppeling, "
        f"{unknown} artikelregels met onvoldoende bron- of hoeveelheidsbewijs, "
        f"{baselines} niet-bevestigde beginvoorraadposities. "
        "De bonnen blijven bewaard. Controleer zo nodig Historische aankopen."
    )


def update_store_selection(conn, household_id: str, selected: list[str], *, user_id: str | None = None) -> dict:
    owner = str(household_id or "").strip()
    state = read_store_onboarding(conn, owner, user_id=user_id)
    if not state["available"]:
        raise ValueError("Deze winkelonboarding is niet actief voor dit huishouden")
    if user_id is not None and not state["pending"]:
        if set(selected) == set(state["selected"]):
            return state
        raise ValueError("De onboarding is afgerond. Gebruik Winkelkoppelingen in Instellingen.")
    if len(selected) != len(set(selected)) or any(code not in STORE_CODES for code in selected):
        raise ValueError("Ongeldige winkelkeuze")
    # A confirmed success cannot be silently removed or retried.
    successes = {code for code, result in state["results"].items() if result in FINISHED}
    if not successes.issubset(selected):
        raise ValueError("Een geslaagde koppeling kan hier niet worden verwijderd")
    state["selected"] = [code for code in STORE_CODES if code in selected]
    state["results"] = {code: result for code, result in state["results"].items() if code in selected}
    if user_id is not None:
        state["pending"] = any(code not in state["results"] or state["results"][code] not in FINISHED for code in state["selected"])
        _require_final_historical_stock(conn, owner, state)
    return _write(conn, owner, state, user_id)


def _personal_ah_sync_key(user_id: str) -> str:
    return _personal_key(user_id) + ":ah_sync_complete"


def _partial_ah_proof(found, failed):
    if (type(found) is not int or type(failed) is not int
            or not 0 < failed < found):
        raise ValueError("Ongeldig gedeeltelijk AH-importbewijs")
    return {"status": "partial", "found": found, "failed": failed}


def personal_ah_sync_proof(conn, household_id, user_id):
    """The existing credential-bound proof distinguishes full and partial scan."""
    raw = conn.execute(text("""
        SELECT s.setting_value FROM personal_retailer_account_credentials c
        JOIN household_settings s ON s.household_id = c.household_id
          AND s.setting_key = :setting_key AND s.updated_at >= c.created_at
        WHERE c.household_id = :household_id AND c.user_id = :user_id
          AND c.provider = 'ah' LIMIT 1
    """), {"household_id": household_id, "user_id": user_id,
           "setting_key": _personal_ah_sync_key(user_id)}).scalar_one_or_none()
    if raw is None:
        return None
    if raw == "true":
        return {"status": "success"}
    try:
        value = json.loads(raw)
        if isinstance(value, dict) and set(value) == {"status", "found", "failed"} and value["status"] == "partial":
            return _partial_ah_proof(value["found"], value["failed"])
    except (TypeError, ValueError):
        pass
    raise RuntimeError("Ongeldig opgeslagen AH-importbewijs; geen automatische reset.")


def personal_ah_sync_confirmed(conn, household_id, user_id):
    return (personal_ah_sync_proof(conn, household_id, user_id) or {}).get("status") == "success"


def confirm_personal_ah_sync(conn, household_id: str, user_id: str, *, partial_counts=None) -> None:
    """Only the fully enumerated server-side scan may write this proof.

    Partial proof never claims all receipts were imported. A later full
    retry may resolve a partial proof without reopening personal onboarding.
    """
    state = read_store_onboarding(conn, household_id, user_id=user_id)
    if not state["available"] or "ah" not in state["selected"]:
        return
    if not state["pending"] and (
            state["results"].get("ah") != "partial" or
            (personal_ah_sync_proof(conn, household_id, user_id) or {}).get("status") != "partial"):
        return
    value = "true" if partial_counts is None else json.dumps(
        _partial_ah_proof(*partial_counts), sort_keys=True, separators=(",", ":"))
    conn.execute(text("""
        INSERT INTO household_settings
          (id, household_id, setting_key, setting_value, updated_at)
        SELECT :id, household_id, :setting_key, :setting_value, CURRENT_TIMESTAMP
        FROM personal_retailer_account_credentials
        WHERE household_id = :household_id AND user_id = :user_id AND provider = 'ah'
        ON CONFLICT (household_id, setting_key) DO UPDATE SET
          setting_value = EXCLUDED.setting_value, updated_at = CURRENT_TIMESTAMP
    """), {"id": uuid4().hex, "household_id": household_id, "user_id": user_id,
           "setting_key": _personal_ah_sync_key(user_id), "setting_value": value})


def record_store_result(
    conn, household_id: str, *, provider: str, result: str,
    queue_id: str | None = None, run_id: str | None = None, user_id: str | None = None,
) -> dict:
    owner = str(household_id or "").strip()
    state = read_store_onboarding(conn, owner, user_id=user_id)
    if not state["available"] or provider not in state["selected"]:
        raise ValueError("Kies deze winkel eerst tijdens de onboarding")
    if result not in RESULTS or provider not in STORE_CODES:
        raise ValueError("Ongeldig winkelresultaat")
    if result == "partial" and (provider != "ah" or user_id is None):
        raise ValueError("Gedeeltelijk resultaat vereist persoonlijke AH-import")
    if state["results"].get(provider) in FINISHED:
        return state
    if result in FINISHED:
        if provider == "ah":
            if result not in {"success", "partial"} or run_id or queue_id:
                raise ValueError("Albert Heijn vereist een bevestigde accountkoppeling")
            if user_id is not None:
                saved = personal_ah_sync_proof(conn, owner, user_id)
                proof = True if saved and saved["status"] == result else None
            else:
                proof = conn.execute(text("""
                    SELECT 1 FROM retailer_account_credentials
                    WHERE household_id = :household_id AND provider = 'ah' LIMIT 1
                """), {"household_id": owner}).scalar_one_or_none()
            if proof is None:
                raise ValueError("De koppeling of bonontvangst is nog niet door Inhuis bevestigd")
        else:
            # Browser-origin messages are never sufficient onboarding proof.
            # Require the *current* household-specific, completed server run;
            # a queue identity from a previous scan or another household is not proof.
            if not run_id:
                raise ValueError("Een actuele, afgeronde winkelimport ontbreekt")
            if user_id is not None:
                row = conn.execute(text("""
                    SELECT run_id,scan_complete,queue_ids FROM personal_retailer_history_runs
                    WHERE household_id=:household_id AND user_id=:user_id AND provider=:provider
                """), {"household_id": owner, "user_id": user_id, "provider": provider}).mappings().first()
                run = dict(row) if row else None
                if run:
                    run["queue_ids"] = json.loads(run["queue_ids"])
            elif provider == "jumbo":
                row = conn.execute(text("""
                    SELECT run_id,scan_complete,queue_ids
                    FROM household_jumbo_import_runs
                    WHERE household_id=:household_id
                """), {"household_id": owner}).mappings().first()
                run = dict(row) if row else None
            else:
                raw = conn.execute(text("""
                    SELECT setting_value FROM household_settings
                    WHERE household_id=:household_id AND setting_key='lidl_browser_import_run_v1'
                """), {"household_id": owner}).scalar_one_or_none()
                try:
                    run = json.loads(raw) if raw else None
                except (TypeError, ValueError):
                    run = None
            if (not isinstance(run, dict) or run.get("run_id") != run_id
                    or run.get("scan_complete") is not True
                    or not isinstance(run.get("queue_ids"), list)):
                raise ValueError("Deze winkelimport is niet door Inhuis afgerond")
            confirmed_ids = run["queue_ids"]
            if user_id is not None:
                progress = read_personal_history_progress(conn, owner, user_id, provider)
                if progress["run_id"] != run_id or not progress["queue_completed"]:
                    raise ValueError("De bonnen worden nog in Kassa verwerkt; voltooiing is niet bevestigd")
            if result == "empty":
                if confirmed_ids or queue_id:
                    raise ValueError("Een lege historie vereist nul bevestigde winkelbonnen")
            elif not queue_id or queue_id not in confirmed_ids:
                raise ValueError("De opgegeven winkelbon hoort niet bij de huidige import")
            if result == "success":
                proof = conn.execute(text("""
                    SELECT 1 FROM retailer_import_queue
                    WHERE household_id = :household_id AND provider = :provider
                      AND id = :queue_id LIMIT 1
                """), {
                    "household_id": owner, "provider": provider, "queue_id": queue_id,
                }).scalar_one_or_none()
                if proof is None:
                    raise ValueError("De koppeling of bonontvangst is nog niet door Inhuis bevestigd")
    state["results"][provider] = result
    if user_id is not None:
        state["pending"] = any(state["results"].get(code) not in FINISHED for code in state["selected"])
        _require_final_historical_stock(conn, owner, state)
    return _write(conn, owner, state, user_id)
