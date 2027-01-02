"""Fail-closed PO-contracttests voor handmatig OFF zoeken en bevestigen."""
from unittest.mock import MagicMock, patch

import pytest

from app.services import off_manual_catalog_link_service as linker
from app.services import off_search_service as search
from app.services.external_database_route_authorization import required_external_database_permission

GTIN = "8718452504435"
RECEIPT = "purchase-import-line:test-line"


def product(brick=""):
    return {
        "gtin": GTIN,
        "product_name": "Halfvolle melk",
        "brand": "Jumbo",
        "quantity": "1 l",
        "explicit_gpc_brick_code": brick,
    }


def _mock_db():
    db = MagicMock()
    db.execute.return_value.mappings.return_value.first.return_value = None
    return db


def test_link_route_is_a_write_permission_not_an_off_search_permission():
    assert required_external_database_permission(
        "POST", "/api/external-databases/off/link-selected"
    ) == "platform.external_products.link_existing"


def test_manual_search_scores_article_terms_not_just_retailer_brand():
    item = {
        "receipt_item_id": RECEIPT,
        "retailer_code": "ah",
        "receipt_line_text": "Aardbeien Albert Heijn",
        "quantity_label": "",
    }
    assert search._manual_relevance_query("Aardbeien Albert Heijn", "ah") == "aardbeien"
    with patch.object(search, "_query_off_manual_text", return_value=([
        {"code": "8718452504435", "product_name": "Nederlandse aardbeien", "brands": "Albert Heijn"},
        {"code": "8718452474356", "product_name": "Viande hachée Albert Heijn", "brands": "Albert Heijn"},
    ], "test-provider")):
        result = search.search_off_candidates_for_item(
            {"mode": "manual", "query": "Aardbeien Albert Heijn", "limit": 20}, item
        )
    assert len(result["results"]) == 1
    assert result["results"][0]["product_name"] == "Nederlandse aardbeien"
    assert result["results"][0]["score"] > 0
    from app.services.off_manual_search_proof import verify_manual_off_proof
    candidate = result["results"][0]
    signed = candidate["selection_proof"]
    assert signed and signed != candidate["gtin"]
    assert verify_manual_off_proof(
        signed, receipt_item_id=RECEIPT, gtin=candidate["gtin"]
    )["product_name"] == "Nederlandse aardbeien"
    assert result["mutated"] is False


def test_manual_exact_barcode_lookup_is_read_only_and_provides_signed_selection():
    item = {'receipt_item_id': RECEIPT, 'retailer_code': 'jumbo',
            'receipt_line_text': 'Halfvolle melk', 'quantity_label': '1 l'}
    lookup = {'status': 'found', 'product': product()}
    with patch.object(search, 'lookup_off_product_by_gtin', return_value=lookup) as exact, \
            patch.object(search, '_query_off_manual_text') as fuzzy:
        result = search.search_off_candidates_for_item(
            {'mode': 'manual', 'gtin': GTIN, 'limit': 20}, item)
    exact.assert_called_once_with(GTIN)
    fuzzy.assert_not_called()
    assert result['provider'] == 'off_exact_gtin'
    assert result['mutated'] is False
    assert len(result['results']) == 1
    assert result['results'][0]['gtin'] == GTIN
    assert result['results'][0]['identity_compatible'] is True
    from app.services.off_manual_search_proof import verify_manual_off_proof
    assert verify_manual_off_proof(result['results'][0]['selection_proof'],
                                   receipt_item_id=RECEIPT, gtin=GTIN)['gtin'] == GTIN


def test_manual_exact_barcode_rejects_bad_gtin_without_external_request():
    item = {'receipt_item_id': RECEIPT, 'retailer_code': 'jumbo',
            'receipt_line_text': 'Halfvolle melk'}
    with patch.object(search, 'lookup_off_product_by_gtin') as exact:
        with pytest.raises(search.OffSearchError, match='geldige barcode'):
            search.search_off_candidates_for_item({'mode': 'manual', 'gtin': '12345'}, item)
    exact.assert_not_called()


def test_manual_exact_barcode_flags_wrong_brand_and_blocks_ui_selection():
    item = {'receipt_item_id': RECEIPT, 'retailer_code': 'ah',
            'receipt_line_text': 'AH Halfvolle melk'}
    with patch.object(search, 'lookup_off_product_by_gtin', return_value={
        'status': 'found', 'product': product()
    }):
        result = search.search_off_candidates_for_item({'mode': 'manual', 'gtin': GTIN}, item)
    assert result['results'][0]['identity_compatible'] is False


