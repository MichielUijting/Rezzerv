from pathlib import Path
import unittest

from apk_owner_comment_dispatch import request
from test_f7_owner_comment_dispatch import API as F7API, event as f7_event, REPO, SHA, BASE, BRANCH


def event():
    value = f7_event()
    value["comment"]["body"] = "/inhuis-apk " + SHA
    return value


class API(F7API):
    def __init__(self):
        super().__init__()
        self.artifacts = []

    def __call__(self, method, endpoint, payload=None):
        if "/artifacts?" in endpoint:
            return {"artifacts": self.artifacts}
        return super().__call__(method, endpoint, payload)


class ApkCommandTests(unittest.TestCase):
    def rejected(self, ev, api):
        with self.assertRaises(ValueError):
            request(ev, REPO, api)
        self.assertEqual(api.posts, [])

    def test_exact_dispatch(self):
        api = API()
        self.assertEqual(request(event(), REPO, api), "APK_OWNER_COMMAND_DISPATCH_ACCEPTED")
        self.assertEqual(api.posts, [
            ("repos/owner/repo/actions/workflows/android-inhuis-testapp.yml/dispatches",
             {"ref": BRANCH, "inputs": {"candidate_sha": SHA}})])
        self.assertTrue(api.pr["draft"])

    def test_owner_and_command_validation(self):
        for key, value in (("id", 18), ("login", "other"), ("type", "Bot")):
            ev = event()
            ev["comment"]["user"][key] = value
            self.rejected(ev, API())
        for body in ("/inhuis-apk " + SHA + "; id", "/inhuis-apk " + SHA[:-1],
                     "/inhuis-f7 " + SHA, "/inhuis-apk " + SHA + "\nextra"):
            ev = event()
            ev["comment"]["body"] = body
            self.rejected(ev, API())
        ev = event()
        ev["comment"]["author_association"] = "COLLABORATOR"
        self.rejected(ev, API())

    def test_candidate_and_preflight(self):
        for section, key, value in (
            ("head", "sha", "c" * 40), ("head", "repo", {"full_name": "fork/repo"}),
            ("base", "sha", "c" * 40), ("head", "ref", "main")):
            api = API()
            api.pr[section][key] = value
            self.rejected(event(), api)
        api = API()
        api.runs.pop()
        self.rejected(event(), api)
        api = API()
        api.change_on_recheck = True
        self.rejected(event(), api)
        api = API()
        api.runs[0]["pull_requests"][0]["base"]["sha"] = "c" * 40
        self.rejected(event(), api)

    def test_active_and_artifact_duplicate_handling(self):
        api = API()
        api.existing = [{"id": 55, "head_sha": SHA, "head_branch": BRANCH,
                         "status": "in_progress"}]
        self.assertEqual(request(event(), REPO, api), "APK_OWNER_COMMAND_ALREADY_REQUESTED")
        self.assertEqual(api.posts, [])
        api.existing[0].update(status="completed", conclusion="success")
        api.artifacts = [{"name": "inhuis-android-" + SHA, "expired": False}]
        self.assertEqual(request(event(), REPO, api), "APK_OWNER_COMMAND_ARTIFACT_AVAILABLE")
        self.assertEqual(api.posts, [])
        api.artifacts[0]["expired"] = True
        self.assertEqual(request(event(), REPO, api), "APK_OWNER_COMMAND_DISPATCH_ACCEPTED")

    def test_workflow_keeps_exact_identity_and_existing_build_checks(self):
        root = Path(__file__).resolve().parents[2]
        source = (root / ".github/workflows/android-inhuis-testapp.yml").read_text()
        self.assertIn("candidate_sha:", source)
        self.assertIn('test "$REQUESTED_SHA" = "$EVENT_SHA"', source)
        self.assertIn('test "$(git rev-parse HEAD)" = "$EVENT_SHA"', source)
        self.assertLess(source.index("Reject stale owner-command"), source.index("actions/checkout@v4"))
        for check in ("npm audit --audit-level=high", "enforce-https-network.mjs",
                      "assembleDebug", "apksigner", "sha256sum", "if-no-files-found: error"):
            self.assertIn(check, source)


if __name__ == "__main__":
    unittest.main()
