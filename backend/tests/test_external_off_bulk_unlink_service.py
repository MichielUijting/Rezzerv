"""ED2 bulk unlink may only deactivate explicitly selected central OFF relations."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from app.services import external_off_bulk_unlink_service as service
from app.services.external_database_route_authorization import required_external_database_permission


def row(article_id, link_id, *, status='linked'):
    return {
        'id': article_id, 'off_link_id': link_id,
        'link_status': status,
    }


def fake_database(monkeypatch, source_rows):
    stored = {value['off_link_id']: 'confirmed' for value in source_rows if value['off_link_id']}
    executed_sql = []

    class Connection:
        def execute(self, statement, params):
            sql = str(statement)
            executed_sql.append(sql)
            assert sql.lstrip().upper().startswith('UPDATE EXTERNAL_ARTICLE_PRODUCT_LINKS')
            link_id = params['link_id']
            if stored.get(link_id) != 'confirmed':
                return SimpleNamespace(rowcount=0)
            stored[link_id] = 'inactive'
            return SimpleNamespace(rowcount=1)

    @contextmanager
    def begin():
        before = dict(stored)
        try:
            yield Connection()
        except Exception:
            stored.clear()
            stored.update(before)
            raise

    def overview(*, conn=None):
        assert conn is not None
        items = [dict(source, off_link_id=source['off_link_id'] if stored.get(source['off_link_id']) == 'confirmed' else '',
                      link_status=source['link_status'] if stored.get(source['off_link_id']) == 'confirmed' else 'unlinked')
                 for source in source_rows]
        return {'items': items}

    monkeypatch.setattr(service, 'engine', SimpleNamespace(begin=begin))
    monkeypatch.setattr(service, 'list_all_external_articles', overview)
    return stored, executed_sql


def test_bulk_unlink_changes_only_selected_off_link_records(monkeypatch):
    stored, sql = fake_database(monkeypatch, [row('receipt-table-line:1', 'off-a'), row('receipt-table-line:2', 'off-b')])
    result = service.unlink_selected_off_article_links([
        {'receipt_item_id': 'receipt-table-line:1', 'link_id': 'off-a'},
        {'receipt_item_id': 'receipt-table-line:2', 'link_id': 'off-b'},
    ])
    assert result['ok'] is True
    assert result['unlinked_articles'] == 2
    assert result['unlinked_links'] == 2
    assert result['mutates_receipt_or_inventory'] is False
    assert stored == {'off-a': 'inactive', 'off-b': 'inactive'}
    assert len(sql) == 2
    assert all('purchase_import_lines' not in query and 'household_articles' not in query
               and 'inventory' not in query for query in sql)
    assert all("confirmed_by = 'external_databases_off_unlinked'" in query for query in sql)


def test_bulk_unlink_rejects_incompatible_and_stale_selections_without_writes(monkeypatch):
    stored, sql = fake_database(monkeypatch, [row('receipt-table-line:1', 'off-a'), row('receipt-table-line:2', '')])
    for selections in (
        [],
        [{'receipt_item_id': 'receipt-table-line:1', 'link_id': 'wrong'}],
        [{'receipt_item_id': 'receipt-table-line:2', 'link_id': 'unknown'}],
        [{'receipt_item_id': 'receipt-table-line:1', 'link_id': 'off-a'}] * 2,
        [{'receipt_item_id': 'receipt-table-line:missing', 'link_id': 'off-a'}],
    ):
        with pytest.raises(ValueError):
            service.unlink_selected_off_article_links(selections)
    assert stored == {'off-a': 'confirmed'}
    assert sql == []


def test_shared_off_link_must_be_completely_selected(monkeypatch):
    stored, sql = fake_database(monkeypatch, [row('receipt-table-line:1', 'off-a'), row('receipt-table-line:2', 'off-a')])
    with pytest.raises(ValueError, match='meer bonartikelen'):
        service.unlink_selected_off_article_links([{'receipt_item_id': 'receipt-table-line:1', 'link_id': 'off-a'}])
    assert stored == {'off-a': 'confirmed'}
    assert sql == []


def test_bulk_unlink_rolls_back_entire_batch_on_stale_link(monkeypatch):
    stored, sql = fake_database(monkeypatch, [row('receipt-table-line:1', 'off-a'), row('receipt-table-line:2', 'off-b')])
    original_overview = service.list_all_external_articles

    def conflicting_overview(*, conn=None):
        result = original_overview(conn=conn)
        # Return the preflight snapshot, then simulate a second actor changing
        # off-b just before SQL updates it.
        if not sql:
            stored['off-b'] = 'inactive'
        return result

    monkeypatch.setattr(service, 'list_all_external_articles', conflicting_overview)
    with pytest.raises(ValueError, match='tussentijds gewijzigd'):
        service.unlink_selected_off_article_links([
            {'receipt_item_id': 'receipt-table-line:1', 'link_id': 'off-a'},
            {'receipt_item_id': 'receipt-table-line:2', 'link_id': 'off-b'},
        ])
    assert stored == {'off-a': 'confirmed', 'off-b': 'confirmed'}


def test_new_write_route_requires_existing_platform_link_permission():
    assert required_external_database_permission(
        'POST', '/api/external-databases/off/unlink-selected'
    ) == 'platform.external_products.link_existing'


def test_conflict_unlink_exact_manual_confirmation_only_and_preserves_catalogus(monkeypatch):
    barcode = '04006381333931'
    target = {'id': 'receipt:1', 'product_id': 'product', 'gtin': barcode,
              'manual_gtin': barcode, 'off_link_id': '', 'barcode_free': False}
    retained = {'id': 'receipt:2', 'retailer_code': 'ah', 'receipt_line_text': 'ANDER ARTIKEL',
                'receipt_article_number': '22222', 'identity_status': 'catalog_linked',
                'link_status': 'linked', 'catalog_product_id': 'product', 'manual_barcode': barcode}
    stored, audit, sql = {'linked': True}, [], []
    manual = {'retailer_code': 'ah', 'gtin': barcode, 'global_product_id': 'product',
              'confirmed_by': 'old-actor', 'confirmed_at': 'confirmed'}
    def overview(*, conn=None):
        linked = stored['linked']
        return {'items': [{'id': target['id'], 'retailer_code': 'ah', 'receipt_line_text': 'TEST ARTIKEL',
            'receipt_article_number': '11111', 'identity_status': 'catalog_linked' if linked else 'not_identified',
            'link_status': 'linked' if linked else 'unlinked', 'catalog_product_id': 'product' if linked else '',
            'identity_catalog_product_id': 'product' if linked else '', 'article_code': barcode if linked else '',
            'manual_barcode': barcode if linked else '', 'off_link_id': ''}, retained]}
    class Connection:
        def execute(self, statement, params):
            query = str(statement)
            sql.append(query)
            if 'pg_advisory_xact_lock' in query:
                return None
            if 'SELECT retailer_code, gtin' in query:
                assert params['code'] == '11111'
                return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: [manual]))
            if 'DELETE FROM ed2_manual_barcodes' in query:
                assert params['code'] == '11111' and params['product'] == 'product'
                stored['linked'] = False
                return SimpleNamespace(rowcount=1)
            pytest.fail('unexpected write')
    monkeypatch.setattr(service, 'list_all_external_articles', overview)
    monkeypatch.setattr(service, 'write_authorization_audit', lambda conn, **kw: audit.append(kw))
    assert service.unlink_conflicting_article_links(Connection(), [target], actor_id='superuser')['unlinked_articles'] == 1
    assert not stored['linked'] and retained['catalog_product_id'] == 'product'
    assert audit[0]['old_value']['gtin'] == barcode
    assert all('DELETE FROM global_products' not in query and 'inventory' not in query for query in sql)
    # A stale repeated decision must fail before another deletion.
    with pytest.raises(ValueError):
        service.unlink_conflicting_article_links(Connection(), [target], actor_id='superuser')
    assert len([query for query in sql if 'DELETE FROM ed2_manual_barcodes' in query]) == 1