def test_invalid_barcode_fails_before_off_or_database_access():
    with patch.object(linker, "verify_manual_off_proof") as verify, patch.object(linker.engine, "begin") as begin:
        with pytest.raises(ValueError, match="geldige"):
            linker.confirm_selected_off_catalog_product({"receipt_item_id": RECEIPT, "gtin": "123"})
        verify.assert_not_called()
        begin.assert_not_called()


def test_off_identity_mismatch_fails_before_mutation():
    with patch.object(linker, "verify_manual_off_proof", side_effect=ValueError("OFF-productidentiteit klopt niet")) as verify, patch.object(linker.engine, "begin") as begin:
        with pytest.raises(ValueError, match="identiteit"):
            linker.confirm_selected_off_catalog_product({"receipt_item_id": RECEIPT, "gtin": GTIN})
        begin.assert_not_called()


def test_existing_classified_catalog_article_uses_canonical_link():
    db = _mock_db()
    db.execute.return_value.mappings.return_value.first.return_value = {"id": "existing-product"}
    with (
        patch.object(linker, "verify_manual_off_proof", return_value=product()),
        patch.object(linker.engine, "begin") as begin,
        patch.object(linker, "resolve_external_article_identity", return_value={
            "retailer_code": "jumbo", "receipt_text": "Halfvolle melk"
        }),
        patch.object(linker, "assert_external_product_identity_compatible") as identity,
        patch.object(linker, "_complete_global_product_link_data", return_value={
            "complete": True, "primary_gtin": GTIN,
        }),
        patch.object(linker, "confirm_external_article_for_receipt_item", return_value={"status": "confirmed", "global_product_id": "existing-product"}) as confirm,
        patch.object(linker, "link_off_product_with_product_type") as create,
    ):
        begin.return_value.__enter__.return_value = db
        result = linker.confirm_selected_off_catalog_product({"receipt_item_id": RECEIPT, "gtin": GTIN})
    assert result["linked"] is True and result["global_product_id"] == "existing-product"
    assert result["creates_inventory_event"] is False
    confirm.assert_called_once()
    identity.assert_called_once()
    create.assert_not_called()


def test_missing_gpc_is_staged_in_catalog_without_pretending_to_confirm():
    db = _mock_db()
    with (
        patch.object(linker, "verify_manual_off_proof", return_value=product()),
        patch.object(linker.engine, "begin") as begin,
        patch.object(linker, "resolve_external_article_identity", return_value={
            "retailer_code": "jumbo", "receipt_text": "Halfvolle melk"
        }),
        patch.object(linker, "assert_external_product_identity_compatible"),
        patch.object(linker, "link_off_product_with_product_type") as write,
        patch.object(linker, "stage_off_product_until_official_gpc", return_value={
            "ok": True, "cataloged": True, "linked": False,
            "classification_pending": True, "global_product_id": "new-pending",
        }) as stage,
    ):
        begin.return_value.__enter__.return_value = db
        result = linker.confirm_selected_off_catalog_product({"receipt_item_id": RECEIPT, "gtin": GTIN})
        write.assert_not_called()
        stage.assert_called_once()
    assert result['cataloged'] is True and result['classification_pending'] is True
    assert result['linked'] is False


def test_unclassified_off_article_is_upserted_and_staged_atomically_without_stock_mutation():
    from app.services import off_product_link_service as off_link
    db = _mock_db()
    with (
        patch.object(off_link.engine, "begin") as begin,
        patch.object(off_link, "resolve_external_article_identity", return_value={
            "retailer_code": "lidl", "receipt_text": "Achterham BL", "external_article_code": "6604471",
        }),
        patch.object(off_link, "assert_external_product_identity_compatible") as identity,
        patch.object(off_link, "_upsert_global_product", return_value=("catalog-pending", GTIN, None, None)) as upsert,
        patch.object(off_link, "_complete_global_product_link_data", return_value={"complete": False}),
        patch.object(off_link, "stage_external_article_product_link_without_gpc", return_value={
            "status": "classification_pending", "global_product_id": "catalog-pending",
        }) as stage,
        patch.object(off_link, "confirm_external_article_for_receipt_item") as confirmed,
    ):
        begin.return_value.__enter__.return_value = db
        result = off_link.stage_off_product_until_official_gpc(
            receipt_item_id=RECEIPT,
            off_product={"gtin": GTIN, "product_name": "Achterham", "brand": "Zwagerman"},
        )
    identity.assert_called_once()
    upsert.assert_called_once()
    stage.assert_called_once_with(db, retailer_code="lidl", receipt_text="Achterham BL",
                                  external_article_code="6604471", global_product_id="catalog-pending")
    confirmed.assert_not_called()
    assert result == {
        "ok": True, "linked": False, "cataloged": True, "classification_pending": True,
        "global_product_id": "catalog-pending", "gtin": GTIN,
        "creates_inventory_event": False, "mutates_inventory": False,
    }


