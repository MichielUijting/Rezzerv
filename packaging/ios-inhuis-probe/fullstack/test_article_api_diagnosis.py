"""Cheap diagnostic checks: no external networking or production runtime."""
import asyncio
from contextlib import contextmanager, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

import article_api_observer as observer
import diagnose_article_api as diagnose

FIXTURE = {"article_id": observer.FIXTURE_ARTICLE, "inventory_id": "expected-row",
           "initial_quantity":"1"}

class ArticleDiagnosisTests(unittest.TestCase):
    def test_denies_non_ci_runtime(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                observer.guarded_root()

    def test_observer_arm64_boundary_and_no_pool_fallback(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{
            "GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":"MichielUijting/Rezzerv",
            "RUNNER_OS":"macOS","GITHUB_REF":observer.BRANCH,
            "IOS_CI_ARTICLE_API_DIAGNOSTIC":"true","IOS_CI_DIAGNOSTIC_POOL":"arm64",
            "RUNNER_TEMP":td},clear=True):
            with patch.object(observer.platform,"machine",return_value="arm64"):
                self.assertEqual(observer.guarded_runner(),Path(td).resolve())
                os.environ["IOS_CI_DIAGNOSTIC_POOL"]="intel"
                with self.assertRaises(ValueError):
                    observer.guarded_runner()
            os.environ["IOS_CI_DIAGNOSTIC_POOL"]="arm64"
            with patch.object(observer.platform,"machine",return_value="x86_64"):
                with self.assertRaises(ValueError):
                    observer.guarded_runner()

    def test_only_actual_paths_and_lightweight_projections(self):
        paths=diagnose.endpoints()
        self.assertIn("include_analysis=false",paths["article"])
        self.assertIn("include_gpc=false",paths["inventory"])
        self.assertTrue(all(diagnose.allowed_api("GET",p) for p in paths.values()))
        self.assertIsNone(observer.request_label({"type":"http","method":"GET","path":"/api/health"}))
        self.assertEqual(observer.phase_label({"headers":[(b"x-inhuis-diagnostic-phase",b"private-value")]}),"native_ui")

    def test_sql_summary_and_response_unchanged(self):
        async def run(path):
            obs=observer.Observer(path,MagicMock(size=lambda:5,checkedout=lambda:1,
                                                checkedin=lambda:4,overflow=lambda:0))
            sent=[]
            async def send(message):
                sent.append(message)
            async def app(scope,receive,send):
                ctx=SimpleNamespace()
                obs.checkout(None,None,None)
                obs.before(None,None,"SELECT * FROM inventory WHERE id = 'secret'",{"id":"private"},ctx,False)
                obs.after(None,None,None,None,ctx,False)
                await send({"type":"http.response.start","status":200})
                await send({"type":"http.response.body","body":b"secret-body"})
            await observer.DiagnosticMiddleware(app,obs)(
                {"type":"http","method":"GET","path":"/api/household-articles/"+observer.FIXTURE_ARTICLE,
                 "headers":[(b"x-inhuis-diagnostic-phase",b"backend_only")]},None,send)
            self.assertEqual(sent[-1]["body"],b"secret-body")
            self.assertIsNone(observer.REQUEST.get())
            raw=path.read_text()
            self.assertNotIn("secret",raw)
            self.assertNotIn("private",raw)
            row=json.loads(raw.splitlines()[-1])
            self.assertEqual(row["queries"]["inventory"]["count"],1)
            self.assertEqual(row["checkouts"],1)
            self.assertTrue(row["response_complete"])
            self.assertEqual(row["status"],200)
        with tempfile.TemporaryDirectory() as td:
            asyncio.run(run(Path(td)/"test.jsonl"))

    def test_pair_is_actually_concurrent_and_fails_closed(self):
        barrier=threading.Barrier(2,timeout=2)
        def request(out,phase,label,path,cookie):
            self.assertEqual(cookie,"fixture-session")
            barrier.wait()
            if label=="article":
                return 200,{"household_article_id":FIXTURE["article_id"],"inventory":[]}, ""
            return 200,{"rows":[{"id":"expected-row","household_article_id":FIXTURE["article_id"],"aantal":1}]},""
        @contextmanager
        def monitor(*args):
            yield [True]
        with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()), \
                patch.object(diagnose,"request",request), patch.object(diagnose,"host"), \
                patch.object(diagnose,"observe_database",monitor):
            self.assertTrue(diagnose.pair(Path(td)/"out.jsonl","backend_only",FIXTURE,"fixture-session"))
        self.assertFalse(diagnose.validate("inventory",(200,{"rows":[{"id":"wrong"}]},""),FIXTURE))
        self.assertFalse(diagnose.validate("article",(502,None,""),FIXTURE))

    def test_actual_http_request_construction_and_no_secret_log(self):
        response=MagicMock(status=200)
        response.read.return_value=b'{"ok":true}'
        response.getheaders.return_value=[("Set-Cookie","rezzerv_session=private-session; Secure; HttpOnly")]
        with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()), \
                patch.object(diagnose.http.client,"HTTPConnection") as fn:
            conn=fn.return_value
            conn.getresponse.return_value=response
            path=Path(td)/"out.jsonl"
            status,data,cookie=diagnose.request(path,"backend_only","login","/api/auth/login","POST",
                                               {"email":"private-email","password":"private-password"})
            self.assertEqual((status,data,cookie),(200,{"ok":True},"rezzerv_session=private-session"))
            fn.assert_called_once_with("127.0.0.1",18000,timeout=45)
            self.assertEqual(conn.request.call_args.kwargs["headers"]["X-Forwarded-Proto"],"https")
            self.assertNotIn("private",path.read_text())
            conn.close.assert_called_once()

    def test_db_observation_sanitizes_and_preserves_wait_class(self):
        row=diagnose.safe_activity((123,"active","Lock","transactionid",123,456,[789]))
        self.assertEqual(row["blocking_pids"],[789])
        self.assertEqual(row["wait_type"],"Lock")
        self.assertEqual(diagnose.safe_activity((1,"x\nsecret",None,None,None,None,[]))["state"],"other")
        with patch.dict(os.environ,{"DATABASE_URL":"postgresql://rezzerv_app:x@remote:15432/inhuis_ios_ci"}):
            with self.assertRaises(ValueError):
                diagnose.database_dsn()

