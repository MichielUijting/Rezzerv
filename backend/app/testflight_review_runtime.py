"""Technical admission guard for the explicitly isolated review runtime.

The same pure configuration contract is used before schema migration and by
the read-only resolved Compose validator. It does not claim data isolation.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import urlsplit


REVIEW_ENV = "testflight-review"
REVIEW_ID = re.compile(r"[a-z0-9]{12,40}")
# Independent 256-bit hex credentials avoid ambiguous URL interpolation.
PASSWORD = re.compile(r"[0-9a-f]{64}")
EMPTY_EXTERNAL_KEYS = (
    "REZZERV_RESEND_API_KEY", "REZZERV_RESEND_WEBHOOK_SECRET",
    "REZZERV_NOTIFICATION_FROM_EMAIL", "REZZERV_GS1_MPM_SHARE_BASE_URL",
    "REZZERV_GS1_MPM_SHARE_API_KEY", "REZZERV_RETAILER_ACCOUNT_KEY",
    "REZZERV_IN_HUIS_DEMO_SCANNER_BASE_URL", "REZZERV_IN_HUIS_DEMO_SCANNER_API_KEY",
)


class ReviewConfigurationError(ValueError):
    """Configuration rejected; messages must not disclose input values."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ReviewConfigurationError(message)


def review_name(instance: str) -> str:
    require(isinstance(instance, str) and REVIEW_ID.fullmatch(instance) is not None,
            "Invalid review instance identity")
    return "inhuis_testflight_" + instance


def review_password(value: str, field: str) -> str:
    require(isinstance(value, str) and PASSWORD.fullmatch(value) is not None,
            "Missing or invalid dedicated credential: " + field)
    # Reject obvious placeholder/demo credentials even when length is correct.
    require(len(set(value)) >= 8, "Non-random-looking review credential: " + field)
    return value


def review_db_password(value: str, role: str, name: str) -> str:
    prefix = f"postgresql://{role}:"
    suffix = f"@postgres:5432/{name}"
    require(isinstance(value, str) and value.startswith(prefix) and value.endswith(suffix),
            "Review database must be the dedicated local PostgreSQL service: " + role)
    return review_password(value[len(prefix):-len(suffix)], role)


def validate_review_environment(env: Mapping[str, str]) -> dict[str, str] | None:
    """No effect on existing desktop/mobile/CI runtimes without review opt-in."""
    mode = env.get("REZZERV_ENV", "")
    instance = env.get("REZZERV_REVIEW_INSTANCE_ID", "")
    if mode != REVIEW_ENV and not instance:
        return None
    require(mode == REVIEW_ENV, "Review runtime marker mismatch")
    name = review_name(instance)
    runtime = review_db_password(env.get("DATABASE_URL", ""), "inhuis_review_app", name)
    migration = review_db_password(env.get("MIGRATION_DATABASE_URL", ""), "inhuis_review_migrator", name)
    admin = review_password(env.get("REZZERV_SUPERGEBRUIKER_PASSWORD", ""), "review admin")
    require(len({runtime, migration, admin}) == 3, "Review credentials must be distinct")
    for key, expected in {
        "REZZERV_DATASTORE_POLICY": "postgresql-only",
        "REZZERV_SESSION_COOKIE_SECURE": "true",
        "REZZERV_SESSION_COOKIE_SAMESITE": "lax",
        "REZZERV_PROVISION_TEST_HOUSEHOLD_ZERO": "true",
        "REZZERV_EMAIL_ENABLED": "false",
        "REZZERV_RECEIPT_EMAIL_DOMAIN": "example.invalid",
        "REZZERV_RETAILER_ACCOUNT_KEY_PATH": "/app/secrets/retailer_accounts.key",
    }.items():
        require(env.get(key) == expected, "Unsafe review setting: " + key)
    for key in EMPTY_EXTERNAL_KEYS:
        require(env.get(key) == "", "External integration is not disabled: " + key)

    origin = env.get("REZZERV_APP_BASE_URL", "")
    try:
        url = urlsplit(origin)
        valid_origin = (
            url.scheme == "https" and url.hostname and "." in url.hostname
            and url.netloc == url.hostname and not url.path and not url.query and not url.fragment
            and origin == "https://" + url.hostname
            and re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", url.hostname)
            and ".." not in url.hostname
            and not url.hostname.endswith((".localhost", ".local", ".internal", ".test", ".invalid", ".onion"))
            and re.search(r"\.[a-z][a-z0-9-]*$", url.hostname)
        )
    except (ValueError, TypeError):
        valid_origin = False
    require(bool(valid_origin), "Explicit HTTPS review origin required")
    for key in ("REZZERV_INVITATION_BASE_URL", "REZZERV_INVITATION_AUTO_BASE_URL", "REZZERV_BACKEND_PUBLIC_URL"):
        require(env.get(key) == origin, "Review origin mismatch: " + key)
    # No credentials are returned or logged.
    return {"instance": instance, "database": name, "origin": origin}
