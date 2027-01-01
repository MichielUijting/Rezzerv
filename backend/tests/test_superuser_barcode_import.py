"""Contract: imported barcode proposals are read-only until one Superuser approves."""
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from app.api import barcode_import_routes as imports

def _item(**overrides):
    result = {"id": "receipt-table-line:1", "retailer_code": "ah",
              "receipt_line_text": "AH Komkommer", "receipt_article_number": "12345",
              "link_status": "unlinked", "article_code": "", "manual_barcode": ""}
    result.update(overrides)
    return result

def _csv(rows):
    return ("Artikel;Winkelketen;Bonartikelnummer;Art./Barcode;Aanvulstatus;Bron/onderbouwing;Gevonden productnaam\n"
            + "\n".join(rows) + "\n")

def _line(code="8712345678906", status="Aangevuld: officieel artikelnummer"):
    return f"AH Komkommer;Albert Heijn;12345;{code};{status};Winkelpagina;AH Komkommer"

def _superuser(monkeypatch, allowed=True):
    monkeypatch.setattr(imports, "resolve_current_server_session",
                        lambda: SimpleNamespace(is_platform_superuser=allowed))

def _request(gtin="8712345678906"):
    return imports.ApproveRequest(receipt_item_id="receipt-table-line:1",
                                  retailer="Albert Heijn", article="AH Komkommer",
                                  article_number="12345", gtin=gtin)

def test_non_superuser_cannot_preview_or_approve(monkeypatch):
    _superuser(monkeypatch, False)
    with pytest.raises(HTTPException) as err:
        imports.preview_barcode_import(imports.PreviewRequest(csv_text=_csv([_line()])))
    assert err.value.status_code == 403
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(_request())
    assert err.value.status_code == 403

def test_preview_proposes_only_new_rows_never_writes(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [_item()]})
    monkeypatch.setattr(imports, "save_ed2_manual_barcode",
                        lambda *args: (_ for _ in ()).throw(AssertionError("preview wrote")))
    rows = [_line(), _line(status="Al aanwezig"), _line(code=""),
            "Niet gevonden;Lidl;789;;Niet vastgesteld;;"]
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_csv(rows)))
    assert (result["total"], result["ready"], result["blocked"], result["skipped"]) == (4, 1, 1, 2)
    assert result["items"][0]["receipt_item_id"] == "receipt-table-line:1"

@pytest.mark.parametrize("change", [
    {"article_code": "8712345678906"},
    {"manual_barcode": "8712345678906"},
    {"link_status": "linked"},
])
def test_existing_identity_not_overwritten(monkeypatch, change):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_item(**change)]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_csv([_line()])))
    assert result["ready"] == 0 and result["blocked"] == 1

def test_approve_rechecks_identity_and_calls_canonical_writer_once(monkeypatch):
    _superuser(monkeypatch)
    index = [_item()]
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": index})
    applied = []
    monkeypatch.setattr(imports, "save_ed2_manual_barcode", lambda payload:
                        applied.append(payload) or {"saved": True, "source": "manual"})
    assert imports.approve_barcode_import(_request())["saved"]
    assert len(applied) == 1 and applied[0].gtin == "8712345678906"
    index[0]["link_status"] = "linked"
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(_request())
    assert err.value.status_code == 409 and len(applied) == 1

def test_duplicate_source_and_invalid_gtin_blocked(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_item(), _item(id="receipt-table-line:2")]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_csv([_line()])))
    assert result["ready"] == 0 and result["blocked"] == 1
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(_request("8712345678907"))
    assert err.value.status_code == 422


def test_original_four_column_csv_is_previewed_without_auto_write(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_item()]})
    monkeypatch.setattr(imports, "save_ed2_manual_barcode",
                        lambda *args: (_ for _ in ()).throw(AssertionError("preview wrote")))
    csv_text = (
        "Artikel;Winkelketen;Bonartikelnummer;Art./Barcode\n"
        "AH Komkommer;Albert Heijn;12345;8712345678906\n"
        "Ander artikel;Jumbo;345;\n"
    )
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=csv_text))
    assert (result["total"], result["ready"], result["blocked"], result["skipped"]) == (2, 1, 0, 1)


def test_derived_receipt_number_is_blocked_in_preview_and_approval(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_item(receipt_article_number="84679")]})
    pseudo = "2008467900008"
    csv_text = (
        "Artikel;Winkelketen;Bonartikelnummer;Art./Barcode\n"
        f"AH Komkommer;Albert Heijn;84679;{pseudo}\n"
    )
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=csv_text))
    assert (result["ready"], result["blocked"]) == (0, 1)
    assert "Afgeleide code" in result["items"][0]["reason"]
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(imports.ApproveRequest(
            receipt_item_id="receipt-table-line:1", retailer="Albert Heijn",
            article="AH Komkommer", article_number="84679", gtin=pseudo,
        ))
    assert err.value.status_code == 422
    assert "Afgeleide code" in err.value.detail



def test_enriched_csv_header_with_all_actual_columns_is_accepted(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_item()]})
    csv_text = (
        "Artikel;Winkelketen;Bonartikelnummer;Art./Barcode;GS1-class.;Omvang / gewicht;"
        "Aanvulstatus;Bron/onderbouwing;Gevonden productnaam;Opmerking\n"
        "AH Komkommer;Albert Heijn;12345;8712345678906;Niet gekoppeld;1 stuk;"
        "Aangevuld: officieel artikelnummer;Winkelpagina;AH Komkommer;\n"
    )
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=csv_text))
    assert result["total"] == 1
    assert result["ready"] == 1
    assert result["blocked"] == 0


def test_import_approval_passes_explicit_off_mismatch_choice(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [_item()]})
    sent = []
    monkeypatch.setattr(imports, "save_ed2_manual_barcode",
                        lambda payload: sent.append(payload) or {"saved": True, "source": "manual"})
    payload = _request()
    payload.allow_off_mismatch = True
    assert imports.approve_barcode_import(payload)["saved"]
    assert len(sent) == 1 and sent[0].allow_off_mismatch is True
    assert sent[0].import_off_product_override is True


def test_off_names_fetch_exact_gtins_without_changing_catalog(monkeypatch):
    _superuser(monkeypatch)
    calls = []
    def lookup(gtin):
        calls.append(gtin)
        return {"status": "found", "product": {
            "product_name": "Bouillon Kip", "brand": "Albert Heijn",
            "quantity": "340 ml", "gtin": gtin,
        }}
    monkeypatch.setattr(imports, "lookup_off_product_by_gtin", lookup)
    monkeypatch.setattr(imports, "save_ed2_manual_barcode",
                        lambda *args: (_ for _ in ()).throw(AssertionError("OFF preview wrote to catalog")))
    response = imports.lookup_barcode_import_off_names(imports.OffNamesRequest(
        gtins=["8712345678906", "8712345678906"]
    ))
    assert response["mutated"] is False
    assert calls == ["8712345678906"]
    assert response["items"] == [{
        "gtin": "8712345678906", "status": "found",
        "product_name": "Bouillon Kip", "brand": "Albert Heijn",
        "quantity": "340 ml",
    }]


def test_off_names_is_superuser_only_and_fails_closed_on_invalid_input(monkeypatch):
    _superuser(monkeypatch, False)
    with pytest.raises(HTTPException) as denied:
        imports.lookup_barcode_import_off_names(imports.OffNamesRequest(gtins=["8712345678906"]))
    assert denied.value.status_code == 403
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "lookup_off_product_by_gtin",
                        lambda *args: (_ for _ in ()).throw(AssertionError("Unexpected lookup")))
    for codes in ([], ["8712345678906"] * 11, ["8712345678907"]):
        with pytest.raises(HTTPException) as invalid:
            imports.lookup_barcode_import_off_names(imports.OffNamesRequest(gtins=codes))
        assert invalid.value.status_code == 422


def test_off_names_report_not_found_and_unavailable_separately(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "lookup_off_product_by_gtin", lambda gtin: {
        "status": "not_found" if gtin == "8712345678906" else "external_source_unavailable",
        "product": None,
    })
    result = imports.lookup_barcode_import_off_names(imports.OffNamesRequest(
        gtins=["8712345678906", "8712345678913"]
    ))
    assert [x["status"] for x in result["items"]] == ["not_found", "unavailable"]
    assert all(not x["product_name"] for x in result["items"])


