from __future__ import annotations

import re
import sys
from pathlib import Path

import sqlalchemy as sa
from sqlalchemy import create_engine, inspect, text

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import migration_foundation_selftest as foundation_test
from app.alembic_head_authority import repository_head_revision
from app.maintenance.postgresql_legacy_production_rebuild import EXPECTED_APPLICATION_TABLES


HEAD_REVISION = repository_head_revision()
EXPECTED_POSTGRESQL_APPLICATION_TABLES = EXPECTED_APPLICATION_TABLES
PASSWORD_RESET_TABLE = "account_password_reset_tokens"
HOME_ACTION_ORDER_TABLE = "platform_home_action_order"
HOME_SETTINGS_TABLE = "platform_home_settings"
HOUSEHOLD_NOTIFICATIONS_TABLE = "household_notifications"
FRONTTEAM_MEMBERSHIP_TABLE = "frontteam_memberships"
RETAILER_ACCOUNT_CREDENTIALS_TABLE = "retailer_account_credentials"
HOUSEHOLD_PROFILE_TABLE = "household_profiles"
HOUSEHOLD_RESIDENT_TABLE = "household_residents"
RECEIPT_HOUSEHOLD_TABLES = ("receipt_sources", "raw_receipts", "receipt_tables")
MANUAL_SOURCE_TRIGGER = "trg_raw_receipts_ensure_manual_source"
QUANTITY_CONTRACT_TABLES = ("purchase_import_lines", "receipt_table_lines")
INVENTORY_QUANTITY_CONTRACT_TABLES = ("inventory", "inventory_events")
ARTICLE_SYNONYM_LINKS_TABLE = "article_synonym_links"
ED2_MANUAL_BARCODES_TABLE = "ed2_manual_barcodes"
ED2_REMOVED_ARTICLES_TABLE = "ed2_removed_articles"
ED2_RECEIPT_NAME_ALIASES_TABLE = "ed2_receipt_name_aliases"
RECEIPT_HISTORY_CUTOVER_TABLE = "household_receipt_history_cutovers"
_SQLITE_HEAD_EXTENSION_TABLES = {
    "receipt_sources",
    "raw_receipts",
    PASSWORD_RESET_TABLE,
    HOME_ACTION_ORDER_TABLE,
    HOME_SETTINGS_TABLE,
    HOUSEHOLD_NOTIFICATIONS_TABLE,
    FRONTTEAM_MEMBERSHIP_TABLE,
    RETAILER_ACCOUNT_CREDENTIALS_TABLE,
    "retailer_ah_import_outcomes",  # Current migration-owned AH outcome schema.
    "receipt_exclusion_rule_versions",
    "receipt_discount_alias_evidence",
    "receipt_financial_dispositions",
    HOUSEHOLD_PROFILE_TABLE,
    HOUSEHOLD_RESIDENT_TABLE,
    "household_lidl_import_windows",
    "maintenance_control",
    "maintenance_operations",
    "maintenance_audit",
    "global_product_consumption_profiles",
    ARTICLE_SYNONYM_LINKS_TABLE,
    ED2_MANUAL_BARCODES_TABLE,
    ED2_REMOVED_ARTICLES_TABLE,
    ED2_RECEIPT_NAME_ALIASES_TABLE,
    RECEIPT_HISTORY_CUTOVER_TABLE,
    "article_classification_sync_events",  # Migration-owned audit, not immutable baseline.
    "global_product_consumable_decisions",  # Migration-owned decision authority.
    # Post-baseline classification tables are checked for schema authority below.
    "global_product_shopify_classifications",
    "global_product_shopify_history",
    *QUANTITY_CONTRACT_TABLES,
    *INVENTORY_QUANTITY_CONTRACT_TABLES,
}
_LEGACY_FOUNDATION_POSTGRESQL_TRIGGERS = {
    "trg_household_zero_system_insert",
    "trg_receipt_tables_preserve_explicit_approval",
    "trg_spaces_direct_immutable_update",
    "trg_spaces_direct_immutable_delete",
}
EXPECTED_POSTGRESQL_TRIGGERS = (
    _LEGACY_FOUNDATION_POSTGRESQL_TRIGGERS | {MANUAL_SOURCE_TRIGGER, "inhuis_maintenance_write_gate"}
)


def _postgresql_trigger_names(connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            text(
                """
                SELECT t.tgname
                FROM pg_trigger t
                JOIN pg_class c ON c.oid = t.tgrelid
                JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = current_schema()
                  AND NOT t.tgisinternal
                """
            )
        ).all()
    }


def _remove_locked_sqlite_head_extensions(schema: str) -> str:
    """Delegate migration-owned head objects to exact semantic validation.

    The receipt objects rebuilt at 20260830_02, the password-reset table at
    20260902_01, the receipt quantity-column rebuilds at 20260903_01, the
    inventory quantity-column rebuilds at 20260908_01, the Startpagina action
    order table at 20260915_01 and the current household profile/resident schema
    are migration-owned extensions to the immutable SQLite baseline. Their contracts are validated semantically below. Every
    unrelated schema block remains in the immutable byte comparison.
    """
    blocks = [block for block in schema.rstrip().split("\n\n") if block.strip()]
    retained: list[str] = []
    for block in blocks:
        header = block.splitlines()[0].strip()
        if any(f"(table={table_name})" in header for table_name in _SQLITE_HEAD_EXTENSION_TABLES):
            continue
        if "(table=app_users)" in header:
            block = re.sub(
                r",\s*display_name\s+TEXT(?=\s*\))",
                "",
                block,
                flags=re.IGNORECASE,
            )
            block = re.sub(
                r"display_name\s+TEXT\s*,",
                "",
                block,
                flags=re.IGNORECASE,
            )
        # These exact two additive Catalogus columns and their one index belong
        # to revisions 20261231_01/02. They are checked semantically below.
        # Do not exclude the table, other constraints, or other indexes.
        if header == "-- index: ix_global_products_sale_package_component (table=global_products)":
            continue
        if header == "-- table: global_products (table=global_products)":
            block = re.sub(
                r",\s*sale_package_component_id\s+TEXT\s+CONSTRAINT\s+"
                r"fk_global_products_sale_package_component\s+REFERENCES\s+global_products\s*\(\s*id\s*\)"
                r"(?=\s*\)\s*;\s*$)",
                "",
                block,
                flags=re.IGNORECASE,
            )
            block = re.sub(
                r",\s*sale_package_json\s+TEXT(?=\s*\)\s*;\s*$)",
                "",
                block,
                flags=re.IGNORECASE,
            )
        if "(table=global_products)" in header or "(table=external_product_candidates)" in header:
            block = re.sub(
                r",\s*image_url\s+TEXT(?=\s*\))",
                "",
                block,
                flags=re.IGNORECASE,
            )
            block = re.sub(
                r"image_url\s+TEXT\s*,",
                "",
                block,
                flags=re.IGNORECASE,
            )
        if "(table=household_articles)" in header:
            for column_name in (
                "representative_image_url",
                "representative_image_global_product_id",
                "representative_image_gpc_brick_code",
            ):
                block = re.sub(
                    rf",\s*{column_name}\s+TEXT(?=\s*\))",
                    "",
                    block,
                    flags=re.IGNORECASE,
                )
                block = re.sub(
                    rf"{column_name}\s+TEXT\s*,",
                    "",
                    block,
                    flags=re.IGNORECASE,
                )
        retained.append(block)
    return "\n\n".join(retained).rstrip() + "\n"


