from __future__ import annotations

import sys
import traceback

from app.services import off_search_service as service


def assert_equal(actual, expected, label: str) -> None:
    if actual != expected:
        raise AssertionError(f"{label}: verwacht {expected!r}, ontvangen {actual!r}")


def run_manual_search_contract() -> None:
    original_resolve_receipt_item = service.resolve_receipt_item
    original_query_off = service._query_off_manual_text
    try:
        service.resolve_receipt_item = lambda receipt_item_id: {
            "receipt_item_id": receipt_item_id,
            "receipt_item_type": "purchase_import_line",
            "receipt_item_source_id": "line-1",
            "receipt_line_text": "Jumbo Passata Rust",
            "retailer_code": "Jumbo",
            "quantity_label": "",
        }
        service._query_off_manual_text = lambda query, page_size: (
            [
                {
                    "code": "8718452504435",
                    "product_name": "Tomaten Gezeefd Passata",
                    "brands": "Jumbo",
                    "categories_tags": ["en:tomatoes", "en:tomato-sauces"],
                    "selected_images": {
                        "front": {
                            "display": {
                                "nl": "https://images.openfoodfacts.test/passata-selected.jpg"
                            }
                        }
                    },
                    "image_front_small_url": "https://images.openfoodfacts.test/passata-legacy.jpg",
                },
                {"code": "8718452474356", "product_name": "Basmati rijst", "brands": "Jumbo"},
            ],
            "test_provider",
        )

        result = service.search_off_candidates(
            {
                "receipt_item_id": "purchase-import-line:line-1",
                "query": "Passata",
                "mode": "manual",
                "limit": 10,
            }
        )

        assert_equal(result["query"], "Passata", "handmatige zoekterm")
        assert_equal(result["mutated"], False, "handmatige zoekactie muteert niet")
        assert_equal(result["creates_external_candidate"], False, "maakt geen externe kandidaat")
        assert_equal(
            [row["product_name"] for row in result["results"]],
            ["Tomaten Gezeefd Passata"],
            "handmatige zoekresultaten",
        )
        assert_equal(
            result["results"][0]["image_url"],
            "https://images.openfoodfacts.test/passata-selected.jpg",
            "OFF zoekresultaat gebruikt selected_images-frontfoto",
        )
        assert_equal(
            result["results"][0]["category_tags"],
            ["en:tomatoes", "en:tomato-sauces"],
            "OFF zoekresultaat bewaart canonieke categorietags",
        )
    finally:
        service.resolve_receipt_item = original_resolve_receipt_item
        service._query_off_manual_text = original_query_off


def run_automatic_search_contract() -> None:
    original_resolve_receipt_item = service.resolve_receipt_item
    original_query_off = service._query_off
    captured = {"queries": []}

    try:
        service.resolve_receipt_item = lambda receipt_item_id: {
            "receipt_item_id": receipt_item_id,
            "receipt_item_type": "purchase_import_line",
            "receipt_item_source_id": "line-1",
            "receipt_line_text": "Jumbo Passata Rust",
            "retailer_code": "Jumbo",
            "quantity_label": "",
        }

        def fake_query(query, page_size, **kwargs):
            captured["query"] = query
            captured["queries"].append(query)
            return [], "test_provider"

        service._query_off = fake_query

        result = service.search_off_candidates(
            {
                "receipt_item_id": "purchase-import-line:line-1",
                "mode": "automatic",
            }
        )

        assert_equal(captured.get("query"), "passata", "automatische providerzoekterm gebruikt essentieel producttoken")
        assert_equal(captured["queries"], ["jumbo passata rust", "passata rust", "passata jumbo", "passata"],
                     "bestaande huismerkzoekterm wordt gevolgd door ruimere suggestiezoektermen")
        assert_equal(result["query"], "jumbo passata rust", "automatische gerapporteerde zoekterm behoudt huismerkevidence")
        assert_equal(result["results"], [], "automatische lege resultaatset")
        assert_equal(result["mutated"], False, "automatische zoekactie muteert niet")

        def broader_query(query, page_size, **kwargs):
            if query == "jumbo passata rust":
                return [], "test_provider"
            return [{"code": "8718452504435", "product_name": "Passata", "brands": "Jumbo"}], "test_provider"

        service._query_off = broader_query
        suggestions = service.search_off_candidates({
            "receipt_item_id": "purchase-import-line:line-1", "mode": "automatic", "limit": 20,
        })
        assert_equal([row["gtin"] for row in suggestions["results"]], ["8718452504435"],
                     "geen exacte eerste hit levert bestaande ruimere OFF-suggestie op")
        assert_equal(suggestions["results"][0]["automatic_evidence"]["matched_queries"],
                     ["passata rust", "passata jumbo", "passata"], "suggestie behoudt bewijs van ruimere zoekvarianten")
        for flag in ("mutated", "creates_global_product", "creates_household_article",
                     "creates_inventory_event", "creates_external_candidate"):
            assert_equal(suggestions[flag], False, f"suggesties zoeken zonder {flag}")
    finally:
        service.resolve_receipt_item = original_resolve_receipt_item
        service._query_off = original_query_off




