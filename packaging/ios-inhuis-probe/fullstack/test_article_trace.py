import unittest
from article_trace import article_scope, proxy_read_scope, safe_client_event, shopping_list_state

class ArticleTraceTests(unittest.TestCase):
    def test_only_three_read_scopes(self):
        for target, scope in (
            ("/api/household-articles/private-id", "article"),
            ("/api/inventory/private-id/article-detail", "article"),
            ("/api/dev/inventory-preview?household_article_id=private-id", "inventory"),
            ("/api/onboarding", "onboarding"),
            ("/api/household-articles/private-id/events", None),
            ("/api/session", None),
        ):
            self.assertEqual(article_scope("GET", target), scope)
            self.assertIsNone(article_scope("POST", target))

    def test_strict_privacy_allowlist(self):
        event = {"scope":"article","phase":"json_done","request":1,"status":200,"elapsed_ms":5}
        self.assertEqual(safe_client_event(event), event)
        for bad in ({**event, "url":"/private"}, {**event,"scope":"private@example.org"},
                    {**event,"phase":"secret"}, {**event,"request":True},
                    {**event,"elapsed_ms":-1}, {**event,"status":600},
                    {**event,"phase":"ui_ready"}):
            self.assertIsNone(safe_client_event(bad))
        self.assertIsNotNone(safe_client_event({**event,"scope":"ui","phase":"ui_loading","status":0}))

    def test_proxy_shopping_scope_is_exact_and_read_only(self):
        for group in ("shopping", "full"):
            self.assertEqual(proxy_read_scope("GET", "/api/shopping-list", group), "shopping_list")
            for target in ("/api/shopping-list/items", "/api/shopping-list?private=value", "/api/session"):
                self.assertIsNone(proxy_read_scope("GET", target, group))
            self.assertIsNone(proxy_read_scope("POST", "/api/shopping-list", group))
        for group in ("native", "account", "inventory", "kassa", "almost"):
            self.assertIsNone(proxy_read_scope("GET", "/api/shopping-list", group))
        self.assertEqual(proxy_read_scope("GET", "/api/onboarding", "native"), "onboarding")
        self.assertIsNone(proxy_read_scope("GET", "/api/onboarding", "shopping"))

    def test_shopping_trace_returns_only_fixed_list_state(self):
        for payload, state in (
            (b'{"items":[],"item_count":0}', "empty"),
            (b'{"items":[{"private":"not logged"}],"item_count":1}', "nonempty"),
            (b'{"items":[],"item_count":1}', "invalid"),
            (b'{"items":[],"item_count":true}', "invalid"),
            (b'{"items":null}', "invalid"),
            (b'<html>private</html>', "invalid"),
            (b' ' * 1_000_001, "oversized"),
        ):
            self.assertEqual(shopping_list_state(payload), state)
        self.assertIsNone(safe_client_event({"scope":"shopping_list","phase":"json_done","request":1,"status":200,"elapsed_ms":1}))