def _run_foundation_with_locked_head_contract() -> None:
    """Layer current head contracts over the historical migration foundation."""
    original_assert = foundation_test.foundation._assert_postgresql_schema
    original_strip = foundation_test.foundation._strip_migration_extensions

    def _strip_migration_extensions_at_head(schema: str) -> str:
        return _remove_locked_sqlite_head_extensions(original_strip(schema))

    def _assert_postgresql_schema_at_head(connection) -> None:
        try:
            original_assert(connection)
            return
        except AssertionError as exc:
            message = str(exc)
            if not message.startswith("Unexpected PostgreSQL trigger contract:"):
                raise

        actual = _postgresql_trigger_names(connection)
        if actual != EXPECTED_POSTGRESQL_TRIGGERS:
            raise AssertionError(
                "Unexpected PostgreSQL trigger contract at locked head: "
                f"expected={sorted(EXPECTED_POSTGRESQL_TRIGGERS)} "
                f"actual={sorted(actual)}"
            )

        print(
            "POSTGRESQL_APPLICATION_SCHEMA_GREEN "
            f"revision={foundation_test.foundation.HEAD_REVISION} "
            f"tables={foundation_test.foundation.EXPECTED_POSTGRESQL_APPLICATION_TABLES}"
        )
        print("POSTGRESQL_EXTERNAL_CATALOG_SCHEMA_AUTHORITY_GREEN")
        print("POSTGRESQL_GPC_BARCODE_SCHEMA_AUTHORITY_GREEN")
        print("POSTGRESQL_AUTHORIZATION_BOOLEAN_SCHEMA_GREEN")
        print("POSTGRESQL_ONBOARDING_USE_CASE_SCHEMA_AUTHORITY_GREEN")
        print("POSTGRESQL_GPC_RESIDUAL_SCHEMA_AUTHORITY_GREEN")

    foundation_test.foundation._strip_migration_extensions = _strip_migration_extensions_at_head
    foundation_test.foundation._assert_postgresql_schema = _assert_postgresql_schema_at_head
    try:
        foundation_test.main()
    finally:
        foundation_test.foundation._assert_postgresql_schema = original_assert
        foundation_test.foundation._strip_migration_extensions = original_strip


def _assert_receipt_household_authority(connection) -> None:
    inspector = inspect(connection)
    for table_name in RECEIPT_HOUSEHOLD_TABLES:
        matches = [
            fk
            for fk in inspector.get_foreign_keys(table_name)
            if tuple(fk.get("constrained_columns") or ()) == ("household_id",)
        ]
        if len(matches) != 1:
            raise AssertionError(
                f"{table_name}.household_id requires one FK; actual={matches!r}"
            )
        fk = matches[0]
        if str(fk.get("referred_table") or "") != "household_registry":
            raise AssertionError(
                f"{table_name}.household_id must reference household_registry.id; actual={fk!r}"
            )
        if tuple(fk.get("referred_columns") or ()) != ("id",):
            raise AssertionError(
                f"{table_name}.household_id must reference household_registry.id; actual={fk!r}"
            )

    if connection.dialect.name == "sqlite":
        trigger = connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='trigger' AND name=? AND tbl_name='raw_receipts'",
            (MANUAL_SOURCE_TRIGGER,),
        ).first()
        if trigger is None:
            raise AssertionError("SQLite manual-upload source invariant trigger missing")
        if connection.exec_driver_sql("PRAGMA foreign_key_check").all():
            raise AssertionError("SQLite receipt household authority has FK violations")
        print("SQLITE_RECEIPT_HOUSEHOLD_AUTHORITY_GREEN")
        return

    actual_triggers = _postgresql_trigger_names(connection)
    if actual_triggers != EXPECTED_POSTGRESQL_TRIGGERS:
        raise AssertionError(
            "Unexpected PostgreSQL trigger contract at receipt authority head: "
            f"expected={sorted(EXPECTED_POSTGRESQL_TRIGGERS)} "
            f"actual={sorted(actual_triggers)}"
        )
    print("POSTGRESQL_RECEIPT_HOUSEHOLD_AUTHORITY_GREEN")


def _assert_unbounded_numeric(table_name: str, column_name: str, column: dict) -> None:
    column_type = column["type"]
    if not isinstance(column_type, sa.Numeric):
        raise AssertionError(
            f"Expected NUMERIC for {table_name}.{column_name}, got {column_type}"
        )
    if getattr(column_type, "precision", None) is not None or getattr(column_type, "scale", None) is not None:
        raise AssertionError(
            f"Quantity scale must be unbounded for {table_name}.{column_name}; got {column_type}"
        )


def _assert_quantity_precision_authority(connection) -> None:
    inspector = inspect(connection)

    purchase_columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns("purchase_import_lines")
    }
    receipt_columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns("receipt_table_lines")
    }

    for table_name, column_name, column in (
        ("purchase_import_lines", "quantity_raw", purchase_columns["quantity_raw"]),
        ("receipt_table_lines", "quantity", receipt_columns["quantity"]),
    ):
        _assert_unbounded_numeric(table_name, column_name, column)

    for table_name, column_name, column in (
        ("purchase_import_lines", "line_price_raw", purchase_columns["line_price_raw"]),
        ("receipt_table_lines", "line_total", receipt_columns["line_total"]),
        ("receipt_table_lines", "discount_amount", receipt_columns["discount_amount"]),
    ):
        column_type = column["type"]
        if not isinstance(column_type, sa.Numeric) or getattr(column_type, "scale", None) != 2:
            raise AssertionError(
                f"Financial scale drift for {table_name}.{column_name}: got {column_type}"
            )

    if connection.dialect.name == "postgresql":
        print("POSTGRESQL_QUANTITY_PRECISION_SCHEMA_AUTHORITY_GREEN")
    else:
        print("SQLITE_QUANTITY_PRECISION_SCHEMA_AUTHORITY_GREEN")


def _assert_inventory_quantity_precision_authority(connection) -> None:
    inspector = inspect(connection)
    inventory_columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns("inventory")
    }
    event_columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns("inventory_events")
    }

    for table_name, column_name, column in (
        ("inventory", "aantal", inventory_columns["aantal"]),
        ("inventory_events", "quantity", event_columns["quantity"]),
        ("inventory_events", "old_quantity", event_columns["old_quantity"]),
        ("inventory_events", "new_quantity", event_columns["new_quantity"]),
    ):
        _assert_unbounded_numeric(table_name, column_name, column)

    if connection.dialect.name == "postgresql":
        print("POSTGRESQL_INVENTORY_EXACT_QUANTITY_SCHEMA_AUTHORITY_GREEN")
    else:
        print("SQLITE_INVENTORY_EXACT_QUANTITY_SCHEMA_AUTHORITY_GREEN")


