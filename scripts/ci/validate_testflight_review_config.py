#!/usr/bin/env python3
"""Read-only admission of the canonical Compose overlay, never start a stack.

The resolved config contains credentials. It stays in memory; no output, log,
CI artifact, or diagnostic file may contain that config or the env file.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.testflight_review_runtime import (  # noqa: E402
    ReviewConfigurationError, require, review_name, review_password,
    validate_review_environment,
)

PASSWORD_FIELDS = ("BOOTSTRAP", "MIGRATION", "RUNTIME", "ADMIN")
INPUT_FIELDS = {
    "INHUIS_REVIEW_ID", "INHUIS_REVIEW_ORIGIN", "INHUIS_REVIEW_FRONTEND_PORT",
    "INHUIS_REVIEW_VERSION", "INHUIS_REVIEW_COMMIT",
    *("INHUIS_REVIEW_" + suffix + "_PASSWORD" for suffix in PASSWORD_FIELDS),
}
VOLUME_MOUNTS = {
    "backend": {
        "/root/.u2net": "rezzerv_u2net",
        "/root/.paddlex": "rezzerv_paddlex",
        "/app/secrets": "rezzerv_retailer_secrets",
        "/app/data/retailer-receipts": "rezzerv_retailer_receipts",
        "/app/data/receipts/raw": "rezzerv_receipt_raw",
    },
    "postgres": {"/var/lib/postgresql/data": "rezzerv_postgres"},
    "frontend": {},
}
BIND_MOUNTS = {
    "backend": {"/app/tools": ROOT / "tools"},
    "postgres": {"/docker-entrypoint-initdb.d/10-rezzerv-roles.sh": ROOT / "docker/postgresql/init-roles.sh"},
    "frontend": {},
}
ISOLATED_NETWORK = "review_private"
EDGE_NETWORK = "review_edge"


def read_inputs(path: Path) -> dict[str, str]:
    # Only explicit NAME=value entries; Compose interpolation cannot import
    # shell variables, inherited .env, source paths or arbitrary overrides.
    values = {}
    require(path.is_file() and not path.is_symlink(), "Explicit private review env file required")
    require(not path.resolve().is_relative_to(ROOT), "Keep review credentials outside the repository")
    if os.name == "posix":
        require(path.stat().st_mode & 0o077 == 0, "Review env file permissions must be private")
    require(path.stat().st_size <= 8192, "Review env file too large")
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        require(sep == "=" and key in INPUT_FIELDS and key not in values
                and re.fullmatch(r"[a-zA-Z0-9:./_-]+", value) is not None,
                "Invalid or duplicate review env entry")
        values[key] = value
    require(set(values) == INPUT_FIELDS, "Missing explicit review inputs")
    review_name(values["INHUIS_REVIEW_ID"])
    passwords = {review_password(values[f"INHUIS_REVIEW_{s}_PASSWORD"], s) for s in PASSWORD_FIELDS}
    require(len(passwords) == 4, "Review credentials must be distinct")
    validate_identity(values)
    return values


def validate_identity(values: dict[str, str]) -> None:
    version = (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip()
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        raise ReviewConfigurationError("Exact checkout identity unavailable") from None
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT,
                           check=True, capture_output=True, text=True, timeout=10).stdout
    require(not dirty.strip(), "Review configuration requires a clean exact checkout")
    require(values["INHUIS_REVIEW_VERSION"] == version
            and re.fullmatch(r"[0-9a-f]{40}", head) is not None
            and values["INHUIS_REVIEW_COMMIT"] == head,
            "Review version or commit differs from this checkout")
    port = values["INHUIS_REVIEW_FRONTEND_PORT"]
    require(port.isascii() and port.isdecimal() and 1024 <= int(port) <= 65535
            and str(int(port)) == port, "Invalid review loopback port")


def candidate_image_labels(values: dict[str, str]) -> dict[str, str]:
    return {"org.opencontainers.image.version": values["INHUIS_REVIEW_VERSION"],
            "org.opencontainers.image.revision": values["INHUIS_REVIEW_COMMIT"]}


def validate_resolved(model: dict, values: dict[str, str]) -> None:
    name = review_name(values["INHUIS_REVIEW_ID"])
    require(model.get("name") == name, "Wrong Compose project identity")
    services = model.get("services", {})
    require(set(services) == {"backend", "frontend", "postgres"}, "Unexpected review service set")
    networks = model.get("networks", {})
    require(set(networks) == {ISOLATED_NETWORK, EDGE_NETWORK}, "Unexpected review network set")
    for key in networks:
        network = networks[key]
        require(network.get("name") == f"{name}_{key}" and not network.get("external")
                and network.get("driver", "bridge") == "bridge"
                and not network.get("driver_opts"), "External or non-isolated review network")
    require(networks[ISOLATED_NETWORK].get("internal") is True
            and not networks[EDGE_NETWORK].get("internal"), "Review network isolation mismatch")
    expected_volumes = {v for mounts in VOLUME_MOUNTS.values() for v in mounts.values()}
    volumes = model.get("volumes", {})
    require(set(volumes) == expected_volumes, "Unexpected review volume set")
    for key, volume in volumes.items():
        require(volume.get("name") == f"{name}_{key}" and not volume.get("external")
                and not volume.get("driver_opts") and volume.get("driver", "local") == "local",
                "Foreign or externally backed review volume")

    for key, service in services.items():
        require(not any(service.get(field) for field in (
            "network_mode", "container_name", "privileged", "devices", "volumes_from",
            "cap_add", "extra_hosts", "env_file", "pid", "ipc", "secrets", "configs",
        )), "Unsafe review service override: " + key)
        expected_networks = {ISOLATED_NETWORK, EDGE_NETWORK} if key == "frontend" else {ISOLATED_NETWORK}
        require(set((service.get("networks") or {})) == expected_networks, "Service network mismatch: " + key)
        ports = service.get("ports") or []
        if key == "frontend":
            require(len(ports) == 1, "Review frontend must have one loopback port")
            port = ports[0]
            require(port.get("host_ip") == "127.0.0.1" and str(port.get("target")) == "80"
                    and str(port.get("published")) == values["INHUIS_REVIEW_FRONTEND_PORT"]
                    and port.get("protocol", "tcp") == "tcp", "Review frontend is not loopback-only")
        else:
            require(not ports, "Review backend/database ports may not be published")
        actual = service.get("volumes") or []
        expected = set(VOLUME_MOUNTS[key]) | set(BIND_MOUNTS[key])
        require(len(actual) == len(expected) and {m.get("target") for m in actual} == expected,
                "Unexpected review mount: " + key)
        for mount in actual:
            target = mount["target"]
            if target in VOLUME_MOUNTS[key]:
                require(mount.get("type") == "volume" and mount.get("source") == VOLUME_MOUNTS[key][target]
                        and not (mount.get("volume") or {}).get("subpath"), "Foreign review data mount")
            else:
                require(mount.get("type") == "bind" and mount.get("read_only") is True
                        and Path(mount.get("source", "")).resolve() == BIND_MOUNTS[key][target].resolve(),
                        "Unexpected review source mount")

    backend = services["backend"]["environment"]
    result = validate_review_environment(backend)
    require(result == {"instance": values["INHUIS_REVIEW_ID"], "database": name,
                       "origin": values["INHUIS_REVIEW_ORIGIN"]}, "Review backend identity mismatch")
    postgres = services["postgres"]["environment"]
    for key, expected in {
        "POSTGRES_DB": name, "POSTGRES_USER": "inhuis_review_bootstrap",
        "POSTGRES_PASSWORD": values["INHUIS_REVIEW_BOOTSTRAP_PASSWORD"],
        "REZZERV_POSTGRES_MIGRATION_USER": "inhuis_review_migrator",
        "REZZERV_POSTGRES_MIGRATION_PASSWORD": values["INHUIS_REVIEW_MIGRATION_PASSWORD"],
        "REZZERV_POSTGRES_RUNTIME_USER": "inhuis_review_app",
        "REZZERV_POSTGRES_RUNTIME_PASSWORD": values["INHUIS_REVIEW_RUNTIME_PASSWORD"],
    }.items():
        require(postgres.get(key) == expected, "Review PostgreSQL configuration mismatch: " + key)
    require(backend["DATABASE_URL"] == f"postgresql://inhuis_review_app:{postgres['REZZERV_POSTGRES_RUNTIME_PASSWORD']}@postgres:5432/{name}"
            and backend["MIGRATION_DATABASE_URL"] == f"postgresql://inhuis_review_migrator:{postgres['REZZERV_POSTGRES_MIGRATION_PASSWORD']}@postgres:5432/{name}"
            and backend["REZZERV_SUPERGEBRUIKER_PASSWORD"] == values["INHUIS_REVIEW_ADMIN_PASSWORD"],
            "Review backend credentials mismatch")
    require(services["postgres"].get("image") == "postgres:17-alpine", "Unexpected PostgreSQL image")
    require(services["backend"].get("depends_on", {}).get("postgres", {}).get("condition") == "service_healthy",
            "Missing canonical database readiness dependency")
    for key in ("backend", "frontend"):
        build = services[key].get("build", {})
        require(Path(build.get("context", "")).resolve() == (ROOT / key).resolve()
                and build.get("dockerfile", "Dockerfile") == "Dockerfile"
                and build.get("labels") == candidate_image_labels(values),
                "Unexpected review build source: " + key)
    args = services["frontend"]["build"].get("args", {})
    require(args.get("REZZERV_VERSION") == values["INHUIS_REVIEW_VERSION"]
            and args.get("REZZERV_COMMIT") == values["INHUIS_REVIEW_COMMIT"], "Frontend candidate mismatch")


def render_and_validate(env_file: Path) -> tuple[dict, dict[str, str]]:
    values = read_inputs(env_file)
    # Pass a private snapshot with only the validated inputs, not the process
    # environment or an implicit repository .env. No Docker daemon call / up.
    with tempfile.TemporaryDirectory(prefix="inhuis-review-config-") as tmp:
        snapshot = Path(tmp) / "review.env"
        fd = os.open(snapshot, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write("".join(f"{key}={value}\n" for key, value in values.items()))
        allowed = {"PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "WINDIR", "TMP", "TEMP", "TMPDIR", "LANG", "LC_ALL"}
        environment = {k: v for k, v in os.environ.items() if k.upper() in allowed}
        command = ["docker", "compose", "--project-directory", str(ROOT),
                   "--env-file", str(snapshot), "--project-name", review_name(values["INHUIS_REVIEW_ID"]),
                   "-f", "docker-compose.yml", "-f", "docker-compose.postgresql.yml",
                   "-f", "docker-compose.testflight-review.yml", "--profile", "postgresql",
                   "config", "--format", "json"]
        try:
            completed = subprocess.run(command, cwd=ROOT, env=environment, check=True,
                                       capture_output=True, text=True, timeout=30)
            model = json.loads(completed.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            raise ReviewConfigurationError("Compose config rendering failed; no stack started") from None
        validate_resolved(model, values)
    return model, values


def fixture_inputs() -> dict[str, str]:
    return {
        "INHUIS_REVIEW_ID": "reviewfixture123",
        "INHUIS_REVIEW_ORIGIN": "https://review.example.com",
        "INHUIS_REVIEW_FRONTEND_PORT": "18180",
        "INHUIS_REVIEW_VERSION": (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip(),
        "INHUIS_REVIEW_COMMIT": subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
                                               capture_output=True, text=True).stdout.strip(),
        **{f"INHUIS_REVIEW_{s}_PASSWORD": secrets.token_hex(32) for s in PASSWORD_FIELDS},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--env-file", type=Path)
    group.add_argument("--ci-fixture", action="store_true", help="Render only using ephemeral random synthetic credentials")
    args = parser.parse_args()
    try:
        if args.ci_fixture:
            with tempfile.TemporaryDirectory(prefix="inhuis-review-fixture-") as tmp:
                path = Path(tmp) / "review.env"
                path.write_text("".join(f"{k}={v}\n" for k, v in fixture_inputs().items()), encoding="utf-8")
                path.chmod(0o600)
                render_and_validate(path)
        else:
            render_and_validate(args.env_file)
    except ReviewConfigurationError as exc:
        parser.exit(1, f"REVIEW_CONFIG_REJECTED: {exc}\n")
    except (KeyError, TypeError, OSError, ValueError, subprocess.SubprocessError):
        parser.exit(1, "REVIEW_CONFIG_REJECTED: malformed or unavailable input\n")
    print("INHUIS_TESTFLIGHT_REVIEW_CONFIG_GREEN (configuration only; no runtime or deployment)")


if __name__ == "__main__":
    main()
