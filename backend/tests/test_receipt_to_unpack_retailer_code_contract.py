"""Guard against losing retailer article numbers between Kassa and Uitpakken.

This lightweight contract inspects the production synchronization function's
bindings.  An end-to-end database test is still required before Ready.
"""
from __future__ import annotations

import ast
from pathlib import Path


def test_receipt_sync_preserves_retailer_code_in_both_write_paths() -> None:
    module = ast.parse(
        (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(encoding="utf-8")
    )
    function = next(
        node for node in module.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name == "sync_unpack_batch_lines_for_receipt"
    )
    retailer_code_bindings = []
    for node in ast.walk(function):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values):
            if not isinstance(key, ast.Constant) or key.value != "external_article_code":
                continue
            retailer_code_bindings.append(ast.unparse(value))
    assert len(retailer_code_bindings) == 2, retailer_code_bindings
    assert retailer_code_bindings == [
        "line.get('external_article_code')",
        "line.get('external_article_code')",
    ], retailer_code_bindings


def test_article_overview_reads_gtin_only_from_canonical_barcode_column() -> None:
    source = (Path(__file__).resolve().parents[1] / "app" / "services"
              / "external_unlinked_articles_service.py").read_text(encoding="utf-8")
    # The original placeholder used a retailer product code as GTIN. The
    # overview must overwrite it with the independent receipt barcode.
    assert "rtl.barcode AS source_gtin" in source
    assert 'item["gtin"] = str(row["source_gtin"] or "")' in source
    assert 'item["gtin"] = ""' in source


def test_catalog_projection_never_passes_external_article_code_as_gtin() -> None:
    source = (Path(__file__).resolve().parents[1] / "app" / "services"
              / "external_article_ui_projection.py").read_text(encoding="utf-8")
    assert "            external_article_code,\n            *candidate_gtin_values," not in source
    assert 'candidate.get("external_source_product_code")' not in source
    assert 'candidate.get("source_product_code")' not in source


def test_unresolved_receipt_quantity_survives_unpack_projection_without_stock():
    """Execute the actual quantity adapter, without importing application runtime."""
    import math
    from app.services.receipt_weight_party import stock_units_for_receipt

    module = ast.parse(
        (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text(encoding="utf-8")
    )
    sync = next(node for node in module.body
                if isinstance(node, ast.FunctionDef)
                and node.name == "sync_unpack_batch_lines_for_receipt")
    loop = next(node for node in ast.walk(sync) if isinstance(node, ast.For)
                and isinstance(node.target, ast.Tuple)
                and [item.id for item in node.target.elts if isinstance(item, ast.Name)] == ["offset", "line"])
    index = next(i for i, node in enumerate(loop.body)
                 if isinstance(node, ast.Try)
                 and any(isinstance(item, ast.Name) and item.id == "quantity_value"
                         and isinstance(item.ctx, ast.Store) for item in ast.walk(node)))
    adapter = ast.Module(body=loop.body[index:index + 2], type_ignores=[])
    code = compile(adapter, "<production quantity projection>", "exec")
    for raw, expected in [(None, 0), ("", 0), ("invalid", 0),
                          (float("nan"), 0), (float("inf"), 0),
                          (0, 0), (3, 3), (0.122, 0.122)]:
        context = {"line": {"quantity": raw}, "math": math}
        exec(code, context)
        assert context["quantity_value"] == expected
        assert context["line"]["quantity"] is raw
        if expected == 0:
            assert stock_units_for_receipt(context["quantity_value"], "stuk") is None
    assert stock_units_for_receipt(3, "500 g") == 3
    assert stock_units_for_receipt(0.122, "kg") == 1


def test_locationless_catalog_article_creation_does_not_promote_retailer_sku_to_barcode():
    """The locationless route must preserve the SKU/GTIN boundary too."""
    source = (Path(__file__).resolve().parents[1] / "app" / "services"
              / "purchase_import_location_policy_patch.py").read_text(encoding="utf-8")
    module = ast.parse(source)
    processor = next(node for node in module.body if isinstance(node, ast.FunctionDef)
                     and node.name == "_process_locationless_ready_only_batch")
    calls = [
        node for node in ast.walk(processor)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr == "ensure_household_article_for_global_product"
    ]
    assert len(calls) == 1
    barcode = next(kw.value for kw in calls[0].keywords if kw.arg == "barcode")
    assert isinstance(barcode, ast.Constant) and barcode.value is None


def test_paid_purchase_amount_survives_both_stock_processor_selects():
    """Both actual writers must read the persisted net purchase amount."""
    root = Path(__file__).resolve().parents[1] / "app"
    for path, name in [(root / "main.py", "process_purchase_import_batch"),
                       (root / "services/purchase_import_location_policy_patch.py",
                        "_process_locationless_ready_only_batch")]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name)
        selects = [node.value for node in ast.walk(fn) if isinstance(node, ast.Constant)
                   and isinstance(node.value, str) and "SELECT id, external_line_ref" in node.value
                   and "FROM purchase_import_lines" in node.value]
        assert len(selects) == 1
        assert "line_price_raw" in selects[0]


def test_direct_approval_prepares_identity_before_committing():
    """The direct approval/identity preparation share the same transaction."""
    root = Path(__file__).resolve().parents[1] / "app"
    tree = ast.parse((root / "services/receipt_direct_inventory_approval_patch.py").read_text(encoding="utf-8"))
    fn = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
              and node.name == "approve_receipt_table_with_direct_inventory")
    transaction = next(node for node in fn.body if isinstance(node, ast.With)
                       and "_prepare_receipt_batch_for_direct_inventory" in ast.unparse(node))
    assert "main_module._approve_receipt_table_in_transaction" in ast.unparse(transaction)
    assert "main_module.process_purchase_import_batch" not in ast.unparse(transaction)


def test_both_purchase_writers_bind_exact_event_before_stock_replay():
    root = Path(__file__).resolve().parents[1] / "app"
    for path in [root / "main.py", root / "services/purchase_import_location_policy_patch.py"]:
        source = path.read_text(encoding="utf-8")
        assert "event_id=direct_purchase_event_id" in source
        assert "batch_id=batch_id, line_id=str(line_id), event_id=event_id" in source
    canonical = (root / "services/canonical_inventory_identity_service.py").read_text(encoding="utf-8")
    assert "def bind_receipt_purchase_event(" in canonical
    assert "_hydrate_latest_receipt_purchase_event" not in canonical
    assert "pil.id = :line_id" in canonical
    assert "ie.id = :event_id" in canonical


def test_article_detail_and_cadence_scope_use_canonical_article_ids():
    source = (Path(__file__).resolve().parents[1] / "app/main.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {"get_household_product_inventory_rows", "get_household_product_event_rows",
             "compute_household_product_prediction"}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in names:
            sql = " ".join(n.value for n in ast.walk(node)
                           if isinstance(n, ast.Constant) and isinstance(n.value, str))
            assert "IN :article_ids" in sql
            assert "IN :article_names" not in sql
