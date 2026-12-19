from __future__ import annotations

from contextvars import ContextVar

from fastapi import HTTPException
from sqlalchemy import text

from app.services.household_product_configuration_service import (
    resolve_household_product_configuration,
)
from app.services.purchase_import_store_identity import read_receipt_batch_retailer
from app.services.receipt_inventory_lifecycle_service import direct_receipt_inventory_pending
from app.services.unpacking_household_object_guard import acquire_purchase_import_processing_lock
from app.services.receipt_stock_review_service import (
    checked_stock_quantity,
    resolve_stock_household_article,
)
from app.services.temporary_consumable_automation_policy import (
    install_temporary_all_articles_consumable_policy,
)

_APPROVE_PATH = "/api/receipts/{receipt_table_id}/approve"
_CREATE_LINE_PATH = "/api/receipts/{receipt_table_id}/lines"



_AUTO_ACTOR = "inhuis-auto-approval"
# A private in-process capability, never derived from HTTP headers or payloads.
# The receipt and exact batch must be re-proven before each processor invocation.
_auto_receipt_batch: ContextVar[tuple[str, str, str] | None] = ContextVar(
    "auto_receipt_batch", default=None,
)


def automatic_receipt_eligibility(row):
    if not row:
        return "receipt_not_available"
    if row.get("approved_at") is not None:
        if row.get("approved_by_user_email") != _AUTO_ACTOR or row.get("parse_status") != "approved":
            return "already_approved_manually"
        if row.get("totals_overridden"):
            return "totals_require_review"
    elif row.get("parse_status") != "parsed":
        return "parser_requires_review"
    if str(row.get("store_name_source") or "").strip().lower() == "user_required":
        return "store_requires_review"
    if str(row.get("purchase_at_source") or "").strip().lower() == "import_default":
        return "purchase_date_requires_review"
    return None


def _automatic_receipt_context(main_module, conn, receipt_id, owner):
    if not owner or owner == "0" or not main_module.get_household_receipt_auto_approve(conn, owner):
        raise HTTPException(status_code=409, detail="disabled")
    row = conn.execute(text("""
        SELECT rt.approved_at, rt.approved_by_user_email, rt.parse_status,
               rt.totals_overridden, rt.store_name_source, rt.purchase_at_source
        FROM receipt_tables rt
        JOIN raw_receipts rr ON rr.id=rt.raw_receipt_id AND rr.household_id=rt.household_id
        WHERE rt.id=:receipt AND rt.household_id=:owner
          AND rt.deleted_at IS NULL AND rr.deleted_at IS NULL
          AND rr.duplicate_of_raw_receipt_id IS NULL
          AND COALESCE(rt.workflow_state,'active')='active'
        FOR UPDATE OF rt
    """), {"receipt": receipt_id, "owner": owner}).mappings().first()
    reason = automatic_receipt_eligibility(row)
    if reason:
        raise HTTPException(status_code=409, detail=reason)
    from .receipt_historical_import_policy import classify_receipt_for_household
    if classify_receipt_for_household(conn, household_id=owner, receipt_table_id=receipt_id) not in {"legacy", "current"}:
        raise HTTPException(status_code=409, detail="historical_or_unverified_date")
    try:
        configuration = resolve_household_product_configuration(conn, owner)
    except LookupError as exc:
        raise HTTPException(status_code=409, detail="configuration_unavailable") from exc
    if not configuration.receipt_processing_enabled:
        raise HTTPException(status_code=409, detail="receipt_processing_disabled")
    return {"email": _AUTO_ACTOR, "display_role": "system"}


