from __future__ import annotations

import re
from typing import Any, Callable

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import text

_LINE_PATH = re.compile(r"^/api/purchase-import-lines/([^/]+)(?:/|$)")
_BATCH_PATH = re.compile(r"^/api/purchase-import-batches/([^/]+)(?:/|$)")
_BATCH_PROCESS_PATH = re.compile(r"^/api/purchase-import-batches/([^/]+)/process/?$")
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def resolve_purchase_import_household(conn, request_path: str) -> str | None:
    """Resolve the owning household for protected Uitpakken production URLs."""

    normalized_path = str(request_path or "").strip()
    if normalized_path.startswith("/api/testing/"):
        return None

    line_match = _LINE_PATH.match(normalized_path)
    if line_match:
        line_id = line_match.group(1).strip()
        row = conn.execute(
            text(
                """
                SELECT pib.household_id
                FROM purchase_import_lines pil
                JOIN purchase_import_batches pib ON pib.id = pil.batch_id
                WHERE pil.id = :line_id
                LIMIT 1
                """
            ),
            {"line_id": line_id},
        ).mappings().first()
        if not row or not str(row.get("household_id") or "").strip():
            raise HTTPException(status_code=404, detail="Onbekende importregel")
        return str(row["household_id"]).strip()

    batch_match = _BATCH_PATH.match(normalized_path)
    if batch_match:
        batch_id = batch_match.group(1).strip()
        row = conn.execute(
            text(
                """
                SELECT household_id
                FROM purchase_import_batches
                WHERE id = :batch_id
                LIMIT 1
                """
            ),
            {"batch_id": batch_id},
        ).mappings().first()
        if not row or not str(row.get("household_id") or "").strip():
            raise HTTPException(
                status_code=404,
                detail="Onbekende purchase import batch",
            )
        return str(row["household_id"]).strip()

    return None


def authorize_purchase_import_request(
    conn,
    request_method: str,
    request_path: str,
    authorization: str | None,
    require_household_context: Callable[[str | None, str | None], dict[str, Any]],
    require_inventory_write_context: Callable[[str | None, str | None], dict[str, Any]],
) -> dict[str, Any] | None:
    """Authorize a production Uitpakken request against its server-side household."""

    household_id = resolve_purchase_import_household(conn, request_path)
    if household_id is None:
        return None

    normalized_method = str(request_method or "").strip().upper()
    if normalized_method in _WRITE_METHODS:
        return require_inventory_write_context(authorization, household_id)
    return require_household_context(authorization, household_id)


def acquire_purchase_import_processing_lock(
    conn,
    request_method: str,
    request_path: str,
) -> bool:
    """Serialize concurrent processing attempts for one purchase-import batch.

    The lock is PostgreSQL transaction-scoped and must be acquired on the same
    connection/transaction that performs the purchase-import mutation. A second
    process request for the same batch then starts from fresh committed line
    state after the first request completes.
    """

    if str(request_method or "").strip().upper() != "POST":
        return False

    process_match = _BATCH_PROCESS_PATH.match(str(request_path or "").strip())
    if not process_match:
        return False

    if str(getattr(getattr(conn, "dialect", None), "name", "") or "").lower() != "postgresql":
        return False

    batch_id = process_match.group(1).strip()
    if not batch_id:
        return False

    lock_key = f"purchase-import-batch:{batch_id}"
    conn.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"
        ),
        {"lock_key": lock_key},
    )
    return True


def install_unpacking_household_object_guard(main_module) -> None:
    """Install one HTTP guard for all production Uitpakken batch/line routes."""

    app = main_module.app
    if getattr(app.state, "unpacking_household_object_guard_installed", False):
        return

    @app.middleware("http")
    async def unpacking_household_object_guard(request, call_next):
        # Unrelated requests never resolve a purchase-import object. Avoid
        # checking out a database connection on the event loop for every AH
        # status request, static asset and other unrelated endpoint.
        path = request.url.path.strip()
        if not (_LINE_PATH.match(path) or _BATCH_PATH.match(path)):
            return await call_next(request)
        try:
            with main_module.engine.begin() as conn:
                authorize_purchase_import_request(
                    conn,
                    request.method,
                    request.url.path,
                    request.headers.get("authorization"),
                    main_module.require_household_context,
                    main_module.require_inventory_write_context,
                )
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=exc.headers or None,
            )
        return await call_next(request)

    app.state.unpacking_household_object_guard_installed = True
