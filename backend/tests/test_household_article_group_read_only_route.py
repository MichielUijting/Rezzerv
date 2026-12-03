"""A household settings read must not provision or mutate inventory locations."""
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api import day_article_routes as routes


def test_read_batch_uses_article_view_permission_and_no_location_write():
    fake_conn = MagicMock()
    fake_engine = MagicMock()
    fake_engine.begin.return_value.__enter__.return_value = fake_conn
    requested = [{"id": "article-1", "default_inventory_handling": "DIRECT_CONSUMPTION"}]
    with (
        patch.object(routes, "engine", fake_engine),
        patch.object(routes, "_actor_context", return_value={"household_id": "household-1"}) as actor,
        patch.object(routes, "_require") as require,
        patch.object(routes, "get_default_inventory_handling_batch", return_value=requested) as batch,
        patch.object(routes, "ensure_direct_location") as ensure_location,
    ):
        result = routes.read_article_inventory_handling_batch_route(
            "household-1", {"household_article_ids": ["article-1"]}
        )
        assert result == {"household_id": "household-1", "items": requested}
        actor.assert_called_once_with(fake_conn, "household-1")
        require.assert_called_once_with(fake_conn, actor.return_value, "articles.view")
        batch.assert_called_once_with(fake_conn, "household-1", ["article-1"])
        ensure_location.assert_not_called()
        fake_conn.execute.assert_not_called()


@pytest.mark.parametrize("ids", ["bad", list(range(251))])
def test_read_batch_rejects_invalid_or_oversized_requests(ids):
    with pytest.raises(HTTPException) as denied:
        routes.read_article_inventory_handling_batch_route(
            "household-1", {"household_article_ids": ids}
        )
    assert denied.value.status_code == 400