@pytest.mark.parametrize("existing,status,reason", [
    ({"link_status": "classification_pending", "article_code": "8712345678906",
      "catalog_product_name": "AH Komkommer"}, "al_gekoppeld", "Al gekoppeld"),
    ({"link_status": "unlinked", "manual_barcode": "8712345678906"},
     "al_gekoppeld", "Al gekoppeld"),
    ({"link_status": "linked", "article_code": "", "catalog_product_name": "Generiek"},
     "geblokkeerd", "zonder zichtbare barcode"),
    ({"link_status": "classification_pending", "article_code": "8712345678906",
      "manual_barcode": "8718265525399", "catalog_product_name": "Risotto"},
     "conflict", "Catalogus en handmatige barcode verschillen"),
    ({"link_status": "classification_pending", "article_code": "8718265525399"},
     "conflict", "bestaande barcode wijkt af"),
])
def test_existing_import_identity_explains_exact_match_or_conflict(monkeypatch, existing, status, reason):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_item(**existing)]})
    output = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_csv([_line()])))
    assert output["ready"] == 0
    assert output["blocked"] == 1
    entry = output["items"][0]
    assert entry["status"] == status
    assert reason in entry["reason"]
    assert entry["existing_catalog_gtin"] == existing.get("article_code", "")
    assert entry["existing_manual_gtin"] == existing.get("manual_barcode", "")
    assert entry["has_barcode_conflict"] == (status == "conflict")


def _jumbo_item(**overrides):
    result = _item(
        id="receipt-table-line:jumbo-1", retailer_code="jumbo",
        receipt_line_text="JUMBO FUET PLAKJES", receipt_article_number="",
    )
    result.update(overrides)
    return result


def _jumbo_csv(*rows):
    return ("Artikel;Winkelketen;Bonartikelnummer;Art./Barcode\n"
            + "\n".join(rows) + "\n")


def _jumbo_request(article="JUMBO FUET PLAKJES"):
    return imports.ApproveRequest(
        receipt_item_id="receipt-table-line:jumbo-1", retailer="Jumbo",
        article=article, article_number="", gtin="8718452767885",
    )


def test_jumbo_without_article_number_previews_and_approves(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_jumbo_item()]})
    writes = []
    monkeypatch.setattr(imports, "save_ed2_manual_barcode",
                        lambda payload: writes.append(payload) or {"saved": True, "source": "manual"})
    output = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv("JUMBO FUET PLAKJES;Jumbo;;8718452767885"),
    ))
    assert (output["total"], output["ready"], output["blocked"]) == (1, 1, 0)
    assert output["items"][0]["receipt_item_id"] == "receipt-table-line:jumbo-1"
    assert output["items"][0]["article_number"] == ""
    assert writes == []  # preview is always read-only
    assert imports.approve_barcode_import(_jumbo_request())["saved"] is True
    assert len(writes) == 1
    assert writes[0].receipt_item_id == "receipt-table-line:jumbo-1"
    assert writes[0].gtin == "8718452767885"


def test_jumbo_numberless_identity_is_rechecked_at_approval(monkeypatch):
    _superuser(monkeypatch)
    rows = [_jumbo_item()]
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": rows})
    monkeypatch.setattr(imports, "save_ed2_manual_barcode",
                        lambda payload: (_ for _ in ()).throw(AssertionError("unexpected write")))
    ready = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv("JUMBO FUET PLAKJES;Jumbo;;8718452767885"),
    ))
    assert ready["ready"] == 1
    rows.append(_jumbo_item(id="receipt-table-line:jumbo-2",
                            receipt_line_text="Jumbo Fuet Plakjes"))
    with pytest.raises(HTTPException) as exc:
        imports.approve_barcode_import(_jumbo_request())
    assert exc.value.status_code == 409


def test_jumbo_numberless_identity_never_claims_numbered_product(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_jumbo_item(receipt_article_number="84751")]})
    preview = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv("JUMBO FUET PLAKJES;Jumbo;;8718452767885"),
    ))
    assert (preview["ready"], preview["blocked"]) == (0, 1)
    assert preview["items"][0]["receipt_item_id"] == ""


def test_jumbo_numberless_collision_with_numbered_same_name_is_blocked(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {
        "items": [
            _jumbo_item(),
            _jumbo_item(id="receipt-table-line:jumbo-2", receipt_article_number="154"),
        ],
    })
    preview = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv("JUMBO FUET PLAKJES;Jumbo;;8718452767885"),
    ))
    assert (preview["ready"], preview["blocked"]) == (0, 1)
    assert "niet uniek" in preview["items"][0]["reason"]


def test_jumbo_numberless_double_name_is_not_guessed(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {
        "items": [_jumbo_item(), _jumbo_item(id="receipt-table-line:jumbo-2",
                                              receipt_line_text="Jumbo Fuet Plakjes")],
    })
    preview = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv("JUMBO FUET PLAKJES;Jumbo;;8718452767885"),
    ))
    assert (preview["ready"], preview["blocked"]) == (0, 1)
    assert "niet uniek" in preview["items"][0]["reason"]


def test_jumbo_numberless_still_checks_existing_barcode(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {
        "items": [_jumbo_item(link_status="classification_pending",
                               article_code="8718452767885")],
    })
    preview = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv("JUMBO FUET PLAKJES;Jumbo;;8718452767885"),
    ))
    assert preview["ready"] == 0
    assert preview["items"][0]["status"] == "al_gekoppeld"


def test_jumbo_numberless_csv_duplicate_still_blocked(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_jumbo_item()]})
    preview = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv(
            "JUMBO FUET PLAKJES;Jumbo;;8718452767885",
            "JUMBO FUET PLAKJES;Jumbo;;8718452767885",
        ),
    ))
    assert (preview["ready"], preview["blocked"]) == (1, 1)
    assert "Dubbele artikelregel" in preview["items"][1]["reason"]


def test_jumbo_blank_article_name_still_blocked(monkeypatch):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles",
                        lambda: {"items": [_jumbo_item()]})
    preview = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_jumbo_csv(";Jumbo;;8718452767885"),
    ))
    assert (preview["ready"], preview["blocked"]) == (0, 1)
    assert "artikelnaam ontbreekt" in preview["items"][0]["reason"]


# Versioned exports keep source fields separate from untrusted research proposals.
def _enrichment_csv(item, **proposal):
    import csv
    import io
    row = {key: "" for key in imports.ENRICHMENT_HEADERS}
    row.update({"Exportformaat": imports.ENRICHMENT_FORMAT, "Winkelketen": "Lidl",
                **imports._enrichment_snapshot(item)})
    row.update(proposal)
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=imports.ENRICHMENT_HEADERS, delimiter=";")
    writer.writeheader()
    writer.writerow(row)
    return out.getvalue()


def _external_proposal(**overrides):
    result = {"Voorgestelde barcode": "04006381333931", "Gevonden productnaam": "Testartikel",
              "Bron-URL": "https://example.test/product", "Onderbouwing": "Voorbeeldbewijs",
              "Bewijsstatus": "bewezen"}
    result.update(overrides)
    return result


def test_enrichment_v1_is_read_only_even_with_evidence(monkeypatch):
    _superuser(monkeypatch)
    item = _item(retailer_code="lidl", receipt_article_number="0001234", identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    monkeypatch.setattr(imports, "save_ed2_manual_barcode", lambda *a: pytest.fail("unexpected write"))
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, **_external_proposal())))
    assert (result["ready"], result["review_only"], result["blocked"]) == (0, 1, 0)
    assert result["items"][0]["gtin"] == "04006381333931"
    assert result["items"][0]["receipt_item_id"] == item["id"]
    assert result["items"][0]["source"] == "https://example.test/product"
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(imports.ApproveRequest(
            receipt_item_id=item["id"], retailer="Lidl", article=item["receipt_line_text"],
            article_number=item["receipt_article_number"], gtin="04006381333931",
            export_format=imports.ENRICHMENT_FORMAT))
    assert err.value.status_code == 422