def run_exact_gtin_image_contract() -> None:
    original_urlopen = service.urllib.request.urlopen

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            return service.json.dumps({
                "status": 1,
                "product": {
                    "code": "8718452504435",
                    "product_name": "Tomaten Gezeefd Passata",
                    "brands": "Jumbo",
                    "categories_tags": ["en:tomatoes", "en:tomato-sauces"],
                    "selected_images": {
                        "front": {
                            "display": {
                                "en": "https://images.openfoodfacts.test/passata-selected-full.jpg"
                            }
                        }
                    },
                    "image_front_url": "https://images.openfoodfacts.test/passata-legacy-full.jpg",
                },
            }).encode("utf-8")

    try:
        service.urllib.request.urlopen = lambda *args, **kwargs: FakeResponse()
        result = service.lookup_off_product_by_gtin("8718452504435")
        assert_equal(result["status"], "found", "exacte GTIN status")
        assert_equal(
            result["product"]["image_url"],
            "https://images.openfoodfacts.test/passata-selected-full.jpg",
            "exacte GTIN lookup gebruikt selected_images-frontfoto",
        )
        assert_equal(
            result["product"]["category_tags"],
            ["en:tomatoes", "en:tomato-sauces"],
            "exacte GTIN lookup bewaart canonieke categorietags",
        )
    finally:
        service.urllib.request.urlopen = original_urlopen

def run_waldkorn_manual_text_search_contract() -> None:
    """The second OFF provider must be consulted even if the first has hits."""
    original_primary = service._query_search_a_licious
    original_fallback = service._query_legacy_cgi
    calls = []

    def primary(query, page_size):
        calls.append(("primary", query))
        return [{"code": "8712345678901", "product_name": "Andere melk"}], "search_a_licious"

    def fallback(query, page_size):
        calls.append(("fallback", query))
        return [{
            "code": "8719587106174",
            "product_name": "Waldkorn The Original Volkoren",
            "brands": "Albert Heijn",
            "quantity": "309 g",
        }], "legacy_cgi"

    try:
        service._query_search_a_licious = primary
        service._query_legacy_cgi = fallback
        item = {
            "receipt_item_id": "receipt-table-line:waldk-half",
            "receipt_line_text": "WALDK HALF",
            "retailer_code": "Albert Heijn",
            "quantity_label": "",
        }
        result = service.search_off_candidates_for_item(
            {"mode": "manual", "query": "Waldkorn", "limit": 7}, item,
        )
        assert_equal(calls, [
            ("primary", "Waldkorn"), ("fallback", "Waldkorn"),
        ], "raadpleeg beide OFF-zoekdiensten")
        assert_equal(result["result_count"], 1, "Waldkorn verschijnt bij tekstzoeken")
        assert_equal(result["results"][0]["gtin"], "8719587106174",
                     "originele OFF-productcode blijft behouden")
        from app.services.off_manual_search_proof import verify_manual_off_proof
        verified = verify_manual_off_proof(
            result["results"][0]["selection_proof"],
            receipt_item_id=item["receipt_item_id"],
            gtin="8719587106174",
        )
        assert_equal(verified["gtin"], "8719587106174",
                     "tekstkandidaat heeft geldig koppelbewijs")
    finally:
        service._query_search_a_licious = original_primary
        service._query_legacy_cgi = original_fallback


