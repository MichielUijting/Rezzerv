"""CI-only regular stock rows for native iOS mobile pagination authority."""
import os
from sqlalchemy import text
from app.testing.postgresql_onboarding_selftest_fixture import create_postgresql_runtime_test_engine

HOUSEHOLD_ID = "p0-unpacking-household"
PREFIX = "ios-ci-inventory-page-"
NAME = "iOS Voorraadproef"

def isolated_environment(env):
    return (env.get("GITHUB_ACTIONS") == "true"
            and (env.get("RUNNER_OS") == "macOS"
                 or (env.get("RUNNER_OS") == "Linux" and env.get("IOS_CI_STARTUP_ONLY") == "true"))
            and env.get("REZZERV_ENV") == "test"
            and env.get("POSTGRES_DB") == "inhuis_ios_ci"
            and "127.0.0.1:15432/inhuis_ios_ci" in env.get("DATABASE_URL", ""))


def prepare():
    if not isolated_environment(os.environ):
        raise RuntimeError("Refusing inventory seeding outside isolated iOS CI")
    engine = create_postgresql_runtime_test_engine()
    try:
        if engine.dialect.name != "postgresql":
            raise RuntimeError("Expected PostgreSQL")
        with engine.begin() as conn:
            user = str(conn.execute(text("SELECT current_user")).scalar_one())
            create = bool(conn.execute(text(
                "SELECT has_schema_privilege(current_user, 'public', 'CREATE')")).scalar_one())
            if user != "rezzerv_app" or create:
                raise RuntimeError("Unexpected iOS fixture database role")
            for index in range(1, 13):
                name = f"{NAME} {index:02d}"
                aid = f"{PREFIX}article-{index:02d}"
                iid = f"{PREFIX}stock-{index:02d}"
                conn.execute(text("""
                    INSERT INTO household_articles(
                      id,household_id,naam,consumable,status,updated_at)
                    VALUES (:id,:h,:name,0,'active',CURRENT_TIMESTAMP)
                    ON CONFLICT (id) DO UPDATE SET
                      naam=EXCLUDED.naam,updated_at=CURRENT_TIMESTAMP
                """),{"id":aid,"h":HOUSEHOLD_ID,"name":name})
                conn.execute(text("""
                    INSERT INTO inventory(
                      id,naam,aantal,household_id,household_article_id,
                      space_id,sublocation_id,status,updated_at)
                    VALUES (:id,:name,2,:h,:aid,NULL,NULL,'active',CURRENT_TIMESTAMP)
                    ON CONFLICT (id) DO UPDATE SET
                      aantal=2,updated_at=CURRENT_TIMESTAMP
                """),{"id":iid,"name":name,"h":HOUSEHOLD_ID,"aid":aid})
            n=conn.execute(text("""
                SELECT COUNT(*) FROM inventory WHERE household_id=:h
                AND id LIKE 'ios-ci-inventory-page-stock-%' AND aantal=2
            """),{"h":HOUSEHOLD_ID}).scalar_one()
            if n != 12:
                raise AssertionError(f"Expected 12 synthetic inventory rows, found {n}")
        return {"count":12,"last_article_id":f"{PREFIX}article-12","last_name":f"{NAME} 12"}
    finally:
        engine.dispose()