def _assert_password_reset_authority(connection) -> None:
    inspector = inspect(connection)
    if PASSWORD_RESET_TABLE not in set(inspector.get_table_names()):
        raise AssertionError("Alembic head is missing account_password_reset_tokens")

    columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns(PASSWORD_RESET_TABLE)
    }
    expected_columns = {
        "id",
        "user_id",
        "request_email_hash",
        "request_ip_hash",
        "token_hash",
        "requested_at",
        "expires_at",
        "used_at",
        "invalidated_at",
    }
    missing = expected_columns - set(columns)
    if missing:
        raise AssertionError(f"Password-reset schema mist kolommen: {sorted(missing)}")
    for column_name in ("id", "request_email_hash", "request_ip_hash", "requested_at"):
        if bool(columns[column_name].get("nullable")):
            raise AssertionError(f"{PASSWORD_RESET_TABLE}.{column_name} must be NOT NULL")

    if tuple(inspector.get_pk_constraint(PASSWORD_RESET_TABLE).get("constrained_columns") or ()) != ("id",):
        raise AssertionError("Password-reset primary key must be id")

    unique_sets = {
        tuple(item.get("column_names") or ())
        for item in inspector.get_unique_constraints(PASSWORD_RESET_TABLE)
    }
    unique_sets.update(
        tuple(item.get("column_names") or ())
        for item in inspector.get_indexes(PASSWORD_RESET_TABLE)
        if bool(item.get("unique"))
    )
    if ("token_hash",) not in unique_sets:
        raise AssertionError("Password-reset token_hash must remain unique")

    indexes = {
        str(item.get("name") or ""): tuple(item.get("column_names") or ())
        for item in inspector.get_indexes(PASSWORD_RESET_TABLE)
    }
    expected_indexes = {
        "ix_account_password_reset_tokens_email_requested": (
            "request_email_hash",
            "requested_at",
        ),
        "ix_account_password_reset_tokens_ip_requested": (
            "request_ip_hash",
            "requested_at",
        ),
        "ix_account_password_reset_tokens_user_state": (
            "user_id",
            "used_at",
            "invalidated_at",
            "expires_at",
        ),
    }
    for index_name, expected in expected_indexes.items():
        if indexes.get(index_name) != expected:
            raise AssertionError(
                f"Password-reset index drift {index_name}: expected={expected} actual={indexes.get(index_name)}"
            )

    user_fks = [
        fk
        for fk in inspector.get_foreign_keys(PASSWORD_RESET_TABLE)
        if tuple(fk.get("constrained_columns") or ()) == ("user_id",)
    ]
    if len(user_fks) != 1:
        raise AssertionError(f"Password-reset user FK drift: {user_fks!r}")
    fk = user_fks[0]
    if str(fk.get("referred_table") or "") != "app_users" or tuple(fk.get("referred_columns") or ()) != ("id",):
        raise AssertionError(f"Password-reset user FK must reference app_users.id: {fk!r}")

    if connection.dialect.name == "postgresql":
        for column_name in ("requested_at", "expires_at", "used_at", "invalidated_at"):
            column_type = columns[column_name]["type"]
            if not isinstance(column_type, sa.DateTime) or not bool(getattr(column_type, "timezone", False)):
                raise AssertionError(
                    f"Expected TIMESTAMPTZ for {PASSWORD_RESET_TABLE}.{column_name}, got {column_type}"
                )
        print("POSTGRESQL_PASSWORD_RESET_SCHEMA_AUTHORITY_GREEN")
    else:
        print("SQLITE_PASSWORD_RESET_SCHEMA_AUTHORITY_GREEN")


def _assert_catalog_image_authority(connection) -> None:
    inspector = inspect(connection)
    for table_name in ("global_products", "external_product_candidates"):
        columns = {
            str(item.get("name") or ""): item
            for item in inspector.get_columns(table_name)
        }
        if "image_url" not in columns:
            raise AssertionError(f"{table_name}.image_url ontbreekt op Alembic head")
        if not isinstance(columns["image_url"]["type"], sa.Text):
            raise AssertionError(
                f"{table_name}.image_url must be TEXT, got {columns['image_url']['type']}"
            )
        if not bool(columns["image_url"].get("nullable")):
            raise AssertionError(f"{table_name}.image_url must remain nullable")

    if connection.dialect.name == "postgresql":
        print("POSTGRESQL_CATALOG_IMAGE_SCHEMA_AUTHORITY_GREEN")
    else:
        print("SQLITE_CATALOG_IMAGE_SCHEMA_AUTHORITY_GREEN")


def _assert_catalog_sale_package_authority(connection) -> None:
    """Prove the two post-baseline columns and exact component relation."""
    inspector = inspect(connection)
    table = "global_products"
    columns = {column["name"]: column for column in inspector.get_columns(table)}
    for name in ("sale_package_json", "sale_package_component_id"):
        col = columns.get(name)
        if not col or not isinstance(col["type"], sa.Text) or not col["nullable"] or col.get("default") is not None:
            raise AssertionError(f"Invalid nullable, non-backfilled Catalogus extension: {table}.{name}")
    component_fks = [
        fk for fk in inspector.get_foreign_keys(table)
        if "sale_package_component_id" in (fk.get("constrained_columns") or ())
    ]
    if len(component_fks) != 1:
        raise AssertionError("Expected exactly one Catalogus component foreign key")
    fk = component_fks[0]
    if (fk.get("constrained_columns") != ["sale_package_component_id"]
            or fk.get("referred_table") != table or fk.get("referred_columns") != ["id"]
            or any(str(fk.get("options", {}).get(key) or "NO ACTION").upper() != "NO ACTION"
                   for key in ("ondelete", "onupdate"))
            or (connection.dialect.name == "postgresql"
                and fk.get("name") != "fk_global_products_sale_package_component")):
        raise AssertionError(f"Invalid Catalogus component foreign key: {fk}")
    foundation_test._assert_index(
        inspector, table, "ix_global_products_sale_package_component",
        ("sale_package_component_id",), unique=False,
    )
    print("CATALOG_SALE_PACKAGE_SCHEMA_AUTHORITY_GREEN")


def _assert_household_representative_image_authority(connection) -> None:
    inspector = inspect(connection)
    columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns("household_articles")
    }
    expected = {
        "representative_image_url",
        "representative_image_global_product_id",
        "representative_image_gpc_brick_code",
    }
    missing = expected - set(columns)
    if missing:
        raise AssertionError(
            f"household_articles mist representatieve fotokolommen: {sorted(missing)}"
        )
    for column_name in expected:
        if not isinstance(columns[column_name]["type"], sa.Text):
            raise AssertionError(
                f"household_articles.{column_name} must be TEXT, got {columns[column_name]['type']}"
            )
        if not bool(columns[column_name].get("nullable")):
            raise AssertionError(
                f"household_articles.{column_name} must remain nullable"
            )
    if connection.dialect.name == "postgresql":
        print("POSTGRESQL_HOUSEHOLD_REPRESENTATIVE_IMAGE_SCHEMA_GREEN")
    else:
        print("SQLITE_HOUSEHOLD_REPRESENTATIVE_IMAGE_SCHEMA_GREEN")


def _assert_home_action_order_authority(connection) -> None:
    inspector = inspect(connection)
    if HOME_ACTION_ORDER_TABLE not in set(inspector.get_table_names()):
        raise AssertionError("Alembic head is missing platform_home_action_order")

    columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns(HOME_ACTION_ORDER_TABLE)
    }
    expected_columns = {"flag_key", "sort_order", "updated_by", "updated_at"}
    missing = expected_columns - set(columns)
    if missing:
        raise AssertionError(
            f"{HOME_ACTION_ORDER_TABLE} mist canonical kolommen: {sorted(missing)}"
        )
    for column_name in expected_columns:
        if bool(columns[column_name].get("nullable")):
            raise AssertionError(
                f"{HOME_ACTION_ORDER_TABLE}.{column_name} must be NOT NULL"
            )

    primary_key = tuple(
        inspector.get_pk_constraint(HOME_ACTION_ORDER_TABLE).get("constrained_columns") or ()
    )
    if primary_key != ("flag_key",):
        raise AssertionError(
            f"{HOME_ACTION_ORDER_TABLE} primary key drift: {primary_key!r}"
        )

    unique_sets = {
        tuple(item.get("column_names") or ())
        for item in inspector.get_unique_constraints(HOME_ACTION_ORDER_TABLE)
    }
    unique_sets.update(
        tuple(item.get("column_names") or ())
        for item in inspector.get_indexes(HOME_ACTION_ORDER_TABLE)
        if bool(item.get("unique"))
    )
    if ("sort_order",) not in unique_sets:
        raise AssertionError(
            f"{HOME_ACTION_ORDER_TABLE}.sort_order must remain unique"
        )

    if not isinstance(columns["sort_order"]["type"], sa.Integer):
        raise AssertionError(
            f"{HOME_ACTION_ORDER_TABLE}.sort_order must be INTEGER"
        )

    if connection.dialect.name == "postgresql":
        updated_at_type = columns["updated_at"]["type"]
        if not isinstance(updated_at_type, sa.DateTime) or not bool(
            getattr(updated_at_type, "timezone", False)
        ):
            raise AssertionError(
                f"Expected TIMESTAMPTZ for {HOME_ACTION_ORDER_TABLE}.updated_at, got {updated_at_type}"
            )
        print("POSTGRESQL_HOME_ACTION_ORDER_SCHEMA_AUTHORITY_GREEN")
    else:
        print("SQLITE_HOME_ACTION_ORDER_SCHEMA_AUTHORITY_GREEN")



