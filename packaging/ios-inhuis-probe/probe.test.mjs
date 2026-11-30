import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, mkdtempSync, cpSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawnSync } from 'node:child_process'
import { nextScreen, platformEvidence } from './probe.mjs'
import { validatedTestServer } from './server-target.mjs'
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
test('remote test-server contract rejects insecure or ambiguous destinations', () => {
  assert.equal(validatedTestServer('https://ios-test.example.com:8443/','ios-test.example.com'),
    'https://ios-test.example.com:8443')
  for (const value of ['http://ios-test.example.com','https://other.example.com',
    'https://user:pass@ios-test.example.com','https://ios-test.example.com/api',
    'https://ios-test.example.com?secret=yes','https://ios-test.example.com/#login']) {
    assert.throws(() => validatedTestServer(value,'ios-test.example.com'))
  }
  assert.throws(() => validatedTestServer('https://127.0.0.1:18443','127.0.0.1'))
  assert.equal(validatedTestServer('https://127.0.0.1:18443','127.0.0.1',{allowCiLoopback:true}),
    'https://127.0.0.1:18443')
})
test('offline fixture has no network, forms or external browser capability', () => {
  const html=readFileSync(new URL('./index.html',import.meta.url),'utf8')
  assert.match(html,/connect-src 'none'/)
  assert.match(html,/form-action 'none'/)
  assert.doesNotMatch(html,/<(?:form|iframe|a)\b/i)
  const config=JSON.parse(readFileSync(new URL('./capacitor.config.json',import.meta.url),'utf8'))
  assert.equal(config.server.cleartext,false)
  assert.equal(config.server.errorPath,'offline.html')
  const errorTemplate=readFileSync(new URL('./offline-template.html',import.meta.url),'utf8')
  assert.match(errorTemplate,/De testserver is niet bereikbaar/)
  assert.match(errorTemplate,/__INHUIS_TEST_SERVER_RETRY__/)
  assert.doesNotMatch(errorTemplate,/<(?:form|iframe|script)\b/i)
  assert.equal(config.server.url,undefined)
  assert.equal(config.server.allowNavigation,undefined)
  const pkg=JSON.parse(readFileSync(new URL('./package.json',import.meta.url),'utf8'))
  assert.deepEqual(Object.keys(pkg.dependencies).sort(),['@capacitor/core','@capacitor/ios'])
})

// Exercise the exact two-command CI configuration/build handoff in a disposable copy.
test('CI loopback config and offline build share explicit authorization', () => {
  const dir = mkdtempSync(join(tmpdir(), 'inhuis-ios-target-'))
  try {
    for (const file of ['build.mjs','configure-test-server.mjs','server-target.mjs','capacitor.config.json','offline-template.html','index.html','probe.mjs','app.mjs','style.css']) {
      cpSync(new URL('./'+file, import.meta.url), join(dir,file))
    }
    const env = {...process.env, GITHUB_ACTIONS:'true',RUNNER_OS:'macOS',INHUIS_IOS_ENV:'test',INHUIS_IOS_TEST_SERVER_URL:'https://127.0.0.1:18443',INHUIS_IOS_TEST_SERVER_HOST:'127.0.0.1',INHUIS_IOS_CI_LOOPBACK:'true'}
    const run = (file, overrides={}) => spawnSync(process.execPath,[file],{cwd:dir,env:{...env,...overrides},encoding:'utf8'})
    assert.equal(run('configure-test-server.mjs').status,0)
    assert.notEqual(run('build.mjs',{INHUIS_IOS_CI_LOOPBACK:'false'}).status,0)
    assert.notEqual(run('build.mjs',{RUNNER_OS:'Linux'}).status,0)
    const built = run('build.mjs')
    assert.equal(built.status,0,built.stderr)
    assert.match(readFileSync(join(dir,'dist/offline.html'),'utf8'),/href="https:\/\/127\.0\.0\.1:18443"/)
  } finally { rmSync(dir,{recursive:true,force:true}) }
})