def run_zero_padded_gtin_search_contract() -> None:
    """WALDK HALF: bon GTIN-14 08719587106174, OFF EAN-13 8719587106174."""
    original_urlopen = service.urllib.request.urlopen
    requests = []

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def read(self):
            return service.json.dumps({
                "status": 1,
                "product": {
                    "code": "8719587106174",
                    "product_name": "Waldkorn The Original Volkoren",
                    "brands": "Albert Heijn",
                    "quantity": "309 g",
                },
            }).encode("utf-8")

    def fake_urlopen(request, **kwargs):
        requests.append(request.full_url)
        return FakeResponse()

    try:
        service.urllib.request.urlopen = fake_urlopen
        padded = "08719587106174"
        canonical = "8719587106174"
        item = {
            "receipt_item_id": "receipt-table-line:waldk-half",
            "receipt_line_text": "WALDK HALF",
            "retailer_code": "Albert Heijn",
            "quantity_label": "309 gram",
        }
        result = service.search_off_candidates_for_item({
            "mode": "manual", "gtin": padded, "limit": 10,
        }, item)
        assert_equal(len(requests), 1, "een exacte OFF-opvraag")
        if "/8719587106174.json" not in requests[0]:
            raise AssertionError("OFF moet met de canonieke EAN-13 worden bevraagd")
        assert_equal(result["result_count"], 1, "gepadded GTIN vindt het OFF-product")
        candidate = result["results"][0]
        assert_equal(candidate["gtin"], canonical, "koppelbewijs gebruikt bevestigde EAN-13")
        from app.services.off_manual_search_proof import verify_manual_off_proof
        verified = verify_manual_off_proof(
            candidate["selection_proof"],
            receipt_item_id=item["receipt_item_id"], gtin=canonical,
        )
        assert_equal(verified["gtin"], canonical, "ondertekend zoekbewijs is canoniek")
        try:
            verify_manual_off_proof(
                candidate["selection_proof"],
                receipt_item_id=item["receipt_item_id"], gtin=padded,
            )
        except ValueError:
            pass
        else:
            raise AssertionError("een gewijzigde GTIN mag het zoekbewijs niet hergebruiken")
    finally:
        service.urllib.request.urlopen = original_urlopen


def run_bounded_automatic_fallback_and_valid_gtin_contract() -> None:
    primary, fallback = service._query_search_a_licious, service._query_legacy_cgi
    calls = []
    code = "4006381333931"
    item = {"receipt_item_id": "receipt-table-line:synthetic",
            "receipt_line_text": "Melk", "retailer_code": "jumbo",
            "quantity_label": "2 stuks"}
    try:
        def first(query, size):
            calls.append(("first", query))
            return [{"code": "12345678", "product_name": "Melk"},
                    {"code": "8718452504435", "product_name": "Koekjes"}], "primary"

        def second(query, size):
            calls.append(("second", query))
            return [{"code": code, "product_name": "Melk"},
                    {"code": "0" + code, "product_name": "Melk"}], "fallback"

        service._query_search_a_licious, service._query_legacy_cgi = first, second
        response = service.search_off_candidates_for_item({"mode": "automatic", "limit": 1}, item)
        assert_equal([r["gtin"] for r in response["results"]], [code],
                     "ongeldige en dubbele GTIN verdringen juiste kandidaat niet")
        assert any(p == "second" for p, _ in calls)
        evidence = response["results"][0]["automatic_evidence"]
        assert_equal(evidence["query_hits"], len(set(evidence["matched_queries"])),
                     "dezelfde GTIN telt slechts eenmaal per query")
        calls.clear()
        service._query_search_a_licious = second
        service._query_legacy_cgi = lambda *a: (calls.append(("unexpected", "")) or [], "fallback")
        result = service.search_off_candidates_for_item({"mode": "automatic", "limit": 1}, item)
        assert_equal(len(result["results"]), 1, "relevante eerste provider volstaat")
        assert not any(p == "unexpected" for p, _ in calls)
        # Manual text search deduplicates before creating signed proof.
        service._query_search_a_licious, service._query_legacy_cgi = first, second
        manual = service.search_off_candidates_for_item({"mode": "manual", "query": "Melk", "limit": 2}, item)
        assert_equal([r["gtin"] for r in manual["results"]], [code], "handmatige lijst ontdubbelt")
        assert manual["results"][0]["selection_proof"]
    finally:
        service._query_search_a_licious, service._query_legacy_cgi = primary, fallback


