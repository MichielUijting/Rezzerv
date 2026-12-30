from contextlib import nullcontext
from types import SimpleNamespace

from app.services import external_unlinked_articles_service as service
from app.services.external_database_route_authorization import required_external_database_permission


def article_sources(monkeypatch, names, receipts=(), manual_rows=()):
    """Unit-test connection double; database execution belongs to PostgreSQL CI."""
    purchases = [dict(purchase_import_line_id=str(i), external_article_code=code,
                      article_name_raw=name, quantity_raw='1', unit_raw='l',
                      batch_raw_payload='{"store_name":"Lidl"}')
                 for i, (name, code) in enumerate(names)]
    statements = []

    def execute(statement):
        sql = str(statement).strip()
        assert sql.upper().startswith('SELECT'), sql
        statements.append(sql)
        # The production receipt query has source_gtin, even when no barcode
        # is recorded. Keep this test double faithful to that SELECT contract.
        receipt_rows = [{**row, 'source_gtin': row.get('source_gtin', '')}
                        for row in receipts]
        rows = (list(manual_rows) if 'FROM ed2_manual_barcodes' in sql else
                purchases if 'FROM purchase_import_lines' in sql else receipt_rows)
        return SimpleNamespace(mappings=lambda: iter(rows))

    conn = SimpleNamespace(execute=execute)
    monkeypatch.setattr(service, 'engine', SimpleNamespace(connect=lambda: nullcontext(conn)))
    monkeypatch.setattr(service, 'inspect', lambda connection: SimpleNamespace(
        has_table=lambda name: name == "ed2_manual_barcodes" and bool(manual_rows)))
    monkeypatch.setattr(service, 'get_pending_classification_external_article_link', lambda *a, **kw: None)
    return statements



def test_first_page_is_actionable_and_resolves_only_selected_sources(monkeypatch):
    statements = article_sources(monkeypatch, [
        ("Zebra", "Z"), ("Aardappel", "1"), ("Aardappel", "2"),
        ("Boter", "3"), ("Aardappel", "1"), ("Artikel 10", "10"),
        ("Artikel 2", "2"),
    ])
    projections = []
    def project(conn, row):
        code = row["external_article_code"]
        projections.append(code)
        return {
            **row, "central_link_active": code == "1",
            "linked_gtin": "8720326035617" if code == "1" else "",
            "central_external_article_product_link": {
                "id": "link-1", "global_product_id": "catalog-1",
                "global_product_name": "Aardappel",
                "confirmed_by": "external_databases_off_manual_link",
            } if code == "1" else {},
        }
    monkeypatch.setattr(service, "project_central_link_truth", project)
    result = service.list_external_articles_first_preview(limit=2)
    assert result["first_page_ready"] is True
    assert result["all_articles_ready"] is False
    assert result["total"] == 6
    assert [x["receipt_line_text"] for x in result["items"]] == ["Aardappel", "Aardappel"]
    assert {x["receipt_article_number"] for x in result["items"]} == {"1", "2"}
    assert set(projections) == {"1", "2"}
    linked = next(x for x in result["items"] if x["receipt_article_number"] == "1")
    assert linked["link_status"] == "linked"
    assert linked["identity_status"] == "catalog_linked"
    assert linked["article_code"] == "8720326035617"
    assert linked["off_link_id"] == "link-1"
    unlinked = next(x for x in result["items"] if x["receipt_article_number"] == "2")
    assert unlinked["link_status"] == "unlinked"
    assert unlinked["identity_status"] == "not_identified"
    assert "counts" not in result
    assert all(not any(word in query.upper() for word in ("INSERT ", "UPDATE ", "DELETE "))
               for query in statements)


def test_first_page_uses_natural_numeric_article_name_sort():
    rows = [{"receipt_line_text": v} for v in (
        "Artikel 10", "Artikel 2", "Áardappel", "Boter",
    )]
    result = sorted(rows, key=service._first_page_name_sort_key)
    assert [x["receipt_line_text"] for x in result] == [
        "Áardappel", "Artikel 2", "Artikel 10", "Boter",
    ]


def test_first_preview_rejects_invalid_page_sizes():
    for limit in (0, -1, 11, True, None):
        try:
            service.list_external_articles_first_preview(limit=limit)
        except ValueError:
            continue
        raise AssertionError("Ongeldige voorlopige paginagrootte geaccepteerd.")


