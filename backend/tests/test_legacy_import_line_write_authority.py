"""All legacy import-line read/write routes require current household authority."""
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from app import main


def _engine(row):
    conn = MagicMock()
    conn.execute.return_value.mappings.return_value.first.return_value = row
    engine = MagicMock()
    engine.begin.return_value.__enter__.return_value = conn
    return engine, conn


@pytest.mark.parametrize("kind", ["search", "candidates", "map", "target", "complete"])
def test_foreign_household_denied_before_import_line_side_effects(monkeypatch, kind):
    engine, conn = _engine({
        "id": "line-1", "batch_id": "batch-1", "household_id": "other-house",
        "external_line_ref": "mock:line-1",
    })
    monkeypatch.setattr(main, "engine", engine)
    def deny(token, household_id):
        assert token == "foreign-token"
        assert household_id == "other-house"
        raise HTTPException(status_code=403, detail="Ander huishouden")
    monkeypatch.setattr(main, "require_household_context", deny)
    with pytest.raises(HTTPException) as exc:
        if kind == "search":
            main.search_purchase_import_line_external_product_candidates("line-1", authorization="foreign-token")
        elif kind == "candidates":
            main.get_purchase_import_line_external_product_candidates("line-1", authorization="foreign-token")
        elif kind == "map":
            main.map_purchase_import_line(
                "line-1", main.MapLineRequest(household_article_id=None),
                authorization="foreign-token",
            )
        elif kind == "target":
            main.set_purchase_import_line_target_location(
                "line-1", main.TargetLocationRequest(target_location_id=None),
                authorization="foreign-token",
            )
        else:
            main.complete_purchase_import_batch_review("batch-1", authorization="foreign-token")
    assert exc.value.status_code == 403
    assert conn.execute.call_count == 1, "The permission check must precede writes"


@pytest.mark.parametrize("kind", ["search", "map", "target", "complete"])
def test_viewer_cannot_modify_legacy_import_items(monkeypatch, kind):
    engine, conn = _engine({
        "id": "line-1", "batch_id": "batch-1", "household_id": "home-1",
    })
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "require_household_context",
                        lambda *_args: {"display_role": "viewer"})
    with pytest.raises(HTTPException) as exc:
        if kind == "search":
            main.search_purchase_import_line_external_product_candidates("line-1", authorization="viewer")
        elif kind == "map":
            main.map_purchase_import_line(
                "line-1", main.MapLineRequest(household_article_id=None), authorization="viewer",
            )
        elif kind == "target":
            main.set_purchase_import_line_target_location(
                "line-1", main.TargetLocationRequest(target_location_id=None), authorization="viewer",
            )
        else:
            main.complete_purchase_import_batch_review("batch-1", authorization="viewer")
    assert exc.value.status_code == 403
    assert conn.execute.call_count == 1
