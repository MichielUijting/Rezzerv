"""Deterministic DML contract for first-store onboarding.

No test database is constructed here. A minimal connection double checks every
query's household predicate; real PostgreSQL behavior belongs to the required
full-stack authority and browser onboarding journey.
"""
from __future__ import annotations

import unittest
from unittest.mock import patch as mock_patch

from app.services.store_onboarding_progress_service import (
    confirm_personal_ah_sync, personal_ah_sync_proof, personal_ah_sync_confirmed,
    read_store_onboarding, record_store_result, seed_store_onboarding,
    HistoricalStockProcessing,
    update_store_selection,
)


class _Result:
    def __init__(self, value=None, rowcount=0):
        self.value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self.value

    def mappings(self):
        return self

    def first(self):
        return self.value


class HouseholdBoundConnection:
    """In-process DML contract; fail on unexpected SQL or missing owner."""

    def __init__(self):
        self.settings = {}
        self.credentials = set()
        self.queues = set()
        self.runs = {}
        self.personal_runs = {}
        self.personal_credentials = set()
        self.personal_ah_proofs = {}

    def execute(self, statement, params):
        sql = " ".join(str(statement).split()).upper()
        owner = params.get("household_id")
        assert isinstance(owner, str) and owner, "Missing active owner on write/read"

        if sql.startswith("SELECT SETTING_VALUE FROM HOUSEHOLD_SETTINGS") and "SETTING_KEY='LIDL_BROWSER_IMPORT_RUN_V1'" in sql:
            assert "HOUSEHOLD_ID=:HOUSEHOLD_ID" in sql
            return _Result(self.runs.get((owner, "lidl")))
        if sql.startswith("SELECT SETTING_VALUE FROM HOUSEHOLD_SETTINGS"):
            assert "HOUSEHOLD_ID = :HOUSEHOLD_ID" in sql
            assert "SETTING_KEY = :SETTING_KEY" in sql
            return _Result(self.settings.get((owner, params["setting_key"])))
        if sql.startswith("INSERT INTO HOUSEHOLD_SETTINGS") and "FROM PERSONAL_RETAILER_ACCOUNT_CREDENTIALS" in sql:
            assert "HOUSEHOLD_ID = :HOUSEHOLD_ID" in sql and "USER_ID = :USER_ID" in sql
            if (owner, params["user_id"]) in self.personal_credentials:
                self.personal_ah_proofs[(owner, params["setting_key"])] = params["setting_value"]
            return _Result(rowcount=1)
        if sql.startswith("INSERT INTO HOUSEHOLD_SETTINGS"):
            assert "ON CONFLICT (HOUSEHOLD_ID, SETTING_KEY) DO NOTHING" in sql
            key = (owner, params["setting_key"])
            if key not in self.settings:
                self.settings[key] = params["setting_value"]
                return _Result(rowcount=1)
            return _Result(rowcount=0)
        if sql.startswith("UPDATE HOUSEHOLD_SETTINGS"):
            assert "WHERE HOUSEHOLD_ID = :HOUSEHOLD_ID AND SETTING_KEY = :SETTING_KEY" in sql
            key = (owner, params["setting_key"])
            if key not in self.settings:
                return _Result(rowcount=0)
            self.settings[key] = params["setting_value"]
            return _Result(rowcount=1)
        if "FROM HOUSEHOLD_RECEIPT_HISTORY_CUTOVERS" in sql:
            # Legacy/no-cutover unit fixture. The real PostgreSQL proof below
            # exercises the historical writer on a fresh cutover.
            return _Result(None)
        if "FROM PERSONAL_RETAILER_HISTORY_RUNS" in sql:
            assert "HOUSEHOLD_ID=:HOUSEHOLD_ID" in sql
            assert "USER_ID=:USER_ID" in sql
            assert "PROVIDER=:PROVIDER" in sql
            return _Result(self.personal_runs.get((owner, params["user_id"], params["provider"])))
        if "FROM HOUSEHOLD_JUMBO_IMPORT_RUNS" in sql:
            assert "WHERE HOUSEHOLD_ID=:HOUSEHOLD_ID" in sql
            return _Result(self.runs.get((owner, "jumbo")))
        if "FROM PERSONAL_RETAILER_ACCOUNT_CREDENTIALS C" in sql:
            assert "C.HOUSEHOLD_ID = :HOUSEHOLD_ID" in sql and "C.USER_ID = :USER_ID" in sql
            assert "S.UPDATED_AT >= C.CREATED_AT" in sql
            return _Result(self.personal_ah_proofs.get((owner, params["setting_key"]))
                           if (owner, params["user_id"]) in self.personal_credentials else None)
        if "FROM RETAILER_ACCOUNT_CREDENTIALS" in sql:
            assert "WHERE HOUSEHOLD_ID = :HOUSEHOLD_ID AND PROVIDER = 'AH'" in sql
            return _Result(1 if (owner, "ah") in self.credentials else None)
        if "FROM RETAILER_IMPORT_QUEUE" in sql:
            assert "WHERE HOUSEHOLD_ID = :HOUSEHOLD_ID AND PROVIDER = :PROVIDER" in sql
            assert "AND ID = :QUEUE_ID" in sql
            return _Result(1 if (owner, params["provider"], params["queue_id"]) in self.queues else None)
        raise AssertionError(f"Unexpected DB operation in onboarding: {sql}")