def test_first_preview_remains_platform_view_guarded():
    assert required_external_database_permission(
        "GET", "/api/external-databases/articles-preview"
    ) == "platform.external_products.view"


def test_complete_read_only_overview_deduplicates_exact_text_and_chain_regardless_of_code(monkeypatch):
    names = [(f'Artikel {i}', str(i)) for i in range(550)]
    names += [('Artikel 0', '0'), ('Artikel 0', 'andere-code')]
    statements = article_sources(monkeypatch, names, [dict(receipt_line_id='receipt-line',
        retailer_code='Lidl', receipt_line_text='Extra artikel', retailer_article_number=None,
        quantity_label='1 stuk')])
    monkeypatch.setattr(service, 'project_central_link_truth', lambda conn, row: row)

    result = service.list_articles_without_catalog_barcode()
    assert len(statements) == 2
    assert result['total'] == 551
    assert len({row['id'] for row in result['items']}) == 551
    assert any(row['receipt_line_text'] == 'Artikel 549' for row in result['items'])
    assert any(row['receipt_line_text'] == 'Extra artikel' for row in result['items'])
    assert all('household_id' not in row and 'price' not in row for row in result['items'])


def test_exact_spelling_and_chain_define_duplicates_not_casefold_or_fuzzy_names(monkeypatch):
    article_sources(monkeypatch, [('Melk', '1'), ('Melk', '2'), ('melk', '3'),
                                 ('Volle melk', '4'), ('Volle  melk', '5'), ('Pate', '6'), ('Paté', '7')],
        [dict(receipt_line_id='ah', retailer_code='Albert Heijn', receipt_line_text='Melk', retailer_article_number='8'),
         dict(receipt_line_id='ah-alias', retailer_code='ah', receipt_line_text='Melk', retailer_article_number='9')])
    monkeypatch.setattr(service, 'project_central_link_truth', lambda conn, row: row)
    result = service.list_articles_without_catalog_barcode()
    assert result['total'] == 7
    assert sum(row['receipt_line_text'] == 'Melk' for row in result['items']) == 2
    assert {row['retailer_code'] for row in result['items']} == {'lidl', 'ah'}


def test_linked_first_code_does_not_hide_unlinked_code_with_same_display_name(monkeypatch):
    article_sources(monkeypatch, [('Melk', 'linked'), ('Melk', 'unlinked')])
    monkeypatch.setattr(service, 'project_central_link_truth', lambda conn, row: {
        **row, 'central_link_active': row['external_article_code'] == 'linked', 'linked_gtin': '8720326035617'})
    result = service.list_articles_without_catalog_barcode()
    assert result['total'] == 1
    assert result['items'][0]['receipt_article_number'] == 'unlinked'


def test_only_active_central_link_with_valid_barcode_is_excluded(monkeypatch):
    article_sources(monkeypatch, [('Exact', ''), ('Generiek', ''), ('Alleen bronbarcode', '8720326035617'), ('Ongeldige barcode', '')])
    states = {
        'Exact': (True, '8720326035617'),
        'Generiek': (True, ''),
        'Alleen bronbarcode': (False, ''),
        'Ongeldige barcode': (True, '8720326035618'),
    }

    def project(conn, row):
        active, gtin = states[row['receipt_line_text']]
        return {**row, 'central_link_active': active, 'linked_gtin': gtin}

    monkeypatch.setattr(service, 'project_central_link_truth', project)
    result = service.list_articles_without_catalog_barcode()
    assert {item['receipt_line_text'] for item in result['items']} == {
        'Generiek', 'Alleen bronbarcode', 'Ongeldige barcode',
    }


def test_verified_catalog_gtin_waiting_for_gpc_is_not_an_unlinked_barcode(monkeypatch):
    article_sources(monkeypatch, [('Achterham BL', '6604471'), ('Onbekend', '42')])
    monkeypatch.setattr(service, 'project_central_link_truth', lambda conn, row: row)
    pending_calls = []

    def pending(conn, **identity):
        pending_calls.append(identity)
        return {'status': 'classification_pending', 'global_product_id': 'catalog-1'} \
            if identity['receipt_text'] == 'Achterham BL' else None

    monkeypatch.setattr(service, 'get_pending_classification_external_article_link', pending)
    result = service.list_articles_without_catalog_barcode()
    assert [item['receipt_line_text'] for item in result['items']] == ['Onbekend']
    assert pending_calls[0]['retailer_code'].lower() == 'lidl'
    assert pending_calls[0]['external_article_code'] == '6604471'