@pytest.mark.parametrize("overrides", [
    {"Artikelreferentie": "invented"}, {"Bonartikelnummer": "1234"},
    {"Identificatiestatus": "catalog_linked"}, {"Voorgestelde barcode": "1234567890123"},
    {"Bron-URL": "javascript:alert(1)"}, {"Onderbouwing": ""}, {"Bewijsstatus": "zeker"},
])
def test_enrichment_v1_blocks_stale_or_invalid_claims(monkeypatch, overrides):
    _superuser(monkeypatch)
    item = _item(retailer_code="lidl", receipt_article_number="0001234", identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, **_external_proposal(**overrides))))
    assert (result["ready"], result["review_only"], result["blocked"]) == (0, 0, 1)


def test_enrichment_v1_preserves_existing_barcode_and_explicit_no_result(monkeypatch):
    _superuser(monkeypatch)
    item = _item(retailer_code="lidl", article_code="04006381333931", identity_status="catalog_linked")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, **_external_proposal())))
    assert result["blocked"] == 1 and result["ready"] == 0
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, Bewijsstatus="niet_gevonden")))
    assert result["review_only"] == 1 and result["ready"] == 0
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item)))
    assert result["skipped"] == 1 and result["ready"] == 0


def test_enrichment_v1_refuses_missing_format_and_duplicate_references(monkeypatch):
    _superuser(monkeypatch)
    item = _item(retailer_code="lidl")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    data = _enrichment_csv(item, **_external_proposal())
    header, line = data.splitlines()
    with pytest.raises(HTTPException) as err:
        imports.preview_barcode_import(imports.PreviewRequest(csv_text=data.replace("Exportformaat", "Wrong format")))
    assert err.value.status_code == 422
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text="\n".join([header, line, line]) + "\n"))
    assert result["blocked"] == 2 and result["ready"] == 0


def _exact_proposal(**overrides):
    proposal = _external_proposal(Onderbouwing="Winkelartikelnummer 12345; GTIN 04006381333931.")
    proposal.update(overrides)
    return proposal


@pytest.mark.parametrize("evidence_status,existing_code", [
    ("bewezen", "4006381333931"), ("kandidaat", "04006381333931"),
])
def test_enrichment_reimport_preserves_confirmed_exact_link(monkeypatch, evidence_status, existing_code):
    from contextlib import contextmanager
    _superuser(monkeypatch)
    item = _item(identity_status="not_identified")
    data = _enrichment_csv(item, **_exact_proposal(Bewijsstatus=evidence_status))
    current = dict(item, identity_status="catalog_linked", link_status="linked",
                   catalog_product_id="product", identity_catalog_product_id="product",
                   article_code=existing_code, manual_barcode="04006381333931")
    snapshot = dict(current)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda *, conn=None: {"items": [current]})
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("replay wrote"))
    monkeypatch.setattr(imports, "write_authorization_audit", lambda *a, **k: pytest.fail("replay audited as new write"))
    monkeypatch.setattr(imports, "require_platform_permission_from_session", lambda _: SimpleNamespace(user_id="actor"))
    @contextmanager
    def begin():
        yield SimpleNamespace(execute=lambda *a, **k: None)
    monkeypatch.setattr(imports, "engine", SimpleNamespace(begin=begin))
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
    row = result["items"][0]
    assert row["status"] == "al_gekoppeld" and row["issue"] is None
    assert row["existing_catalog_gtin"] == existing_code
    assert result["ready"] == result["manual_candidate"] == result["blocked"] == 0
    with pytest.raises(HTTPException) as error:
        imports.approve_barcode_import(imports.ApproveEnrichmentRequest(
            export_format=imports.ENRICHMENT_FORMAT, csv_text=data, lines=[2], confirm_evidence=True))
    assert error.value.status_code == 409
    assert current == snapshot


@pytest.mark.parametrize("current_delta,proposal_delta,issue_code", [
    ({"receipt_article_number": "98765"}, {}, "source_changed"),
    ({"manual_barcode": "04006381333931"}, {}, "barcode_present"),
    ({"article_code": "8712345678906", "identity_status": "catalog_linked",
      "link_status": "linked", "catalog_product_id": "different"}, {}, "barcode_diff"),
    ({"article_code": "04006381333931", "manual_barcode": "8712345678906",
      "identity_status": "catalog_linked", "link_status": "linked",
      "catalog_product_id": "product"}, {}, "barcode_diff"),
    ({"article_code": "04006381333931", "manual_barcode": "04006381333931",
      "identity_status": "review", "link_status": "classification_pending",
      "pending_global_product_id": "product"}, {}, "classification_pending"),
    ({"article_code": "04006381333931", "identity_status": "catalog_linked",
      "link_status": "linked", "catalog_product_id": "product"},
     {"Voorgestelde Catalogusreferentie": "different"}, "catalog_diff"),
    ({"article_code": "04006381333931", "identity_status": "catalog_linked",
      "link_status": "linked", "catalog_product_id": "product",
      "identity_catalog_product_id": "other"}, {}, "barcode_present"),
    ({}, {"Artikelreferentie": "missing"}, "reference_invalid"),
    ({}, {"Bewijsstatus": "onbekend"}, "proof_invalid"),
    ({}, {"Voorgestelde barcode": "1234567890123"}, "barcode_invalid"),
    ({}, {"Bron-URL": "javascript:alert(1)"}, "proof_incomplete"),
])
def test_enrichment_block_reasons_are_specific_and_never_approve(monkeypatch, current_delta, proposal_delta, issue_code):
    _superuser(monkeypatch)
    exported = _item(identity_status="not_identified")
    current = dict(exported, **current_delta)
    original = dict(current)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [current]})
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("preview wrote"))
    result = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_enrichment_csv(exported, **_exact_proposal(**proposal_delta))))
    row = result["items"][0]
    assert row["status"] == "geblokkeerd"
    assert row["issue"]["code"] == issue_code
    assert row["issue"]["label"] != "Geblokkeerd" and row["issue"]["next_step"]
    assert row["reason"] and result["ready"] == result["manual_candidate"] == 0
    assert current == original


def test_unchanged_pending_conflict_keeps_manual_review_without_a_direct_write(monkeypatch):
    _superuser(monkeypatch)
    item = _item(identity_status="review", link_status="classification_pending", pending_global_product_id="product")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    data = _enrichment_csv(item, **_exact_proposal(Bewijsstatus="conflict", **{"Voorgestelde barcode": ""}))
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
    row = result["items"][0]
    assert row["status"] == "review_only" and "conflict_review" not in row
    assert row["issue"] is None
    assert result["ready"] == result["manual_candidate"] == 0


def test_exact_external_evidence_is_approvable_but_preview_never_writes(monkeypatch):
    _superuser(monkeypatch)
    item = _item(identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("preview wrote"))
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, **_exact_proposal())))
    assert (result["ready"], result["review_only"], result["blocked"]) == (1, 0, 0)


@pytest.mark.parametrize("override", [
    {"Voorgestelde Catalogusreferentie": "unverified"},
    {"Onderbouwing": "GTIN 04006381333931, artikelnummer 123456"},
])
def test_external_evidence_without_exact_proof_is_not_approvable(monkeypatch, override):
    _superuser(monkeypatch)
    item = _item(identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, **_exact_proposal(**override))))
    assert result["ready"] == 0
    assert result["items"][0]["issue"]["code"] == "proof_incomplete"


def test_numbered_candidate_is_individually_confirmable_not_bulk_ready(monkeypatch):
    _superuser(monkeypatch)
    item = _item(identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("preview wrote"))
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(
        item, **_exact_proposal(Bewijsstatus="kandidaat"))))
    assert (result["ready"], result["manual_candidate"], result["review_only"], result["blocked"]) == (0, 1, 0, 0)
    assert result["items"][0]["status"] == "manual_candidate"
    assert result["items"][0]["external_proposal"]["Bewijsstatus"] == "kandidaat"
    assert not result["items"][0]["requires_numberless_confirmation"]