def require_receipt_batch_processing_context(main_module, conn, authorization, batch_id, household_id):
    """Only automatic approval may supply this exact server-owned capability."""
    capability = _auto_receipt_batch.get()
    if capability is None:
        return main_module.require_household_context(authorization, household_id)
    owner, receipt_id, expected_batch = capability
    if authorization is not None or owner != household_id or expected_batch != batch_id:
        raise HTTPException(status_code=403, detail="Automatische bonverwerking buiten de toegestane batch")
    context = _automatic_receipt_context(main_module, conn, receipt_id, owner)
    if not should_process_approved_receipt_directly_to_inventory(
            resolve_household_product_configuration(conn, owner)):
        raise HTTPException(status_code=409, detail="Directe voorraadverwerking niet actief")
    if not conn.execute(text("""
        SELECT 1 FROM purchase_import_batches b
        JOIN receipt_tables rt ON rt.household_id=b.household_id
             AND b.source_reference='receipt:' || rt.id
        WHERE b.id=:batch AND b.household_id=:owner AND b.source_type='receipt'
          AND rt.id=:receipt AND rt.approved_at IS NOT NULL
          AND rt.approved_by_user_email=:actor AND rt.parse_status='approved'
          AND COALESCE(rt.totals_overridden,FALSE)=FALSE
    """), {"batch": batch_id, "owner": owner, "receipt": receipt_id, "actor": _AUTO_ACTOR}).first():
        raise HTTPException(status_code=403, detail="Automatische bonbatch niet bevestigd")
    return context


def should_process_approved_receipt_directly_to_inventory(configuration) -> bool:
    if configuration is None:
        return False
    return bool(
        getattr(configuration, "receipt_processing_enabled", False)
        and getattr(configuration, "simple_inventory_enabled", False)
        and not getattr(configuration, "unpacking_enabled", False)
        and str(
            getattr(configuration, "location_tracking_level", "") or ""
        ).strip().lower()
        in {"none", "global"}
    )


