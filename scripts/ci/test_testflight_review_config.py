"""Cheap negative contracts for the exact shared review config validator."""
import os
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

import validate_testflight_review_config as review
from app.testflight_review_runtime import EMPTY_EXTERNAL_KEYS, ReviewConfigurationError, validate_review_environment


def fixture():
    # Synthetic distinct strings only; not real secrets or provisioned accounts.
    values = {
        "INHUIS_REVIEW_ID": "fixtureonly1234",
        "INHUIS_REVIEW_ORIGIN": "https://review.example.com",
        "INHUIS_REVIEW_FRONTEND_PORT": "18180",
        "INHUIS_REVIEW_VERSION": "Rezzerv-MVP-v01.12.568",
        "INHUIS_REVIEW_COMMIT": "a" * 40,
        "INHUIS_REVIEW_BOOTSTRAP_PASSWORD": "0123456789abcdef" * 4,
        "INHUIS_REVIEW_MIGRATION_PASSWORD": "123456789abcdef0" * 4,
        "INHUIS_REVIEW_RUNTIME_PASSWORD": "23456789abcdef01" * 4,
        "INHUIS_REVIEW_ADMIN_PASSWORD": "3456789abcdef012" * 4,
    }
    name = review.review_name(values["INHUIS_REVIEW_ID"])
    origin = values["INHUIS_REVIEW_ORIGIN"]
    backend = {
        "REZZERV_ENV": "testflight-review",
        "REZZERV_REVIEW_INSTANCE_ID": values["INHUIS_REVIEW_ID"],
        "DATABASE_URL": f"postgresql://inhuis_review_app:{values['INHUIS_REVIEW_RUNTIME_PASSWORD']}@postgres:5432/{name}",
        "MIGRATION_DATABASE_URL": f"postgresql://inhuis_review_migrator:{values['INHUIS_REVIEW_MIGRATION_PASSWORD']}@postgres:5432/{name}",
        "REZZERV_SUPERGEBRUIKER_PASSWORD": values["INHUIS_REVIEW_ADMIN_PASSWORD"],
        "REZZERV_DATASTORE_POLICY": "postgresql-only", "REZZERV_SESSION_COOKIE_SECURE": "true",
        "REZZERV_SESSION_COOKIE_SAMESITE": "lax", "REZZERV_PROVISION_TEST_HOUSEHOLD_ZERO": "true",
        "REZZERV_EMAIL_ENABLED": "false", "REZZERV_RECEIPT_EMAIL_DOMAIN": "example.invalid",
        "REZZERV_RETAILER_ACCOUNT_KEY_PATH": "/app/secrets/retailer_accounts.key",
        **{key: "" for key in EMPTY_EXTERNAL_KEYS},
        **{key: origin for key in ("REZZERV_APP_BASE_URL", "REZZERV_INVITATION_BASE_URL",
                                  "REZZERV_INVITATION_AUTO_BASE_URL", "REZZERV_BACKEND_PUBLIC_URL")},
    }
    db = {
        "POSTGRES_DB": name, "POSTGRES_USER": "inhuis_review_bootstrap",
        "POSTGRES_PASSWORD": values["INHUIS_REVIEW_BOOTSTRAP_PASSWORD"],
        "REZZERV_POSTGRES_MIGRATION_USER": "inhuis_review_migrator",
        "REZZERV_POSTGRES_MIGRATION_PASSWORD": values["INHUIS_REVIEW_MIGRATION_PASSWORD"],
        "REZZERV_POSTGRES_RUNTIME_USER": "inhuis_review_app",
        "REZZERV_POSTGRES_RUNTIME_PASSWORD": values["INHUIS_REVIEW_RUNTIME_PASSWORD"],
    }
    services = {}
    for key in ("backend", "postgres", "frontend"):
        services[key] = {
            "networks": {network: {} for network in
                         (("review_private", "review_edge") if key == "frontend" else ("review_private",))},
            "volumes": [
                {"type": "volume", "source": volume, "target": target}
                for target, volume in review.VOLUME_MOUNTS[key].items()
            ] + [{"type": "bind", "source": str(source), "target": target, "read_only": True}
                 for target, source in review.BIND_MOUNTS[key].items()],
        }
    services["backend"].update(environment=backend, build={"context": str(review.ROOT / "backend"), "labels": review.candidate_image_labels(values)},
                               depends_on={"postgres": {"condition": "service_healthy"}})
    services["postgres"].update(environment=db, image="postgres:17-alpine")
    services["frontend"].update(
        ports=[{"host_ip": "127.0.0.1", "target": 80, "published": "18180", "protocol": "tcp"}],
        build={"context": str(review.ROOT / "frontend"), "labels": review.candidate_image_labels(values), "args": {
            "REZZERV_VERSION": values["INHUIS_REVIEW_VERSION"], "REZZERV_COMMIT": values["INHUIS_REVIEW_COMMIT"],
        }},
    )
    model = {
        "name": name, "services": services,
        "networks": {"review_private": {"name": name + "_review_private", "internal": True},
                     "review_edge": {"name": name + "_review_edge"}},
        "volumes": {v: {"name": name + "_" + v} for mounts in review.VOLUME_MOUNTS.values() for v in mounts.values()},
    }
    return model, values