@pytest.mark.parametrize("overrides", [
    {"Bron-URL": "javascript:alert(1)"}, {"Bron-URL": ""},
    {"Gevonden productnaam": ""}, {"Onderbouwing": "GTIN 04006381333931, artikelnummer 123456"},
    {"Voorgestelde barcode": ""}, {"Voorgestelde barcode": "1234567890123"},
    {"Voorgestelde barcode": "2000000000008"}, {"Voorgestelde Catalogusreferentie": "unverified"},
    {"Bewijsstatus": "conflict"}, {"Bewijsstatus": "niet_gevonden"},
    {"Artikelreferentie": "stale"}, {"Artikel": "Andere bonomschrijving"},
])
def test_numbered_candidate_needs_safe_evidence_and_current_identity(monkeypatch, overrides):
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "_lookup_conflict_owner", lambda barcode, conn=None: (None, False))
    item = _item(identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(
        item, **_exact_proposal(**{"Bewijsstatus": "kandidaat", **overrides}))))
    assert result["ready"] == result["manual_candidate"] == 0


def test_numbered_candidate_conflicting_same_sku_proposals_are_blocked(monkeypatch):
    _superuser(monkeypatch)
    first = _item(identity_status="not_identified")
    second = _item(id="receipt-table-line:2", receipt_line_text="Bon 2", identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [first, second]})
    data = _enrichment_csv(first, **_exact_proposal(Bewijsstatus="kandidaat"))
    data += _enrichment_csv(second, **_exact_proposal(
        **{"Voorgestelde barcode": "8712345678906", "Onderbouwing": "12345; 8712345678906"})).splitlines(keepends=True)[1]
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
    assert result["ready"] == result["manual_candidate"] == 0
    assert result["blocked"] == 2
    assert {row["issue"]["code"] for row in result["items"]} == {"sku_conflict"}


def test_numbered_candidate_requires_one_explicit_confirmation_and_preserves_existing_approvals(monkeypatch):
    from contextlib import contextmanager
    from app.services import article_recognition_background_worker as worker
    _superuser(monkeypatch)
    first = _item(identity_status="not_identified")
    second = _item(id="receipt-table-line:2", receipt_line_text="Bon 2", receipt_article_number="12346",
                   identity_status="not_identified")
    third = _item(id="receipt-table-line:3", receipt_line_text="Bon 3", receipt_article_number="12347",
                  identity_status="not_identified")
    items = [first, second, third]
    data = _enrichment_csv(first, **_exact_proposal(Bewijsstatus="kandidaat"))
    data += _enrichment_csv(second, **_exact_proposal(
        Bewijsstatus="kandidaat", Onderbouwing="12346; 04006381333931")).splitlines(keepends=True)[1]
    data += _enrichment_csv(third, **_exact_proposal(
        Onderbouwing="12347; 04006381333931")).splitlines(keepends=True)[1]
    calls, committed, signals = [], [], []

    class Transaction(list):
        def execute(self, statement, params):
            assert "pg_advisory_xact_lock" in str(statement)

    @contextmanager
    def begin():
        pending = Transaction()
        yield pending
        committed.extend(pending)

    monkeypatch.setattr(imports, "engine", SimpleNamespace(begin=begin))
    monkeypatch.setattr(imports, "require_platform_permission_from_session", lambda _: SimpleNamespace(user_id="actor"))
    monkeypatch.setattr(imports, "list_all_external_articles", lambda *, conn=None: {"items": items})
    def resolve(conn, ref):
        item = next(item for item in items if item["id"] == ref)
        return {"retailer_code": item["retailer_code"], "receipt_text": item["receipt_line_text"],
                "external_article_code": item["receipt_article_number"]}
    monkeypatch.setattr(imports, "resolve_external_article_identity", resolve)
    def write(conn, **kwargs):
        assert kwargs["require_unlinked"] and kwargs["confirmed_by"] == "actor"
        calls.append(kwargs)
        conn.append(("writer", kwargs))
        return {"status": "confirmed", "barcode": kwargs["barcode"], "global_product_id": "product",
                "catalog_product_created": False}
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", write)
    monkeypatch.setattr(imports, "write_authorization_audit", lambda conn, **kw: conn.append(("audit", kw)))
    monkeypatch.setattr(worker, "signal_receipt_committed", lambda: signals.append(True))
    params = {"export_format": imports.ENRICHMENT_FORMAT, "csv_text": data, "confirm_evidence": True}
    def approve(lines, **options):
        return imports.approve_barcode_import(imports.ApproveEnrichmentRequest(**params, lines=lines, **options))
    for lines, flags in [([2], {}), ([2, 3], {"confirm_candidate_identity": True}),
                         ([2, 4], {"confirm_candidate_identity": True}),
                         ([4], {"confirm_candidate_identity": True}),
                         ([2], {"confirm_candidate_identity": True, "confirm_numberless_identity": True})]:
        with pytest.raises(HTTPException) as err:
            approve(lines, **flags)
        assert err.value.status_code == 409
        assert calls == committed == signals == []
    _superuser(monkeypatch, False)
    with pytest.raises(HTTPException) as err:
        approve([2], confirm_candidate_identity=True)
    assert err.value.status_code == 403
    assert calls == committed == signals == []
    _superuser(monkeypatch)
    # First approve the regular proven proposal; a later candidate must not
    # touch that earlier committed identity or its original audit.
    result = approve([4])
    assert result["processed"] == 1
    third["manual_barcode"] = "04006381333931"
    result = approve([2], confirm_candidate_identity=True)
    assert result["processed"] == 1 and result["stock_changes"] == result["household_changes"] == 0
    assert len(calls) == 2 and signals == [True, True]
    assert [kind for kind, _ in committed] == ["writer", "audit", "writer", "audit"]
    audit = committed[3][1]
    assert audit["actor_user_id"] == "actor"
    assert audit["new_value"]["confirmation_method"] == "manual_numbered_candidate_identity"
    assert audit["new_value"]["proof"]["Bewijsstatus"] == "kandidaat"
    first["manual_barcode"] = "04006381333931"
    previously_committed = list(committed)
    with pytest.raises(HTTPException) as err:
        approve([2], confirm_candidate_identity=True)
    assert err.value.status_code == 409
    assert err.value.detail["rows"][0]["line"] == 2
    assert committed == previously_committed and len(calls) == 2 and signals == [True, True]
    # The next candidate becomes unsafe if its same-SKU identity changes.
    second["manual_barcode"] = "8712345678906"
    with pytest.raises(HTTPException) as err:
        approve([3], confirm_candidate_identity=True)
    assert err.value.status_code == 409 and len(calls) == 2
    assert committed == previously_committed and signals == [True, True]


def test_external_approval_requires_superuser_and_confirmation(monkeypatch):
    request = imports.ApproveEnrichmentRequest(export_format=imports.ENRICHMENT_FORMAT, csv_text="unused", lines=[2])
    _superuser(monkeypatch, False)
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(request)
    assert err.value.status_code == 403
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "require_platform_permission_from_session", lambda _: SimpleNamespace(user_id="actor"))
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(request)
    assert err.value.status_code == 422