def test_new_overview_requires_existing_platform_read_permission():
    assert required_external_database_permission('GET', '/api/external-databases/unlinked-articles') == 'platform.external_products.view'


def test_all_articles_overview_includes_linked_unlinked_pending_and_generic(monkeypatch):
    article_sources(monkeypatch, [
        ('Melk', 'linked'), ('Melk', 'missing'), ('Kaas', 'pending'),
        ('Bouillon', 'generic'), ('Leeg artikel', 'none'), ('Leeg artikel', 'none'),
    ])

    def project(conn, row):
        code = row['external_article_code']
        return {
            **row, 'central_link_active': code in {'linked', 'generic'},
            'linked_gtin': '8720326035617' if code == 'linked' else '',
            'is_generic_catalog_link': code == 'generic',
        }

    monkeypatch.setattr(service, 'project_central_link_truth', project)
    monkeypatch.setattr(service, 'get_pending_classification_external_article_link',
        lambda conn, **identity: {'primary_gtin': '8718452504435'}
        if identity['external_article_code'] == 'pending' else None)
    payload = service.list_all_external_articles()
    assert payload['total'] == 5
    assert payload['counts'] == {'unlinked': 2, 'classification_pending': 1, 'linked': 2}
    by_code = {item['receipt_article_number']: item for item in payload['items']}
    assert by_code['linked']['article_code'] == '8720326035617'
    assert by_code['missing']['article_code'] == ''
    assert by_code['pending']['article_code'] == '8718452504435'
    assert by_code['pending']['link_status'] == 'classification_pending'
    assert by_code['generic']['link_status'] == 'linked'
    assert by_code['generic']['is_generic_catalog_link'] is True
    assert by_code['generic']['article_code'] == ''
    assert not any('household_id' in item for item in payload['items'])


def test_all_articles_overview_does_not_infer_catalog_code_from_receipt_article_number(monkeypatch):
    article_sources(monkeypatch, [('Melk', '8720326035617')])
    monkeypatch.setattr(service, 'project_central_link_truth', lambda conn, row: row)
    result = service.list_all_external_articles()
    assert result['total'] == 1
    assert result['items'][0]['article_code'] == ''
    assert result['counts']['unlinked'] == 1


def test_all_articles_overview_requires_platform_view_permission():
    assert required_external_database_permission(
        'GET', '/api/external-databases/articles-overview'
    ) == 'platform.external_products.view'


def test_overview_exposes_unlink_identity_only_for_confirmed_off_links(monkeypatch):
    article_sources(monkeypatch, [('OFF gekoppeld', 'a'), ('OFF wacht', 'b'),
                                 ('Generiek', 'c'), ('GTIN fallback', 'd')])

    def projection(conn, source):
        code = source['external_article_code']
        return {**source,
                'central_link_active': code in {'a', 'c', 'd'},
                'central_external_article_product_link': {
                    'id': f'link-{code}',
                    'confirmed_by': 'external_databases_off_manual_link' if code == 'a'
                    else 'external_databases_generic_link' if code == 'c' else '',
                },
                'linked_gtin': '8720326035617'}

    monkeypatch.setattr(service, 'project_central_link_truth', projection)
    monkeypatch.setattr(service, 'get_pending_classification_external_article_link',
                        lambda conn, **identity: {
                            'id': 'link-b', 'confirmed_by': 'external_databases_off_pending_gpc',
                            'global_product_id': 'catalog-b',
                            'primary_gtin': '8718452504435',
                        } if identity['external_article_code'] == 'b' else None)
    rows = {row['receipt_article_number']: row
            for row in service.list_all_external_articles()['items']}
    assert rows['a']['off_link_id'] == 'link-a'
    assert rows['b']['off_link_id'] == 'link-b'
    assert rows['b']['pending_global_product_id'] == 'catalog-b'
    assert all(rows[code]['pending_global_product_id'] == '' for code in ('a', 'c', 'd'))
    assert rows['c']['off_link_id'] == ''
    assert rows['d']['off_link_id'] == ''