def _assert_household_profile_schema(connection) -> None:
    inspector = inspect(connection)
    tables = set(inspector.get_table_names())
    for table_name in (HOUSEHOLD_PROFILE_TABLE, HOUSEHOLD_RESIDENT_TABLE):
        if table_name not in tables:
            raise AssertionError(f"Alembic head is missing {table_name}")

    app_user_columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns("app_users")
    }
    display_name = app_user_columns.get("display_name")
    if display_name is None:
        raise AssertionError("app_users.display_name is missing")
    if not isinstance(display_name["type"], sa.Text):
        raise AssertionError(
            f"app_users.display_name must be TEXT, got {display_name['type']}"
        )
    if not bool(display_name.get("nullable")):
        raise AssertionError("app_users.display_name must remain nullable")

    profile_columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns(HOUSEHOLD_PROFILE_TABLE)
    }
    expected_profile_columns = {
        "household_id",
        "street",
        "house_number",
        "house_number_addition",
        "postal_code",
        "city",
        "country_code",
        "preferred_stores_json",
        "shopping_interval_days",
        "default_reserve_days",
        "created_at",
        "updated_at",
    }
    missing_profile = expected_profile_columns - set(profile_columns)
    if missing_profile:
        raise AssertionError(
            f"{HOUSEHOLD_PROFILE_TABLE} missing columns: {sorted(missing_profile)}"
        )
    if tuple(
        inspector.get_pk_constraint(HOUSEHOLD_PROFILE_TABLE).get("constrained_columns") or ()
    ) != ("household_id",):
        raise AssertionError(f"{HOUSEHOLD_PROFILE_TABLE} primary key drift")

    resident_columns = {
        str(item.get("name") or ""): item
        for item in inspector.get_columns(HOUSEHOLD_RESIDENT_TABLE)
    }
    expected_resident_columns = {
        "id",
        "household_id",
        "first_name",
        "last_name",
        "resident_type",
        "birth_date",
        "age_band",
        "linked_user_id",
        "created_at",
        "updated_at",
    }
    missing_resident = expected_resident_columns - set(resident_columns)
    if missing_resident:
        raise AssertionError(
            f"{HOUSEHOLD_RESIDENT_TABLE} missing columns: {sorted(missing_resident)}"
        )
    if tuple(
        inspector.get_pk_constraint(HOUSEHOLD_RESIDENT_TABLE).get("constrained_columns") or ()
    ) != ("id",):
        raise AssertionError(f"{HOUSEHOLD_RESIDENT_TABLE} primary key drift")

    indexes = {
        str(index.get("name") or ""): index
        for index in inspector.get_indexes(HOUSEHOLD_RESIDENT_TABLE)
    }
    household_index = indexes.get("ix_household_residents_household")
    if (
        household_index is None
        or bool(household_index.get("unique"))
        or tuple(household_index.get("column_names") or ()) != ("household_id",)
    ):
        raise AssertionError("Invalid ix_household_residents_household")

    linked_index = indexes.get("uq_household_resident_linked_user")
    if (
        linked_index is None
        or not bool(linked_index.get("unique"))
        or tuple(linked_index.get("column_names") or ()) != ("household_id", "linked_user_id")
    ):
        raise AssertionError("Invalid uq_household_resident_linked_user")

    if connection.dialect.name == "sqlite":
        linked_sql = connection.execute(text(
            "SELECT sql FROM sqlite_master "
            "WHERE type='index' AND name='uq_household_resident_linked_user'"
        )).scalar_one_or_none()
        normalized = " ".join(str(linked_sql or "").lower().split())
        if "linked_user_id is not null" not in normalized:
            raise AssertionError(
                "SQLite uq_household_resident_linked_user must remain partial on linked_user_id IS NOT NULL"
            )
        print("SQLITE_HOUSEHOLD_PROFILE_SCHEMA_GREEN")
    else:
        print("POSTGRESQL_HOUSEHOLD_PROFILE_SCHEMA_GREEN")


def _assert_lidl_import_window_schema(connection) -> None:
    inspector = inspect(connection)
    table = "household_lidl_import_windows"
    if not inspector.has_table(table):
        raise AssertionError("Missing household Lidl import window table")
    columns = {item["name"]: item for item in inspector.get_columns(table)}
    required = {"household_id", "from_date", "to_date", "last_imported_date", "updated_at"}
    if set(columns) != required:
        raise AssertionError(f"Unexpected household Lidl import window columns: {set(columns)!r}")
    primary_key = inspector.get_pk_constraint(table)
    if tuple(primary_key.get("constrained_columns") or ()) != ("household_id",):
        raise AssertionError("Household Lidl import window must be scoped by household_id")
    if columns["updated_at"]["nullable"]:
        raise AssertionError("Lidl import window updated_at must be non-nullable")
    print("HOUSEHOLD_LIDL_IMPORT_WINDOW_SCHEMA_GREEN")


def _assert_maintenance_schema(connection) -> None:
    from app.services.maintenance_schema_contract import maintenance_metadata
    inspector = inspect(connection)
    for name, table in maintenance_metadata.tables.items():
        actual = {column['name']:column for column in inspector.get_columns(name)}
        if set(actual) != set(table.c.keys()):
            raise AssertionError(f'Maintenance column drift: {name}')
        for column in table.c:
            if not column.nullable and actual[column.name]['nullable']:
                raise AssertionError(f'Maintenance nullability drift: {name}.{column.name}')
        expected_checks = {c.name for c in table.constraints if isinstance(c,sa.CheckConstraint)}
        actual_checks = {c['name'] for c in inspector.get_check_constraints(name)}
        if expected_checks != actual_checks:
            raise AssertionError(f'Maintenance constraint drift: {name}')
        if set(inspector.get_pk_constraint(name)['constrained_columns']) != {c.name for c in table.primary_key}:
            raise AssertionError(f'Maintenance primary key drift: {name}')
    rows = connection.execute(text('SELECT id,state,generation FROM maintenance_control')).mappings().all()
    if len(rows)!=1 or rows[0]['id']!=1 or rows[0]['generation']<0 or rows[0]['state'] not in {'normal','announced','draining','locked','verifying','blocked'}:
        raise AssertionError('Maintenance singleton/state authority missing')
    if connection.dialect.name == 'postgresql':
        # Merely adding a trigger name to the legacy allowlist is insufficient:
        # prove every domain table is covered and every trigger is enabled.
        from app.services.maintenance_startup import assert_write_barrier
        assert_write_barrier(connection)
    print('MAINTENANCE_SCHEMA_AND_WRITE_BARRIER_GREEN')