def test_external_approval_uses_canonical_writer_and_audit_atomically(monkeypatch):
    from contextlib import contextmanager
    from app.services import article_recognition_background_worker as worker
    _superuser(monkeypatch)
    first = _item(identity_status="not_identified")
    second = _item(id="receipt-table-line:2", receipt_line_text="Bon 2", receipt_article_number="12346",
                   identity_status="not_identified")
    first_csv = _enrichment_csv(first, **_exact_proposal())
    second_csv = _enrichment_csv(second, **_exact_proposal(Onderbouwing="Winkelartikelnummer 12346; GTIN 04006381333931."))
    data = first_csv + second_csv.splitlines(keepends=True)[1]
    calls, committed, signals = [], [], []

    class Transaction(list):
        def execute(self, statement, params):
            assert "pg_advisory_xact_lock" in str(statement)

    @contextmanager
    def begin():
        pending = Transaction()
        yield pending
        committed.extend(pending)

    monkeypatch.setattr(imports, "engine", SimpleNamespace(begin=begin))
    monkeypatch.setattr(imports, "require_platform_permission_from_session", lambda _: SimpleNamespace(user_id="actor"))
    monkeypatch.setattr(imports, "list_all_external_articles", lambda *, conn=None: {"items": [first, second]})
    monkeypatch.setattr(imports, "resolve_external_article_identity", lambda conn, ref: {
        "retailer_code": "ah", "receipt_text": first["receipt_line_text"] if ref == first["id"] else second["receipt_line_text"],
        "external_article_code": "12345" if ref == first["id"] else "12346",
    })
    def write(conn, **kwargs):
        calls.append(kwargs)
        assert kwargs["require_unlinked"] and kwargs["confirmed_by"] == "actor"
        conn.append(("writer", kwargs))
        return {"status": "confirmed", "barcode": kwargs["barcode"], "global_product_id": "product",
                "catalog_product_created": True}
    def audit(conn, **kwargs):
        assert kwargs["actor_user_id"] == "actor" and kwargs["new_value"]["proof"]["Bron-URL"]
        assert kwargs["actor_type"] == "platform_user" and kwargs["object_type"] == "ed2_manual_barcode"
        conn.append(("audit", kwargs))
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", write)
    monkeypatch.setattr(imports, "write_authorization_audit", audit)
    monkeypatch.setattr(worker, "signal_receipt_committed", lambda: signals.append(True))
    request = imports.ApproveEnrichmentRequest(export_format=imports.ENRICHMENT_FORMAT, csv_text=data, lines=[2, 3], confirm_evidence=True)
    result = imports.approve_barcode_import(request)
    assert result["saved"] and result["processed"] == 2
    assert [kind for kind, _ in committed] == ["writer", "audit", "writer", "audit"]
    assert signals == [True]
    assert all(call["confirmed_product_name"] == "Testartikel" for call in calls)
    # The next preview uses the same immutable CSV against live identities.
    # A previous committed batch must remain intact even if a stale selection
    # is submitted again; the rejection names exactly the changed row.
    first["manual_barcode"] = "04006381333931"
    previously_committed = list(committed)
    preview = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
    assert preview["ready"] == 1 and preview["blocked"] == 1
    assert [(row["line"], row["status"]) for row in preview["items"]] == [(2, "geblokkeerd"), (3, "klaar")]
    calls.clear()
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(request)
    assert err.value.status_code == 409
    assert err.value.detail == {
        "code": "enrichment_selection_changed",
        "message": "Een of meer gekozen voorstellen zijn niet meer goedkeurbaar. Geen enkel voorstel uit deze batch verwerkt.",
        "rows": [{"line": 2, "article": first["receipt_line_text"],
                  "reason": preview["items"][0]["reason"]}],
    }
    assert calls == [] and committed == previously_committed and signals == [True]
    first["manual_barcode"] = ""
    committed.clear()
    signals.clear()

    def fail_audit(conn, **kwargs):
        if kwargs["object_id"].endswith("12346"):
            raise ValueError("conflict")
        audit(conn, **kwargs)
    monkeypatch.setattr(imports, "write_authorization_audit", fail_audit)
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(request)
    assert err.value.status_code == 409
    assert committed == signals == []
    second["manual_barcode"] = "04006381333931"
    calls.clear()
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(request)
    assert err.value.status_code == 409
    assert calls == committed == signals == []
    assert err.value.detail["code"] == "enrichment_selection_changed"
    assert err.value.detail["rows"] == [{
        "line": 3, "article": "Bon 2",
        "reason": "Er is intussen een barcode opgeslagen; geen vervanging via deze import.",
    }]


def test_external_approval_blocks_competing_barcode_for_same_sku(monkeypatch):
    _superuser(monkeypatch)
    item = _item(identity_status="not_identified")
    known = _item(id="receipt-table-line:2", receipt_line_text="Andere naam", article_code="8712345678906")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item, known]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, **_exact_proposal())))
    assert result["blocked"] == 1 and result["ready"] == 0


def _numberless_item(**overrides):
    return _item(**{"retailer_code": "jumbo", "receipt_line_text": "TEST BONNAAM",
                    "receipt_article_number": "", "identity_status": "not_identified", **overrides})


@pytest.mark.parametrize("evidence_status", ["kandidaat", "bewezen"])
def test_numberless_enrichment_is_reviewable_for_explicit_manual_confirmation(monkeypatch, evidence_status):
    _superuser(monkeypatch)
    item = _numberless_item()
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("preview wrote"))
    result = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_enrichment_csv(item, **_external_proposal(Bewijsstatus=evidence_status))))
    assert (result["ready"], result["review_only"], result["blocked"]) == (1, 0, 0)
    row = result["items"][0]
    assert row["requires_numberless_confirmation"] is True
    assert row["article_number"] == ""
    assert row["external_proposal"]["Bewijsstatus"] == evidence_status


@pytest.mark.parametrize("other", [
    {"receipt_article_number": "12345"},
    {"receipt_line_text": "test, bonnaam"},
])
def test_numberless_enrichment_blocks_collisions_across_all_article_numbers(monkeypatch, other):
    _superuser(monkeypatch)
    item = _numberless_item()
    collision = _numberless_item(id="receipt-table-line:2", **other)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item, collision]})
    result = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_enrichment_csv(item, **_external_proposal(Bewijsstatus="kandidaat"))))
    assert result["ready"] == 0 and result["blocked"] == 1


@pytest.mark.parametrize("overrides", [
    {"Voorgestelde barcode": ""}, {"Voorgestelde barcode": "1234567890123"},
    {"Voorgestelde barcode": "2000000000008"}, {"Bron-URL": "javascript:alert(1)"},
    {"Bron-URL": ""}, {"Onderbouwing": ""}, {"Gevonden productnaam": ""},
    {"Voorgestelde Catalogusreferentie": "unverified"},
    {"Bewijsstatus": "niet_gevonden"}, {"Bewijsstatus": "conflict"},
    {"Artikelreferentie": "stale"}, {"Artikel": "Andere bonomschrijving"},
])
def test_numberless_enrichment_stays_closed_without_safe_proposal(monkeypatch, overrides):
    _superuser(monkeypatch)
    item = _numberless_item()
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(
        item, **_external_proposal(**{"Bewijsstatus": "kandidaat", **overrides}))))
    assert result["ready"] == 0
    assert not result["items"][0]["requires_numberless_confirmation"]


@pytest.mark.parametrize("overrides", [
    {"manual_barcode": "04006381333931"}, {"article_code": "04006381333931"},
    {"pending_global_product_id": "pending"}, {"identity_catalog_product_id": "linked"},
    {"receipt_line_text": "!!!"}, {"link_status": "linked"},
])
def test_numberless_enrichment_never_replaces_existing_identity(monkeypatch, overrides):
    _superuser(monkeypatch)
    item = _numberless_item(**overrides)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    result = imports.preview_barcode_import(imports.PreviewRequest(
        csv_text=_enrichment_csv(item, **_external_proposal(Bewijsstatus="kandidaat"))))
    assert result["ready"] == 0 and result["blocked"] == 1