def _prepare_receipt_batch_for_direct_inventory(
    main_module,
    conn,
    *,
    batch_id: str,
    household_id: str,
    configuration,
    store_provider_code: str = "",
) -> int:
    normalized_batch_id = str(batch_id or "").strip()
    normalized_household_id = str(household_id or "").strip()
    if not normalized_batch_id or not normalized_household_id:
        raise HTTPException(
            status_code=400,
            detail="Bonbatch of huishouden ontbreekt voor directe voorraadverwerking",
        )

    location_level = str(
        getattr(configuration, "location_tracking_level", "") or ""
    ).strip().lower()
    if location_level not in {"none", "global"}:
        raise HTTPException(
            status_code=409,
            detail="Directe voorraadverwerking vereist geen of alleen globale locaties",
        )

    # Kassa may bypass Uitpakken when location assignment is unavailable.
    # "Direct" is not a physical stock location: ordinary STOCK lines must
    # enter inventory with real NULL/NULL location fields.
    target_location_id = None

    try:
        retailer = read_receipt_batch_retailer(
            conn, household_id=normalized_household_id, batch_id=normalized_batch_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    lines = conn.execute(
        text(
            """
            SELECT pil.id, pil.article_name_raw, pil.matched_household_article_id,
                   pil.matched_global_product_id, pil.external_article_code, pil.brand_raw,
                   pil.quantity_raw, pil.unit_raw, pil.processing_status, pil.processed_event_id,
                   pil.article_override_mode, booked.id AS booked_event_id,
                   rtl.id AS receipt_line_id, rtl.matched_article_id AS receipt_article_id,
                   rtl.matched_global_product_id AS receipt_global_product_id,
                   rtl.external_article_code AS receipt_sku, rtl.barcode AS receipt_barcode,
                   rtl.line_role AS receipt_line_role, rtl.inventory_eligible AS receipt_inventory_eligible
            FROM purchase_import_lines pil
            JOIN purchase_import_batches b ON b.id = pil.batch_id
            LEFT JOIN inventory_events booked ON booked.id = pil.processed_event_id
                                             AND booked.household_id = b.household_id
                                             AND booked.event_type = 'purchase'
            LEFT JOIN receipt_tables rt ON b.source_reference = 'receipt:' || rt.id
                                       AND rt.household_id = b.household_id
                                       AND rt.deleted_at IS NULL
            LEFT JOIN receipt_table_lines rtl ON rtl.receipt_table_id = rt.id
                                             AND pil.external_line_ref = 'receipt-line:' || rtl.id
                                             AND COALESCE(rtl.is_deleted, FALSE) = FALSE
            WHERE pil.batch_id = :batch_id AND b.household_id = :household_id
            ORDER BY COALESCE(pil.ui_sort_order, 999999), pil.created_at ASC, pil.id ASC
            """
        ),
        {"batch_id": normalized_batch_id, "household_id": normalized_household_id},
    ).mappings().all()

    prepared_count = 0
    transaction_receipt_identities = {}
    for line in lines:
        line_id = str(line.get("id") or "").strip()
        if not line_id:
            continue

        # A retry must never replace a previously booked identity or event.
        if line.get("processing_status") == "processed" or line.get("processed_event_id"):
            if not (line.get("processing_status") == "processed"
                    and line.get("processed_event_id") and line.get("booked_event_id")):
                raise HTTPException(
                    status_code=409,
                    detail=f"Eerdere aankoopboeking voor '{line.get('article_name_raw') or ''}' is niet eenduidig. Deze poging boekt niets dubbel.",
                )
            prepared_count += 1
            continue

        line = dict(line)
        article_name = str(line.get("article_name_raw") or "").strip()
        if retailer:
            if (not line.get("receipt_line_id") or line.get("receipt_line_role") != "product"
                    or not line.get("receipt_inventory_eligible")
                    or str(line.get("receipt_sku") or "").strip()
                       != str(line.get("external_article_code") or "").strip()):
                raise HTTPException(
                    status_code=409,
                    detail=f"De oorspronkelijke voorraadregel van '{article_name}' kan niet worden bevestigd.",
                )
            # Generic Uitpakken name-memory is not retailer/SKU evidence.
            # Only a persisted manual choice or the original receipt link is
            # authoritative. Re-evaluate automatic prefill through the SSOT.
            override = str(line.get("article_override_mode") or "auto")
            if override == "auto":
                # Persisted automatic links are observations, not proof of
                # a distinct retailer tuple or confirmed Catalogus identity.
                # Reuse only through the central exact source resolver.
                line["matched_household_article_id"] = None
                line["matched_global_product_id"] = None
            elif override == "cleared":
                raise HTTPException(
                    status_code=409,
                    detail=f"De artikelkeuze voor '{article_name}' is gewist. Controleer deze keuze.",
                )
            line["barcode"] = line.get("receipt_barcode")

        if checked_stock_quantity(line.get("quantity_raw"), line.get("unit_raw")) <= 0:
            raise HTTPException(
                status_code=409,
                detail=f"Kassabonartikel '{article_name}' heeft geen betrouwbare hoeveelheid. Controleer de hoeveelheid in Kassa.",
            )
        article_id = resolve_stock_household_article(
            conn,
            main_module=main_module,
            household_id=normalized_household_id,
            line=line,
            store_provider_code=retailer or store_provider_code,
            allow_new_receipt_article=True,
            transaction_receipt_identities=transaction_receipt_identities,
        )
        if not article_id:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Kassabonartikel '{article_name}' kan niet met zekerheid aan Mijn artikel worden "
                    "gekoppeld. Controleer de artikelkoppeling in Kassa; deze poging heeft geen voorraad geboekt."
                ),
            )

        conn.execute(
            text(
                """
                UPDATE purchase_import_lines
                SET matched_household_article_id = :article_id,
                    suggested_household_article_id = :article_id,
                    match_status = 'matched',
                    review_decision = 'selected',
                    target_location_id = :target_location_id,
                    suggested_location_id = NULL,
                    location_override_mode = 'cleared',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :line_id
                  AND batch_id = :batch_id
                """
            ),
            {
                "article_id": str(article_id),
                "target_location_id": target_location_id,
                "line_id": line_id,
                "batch_id": normalized_batch_id,
            },
        )
        if retailer:
            # Persist the resolved household identity on the original receipt
            # line: the same historical SKU proof reader can reuse it later.
            # No catalog identity is invented or overwritten here.
            conn.execute(text("""
                UPDATE receipt_table_lines
                SET matched_article_id = :article_id,
                    article_match_status = 'matched',
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :receipt_line_id
                  AND receipt_table_id IN (
                      SELECT rt.id FROM receipt_tables rt
                      JOIN purchase_import_batches b
                        ON b.source_reference = 'receipt:' || rt.id
                       AND b.household_id = rt.household_id
                      WHERE b.id = :batch_id AND b.household_id = :household_id
                  )
                  AND COALESCE(is_deleted, FALSE) = FALSE
            """), {"article_id": str(article_id), "receipt_line_id": line["receipt_line_id"],
                   "batch_id": normalized_batch_id, "household_id": normalized_household_id})
        prepared_count += 1

    main_module.update_batch_status(conn, normalized_batch_id)
    return prepared_count


