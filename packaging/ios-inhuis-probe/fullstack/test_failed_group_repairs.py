"""Regression contracts for the shopping and physical native iOS repairs."""
import json
from pathlib import Path
import subprocess
import unittest

PROBE = Path(__file__).parent

class FailedGroupRepairs(unittest.TestCase):
    def test_more_waits_for_real_dashboard_and_recovers_only_transport_ack(self):
        # Exercise the actual stage prefix in Node. No fake screenshot or
        # server verdict: the stub drives the observable error boundary only.
        driver = (PROBE / "driver.js").read_text()
        stage = driver.split("} else if (stage === 'more') {", 1)[1].split("    const close =", 1)[0]
        script = r"""
const assert = require('node:assert/strict')
const stage = STAGE
const AsyncFunction = Object.getPrototypeOf(async function() {}).constructor
const execute = new AsyncFunction('deps', 'const {element,waitFor,visible,document,click} = deps; let checkpointName; let operation; const checkpoint = async name => { operation = deps.phase; await deps.checkpoint(name) }; ' + stage)
async function run(errors, phase='checkpoint submission') {
  const events = []
  const deps = {
    phase,
    element: async name => { events.push(name); return {} },
    waitFor: async (predicate, label) => { assert.equal(predicate(), true); events.push(label) },
    visible: node => Boolean(node),
    document: {querySelector: selector => selector === '.rz-dashboard-shared-legend' ? {} : null},
    click: async name => events.push(name),
    checkpoint: async name => { events.push(name); const error = errors.shift(); if (error) throw error }
  }
  let error
  try { await execute(deps) } catch (e) { error = e }
  return {events, error}
}
;(async () => {
  const baseline = ['mobile-home-page','loaded dashboard','mobile-global-bottom-nav-meer','mobile-more-dialog','11-meer']
  const first = await run([])
  assert.deepEqual(first.events, baseline)
  assert.equal(first.error, undefined)
  for (const name of ['AbortError','NetworkError','TimeoutError','TypeError']) {
    const err = Object.assign(new Error('synthetic transport'), {name})
    const recovered = await run([err])
    assert.deepEqual(recovered.events, [...baseline,'mobile-more-dialog','11-meer'])
    assert.equal(recovered.error, undefined)
    const stillFailed = await run([err,err])
    assert.equal(stillFailed.error, err)
  }
  const rejected = new Error('Checkpoint rejected with HTTP 409')
  const red = await run([rejected])
  assert.equal(red.error, rejected)
  assert.deepEqual(red.events, baseline)
  const validation = Object.assign(new Error('synthetic validation'), {name:'TypeError'})
  const invalid = await run([validation], 'checkpoint validation')
  assert.equal(invalid.error, validation)
  assert.deepEqual(invalid.events, baseline)
})().catch(err => { console.error(err); process.exitCode = 1 })
"""
        script = script.replace("STAGE", json.dumps(stage), 1)
        proc = subprocess.run(["node", "-e", script], text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_native_search_requires_exact_targeted_keystrokes(self):
        swift = (PROBE / "NativeInputUITests.swift").read_text()
        stage = swift.split("focusKeyboard(search, in: app)", 1)[1].split("// Tapping the top module header", 1)[0]
        self.assertNotIn('app.typeText("iOS")', stage)
        self.assertIn('for character in searchTerm', stage)
        self.assertIn('search.typeText(String(character))', stage)
        self.assertIn('(search.value as? String) == prefix', stage)
        self.assertIn('XCTWaiter.wait(for: [searchPrefixExpectation]', stage)
        self.assertIn('XCTAssertEqual(search.value as? String, searchTerm', stage)
        self.assertIn('XCTAssertLessThan(search.frame.maxY, keyboard.frame.minY', stage)

if __name__ == "__main__":
    unittest.main()