def test_verified_off_product_and_gpc_are_sent_to_existing_atomic_domain_service():
    db = _mock_db()
    ham = {**product("10005781"), "product_name": "Achterham", "brand": "Zwagerman (Lidl)"}
    with (
        patch.object(linker, "verify_manual_off_proof", return_value=ham),
        patch.object(linker.engine, "begin") as begin,
        patch.object(linker, "resolve_external_article_identity", return_value={
            "retailer_code": "lidl", "receipt_text": "Achterham"
        }),
        patch.object(linker, "assert_external_product_identity_compatible"),
        patch.object(linker, "link_off_product_with_product_type", return_value={
            "ok": True, "linked": True, "global_product": {"id": "new-catalog"},
        }) as write,
    ):
        begin.return_value.__enter__.return_value = db
        result = linker.confirm_selected_off_catalog_product({
            "receipt_item_id": RECEIPT, "gtin": GTIN,
            "product_name": "VERVALSTE NAAM", "product_type_assignment": {"product_type_id": "fake"},
        })
    assert result["linked"] and result["global_product_id"] == "new-catalog"
    assert write.call_args.kwargs["off_product"]["product_name"] == "Achterham"
    assert write.call_args.kwargs["product_type_assignment"]["product_type_id"] == "gpc:10005781"


def test_manual_proof_is_signed_bounded_and_has_no_second_OFF_call():
    from app.services.off_manual_search_proof import (
        issue_manual_off_proof, verify_manual_off_proof,
    )
    ticket = issue_manual_off_proof(RECEIPT, product("10000001"))
    assert ticket and "." in ticket
    assert verify_manual_off_proof(ticket, receipt_item_id=RECEIPT, gtin=GTIN)["product_name"] == "Halfvolle melk"
    with pytest.raises(ValueError):
        verify_manual_off_proof(ticket, receipt_item_id="purchase-import-line:another-line", gtin=GTIN)
    with pytest.raises(ValueError):
        verify_manual_off_proof(ticket, receipt_item_id=RECEIPT, gtin="7613037010367")
    with pytest.raises(ValueError):
        verify_manual_off_proof(ticket[:-3] + "abc", receipt_item_id=RECEIPT, gtin=GTIN)
    with pytest.raises(ValueError):
        verify_manual_off_proof("", receipt_item_id=RECEIPT, gtin=GTIN)


def test_proof_expiry_and_untrusted_fields_are_rejected():
    from app.services import off_manual_search_proof as proof
    with patch.object(proof.time, "time", return_value=1000):
        ticket = proof.issue_manual_off_proof(RECEIPT, product())
    with patch.object(proof.time, "time", return_value=1602):
        with pytest.raises(ValueError, match="verlopen"):
            proof.verify_manual_off_proof(ticket, receipt_item_id=RECEIPT, gtin=GTIN)
    assert proof.issue_manual_off_proof(RECEIPT, {"gtin": "invalid", "product_name": "X"}) == ""


def test_official_ham_gpc_bridge_is_exact_and_verified_against_bundled_gs1():
    from app.services.automatic_product_type_service import official_bricks
    # GS1 cured pork ham: official Brick 10005781; both known Dutch name
    # and current official reference are required.
    assert "10005781" in official_bricks()
    assert linker._verified_official_gpc_for_exact_name({
        "product_name": "Achterham", "brand": "Zwagerman (Lidl)"
    }) == "10005781"
    assert linker._verified_official_gpc_for_exact_name({"product_name": "Kalkoenham"}) == ""
    assert linker._verified_official_gpc_for_exact_name({"product_name": "Onbekend product"}) == ""
    with patch.object(linker, "official_bricks", return_value={}):
        assert linker._verified_official_gpc_for_exact_name({"product_name": "Achterham"}) == ""


