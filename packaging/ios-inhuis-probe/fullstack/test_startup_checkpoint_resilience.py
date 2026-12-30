"""Cheap regression reproductions for Intel startup, screenshot and launch races."""
import ast
import builtins
from functools import lru_cache
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import importlib.util

from screenshot_readiness import capture_screenshot

PROBE = Path(__file__).resolve().parent
ROOT = PROBE.parents[2]


class StartupCheckpointResilience(unittest.TestCase):
    def test_paddle_import_is_lazy_and_uses_same_constructor(self):
        path = ROOT / "backend/app/receipt_ingestion/service_parts/image_ocr_flow.py"
        tree = ast.parse(path.read_text())
        facade = ast.parse((ROOT / "backend/app/services/receipt_service.py").read_text())
        for module in (tree, facade):
            for statement in module.body:
                if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                self.assertFalse(any(isinstance(n, ast.ImportFrom) and n.module == "paddleocr"
                                     for n in ast.walk(statement)))
        names = {"_load_paddle_ocr_class", "_get_paddle_ocr", "__getattr__", "warm_receipt_ocr_runtime"}
        isolated = ast.Module(body=[node for node in tree.body
                                    if isinstance(node, ast.FunctionDef) and node.name in names],
                              type_ignores=[])
        real_import = builtins.__import__
        for available in (True, False):
            with self.subTest(available=available):
                calls = []
                class FakePaddle:
                    def __init__(self, **kwargs):
                        calls.append(kwargs)
                def tracked_import(name, *args, **kwargs):
                    if name == "paddleocr":
                        calls.append("import")
                        if not available:
                            raise ImportError("synthetic missing module")
                        return type("Module", (), {"PaddleOCR": FakePaddle})
                    return real_import(name, *args, **kwargs)
                env = {"lru_cache": lru_cache, "_PADDLE_CLASS_UNLOADED": object(),
                       "_PADDLE_OCR_INSTANCE": None, "LOGGER": logging.getLogger(__name__), "Image": object()}
                with patch("builtins.__import__", side_effect=tracked_import):
                    exec(compile(isolated, str(path), "exec"), env)
                    self.assertEqual(calls, [])
                    first = env["_get_paddle_ocr"]()
                    second = env["_get_paddle_ocr"]()
                    self.assertIs(first, second)
                    self.assertEqual(calls.count("import"), 1)
                    self.assertEqual(env["warm_receipt_ocr_runtime"]()["paddle_ready"], available)
                    self.assertEqual(calls.count("import"), 1)
                    self.assertEqual(env["__getattr__"]("PaddleOCR"), FakePaddle if available else None)
                    if available:
                        self.assertIsInstance(first, FakePaddle)
                        self.assertEqual(calls[1]["lang"], "en")
                    else:
                        self.assertIsNone(first)

    def test_capture_empty_failure_and_success(self):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "screen.png"
            output.write_bytes(b"old")
            with patch("screenshot_readiness.subprocess.run", side_effect=subprocess.TimeoutExpired("simctl", 15)):
                with self.assertRaises(subprocess.TimeoutExpired):
                    capture_screenshot("synthetic", output)
                self.assertFalse(output.exists())
            with patch("screenshot_readiness.subprocess.run"):
                with self.assertRaises(OSError):
                    capture_screenshot("synthetic", output)
                self.assertFalse(output.exists())
            def fake_capture(*args, **kwargs):
                self.assertFalse(output.exists())
                self.assertEqual(kwargs["timeout"], 15)
                output.write_bytes(b"test screenshot")
            with patch("screenshot_readiness.subprocess.run", side_effect=fake_capture):
                capture_screenshot("synthetic", output)
            self.assertEqual(output.read_bytes(), b"test screenshot")

    def test_real_fixture_handler_requires_fresh_rendered_screenshot_once(self):
        # Exercise the actual server handler and capture primitive. The mock
        # rejects a capture before the simulated app has rendered; no fixture,
        # checkpoint or readiness screenshot may survive a failed probe.
        for mode in ("timeout", "empty", "rendered"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as work:
                path = Path(work)
                (path / "fixture.json").write_text('{"synthetic": true}')
                spec = importlib.util.spec_from_file_location("isolated_readiness_server", PROBE / "serve.py")
                server = importlib.util.module_from_spec(spec)
                with patch.dict(os.environ, {"GITHUB_WORKSPACE": work, "IOS_CI_TMP": work,
                                             "IOS_CI_EVIDENCE": work, "IOS_CI_DEVICE": "synthetic",
                                             "IOS_CI_GROUP": "account"}):
                    spec.loader.exec_module(server)
                screenshot = path / "simulator-readiness.png"
                screenshot.write_bytes(b"stale")
                calls = []
                def fake_capture(args, **kwargs):
                    calls.append(args)
                    self.assertEqual(args, ["xcrun", "simctl", "io", "synthetic", "screenshot", str(screenshot)])
                    self.assertEqual(kwargs["timeout"], 15)
                    self.assertFalse(screenshot.exists())
                    self.assertTrue(server.lock.acquire(blocking=False))
                    server.lock.release()
                    if mode == "timeout":
                        screenshot.write_bytes(b"partial")
                        raise subprocess.TimeoutExpired("simctl", 15)
                    if mode == "rendered":
                        screenshot.write_bytes(b"fresh screenshot")
                replies = []
                with patch("screenshot_readiness.subprocess.run", side_effect=fake_capture):
                    for _ in range(2):
                        handler = object.__new__(server.Handler)
                        handler.headers = {"Host": "127.0.0.1:18443"}
                        handler.path, handler.command = "/__ios_probe/fixture", "GET"
                        handler.json = lambda code, data: replies.append((code, data))
                        handler.handle_request()
                self.assertEqual(len(calls), 1)
                self.assertEqual([code for code, _ in replies], [200, 200] if mode == "rendered" else [503, 503])
                if mode != "rendered":
                    self.assertTrue(all("synthetic" not in data for _, data in replies))
                self.assertFalse(screenshot.exists())
                self.assertFalse((path / "native-checkpoints.json").exists())
                self.assertEqual(server.completed, [])

    def test_driver_waits_for_real_login_before_fixture_and_never_repeats_readiness_on_navigation(self):
        driver = (PROBE / "driver.js").read_text()
        start = driver.split("async function run() {", 1)[1].split("const group = fixture.group", 1)[0]
        harness = r"""
const assert = require('node:assert/strict')
const execute = new (Object.getPrototypeOf(async function(){}).constructor)(
  'location','sessionStorage','element','mark','json',SOURCE)
async function scenario(stage, loginReady) {
  const calls=[]
  let err
  try {
    await execute({origin:'https://127.0.0.1:18443'},
      {getItem:()=>stage},
      async name=>{calls.push(name); if (!loginReady) throw Error('login unavailable')},
      label=>calls.push(label),
      async route=>{calls.push(route); return {}})
  } catch(e) {err=e}
  return {calls,err}
}
;(async()=>{
  assert.deepEqual((await scenario(null,true)).calls,
    ['login-page','simulator readiness','/__ios_probe/fixture'])
  const failed=await scenario(null,false)
  assert.deepEqual(failed.calls,['login-page'])
  assert.match(failed.err.message,/login unavailable/)
  assert.deepEqual((await scenario('inventory',false)).calls,
    ['simulator readiness','/__ios_probe/fixture'])
})().catch(err=>{console.error(err);process.exitCode=1})
"""
        script = harness.replace("SOURCE", json.dumps(start), 1)
        subprocess.run(["node", "-"], input=script, text=True, check=True, timeout=15)
        runner = (PROBE / "run.sh").read_text()
        self.assertNotIn("screenshot_readiness.py", runner)
        self.assertLess(runner.index('xcrun simctl bootstatus'), runner.index('xcrun simctl install'))
        self.assertLess(runner.index('xcrun simctl install'), runner.index('xcrun simctl launch --terminate-running-process'))
        self.assertIn("SCREENSHOT_(READINESS_)?FAILED", runner)

    def test_capture_does_not_hold_api_lock_and_failure_wins(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            (path / "fixture.json").write_text("{}")
            spec = importlib.util.spec_from_file_location("isolated_checkpoint_server", PROBE / "serve.py")
            server = importlib.util.module_from_spec(spec)
            with patch.dict(os.environ, {"GITHUB_WORKSPACE": work, "IOS_CI_TMP": work,
                                         "IOS_CI_EVIDENCE": work, "IOS_CI_DEVICE": "synthetic",
                                         "IOS_CI_GROUP": "account"}):
                spec.loader.exec_module(server)
            def handler(route, payload):
                h = object.__new__(server.Handler)
                h.headers = {"Host": "127.0.0.1:18443", "Origin": server.ORIGIN}
                h.path, h.command = route, "POST"
                h.read_body = lambda: json.dumps(payload).encode()
                replies = []
                h.json = lambda code, data: replies.append(code)
                return h, replies
            payload = {"step":"01-login","native":"ios","width":402,"safeArea":{"top":62,"bottom":34}}
            def fake_capture(_device, screenshot):
                # If slow simulator IO held the central state lock, the API
                # and the asynchronous driver error would both be blocked.
                self.assertTrue(server.lock.acquire(blocking=False))
                server.lock.release()
                screenshot.write_bytes(b"test screenshot")
                error, error_codes = handler("/__ios_probe/error", {"step":"01-login"})
                error.handle_request()
                self.assertEqual(error_codes, [200])
            h, codes = handler("/__ios_probe/checkpoint", payload)
            with patch.object(server, "capture_screenshot", side_effect=fake_capture):
                h.handle_request()
            self.assertEqual(codes, [409])
            self.assertEqual(server.completed, [])
            self.assertFalse((path / "01-login.png").exists())
            self.assertFalse((path / "native-checkpoints.json").exists())
            server.failed = False
            h, codes = handler("/__ios_probe/checkpoint", payload)
            with patch.object(server, "capture_screenshot", side_effect=lambda d, p: p.write_bytes(b"test screenshot")) as capture:
                h.handle_request()
                duplicate, duplicate_codes = handler("/__ios_probe/checkpoint", payload)
                duplicate.handle_request()
                self.assertEqual(capture.call_count, 1)
            self.assertEqual(codes, [200])
            self.assertEqual(duplicate_codes, [200])
            self.assertEqual(server.completed, ["01-login"])

    def test_shared_checkpoint_transport_abort_is_retried_but_rejection_is_not(self):
        driver = (PROBE / "driver.js").read_text()
        body = driver.split("async function checkpoint(name) {", 1)[1].split("async function json(path)", 1)[0]
        harness = r"""
const assert = require('node:assert/strict')
const source = SOURCE
const execute = new (Object.getPrototypeOf(async function(){}).constructor)(
  'fetch','lastApiStart', `let checkpointName, lastApi=lastApiStart;
  const name='01-login', mark=()=>{}, sleep=async()=>{},
  window={Capacitor:{getPlatform:()=> 'ios',isNativePlatform:()=>true},innerWidth:402},
  sessionStorage={getItem:()=>null},viewportGeometry=()=>({}),
  assertSafeArea=()=>({top:62,bottom:34});
  try { `+source.slice(0,source.lastIndexOf('}'))+`
    } finally { Object.assign(lastApiStart,lastApi); }`)
const event = name => Object.assign(new Error('synthetic'),{name})
async function scenario(replies) {
  const bodies=[], api={scope:'session',status:200}
  let error
  try { await execute(async (path,options)=>{
    assert.equal(path,'/__ios_probe/checkpoint')
    bodies.push(options.body)
    const r=replies.shift()
    if (r instanceof Error) throw r
    return {ok:r===200,status:r}
  },api) } catch(e) { error=e }
  return {bodies,api,error}
}
;(async()=>{
  for (const problem of [event('AbortError'),event('NetworkError'),event('TimeoutError'),503]) {
    const r=await scenario([problem,200])
    assert.equal(r.error,undefined)
    assert.equal(r.bodies.length,2)
    assert.equal(r.bodies[0],r.bodies[1])
    assert.equal(r.api.status,200)
  }
  const rejected=await scenario([409,200])
  assert.match(rejected.error.message,/409/)
  assert.equal(rejected.bodies.length,1)
  const lost=await scenario([event('AbortError'),event('AbortError'),event('AbortError')])
  assert.equal(lost.bodies.length,3)
  assert.equal(lost.api.status,0)
  assert.equal(lost.api.scope,'other')
})().catch(err=>{console.error(err);process.exitCode=1})
"""
        script = harness.replace("SOURCE", json.dumps(body), 1)
        subprocess.run(["node", "-"], input=script, text=True, check=True, timeout=15)

    def test_cold_recovery_cannot_force_terminate_after_progress(self):
        runner = (PROBE / "run.sh").read_text()
        recovery = runner.split("cold_launch_retried=0", 1)[1].split("checkpoint_count=0", 1)[0]
        self.assertNotIn("--terminate-running-process", recovery)
        self.assertIn("xcrun simctl launch", recovery)
        self.assertGreater(recovery.rindex("INHUIS_IOS_BOOT_PHASE"), recovery.index("native-before-cold-retry.png"))
        self.assertIn("verify_readiness(DEVICE, TMP /", (PROBE / "serve.py").read_text())


if __name__ == "__main__":
    unittest.main()
