from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from typing import Literal
from pydantic import BaseModel, ConfigDict, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.services.authorization_foundation_service import evaluate_household_permission
from app.services.household_onboarding_service import (
    HOUSEHOLD_USAGE_MODES,
    ONBOARDING_STATUS_IN_PROGRESS,
    PRIMARY_USE_CASES,
    OnboardingAlreadyCompletedError,
    advance_profile_to_shared_household_minimum,
    complete_household_onboarding,
    ensure_new_household_repurchase_default,
    public_household_onboarding_payload,
    resolve_household_onboarding_state,
    select_primary_use_case,
)
from app.services.household_product_configuration_service import (
    public_household_product_configuration_payload,
    resolve_canonical_household_product_configuration,
    save_inhuis_halen_configuration,
    save_wat_inhuis_configuration,
    save_waar_inhuis_configuration,
)
from app.services.receipt_historical_import_policy import (
    activate_cutover_for_new_onboarding,
)
from app.services.quick_start_onboarding_service import complete_default_wat_inhuis_onboarding
from app.services.platform_feature_flag_service import (
    FEATURE_FLAG_RETAILER_AUTO_IMPORT, is_platform_feature_enabled,
)
from app.services.store_onboarding_progress_service import (
    read_store_onboarding, record_store_result, update_store_selection, HistoricalStockProcessing,
    personal_ah_sync_proof,
)
from app.services.server_session_service import (
    SESSION_COOKIE_NAME,
    ServerSessionContext,
    membership_active_condition,
    membership_id_expression,
    membership_user_join_condition,
    resolve_server_session,
)

HOUSEHOLD_ONBOARDING_MANAGE_PERMISSION = "household_settings.manage"


def _normalize_household_name(value: str) -> str:
    normalized = " ".join(str(value or "").strip().split())
    if not normalized:
        raise ValueError("Naam huishouden is verplicht")
    if len(normalized) > 120:
        raise ValueError("Naam huishouden mag maximaal 120 tekens bevatten")
    return normalized



class StoreOnboardingSelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: list[Literal["ah", "jumbo", "lidl"]]


class StoreOnboardingResultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["ah", "jumbo", "lidl"]
    result: Literal["success", "empty", "partial", "failed"]
    queue_id: str | None = None
    run_id: str | None = None


class PrimaryUseCaseSelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_use_case: str

    @field_validator("primary_use_case")
    @classmethod
    def validate_primary_use_case(cls, value: str) -> str:
        normalized = str(value or "").strip().lower()
        if normalized not in PRIMARY_USE_CASES:
            raise ValueError("Kies Inhuis halen, Wat Inhuis of Waar Inhuis")
        return normalized


class InhuisHalenOnboardingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    simple_inventory_enabled: bool
    almost_out_notifications_enabled: bool
    receipt_processing_enabled: bool
    recipes_enabled: bool

    @model_validator(mode="after")
    def validate_dependencies(self):
        if not self.simple_inventory_enabled and self.almost_out_notifications_enabled:
            raise ValueError(
                "Bijna-op meldingen vereisen de eenvoudige voorraad van Inhuis halen"
            )
        return self


class WatInhuisOnboardingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inventory_tracking_level: str
    global_locations_enabled: bool
    almost_out_enabled: bool
    shopping_enabled: bool

    @field_validator("inventory_tracking_level")
    @classmethod
    def validate_inventory_tracking_level(cls, value: str) -> str:
        normalized = str(value or "").strip().lower()
        if normalized not in {"presence", "quantity"}:
            raise ValueError("Kies aanwezigheid of aantallen")
        return normalized


class QuickStartHouseholdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    household_name: str

    @field_validator("household_name")
    @classmethod
    def validate_household_name(cls, value: str) -> str:
        return _normalize_household_name(value)


class WaarInhuisOnboardingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unpacking_enabled: bool
    receipt_processing_enabled: bool
    almost_out_enabled: bool


class SharedHouseholdMinimumRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    household_name: str
    household_usage_mode: str

    @field_validator("household_name")
    @classmethod
    def validate_household_name(cls, value: str) -> str:
        return _normalize_household_name(value)

    @field_validator("household_usage_mode")
    @classmethod
    def validate_household_usage_mode(cls, value: str) -> str:
        normalized = str(value or "").strip().lower()
        if normalized not in HOUSEHOLD_USAGE_MODES:
            raise ValueError("Kies of je Inhuis alleen of samen gebruikt")
        return normalized


def _regular_household_context(conn, request: Request) -> ServerSessionContext:
    raw_session_id = request.cookies.get(SESSION_COOKIE_NAME)
    context = resolve_server_session(conn, raw_session_id)
    if context.context_type != "regular" or not context.active_household_id:
        raise HTTPException(
            status_code=403,
            detail="Onboarding is alleen beschikbaar in een regulier huishouden.",
        )
    return context


def _active_membership_id(conn, context: ServerSessionContext) -> str:
    join_condition = membership_user_join_condition(conn)
    active_condition = membership_active_condition(conn)
    membership_id_sql = membership_id_expression(conn)
    rows = conn.execute(text(f"""
        SELECT {membership_id_sql} AS membership_id
        FROM app_users u
        JOIN household_memberships hm ON {join_condition}
        WHERE u.id = :user_id
          AND hm.household_id = :household_id
          AND {active_condition}
        LIMIT 2
    """), {
        "user_id": context.user_id,
        "household_id": str(context.active_household_id),
    }).mappings().all()
    if len(rows) != 1:
        raise HTTPException(
            status_code=403,
            detail="Geen eenduidig actief huishoudlidmaatschap beschikbaar.",
        )
    membership_id = str(rows[0].get("membership_id") or "").strip()
    if not membership_id:
        raise HTTPException(
            status_code=403,
            detail="Actief huishoudlidmaatschap ontbreekt.",
        )
    return membership_id


def _can_manage_onboarding(conn, context: ServerSessionContext) -> bool:
    membership_id = _active_membership_id(conn, context)
    decision = evaluate_household_permission(
        conn,
        household_id=str(context.active_household_id),
        membership_id=membership_id,
        permission_key=HOUSEHOLD_ONBOARDING_MANAGE_PERMISSION,
    )
    return bool(decision.allowed)


def _require_manage_onboarding(conn, context: ServerSessionContext) -> None:
    if not _can_manage_onboarding(conn, context):
        raise HTTPException(
            status_code=403,
            detail=(
                "Ontbrekende huishoudpermissie: "
                f"{HOUSEHOLD_ONBOARDING_MANAGE_PERMISSION}"
            ),
        )


def _store_onboarding_owner(conn, context: ServerSessionContext):
    _active_membership_id(conn, context)
    household_id = str(context.active_household_id)
    personal = read_store_onboarding(conn, household_id, user_id=context.user_id)
    if personal["available"]:
        return {"user_id": context.user_id}
    _require_manage_onboarding(conn, context)
    return {"user_id": context.user_id}


def _require_profile_follow_up(conn, *, household_id: str, primary_use_case: str) -> None:
    state = resolve_household_onboarding_state(conn, household_id)
    if (
        state.onboarding_status != ONBOARDING_STATUS_IN_PROGRESS
        or state.onboarding_step != "profile_follow_up"
        or state.primary_use_case != primary_use_case
    ):
        raise HTTPException(
            status_code=409,
            detail=f"{primary_use_case} is niet de actieve onboardingstap.",
        )


def _public_onboarding_with_product_configuration(conn, state, *, can_manage: bool) -> dict:
    try:
        configuration = resolve_canonical_household_product_configuration(
            conn,
            household_id=state.household_id,
            primary_use_case=state.primary_use_case,
        )
    except LookupError:
        configuration_payload = None
    else:
        configuration_payload = public_household_product_configuration_payload(configuration)

    return {
        **public_household_onboarding_payload(state, can_manage=can_manage),
        "product_configuration": configuration_payload,
    }


def _store_onboarding_payload(conn, state: dict, *, household_id: str, user_id: str) -> dict:
    # Only the availability bit is exposed, after existing user/household
    # authorization. Never expose the platform administration registry.
    return {
        **state,
        **({"ah_initial_history_proof": personal_ah_sync_proof(conn, household_id, user_id)}
           if state.get("results", {}).get("ah") == "partial" else {}),
        "auto_import_enabled": is_platform_feature_enabled(conn, FEATURE_FLAG_RETAILER_AUTO_IMPORT),
    }