def test_numberless_enrichment_batch_requires_explicit_confirmation_and_remains_atomic(monkeypatch):
    from contextlib import contextmanager
    from app.services import article_recognition_background_worker as worker
    _superuser(monkeypatch)
    first = _numberless_item()
    second = _numberless_item(id="receipt-table-line:2", receipt_line_text="TEST ANDERE BONNAAM")
    items = [first, second]
    proposal = _external_proposal(Bewijsstatus="kandidaat")
    data = _enrichment_csv(first, **proposal) + _enrichment_csv(second, **proposal).splitlines(keepends=True)[1]
    written, committed, signals = [], [], []

    class Transaction(list):
        def execute(self, statement, params):
            assert "pg_advisory_xact_lock" in str(statement)

    @contextmanager
    def begin():
        pending = Transaction()
        yield pending
        committed.extend(pending)

    monkeypatch.setattr(imports, "engine", SimpleNamespace(begin=begin))
    monkeypatch.setattr(imports, "require_platform_permission_from_session", lambda _: SimpleNamespace(user_id="actor"))
    monkeypatch.setattr(imports, "list_all_external_articles", lambda *, conn: {"items": items})
    monkeypatch.setattr(imports, "resolve_external_article_identity", lambda conn, ref: {
        "retailer_code": "jumbo", "receipt_text": next(item["receipt_line_text"] for item in items if item["id"] == ref),
        "external_article_code": "",
    })
    def write(conn, **kwargs):
        assert kwargs["require_unlinked"] and kwargs["external_article_code"] == ""
        assert kwargs["confirmed_by"] == "actor"
        written.append(kwargs)
        conn.append(("writer", kwargs))
        return {"status": "confirmed", "barcode": kwargs["barcode"], "global_product_id": "product",
                "catalog_product_created": True}
    def audit(conn, **kwargs):
        assert kwargs["new_value"]["proof"]["Bewijsstatus"] == "kandidaat"
        assert kwargs["new_value"]["confirmation_method"] == "manual_numberless_identity"
        assert kwargs["actor_user_id"] == "actor"
        conn.append(("audit", kwargs))
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", write)
    monkeypatch.setattr(imports, "write_authorization_audit", audit)
    monkeypatch.setattr(worker, "signal_receipt_committed", lambda: signals.append(True))
    params = {"export_format": imports.ENRICHMENT_FORMAT, "csv_text": data, "lines": [2, 3], "confirm_evidence": True}
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(imports.ApproveEnrichmentRequest(**params))
    assert err.value.status_code == 409 and written == committed == signals == []
    request = imports.ApproveEnrichmentRequest(**params, confirm_numberless_identity=True)
    result = imports.approve_barcode_import(request)
    assert result["processed"] == 2 and result["household_changes"] == result["stock_changes"] == 0
    assert [kind for kind, _ in committed] == ["writer", "audit", "writer", "audit"]
    assert signals == [True]
    written.clear()
    committed.clear()
    signals.clear()
    def fail_audit(conn, **kwargs):
        if "test bonnaam" in kwargs["object_id"]:
            raise ValueError("conflict")
        audit(conn, **kwargs)
    monkeypatch.setattr(imports, "write_authorization_audit", fail_audit)
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(request)
    assert err.value.status_code == 409 and len(written) == 2 and committed == signals == []
    written.clear()
    items.append(_numberless_item(id="receipt-table-line:3", receipt_article_number="12345"))
    with pytest.raises(HTTPException) as err:
        imports.approve_barcode_import(request)
    assert err.value.status_code == 409 and written == committed == signals == []


def test_both_approval_formats_share_one_public_route_and_keep_distinct_payload_contracts():
    from pydantic import TypeAdapter, ValidationError
    from typing import get_type_hints

    routes = [route for route in imports.router.routes if route.path.startswith(
        "/api/catalog/ed2/barcode-import/approve")]
    assert [route.path for route in routes] == ["/api/catalog/ed2/barcode-import/approve"]
    assert routes[0].endpoint is imports.approve_barcode_import
    adapter = TypeAdapter(get_type_hints(routes[0].endpoint)["payload"])
    original = _request().model_dump(exclude_none=True)
    evidence = {"export_format": imports.ENRICHMENT_FORMAT, "csv_text": "versioned CSV",
                "lines": [2], "confirm_evidence": True}
    assert isinstance(adapter.validate_python(original), imports.ApproveRequest)
    assert isinstance(adapter.validate_python(evidence), imports.ApproveEnrichmentRequest)
    with pytest.raises(ValidationError):
        adapter.validate_python({key: value for key, value in evidence.items() if key != "export_format"})
    with pytest.raises(ValidationError):
        adapter.validate_python({**evidence, "allow_off_mismatch": True})


def test_mixed_or_unknown_approval_format_cannot_bypass_proof(monkeypatch):
    from pydantic import TypeAdapter
    from typing import get_type_hints

    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "save_ed2_manual_barcode", lambda *a: pytest.fail("unexpected legacy write"))
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("unexpected batch write"))
    adapter = TypeAdapter(get_type_hints(imports.approve_barcode_import)["payload"])
    evidence = {"export_format": imports.ENRICHMENT_FORMAT, "csv_text": "unused",
                "lines": [2], "confirm_evidence": True}
    mixed = {**_request().model_dump(exclude_none=True), **evidence, "allow_off_mismatch": True}
    for data in (mixed, {**evidence, "export_format": "unknown"}):
        with pytest.raises(HTTPException) as err:
            imports.approve_barcode_import(adapter.validate_python(data))
        assert err.value.status_code == 422


def test_legacy_and_evidence_http_approval_use_the_same_endpoint(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [_item()]})
    observed = []
    def legacy_writer(payload):
        observed.append(("legacy", payload.gtin, payload.allow_off_mismatch))
        return {"saved": True, "source": "off", "off_found": True}
    def evidence_writer(payload):
        observed.append(("evidence", payload.lines, payload.confirm_evidence))
        return {"saved": True, "processed": len(payload.lines), "items": [{"line": 2}]}
    monkeypatch.setattr(imports, "save_ed2_manual_barcode", legacy_writer)
    monkeypatch.setattr(imports, "_approve_enrichment_batch", evidence_writer)
    app = FastAPI()
    app.include_router(imports.router)
    endpoint = "/api/catalog/ed2/barcode-import/approve"
    original = _request().model_dump(exclude_none=True)
    evidence = {"export_format": imports.ENRICHMENT_FORMAT, "csv_text": "versioned CSV",
                "lines": [2], "confirm_evidence": True}
    with TestClient(app) as client:
        assert client.post(endpoint, json=original).json() == {"saved": True, "source": "off", "off_found": True}
        assert client.post(endpoint, json={**original, "allow_off_mismatch": True}).status_code == 200
        assert client.post(endpoint, json=evidence).json() == {
            "saved": True, "processed": 1, "items": [{"line": 2}]}
        assert client.post(endpoint, json={**original, **evidence}).status_code == 422
        assert client.post(endpoint, json={**evidence, "allow_off_mismatch": True}).status_code == 422
        _superuser(monkeypatch, False)
        assert client.post(endpoint, json=original).status_code == 403
        assert client.post(endpoint, json=evidence).status_code == 403
    assert observed == [("legacy", original["gtin"], False), ("legacy", original["gtin"], True),
                        ("evidence", [2], True)]


def _conflict_fixture():
    source = _item(identity_status="not_identified")
    targets = [_item(id=f"receipt-table-line:{i}", receipt_line_text=f"TEST BON {i}",
        receipt_article_number=str(12345+i), identity_status="catalog_linked", link_status="linked",
        article_code="04006381333931", manual_barcode="04006381333931", identity_catalog_product_id="product",
        catalog_product_id="product", catalog_product_name="TEST CATALOGUS") for i in (2, 3)]
    data = _enrichment_csv(source, **_exact_proposal(Bewijsstatus="conflict", **{"Voorgestelde barcode": ""}))
    return source, targets, data


def test_conflict_review_uses_literal_code_only_as_search_hint_and_live_targets(monkeypatch):
    source, targets, data = _conflict_fixture()
    monkeypatch.setattr(imports, "_lookup_conflict_owner", _conflict_owner)
    _superuser(monkeypatch)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [source, *targets]})
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("preview wrote"))
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
    row = result["items"][0]
    assert row["status"] == "review_only" and result["ready"] == 0 and not row["gtin"]
    review = row["conflict_review"]
    assert review["barcode"] == "04006381333931" and review["product_id"] == "product"
    assert [target["id"] for target in review["targets"]] == [target["id"] for target in targets]
    assert all(target["can_unlink"] for target in review["targets"])
    # Ambiguity, stale evidence and differing Catalogus owners cannot be overruled.
    for overrides in ({"Onderbouwing": "12345; 04006381333931; 8712345678906"},
                      {"Onderbouwing": "123456; 04006381333931"}, {"Bron-URL": "javascript:alert(1)"}):
        proposal = _exact_proposal(Bewijsstatus="conflict", **{"Voorgestelde barcode": "", **overrides})
        changed = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(source, **proposal)))
        assert "conflict_review" not in changed["items"][0]
    targets[1]["identity_catalog_product_id"] = targets[1]["catalog_product_id"] = "other"
    assert "conflict_review" not in imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))["items"][0]


def _conflict_owner(barcode, conn=None):
    assert barcode == "04006381333931"
    return {"product_id": "product", "product_name": "TEST CATALOGUS"}, False