def _validate_direct_receipt_quantities(main_module, conn, receipt_table_id: str) -> None:
    """Use the shared stock quantity rule before approving a direct receipt.

    This check runs inside a read transaction BEFORE the legacy Kassa approval
    transaction, so an invalid receipt is neither approved nor auto-booked.
    Financial/non-stock lines are skipped using the canonical classifier.
    """
    receipt = conn.execute(
        text("SELECT store_name FROM receipt_tables WHERE id = :id LIMIT 1"),
        {"id": receipt_table_id},
    ).mappings().first()
    if not receipt:
        raise HTTPException(status_code=404, detail="Kassabon niet gevonden")
    lines = conn.execute(text("""
        SELECT * FROM receipt_table_lines
        WHERE receipt_table_id = :receipt_table_id
          AND COALESCE(is_deleted, FALSE) = FALSE
    """), {"receipt_table_id": receipt_table_id}).mappings().all()
    for line in lines:
        semantics = main_module.derive_receipt_line_semantics(
            dict(line), store_name=str(receipt.get("store_name") or ""),
        )
        if not semantics["inventory_eligible"]:
            continue
        quantity = line.get("corrected_quantity")
        unit = line.get("corrected_unit")
        if quantity is None:
            quantity = line.get("quantity")
        if not unit:
            unit = line.get("unit")
        if checked_stock_quantity(quantity, unit) <= 0:
            raise HTTPException(
                status_code=409,
                detail="Een kassabonartikel heeft geen betrouwbare hoeveelheid. Controleer de hoeveelheid in Kassa.",
            )


def _remember_successful_direct_receipt_choices(
    main_module, *, household_id: str, batch_id: str,
) -> None:
    """Persist a Kassa-approved canonical choice using Uitpakken's memory SSOT.

    Only completed stock lines qualify. An existing manually confirmed memory
    entry is not changed, so its preferred location is never discarded.
    """
    with main_module.engine.begin() as conn:
        # Digital receipt identities are persisted on the source line above.
        # Do not train generic, name-only receipt memory from digital SKUs.
        if read_receipt_batch_retailer(conn, household_id=household_id, batch_id=batch_id):
            return
        rows = conn.execute(text("""
            SELECT pil.article_name_raw, pil.brand_raw,
                   pil.matched_household_article_id, sp.code AS store_provider_code
            FROM purchase_import_lines pil
            JOIN purchase_import_batches pib ON pib.id = pil.batch_id
            JOIN store_providers sp ON sp.id = pib.store_provider_id
            WHERE pil.batch_id = :batch_id
              AND pib.household_id = :household_id
              AND pil.processing_status = 'processed'
              AND pil.matched_household_article_id IS NOT NULL
        """), {"batch_id": batch_id, "household_id": household_id}).mappings().all()
        for row in rows:
            key = main_module.normalize_store_memory_key(
                row["article_name_raw"], row["brand_raw"],
            )
            existing = conn.execute(text("""
                SELECT 1 FROM store_import_memory
                WHERE household_id = :household_id
                  AND store_provider_code = :store_provider_code
                  AND normalized_key = :normalized_key
                LIMIT 1
            """), {
                "household_id": household_id,
                "store_provider_code": row["store_provider_code"],
                "normalized_key": key,
            }).first()
            if existing:
                continue
            main_module.remember_store_import_choice(
                conn,
                household_id,
                str(row["store_provider_code"]),
                str(row["article_name_raw"] or ""),
                row["brand_raw"],
                str(row["matched_household_article_id"]),
                None,
            )


