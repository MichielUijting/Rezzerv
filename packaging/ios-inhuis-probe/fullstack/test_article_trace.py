import unittest
from article_trace import article_scope, safe_client_event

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
