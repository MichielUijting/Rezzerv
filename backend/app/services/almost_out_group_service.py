"""Read-only household projections for equivalent GPC products.

Grouping never replaces household article identity or writes inventory. Content
is expressed in representative packages, so the existing shopping contract keeps
its meaning. Incomplete central types/content deliberately remain separate products.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
from typing import Any

from sqlalchemy import bindparam, text


from app.services.package_content_service import normalized_total, profile_total


def positive_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def content(value, unit):
    return profile_total(normalized_total(value, unit))


def grouping_key(row, settings=None):
    from app.services.automatic_product_type_service import classify_product_type, package_content
    try:
        facts = json.loads(row.get('facts_json') or '{}')
    except (ValueError, TypeError):
        facts = None
    if not isinstance(facts, dict):
        return ('product', str(row.get('global_product_id') or row['id'])), 1.0
    product = {**facts, 'name': row.get('product_name') or row.get('name') or '',
               'variant': row.get('variant') or facts.get('variant') or '',
               'size_value': row.get('size_value'), 'size_unit': row.get('size_unit')}
    profile = classify_product_type(product, str(row.get('brick_code') or ''))
    size = package_content(product)
    if profile['status'] == 'ready' and size:
        return ('automatic_product_type', profile['key'], profile['label'], size[1]), size[0]
    return ('product', str(row.get('global_product_id') or row['id'])), 1.0



def confirmed_synonym_factors(conn, metadata):
    """Group complete confirmed synonym components with reliable package units.

    Previously only isolated A-B pairs could form a read-only Bijna op group.
    For 3+ connected members a stronger policy now applies: the whole group
    must be present, each product uniquely represented, every member in one
    PO-approved fresh family, and ALL package contents exactly comparable.
    A partial chain, missing package size or non-curated group stays separate.
    No stock, history, household article or Catalogus record is changed.
    """
    by_product = {}
    for row in metadata:
        product_id = str(row.get('global_product_id') or '')
        if product_id:
            by_product.setdefault(product_id, []).append(row)
    if len(by_product) < 2:
        return {}
    product_ids = sorted(by_product)
    # Read the full transitive graph, including edges between *absent*
    # Catalogus members. A single-hop query can miss A-B-C-D when only A/B
    # are in this household, and would approve an incomplete unsafe group.
    neighbors = {}
    frontier = set(product_ids)
    explored = set()
    sql = text("""
        SELECT left_product_id, right_product_id
          FROM article_synonym_links
         WHERE left_product_id IN :ids OR right_product_id IN :ids
    """).bindparams(bindparam('ids', expanding=True))
    while frontier:
        if len(explored) + len(frontier) > 2000:
            return {}  # Bound corrupted or implausibly broad central graphs.
        reached = frontier - explored
        if not reached:
            break
        explored.update(reached)
        new_frontier = set()
        for link in conn.execute(sql, {'ids': sorted(reached)}).mappings().all():
            left = str(link['left_product_id'])
            right = str(link['right_product_id'])
            neighbors.setdefault(left, set()).add(right)
            neighbors.setdefault(right, set()).add(left)
            if left not in explored:
                new_frontier.add(left)
            if right not in explored:
                new_frontier.add(right)
        frontier = new_frontier
    factors = {}
    visited = set()
    for start in product_ids:
        if start in visited or start not in neighbors:
            continue
        component = set()
        frontier = [start]
        while frontier and len(component) <= 200:
            current = frontier.pop()
            if current in component:
                continue
            component.add(current)
            frontier.extend(neighbors.get(current, set()) - component)
        visited.update(component)
        if not 2 <= len(component) <= 200:
            continue
        # A household need not have every confirmed global synonym variant.
        # Verify missing central members instead of rejecting a partial
        # household projection, but do not invent identities or package sizes.
        represented = sorted(component & set(by_product))
        if len(represented) < 2 or any(len(by_product[pid]) != 1 for pid in represented):
            continue
        entries = [by_product[pid][0] for pid in represented]
        if any(str(row.get('product_status') or 'active').lower() != 'active'
               for row in entries):
            continue
        all_members = list(entries)
        missing = sorted(component - set(by_product))
        if missing:
            extras = conn.execute(text("""
                SELECT id AS global_product_id, name AS product_name,
                       variant, size_value, size_unit, status AS product_status
                  FROM global_products WHERE id IN :ids
            """).bindparams(bindparam('ids', expanding=True)),
                {'ids': missing}).mappings().all()
            if len(extras) != len(missing) or {
                str(row['global_product_id']) for row in extras
            } != set(missing):
                continue
            all_members.extend(extras)
        if any(str(row.get('product_status') or 'active').lower() != 'active'
               for row in all_members):
            continue
        sizes = [content(row.get('size_value'), row.get('size_unit'))
                 for row in all_members]
        if not all(sizes) or len({size[1] for size in sizes}) != 1:
            continue
        # Ignore huge or unproven ratios. No implicit piece-to-weight factor.
        quantities = [item[0] for item in sizes]
        if max(quantities) / min(quantities) > 1000:
            continue
        if len(component) > 2:
            from app.services.synonym_product_family_rules import approved_family
            families = {
                approved_family({
                    'name': row.get('product_name') or '',
                    'variant': row.get('variant') or '',
                }) for row in all_members
            }
            if families != {'verse_courgette_v1'}:
                continue
        key = ('confirmed_synonym', ':'.join(sorted(component)),
               'Bevestigde synoniemen', sizes[0][1])
        for row in entries:
            pid = str(row['global_product_id'])
            item_size = content(row.get('size_value'), row.get('size_unit'))
            factors[pid] = (key, item_size[0])
    return factors

def confirmed_component_package_factors(conn, metadata):
    """Read-only exact component relationships; use the existing content conversion."""
    from app.services.catalog_sale_package_service import catalog_package_summary
    groups = {}
    represented = {}
    for row in metadata:
        represented.setdefault(str(row.get("global_product_id") or ""), []).append(row)
        component_id = row.get("sale_package_component_id")
        if component_id:
            groups.setdefault(str(component_id), []).append(row)
    if not groups:
        return {}
    components = conn.execute(text("""
        SELECT id, name, status AS product_status, primary_gtin, size_value, size_unit, sale_package_json
        FROM global_products WHERE id IN :ids
    """).bindparams(bindparam("ids", expanding=True)), {"ids": sorted(groups)}).mappings().all()
    result = {}
    from app.services.barcode_identity_service import strict_receipt_gtin_key
    for component in components:
        component_id = str(component["id"])
        base = catalog_package_summary(component)
        if component["product_status"] != "active" or base["state"] != "confirmed" or base["units_per_pack"] != 1:
            continue
        key_gtin = strict_receipt_gtin_key(component["primary_gtin"])
        base_size = content(base["total"], base["unit"])
        if not key_gtin or not base_size:
            continue
        entries = [*groups[component_id], *represented.get(component_id, [])]
        if len(entries) < 2 or len({row["global_product_id"] for row in entries}) != len(entries):
            continue
        factors = {}
        for row in entries:
            pid = str(row["global_product_id"])
            if row["product_status"] != "active":
                break
            if pid != component_id:
                info = catalog_package_summary(row)
                if (info["state"] != "confirmed" or info.get("component_gtin") != key_gtin
                        or normalized_total(info["amount_per_unit"], info["unit"]) != normalized_total(base["total"], base["unit"])):
                    break
            size = content(row["size_value"], row["size_unit"])
            if not size or size[1] != base_size[1] or size[0] / base_size[0] > 1000:
                break
            factors[pid] = (("confirmed_component_package", component_id, component["name"], size[1]), size[0])
        else:
            result.update(factors)
    return result


def load_groups(conn, household_id, article_rows, settings_by_article):
    ids = [str(row['id']) for row in article_rows]
    if not ids:
        return []
    package_columns = (
        ", to_jsonb(gp)->>'sale_package_component_id' AS sale_package_component_id"
        ", to_jsonb(gp)->>'sale_package_json' AS sale_package_json, gp.primary_gtin"
        if getattr(getattr(conn, 'dialect', None), 'name', '') == 'postgresql' else ""
    )
    metadata = conn.execute(text('''
        SELECT ha.id, ha.global_product_id, gp.size_value, gp.size_unit, gp.name AS product_name, gp.variant, gp.status AS product_status, gb.brick_code, cp.facts_json''' + package_columns + '''
        FROM household_articles ha
        LEFT JOIN global_products gp ON gp.id = ha.global_product_id
        LEFT JOIN global_product_gpc_bricks gb ON gb.global_product_id = gp.id
        LEFT JOIN global_product_consumption_profiles cp ON cp.global_product_id = gp.id
        WHERE ha.household_id = :household_id AND ha.id IN :ids
          AND COALESCE(ha.status, 'active') = 'active'
    ''').bindparams(bindparam('ids', expanding=True)), {'household_id': str(household_id), 'ids': ids}).mappings().all()
    by_id = {str(row['id']): dict(row) for row in metadata}
    synonym_factors = confirmed_synonym_factors(conn, list(by_id.values()))
    component_factors = confirmed_component_package_factors(conn, list(by_id.values()))
    # Keep prior confirmed synonym groups intact. A component group must be
    # eligible in its entirety, never split or double-count an existing group.
    occupied = {value[0] for pid, value in component_factors.items() if pid in synonym_factors}
    synonym_factors.update({pid: factor for pid, factor in component_factors.items() if factor[0] not in occupied})
    # Keep pre-existing automatic product-type groups intact: a new synonym pair
    # must not split an already aggregated three-or-more-member product type.
    baseline = {}
    for article in article_rows:
        article_id = str(article['id'])
        if article_id in by_id:
            baseline[article_id] = grouping_key({**dict(article), **by_id[article_id]}, settings_by_article.get(article_id, {}))
    baseline_counts = {}
    for key, _factor in baseline.values():
        baseline_counts[key] = baseline_counts.get(key, 0) + 1
    # A pair is either eligible as a whole or not at all.
    pair_members = {}
    for article in article_rows:
        article_id = str(article['id'])
        if article_id not in baseline:
            continue
        product_id = str(by_id[article_id].get('global_product_id') or '')
        pair = synonym_factors.get(product_id)
        if pair:
            pair_members.setdefault(pair[0], []).append(article_id)
    disabled_pairs = {
        key for key, members in pair_members.items()
        if any(baseline_counts[baseline[member][0]] > 1 for member in members)
    }
    groups = {}
    for article in sorted(article_rows, key=lambda row: str(row['id'])):
        article_id = str(article['id'])
        if article_id not in by_id:
            continue
        row = {**dict(article), **by_id[article_id]}
        key, factor = synonym_factors.get(str(row.get('global_product_id') or ''), (None, None))
        if key is not None and key in disabled_pairs:
            # Never split an existing automatic group to make a partial pair.
            key = None
        if key is None:
            key, factor = baseline[article_id]
        group = groups.setdefault(key, {'key': key, 'members': [], 'factors': {}})
        group['members'].append(dict(article))
        group['factors'][article_id] = factor
    return list(groups.values())



def should_project_group(group):
    """True only for an established safe grouping or one exact product identity.

    A single Catalogus product may have multiple *household* article records
    from older receipts. Its inventory must be evaluated once, while the
    original member IDs remain intact. An unproven name is never a key.
    """
    kind = group['key'][0]
    if kind in {'automatic_product_type', 'confirmed_synonym', 'confirmed_component_package'}:
        return True
    if kind != 'product' or len(group['members']) < 2:
        return False
    product_ids = {
        str(member.get('global_product_id') or '').strip()
        for member in group['members']
    }
    return len(product_ids) == 1 and '' not in product_ids and group['key'][1] in product_ids


def load_group_projection(conn, household_id, group):
    ids = [str(row['id']) for row in group['members']]
    params = {'household_id': str(household_id), 'ids': ids}
    inventory = conn.execute(text('''
        SELECT i.id, i.household_article_id, i.naam AS article_name,
               i.aantal AS quantity, i.space_id, i.sublocation_id,
               COALESCE(s.naam, '') AS space_name, COALESCE(sl.naam, '') AS sublocation_name
        FROM inventory i
        LEFT JOIN spaces s ON s.id = i.space_id AND s.household_id = :household_id
        LEFT JOIN sublocations sl ON sl.id = i.sublocation_id AND sl.space_id = s.id
        WHERE i.household_id = :household_id AND i.household_article_id IN :ids
          AND COALESCE(i.status, 'active') = 'active'
        ORDER BY i.id
    ''').bindparams(bindparam('ids', expanding=True)), params).mappings().all()
    events = conn.execute(text('''
        SELECT * FROM inventory_events
        WHERE household_id = :household_id AND article_id IN :ids
        ORDER BY created_at, id
    ''').bindparams(bindparam('ids', expanding=True)), params).mappings().all()
    return _project_group_rows(group, inventory, events)


def _project_group_rows(group, inventory, events):
    """Identical representation for one group, regardless of read strategy."""
    ids = [str(row['id']) for row in group['members']]
    representative = group['members'][0]
    package_size = group['factors'][str(representative['id'])]

    def converted(row, id_field):
        result = dict(row)
        factor = group['factors'][str(row[id_field])] / package_size
        result['original_quantity'] = float(row.get('quantity') or 0)
        result['quantity'] = result['original_quantity'] * factor
        result['product_scope_article_ids'] = ids
        result['location_label'] = result.get('location_label') or ' / '.join(filter(None, [result.get('space_name'), result.get('sublocation_name')]))
        return result

    inconsistent = False
    for member_id in ids:
        stock = sum(float(row.get('quantity') or 0) for row in inventory if str(row['household_article_id']) == member_id)
        member_events = [row for row in events if str(row['article_id']) == member_id]
        net = sum(float(row.get('quantity') or 0) for row in member_events)
        if stock < 0 or (member_events and abs(stock - net) > 1e-9):
            inconsistent = True

    return {
        'inventory_rows': [converted(row, 'household_article_id') for row in inventory],
        'event_rows': [converted(row, 'article_id') for row in events],
        'member_article_ids': ids,
        'member_data_inconsistent': inconsistent,
        'aggregation_scope': group['key'][0],
        'aggregation_variant': group['key'][2] if group['key'][0] in {'automatic_product_type', 'confirmed_synonym', 'confirmed_component_package'} else None,
        'aggregation_unit': group['key'][3] if group['key'][0] in {'automatic_product_type', 'confirmed_synonym', 'confirmed_component_package'} else None,
        'representative_package_content': package_size if group['key'][0] in {'automatic_product_type', 'confirmed_synonym', 'confirmed_component_package'} else None,
    }



def load_group_projections(conn, household_id, groups):
    """Read source rows for all eligible safe groups in two household queries.

    Groups and identity factors originate only in load_groups; this function
    cannot infer equivalence. The projection and per-member validation are
    shared verbatim with load_group_projection, including SQL row ordering.
    """
    groups = list(groups)
    if not groups:
        return {}
    ids = sorted({
        str(member['id'])
        for group in groups for member in group['members']
    })
    params = {'household_id': str(household_id), 'ids': ids}
    inventory = conn.execute(text('''
        SELECT i.id, i.household_article_id, i.naam AS article_name,
               i.aantal AS quantity, i.space_id, i.sublocation_id,
               COALESCE(s.naam, '') AS space_name, COALESCE(sl.naam, '') AS sublocation_name
        FROM inventory i
        LEFT JOIN spaces s ON s.id = i.space_id AND s.household_id = :household_id
        LEFT JOIN sublocations sl ON sl.id = i.sublocation_id AND sl.space_id = s.id
        WHERE i.household_id = :household_id AND i.household_article_id IN :ids
          AND COALESCE(i.status, 'active') = 'active'
        ORDER BY i.id
    ''').bindparams(bindparam('ids', expanding=True)), params).mappings().all()
    events = conn.execute(text('''
        SELECT * FROM inventory_events
        WHERE household_id = :household_id AND article_id IN :ids
        ORDER BY created_at, id
    ''').bindparams(bindparam('ids', expanding=True)), params).mappings().all()

    inventory_by_article = {}
    for position, row in enumerate(inventory):
        inventory_by_article.setdefault(str(row['household_article_id']), []).append((position, row))
    events_by_article = {}
    for position, row in enumerate(events):
        events_by_article.setdefault(str(row['article_id']), []).append((position, row))

    def in_original_order(index, member_ids):
        positions = {}
        for article_id in member_ids:
            for position, row in index.get(article_id, ()):
                positions[position] = row
        return [positions[position] for position in sorted(positions)]

    return {
        id(group): _project_group_rows(
            group,
            in_original_order(inventory_by_article, [str(m['id']) for m in group['members']]),
            in_original_order(events_by_article, [str(m['id']) for m in group['members']]),
        )
        for group in groups
    }


def prediction_from_events(events, prediction_days, now=None, *, current_quantity=None, minimum_stock=0):
    """Forecast a stock threshold using observed purchase volume *and current stock*.

    A purchase date is one occasion even if multiple receipt lines were
    accepted that day. The historical replacement rate is an estimate, not a
    claim of measured consumption. When there is insufficient history, fail
    closed and let the existing minimum-stock rule decide.
    """
    days: dict[Any, float] = {}
    now = now or datetime.now(timezone.utc)
    try:
        stock = float(current_quantity)
        minimum = float(minimum_stock)
        horizon = int(prediction_days)
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(number) for number in (stock, minimum)):
        return None
    if stock < 0 or minimum < 0 or horizon <= 0:
        return None

    for event in events:
        if event.get('event_type') not in {'purchase', 'auto_repurchase'}:
            continue
        quantity = positive_number(event.get('quantity'))
        if quantity is None:
            continue
        date = None
        for raw in (event.get('purchase_date'), event.get('created_at')):
            try:
                if isinstance(raw, datetime):
                    date = raw
                elif raw is not None:
                    date = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
                if date is not None:
                    date = date.replace(tzinfo=timezone.utc) if date.tzinfo is None else date.astimezone(timezone.utc)
                    break
            except (ValueError, TypeError):
                date = None
        if date is None or date.date() > now.date():
            continue
        days[date.date()] = days.get(date.date(), 0.0) + quantity

    dates = sorted(days)
    if len(dates) < 2:
        return None
    elapsed = (dates[-1] - dates[0]).days
    if elapsed <= 0:
        return None

    # Exclude the newest purchase because its quantity has not yet been
    # consumed over a following observed interval.
    rate = sum(days[day] for day in dates[:-1]) / elapsed
    if not math.isfinite(rate) or rate <= 0:
        return None
    until = max((stock - minimum) / rate, 0.0)
    projected = stock - rate * horizon
    if not math.isfinite(projected):
        return None
    last = datetime.combine(dates[-1], datetime.min.time(), tzinfo=timezone.utc)
    since = max((now - last).total_seconds() / 86400, 0)
    try:
        predicted_at = now + timedelta(days=until)
    except OverflowError:
        return None
    return {
        'prediction_available': True,
        'prediction_basis': 'stock_adjusted_purchase_rate',
        'prediction_scope': 'automatic_product_type',
        'average_purchase_interval_days': round(elapsed / (len(dates) - 1), 3),
        'average_purchase_quantity': round(sum(days.values()) / len(dates), 3),
        'last_purchase_at': last.isoformat(),
        'days_since_last_purchase': round(since, 3),
        'estimated_consumption_per_day': rate,
        'predicted_quantity_at_horizon': projected,
        'predicted_days_until_depletion': round(until, 3),
        'predicted_depletion_date': predicted_at.date().isoformat(),
        'predicted_depletion_at': predicted_at.isoformat(),
        'prediction_threshold_days': horizon,
        'prediction_triggered': projected <= minimum,
        'purchase_event_count': len(dates),
    }