def _manual_receipt_line_id(result, article_name: str) -> str | None:
    normalized_name = " ".join(str(article_name or "").strip().split()).casefold()
    candidates = []
    for line in (result or {}).get("lines") or []:
        if bool(line.get("is_deleted")):
            continue
        display_name = " ".join(
            str(
                line.get("display_label")
                or line.get("corrected_raw_label")
                or line.get("raw_label")
                or ""
            ).strip().split()
        ).casefold()
        if display_name != normalized_name:
            continue
        candidates.append(line)
    if not candidates:
        return None
    newest = max(
        candidates,
        key=lambda line: (
            int(line.get("line_index") or 0),
            str(line.get("id") or ""),
        ),
    )
    return str(newest.get("id") or "").strip() or None


def _persist_manual_receipt_line_product_semantics(
    main_module,
    *,
    receipt_table_id: str,
    article_name: str,
    authorization: str | None,
    create_result,
):
    line_id = _manual_receipt_line_id(create_result, article_name)
    if not line_id:
        raise HTTPException(
            status_code=500,
            detail="Handmatig toegevoegde bonregel kon niet worden teruggevonden",
        )

    with main_module.engine.begin() as conn:
        main_module.require_receipt_write_context(
            conn,
            receipt_table_id,
            authorization,
        )
        updated = conn.execute(
            text(
                """
                UPDATE receipt_table_lines
                SET line_role = 'product',
                    inventory_eligible = 1,
                    corrected_unit = COALESCE(
                        NULLIF(BTRIM(corrected_unit), ''),
                        NULLIF(BTRIM(unit), ''),
                        'stuk'
                    ),
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = :line_id
                  AND receipt_table_id = :receipt_table_id
                  AND COALESCE(is_deleted, FALSE) = FALSE
                """
            ),
            {
                "line_id": line_id,
                "receipt_table_id": receipt_table_id,
            },
        )
        if int(updated.rowcount or 0) != 1:
            raise HTTPException(
                status_code=500,
                detail="Handmatig toegevoegde bonregel kon niet als voorraadproduct worden vastgelegd",
            )

    return main_module.get_receipt_detail(receipt_table_id, authorization)


def _patch_route(app, path: str, endpoint) -> bool:
    for route in app.routes:
        if (
            getattr(route, "path", None) == path
            and "POST" in (getattr(route, "methods", set()) or set())
        ):
            route.endpoint = endpoint
            if getattr(route, "dependant", None) is not None:
                route.dependant.call = endpoint
            return True
    return False


