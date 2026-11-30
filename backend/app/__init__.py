"""Compatibility installation for the fully assembled application.

Importing a package, migration, fixture or service must not start background
installers against a partly imported app.main. The application explicitly calls
this ordered sequence after the last route is registered. All actual guards
finish before session middleware and maintenance startup completion.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def _run_installers(installers):
    for name, install in installers:
        log.info("INHUIS_STARTUP_INSTALLER_BEGIN name=%s", name)
        try:
            install()
        except Exception as exc:
            # Never silently start a partially protected application.
            raise RuntimeError(f"Startup-installatie mislukt: {name}") from exc
        log.info("INHUIS_STARTUP_INSTALLER_DONE name=%s", name)


def install_runtime_compatibility_patches(module) -> None:
    """Install the existing compatibility guards on a complete route graph."""
    from .services.receipt_parser_quality_patch import install_parser_quality_patch
    from .services.receipt_ocr_preprocessing_patch import install_receipt_ocr_preprocessing_patch
    from .services.inventory_location_household_patch import install_inventory_location_household_patch
    from .services.unpacking_household_location_patch import install_unpacking_household_location_patch
    from .services.unpacking_household_object_guard import install_unpacking_household_object_guard
    from .services.product_enrichment_write_guard import install_product_enrichment_write_guard
    from .services.receipt_share_import_household_guard import install_receipt_share_import_household_guard
    from .services.receipt_parser_diagnosis_route_cleanup import (
        deduplicate_receipt_parser_diagnosis_routes,
        has_canonical_receipt_parser_diagnosis_routes,
    )
    from .services.receipt_gmail_oauth_household_guard import install_receipt_gmail_oauth_household_guard
    from .services.receipt_resend_webhook_guard import install_receipt_resend_webhook_guard
    from .services.receipt_direct_inventory_approval_patch import install_receipt_direct_inventory_approval_patch

    if getattr(module.app.state, "_inhuis_runtime_compatibility_complete", False):
        return

    def cleanup_diagnosis():
        # The old parser-diagnosis endpoints are no longer mounted by the
        # active application. This is optional legacy duplicate cleanup, not
        # a required startup route. Never mount or remove a sole legacy route.
        if has_canonical_receipt_parser_diagnosis_routes(module.app):
            deduplicate_receipt_parser_diagnosis_routes(module.app)

    # Three optional parser imports in the old polling code no longer exist.
    # Retain the two extant compatibility shims. Inventory wrapping precedes
    # direct receipt approval; cleanup follows complete route registration.
    # Receipt lifecycle reconciliation stays in the canonical session
    # entrypoint, not a second concurrent background installer.
    _run_installers((
        ("parser_quality", lambda: install_parser_quality_patch(module)),
        ("ocr_preprocessing", lambda: install_receipt_ocr_preprocessing_patch(module)),
        ("inventory_location", lambda: install_inventory_location_household_patch(module)),
        ("unpacking_location", lambda: install_unpacking_household_location_patch(module)),
        ("unpacking_guard", lambda: install_unpacking_household_object_guard(module)),
        ("product_write_guard", lambda: install_product_enrichment_write_guard(module)),
        ("share_import_guard", lambda: install_receipt_share_import_household_guard(module)),
        ("diagnosis_cleanup", cleanup_diagnosis),
        ("gmail_guard", lambda: install_receipt_gmail_oauth_household_guard(module)),
        ("resend_guard", lambda: install_receipt_resend_webhook_guard(module)),
        ("direct_inventory_approval", lambda: install_receipt_direct_inventory_approval_patch(module)),
    ))
    module.app.state._inhuis_runtime_compatibility_complete = True