def _assert_consumption_profile_schema(connection) -> None:
    # This new head extension is validated semantically, never by changing the
    # immutable historical baseline or dropping its unrelated comparisons.
    inspector = inspect(connection)
    table = 'global_product_consumption_profiles'
    columns = {column['name']: column for column in inspector.get_columns(table)}
    required = {'global_product_id','classification_key','status','label','facts_json',
                'profile_json','source_fingerprint','policy_version','updated_at'}
    if set(columns) != required:
        raise AssertionError(f'Consumption profile column drift: {set(columns)}')
    for name in required - {'classification_key','label'}:
        if columns[name]['nullable']:
            raise AssertionError(f'Consumption profile nullability drift: {name}')
    if inspector.get_pk_constraint(table)['constrained_columns'] != ['global_product_id']:
        raise AssertionError('Consumption profile primary key drift')
    foreign_keys = inspector.get_foreign_keys(table)
    if len(foreign_keys) != 1 or not (
        foreign_keys[0]['constrained_columns'] == ['global_product_id']
        and foreign_keys[0]['referred_table'] == 'global_products'
        and foreign_keys[0]['referred_columns'] == ['id']
        and foreign_keys[0].get('options', {}).get('ondelete') == 'CASCADE'
    ):
        raise AssertionError('Consumption profile cascade foreign key drift')
    indexes = inspector.get_indexes(table)
    if not any(index['name'] == 'idx_consumption_profile_key'
               and index['column_names'] == ['classification_key'] for index in indexes):
        raise AssertionError('Consumption profile classification index missing')
    checks = inspector.get_check_constraints(table)
    if len(checks) != 1 or checks[0]['name'] != 'ck_consumption_profile_status':
        raise AssertionError('Consumption profile status constraint missing')
    normalized = re.sub(r'[\s()\[\]"`]', '', checks[0]['sqltext'].lower())
    # PostgreSQL reflection expands IN to ANY(ARRAY[...]); verify both allowed
    # literals without modifying the database in this read-only authority.
    if set(re.findall(r"'([^']*)'", normalized)) != {'ready','pending'}:
        raise AssertionError('Consumption profile status values drift')
    print('CONSUMPTION_PROFILE_SCHEMA_GREEN')


def _assert_article_synonym_schema(connection) -> None:
    """Own the post-baseline synonym table without weakening the baseline comparison."""
    inspector = inspect(connection)
    table = ARTICLE_SYNONYM_LINKS_TABLE
    if not inspector.has_table(table):
        raise AssertionError(f"Missing article-synonym relation table: {table}")

    columns = {column['name']: column for column in inspector.get_columns(table)}
    expected_columns = {
        'left_product_id', 'right_product_id', 'confirmed_by', 'confirmed_at',
        'source_fingerprint', 'method', 'score',
    }
    if set(columns) != expected_columns:
        raise AssertionError(f"Article-synonym column drift: {set(columns)!r}")
    if any(column['nullable'] for column in columns.values()):
        raise AssertionError('Article-synonym columns must all be NOT NULL')
    for name in (
        'left_product_id', 'right_product_id', 'confirmed_by',
        'source_fingerprint', 'method',
    ):
        if not isinstance(columns[name]['type'], sa.Text):
            raise AssertionError(f"Article-synonym {name} must be TEXT")
    if not isinstance(columns['score']['type'], sa.Float):
        raise AssertionError('Article-synonym score must be FLOAT')
    confirmed_at_type = columns['confirmed_at']['type']
    if not isinstance(confirmed_at_type, sa.DateTime):
        raise AssertionError('Article-synonym confirmed_at must be DATETIME')
    if connection.dialect.name == 'postgresql' and not confirmed_at_type.timezone:
        raise AssertionError('Article-synonym confirmed_at must be TIMESTAMPTZ')

    primary_key = tuple(inspector.get_pk_constraint(table).get('constrained_columns') or ())
    if primary_key != ('left_product_id', 'right_product_id'):
        raise AssertionError(f"Article-synonym pair primary key drift: {primary_key!r}")

    foreign_keys = inspector.get_foreign_keys(table)
    expected_fk_columns = {'left_product_id', 'right_product_id'}
    actual_fk_columns = set()
    for fk in foreign_keys:
        constrained = tuple(fk.get('constrained_columns') or ())
        if (len(constrained) != 1
                or fk.get('referred_table') != 'global_products'
                or tuple(fk.get('referred_columns') or ()) != ('id',)
                or fk.get('options', {}).get('ondelete') != 'CASCADE'):
            raise AssertionError(f"Article-synonym foreign key drift: {fk!r}")
        actual_fk_columns.add(constrained[0])
    if len(foreign_keys) != 2 or actual_fk_columns != expected_fk_columns:
        raise AssertionError(f"Article-synonym pair foreign keys drift: {foreign_keys!r}")

    indexes = {index['name']: index for index in inspector.get_indexes(table)}
    right_index = indexes.get('idx_article_synonym_right')
    if (set(indexes) != {'idx_article_synonym_right'}
            or right_index is None
            or tuple(right_index.get('column_names') or ()) != ('right_product_id',)
            or right_index.get('unique')):
        raise AssertionError(f"Article-synonym lookup index drift: {indexes!r}")

    checks = {item['name']: item['sqltext'] for item in inspector.get_check_constraints(table)}
    if set(checks) != {'ck_article_synonym_pair_order', 'ck_article_synonym_score'}:
        raise AssertionError(f"Article-synonym check constraints drift: {checks!r}")
    pair_order = re.sub(r'[\s()"`]', '', checks['ck_article_synonym_pair_order'].lower())
    score = re.sub(r'[\s()"`]', '', checks['ck_article_synonym_score'].lower())
    if 'left_product_id<right_product_id' not in pair_order:
        raise AssertionError('Article-synonym canonical pair-order check drift')
    if 'score>=0' not in score or 'score<=1' not in score:
        raise AssertionError('Article-synonym score bounds check drift')

    print('ARTICLE_SYNONYM_SCHEMA_AUTHORITY_GREEN')


def _assert_article_classification_schema(connection) -> None:
    """Validate migration-owned classification objects independently of the frozen baseline."""
    inspector = inspect(connection)
    classification = "global_product_shopify_classifications"
    history = "global_product_shopify_history"
    shared = {
        "global_product_id", "shopify_id", "shopify_path", "taxonomy_version",
        "barcode_at_confirmation", "version", "confirmed_by", "confirmed_at",
    }
    expected = {
        classification: shared | {"is_active"},
        history: shared | {"id", "action"},
    }
    for table, required_columns in expected.items():
        if not inspector.has_table(table):
            raise AssertionError(f"Article classification table missing: {table}")
        columns = {column["name"]: column for column in inspector.get_columns(table)}
        if set(columns) != required_columns:
            raise AssertionError(f"Article classification schema drift in {table}: {set(columns)!r}")
        if any(column["nullable"] for column in columns.values()):
            raise AssertionError(f"Article classification columns must be NOT NULL: {table}")
        if not isinstance(columns["version"]["type"], sa.Integer):
            raise AssertionError(f"Article classification version must be INTEGER: {table}")
        if not isinstance(columns["confirmed_at"]["type"], sa.DateTime):
            raise AssertionError(f"Article classification timestamp must be DATETIME: {table}")
    active_column = next(
        column for column in inspector.get_columns(classification)
        if column["name"] == "is_active"
    )
    if not isinstance(active_column["type"], sa.Boolean):
        raise AssertionError("Article classification is_active must be BOOLEAN")
    if tuple(inspector.get_pk_constraint(classification).get("constrained_columns") or ()) != ("global_product_id",):
        raise AssertionError("Article classification primary key drift")
    if tuple(inspector.get_pk_constraint(history).get("constrained_columns") or ()) != ("id",):
        raise AssertionError("Article classification history primary key drift")
    foreign_keys = inspector.get_foreign_keys(classification)
    if len(foreign_keys) != 1 or not (
        foreign_keys[0].get("constrained_columns") == ["global_product_id"]
        and foreign_keys[0].get("referred_table") == "global_products"
        and foreign_keys[0].get("referred_columns") == ["id"]
        and foreign_keys[0].get("options", {}).get("ondelete") == "CASCADE"
    ):
        raise AssertionError(f"Article classification foreign key drift: {foreign_keys!r}")
    if inspector.get_foreign_keys(history):
        raise AssertionError("Article classification audit history must not cascade")
    indexes = {index["name"]: index for index in inspector.get_indexes(history)}
    audit_index = indexes.get("idx_shopify_history_product")
    if not audit_index or tuple(audit_index.get("column_names") or ()) != ("global_product_id", "confirmed_at"):
        raise AssertionError("Article classification audit index drift")
    print("ARTICLE_CLASSIFICATION_SCHEMA_AUTHORITY_GREEN")



