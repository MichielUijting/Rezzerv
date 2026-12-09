"""Database-level CBS classification contracts, without a live user database."""
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.services.cbs_classification_service import (
    CBSConcurrentChange,
    CBSDecisionError,
    confirm_cbs_batch,
    remove_cbs_batch,
    search_verified_categories,
    suggest_verified_categories,
    browse_verified_categories,
)

REF = "CBS-ECOICOPv2-2026"
CODE = "011420"


@pytest.fixture()
def database():
    url = os.environ.get("INHUIS_CBS_TEST_DATABASE_URL", "")
    if not url:
        pytest.skip("Expliciete, geisoleerde PostgreSQL-CBS-testdatabase vereist")
    parsed = make_url(url)
    if parsed.get_backend_name() != "postgresql" or not (parsed.database or "").endswith("_cbs_test"):
        raise RuntimeError("CBS-test weigert niet-geisoleerde database")
    owner = create_engine(url)
    schema = "cbs_test_" + uuid4().hex
    with owner.begin() as conn:
        conn.exec_driver_sql(f'CREATE SCHEMA "{schema}"')
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE global_products (id TEXT PRIMARY KEY, name TEXT NOT NULL, status TEXT)")
            conn.exec_driver_sql("""CREATE TABLE cbs_ecoicop_categories (
                cbs_code TEXT NOT NULL, reference_version TEXT NOT NULL, name_nl TEXT,
                parent_code TEXT, level INTEGER, valid_from TEXT, source_url TEXT,
                source_sha256 TEXT, scope_notes TEXT,
                PRIMARY KEY(cbs_code, reference_version))""")
            conn.exec_driver_sql("""CREATE TABLE global_product_cbs_classifications (
                global_product_id TEXT PRIMARY KEY, cbs_code TEXT NOT NULL, reference_version TEXT NOT NULL,
                version INTEGER NOT NULL, is_active BOOLEAN NOT NULL, confirmed_by TEXT NOT NULL,
                confirmation_source TEXT NOT NULL, confirmed_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            conn.exec_driver_sql("""CREATE TABLE global_product_cbs_history (
                id TEXT PRIMARY KEY, global_product_id TEXT NOT NULL, cbs_code TEXT,
                reference_version TEXT NOT NULL, version INTEGER NOT NULL, action TEXT NOT NULL,
                confirmed_by TEXT NOT NULL, confirmation_source TEXT NOT NULL,
                confirmed_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            conn.exec_driver_sql("CREATE TABLE article_synonym_links (left_product_id TEXT, right_product_id TEXT, confirmed_by TEXT)")
            conn.exec_driver_sql("""CREATE TABLE global_product_consumable_decisions (
                global_product_id TEXT NOT NULL, version INTEGER NOT NULL,
                consumable BOOLEAN NOT NULL, confirmed_by TEXT NOT NULL,
                evidence TEXT NOT NULL, confirmed_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(global_product_id, version))""")
            conn.execute(text("INSERT INTO global_products VALUES ('p1','Halfvolle melk','active'),('p2','Magere melk','active')"))
            conn.execute(text("""INSERT INTO cbs_ecoicop_categories
                (cbs_code, reference_version, name_nl, level, valid_from, source_url, source_sha256)
                VALUES ('011420',:ref,'Halfvolle en magere melk',4,'2026-01-01','cbs.nl',:hash)"""),
                {"ref": REF, "hash": "a" * 64})
        yield engine
    finally:
        engine.dispose()
        with owner.begin() as conn:
            conn.exec_driver_sql(f'DROP SCHEMA "{schema}" CASCADE')
        owner.dispose()


def choice(product_id="p1", code=CODE, version=0, name="Halfvolle melk"):
    return {"global_product_id": product_id, "expected_product_name": name,
            "cbs_code": code, "reference_version": REF, "expected_version": version}


def test_explicit_confirmation_is_audited_and_idempotent(database):
    with database.begin() as conn:
        result = confirm_cbs_batch(conn, [choice()], actor_id="frontteam-user")
        assert result == {"confirmed": 1, "unchanged": 0}
    with database.begin() as conn:
        assert confirm_cbs_batch(conn, [choice(version=1)], actor_id="frontteam-user") == {
            "confirmed": 0, "unchanged": 1}
        records = conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_history")).scalar_one()
        assert records == 1
        product = conn.execute(text("SELECT name FROM global_products WHERE id='p1'")).scalar_one()
        assert product == "Halfvolle melk"


def test_same_cbs_code_never_creates_product_equivalence(database):
    with database.begin() as conn:
        assert confirm_cbs_batch(conn, [choice(), choice("p2", name="Magere melk")],
                                 actor_id="superuser")["confirmed"] == 2
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_classifications")).scalar_one() == 2
        assert conn.execute(text("SELECT COUNT(*) FROM global_products")).scalar_one() == 2


def test_unverified_category_rejects_entire_batch(database):
    with pytest.raises(CBSDecisionError, match="geverifieerde"):
        with database.begin() as conn:
            confirm_cbs_batch(conn, [choice(), choice("p2", code="999999", name="Magere melk")],
                              actor_id="superuser")
    with database.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_history")).scalar_one() == 0


def test_stale_product_name_or_version_prevents_writes(database):
    with pytest.raises(CBSConcurrentChange):
        with database.begin() as conn:
            confirm_cbs_batch(conn, [choice(name="Andere naam")], actor_id="frontteam")
    with database.begin() as conn:
        confirm_cbs_batch(conn, [choice()], actor_id="frontteam")
    with pytest.raises(CBSConcurrentChange):
        with database.begin() as conn:
            confirm_cbs_batch(conn, [choice()], actor_id="frontteam")
    with database.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_history")).scalar_one() == 1


def test_deactivation_retains_version_and_immutable_audit_history(database):
    with database.begin() as conn:
        confirm_cbs_batch(conn, [choice()], actor_id="frontteam")
        result = remove_cbs_batch(conn, [
            {"global_product_id": "p1", "expected_product_name": "Halfvolle melk", "expected_version": 1}
        ], actor_id="superuser")
        assert result == {"removed": 1}
        assert conn.execute(text("SELECT is_active FROM global_product_cbs_classifications")).scalar_one() == 0
        assert conn.execute(text("SELECT version FROM global_product_cbs_classifications")).scalar_one() == 2
        actions = conn.execute(text("SELECT action FROM global_product_cbs_history ORDER BY version")).scalars().all()
        assert actions == ["confirmed", "removed"]
        confirm_cbs_batch(conn, [choice(version=2)], actor_id="frontteam")
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_history")).scalar_one() == 3


def test_verified_search_is_read_only_and_never_fabricates_categories(database):
    with database.connect() as conn:
        assert search_verified_categories(conn, "011420")[0]["cbs_code"] == CODE
        assert search_verified_categories(conn, "product buiten de officiële indeling") == []
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_classifications")).scalar_one() == 0


def test_no_actor_duplicate_ids_and_invalid_versions_are_rejected(database):
    with database.begin() as conn:
        for decisions, actor in [([choice()], ""), ([choice(), choice()], "frontteam"),
                                 ([choice(version=True)], "frontteam")]:
            with pytest.raises(CBSDecisionError):
                confirm_cbs_batch(conn, decisions, actor_id=actor)


def test_nonleaf_cbs_category_cannot_be_confirmed_as_product_classification(database):
    with database.begin() as conn:
        conn.execute(text("""
            INSERT INTO cbs_ecoicop_categories
              (cbs_code, reference_version, name_nl, level, valid_from, source_url, source_sha256)
            VALUES ('011400', :ref, 'Melk, andere zuivelproducten en eieren', 3,
                    '2026-01-01', 'cbs.nl', :sha)
        """), {"ref": REF, "sha": "a" * 64})
        conn.execute(text("UPDATE cbs_ecoicop_categories SET parent_code = '011400' WHERE cbs_code = '011420'"))
        with pytest.raises(CBSDecisionError, match="laagste"):
            confirm_cbs_batch(conn, [choice(code="011400")], actor_id="superuser")
        candidates = search_verified_categories(conn, "melk")
        assert any(c["cbs_code"] == "011420" and c["lowest"] and "›" in c["path"] for c in candidates)
        assert any(c["cbs_code"] == "011400" and not c["lowest"] for c in candidates)
    with database.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_history")).scalar_one() == 0


def test_verified_product_word_suggestion_is_read_only_and_leaf_only(database):
    with database.begin() as conn:
        conn.execute(text("""
            INSERT INTO cbs_ecoicop_categories
              (cbs_code, reference_version, name_nl, level, valid_from, source_url, source_sha256)
            VALUES ('011840', :ref, 'Notenpuree, notenboter en notenpasta (ND)', 4,
                    '2026-01-01', 'cbs.nl', :sha)
        """), {"ref": REF, "sha": "a" * 64})
        results = suggest_verified_categories(conn, "100 % pindakaas - JUMBO")
        assert [row["cbs_code"] for row in results] == ["011840"]
        assert results[0]["lowest"] and "Zoeksuggestie" in results[0]["suggestion_reason"]
        assert suggest_verified_categories(conn, "geen herkenbaar product") == []
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_classifications")).scalar_one() == 0


def test_official_browse_preserves_parent_links_and_rejects_unknown_parent(database):
    with database.begin() as conn:
        conn.execute(text("""
            INSERT INTO cbs_ecoicop_categories
              (cbs_code, reference_version, name_nl, level, valid_from, source_url, source_sha256)
            VALUES ('011400', :ref, 'Zuivel', 3, '2026-01-01', 'cbs.nl', :sha)
        """), {"ref": REF, "sha": "a" * 64})
        conn.execute(text("UPDATE cbs_ecoicop_categories SET parent_code='011400' WHERE cbs_code='011420'"))
        assert [r["cbs_code"] for r in browse_verified_categories(conn)] == ["011400"]
        assert not browse_verified_categories(conn)[0]["lowest"]
        child = browse_verified_categories(conn, "011400")
        assert len(child) == 1 and child[0]["lowest"] and child[0]["cbs_code"] == "011420"
        assert "Zuivel" in child[0]["path"]
        with pytest.raises(CBSDecisionError):
            browse_verified_categories(conn, "999999")


def test_catalog_consumable_explicit_false_unknown_and_history(database):
    from app.services.catalog_consumable_classification_service import (
        CatalogConsumableConflict, confirm_catalog_consumable, read_catalog_consumable,
    )
    with database.begin() as conn:
        assert read_catalog_consumable(conn, "p1")["consumable"] is None
        kwargs = dict(product_id="p1", expected_name="Halfvolle melk",
                      actor_id="reviewer", evidence="Verifieerbare productinformatie")
        first = confirm_catalog_consumable(conn, **kwargs, expected_version=0, consumable=False)
        assert first["consumable"] is False
        assert first["version"] == 1 and first["confirmed_by"] == "reviewer"
        assert confirm_catalog_consumable(conn, **kwargs, expected_version=1, consumable=False) == first
        with pytest.raises(CatalogConsumableConflict):
            confirm_catalog_consumable(conn, **kwargs, expected_version=0, consumable=True)
        second = confirm_catalog_consumable(conn, **kwargs, expected_version=1, consumable=True)
        assert second["consumable"] is True and second["version"] == 2
        assert read_catalog_consumable(conn, "p2")["consumable"] is None
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_consumable_decisions")).scalar_one() == 2
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_cbs_classifications")).scalar_one() == 0


def test_catalog_consumable_rejects_missing_proof_stale_name_and_inactive_product(database):
    from app.services.catalog_consumable_classification_service import (
        CatalogConsumableConflict, confirm_catalog_consumable,
    )
    with database.begin() as conn:
        kwargs = dict(product_id="p1", expected_name="Halfvolle melk", expected_version=0,
                      consumable=True, actor_id="reviewer", evidence="Productinformatie")
        for patch in ({"actor_id": ""}, {"evidence": " "}, {"consumable": 1}):
            with pytest.raises(ValueError):
                confirm_catalog_consumable(conn, **{**kwargs, **patch})
        with pytest.raises(CatalogConsumableConflict):
            confirm_catalog_consumable(conn, **{**kwargs, "expected_name": "Andere naam"})
        conn.execute(text("UPDATE global_products SET status='inactive' WHERE id='p1'"))
        with pytest.raises(CatalogConsumableConflict):
            confirm_catalog_consumable(conn, **kwargs)
        assert conn.execute(text("SELECT COUNT(*) FROM global_product_consumable_decisions")).scalar_one() == 0


def test_catalog_consumable_overrides_only_exact_owned_classification_and_audits(database):
    import json
    from app.services.catalog_consumable_classification_service import confirm_catalog_consumable
    from app.services.household_consumable_review import (
        apply_confirmed_catalog_consumable, record_explicit_consumable_review,
        sync_confirmed_catalog_consumables,
    )
    with database.begin() as conn:
        conn.exec_driver_sql("""CREATE TABLE household_articles (
            id TEXT PRIMARY KEY, household_id TEXT, global_product_id TEXT,
            consumable INTEGER, status TEXT, min_stock INTEGER, updated_at TIMESTAMPTZ)""")
        conn.exec_driver_sql("""CREATE TABLE household_article_settings (
            id TEXT PRIMARY KEY, household_article_id TEXT, setting_key TEXT,
            setting_value TEXT, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ,
            UNIQUE(household_article_id, setting_key))""")
        conn.exec_driver_sql("""INSERT INTO household_articles VALUES
            ('a1','home1','p1',1,'active',7,NULL),
            ('a2','home2','p1',1,'active',4,NULL),
            ('a3','home1','p2',1,'active',3,NULL),
            ('a4','home1',NULL,0,'active',2,NULL)""")
        conn.exec_driver_sql("""INSERT INTO household_article_settings
            (id,household_article_id,setting_key,setting_value)
            VALUES ('override','a1','auto_consume_override','preserve')""")
        record_explicit_consumable_review(
            conn, household_id="home1", article_id="a1", actor_id="member",
            consumable=True, expected_state="true",
        )
        confirm_catalog_consumable(
            conn, product_id="p1", expected_name="Halfvolle melk", expected_version=0,
            consumable=False, actor_id="platform-reviewer", evidence="Verifieerbare productinformatie",
        )
        assert not apply_confirmed_catalog_consumable(conn, household_id="home1", article_id="a2")
        assert sync_confirmed_catalog_consumables(conn, household_id="home1") == 1
        assert sync_confirmed_catalog_consumables(conn, household_id="home1") == 0
        assert conn.execute(text("SELECT id,consumable,min_stock FROM household_articles ORDER BY id")).all() == [
            ("a1",0,7), ("a2",1,4), ("a3",1,3), ("a4",0,2),
        ]
        settings = dict(conn.execute(text(
            "SELECT setting_key,setting_value FROM household_article_settings WHERE household_article_id='a1'"
        )).all())
        assert settings["auto_consume_override"] == "preserve"
        history = json.loads(settings["consumable_review_history"])
        assert len(history) == 2 and history[0]["actor_id"] == "member"
        assert history[1]["old"] is True and history[1]["new"] is False
        assert history[1]["previous_provenance"] == "explicit_user"
        assert history[1]["catalog_source"]["global_product_id"] == "p1"
        assert json.loads(settings["consumable_origin"])["actor_id"] == "platform-reviewer"
