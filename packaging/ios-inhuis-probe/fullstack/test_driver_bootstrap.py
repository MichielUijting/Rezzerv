"""Execute actual driver bootstrap in a deterministic isolated JavaScript VM.

This tests the real driver source, not a copied predicate. Browser, network and
storage are controlled inputs; it is explicitly not native functional proof.
"""
import json
from pathlib import Path
import subprocess
import unittest

from diagnostics import safe_driver_error

DRIVER = Path(__file__).with_name("driver.js")
NODE_HARNESS = r"""
const fs = require('node:fs'), vm = require('node:vm');
const scenario = process.argv[2], script = fs.readFileSync(process.argv[1], 'utf8');
const errors=[], traces=[], requests=[];
const geometry = {height:844,width:390,offsetTop:0,offsetLeft:0,scale:1};
const fixture = {group:'native',email:'synthetic-root@example.invalid',
  almost_out:{email:'synthetic-user@example.invalid',password:'synthetic-secret',
    article_id:'synthetic-id',initial_quantity:'3',target_quantity:'1'}};
const values = new Map([['ios-ci-stage','complete']]);
const securityError = () => Object.assign(new Error('synthetic-secret'),{name:'SecurityError'});
if (scenario==='null-fixture') Object.assign(fixture,{group:null});
if (scenario==='missing-group') delete fixture.group;
if (scenario==='unknown-group') fixture.group='unknown';
if (scenario==='missing-native-field') delete fixture.almost_out.password;
if (scenario==='wrong-stage') values.set('ios-ci-stage','shopping');
if (scenario==='first-native') values.delete('ios-ci-stage');
if (scenario==='bad-baseline') values.set('ios-ci-viewport-baseline','{"innerHeight":null}');
if (scenario==='bad-baseline-json') values.set('ios-ci-viewport-baseline','not-json-synthetic-secret');
if (scenario==='bad-geometry') geometry.height=0;
if (scenario==='missing-geometry') geometry.scale=undefined;
const context = {
  location:{origin:scenario==='bad-origin'?'https://invalid.example':'https://127.0.0.1:18443'},
  AbortSignal, setTimeout, console:{error(){}},
  window:{innerHeight:844,innerWidth:390,visualViewport:geometry},
  sessionStorage:{
    getItem(key){
      if (scenario==='stage-storage' && key==='ios-ci-stage') throw securityError();
      if (scenario==='viewport-storage-read' && key==='ios-ci-viewport-baseline') throw securityError();
      return values.get(key) ?? null;
    },
    setItem(key,value){
      if (scenario==='viewport-storage-write') throw Object.assign(new Error('synthetic-secret'),{name:'QuotaExceededError'});
      values.set(key,value);
    }
  },
  localStorage:{getItem(){return null}},
  fetch:async (url,options)=>{
    requests.push(url);
    if(url==='/__ios_probe/fixture'){
      if (scenario==='fixture-timeout') throw Object.assign(new Error('synthetic-secret'),{name:'TimeoutError'});
      return {status:scenario==='fixture-http'?503:200,ok:scenario!=='fixture-http',
        json:async()=>{if(scenario==='fixture-json') throw new SyntaxError('synthetic-secret'); return scenario==='null-payload'?null:fixture;}};
    }
    if(url==='/__ios_probe/trace'){
      traces.push(JSON.parse(options.body).stage);
      return {ok:scenario!=='trace-rejected'};
    }
    if(url==='/__ios_probe/error'){ errors.push(JSON.parse(options.body)); return {ok:true}; }
    if(url==='/api/session') return {status:503,ok:false};
    throw Error('unexpected network in isolated test');
  }
};
(async()=>{
  await vm.runInNewContext(script,context,{filename:'driver.js',timeout:1000});
  process.stdout.write(JSON.stringify({errors,traces,requests,baseline:values.has('ios-ci-viewport-baseline')}));
})().catch(err=>{process.stderr.write('Isolated harness error: '+err.name);process.exit(1)});
"""


class DriverBootstrapContract(unittest.TestCase):
    def execute(self, scenario):
        result = subprocess.run(
            ["node", "-e", NODE_HARNESS, str(DRIVER), scenario],
            capture_output=True, text=True, timeout=5, check=True,
        )
        self.assertNotIn("synthetic-secret", result.stdout + result.stderr)
        self.assertNotIn("synthetic-user@example.invalid", result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_valid_existing_stage_and_real_bootstrap_trace(self):
        actual = self.execute("healthy")
        self.assertEqual(actual["errors"], [])
        self.assertEqual(actual["traces"], ["complete"])
        self.assertTrue(actual["baseline"])

    def test_real_native_initial_stage_is_selected_before_session_failure(self):
        actual = self.execute("first-native")
        self.assertEqual(actual["traces"], ["native-login"])
        self.assertEqual(actual["errors"][0]["operation"], "Native fixture login")
        self.assertIn("/api/session", actual["requests"])

    def test_each_predictable_bootstrap_failure_has_specific_allowlisted_category(self):
        cases = {
            "bad-origin":("bootstrap origin","Error"),
            "fixture-timeout":("bootstrap fixture response","TimeoutError"),
            "fixture-http":("bootstrap fixture response","Error"),
            "fixture-json":("bootstrap fixture JSON","SyntaxError"),
            "null-payload":("bootstrap fixture schema","Error"),
            "missing-group":("bootstrap fixture schema","Error"),
            "null-fixture":("bootstrap fixture schema","Error"),
            "unknown-group":("bootstrap fixture schema","Error"),
            "missing-native-field":("bootstrap fixture schema","Error"),
            "wrong-stage":("bootstrap stage storage","Error"),
            "stage-storage":("bootstrap stage storage","SecurityError"),
            "trace-rejected":("stage transition","Error"),
            "viewport-storage-read":("bootstrap viewport storage","SecurityError"),
            "viewport-storage-write":("bootstrap viewport storage","QuotaExceededError"),
            "bad-baseline":("bootstrap viewport storage","Error"),
            "bad-baseline-json":("bootstrap viewport storage","SyntaxError"),
            "bad-geometry":("bootstrap viewport geometry","Error"),
            "missing-geometry":("bootstrap viewport geometry","Error"),
        }
        for scenario, (operation,kind) in cases.items():
            with self.subTest(scenario=scenario):
                actual = self.execute(scenario)
                self.assertEqual(len(actual["errors"]),1)
                result = safe_driver_error(actual["errors"][0], ["00-native-ready"])
                self.assertEqual(result["operation"],operation)
                self.assertEqual(result["kind"],kind)
                self.assertNotIn("/api/session",actual["requests"])

    def test_fixture_http_200_with_invalid_json_not_lost_as_generic_initialization(self):
        actual = self.execute("fixture-json")
        result = safe_driver_error(actual["errors"][0], ["00-native-ready"])
        self.assertEqual(result["last_api"], {"scope":"fixture","status":200})
        self.assertEqual(result["operation"],"bootstrap fixture JSON")