def test_achterham_lidl_off_product_becomes_complete_catalog_link_with_official_gpc():
    db = _mock_db()
    ham = {
        "gtin": GTIN, "product_name": "Achterham",
        "brand": "Zwagerman (Lidl)", "explicit_gpc_brick_code": "",
    }
    with (
        patch.object(linker, "verify_manual_off_proof", return_value=ham),
        patch.object(linker.engine, "begin") as begin,
        patch.object(linker, "resolve_external_article_identity", return_value={
            "retailer_code": "lidl", "receipt_text": "Achterham",
        }),
        patch.object(linker, "assert_external_product_identity_compatible"),
        patch.object(linker, "link_off_product_with_product_type", return_value={
            "ok": True, "linked": True, "global_product": {"id": "zwagerman-achterham"},
        }) as write,
    ):
        begin.return_value.__enter__.return_value = db
        result = linker.confirm_selected_off_catalog_product({
            "receipt_item_id": RECEIPT, "gtin": GTIN, "selection_proof": "signed",
        })
    assert result["linked"] and result["global_product_id"] == "zwagerman-achterham"
    assert write.call_args.kwargs["product_type_assignment"]["product_type_id"] == "gpc:10005781"


def test_automatic_lidl_search_uses_retailer_context_without_fake_product_score():
    item = {
        "receipt_item_id": RECEIPT,
        "retailer_code": "lidl",
        "receipt_line_text": "Achterham",
        "quantity_label": "",
    }
    variants = search._automatic_query_variants(item)
    assert variants[0]["kind"] == "retailer_phrase"
    assert variants[0]["query"] == "achterham lidl"
    assert variants[0]["score_query"] == "achterham"

    queries = []
    def fake_off(query, limit):
        queries.append(query)
        if query == "achterham lidl":
            return ([{
                "code": GTIN, "product_name": "Achterham",
                "brands": "Zwagerman (Lidl)", "quantity": "100 g",
            }], "test-provider")
        return ([], "test-provider")

    # Mock only the HTTP provider boundaries; exercise the real relevance
    # callback and bounded traversal instead of the former _query_off signature.
    with (
        patch.object(search, "_query_search_a_licious", side_effect=fake_off),
        patch.object(search, "_query_legacy_cgi", return_value=([], "fallback")) as fallback,
    ):
        result = search.search_off_candidates_for_item({
            "mode": "automatic", "limit": 20,
        }, item)
    assert "achterham lidl" in queries
    assert any(row["product_name"] == "Achterham" for row in result["results"])
    assert result["results"][0]["score_breakdown"]["required_product_match"] == 1.0
    assert all(call.args[0] != "achterham lidl" for call in fallback.call_args_list)


def test_saved_catalog_link_must_match_target_product_before_claiming_success():
    db = _mock_db()
    db.execute.return_value.mappings.return_value.first.return_value = {"id": "existing-product"}
    with (
        patch.object(linker, "verify_manual_off_proof", return_value=product()),
        patch.object(linker.engine, "begin") as begin,
        patch.object(linker, "resolve_external_article_identity", return_value={
            "retailer_code": "lidl", "receipt_text": "Halfvolle melk"
        }),
        patch.object(linker, "assert_external_product_identity_compatible"),
        patch.object(linker, "_complete_global_product_link_data", return_value={
            "complete": True, "primary_gtin": GTIN,
        }),
        patch.object(linker, "confirm_external_article_for_receipt_item", return_value={
            "status": "confirmed", "global_product_id": "wrong-product",
        }),
    ):
        begin.return_value.__enter__.return_value = db
        with pytest.raises(RuntimeError, match="niet worden bevestigd"):
            linker.confirm_selected_off_catalog_product({
                "receipt_item_id": RECEIPT, "gtin": GTIN, "selection_proof": "valid",
            })



def _sql_row(row):
    result = MagicMock()
    result.mappings.return_value.first.return_value = row
    return result