def test_saved_albert_heijn_barcode_is_projected_after_reload_as_ah(monkeypatch):
    """The exact reported SIMON LEVELT case: no browser-side retailer alias mismatch."""
    code = '8711138357776'
    article_sources(monkeypatch, [], receipts=[
        dict(receipt_line_id='simon-receipt-id', retailer_code='Albert Heijn',
             receipt_line_text='SIMON LEVELT', retailer_article_number='768682',
             quantity_label='1 stuk'),
    ], manual_rows=[
        dict(retailer_code='albert-heijn', receipt_text_normalized='simon levelt',
             external_article_code='768682', gtin=code),
    ])
    monkeypatch.setattr(service, 'project_central_link_truth', lambda conn, source: source)
    overview = service.list_all_external_articles()
    row = overview['items'][0]
    assert row['id'] == 'receipt-table-line:simon-receipt-id'
    assert row['retailer_code'] == 'ah'
    assert row['article_code'] == ''
    assert row['manual_barcode'] == code
    assert row['link_status'] == 'unlinked'
    assert overview['counts']['unlinked'] == 1


def test_manual_barcode_is_not_cross_linked_between_receipt_codes(monkeypatch):
    code = '8711138357776'
    article_sources(monkeypatch, [], receipts=[
        dict(receipt_line_id='simon-one', retailer_code='Albert Heijn',
             receipt_line_text='SIMON LEVELT', retailer_article_number='768682',
             quantity_label='1 stuk'),
        dict(receipt_line_id='simon-other', retailer_code='Albert Heijn',
             receipt_line_text='SIMON LEVELT', retailer_article_number='different-code',
             quantity_label='1 stuk'),
    ], manual_rows=[
        dict(retailer_code='albert-heijn', receipt_text_normalized='simon levelt',
             external_article_code='768682', gtin=code),
    ])
    monkeypatch.setattr(service, 'project_central_link_truth', lambda conn, source: source)
    overview = service.list_all_external_articles()
    by_article = {row['receipt_article_number']: row for row in overview['items']}
    assert by_article['768682']['manual_barcode'] == code
    assert by_article['different-code']['manual_barcode'] == ''
    assert all(row['link_status'] == 'unlinked' for row in overview['items'])


def test_unlinked_rows_with_no_possible_link_do_not_trigger_n_plus_one_queries(monkeypatch):
    """Most imported receipt rows are unlinked; expensive projection is needless."""
    article_sources(monkeypatch, [('Onbekend', 'winkelcode-42'), ('Melk', '123')])
    monkeypatch.setattr(service, '_central_link_keys', lambda conn: (
        {('lidl', '123')}, set(),
    ))
    resolved = []
    def project(conn, source):
        resolved.append(source['receipt_line_text'])
        return {**source, 'central_link_active': True, 'linked_gtin': ''}
    monkeypatch.setattr(service, 'project_central_link_truth', project)
    pending = []
    monkeypatch.setattr(service, 'get_pending_classification_external_article_link',
                        lambda conn, **kw: pending.append(kw) or None)
    result = service.list_all_external_articles()
    assert result['total'] == 2
    assert resolved == ['Melk']
    assert len(pending) == 0
    assert result['counts'] == {'unlinked': 1, 'classification_pending': 0, 'linked': 1}


def test_read_optimisation_keeps_text_links_ah_aliases_and_gtin_fallbacks():
    keys = ({('ah', '123')}, {('lidl', 'melk 1 l')})
    assert service._requires_central_resolution({
        'retailer_code': 'Albert Heijn', 'external_article_code': '123',
        'receipt_line_text': 'Ander product',
    }, keys)
    assert service._requires_central_resolution({
        'retailer_code': 'Lidl', 'external_article_code': '',
        'receipt_line_text': 'Mélk  1 L',
    }, keys)
    assert service._requires_central_resolution({
        'retailer_code': 'Jumbo', 'external_article_code': '765',
        'receipt_line_text': 'GTIN zonder centrale koppeling',
        'gtin': '8711138357776',
    }, keys)
    assert service._requires_central_resolution({
        'retailer_code': 'Jumbo', 'external_article_code': '765',
        'receipt_line_text': 'Kandidaat met GTIN',
        'candidates': [{'barcode': '8711138357776'}],
    }, keys)
    assert not service._requires_central_resolution({
        'retailer_code': 'Jumbo', 'external_article_code': '765',
        'receipt_line_text': 'Geen match',
    }, keys)
    assert service._requires_central_resolution({'receipt_line_text': 'Legacy'}, None)