def run_explicit_package_and_curated_search_contract() -> None:
    def quantity_score(requested, actual):
        return service._score_product(query="melk", retailer_code="", quantity_label=requested,
                                      product={"product_name": "Melk", "quantity": actual})[1]["quantity"]
    assert_equal(quantity_score("Melk 500 ml", "0,5 l"), 1.0, "equivalente inhoud")
    assert_equal(quantity_score("Melk 500 ml", "500 g"), 0.0, "volume versus massa")
    assert_equal(quantity_score("Melk 2 x 250 ml", "500 ml"), 0.0, "multipack versus enkel")
    assert_equal(quantity_score("Melk", "500 ml"), 0.0, "geen aankoophoeveelheid als inhoud")
    assert_equal(quantity_score("Melk 500 ml 250 ml", "500 ml"), 0.0, "ambigu pakket")
    source = {"receipt_line_text": "AH HV MELK", "retailer_code": "AlbertHeijn"}
    variants = service._automatic_query_variants(source)
    assert_equal(variants[0]["query"], "halfvolle melk", "bestaande AH-afkorting als zoekhint")
    assert_equal(service._curated_search_hint(dict(source, retailer_code="lidl")), "",
                 "geen AH-afkorting bij andere winkel")
    variant = variants[0]
    wrong = {"code": "4006381333931", "product_name": "AH Volle melk", "brands": "AH"}
    right = dict(wrong, product_name="AH Halfvolle melk")
    assert_equal(service._automatic_result(source, variant, wrong)[0], None, "expliciete variant verschilt")
    assert service._automatic_result(source, variant, right)[0]
    assert_equal(service._curated_search_hint({"retailer_code": "lidl",
                 "receipt_line_text": "KASTANJE CHAMPIG"}), "kastanjechampignons", "bestaande exacte zoekhint")


