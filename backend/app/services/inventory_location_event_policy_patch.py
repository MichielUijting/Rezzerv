from __future__ import annotations

from typing import Any, Callable

from fastapi import HTTPException

from app.services.household_product_configuration_service import (
    resolve_household_product_configuration,
)
from app.services.inventory_location_policy_service import (
    LOCATION_NONE,
    resolve_inventory_location,
)
from app.services.purchase_import_location_policy_patch import (
    _processing_household_id,
)


class _PersistedInventoryLocation(dict):
    """Trusted marker for a location copied from an existing inventory row."""


def resolve_event_location_for_active_batch(
    resolved_location: dict[str, Any] | None,
    legacy_require_resolved_location: Callable[[dict[str, Any] | None], dict[str, Any]],
) -> dict[str, Any]:
    """Allow a real NULL/NULL event location only inside a policy-bound batch.

    The purchase-import adapter sets ``_processing_household_id`` only after the
    household product configuration has been resolved. Its target resolver already
    rejects supplied locations for ``location_tracking_level='none'`` and never
    returns a NULL/NULL payload for ``global`` or ``exact``. Therefore an all-NULL
    payload that reaches this boundary while the batch context is active is the
    canonical locationless case; every other call keeps the legacy location guard.
    """

    if not resolved_location:
        return legacy_require_resolved_location(resolved_location)

    household_id = _processing_household_id.get()
    has_explicit_location = bool(
        resolved_location.get("space_id") or resolved_location.get("sublocation_id")
    )
    if household_id and not has_explicit_location:
        return resolved_location
    return legacy_require_resolved_location(resolved_location)


def _canonical_event_location(
    conn,
    household_id: str,
    resolved_location: dict[str, Any] | None,
    *,
    source: str | None = None,
    event_type: str | None = None,
) -> dict[str, Any]:
    candidate = dict(resolved_location or {})
    uses_persisted_row_location = isinstance(
        resolved_location,
        _PersistedInventoryLocation,
    )
    is_manual_existing_row_mutation = (
        uses_persisted_row_location
        and source == "manual_inventory_api"
        and event_type in {"consume", "manual_adjustment"}
    )

    if is_manual_existing_row_mutation:
        try:
            configuration = resolve_household_product_configuration(conn, household_id)
        except LookupError:
            # Legacy households can have real, owned stock rows before a
            # canonical configuration exists. Editing that existing NULL/NULL
            # row does not create a location or accept a caller-supplied one.
            # Keep the legacy guard for every other kind of location/event.
            if not candidate.get("space_id") and not candidate.get("sublocation_id"):
                return {
                    "location_id": None,
                    "space_id": None,
                    "sublocation_id": None,
                    "location_label": "",
                }
            raise
        if configuration.location_tracking_level == LOCATION_NONE:
            # The row may still contain a location from an older household setup.
            # For an explicitly locationless household that persisted location is
            # historical state, not new API input. Resolve the canonical NULL/NULL
            # location without weakening validation of supplied locations.
            return resolve_inventory_location(conn, household_id)
        if not candidate.get("space_id") and not candidate.get("sublocation_id"):
            # A previously stored NULL/NULL stock row remains editable after
            # Wat Inhuis -> Waar Inhuis. Provenance comes from the trusted
            # inventory-row adapter, not a new user-supplied location payload.
            # Never relax the policy for new stock or transfer destinations.
            return {
                "location_id": None,
                "space_id": None,
                "sublocation_id": None,
                "location_label": "",
            }

    return resolve_inventory_location(
        conn,
        household_id,
        space_id=candidate.get("space_id"),
        sublocation_id=candidate.get("sublocation_id"),
    )


def install_inventory_location_event_policy_patch(main_module) -> None:
    app = main_module.app
    if getattr(app.state, "inventory_location_event_policy_patch_installed", False):
        return

    legacy_require_resolved_location = main_module.require_resolved_location
    legacy_create_inventory_event = main_module.create_inventory_event
    legacy_build_location_payload_from_inventory_row = getattr(
        main_module,
        "build_location_payload_from_inventory_row",
        None,
    )

    def require_resolved_location_with_household_policy(resolved_location):
        return resolve_event_location_for_active_batch(
            resolved_location,
            legacy_require_resolved_location,
        )

    def create_inventory_event_with_household_policy(
        conn,
        *,
        household_id,
        resolved_location,
        **kwargs,
    ):
        try:
            canonical_location = _canonical_event_location(
                conn,
                str(household_id),
                resolved_location,
                source=kwargs.get("source"),
                event_type=kwargs.get("event_type"),
            )
        except LookupError:
            # Legacy/test households without canonical product configuration keep
            # the old strict behavior. This is deliberately fail-closed.
            return legacy_create_inventory_event(
                conn,
                household_id=household_id,
                resolved_location=resolved_location,
                **kwargs,
            )
        except HTTPException:
            raise

        is_locationless = not (
            canonical_location.get("space_id")
            or canonical_location.get("sublocation_id")
        )
        if not is_locationless:
            return legacy_create_inventory_event(
                conn,
                household_id=household_id,
                resolved_location=canonical_location,
                **kwargs,
            )

        token = _processing_household_id.set(str(household_id))
        try:
            return legacy_create_inventory_event(
                conn,
                household_id=household_id,
                resolved_location=canonical_location,
                **kwargs,
            )
        finally:
            _processing_household_id.reset(token)

    if callable(legacy_build_location_payload_from_inventory_row):
        def build_location_payload_from_inventory_row_with_origin(inventory_row):
            return _PersistedInventoryLocation(
                legacy_build_location_payload_from_inventory_row(inventory_row)
            )

        main_module.build_location_payload_from_inventory_row = (
            build_location_payload_from_inventory_row_with_origin
        )

    main_module.require_resolved_location = (
        require_resolved_location_with_household_policy
    )
    main_module.create_inventory_event = create_inventory_event_with_household_policy
    app.state.inventory_location_event_policy_patch_installed = True