def _independent_conflict_fixture():
    source, targets, data = _conflict_fixture()
    targets[0].update(identity_status="review", link_status="classification_pending",
                      identity_catalog_product_id="", pending_global_product_id="product",
                      article_code="4006381333931", manual_barcode="", off_link_id="off-pending")
    targets[1].update(article_code="", manual_barcode="", barcode_free_catalog_link=True)
    targets.append(dict(targets[1], id="receipt-table-line:4", receipt_article_number="",
                        receipt_line_text="TEST BON NUMMERLOOS"))
    return source, targets, data


@pytest.mark.parametrize("note,expected", [
    ("Winkelartikelnummer 12345; 04006381333931 en 4006381333931. Losse eenheid versus multipack.", ["4006381333931"]),
    ("Winkelartikelnummer 12345: 04006381333931 of 8712345678906. Verschillende varianten.", ["04006381333931", "8712345678906"]),
    ("Formaat en productvariant zijn niet bevestigd.", []),
    ("GTIN 2000000000008; ongeldige code 1234567890123.", []),
])
def test_conflict_search_hints_remain_available_without_verified_owner(monkeypatch, note, expected):
    _superuser(monkeypatch)
    item = _item(identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    monkeypatch.setattr(imports, "_lookup_conflict_owner", lambda barcode, conn=None: (None, False))
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda *a, **k: pytest.fail("preview wrote"))
    proposal = _exact_proposal(Bewijsstatus="conflict", Onderbouwing=note, **{"Voorgestelde barcode": ""})
    preview = imports.preview_barcode_import(imports.PreviewRequest(csv_text=_enrichment_csv(item, **proposal)))
    result = preview["items"][0]
    assert preview["ready"] == preview["manual_candidate"] == 0
    assert result["status"] == "review_only" and result["receipt_item_id"] == item["id"]
    assert result["conflict_barcode_hints"] == expected
    assert not result["gtin"] and "conflict_review" not in result


def test_conflict_source_linked_in_existing_workspace_is_read_only_on_refresh(monkeypatch):
    _superuser(monkeypatch)
    item = _item(identity_status="not_identified")
    proposal = _exact_proposal(Bewijsstatus="conflict", **{"Voorgestelde barcode": ""})
    data = _enrichment_csv(item, **proposal)
    current = dict(item, identity_status="catalog_linked", link_status="linked",
                   catalog_product_id="product", identity_catalog_product_id="product")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [current]})
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
    row = result["items"][0]
    assert row["status"] == "al_gekoppeld" and not row["gtin"]
    assert result["ready"] == result["manual_candidate"] == 0
    assert "conflict_review" not in row
    current["receipt_article_number"] = "different"
    result = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
    assert result["items"][0]["status"] == "geblokkeerd"


def test_conflict_owner_uses_existing_global_identity_without_classification_or_witness(monkeypatch):
    from app.services import ed2_confirmed_barcode_service as saved
    calls = []
    owners = ["product"]
    def rows(conn, sql, params):
        calls.append(sql)
        assert sql.strip().startswith("SELECT")
        if "primary_gtin IN" in sql:
            assert params == {"barcode": "04006381333931", "equivalent": "4006381333931"}
            return [{"product_id": "product", "status": "active", "primary_gtin": "4006381333931"}]
        if "FROM product_identities" in sql:
            return [{"product_id": owner} for owner in owners]
        assert params == {"id": "product"}
        return [{"id": "product", "status": "active", "primary_gtin": "4006381333931", "name": "TEST CATALOGUS"}]
    monkeypatch.setattr(saved, "_rows", rows)
    assert saved.resolve_existing_global_barcode_owner(object(), "04006381333931") == {
        "product_id": "product", "product_name": "TEST CATALOGUS"}
    assert calls and all("classification" not in sql for sql in calls)
    owners.append("different-product")
    with pytest.raises(ValueError):
        saved.resolve_existing_global_barcode_owner(object(), "04006381333931")


def test_conflict_actions_have_independent_live_eligibility(monkeypatch):
    source, targets, data = _independent_conflict_fixture()
    _superuser(monkeypatch)
    current = list(targets)
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [source, *current]})
    monkeypatch.setattr(imports, "_lookup_conflict_owner", _conflict_owner)

    def review():
        preview = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))
        assert preview["ready"] == preview["manual_candidate"] == 0
        assert preview["items"][0]["status"] == "review_only" and not preview["items"][0]["gtin"]
        return preview["items"][0]["conflict_review"]

    result = review()
    assert result["can_link"] and result["can_match"] and result["can_unlink"]
    pending, confirmed, numberless = result["targets"]
    assert pending["pending"] and pending["can_unlink"] and not pending["can_match"]
    assert confirmed["can_match"] and confirmed["can_unlink"] and not confirmed["confirmed_gtin"]
    assert numberless["can_unlink"] and not numberless["can_match"]
    # A unique barcode owner is enough for the explicit link, even when no
    # selectable receipt is left. Pending classification never proves a match.
    current[:] = []
    result = review()
    assert result["can_link"] and not result["can_match"] and not result["can_unlink"]
    current[:] = targets[:1]
    result = review()
    assert result["can_link"] and not result["can_match"] and result["can_unlink"]
    current[:] = targets
    monkeypatch.setattr(imports, "_lookup_conflict_owner", lambda barcode, conn=None: (None, False))
    result = review()
    assert not result["can_link"] and result["can_match"] and result["can_unlink"]
    monkeypatch.setattr(imports, "_lookup_conflict_owner", lambda barcode, conn=None: (None, True))
    result = review()
    assert not result["can_link"] and not result["can_match"] and result["can_unlink"]


def test_conflict_action_revalidates_exact_single_source_and_delegates_to_central_writers(monkeypatch):
    from contextlib import contextmanager
    from app.services import article_recognition_background_worker as worker
    from app.services import proven_exact_receipt_name_service as matcher
    from app.services import external_off_bulk_unlink_service as unlinker
    source, targets, data = _independent_conflict_fixture()
    monkeypatch.setattr(imports, "_lookup_conflict_owner", _conflict_owner)
    _superuser(monkeypatch)
    calls, audits, signals = [], [], []
    class Transaction:
        def execute(self, statement, params):
            assert "pg_advisory_xact_lock" in str(statement)
    @contextmanager
    def begin():
        yield Transaction()
    monkeypatch.setattr(imports, "engine", SimpleNamespace(begin=begin))
    monkeypatch.setattr(imports, "require_platform_permission_from_session", lambda _: SimpleNamespace(user_id="actor"))
    monkeypatch.setattr(imports, "list_all_external_articles", lambda *, conn=None: {"items": [source, *targets]})
    monkeypatch.setattr(imports, "resolve_external_article_identity", lambda conn, ref: {
        "retailer_code": source["retailer_code"], "receipt_text": source["receipt_line_text"],
        "external_article_code": source["receipt_article_number"]})
    monkeypatch.setattr(imports, "materialize_saved_ed2_barcode", lambda conn, **kw: calls.append(("link", kw)) or {
        "status": "confirmed", "global_product_id": "product", "catalog_product_created": False})
    monkeypatch.setattr(matcher, "manually_match_confirmed_receipt", lambda conn, **kw: calls.append(("match", kw)) or {
        "linked": 1, "catalog_product_id": "product"})
    monkeypatch.setattr(unlinker, "unlink_conflicting_article_links", lambda conn, selected, **kw: calls.append(("unlink", selected)))
    monkeypatch.setattr(imports, "write_authorization_audit", lambda conn, **kw: audits.append(kw))
    monkeypatch.setattr(worker, "signal_receipt_committed", lambda: signals.append(True))
    review = imports.preview_barcode_import(imports.PreviewRequest(csv_text=data))["items"][0]["conflict_review"]
    base = dict(export_format=imports.ENRICHMENT_FORMAT, csv_text=data, lines=[2], confirm_evidence=True)
    def apply(**options):
        return imports.approve_barcode_import(imports.ApproveEnrichmentRequest(**{**base, **options}))
    options = dict(conflict_action="link", conflict_fingerprint=review["fingerprint"], conflict_target_ids=[])
    for changes in ({"lines": [2, 3]}, {"confirm_evidence": False}, {"conflict_fingerprint": "stale"},
                    {"conflict_target_ids": ["not-in-preview"]}, {"confirm_candidate_identity": True}):
        with pytest.raises(HTTPException):
            apply(**{**options, **changes})
    with pytest.raises(HTTPException):
        apply()  # not admitted by ordinary bulk approval
    _superuser(monkeypatch, False)
    with pytest.raises(HTTPException) as error:
        apply(**options)
    assert error.value.status_code == 403 and not calls and not audits and not signals
    _superuser(monkeypatch)
    for target in (targets[0], targets[2]):
        with pytest.raises(HTTPException):
            apply(**{**options, "conflict_action": "match", "conflict_target_ids": [target["id"]]})
    for action, target_ids in (("link", []), ("match", [targets[1]["id"]]), ("unlink", [targets[0]["id"]])):
        result = apply(**{**options, "conflict_action": action, "conflict_target_ids": target_ids})
        assert result["items"][0]["decision"] == action and result["catalog_products_created"] == 0
    assert [kind for kind, _ in calls] == ["link", "match", "unlink"]
    assert calls[0][1]["expected_existing_product_id"] == "product" and calls[0][1]["require_unlinked"]
    assert calls[1][1]["expected_target_product_id"] == "product"
    assert calls[1][1]["expected_target_gtin"] is None
    assert [target["id"] for target in calls[2][1]] == [targets[0]["id"]]
    assert all(audit["old_value"]["proof"]["Bewijsstatus"] == "conflict" for audit in audits)
    assert len(signals) == 2  # deliberate unlink never triggers automatic recognition