def test_central_link_prefetch_reads_only_active_identifiers(monkeypatch):
    seen = []
    class Result:
        def mappings(self):
            return iter([
                {'retailer_code': 'albert-heijn', 'external_article_code': ' 123 ',
                 'receipt_text_normalized': 'Mélk  1 L'},
                {'retailer_code': 'jumbo', 'external_article_code': '',
                 'receipt_text_normalized': 'cacao'},
            ])
    class FakeConnection:
        def execute(self, query):
            seen.append(str(query))
            return Result()
    monkeypatch.setattr(service, 'inspect', lambda conn: type('Inspect', (), {
        'has_table': lambda self, name: name == 'external_article_product_links',
    })())
    result = service._central_link_keys(FakeConnection())
    assert result == ({('ah', '123')}, {('ah', 'melk 1 l'), ('jumbo', 'cacao')})
    assert len(seen) == 1
    assert "status IN ('confirmed', 'classification_pending')" in seen[0]


def test_saved_catalog_status_independent_from_off_and_gpc(monkeypatch):
    """An old barcode is confirmed evidence but not automatically a Catalogus link."""
    article_sources(monkeypatch, [('Courgette groen', '0082346'),
                                 ('Courgette geel', '0082293')])
    monkeypatch.setattr(service, "project_central_link_truth", lambda conn, item: item)
    monkeypatch.setattr(service, "_saved_ed2_catalog_evidence", lambda conn: {
        ("lidl", "courgette groen", "0082346"): {
            "state": "saved_only", "barcode": "2008234600001",
            "catalog_product_id": ""},
        ("lidl", "courgette geel", "0082293"): {
            "state": "catalog_linked", "barcode": "2008234600001",
            "catalog_product_id": "catalog-yellow"},
    })
    products = {row["receipt_line_text"]: row
                for row in service.list_all_external_articles()["items"]}
    assert products["Courgette groen"]["identity_status"] == "saved_only"
    assert products["Courgette groen"]["identity_repairable"]
    assert products["Courgette groen"]["link_status"] == "unlinked"
    assert products["Courgette geel"]["identity_status"] == "catalog_linked"
    assert not products["Courgette geel"]["identity_repairable"]
    assert products["Courgette geel"]["link_status"] == "unlinked"


def test_saved_barcode_reader_is_read_only_and_flags_invalid_codes(monkeypatch):
    evidence = [
        {"retailer_code": "Lidl", "receipt_text_normalized": "courgette groen",
         "external_article_code": "0082346", "gtin": "2008234600002",
         "barcode_scope": None, "global_product_id": None,
         "confirmed_by": None, "confirmed_at": None, "catalog_status": None},
        {"retailer_code": "Jumbo", "receipt_text_normalized": "courgette groen",
         "external_article_code": "0082346", "gtin": "2008234600001",
         "barcode_scope": "restricted", "global_product_id": "deleted-catalog",
         "confirmed_by": "actor", "confirmed_at": "2026-11-12",
         "catalog_status": "deleted"},
    ]
    seen = []
    def execute(sql):
        assert str(sql).strip().upper().startswith("SELECT")
        seen.append(str(sql))
        return SimpleNamespace(mappings=lambda: iter(evidence))
    inspector = SimpleNamespace(
        has_table=lambda _: True,
        get_columns=lambda _: [{"name": key} for key in (
            "retailer_code", "receipt_text_normalized", "external_article_code",
            "gtin", "barcode_scope", "global_product_id", "confirmed_by",
            "confirmed_at")],
    )
    monkeypatch.setattr(service, "inspect", lambda _: inspector)
    states = service._saved_ed2_catalog_evidence(SimpleNamespace(execute=execute))
    assert states[("lidl", "courgette groen", "0082346")]["state"] == "review"
    assert states[("jumbo", "courgette groen", "0082346")]["state"] == "review"
    assert len(seen) == 1