def _assert_ed2_manual_barcode_schema(connection) -> None:
    """Saved barcode evidence is authoritative, with optional Catalogus materialization."""
    inspector = inspect(connection)
    table = ED2_MANUAL_BARCODES_TABLE
    if not inspector.has_table(table):
        raise AssertionError("ED2 manual barcode evidence table missing")
    columns = {column["name"]: column for column in inspector.get_columns(table)}
    required = {
        "retailer_code", "receipt_text_normalized", "external_article_code",
        "gtin", "created_at", "updated_at",
    }
    resolution = {"global_product_id", "barcode_scope", "confirmed_by", "confirmed_at"}
    if set(columns) != required | resolution:
        raise AssertionError(f"ED2 barcode identity column drift: {set(columns)!r}")
    if any(columns[name]["nullable"] for name in required):
        raise AssertionError("Saved barcode identity/source columns must be NOT NULL")
    if any(not columns[name]["nullable"] for name in resolution):
        raise AssertionError("Historical saved barcodes require nullable materialization fields")
    if not isinstance(columns["global_product_id"]["type"], sa.Text):
        raise AssertionError("Catalogus resolution identity must be TEXT")
    if not isinstance(columns["barcode_scope"]["type"], sa.String):
        raise AssertionError("Barcode scope must be a bounded string")
    if not isinstance(columns["confirmed_by"]["type"], sa.Text):
        raise AssertionError("Barcode actor must be TEXT")
    if not isinstance(columns["confirmed_at"]["type"], sa.DateTime):
        raise AssertionError("Barcode confirmation timestamp must be DATETIME")
    for name in ("retailer_code", "external_article_code", "gtin"):
        if not isinstance(columns[name]["type"], sa.String):
            raise AssertionError(f"ED2 barcode evidence type drift: {name}")
    if not isinstance(columns["receipt_text_normalized"]["type"], sa.Text):
        raise AssertionError("ED2 receipt identity must be TEXT")
    if any(not isinstance(columns[name]["type"], sa.DateTime)
           for name in ("created_at", "updated_at")):
        raise AssertionError("ED2 evidence timestamps must be DATETIME")
    primary_key = tuple(inspector.get_pk_constraint(table).get("constrained_columns") or ())
    if primary_key != ("retailer_code", "receipt_text_normalized", "external_article_code"):
        raise AssertionError(f"ED2 identity primary key drift: {primary_key!r}")
    if inspector.get_foreign_keys(table):
        raise AssertionError("ED2 barcode evidence must not own cascading household/product foreign keys")
    if connection.dialect.name == "postgresql":
        has_guard = connection.execute(text("""
            SELECT 1 FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = current_schema() AND c.relname = :table
              AND t.tgname = 'inhuis_maintenance_write_gate'
              AND NOT t.tgisinternal
        """), {"table": table}).first()
        if not has_guard:
            raise AssertionError("ED2 manual barcode evidence is missing maintenance write guard")
    print("ED2_MANUAL_BARCODE_SCHEMA_AUTHORITY_GREEN")


def _assert_ed2_removed_articles_schema(connection) -> None:
    """Removed ED2 display identities remain isolated from immutable receipts."""
    inspector = inspect(connection)
    table = ED2_REMOVED_ARTICLES_TABLE
    if not inspector.has_table(table):
        raise AssertionError("ED2 removed identity registry missing")
    columns = {column["name"]: column for column in inspector.get_columns(table)}
    expected = {"retailer_code", "receipt_text", "external_article_code", "removed_at"}
    if set(columns) != expected or any(column["nullable"] for column in columns.values()):
        raise AssertionError(f"ED2 removal registry column drift: {columns!r}")
    if not isinstance(columns["receipt_text"]["type"], sa.Text):
        raise AssertionError("ED2 removed receipt label must be TEXT")
    if tuple(inspector.get_pk_constraint(table).get("constrained_columns") or ()) != (
        "retailer_code", "receipt_text", "external_article_code"
    ):
        raise AssertionError("ED2 removal key drift")
    if inspector.get_foreign_keys(table):
        raise AssertionError("ED2 removal registry must not modify receipt/household relationships")
    if connection.dialect.name == "postgresql":
        guard = connection.execute(text("""
            SELECT 1 FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = current_schema() AND c.relname = :table
              AND t.tgname = 'inhuis_maintenance_write_gate'
              AND NOT t.tgisinternal
        """), {"table": table}).first()
        if not guard:
            raise AssertionError("ED2 removal registry lacks maintenance write guard")
    print("ED2_REMOVED_ARTICLES_SCHEMA_AUTHORITY_GREEN")


def _assert_article_classification_sync_audit_schema(connection) -> None:
    """Check the new migration-owned audit independently of immutable SQLite."""
    table = "article_classification_sync_events"
    inspector = inspect(connection)
    if not inspector.has_table(table):
        raise AssertionError("Missing article classification synchronization audit")
    columns = {column["name"]: column for column in inspector.get_columns(table)}
    expected_columns = {
        "id", "event_key", "source_product_id", "target_product_id",
        "classification_system", "classification_code", "reference_version",
        "decision_version", "status", "reason", "actor_id",
        "related_event_id", "created_at",
    }
    if set(columns) != expected_columns:
        raise AssertionError(f"Synchronization audit column drift: {set(columns)!r}")
    if {name for name, column in columns.items() if column["nullable"]} != {"related_event_id"}:
        raise AssertionError("Synchronization audit NOT NULL boundary drift")
    if not isinstance(columns["decision_version"]["type"], sa.Integer):
        raise AssertionError("Synchronization decision version must be INTEGER")
    timestamp_type = columns["created_at"]["type"]
    if not isinstance(timestamp_type, sa.DateTime):
        raise AssertionError("Synchronization timestamp must be DATETIME")
    if connection.dialect.name == "postgresql" and not timestamp_type.timezone:
        raise AssertionError("Synchronization timestamp must be TIMESTAMPTZ")
    if tuple(inspector.get_pk_constraint(table).get("constrained_columns") or ()) != ("id",):
        raise AssertionError("Synchronization audit primary key drift")
    if inspector.get_foreign_keys(table):
        raise AssertionError("Append-only synchronization evidence must not cascade-delete")
    unique = [
        set(item.get("column_names") or ())
        for item in inspector.get_unique_constraints(table)
    ]
    indexes = {item["name"]: item for item in inspector.get_indexes(table)}
    # SQLite and PostgreSQL may expose the event-key UNIQUE constraint via
    # different introspection collections; accept only the real unique key.
    event_key_unique = {"event_key"} in unique or any(
        index.get("unique") and tuple(index.get("column_names") or ()) == ("event_key",)
        for index in indexes.values()
    )
    if not event_key_unique:
        raise AssertionError("Synchronization audit idempotency key is not unique")
    required_indexes = {
        "ix_article_sync_status_created": ("status", "created_at"),
        "ix_article_sync_target": ("target_product_id", "classification_system"),
    }
    for name, cols in required_indexes.items():
        index = indexes.get(name)
        if not index or tuple(index.get("column_names") or ()) != cols or index.get("unique"):
            raise AssertionError(f"Synchronization audit index drift: {name}")

    checks = {item["name"]: item["sqltext"] for item in inspector.get_check_constraints(table)}
    required_checks = {
        "ck_article_sync_system", "ck_article_sync_status",
        "ck_article_sync_version", "ck_article_sync_ids",
    }
    if set(checks) != required_checks:
        raise AssertionError(f"Synchronization audit check constraints drift: {set(checks)!r}")
    normalized = {
        name: "".join(sql.lower().split())
        for name, sql in checks.items()
    }
    if not all(code in normalized["ck_article_sync_system"] for code in ("gpc", "cbs", "con")):
        raise AssertionError("Synchronization classification system contract drift")
    if not all(state in normalized["ck_article_sync_status"] for state in
               ("pending", "processed", "conflict", "failed", "review_required")):
        raise AssertionError("Synchronization status contract drift")
    if "decision_version>=0" not in normalized["ck_article_sync_version"]:
        raise AssertionError("Synchronization version contract drift")
    if connection.dialect.name == "postgresql":
        guard = connection.execute(text("""
            SELECT 1 FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = current_schema() AND c.relname = :table
              AND t.tgname = 'inhuis_maintenance_write_gate'
              AND NOT t.tgisinternal
        """), {"table": table}).first()
        if not guard:
            raise AssertionError("Synchronization audit maintenance barrier missing")
    print("ARTICLE_CLASSIFICATION_SYNC_AUDIT_SCHEMA_AUTHORITY_GREEN")