class ReviewConfigTests(unittest.TestCase):
    def test_valid_config_and_normal_runtime_unchanged(self):
        model, values = fixture()
        self.assertIsNone(validate_review_environment({}))
        self.assertIsNone(validate_review_environment({"REZZERV_ENV": "test"}))
        review.validate_resolved(model, values)

    def test_runtime_rejects_wrong_database_default_password_and_external_credentials(self):
        model, _ = fixture()
        env = model["services"]["backend"]["environment"]
        for key, value in (
            ("DATABASE_URL", env["DATABASE_URL"].replace("@postgres:", "@production:")),
            ("MIGRATION_DATABASE_URL", env["MIGRATION_DATABASE_URL"].replace("/inhuis_testflight_", "/production_")),
            ("REZZERV_SUPERGEBRUIKER_PASSWORD", "default"),
            ("REZZERV_SESSION_COOKIE_SECURE", "false"),
            ("REZZERV_ENV", "production"),
            ("REZZERV_REVIEW_INSTANCE_ID", ""),
            ("REZZERV_EMAIL_ENABLED", "true"),
            ("REZZERV_RESEND_API_KEY", "synthetic-should-not-be-used"),
            ("REZZERV_RETAILER_ACCOUNT_KEY", "synthetic-should-not-be-used"),
            ("REZZERV_APP_BASE_URL", "http://review.example.com"),
            ("REZZERV_INVITATION_BASE_URL", "https://other.example.com"),
        ):
            with self.subTest(key=key), self.assertRaises(ReviewConfigurationError) as error:
                validate_review_environment({**env, key: value})
            if value and len(value) > 10:
                self.assertNotIn(value, str(error.exception))

    def test_resolved_model_rejects_public_port_external_network_and_shared_storage(self):
        for mutation in (
            lambda m: m.update(name="rezzerv"),
            lambda m: m["services"]["backend"].update(ports=[{"target": 8000, "published": "8011"}]),
            lambda m: m["services"]["postgres"].update(ports=[{"target": 5432, "published": "5432"}]),
            lambda m: m["services"]["frontend"]["ports"][0].update(host_ip="0.0.0.0"),
            lambda m: m["networks"]["review_private"].update(internal=False),
            lambda m: m["networks"]["review_private"].update(external=True),
            lambda m: m["services"]["backend"]["networks"].update(review_edge={}),
            lambda m: m["volumes"]["rezzerv_postgres"].update(name="rezzerv_postgres"),
            lambda m: m["volumes"]["rezzerv_retailer_receipts"].update(external=True),
            lambda m: m["services"]["backend"]["volumes"][0].update(source="foreign_data"),
            lambda m: m["services"]["postgres"]["volumes"].append({"type": "bind", "source": "/prod", "target": "/copy"}),
            lambda m: m["services"]["backend"].update(privileged=True),
            lambda m: m["services"]["frontend"]["build"]["args"].update(REZZERV_COMMIT="wrong"),
            lambda m: m["services"]["backend"]["build"]["labels"].update({"org.opencontainers.image.revision": "wrong"}),
            lambda m: m["services"]["postgres"]["environment"].update(POSTGRES_PASSWORD="default"),
        ):
            model, values = fixture()
            mutation(model)
            with self.assertRaises(ReviewConfigurationError):
                review.validate_resolved(model, values)

    def test_actual_database_entrypoints_stop_before_engine_initialization(self):
        for module in ("app.db", "app.migration_db"):
            result = subprocess.run([sys.executable, "-c", f"import {module}"], cwd=review.ROOT,
                                    env={**os.environ, "PYTHONPATH": str(review.ROOT / "backend"),
                                         "REZZERV_ENV": "testflight-review",
                                         "REZZERV_REVIEW_INSTANCE_ID": "fixtureonly1234",
                                         "DATABASE_URL": "postgresql://not-approved"},
                                    text=True, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Review database must be the dedicated local PostgreSQL service", result.stderr)
            self.assertNotIn("not-approved", result.stderr)

    def test_explicit_input_file_refuses_shell_or_extra_overrides(self):
        _, values = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.env"
            content = "".join(f"{key}={value}\n" for key, value in values.items())
            path.write_text(content, encoding="utf-8")
            path.chmod(0o600)
            with patch.object(review, "validate_identity"):
                self.assertEqual(review.read_inputs(path), values)
                for extra in ("COMPOSE_PROJECT_NAME=production\n", "INHUIS_REVIEW_ID=duplicate\n",
                              "DATABASE_URL=production\n"):
                    path.write_text(content + extra, encoding="utf-8")
                    with self.assertRaises(ReviewConfigurationError):
                        review.read_inputs(path)
                path.write_text(content.replace("https://review.example.com", "${PRODUCTION_ORIGIN}"),
                                encoding="utf-8")
                with self.assertRaises(ReviewConfigurationError):
                    review.read_inputs(path)
                path.write_text(content, encoding="utf-8")
                if os.name == "posix":
                    path.chmod(0o644)
                    with self.assertRaises(ReviewConfigurationError):
                        review.read_inputs(path)


if __name__ == "__main__":
    unittest.main()