def test_staged_catalog_claim_is_reviewable_not_a_confirmed_receipt_witness(monkeypatch):
    article_sources(monkeypatch, [("Voorbeeld alfa", "00001"),
                                 ("Voorbeeld alf", "00001"),
                                 ("Voorbeeld beta", "00002")])
    def projection(conn, source):
        pending = source["external_article_code"] == "00001"
        return {
            **source, "central_link_active": True,
            "linked_gtin": "8712345678906",
            "central_external_article_product_link": {
                "id": "synthetic-link", "global_product_id": "synthetic-product",
                "status": "classification_pending" if pending else "confirmed",
                "confirmed_by": ("external_databases_off_pending_gpc" if pending
                                 else "synthetic-reviewer"),
            },
        }
    monkeypatch.setattr(service, "project_central_link_truth", projection)
    rows = service.list_all_external_articles()["items"]
    staged = [row for row in rows if row["receipt_article_number"] == "00001"]
    assert len(staged) == 2
    for row in staged:
        assert row["identity_status"] == "review"
        assert row["link_status"] == "classification_pending"
        assert row["pending_global_product_id"] == "synthetic-product"
        assert row["off_link_id"] == "synthetic-link"
        assert row["article_code"] == "8712345678906"
        assert row["workqueue_review_reason"]
        assert not row["automatic_match_review_reason"]
    assert next(row for row in rows if row["receipt_article_number"] == "00002")[
        "identity_status"] == "catalog_linked"


def test_hidden_pending_claim_is_visible_for_review_not_matching(monkeypatch):
    article_sources(monkeypatch, [("Voorbeeld alfa", "00001"),
                                 ("Voorbeeld alf", "00001"),
                                 ("Voorbeeld alfa", "00002")])
    monkeypatch.setattr(service, "project_central_link_truth", lambda conn, row: row)
    monkeypatch.setattr(service, "_pending_review_claims", lambda conn: (
        {("lidl", "voorbeeld alf", "00001"): [{
            "id": "staged-id", "global_product_id": "other-product",
            "global_product_name": "Voorbeeld", "primary_gtin": "",
            "confirmed_by": "external_databases_off_pending_gpc",
        }]}, {("lidl", "00001")}))
    monkeypatch.setattr(service, "_saved_ed2_catalog_evidence", lambda conn: {
        ("lidl", "voorbeeld alfa", "00001"): {
            "state": "catalog_linked", "catalog_product_id": "confirmed-product"}
    })
    rows = service.list_all_external_articles()["items"]
    staged = next(row for row in rows if row["receipt_line_text"] == "Voorbeeld alf")
    assert staged["identity_status"] == "review"
    assert staged["link_status"] == "classification_pending"
    assert staged["off_link_id"] == "staged-id"
    assert not staged["pending_global_product_id"]
    assert not staged["catalog_product_id"]
    assert not staged["identity_catalog_product_id"]
    assert staged["workqueue_review_reason"]
    assert not staged["automatic_match_review_reason"]
    anchor = next(row for row in rows if row["receipt_article_number"] == "00001"
                  and row["receipt_line_text"] == "Voorbeeld alfa")
    assert anchor["identity_status"] == "catalog_linked"
    other = next(row for row in rows if row["receipt_article_number"] == "00002")
    assert other["identity_status"] == "not_identified"


