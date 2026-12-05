from copy import deepcopy
import unittest

from f7_owner_comment_dispatch import PREFLIGHT, request

REPO = "owner/repo"
SHA = "a" * 40
BASE = "b" * 40
BRANCH = "codex/task"


def event():
    return {"action": "created", "repository": {"full_name": REPO, "default_branch": "main",
            "owner": {"id": 17, "login": "owner"}},
            "comment": {"user": {"id": 17, "login": "owner", "type": "User"},
                        "author_association": "OWNER", "body": "/inhuis-f7 " + SHA},
            "issue": {"number": 742, "state": "open", "pull_request": {}}}


def pr():
    return {"number": 742, "state": "open", "merged": False, "draft": True,
            "head": {"ref": BRANCH, "sha": SHA, "repo": {"full_name": REPO}},
            "base": {"ref": "main", "sha": BASE, "repo": {"full_name": REPO}}}


class API:
    def __init__(self):
        self.pr = pr()
        self.runs = [{"name": name, "id": index, "head_sha": SHA, "head_branch": BRANCH,
                      "status": "completed", "conclusion": "success", "event": "pull_request",
                      "pull_requests": [{"number": 742, "base": {"ref": "main", "sha": BASE},
                                         "head": {"sha": SHA}}]}
                     for index, name in enumerate(sorted(PREFLIGHT), 1)]
        self.existing = []
        self.posts = []
        self.pr_reads = 0
        self.change_on_recheck = False

    def __call__(self, method, endpoint, payload=None):
        if method == "POST":
            self.posts.append((endpoint, payload))
            return None
        if endpoint.endswith("/branches/main"):
            return {"commit": {"sha": BASE}}
        if endpoint.endswith("/pulls/742"):
            self.pr_reads += 1
            if self.change_on_recheck and self.pr_reads == 2:
                self.pr["head"]["sha"] = "c" * 40
            return deepcopy(self.pr)
        if "/actions/workflows/" in endpoint:
            return {"workflow_runs": self.existing}
        if "/actions/runs?" in endpoint:
            return {"workflow_runs": self.runs}
        raise AssertionError(endpoint)


class OwnerCommandTest(unittest.TestCase):
    def assert_rejected(self, value, api):
        with self.assertRaises(ValueError):
            request(value, REPO, api)
        self.assertEqual(api.posts, [])

    def test_exact_manual_f7_dispatch_no_pr_mutation(self):
        api = API()
        self.assertEqual(request(event(), REPO, api), "F7_OWNER_COMMAND_DISPATCH_ACCEPTED")
        self.assertEqual(api.posts, [
            ("repos/owner/repo/actions/workflows/f7-full-regression-gate.yml/dispatches",
             {"ref": BRANCH, "inputs": {"candidate_ref": BRANCH, "candidate_sha": SHA}})
        ])
        self.assertTrue(api.pr["draft"])

    def test_reject_other_actor_and_injected_comment(self):
        for field, value in (("id", 18), ("login", "not-owner"), ("type", "Bot")):
            ev = event()
            ev["comment"]["user"][field] = value
            self.assert_rejected(ev, API())
        ev = event()
        ev["comment"]["author_association"] = "COLLABORATOR"
        self.assert_rejected(ev, API())
        for body in ("/inhuis-f7 " + SHA + "\nextra", "/inhuis-f7 " + SHA + "; id",
                     "/inhuis-f7 " + SHA[:-1], "/inhuis-f7 " + SHA.upper()):
            ev = event()
            ev["comment"]["body"] = body
            self.assert_rejected(ev, API())

    def test_reject_wrong_repository_branch_base_or_stale_sha(self):
        for section, field, value in (
            ("head", "repo", {"full_name": "fork/repo"}),
            ("head", "ref", "main"), ("head", "ref", "codex/../unsafe"),
            ("head", "sha", "c" * 40), ("base", "sha", "c" * 40),
            ("base", "ref", "other"),
        ):
            api = API()
            api.pr[section][field] = value
            self.assert_rejected(event(), api)

    def test_reject_missing_or_failed_preflight(self):
        api = API()
        api.runs.pop()
        self.assert_rejected(event(), api)
        api = API()
        api.runs.append({**api.runs[0], "id": 99, "conclusion": "failure"})
        self.assert_rejected(event(), api)

    def test_preflight_from_other_base_or_pr_is_not_reused(self):
        for field, value in (("number", 741), ("base", {"ref": "main", "sha": "c" * 40})):
            api = API()
            api.runs[0]["pull_requests"][0][field] = value
            self.assert_rejected(event(), api)

    def test_no_duplicate_and_no_stale_dispatch(self):
        for status, conclusion, kind in (("in_progress", None, "pull_request"),
                                           ("completed", "success", "workflow_dispatch")):
            api = API()
            api.existing = [{"head_sha": SHA, "head_branch": BRANCH, "status": status,
                             "conclusion": conclusion, "event": kind}]
            self.assertEqual(request(event(), REPO, api), "F7_OWNER_COMMAND_ALREADY_REQUESTED")
            self.assertEqual(api.posts, [])
        api = API()
        api.change_on_recheck = True
        self.assert_rejected(event(), api)


if __name__ == "__main__":
    unittest.main()
