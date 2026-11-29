import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { nextScreen, platformEvidence } from './probe.mjs'
test('local navigation round trip and restart', () => {
  assert.equal(nextScreen('start','open'),'navigation')
  assert.equal(nextScreen('navigation','continue'),'result')
  assert.equal(nextScreen('result','back'),'navigation')
  assert.equal(nextScreen('navigation','back'),'start')
  assert.equal(nextScreen('result','reset'),'start')
})
test('invalid transitions cannot claim a result', () => {
  assert.equal(nextScreen('start','continue'),'start')
  assert.equal(nextScreen('start','unknown'),'start')
  assert.throws(() => nextScreen('bad','open'))
})
test('native evidence requires both iOS and a native runtime', () => {
  assert.equal(platformEvidence(undefined),'not-ios-native')
  for (const [native, platform] of [[false,'ios'],[true,'android'],[false,'web']]) {
    assert.equal(platformEvidence({isNativePlatform:()=>native,getPlatform:()=>platform}),'not-ios-native')
  }
  assert.equal(platformEvidence({isNativePlatform:()=>true,getPlatform:()=> 'ios'}),'ios-native')
})
test('offline fixture has no network, forms or external browser capability', () => {
  const html=readFileSync(new URL('./index.html',import.meta.url),'utf8')
  assert.match(html,/connect-src 'none'/)
  assert.match(html,/form-action 'none'/)
  assert.doesNotMatch(html,/<(?:form|iframe|a)\b/i)
  const config=JSON.parse(readFileSync(new URL('./capacitor.config.json',import.meta.url),'utf8'))
  assert.equal(config.server.cleartext,false)
  assert.equal(config.server.url,undefined)
  assert.equal(config.server.allowNavigation,undefined)
  const pkg=JSON.parse(readFileSync(new URL('./package.json',import.meta.url),'utf8'))
  assert.deepEqual(Object.keys(pkg.dependencies).sort(),['@capacitor/core','@capacitor/ios'])
})