def test_receipt_code_only_projection_does_not_hide_unconfirmed_exact_variant(monkeypatch):
    def receipt(rid, label, number, barcode=""):
        return dict(receipt_line_id=rid, retailer_code="Albert Heijn",
                    receipt_line_text=label, retailer_article_number=number,
                    source_gtin=barcode, quantity_label="1")
    article_sources(monkeypatch, [], receipts=[
        receipt("anchor", "Fruit cake", "00071"),
        receipt("variant", "Fruitcake", "00071"),
        receipt("different", "Boter", "00071"),
        receipt("barcode", "Fruit cake extra", "00072", "8712345678906"),
        receipt("other", "Fruit cake", "00072"),
        receipt("exact", "Fruit cake", "00073"),
    ])
    def projection(conn, source):
        number = source["external_article_code"]
        return {**source, "central_link_active": True, "linked_gtin": "8720326035617",
                "central_external_article_product_link": {
                    "id": "link-" + number, "global_product_id": "p-" + number,
                    "external_article_code": number, "receipt_text_normalized": "fruit cake",
                    "status": "confirmed", "confirmed_by": "external_databases_off_manual_link",
                }}
    monkeypatch.setattr(service, "project_central_link_truth", projection)
    rows = {r["id"]: r for r in service.list_all_external_articles()["items"]}
    anchor = rows["receipt-table-line:anchor"]
    variant = rows["receipt-table-line:variant"]
    different = rows["receipt-table-line:different"]
    barcode = rows["receipt-table-line:barcode"]
    assert anchor["identity_status"] == "catalog_linked"
    assert anchor["off_link_id"] == "link-00071"
    assert variant["identity_status"] == "not_identified" and variant["link_status"] == "unlinked"
    assert variant["same_sku_unconfirmed_tuple"] is True
    assert variant["automatic_match_review_reason"]
    assert not any(variant[key] for key in ("catalog_product_id", "identity_catalog_product_id",
                                           "article_code", "off_link_id"))
    assert different["identity_status"] == "not_identified"
    assert different["same_sku_variant_review_reason"] and not different["automatic_match_review_reason"]
    assert barcode["identity_status"] == "review" and barcode["workqueue_review_reason"]
    assert not barcode["automatic_match_review_reason"]
    assert rows["receipt-table-line:exact"]["identity_status"] == "catalog_linked"
    assert rows["receipt-table-line:other"]["identity_status"] == "catalog_linked"
    from app.services.proven_exact_receipt_name_service import _candidate_plan
    assert not any(item["receipt_item_id"] in {variant["id"], different["id"]}
                   for item in _candidate_plan(list(rows.values()))[0])


def test_exact_saved_family_and_pending_claims_are_not_erased_by_tuple_projection(monkeypatch):
    article_sources(monkeypatch, [], receipts=[
        dict(receipt_line_id="a", retailer_code="ah", receipt_line_text="Ander label",
             retailer_article_number="77", quantity_label="1"),
        dict(receipt_line_id="b", retailer_code="ah", receipt_line_text="Familie label",
             retailer_article_number="78", quantity_label="1"),
        dict(receipt_line_id="c", retailer_code="ah", receipt_line_text="Wachtend label",
             retailer_article_number="79", quantity_label="1"),
    ])
    monkeypatch.setattr(service, "_saved_ed2_catalog_evidence", lambda conn: {
        ("ah", "ander label", "77"): {"state": "catalog_linked", "catalog_product_id": "p"}
    })
    monkeypatch.setattr(service, "_confirmed_barcode_free_family_lookup", lambda conn: {
        ("ah", "familie label", "78"): {"product_id": "p", "product_name": "Test"}
    })
    def project(conn, source):
        number = source["external_article_code"]
        return {**source, "central_link_active": True, "linked_gtin": "",
                "central_external_article_product_link": {
                    "global_product_id": "p", "external_article_code": number,
                    "receipt_text_normalized": "oude naam",
                    "status": "classification_pending" if number == "79" else "confirmed",
                    "confirmed_by": "test",
                }}
    monkeypatch.setattr(service, "project_central_link_truth", project)
    rows = {r["id"]: r for r in service.list_all_external_articles()["items"]}
    assert rows["receipt-table-line:a"]["identity_status"] == "catalog_linked"
    assert rows["receipt-table-line:b"]["identity_status"] == "catalog_linked"
    assert rows["receipt-table-line:c"]["identity_status"] == "review"
    assert all(not row.get("same_sku_unconfirmed_tuple") for row in rows.values())