def test_receipt_confirmation_uses_same_empty_chain_fallback_as_ed2_overview():
    """A blank store_chain must not hide the real Jumbo store_name at OK."""
    from app.services import external_article_confirmation_service as writer

    conn = MagicMock()
    conn.execute.return_value = _sql_row({
        "retailer_code": "Jumbo",
        "receipt_text": "Pindakaas",
        "external_article_code": "JUMBO-SEED-3",
    })
    with patch.object(writer, "_candidate_identity", return_value=None):
        resolved = writer.resolve_external_article_identity(
            conn, "receipt-table-line:line-pindakaas"
        )
    sql = str(conn.execute.call_args.args[0])
    assert "COALESCE(NULLIF(rt.store_chain, ''), rt.store_name, '')" in sql
    assert resolved == {
        "retailer_code": "Jumbo",
        "receipt_text": "Pindakaas",
        "external_article_code": "JUMBO-SEED-3",
    }


def test_purchase_import_confirmation_falls_back_to_receipt_store_name():
    from app.services import external_article_confirmation_service as writer

    conn = MagicMock()
    conn.execute.side_effect = [
        _sql_row({
            "receipt_text": "Pindakaas",
            "external_article_code": "JUMBO-SEED-3",
            "source_reference": "receipt:receipt-jumbo",
        }),
        _sql_row({"retailer_code": "Jumbo"}),
    ]
    with patch.object(writer, "_candidate_identity", return_value=None):
        resolved = writer.resolve_external_article_identity(
            conn, "purchase-import-line:line-pindakaas"
        )
    assert "COALESCE(NULLIF(store_chain, ''), store_name, '')" in str(
        conn.execute.call_args_list[1].args[0]
    )
    assert resolved["retailer_code"] == "Jumbo"
    assert resolved["receipt_text"] == "Pindakaas"


def test_confirmation_rejects_missing_retailer_even_with_receipt_text():
    from app.services import external_article_confirmation_service as writer

    conn = MagicMock()
    conn.execute.return_value = _sql_row({
        "retailer_code": "",
        "receipt_text": "Pindakaas",
        "external_article_code": "JUMBO-SEED-3",
    })
    with patch.object(writer, "_candidate_identity", return_value=None):
        with pytest.raises(ValueError, match="Winkelketen voor algemene koppeling ontbreekt"):
            writer.resolve_external_article_identity(
                conn, "receipt-table-line:line-pindakaas"
            )


@pytest.mark.parametrize("payload", [
    '{"store_name":"Jumbo"}',
    '{"batch_metadata":{"store_name":"Jumbo"}}',
    '{"retailer_code":"Jumbo"}',
])
def test_jumbo_seed_pindakaas_confirmation_uses_batch_store_without_receipt_reference(payload):
    """The row visible as Jumbo JUMBO-SEED-3 must also confirm as Jumbo."""
    from app.services import external_article_confirmation_service as writer
    from app.services import off_search_service as off
    from app.services import external_product_candidate_store as catalog

    purchase_row = {
        "receipt_text": "Pindakaas",
        "external_article_code": "JUMBO-SEED-3",
        "source_reference": "",
        "batch_raw_payload": payload,
    }
    conn = MagicMock()
    conn.execute.return_value = _sql_row(purchase_row)
    with patch.object(writer, "_candidate_identity", return_value=None):
        identity = writer.resolve_external_article_identity(
            conn, "purchase-import-line:line-jumbo-seed-3"
        )

    assert "pib.raw_payload AS batch_raw_payload" in str(conn.execute.call_args.args[0])
    assert identity == {
        "retailer_code": "Jumbo",
        "receipt_text": "Pindakaas",
        "external_article_code": "JUMBO-SEED-3",
    }
    source = {
        "purchase_import_line_id": "line-jumbo-seed-3",
        "article_name_raw": "Pindakaas",
        "external_article_code": "JUMBO-SEED-3",
        "batch_raw_payload": payload,
    }
    assert catalog._m2c2h5_purchase_import_placeholder(source)["retailer_code"] == "Jumbo"
    off_row = dict(
        source_id="line-jumbo-seed-3", receipt_line_text="Pindakaas",
        external_article_code="JUMBO-SEED-3", batch_raw_payload=payload,
    )
    off_db = MagicMock()
    off_db.execute.return_value = _sql_row(off_row)
    with patch.object(off, "_table_exists", return_value=True):
        resolved = off._resolve_purchase_import_line(off_db, "line-jumbo-seed-3")
    assert resolved["retailer_code"] == identity["retailer_code"]