def run_automatic_package_conflict_fallback_contract() -> None:
    """An explicit wrong pack size must not terminate bounded automatic search."""
    primary, fallback = service._query_search_a_licious, service._query_legacy_cgi
    item = {"receipt_item_id": "receipt-table-line:synthetic-package",
            "receipt_line_text": "Vanillepudding 1L", "retailer_code": "jumbo",
            "quantity_label": "2 stuks"}
    wrong = {"code": "4006381333931", "product_name": "Vanillepudding",
             "brands": "Jumbo", "quantity": "500 ml"}
    right = {"code": "8718452504435", "product_name": "Vanillepudding",
             "brands": "Jumbo", "quantity": "1000 ml"}
    calls = []
    try:
        def first(query, size):
            calls.append(("first", query))
            return [wrong], "primary"

        def second(query, size):
            calls.append(("second", query))
            return [right], "fallback"

        service._query_search_a_licious, service._query_legacy_cgi = first, second
        response = service.search_off_candidates_for_item({"mode": "automatic", "limit": 1}, item)
        assert_equal([r["gtin"] for r in response["results"]], [right["code"]],
                     "verkeerde expliciete inhoud verdringt passende kandidaat niet")
        assert any(p == "second" for p, _ in calls)
        assert len(calls) <= 2 * len(service._automatic_query_variants(item))
        assert not response["mutated"] and not response["creates_global_product"]
        assert not response["creates_household_article"] and not response["creates_inventory_event"]
        # A manual query/selection remains a review route; no change to its contract.
        manual = service.search_off_candidates_for_item({"mode": "manual", "query": "Vanillepudding", "limit": 2}, item)
        assert_equal({r["gtin"] for r in manual["results"]}, {right["code"], wrong["code"]},
                     "handmatige beoordeling blijft beschikbaar")
        assert all(r["selection_proof"] for r in manual["results"])
    finally:
        service._query_search_a_licious, service._query_legacy_cgi = primary, fallback

    variant = {"kind": "single_core", "query": "vanillepudding"}
    def evaluate(label, quantity, *, title="Vanillepudding", purchase="2 stuks"):
        candidate = dict(right, product_name=title, quantity=quantity)
        return service._automatic_result(dict(item, receipt_line_text=label, quantity_label=purchase), variant, candidate)

    assert evaluate("Vanillepudding 1 l", "1000 ml")[0]
    assert evaluate("Vanillepudding 1 l", "500 ml")[0] is None
    assert evaluate("Vanillepudding 1 l", "", title="Vanillepudding 500 ml")[0] is None
    assert evaluate("Vanillepudding 1 l", "", title="Vanillepudding 1 l")[0]
    assert evaluate("Vanillepudding 1 l", "")[0]  # missing is not contradiction
    assert evaluate("Vanillepudding 1 l", "500 g")[0]  # no assumed volume/mass conversion
    assert evaluate("Vanillepudding 1 l 500 ml", "500 ml")[0]  # ambiguous source
    assert evaluate("Vanillepudding", "500 ml", purchase="1 l")[0]  # not package evidence
    assert evaluate("Vanillepudding 2 x 500 ml", "500 ml")[0]  # ambiguous transaction/multipack
    assert evaluate("Vanillepudding 1 l", "2 x 500 ml")[0]  # no inferred pack equivalence