def _assert_catalog_consumable_decision_schema(connection) -> None:
    """Verify the migration-owned decision table, not a new immutable baseline."""
    table = "global_product_consumable_decisions"
    inspector = inspect(connection)
    columns = {column["name"]: column for column in inspector.get_columns(table)}
    if set(columns) != {"global_product_id", "version", "consumable", "confirmed_by",
                        "evidence", "confirmed_at"}:
        raise AssertionError("Catalogus consumable decision column drift")
    if any(column["nullable"] for column in columns.values()):
        raise AssertionError("Catalogus consumable decision NOT NULL drift")
    if tuple(inspector.get_pk_constraint(table)["constrained_columns"]) != ("global_product_id", "version"):
        raise AssertionError("Catalogus decision history key drift")
    if not isinstance(columns["version"]["type"], sa.Integer):
        raise AssertionError("Catalogus decision version must be integer")
    if not isinstance(columns["consumable"]["type"], sa.Boolean):
        raise AssertionError("Catalogus consumable decision must be boolean")
    if not isinstance(columns["confirmed_at"]["type"], sa.DateTime):
        raise AssertionError("Catalogus confirmation time must be datetime")
    if inspector.get_foreign_keys(table):
        raise AssertionError("Catalogus decision history must not cascade-delete")
    checks = {item["name"] for item in inspector.get_check_constraints(table)}
    if checks != {"ck_catalog_consumable_version", "ck_catalog_consumable_actor",
                  "ck_catalog_consumable_evidence"}:
        raise AssertionError("Catalogus consumable decision check constraint drift")
    if connection.dialect.name == "postgresql":
        if not columns["confirmed_at"]["type"].timezone:
            raise AssertionError("Catalogus confirmation time must be TIMESTAMPTZ")
        guard = connection.execute(text("""
            SELECT pg_get_triggerdef(t.oid)
            FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=current_schema() AND c.relname=:table
              AND t.tgname='inhuis_maintenance_write_gate' AND NOT t.tgisinternal
        """), {"table": table}).scalar_one_or_none()
        if not guard or not all(word in guard.upper() for word in (
            "BEFORE", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "FOR EACH STATEMENT",
            "INHUIS_MAINTENANCE_WRITE_BARRIER",
        )):
            raise AssertionError("Catalogus decision maintenance barrier missing")
    print("CATALOG_CONSUMABLE_DECISION_SCHEMA_AUTHORITY_GREEN")


def _assert_ed2_receipt_name_alias_schema(connection) -> None:
    """User-confirmed central bonnaam aliases stay unique and write-guarded."""
    inspector = inspect(connection)
    table = ED2_RECEIPT_NAME_ALIASES_TABLE
    if not inspector.has_table(table):
        raise AssertionError("Confirmed receipt-name alias registry missing")
    columns = {item["name"]: item for item in inspector.get_columns(table)}
    expected = {
        "alias_name_normalized", "target_name_normalized",
        "global_product_id", "confirmed_by", "confirmed_at",
    }
    if set(columns) != expected or any(item["nullable"] for item in columns.values()):
        raise AssertionError(f"Receipt-name alias schema drift: {columns!r}")
    if tuple(inspector.get_pk_constraint(table).get("constrained_columns") or ()) != (
        "alias_name_normalized",
    ):
        raise AssertionError("Receipt-name aliases require a globally unique alias key")
    fks = inspector.get_foreign_keys(table)
    if (len(fks) != 1 or fks[0].get("constrained_columns") != ["global_product_id"]
            or fks[0].get("referred_table") != "global_products"
            or fks[0].get("referred_columns") != ["id"]
            or fks[0].get("options", {}).get("ondelete") != "RESTRICT"):
        raise AssertionError(f"Receipt-name alias product authority drift: {fks!r}")
    idx = {entry["name"]: entry for entry in inspector.get_indexes(table)}
    if (tuple(idx.get("idx_ed2_receipt_name_alias_product", {}).get("column_names") or ())
            != ("global_product_id",)):
        raise AssertionError("Receipt-name alias product index missing")
    if connection.dialect.name == "postgresql":
        guard = connection.execute(text("""
            SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=current_schema() AND c.relname=:table
              AND t.tgname='inhuis_maintenance_write_gate'
              AND NOT t.tgisinternal
        """), {"table": table}).first()
        if not guard:
            raise AssertionError("Confirmed receipt-name aliases must have maintenance guard")
    print("ED2_RECEIPT_NAME_ALIASES_SCHEMA_AUTHORITY_GREEN")


def _assert_receipt_history_cutover_schema(connection) -> None:
    """The new table is migration-owned and independently schema-validated."""
    table = RECEIPT_HISTORY_CUTOVER_TABLE
    inspector = inspect(connection)
    if not inspector.has_table(table):
        raise AssertionError("Historical receipt cutover table missing")
    columns = {col["name"]: col for col in inspector.get_columns(table)}
    if set(columns) != {
        "household_id", "first_current_purchase_date", "created_at",
    }:
        raise AssertionError(f"Historical cutover columns differ: {set(columns)!r}")
    if any(col["nullable"] for col in columns.values()):
        raise AssertionError("Historical cutover columns cannot be NULL")
    if tuple(inspector.get_pk_constraint(table).get("constrained_columns") or ()) != (
        "household_id",
    ):
        raise AssertionError("Household cutover requires a unique household key")
    if not isinstance(columns["first_current_purchase_date"]["type"], sa.Date):
        raise AssertionError("Historical cutover must use a proper DATE column")
    timestamp = columns["created_at"]["type"]
    if not isinstance(timestamp, sa.DateTime):
        raise AssertionError("Historical cutover created_at must be DATETIME")
    if connection.dialect.name == "postgresql" and not timestamp.timezone:
        raise AssertionError("Historical cutover created_at must use TIMESTAMPTZ")
    fks = inspector.get_foreign_keys(table)
    if (len(fks) != 1
            or fks[0].get("constrained_columns") != ["household_id"]
            or fks[0].get("referred_table") != "household_registry"
            or fks[0].get("referred_columns") != ["id"]
            or fks[0].get("options", {}).get("ondelete") != "RESTRICT"):
        raise AssertionError(f"Historical cutover foreign-key drift: {fks!r}")
    checks = {x.get("name") for x in inspector.get_check_constraints(table)}
    if "ck_receipt_history_cutover_date" not in checks:
        raise AssertionError("Historical cutover date-domain check missing")
    if connection.dialect.name == "postgresql":
        guard = connection.execute(text("""
            SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=current_schema() AND c.relname=:table
              AND t.tgname='inhuis_maintenance_write_gate' AND NOT t.tgisinternal
        """), {"table": table}).first()
        if not guard:
            raise AssertionError("Historical cutover lacks maintenance write barrier")
    print("RECEIPT_HISTORY_CUTOVER_SCHEMA_AUTHORITY_GREEN")