def test_prefilter_resolves_exact_confirmed_evidence_without_legacy_link(monkeypatch):
    """Confirmed barcode/family tuples must reach the existing central resolver."""
    def source(ref, label, sku, retailer="Albert Heijn"):
        return dict(receipt_item_id=ref, receipt_item_type="receipt_table_line",
                    retailer_code=retailer, receipt_line_text=label,
                    external_article_code=sku, gtin="", quantity_label="1")

    sources = [
        source("confirmed", "Voorbeeld koffie", "00001"),
        source("variant", "Andere koffie", "00001"),
        source("other-code", "Voorbeeld koffie", "00002"),
        source("other-shop", "Voorbeeld koffie", "00001", "Lidl"),
        source("saved-only", "Voorbeeld thee", "00003"),
        source("review", "Voorbeeld cacao", "00004"),
        source("family", "Voorbeeld groente", "00005"),
    ]
    saved = {
        ("ah", "voorbeeld koffie", "00001"): {
            "state": "catalog_linked", "barcode": "8712345678906",
            "catalog_product_id": "catalog-coffee"},
        ("ah", "voorbeeld thee", "00003"): {
            "state": "saved_only", "barcode": "8712345678906",
            "catalog_product_id": ""},
        ("ah", "voorbeeld cacao", "00004"): {
            "state": "review", "barcode": "8712345678900",
            "catalog_product_id": ""},
    }
    monkeypatch.setattr(service, "_manual_ed2_barcode_lookup", lambda conn: {})
    monkeypatch.setattr(service, "_saved_ed2_catalog_evidence", lambda conn: saved)
    monkeypatch.setattr(service, "_confirmed_barcode_free_family_lookup", lambda conn: {
        ("ah", "voorbeeld groente", "00005"): {"product_id": "catalog-family",
                                              "product_name": "Voorbeeld groente"},
        # A family claim must not bypass a conflicting/unverified saved barcode.
        ("ah", "voorbeeld cacao", "00004"): {"product_id": "catalog-other",
                                            "product_name": "Voorbeeld cacao"},
    })
    monkeypatch.setattr(service, "_central_link_keys", lambda conn: (set(), set()))
    monkeypatch.setattr(service, "_pending_review_claims", lambda conn: ({}, set()))
    monkeypatch.setattr(service, "_removed_ed2_keys", lambda conn: set())

    resolved = []

    def project(conn, row):
        ref = row["receipt_item_id"]
        resolved.append(ref)
        assert ref in ("confirmed", "family")
        product = "catalog-coffee" if ref == "confirmed" else "catalog-family"
        return {**row, "central_link_active": True,
                "linked_gtin": "8712345678906" if ref == "confirmed" else "",
                "central_external_article_product_link": {
                    "global_product_id": product, "status": "confirmed",
                    "receipt_text_normalized": row["receipt_line_text"].lower(),
                    "external_article_code": row["external_article_code"],
                    "global_product_name": row["receipt_line_text"],
                    "confirmed_by": "frontteam-authorized",
                }}

    monkeypatch.setattr(service, "project_central_link_truth", project)
    payload = service.list_all_external_articles(conn=SimpleNamespace(), source_rows=sources)
    by_id = {row["id"]: row for row in payload["items"]}
    assert resolved == ["confirmed", "family"]
    assert payload["counts"] == {"linked": 2, "classification_pending": 0, "unlinked": 5}
    assert by_id["confirmed"]["identity_status"] == "catalog_linked"
    assert by_id["confirmed"]["catalog_product_id"] == "catalog-coffee"
    assert by_id["confirmed"]["article_code"] == "8712345678906"
    assert by_id["family"]["catalog_product_id"] == "catalog-family"
    assert by_id["family"]["article_code"] == ""
    assert by_id["family"]["barcode_free_catalog_link"]
    assert not by_id["confirmed"]["off_link_id"]
    assert by_id["saved-only"]["identity_status"] == "saved_only"
    assert by_id["review"]["identity_status"] == "review"
    for ref in ("variant", "other-code", "other-shop", "saved-only", "review"):
        assert by_id[ref]["link_status"] == "unlinked"
        assert not by_id[ref]["catalog_product_id"]



def test_legacy_jumbo_digital_stamp_is_not_a_catalog_source(monkeypatch):
    article_sources(monkeypatch, [], [
        dict(receipt_line_id="stamp", retailer_code="Jumbo",
             receipt_line_text="KOOPZEGEL DIGITAAL", retailer_article_number=None, quantity_label="2 stuk"),
        dict(receipt_line_id="goods", retailer_code="Jumbo",
             receipt_line_text="Koopzegel digitaal map", retailer_article_number=None, quantity_label="1 stuk"),
        dict(receipt_line_id="coded", retailer_code="Jumbo",
             receipt_line_text="KOOPZEGEL DIGITAAL", retailer_article_number="123",
             quantity_label="1 stuk", source_gtin="8712345678906"),
    ])
    monkeypatch.setattr(service, "project_central_link_truth", lambda conn, row: row)
    with service.engine.connect() as conn:
        assert {row["receipt_line_id"] for row in service._source_articles(conn)} == {"goods", "coded"}
    result = service.list_articles_without_catalog_barcode()
    assert result["total"] == 2