def run_automatic_single_token_context_contract() -> None:
    """An exact fragment of a multiword receipt is not an exact product name."""
    primary, fallback = service._query_search_a_licious, service._query_legacy_cgi
    item = {"receipt_item_id": "receipt-table-line:synthetic-context",
            "receipt_line_text": "THEEDOEK FESTIVE", "retailer_code": "ah"}
    wrong = {"code": "4006381333931", "product_name": "Festive", "brands": "Other"}
    right = {"code": "8718452504435", "product_name": "Theedoek Festive", "brands": "AH"}
    calls = []
    try:
        def first(query, size):
            calls.append(("first", query))
            return ([wrong] if query.casefold() == "festive" else []), "primary"

        def second(query, size):
            calls.append(("second", query))
            return ([right] if query.casefold() in {"theedoek", "festive"} else []), "fallback"

        service._query_search_a_licious, service._query_legacy_cgi = first, second
        response = service.search_off_candidates_for_item({"mode": "automatic", "limit": 1}, item)
        assert_equal([r["gtin"] for r in response["results"]], [right["code"]],
                     "een exact fragment mag een passende tweede provider niet verdringen")
        assert ("second", "festive") in calls
        assert len(calls) <= 2 * len(service._automatic_query_variants(item))
        assert not response["mutated"] and not response["creates_global_product"]
        assert not response["creates_household_article"] and not response["creates_inventory_event"]
        review = service.search_off_candidates_for_item({"mode": "automatic", "limit": 2}, item)
        assert_equal([r["gtin"] for r in review["results"]], [right["code"], wrong["code"]],
                     "zwakke deelsuggestie blijft beschikbaar zonder de betere kandidaat te verdringen")
        assert review["results"][0]["automatic_rank_score"] > review["results"][1]["automatic_rank_score"]
        assert_equal(review["results"][1]["automatic_evidence"]["source_context_coverage"], .5,
                     "exact zoekfragment dekt slechts de helft van de producttermen")
        assert review["results"][1]["confidence"] == "low"
        manual = service.search_off_candidates_for_item({"mode": "manual", "query": "Festive", "limit": 2}, item)
        assert_equal({r["gtin"] for r in manual["results"]}, {wrong["code"], right["code"]},
                     "handmatig zoeken behoudt zijn eigen zoekterm en beoordeling")
        service._query_legacy_cgi = lambda *_: ([], "fallback")
        weak = service.search_off_candidates_for_item({"mode": "automatic", "limit": 1}, item)
        assert_equal([r["gtin"] for r in weak["results"]], [wrong["code"]],
                     "onvolledige suggestie blijft voor beoordeling als geen betere kandidaat bestaat")
        assert weak["results"][0]["confidence"] == "low"
    finally:
        service._query_search_a_licious, service._query_legacy_cgi = primary, fallback

    def evaluate(label, query, title, *, brand="AH", quantity=""):
        source = dict(item, receipt_line_text=label)
        variant = next(v for v in service._automatic_query_variants(source)
                       if v["kind"] == "single_core" and v["query"] == query)
        candidate = dict(right, product_name=title, brands=brand, quantity=quantity)
        return service._automatic_result(source, variant, candidate)[0]

    assert evaluate("Theedoek Festive", "festive", "Festive", brand="Other")["source_context_coverage"] == .5
    assert evaluate("Theedoek Festive", "theedoek", "Theedoek")["source_context_coverage"] == .5
    assert evaluate("Theedoek Festive", "festive", "Theedoek Festive")
    # Separate product brand, explicit package facts and existing modifiers
    # must not turn a legitimate single-product search into a rejected fragment.
    assert evaluate("Merknaam Pudding", "pudding", "Pudding", brand="Merknaam")["source_context_coverage"] == 1.0
    assert evaluate("Pudding", "pudding", "Pudding").get("source_context_coverage", 1.0) == 1.0
    assert evaluate("Pudding 500 ml", "pudding", "Pudding", quantity="0,5 l").get("source_context_coverage", 1.0) == 1.0
    assert evaluate("Pudding 2 x 250 ml", "pudding", "Pudding", quantity="2 x 250 ml").get("source_context_coverage", 1.0) == 1.0
    assert evaluate("Pudding Naturel", "pudding", "Pudding").get("source_context_coverage", 1.0) == 1.0
    assert evaluate("Pudding Naturel", "pudding", "Pudding Naturel")
    assert evaluate("AH Pudding Bio", "pudding", "Pudding")


def main() -> int:
    checks = [
        ("manual_search_contract", run_manual_search_contract),
        ("automatic_search_contract", run_automatic_search_contract),
        ("exact_gtin_image_contract", run_exact_gtin_image_contract),
        ("zero_padded_gtin_search_contract", run_zero_padded_gtin_search_contract),
        ("waldkorn_manual_text_search_contract", run_waldkorn_manual_text_search_contract),
        ("bounded_automatic_fallback_and_valid_gtin", run_bounded_automatic_fallback_and_valid_gtin_contract),
        ("explicit_package_and_curated_search", run_explicit_package_and_curated_search_contract),
        ("automatic_package_conflict_fallback", run_automatic_package_conflict_fallback_contract),
        ("automatic_single_token_context", run_automatic_single_token_context_contract),
    ]
    failures = []

    for name, check in checks:
        try:
            check()
            print(f"PASS {name}")
        except Exception:
            failures.append(name)
            print(f"FAIL {name}")
            traceback.print_exc()

    print(f"RESULT {len(checks) - len(failures)}/{len(checks)} checks passed")
    if failures:
        print("FAILED_CHECKS " + ", ".join(failures))
        return 1

    print("OFF_SEARCH_SERVICE_CONTRACT_GREEN")
    return 0


if __name__ == "__main__":
    sys.exit(main())