def test_purchase_import_confirmation_rejects_missing_or_malformed_store_metadata():
    """Never infer Jumbo from JUMBO-SEED-3, candidate brand or browser fields."""
    from app.services import external_article_confirmation_service as writer

    for payload in ("{}", "{invalid", '{"brand_raw":"Jumbo"}'):
        conn = MagicMock()
        conn.execute.return_value = _sql_row({
            "receipt_text": "Pindakaas",
            "external_article_code": "JUMBO-SEED-3",
            "source_reference": "",
            "batch_raw_payload": payload,
        })
        with patch.object(writer, "_candidate_identity", return_value=None):
            with pytest.raises(ValueError, match="Winkelketen voor algemene koppeling ontbreekt"):
                writer.resolve_external_article_identity(
                    conn, "purchase-import-line:line-jumbo-seed-3"
                )


def test_unlinked_overview_uses_the_same_stable_retailer_and_receipt_identity():
    # Same stable store-chain and receipt-label identity must be used by
    # overview, confirmation writer and OFF lookup. Corrected labels win;
    # otherwise prefer normalized labels, then unprocessed OCR raw text.
    import inspect
    from app.services import external_unlinked_articles_service as overview
    from app.services import external_article_confirmation_service as writer
    from app.services import off_search_service as off
    overview_code = inspect.getsource(overview._source_articles)
    writer_code = inspect.getsource(writer._receipt_table_identity)
    off_code = inspect.getsource(off._resolve_receipt_table_line)
    # Verify both the shared SQL expression and its actual projection.
    assert "COALESCE(NULLIF(rt.store_chain, ''), rt.store_name, '')" == overview._RECEIPT_RETAILER
    assert "{_RECEIPT_RETAILER} AS retailer_code" in overview_code
    assert "{_RECEIPT_LABEL} AS receipt_line_text" in overview_code
    import re
    expected = "NULLIF(rtl.corrected_raw_label, ''), NULLIF(rtl.normalized_label, ''), NULLIF(rtl.raw_label, '')"
    normalized_expected = re.sub(r"\s+", "", expected)
    for route_code in (overview._RECEIPT_LABEL, writer_code, off_code):
        assert normalized_expected in re.sub(r"\s+", "", route_code)
    assert "store_chain" in writer_code



@pytest.mark.parametrize("retailer", ["Albert Heijn", "albert-heijn", "ah"])
@pytest.mark.parametrize("brand", ["AlbertHeijn", "Albert Heijn", "AH"])
def test_ah_cervelaat_off_brand_alias_safe_for_exact_link(retailer, brand):
    from app.services.external_product_identity_policy import (
        external_product_identity_compatibility, assert_external_product_identity_compatible,
    )
    identity = dict(retailer_code=retailer, receipt_text="AH CERVELAAT",
                    candidate_brand=brand, candidate_name="Cervelaat")
    assert external_product_identity_compatibility(**identity)["ok"] is True
    assert_external_product_identity_compatible(**identity)


@pytest.mark.parametrize("brand", ["Jumbo", "Huismerk PLUS", "NotAlbertHeijn", "Other brand"])
def test_ah_cervelaat_true_brand_conflict_remains_blocked(brand):
    from app.services.external_product_identity_policy import (
        external_product_identity_compatibility, assert_external_product_identity_compatible,
    )
    identity = dict(retailer_code="Albert Heijn", receipt_text="AH CERVELAAT",
                    candidate_brand=brand, candidate_name="Cervelaat")
    assert external_product_identity_compatibility(**identity)["reason"] == "private_label_brand_conflict"
    with pytest.raises(ValueError, match="huismerk"):
        assert_external_product_identity_compatible(**identity)


def test_ah_cervelaat_manual_off_search_accepts_compact_brand_and_signed_proof():
    item = {"receipt_item_id": RECEIPT, "retailer_code": "Albert Heijn",
            "receipt_line_text": "AH CERVELAAT", "quantity_label": ""}
    with patch.object(search, "_query_off_manual_text", return_value=([
        {"code": "2323685801969", "product_name": "Cervelaat", "brands": "AlbertHeijn"},
    ], "openfoodfacts")):
        result = search.search_off_candidates_for_item(
            {"mode": "manual", "query": "cervelaat albert heijn", "limit": 20}, item,
        )
    candidate = next(row for row in result["results"] if row["gtin"] == "2323685801969")
    assert candidate["identity_compatible"] is True
    assert candidate["selection_proof"]