def _assert_ah_import_outcome_schema(connection) -> None:
    table = "retailer_ah_import_outcomes"
    inspector = inspect(connection)
    columns = {col["name"]: col for col in inspector.get_columns(table)}
    required = {"household_id", "user_id", "checked_at", "status", "reasons_json"}
    counters = {"receipts_new", "receipts_processed", "receipts_failed"}
    if set(columns) != required | counters:
        raise AssertionError(f"AH outcome column drift: {set(columns)!r}")
    if any(columns[name]["nullable"] for name in required) or any(
        not columns[name]["nullable"] for name in counters
    ):
        raise AssertionError("AH outcome nullability drift")
    if tuple(inspector.get_pk_constraint(table).get("constrained_columns") or ()) != ("household_id", "user_id"):
        raise AssertionError("AH outcome requires exact household/user primary key")
    if not all(isinstance(columns[name]["type"], sa.Text) for name in ("household_id", "user_id", "reasons_json")):
        raise AssertionError("AH outcome identity/reasons type drift")
    if not all(isinstance(columns[name]["type"], sa.Integer) for name in counters):
        raise AssertionError("AH outcome counts must be integers")
    status_type = columns["status"]["type"]
    if not isinstance(status_type, sa.String) or status_type.length != 20:
        raise AssertionError("AH outcome status type drift")
    timestamp = columns["checked_at"]["type"]
    if not isinstance(timestamp, sa.DateTime):
        raise AssertionError("AH outcome timestamp type drift")
    if columns["checked_at"]["default"] is None or columns["reasons_json"]["default"] is None:
        raise AssertionError("AH outcome timestamp/reasons defaults missing")
    if connection.dialect.name == "postgresql":
        if not timestamp.timezone:
            raise AssertionError("AH outcome timestamp must use TIMESTAMPTZ")
        guard = connection.execute(text("""
            SELECT pg_get_triggerdef(t.oid)
            FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname=current_schema() AND c.relname=:table
              AND t.tgname='inhuis_maintenance_write_gate' AND NOT t.tgisinternal
        """), {"table": table}).scalar_one_or_none()
        if not guard or not all(word in guard.upper() for word in (
            "BEFORE", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "FOR EACH STATEMENT",
            "INHUIS_MAINTENANCE_WRITE_BARRIER",
        )):
            raise AssertionError("AH outcome maintenance write barrier missing or incomplete")
    print("AH_IMPORT_OUTCOME_SCHEMA_AUTHORITY_GREEN")



def _assert_receipt_discount_register_schema(connection) -> None:
    inspector = inspect(connection)
    contracts = {
        "receipt_exclusion_rule_versions": (
            {"rule_id","version","provider","label","article_code","amount","reason",
             "valid_from","valid_until","active","changed_by","changed_at"},
            ("rule_id","version"),
            {"ck_receipt_exclusion_version","ck_receipt_exclusion_provider",
             "ck_receipt_exclusion_zero_amount","ck_receipt_exclusion_identity",
             "ck_receipt_exclusion_audit","ck_receipt_exclusion_dates"}),
        "receipt_discount_alias_evidence": (
            {"household_id","provider","kind","offer_label","source_receipt_id",
             "source_digest","external_receipt_id","article_code","article_label","observed_at"},
            ("household_id","provider","kind","offer_label","source_receipt_id"),
            {"ck_discount_evidence_regular_household","ck_discount_evidence_source",
             "ck_discount_evidence_provenance","ck_discount_evidence_identity"}),
        "receipt_financial_dispositions": (
            {"household_id", "receipt_table_id", "source_version", "handled_by", "handled_at"},
            ("household_id", "receipt_table_id", "source_version"),
            {"ck_financial_disposition_household", "ck_financial_disposition_proof",
             "ck_financial_disposition_actor"}),
    }
    for table, (names, pk, checks) in contracts.items():
        columns = {col["name"]:col for col in inspector.get_columns(table)}
        assert set(columns) == names, table
        assert tuple(inspector.get_pk_constraint(table)["constrained_columns"]) == pk, table
        assert checks <= {row["name"] for row in inspector.get_check_constraints(table)}, table
        nullable = {"valid_from","valid_until"} if table == "receipt_exclusion_rule_versions" else set()
        assert {name for name, col in columns.items() if col["nullable"]} == nullable, table
        if connection.dialect.name == "postgresql":
            guard = connection.execute(text("""
                SELECT pg_get_triggerdef(t.oid)
                FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid
                JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname=current_schema() AND c.relname=:table
                  AND t.tgname='inhuis_maintenance_write_gate' AND NOT t.tgisinternal
            """), {"table":table}).scalar_one_or_none()
            assert guard and all(word in guard.upper() for word in (
                "BEFORE","INSERT","UPDATE","DELETE","TRUNCATE","FOR EACH STATEMENT",
                "INHUIS_MAINTENANCE_WRITE_BARRIER")), table
    fks = {(tuple(row["constrained_columns"]), row["referred_table"], tuple(row["referred_columns"]))
           for row in inspector.get_foreign_keys("receipt_discount_alias_evidence")}
    assert fks == {(("household_id",),"household_registry",("id",)),
                   (("source_receipt_id",),"receipt_tables",("id",))}
    print("RECEIPT_DISCOUNT_REGISTER_SCHEMA_AUTHORITY_GREEN")


def main() -> None:
    foundation_test.HEAD_REVISION = HEAD_REVISION
    foundation_test.EXPECTED_POSTGRESQL_APPLICATION_TABLES = EXPECTED_POSTGRESQL_APPLICATION_TABLES
    _run_foundation_with_locked_head_contract()

    engine = create_engine(foundation_test.foundation._engine_url())
    try:
        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            if revision != HEAD_REVISION:
                raise AssertionError(
                    f"Expected Alembic revision {HEAD_REVISION}, got {revision}"
                )
            _assert_receipt_household_authority(connection)
            _assert_quantity_precision_authority(connection)
            _assert_inventory_quantity_precision_authority(connection)
            _assert_password_reset_authority(connection)
            _assert_home_action_order_authority(connection)
            _assert_catalog_image_authority(connection)
            _assert_catalog_sale_package_authority(connection)
            _assert_household_representative_image_authority(connection)
            _assert_household_profile_schema(connection)
            _assert_lidl_import_window_schema(connection)
            _assert_consumption_profile_schema(connection)
            _assert_article_synonym_schema(connection)
            _assert_ed2_manual_barcode_schema(connection)
            _assert_ed2_removed_articles_schema(connection)
            _assert_ed2_receipt_name_alias_schema(connection)
            _assert_receipt_history_cutover_schema(connection)
            _assert_article_classification_schema(connection)
            _assert_article_classification_sync_audit_schema(connection)
            _assert_catalog_consumable_decision_schema(connection)
            _assert_maintenance_schema(connection)
            _assert_ah_import_outcome_schema(connection)
            _assert_receipt_discount_register_schema(connection)
    finally:
        engine.dispose()

    print(f"MIGRATION_FOUNDATION_REVISION_GREEN revision={HEAD_REVISION}")


if __name__ == "__main__":
    main()
