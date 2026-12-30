"""Regression contracts for the shopping and physical native iOS repairs."""
import json
from pathlib import Path
import subprocess
import unittest

PROBE = Path(__file__).parent

class FailedGroupRepairs(unittest.TestCase):
    def test_more_waits_for_real_dashboard_and_recovers_only_transient_ack(self):
        # Exercise the actual stage prefix in Node. No fake screenshot or
        # server verdict: the stub drives the observable error boundary only.
        driver = (PROBE / "driver.js").read_text()
        stage = driver.split("} else if (stage === 'more') {", 1)[1].split("    const close =", 1)[0]
        script = r"""
const assert = require('node:assert/strict')
const stage = STAGE
const AsyncFunction = Object.getPrototypeOf(async function() {}).constructor
const execute = new AsyncFunction('deps', 'const {element,waitFor,visible,document,click} = deps; let checkpointName; let operation; const lastApi = deps.lastApi; const checkpoint = async name => { operation = deps.phase; await deps.checkpoint(name) }; ' + stage)
async function run(errors, phase='checkpoint submission', lastApi={scope:'other',status:200}) {
  const events = []
  const deps = {
    phase, lastApi,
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
  const unavailable = new Error('Checkpoint rejected with HTTP 503')
  const recovered503 = await run([unavailable], 'checkpoint submission', {scope:'other',status:503})
  assert.deepEqual(recovered503.events, [...baseline,'mobile-more-dialog','11-meer'])
  assert.equal(recovered503.error, undefined)
  const failed503 = await run([unavailable,unavailable], 'checkpoint submission', {scope:'other',status:503})
  assert.equal(failed503.error, unavailable)
  const unrelated503 = await run([unavailable], 'checkpoint submission', {scope:'inventory',status:503})
  assert.equal(unrelated503.error, unavailable)
  assert.deepEqual(unrelated503.events, baseline)
  const validation503 = await run([unavailable], 'checkpoint validation', {scope:'other',status:503})
  assert.equal(validation503.error, unavailable)
  assert.deepEqual(validation503.events, baseline)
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
        self.assertIn('for character in "iOS"', stage)
        self.assertIn('search.typeText(String(character))', stage)
        self.assertIn('(search.value as? String) == prefix', stage)
        self.assertIn('XCTWaiter.wait(for: [prefixExpectation]', stage)
        self.assertIn('XCTAssertEqual(result, .completed', stage)
        self.assertIn('(search.value as? String) == "iOS"', stage)
        self.assertIn('XCTWaiter.wait(for: [searchExpectation]', stage)
        self.assertIn('XCTAssertLessThan(search.frame.maxY, keyboard.frame.minY', stage)

    def test_native_article_recovery_is_read_only_bounded_and_still_requires_input(self):
        swift = (PROBE / "NativeInputUITests.swift").read_text()
        stage = swift.split('let decimal = app.textFields.matching', 1)[1]
        self.assertIn('app.buttons["Opnieuw proberen"]', stage)
        self.assertIn('app.staticTexts["Artikel niet beschikbaar"]', stage)
        self.assertIn('decimal.exists || (unavailable.exists && retry.exists)', stage)
        self.assertIn('if !decimal.exists {', stage)
        self.assertEqual(stage.count('retry.tap()'), 1)
        self.assertIn('unavailable.exists && retry.exists && retry.isHittable', stage)
        self.assertIn('XCTAssertTrue(decimal.waitForExistence(timeout: 55)', stage)
        self.assertLess(stage.index('retry.tap()'), stage.index('focusKeyboard(decimal'))
        self.assertIn('XCTAssertFalse(unavailable.exists', stage)
        self.assertIn('decimal.typeText(typed)', stage)
        self.assertNotIn('app.typeText(typed)', stage)
        self.assertIn('Native decimal input was not replaced exactly', stage)
        self.assertIn('Semantically unchanged quantity did not commit and normalize', stage)

if __name__ == "__main__":
    unittest.main()