def create_household_onboarding_router(engine: Engine) -> APIRouter:
    router = APIRouter()


    @router.get("/api/onboarding/stores")
    def get_store_onboarding(request: Request):
        with engine.connect() as conn:
            context = _regular_household_context(conn, request)
            scope = _store_onboarding_owner(conn, context)
            return _store_onboarding_payload(
                conn, read_store_onboarding(conn, str(context.active_household_id), **scope),
                household_id=str(context.active_household_id), user_id=context.user_id,
            )

    @router.put("/api/onboarding/stores/selection")
    def save_store_onboarding_selection(
        payload: StoreOnboardingSelectionRequest, request: Request,
    ):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            scope = _store_onboarding_owner(conn, context)
            try:
                state = update_store_selection(
                    conn, str(context.active_household_id), payload.selected, **scope,
                )
                return _store_onboarding_payload(conn, state, household_id=str(context.active_household_id), user_id=context.user_id)
            except HistoricalStockProcessing as exc:
                raise HTTPException(status_code=409, detail={
                    "code": "historical_stock_processing", "status": exc.status,
                    "stock_progress": exc.progress,
                    "message": str(exc),
                }) from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/api/onboarding/stores/result")
    def save_store_onboarding_result(
        payload: StoreOnboardingResultRequest, request: Request,
    ):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            scope = _store_onboarding_owner(conn, context)
            try:
                state = record_store_result(
                    conn, str(context.active_household_id),
                    provider=payload.provider, result=payload.result,
                    queue_id=payload.queue_id, run_id=payload.run_id, **scope,
                )
                return _store_onboarding_payload(conn, state, household_id=str(context.active_household_id), user_id=context.user_id)
            except HistoricalStockProcessing as exc:
                raise HTTPException(status_code=409, detail={
                    "code": "historical_stock_processing", "status": exc.status,
                    "stock_progress": exc.progress,
                    "message": str(exc),
                }) from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/api/onboarding")
    def get_household_onboarding(request: Request):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            state = resolve_household_onboarding_state(
                conn,
                str(context.active_household_id),
            )
            can_manage = _can_manage_onboarding(conn, context)
            return _public_onboarding_with_product_configuration(
                conn,
                state,
                can_manage=can_manage,
            )

    @router.post("/api/onboarding/quick-start")
    def quick_start_household(payload: QuickStartHouseholdRequest, request: Request):
        # Quick-start deliberately accepts the same validated household name,
        # but the usage mode is fixed to Alleen on the server.
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            _require_manage_onboarding(conn, context)
            try:
                state, configuration = complete_default_wat_inhuis_onboarding(
                    conn,
                    household_id=str(context.active_household_id),
                    household_name=payload.household_name, user_id=context.user_id,
                )
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            return {
                **public_household_onboarding_payload(state, can_manage=True),
                "product_configuration": public_household_product_configuration_payload(
                    configuration
                ),
            }

    @router.post("/api/onboarding/primary-use-case")
    def choose_primary_use_case(
        payload: PrimaryUseCaseSelectionRequest,
        request: Request,
    ):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            _require_manage_onboarding(conn, context)
            try:
                state = select_primary_use_case(
                    conn,
                    household_id=str(context.active_household_id),
                    primary_use_case=payload.primary_use_case,
                )
            except OnboardingAlreadyCompletedError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            return _public_onboarding_with_product_configuration(
                conn,
                state,
                can_manage=True,
            )

    @router.post("/api/onboarding/inhuis-halen")
    def complete_inhuis_halen(
        payload: InhuisHalenOnboardingRequest,
        request: Request,
    ):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            _require_manage_onboarding(conn, context)
            household_id = str(context.active_household_id)
            _require_profile_follow_up(
                conn,
                household_id=household_id,
                primary_use_case="inhuis_halen",
            )

            try:
                configuration = save_inhuis_halen_configuration(
                    conn,
                    household_id=household_id,
                    simple_inventory_enabled=payload.simple_inventory_enabled,
                    almost_out_notifications_enabled=payload.almost_out_notifications_enabled,
                    receipt_processing_enabled=payload.receipt_processing_enabled,
                    recipes_enabled=payload.recipes_enabled,
                )
                next_state = advance_profile_to_shared_household_minimum(
                    conn,
                    household_id=household_id,
                    expected_primary_use_case="inhuis_halen",
                )
            except OnboardingAlreadyCompletedError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

            return {
                **public_household_onboarding_payload(next_state, can_manage=True),
                "product_configuration": public_household_product_configuration_payload(
                    configuration
                ),
            }

    @router.post("/api/onboarding/wat-inhuis")
    def complete_wat_inhuis(
        payload: WatInhuisOnboardingRequest,
        request: Request,
    ):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            _require_manage_onboarding(conn, context)
            household_id = str(context.active_household_id)
            _require_profile_follow_up(
                conn,
                household_id=household_id,
                primary_use_case="wat_inhuis",
            )

            try:
                configuration = save_wat_inhuis_configuration(
                    conn,
                    household_id=household_id,
                    inventory_tracking_level=payload.inventory_tracking_level,
                    global_locations_enabled=payload.global_locations_enabled,
                    almost_out_enabled=payload.almost_out_enabled,
                    shopping_enabled=payload.shopping_enabled,
                )
                next_state = advance_profile_to_shared_household_minimum(
                    conn,
                    household_id=household_id,
                    expected_primary_use_case="wat_inhuis",
                )
            except OnboardingAlreadyCompletedError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

            return {
                **public_household_onboarding_payload(next_state, can_manage=True),
                "product_configuration": public_household_product_configuration_payload(
                    configuration
                ),
            }

    @router.post("/api/onboarding/waar-inhuis")
    def complete_waar_inhuis(
        payload: WaarInhuisOnboardingRequest,
        request: Request,
    ):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            _require_manage_onboarding(conn, context)
            household_id = str(context.active_household_id)
            _require_profile_follow_up(
                conn,
                household_id=household_id,
                primary_use_case="waar_inhuis",
            )

            try:
                configuration = save_waar_inhuis_configuration(
                    conn,
                    household_id=household_id,
                    unpacking_enabled=payload.unpacking_enabled,
                    receipt_processing_enabled=payload.receipt_processing_enabled,
                    almost_out_enabled=payload.almost_out_enabled,
                )
                next_state = advance_profile_to_shared_household_minimum(
                    conn,
                    household_id=household_id,
                    expected_primary_use_case="waar_inhuis",
                )
            except OnboardingAlreadyCompletedError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

            return {
                **public_household_onboarding_payload(next_state, can_manage=True),
                "product_configuration": public_household_product_configuration_payload(
                    configuration
                ),
            }

    @router.post("/api/onboarding/shared-household-minimum")
    def complete_shared_household_minimum(
        payload: SharedHouseholdMinimumRequest,
        request: Request,
    ):
        with engine.begin() as conn:
            context = _regular_household_context(conn, request)
            _require_manage_onboarding(conn, context)
            household_id = str(context.active_household_id)
            try:
                completed_state = complete_household_onboarding(
                    conn,
                    household_id=household_id,
                    household_name=payload.household_name,
                    household_usage_mode=payload.household_usage_mode,
                )
                # An empty newly onboarded household starts with automatic
                # replacement of old matched/synonym stock at repurchase.
                # Explicit household settings and existing historical/current
                # stock are never changed by this initial default.
                ensure_new_household_repurchase_default(conn, household_id)
                # The cutover starts when the household actually enables
                # receipt processing, not simply on registration. Wat Inhuis
                # may enable receipts through canonical configuration.
                configuration = resolve_canonical_household_product_configuration(
                    conn, household_id=household_id,
                    primary_use_case=completed_state.primary_use_case,
                )
                if configuration.receipt_processing_enabled:
                    activate_cutover_for_new_onboarding(
                        conn, household_id=household_id,
                    )
            except OnboardingAlreadyCompletedError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc

            return _public_onboarding_with_product_configuration(
                conn,
                completed_state,
                can_manage=True,
            )

    return router