def test_sale_package_csv_proposal_is_explicit_not_purchase_quantity():
    item = _item(identity_status="not_identified", quantity_label="2 stuk")
    row = {key: "" for key in imports.ENRICHMENT_HEADERS}
    row.update({"Exportformaat": imports.ENRICHMENT_FORMAT, **imports._enrichment_snapshot(item)})
    row.update(_exact_proposal(Verpakking="6-pack"))
    index = {imports._key("ah", item["receipt_line_text"], item["receipt_article_number"]): [item]}
    legacy = imports._preview_enrichment_rows([row], index)["items"][0]
    assert legacy["purchase_quantity"] == "2 stuk"
    assert legacy["sale_package"]["state"] == "candidate"
    assert legacy["sale_package"]["total"] is None
    row.update({"Aantal per verpakking": "6", "Inhoud per stuk": "330", "Inhoudseenheid": "ml"})
    preview = imports._preview_enrichment_rows([row], index)["items"][0]
    assert preview["status"] == "klaar"
    assert preview["sale_package"]["state"] == "explicit"
    assert preview["sale_package"]["total"] == "1980"
    row["Aantal per verpakking"] = "12"
    wrong = imports._preview_enrichment_rows([row], index)["items"][0]
    assert wrong["issue"]["code"] == "package_conflict"
    assert wrong["status"] == "geblokkeerd"


@pytest.mark.parametrize("count,unit_amount,unit,expected", [(6, "30", "cl", "1800"), (12, "250", "g", "3000")])
def test_component_pack_conflict_is_reviewable_without_catalog_owner(monkeypatch, count, unit_amount, unit, expected):
    item = _item(identity_status="not_identified", quantity_label="1")
    row = {key: "" for key in imports.ENRICHMENT_HEADERS}
    row.update({"Exportformaat": imports.ENRICHMENT_FORMAT, **imports._enrichment_snapshot(item)})
    row.update(_exact_proposal(Bewijsstatus="conflict", Verpakking=f"{count}-pack",
        **{"Voorgestelde barcode": "", "Onderbouwing":
           f"Winkelartikel 12345; 04006381333931 is de consumenten-EAN van een fles, {unit_amount} {unit}: https://example.test/los."}))
    index = {imports._key("ah", item["receipt_line_text"], item["receipt_article_number"]): [item]}
    monkeypatch.setattr(imports, "_lookup_conflict_owner", lambda *args: (None, False))
    result = imports._preview_enrichment_rows([row], index)
    current = result["items"][0]
    assert result["ready"] == 0 and current["status"] == "review_only" and not current["gtin"]
    review = current["component_package_review"]
    assert review["component_claim"] and review["can_package"]
    assert review["package"]["units_per_pack"] == count
    assert review["package"]["total"] == expected
    assert current["purchase_quantity"] == "1"
    assert "conflict_review" not in current
    # No package action if the literal evidence mentions multiple credible GTINs.
    row["Onderbouwing"] += " Andere GTIN 8712345678906."
    assert "component_package_review" not in imports._preview_enrichment_rows([row], index)["items"][0]


def test_component_pack_disallows_direct_link_and_match(monkeypatch):
    item, targets, _ = _conflict_fixture()
    monkeypatch.setattr(imports, "_lookup_conflict_owner", _conflict_owner)
    row = {key: "" for key in imports.ENRICHMENT_HEADERS}
    row.update({"Exportformaat": imports.ENRICHMENT_FORMAT, **imports._enrichment_snapshot(item)})
    row.update(_exact_proposal(Bewijsstatus="conflict", Verpakking="6-pack", **{"Voorgestelde barcode": ""}))
    index = {imports._key(i["retailer_code"], i["receipt_line_text"], i["receipt_article_number"]): [i]
             for i in [item, *targets]}
    current = imports._preview_enrichment_rows([row], index)["items"][0]
    assert current["component_package_review"]["can_package"]
    assert not current["component_package_review"]["component_claim"]
    assert not current["conflict_review"]["can_link"]
    assert not current["conflict_review"]["can_match"]
    assert current["conflict_review"]["can_unlink"]


def test_export_context_requires_platform_permission_and_system_superuser(monkeypatch):
    requested = []
    monkeypatch.setattr(imports, "list_shared_article_purchase_context",
                        lambda refs: requested.append(refs) or {"receipt-table-line:1": {"purchase_month": "2026-03"}})
    payload = imports.ArticlePurchaseContextRequest(article_references=["receipt-table-line:1"])
    for superuser, context in [(False, "system"), (True, "regular"), (False, "regular")]:
        monkeypatch.setattr(imports, "require_platform_permission_from_session",
                            lambda permission: SimpleNamespace(is_platform_superuser=superuser, context_type=context))
        with pytest.raises(HTTPException) as err:
            imports.article_purchase_export_context(payload)
        assert err.value.status_code == 403
    assert requested == []
    def denied(permission):
        assert permission == "platform.external_products.view"
        raise HTTPException(status_code=403)
    monkeypatch.setattr(imports, "require_platform_permission_from_session", denied)
    with pytest.raises(HTTPException):
        imports.article_purchase_export_context(payload)
    assert requested == []
    def allowed(permission):
        assert permission == "platform.external_products.view"
        return SimpleNamespace(is_platform_superuser=True, context_type="system")
    monkeypatch.setattr(imports, "require_platform_permission_from_session", allowed)
    assert imports.article_purchase_export_context(payload) == {
        "items": {"receipt-table-line:1": {"purchase_month": "2026-03"}}}
    assert requested == [["receipt-table-line:1"]]
    with pytest.raises(HTTPException) as error:
        imports.article_purchase_export_context(imports.ArticlePurchaseContextRequest(article_references=["x"*161]))
    assert error.value.status_code == 422


def test_research_context_columns_are_optional_and_never_approval_evidence(monkeypatch):
    import csv
    import io
    _superuser(monkeypatch)
    item = _item(retailer_code="lidl", receipt_article_number="0001234", identity_status="not_identified")
    monkeypatch.setattr(imports, "list_all_external_articles", lambda: {"items": [item]})
    monkeypatch.setattr(imports, "save_ed2_manual_barcode", lambda *a: pytest.fail("unexpected write"))
    original = _enrichment_csv(item, **_external_proposal())
    baseline = imports.preview_barcode_import(imports.PreviewRequest(csv_text=original))
    reader = csv.DictReader(io.StringIO(original), delimiter=";")
    fields = {"Aankoopdatum (maand)": "2026-03", "Prijs per verkoopeenheid (EUR)": "2.49",
              "Artikelkorting (EUR)": "0.50", "Oorspronkelijke kassabonregel": "UNTRUSTED"}
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=[*reader.fieldnames, *fields], delimiter=";")
    writer.writeheader()
    for row in reader:
        writer.writerow({**row, **fields})
    assert imports.preview_barcode_import(imports.PreviewRequest(csv_text=out.getvalue())) == baseline