def install_receipt_direct_inventory_approval_patch(main_module) -> None:
    app = main_module.app
    install_temporary_all_articles_consumable_policy(main_module)
    if getattr(app.state, "receipt_direct_inventory_approval_patch_installed", False):
        return

    original_approve = main_module.approve_receipt_table
    original_create_line = main_module.create_receipt_line

    def create_receipt_line_with_product_semantics(
        receipt_table_id: str,
        payload,
        authorization: str | None = None,
    ):
        result = original_create_line(receipt_table_id, payload, authorization)
        return _persist_manual_receipt_line_product_semantics(
            main_module,
            receipt_table_id=receipt_table_id,
            article_name=getattr(payload, "article_name", ""),
            authorization=authorization,
            create_result=result,
        )

    def approve_receipt_with_destination(
        receipt_table_id: str,
        authorization: str | None,
        *,
        auto_household_id: str | None = None,
        allow_totals_override: bool = True,
    ):
        automatic = auto_household_id is not None
        def authorize(conn):
            if automatic:
                if authorization is not None or allow_totals_override:
                    raise HTTPException(status_code=403, detail="Ongeldige automatische goedkeuring")
                return _automatic_receipt_context(main_module, conn, receipt_table_id, auto_household_id)
            return main_module.require_receipt_write_context(conn, receipt_table_id, authorization)

        def response(destination, **extra):
            if automatic:
                return {"receipt_table_id": receipt_table_id, "approval_destination": destination, **extra}
            refreshed = main_module.get_receipt_detail(receipt_table_id, authorization)
            refreshed.update({"approval_destination": destination, **extra})
            return refreshed
        # A fully processed direct-inventory receipt is already approved. Re-running
        # the legacy receipt-to-batch synchronization is both unnecessary and can
        # disturb the canonical household-article identity established by the first
        # direct processing pass. Treat an identical second approval as a true no-op.
        already_processed_batch = None
        with main_module.engine.begin() as conn:
            receipt_state = conn.execute(
                text(
                    """
                    SELECT household_id, approved_at, approved_by_user_email
                    FROM receipt_tables
                    WHERE id = :receipt_table_id
                    LIMIT 1
                    """
                ),
                {"receipt_table_id": receipt_table_id},
            ).mappings().first()
            if receipt_state and receipt_state.get("approved_at") is not None:
                authorize(conn)
                household_id = str(receipt_state.get("household_id") or "").strip()
                try:
                    configuration = resolve_household_product_configuration(
                        conn,
                        household_id,
                    )
                except LookupError:
                    configuration = None

                if should_process_approved_receipt_directly_to_inventory(configuration):
                    batch = conn.execute(
                        text(
                            """
                            SELECT id, import_status
                            FROM purchase_import_batches
                            WHERE household_id = :household_id
                              AND source_type = 'receipt'
                              AND source_reference = :source_reference
                            ORDER BY created_at DESC, id DESC
                            LIMIT 1
                            """
                        ),
                        {
                            "household_id": household_id,
                            "source_reference": f"receipt:{receipt_table_id}",
                        },
                    ).mappings().first()
                    if batch:
                        line_counts = conn.execute(
                            text(
                                """
                                SELECT COUNT(*) AS total_count,
                                       SUM(
                                           CASE
                                               WHEN pil.processing_status = 'processed' AND booked.id IS NOT NULL THEN 1
                                               ELSE 0
                                           END
                                       ) AS processed_count
                                FROM purchase_import_lines pil
                                LEFT JOIN inventory_events booked ON booked.id = pil.processed_event_id
                                                                 AND booked.household_id = :household_id
                                                                 AND booked.event_type = 'purchase'
                                WHERE pil.batch_id = :batch_id
                                """
                            ),
                            {"batch_id": str(batch["id"]), "household_id": household_id},
                        ).mappings().one()
                        total_count = int(line_counts.get("total_count") or 0)
                        processed_count = int(line_counts.get("processed_count") or 0)
                        if (total_count > 0 and processed_count == total_count
                                and not direct_receipt_inventory_pending(
                                    conn, household_id=household_id, receipt_table_id=receipt_table_id,
                                )):
                            already_processed_batch = {
                                "batch_id": str(batch["id"]),
                                "status": str(batch.get("import_status") or "processed"),
                            }

        if already_processed_batch is not None:
            return response("inventory", inventory_processing={
                "batch_id": already_processed_batch["batch_id"],
                "status": already_processed_batch["status"],
                "processed_count": 0,
                "failed_count": 0,
                "skipped_count": 0,
            })

        # A historic receipt is a source of purchase history, not a stock
        # addition. Approval retains the receipt while bypassing the direct
        # inventory path. The batch-level guard also protects Uitpakken.
        from .receipt_historical_import_policy import classify_receipt_for_household
        history_disposition = "legacy"
        with main_module.engine.begin() as conn:
            authorize(conn)
            owner = conn.execute(text(
                "SELECT household_id FROM receipt_tables WHERE id = :id LIMIT 1"
            ), {"id": receipt_table_id}).scalar_one_or_none()
            if owner:
                history_disposition = classify_receipt_for_household(
                    conn, household_id=str(owner), receipt_table_id=receipt_table_id,
                )
        if history_disposition == "historical":
            original_approve(receipt_table_id, authorization)
            retained = main_module.get_receipt_detail(receipt_table_id, authorization)
            retained["approval_destination"] = "history"
            return retained
        if history_disposition == "review_required":
            raise HTTPException(
                status_code=409,
                detail="Controleer eerst de aankoopdatum van deze kassabon voordat deze naar voorraad gaat.",
            )

        # The approval and canonical identity preparation are one transaction.
        # If identity resolution fails on a new receipt, neither its approval
        # nor newly created household articles are committed.
        direct_batch_id = None
        direct_actor = "ui"
        with main_module.engine.begin() as conn:
            context = authorize(conn)
            receipt = conn.execute(text("""
                SELECT id AS receipt_table_id, household_id, approved_at, approved_by_user_email,
                       store_name, store_branch, purchase_at, created_at, currency
                FROM receipt_tables
                WHERE id = :receipt_table_id
                LIMIT 1
                FOR UPDATE
            """), {"receipt_table_id": receipt_table_id}).mappings().first()
            if not receipt:
                raise HTTPException(status_code=404, detail="Bon niet gevonden")

            household_id = str(receipt["household_id"])
            try:
                configuration = resolve_household_product_configuration(conn, household_id)
            except LookupError:
                configuration = None

            if should_process_approved_receipt_directly_to_inventory(configuration):
                _validate_direct_receipt_quantities(main_module, conn, receipt_table_id)
                params = {"household_id": household_id,
                          "source_reference": f"receipt:{receipt_table_id}"}
                batch_sql = text("""
                    SELECT pib.id AS id, sp.code AS store_provider_code,
                           EXISTS (
                               SELECT 1 FROM purchase_import_lines pil
                               WHERE pil.batch_id = pib.id AND pil.processed_event_id IS NOT NULL
                           ) AS has_booked_events
                    FROM purchase_import_batches pib
                    JOIN store_providers sp ON sp.id = pib.store_provider_id
                    WHERE pib.household_id = :household_id
                      AND pib.source_type = 'receipt'
                      AND pib.source_reference = :source_reference
                    ORDER BY pib.created_at DESC, pib.id DESC
                    LIMIT 1
                """)
                batch = conn.execute(batch_sql, params).mappings().first()
                if batch:
                    acquire_purchase_import_processing_lock(
                        conn, "POST", f"/api/purchase-import-batches/{batch['id']}/process",
                    )
                    # Re-read after the same transaction lock used by both processors.
                    batch = conn.execute(batch_sql, params).mappings().first()
                    inconsistent = conn.execute(text("""
                        SELECT 1 FROM purchase_import_lines pil
                        LEFT JOIN inventory_events booked ON booked.id = pil.processed_event_id
                                                         AND booked.household_id = :household_id
                                                         AND booked.event_type = 'purchase'
                        WHERE pil.batch_id = :batch_id
                          AND (pil.processing_status = 'processed' OR pil.processed_event_id IS NOT NULL)
                          AND (COALESCE(pil.processing_status, '') <> 'processed' OR booked.id IS NULL)
                        LIMIT 1
                    """), {"batch_id": str(batch["id"]), "household_id": household_id}).first()
                    if inconsistent:
                        raise HTTPException(status_code=409, detail="Eerdere aankoopboekingen zijn niet eenduidig. Er wordt niets opnieuw geboekt.")
                direct_actor = str(context.get("email") or receipt.get("approved_by_user_email") or "ui").strip()
                # For a partial existing approval, keep already booked rows
                # untouched. With no events, refresh via the canonical approval
                # route (also repairs the unbooked net purchase projection).
                if not (receipt.get("approved_at") and batch and batch.get("has_booked_events")):
                    main_module._approve_receipt_table_in_transaction(
                        conn, receipt_table_id, user_email=direct_actor,
                        allow_totals_override=allow_totals_override,
                    )
                    batch = conn.execute(batch_sql, params).mappings().first()
                else:
                    # Rebuild only outstanding projections from the canonical
                    # receipt header/lines. Previously booked rows stay immutable.
                    main_module.sync_unpack_batch_lines_for_receipt(
                        conn, str(batch["id"]), dict(receipt), refresh_prefill=False,
                    )
                if not batch:
                    raise HTTPException(status_code=500, detail="Goedgekeurde bon heeft geen voorraadbatch gekregen")
                acquire_purchase_import_processing_lock(
                    conn, "POST", f"/api/purchase-import-batches/{batch['id']}/process",
                )

                direct_batch_id = str(batch["id"])
                prepared_count = _prepare_receipt_batch_for_direct_inventory(
                    main_module, conn, batch_id=direct_batch_id,
                    household_id=household_id, configuration=configuration,
                    store_provider_code=str(batch.get("store_provider_code") or ""),
                )
                if prepared_count < 1:
                    if automatic and not conn.execute(text("""
                        SELECT 1 FROM receipt_table_lines
                        WHERE receipt_table_id=:receipt AND COALESCE(is_deleted,FALSE)=FALSE
                          AND line_role='product' AND CAST(inventory_eligible AS INTEGER)=1
                    """), {"receipt": receipt_table_id}).first():
                        return response("financial")
                    raise HTTPException(
                        status_code=400,
                        detail="De goedgekeurde bon bevat geen voorraadregels om te verwerken",
                    )
            elif automatic:
                # The normal approval authority retains the configured
                # Uitpakken destination; no direct stock write.
                if not receipt.get("approved_at"):
                    main_module._approve_receipt_table_in_transaction(
                        conn, receipt_table_id, user_email=_AUTO_ACTOR,
                        allow_totals_override=False,
                    )
                return response("unpacking")

        if direct_batch_id is None:
            result = original_approve(receipt_table_id, authorization)
            result["approval_destination"] = "unpacking"
            return result

        token = (_auto_receipt_batch.set((household_id, receipt_table_id, direct_batch_id))
                 if automatic else None)
        try:
            inventory_processing = main_module.process_purchase_import_batch(
                direct_batch_id,
                main_module.ProcessBatchRequest(
                    processed_by=direct_actor,
                    mode="selected_only",
                ),
                authorization,
            )
        finally:
            if token is not None:
                _auto_receipt_batch.reset(token)
        failed_count = int((inventory_processing or {}).get("failed_count") or 0)
        skipped_count = int((inventory_processing or {}).get("skipped_count") or 0)
        with main_module.engine.connect() as conn:
            outstanding = direct_receipt_inventory_pending(
                conn, household_id=household_id, receipt_table_id=receipt_table_id,
            )
        if failed_count or skipped_count or outstanding:
            raise HTTPException(
                status_code=500,
                detail=(
                    "Bon is goedgekeurd, maar niet alle regels konden direct naar "
                    "Voorraad worden verwerkt. Probeer Goedkeuren opnieuw; reeds "
                    "verwerkte regels worden niet dubbel geboekt."
                ),
            )

        _remember_successful_direct_receipt_choices(
            main_module, household_id=household_id, batch_id=direct_batch_id,
        )
        return response("inventory", inventory_processing={
            "batch_id": inventory_processing.get("batch_id"),
            "status": inventory_processing.get("status"),
            "processed_count": int(inventory_processing.get("processed_count") or 0),
            "failed_count": failed_count,
            "skipped_count": skipped_count,
        })

    def approve_receipt_table_with_direct_inventory(
        receipt_table_id: str,
        authorization: str | None = None,
    ):
        return approve_receipt_with_destination(receipt_table_id, authorization)

    main_module._approve_receipt_with_direct_inventory = approve_receipt_with_destination
    main_module.create_receipt_line = create_receipt_line_with_product_semantics
    main_module.approve_receipt_table = approve_receipt_table_with_direct_inventory

    if not _patch_route(app, _CREATE_LINE_PATH, create_receipt_line_with_product_semantics):
        raise RuntimeError("Receipt create-line-route niet gevonden voor productsemantiekpatch")
    if not _patch_route(app, _APPROVE_PATH, approve_receipt_table_with_direct_inventory):
        raise RuntimeError("Receipt approve-route niet gevonden voor directe voorraadpatch")

    app.state.receipt_direct_inventory_approval_patch_installed = True