class IntegratedNativeTests(unittest.TestCase):
    def test_prepare_simulator_admits_once_and_never_reboots_running_device(self):
        device="12345678-1234-1234-1234-123456789abc"
        data={"devices":{"iOS-26":[{"isAvailable":True,"name":"iPhone","udid":device,"state":"Booted"}]}}
        with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()), \
                patch.object(diagnose,"integrated_guard",return_value=Path(td)), \
                patch.object(diagnose,"capture",return_value=True), \
                patch.object(diagnose,"run_stage",side_effect=[(0,""),(0,json.dumps(data)),(0,"")]) as stage:
            self.assertEqual(diagnose.prepare_simulator(),0)
            self.assertEqual([x.args[0] for x in stage.call_args_list],
                             ["keyboard_config","select_device","simulator_bootstatus"])
            self.assertEqual((Path(td)/"pr763-ready-device").read_text().strip(),device)
            with self.assertRaises(ValueError):
                diagnose.prepare_simulator()
            self.assertNotIn(device,(Path(td)/"pr763-article-api-simulator.jsonl").read_text())

    def test_unresponsive_simulator_blocks_before_dependencies(self):
        with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()), \
                patch.object(diagnose,"integrated_guard",return_value=Path(td)), \
                patch.object(diagnose,"run_stage",side_effect=[(0,""),diagnose.ProbeError("select_device")]):
            self.assertEqual(diagnose.prepare_simulator(),1)
            self.assertFalse((Path(td)/"pr763-ready-device").exists())

    def test_guard_rejects_non_native_and_backend_only(self):
        with patch.object(diagnose,"guarded_runner",return_value=Path("/tmp")), \
                patch.dict(os.environ,{"IOS_CI_INTEGRATED_DIAGNOSTIC":"true",
                     "IOS_CI_NATIVE_DIAGNOSTIC":"true","IOS_CI_GROUPS_JSON":'["account"]'},clear=True):
            with self.assertRaises(ValueError):
                diagnose.integrated_guard()
            os.environ["IOS_CI_GROUPS_JSON"]='["native"]'
            self.assertEqual(diagnose.integrated_guard(),Path("/tmp"))
            os.environ["IOS_CI_MACOS_BACKEND_ONLY"]="true"
            with self.assertRaises(ValueError):
                diagnose.integrated_guard()

    def test_phase_order_and_fresh_clone(self):
        runner=Path(diagnose.__file__).with_name("run.sh").read_text()
        section=runner[runner.index("# Separate fresh diagnostic clone"):runner.index("simulator_prep_end_seconds=$SECONDS")]
        stages=["screenshot_capture.py","run_macos_startup_smoke","prepare_fixtures.py",
                "diagnose_article_api.py","stop_ci_backend",'export IOS_CI_TMP="$shared"']
        positions=[section.index(stage) for stage in stages]
        self.assertEqual(positions,sorted(positions))
        # The actual Native group still performs its own clean clone.
        after=runner[runner.index("run_group() ("):]
        self.assertLess(after.index("clone_ci_database"),after.index("prepare_fixtures.py"))
        self.assertLess(after.index("--watch-native"),after.index("phase=app_launch"))
        self.assertLess(after.index("phase=app_launch"),after.index("xcodebuild test"))
        self.assertIn("testNativeKeyboardAndSessionResume",after)

if __name__=="__main__":
    unittest.main()