class StoreOnboardingProgressTests(unittest.TestCase):
    def setUp(self):
        self.conn = HouseholdBoundConnection()
        seed_store_onboarding(self.conn, "first")
        seed_store_onboarding(self.conn, "second")

    def test_invited_members_have_independent_selection_and_skip(self):
        seed_store_onboarding(self.conn, "first", user_id="member-a")
        seed_store_onboarding(self.conn, "first", user_id="member-b")
        update_store_selection(self.conn, "first", ["ah"], user_id="member-a")
        self.assertEqual(read_store_onboarding(self.conn, "first", user_id="member-a")["selected"], ["ah"])
        self.assertEqual(read_store_onboarding(self.conn, "first", user_id="member-b")["selected"], [])
        self.assertTrue(read_store_onboarding(self.conn, "first", user_id="member-b")["pending"])
        update_store_selection(self.conn, "first", [], user_id="member-b")
        self.assertFalse(read_store_onboarding(self.conn, "first", user_id="member-b")["pending"])
        self.assertEqual(read_store_onboarding(self.conn, "first")["selected"], [])
        self.assertFalse(read_store_onboarding(self.conn, "second", user_id="member-a")["available"])

    def test_invited_member_resumes_without_restarting_after_completion(self):
        seed_store_onboarding(self.conn, "first", user_id="invitee")
        update_store_selection(self.conn, "first", ["jumbo", "lidl"], user_id="invitee")
        record_store_result(self.conn, "first", provider="jumbo", result="failed", user_id="invitee")
        seed_store_onboarding(self.conn, "first", user_id="invitee")
        interrupted = read_store_onboarding(self.conn, "first", user_id="invitee")
        self.assertTrue(interrupted["pending"])
        self.assertEqual(interrupted["selected"], ["jumbo", "lidl"])
        self.assertEqual(interrupted["results"], {"jumbo": "failed"})
        # The user's explicit skip/finish is durable across subsequent reads
        # and re-seeding, independent of the member's current household role.
        update_store_selection(self.conn, "first", [], user_id="invitee")
        seed_store_onboarding(self.conn, "first", user_id="invitee")
        completed = read_store_onboarding(self.conn, "first", user_id="invitee")
        self.assertTrue(completed["personal"])
        self.assertFalse(completed["pending"])
        self.assertEqual(completed["selected"], [])
        with self.assertRaisesRegex(ValueError, "afgerond"):
            update_store_selection(self.conn, "first", ["ah"], user_id="invitee")
        self.assertFalse(read_store_onboarding(self.conn, "second", user_id="invitee")["available"])

    def test_only_new_households_have_the_state(self):
        self.assertEqual(read_store_onboarding(self.conn, "legacy"), {
            "available": False, "selected": [], "results": {},
        })
        self.assertEqual(read_store_onboarding(self.conn, "first")["selected"], [])

    def test_seed_is_idempotent_and_does_not_reset(self):
        update_store_selection(self.conn, "first", ["ah", "jumbo"])
        seed_store_onboarding(self.conn, "first")
        self.assertEqual(read_store_onboarding(self.conn, "first")["selected"], ["ah", "jumbo"])

    def test_selection_multiple_order_stable_and_isolated(self):
        update_store_selection(self.conn, "first", ["lidl", "ah"])
        self.assertEqual(read_store_onboarding(self.conn, "first")["selected"], ["ah", "lidl"])
        self.assertEqual(read_store_onboarding(self.conn, "second")["selected"], [])

    def test_unseeded_household_cannot_write(self):
        with self.assertRaisesRegex(ValueError, "niet actief"):
            update_store_selection(self.conn, "legacy", ["ah"])

    def test_duplicate_and_unsupported_choice_denied(self):
        for selected in (["ah", "ah"], ["aldi"], ["jumbo", "plus"]):
            with self.assertRaises(ValueError):
                update_store_selection(self.conn, "first", selected)

    def test_failed_result_persists_without_proof(self):
        update_store_selection(self.conn, "first", ["lidl"])
        record_store_result(self.conn, "first", provider="lidl", result="failed")
        self.assertEqual(read_store_onboarding(self.conn, "first")["results"], {"lidl": "failed"})

    def test_ah_requires_own_credential_and_cannot_be_demoted(self):
        update_store_selection(self.conn, "first", ["ah"])
        self.conn.credentials.add(("second", "ah"))
        with self.assertRaisesRegex(ValueError, "niet door Inhuis bevestigd"):
            record_store_result(self.conn, "first", provider="ah", result="success")
        self.conn.credentials.add(("first", "ah"))
        state = record_store_result(self.conn, "first", provider="ah", result="success")
        self.assertEqual(state["results"]["ah"], "success")
        with self.assertRaises(ValueError):
            update_store_selection(self.conn, "first", [])
        self.assertEqual(
            record_store_result(self.conn, "first", provider="ah", result="failed")["results"]["ah"],
            "success",
        )

    def test_personal_ah_requires_completed_own_server_sync(self):
        for user in ("invitee", "other"):
            seed_store_onboarding(self.conn, "first", user_id=user)
            update_store_selection(self.conn, "first", ["ah"], user_id=user)
            self.conn.personal_credentials.add(("first", user))
        confirm_personal_ah_sync(self.conn, "first", "other")
        with self.assertRaisesRegex(ValueError, "niet door Inhuis bevestigd"):
            record_store_result(self.conn, "first", provider="ah", result="success", user_id="invitee")
        self.assertTrue(read_store_onboarding(self.conn, "first", user_id="invitee")["pending"])
        confirm_personal_ah_sync(self.conn, "first", "invitee")
        state = record_store_result(self.conn, "first", provider="ah", result="success", user_id="invitee")
        self.assertFalse(state["pending"])
        self.assertTrue(read_store_onboarding(self.conn, "first", user_id="other")["pending"])

    def test_partial_ah_requires_own_proof_and_completed_received_stock(self):
        for user in ("invitee", "other"):
            seed_store_onboarding(self.conn, "first", user_id=user)
            update_store_selection(self.conn, "first", ["ah"], user_id=user)
            self.conn.personal_credentials.add(("first", user))
        confirm_personal_ah_sync(self.conn, "first", "other", partial_counts=(431, 8))
        with self.assertRaisesRegex(ValueError, "niet door Inhuis bevestigd"):
            record_store_result(self.conn, "first", provider="ah", result="partial", user_id="invitee")
        confirm_personal_ah_sync(self.conn, "first", "invitee", partial_counts=(431, 8))
        self.assertFalse(personal_ah_sync_confirmed(self.conn, "first", "invitee"))
        self.assertEqual(personal_ah_sync_proof(self.conn, "first", "invitee"),
                         {"status": "partial", "found": 431, "failed": 8})
        with self.assertRaisesRegex(ValueError, "niet door Inhuis bevestigd"):
            record_store_result(self.conn, "first", provider="ah", result="success", user_id="invitee")
        with mock_patch("app.services.historical_household_stock_writer.read_historical_stock_completion",
                        return_value={"complete": False, "physical_lines": 4093,
                                      "linked_lines": 974, "incomplete_baselines": 1}), \
             mock_patch("app.services.historical_household_stock_writer.read_historical_stock_processing",
                        return_value="processing"):
            with self.assertRaises(HistoricalStockProcessing) as pending:
                record_store_result(self.conn, "first", provider="ah", result="partial", user_id="invitee")
            self.assertEqual(pending.exception.progress,
                             {"physical_lines": 4093, "linked_lines": 974, "incomplete_baselines": 1})
        self.assertTrue(read_store_onboarding(self.conn, "first", user_id="invitee")["pending"])
        with mock_patch("app.services.historical_household_stock_writer.read_historical_stock_completion",
                        return_value={"complete": True}):
            state = record_store_result(self.conn, "first", provider="ah", result="partial", user_id="invitee")
        self.assertEqual(state["results"], {"ah": "partial"})
        self.assertFalse(state["pending"])
        confirm_personal_ah_sync(self.conn, "first", "invitee")
        self.assertTrue(personal_ah_sync_confirmed(self.conn, "first", "invitee"))
        self.assertTrue(read_store_onboarding(self.conn, "first", user_id="other")["pending"])
        self.assertEqual(read_store_onboarding(self.conn, "first", user_id="invitee")["results"], {"ah": "partial"})

    def test_browser_success_requires_completed_current_run_and_own_queued_receipt(self):
        update_store_selection(self.conn, "first", ["jumbo", "lidl"])
        self.conn.queues.update({
            ("second", "jumbo", "other-house"),
            ("first", "lidl", "wrong-provider"),
            ("first", "jumbo", "valid-jumbo"),
        })
        for queue_id in (None, "other-house", "wrong-provider", "valid-jumbo"):
            with self.assertRaisesRegex(ValueError, "actuele"):
                record_store_result(self.conn, "first", provider="jumbo",
                                    result="success", queue_id=queue_id)
        self.conn.runs[("first", "jumbo")] = {
            "run_id": "current-jumbo", "scan_complete": True,
            "queue_ids": ["valid-jumbo"],
        }
        for queue_id, run_id in ((None, "current-jumbo"), ("other-house", "current-jumbo"),
                                 ("wrong-provider", "current-jumbo"), ("valid-jumbo", "stale")):
            with self.assertRaises(ValueError):
                record_store_result(self.conn, "first", provider="jumbo",
                                    result="success", queue_id=queue_id, run_id=run_id)
        result = record_store_result(self.conn, "first", provider="jumbo",
                                     result="success", queue_id="valid-jumbo", run_id="current-jumbo")
        self.assertEqual(result["results"], {"jumbo": "success"})
        self.assertEqual(read_store_onboarding(self.conn, "second")["results"], {})

    def test_empty_jumbo_and_lidl_are_finished_only_after_server_confirmation(self):
        update_store_selection(self.conn, "first", ["jumbo", "lidl"])
        for store in ("jumbo", "lidl"):
            with self.assertRaises(ValueError):
                record_store_result(self.conn, "first", provider=store, result="empty")
        self.conn.runs[("first", "jumbo")] = {
            "run_id": "jumbo-empty", "scan_complete": False, "queue_ids": [],
        }
        with self.assertRaises(ValueError):
            record_store_result(self.conn, "first", provider="jumbo",
                                result="empty", run_id="jumbo-empty")
        self.conn.runs[("first", "jumbo")]["scan_complete"] = True
        self.conn.runs[("first", "lidl")] = (
            '{"run_id":"lidl-empty","scan_complete":true,"queue_ids":[]}'
        )
        for provider, run_id in (("jumbo", "jumbo-empty"), ("lidl", "lidl-empty")):
            self.assertEqual(
                record_store_result(self.conn, "first", provider=provider,
                                    result="empty", run_id=run_id)["results"][provider], "empty")
        with self.assertRaises(ValueError):
            update_store_selection(self.conn, "first", [])
        self.assertEqual(
            record_store_result(self.conn, "first", provider="jumbo", result="failed")["results"]["jumbo"],
            "empty",
        )

    def test_an_existing_queue_cannot_turn_into_an_empty_import(self):
        update_store_selection(self.conn, "first", ["jumbo"])
        self.conn.runs[("first", "jumbo")] = {
            "run_id": "complete-with-receipt", "scan_complete": True,
            "queue_ids": ["stored-item"],
        }
        with self.assertRaisesRegex(ValueError, "lege historie"):
            record_store_result(self.conn, "first", provider="jumbo",
                                result="empty", run_id="complete-with-receipt")

    def test_lidl_old_run_or_other_household_denied(self):
        update_store_selection(self.conn, "first", ["lidl"])
        self.conn.runs[("second", "lidl")] = (
            '{"run_id":"shared","scan_complete":true,"queue_ids":[]}'
        )
        with self.assertRaises(ValueError):
            record_store_result(self.conn, "first", provider="lidl",
                                result="empty", run_id="shared")
        self.conn.runs[("first", "lidl")] = (
            '{"run_id":"fresh","scan_complete":true,"queue_ids":[]}'
        )
        with self.assertRaises(ValueError):
            record_store_result(self.conn, "first", provider="lidl",
                                result="empty", run_id="shared")


    def test_personal_receipts_must_be_processed_before_result_success(self):
        seed_store_onboarding(self.conn, "first", user_id="invitee")
        update_store_selection(self.conn, "first", ["jumbo"], user_id="invitee")
        self.conn.personal_runs[("first", "invitee", "jumbo")] = {
            "run_id": "current-personal-run", "scan_complete": True,
            "queue_ids": '["personal-receipt"]',
        }
        self.conn.queues.add(("first", "jumbo", "personal-receipt"))
        progress = {"run_id": "current-personal-run", "queue_completed": False}
        with mock_patch("app.services.store_onboarding_progress_service.read_personal_history_progress",
                        return_value=progress) as checked:
            with self.assertRaisesRegex(ValueError, "nog in Kassa verwerkt"):
                record_store_result(
                    self.conn, "first", provider="jumbo", result="success",
                    queue_id="personal-receipt", run_id="current-personal-run",
                    user_id="invitee",
                )
            checked.assert_called_once_with(self.conn, "first", "invitee", "jumbo")
        self.assertNotIn("jumbo", read_store_onboarding(self.conn, "first", user_id="invitee")["results"])
        with mock_patch("app.services.store_onboarding_progress_service.read_personal_history_progress",
                        return_value={"run_id": "other-user-run", "queue_completed": True}):
            with self.assertRaises(ValueError):
                record_store_result(
                    self.conn, "first", provider="jumbo", result="success",
                    queue_id="personal-receipt", run_id="current-personal-run",
                    user_id="invitee",
                )
        with mock_patch("app.services.store_onboarding_progress_service.read_personal_history_progress",
                        return_value={"run_id": "current-personal-run", "queue_completed": True}):
            saved = record_store_result(
                self.conn, "first", provider="jumbo", result="success",
                queue_id="personal-receipt", run_id="current-personal-run",
                user_id="invitee",
            )
        self.assertEqual(saved["results"], {"jumbo": "success"})
        self.assertFalse(saved["pending"])
        self.assertEqual(read_store_onboarding(self.conn, "first")["results"], {})

    def test_final_personal_success_waits_for_historical_article_and_stock_proof(self):
        seed_store_onboarding(self.conn, "first", user_id="invitee")
        update_store_selection(self.conn, "first", ["ah"], user_id="invitee")
        self.conn.personal_credentials.add(("first", "invitee"))
        confirm_personal_ah_sync(self.conn, "first", "invitee")
        with mock_patch("app.services.historical_household_stock_writer.read_historical_stock_completion",
                        return_value={"complete": False, "unresolved_identity_lines": 2,
                                      "incomplete_baselines": 1}) as checked:
            with mock_patch("app.services.historical_household_stock_writer.read_historical_stock_processing",
                            return_value="processing"):
                with self.assertRaises(HistoricalStockProcessing) as pending:
                    record_store_result(self.conn, "first", provider="ah", result="success",
                                        user_id="invitee")
                self.assertEqual(pending.exception.status, "processing")
            with mock_patch("app.services.historical_household_stock_writer.read_historical_stock_processing",
                            return_value="maintenance_paused"):
                with self.assertRaises(HistoricalStockProcessing) as paused:
                    record_store_result(self.conn, "first", provider="ah", result="success",
                                        user_id="invitee")
                self.assertEqual(paused.exception.status, "maintenance_paused")
            with mock_patch("app.services.historical_household_stock_writer.read_historical_stock_processing",
                            return_value="review_required"):
                with self.assertRaisesRegex(ValueError, "2 artikelregels zonder geldige huishoudartikelkoppeling"):
                    record_store_result(self.conn, "first", provider="ah", result="success",
                                        user_id="invitee")
            self.assertEqual(checked.call_count, 3)
        state = read_store_onboarding(self.conn, "first", user_id="invitee")
        self.assertTrue(state["pending"])
        self.assertEqual(state["results"], {})
        with mock_patch("app.services.historical_household_stock_writer.read_historical_stock_completion",
                        return_value={"complete": True}):
            state = record_store_result(self.conn, "first", provider="ah", result="success",
                                        user_id="invitee")
        self.assertFalse(state["pending"])
        self.assertEqual(state["results"], {"ah": "success"})

    def test_no_result_for_unselected_store(self):
        with self.assertRaisesRegex(ValueError, "Kies deze winkel"):
            record_store_result(self.conn, "first", provider="ah", result="failed")

    def test_corrupt_state_never_silently_cleared(self):
        self.conn.settings[("first", "first_store_onboarding_v1")] = (
            '{"selected":["ah"],"results":{"jumbo":"success"}}'
        )
        with self.assertRaisesRegex(RuntimeError, "geen automatische reset"):
            read_store_onboarding(self.conn, "first")


if __name__ == "__main__":
    unittest.main()


def test_live_stock_activity_defers_but_never_confirms_canonical_stock(monkeypatch):
    from app.services import store_onboarding_progress_service as onboarding
    from app.services import historical_household_stock_writer as stock
    from app.services.import_activity_service import observe_import_activity
    from unittest.mock import patch
    state = {"pending": False, "results": {"ah": "partial"}}
    with observe_import_activity(("stock", "home")) as report:
        report("receipt_lines", 50, 100)
        with patch.object(stock, "read_historical_stock_completion") as proof:
            try:
                onboarding._require_final_historical_stock(object(), "home", state)
            except onboarding.HistoricalStockProcessing as pending:
                assert pending.progress["activity"]["checked"] == 50
            else:
                raise AssertionError("Live activity is not a stock completion proof")
            proof.assert_not_called()
    with patch.object(stock, "read_historical_stock_completion", return_value={"complete": True}) as proof:
        onboarding._require_final_historical_stock(object(), "home", state)
        proof.assert_called_once()
