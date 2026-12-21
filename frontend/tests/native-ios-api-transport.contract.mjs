import test from 'node:test'
import assert from 'node:assert/strict'
import { webcrypto } from 'node:crypto'
import { installNativeIosApiTransport } from '../src/lib/nativeIosApiTransport.js'
import { nativeBackendOrigin, prepareSceneDelegate } from '../../packaging/ios-inhuis-probe/prepare-native-api.mjs'
import { DISTRIBUTION_BUNDLE_ID } from '../../packaging/ios-inhuis-probe/distribution-profile.mjs'
import { readFileSync } from 'node:fs'

function mock({ platform = 'ios', native = true, href = 'capacitor://localhost/home', plugin = true } = {}) {
  const calls = [], browser = [], cancelled = []
  const win = {
    location: new URL(href), crypto: webcrypto,
    Capacitor: { isNativePlatform: () => native, getPlatform: () => platform, Plugins: {} },
    fetch: async (...args) => { browser.push(args); return new Response('web') },
  }
  if (plugin) win.Capacitor.Plugins.InhuisApiTransport = {
    request: async value => {
      calls.push(value)
      return { status: 200, headers: { 'Content-Type': 'application/json', 'Set-Cookie': 'hidden', Cookie: 'hidden' },
        body: btoa('{"ok":true}') }
    },
    cancel: async value => { cancelled.push(value) },
  }
  return { win, calls, browser, cancelled }
}

test('desktop, Android and existing HTTPS iOS simulator use the existing web transport unchanged', async () => {
  for (const options of [{ native: false, href: 'https://test.example/home' },
      { platform: 'android' }, { href: 'https://127.0.0.1:18443/login' }]) {
    const { win, calls, browser } = mock(options)
    const original = win.fetch
    assert.equal(installNativeIosApiTransport(win), false)
    assert.equal(win.fetch, original)
    await win.fetch('/api/session')
    assert.equal(calls.length, 0)
    assert.equal(browser.length, 1)
  }
})

test('bundled iOS routes relative API only, and keeps request/response semantics', async () => {
  const { win, calls, browser } = mock()
  assert.equal(installNativeIosApiTransport(win), true)
  assert.equal(installNativeIosApiTransport(win), false)
  const response = await win.fetch('/api/auth/login?q=1', {
    method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
    body: '{"email":"synthetic@example.invalid"}',
  })
  assert.equal(calls[0].path, '/api/auth/login?q=1')
  assert.equal(calls[0].method, 'POST')
  assert.equal(calls[0].headers['content-type'], 'application/json')
  assert.equal(atob(calls[0].body), '{"email":"synthetic@example.invalid"}')
  assert.equal(response.headers.get('set-cookie'), null)
  assert.equal(response.headers.get('cookie'), null)
  assert.deepEqual(await response.json(), { ok: true })
  assert.equal(browser.length, 0)
  await win.fetch('/assets/logo.svg')
  assert.equal(browser.length, 1)
  await win.fetch(new Request('capacitor://localhost/api/session'))
  assert.equal(calls[1].path, '/api/session')
})

test('FormData is serialized with the actual boundary; 401 and empty responses are preserved', async () => {
  const { win, calls } = mock()
  installNativeIosApiTransport(win)
  const form = new FormData()
  form.append('file', new Blob(['receipt']), 'test.txt')
  await win.fetch('/api/receipts/import', { method: 'POST', body: form })
  const boundary = calls[0].headers['content-type'].match(/boundary=(.+)$/)[1]
  assert.ok(atob(calls[0].body).includes('--' + boundary))
  assert.ok(atob(calls[0].body).includes('receipt'))
  win.Capacitor.Plugins.InhuisApiTransport.request = async () => ({ status: 401, headers: {}, body: btoa('{"detail":"expired"}') })
  assert.equal((await win.fetch('/api/session')).status, 401)
  win.Capacitor.Plugins.InhuisApiTransport.request = async () => ({ status: 204, headers: {}, body: '' })
  const empty = await win.fetch('/api/auth/logout', {method:'POST'})
  assert.equal(empty.status, 204)
  assert.equal(await empty.text(), '')
})

test('missing plugin, foreign API origin, omit, and redirects fail closed without browser fallback', async () => {
  const { win, calls, browser } = mock()
  installNativeIosApiTransport(win)
  for (const url of ['https://outside.invalid/api/session', '//outside.invalid/api/session', '/api/session#fragment']) {
    await assert.rejects(win.fetch(url), /Onveilige/)
  }
  await assert.rejects(win.fetch('/api/session', {credentials:'omit'}), /niet ondersteund/)
  assert.equal(calls.length, 0)
  win.Capacitor.Plugins.InhuisApiTransport.request = async () => ({status:302, headers:{location:'https://outside.invalid'}, body:''})
  await assert.rejects(win.fetch('/api/session'), /Ongeldig/)
  delete win.Capacitor.Plugins.InhuisApiTransport
  await assert.rejects(win.fetch('/api/session'), /niet beschikbaar/)
  assert.equal(browser.length, 0)
})

test('AbortSignal rejects promptly and cancels native request without retry', async () => {
  const { win, calls, cancelled } = mock()
  win.Capacitor.Plugins.InhuisApiTransport.request = value => {
    calls.push(value)
    return new Promise(() => {})
  }
  installNativeIosApiTransport(win)
  const controller = new AbortController()
  const pending = win.fetch('/api/onboarding', { signal: controller.signal })
  assert.equal(calls.length, 1)
  controller.abort()
  await assert.rejects(pending, { name: 'AbortError' })
  assert.equal(cancelled[0].requestId, calls[0].requestId)
  assert.equal(calls.length, 1)
})

const config = {appId:'nl.inhuis.iosprobe', server:{cleartext:false}}
const ci = {GITHUB_ACTIONS:'true', RUNNER_OS:'macOS'}
test('native backend configuration is explicit, HTTPS-only and never a remote app route', () => {
  assert.equal(nativeBackendOrigin(config, {}), '')
  assert.equal(nativeBackendOrigin({...config,server:{cleartext:false,url:'https://127.0.0.1:18443'}},ci), 'https://127.0.0.1:18443')
  assert.throws(() => nativeBackendOrigin({...config,server:{cleartext:false,url:'https://127.0.0.1:18443'}},{}))
  assert.throws(() => nativeBackendOrigin({...config,server:{cleartext:false,url:'https://other.invalid'}},ci))
  const env = {...ci,INHUIS_IOS_ENV:'test',INHUIS_IOS_API_ORIGIN:'https://test.example.invalid',INHUIS_IOS_API_HOST:'test.example.invalid'}
  assert.equal(nativeBackendOrigin(config, env), 'https://test.example.invalid')
  for (const origin of ['http://test.example.invalid','https://foreign.invalid','https://test.example.invalid/api','https://user:test@test.example.invalid','https://test.example.invalid/?token=x']) {
    assert.throws(() => nativeBackendOrigin(config, {...env,INHUIS_IOS_API_ORIGIN:origin}))
  }
  assert.throws(() => nativeBackendOrigin(config, {...env,INHUIS_IOS_ENV:'production'}))
  assert.throws(() => nativeBackendOrigin({...config, plugins:{CapacitorCookies:{enabled:true}}},env))
})

test('distribution bundle uses native backend origin only, never the simulator remote route', () => {
  const distribution = {appId:DISTRIBUTION_BUNDLE_ID,appName:'Inhuis',webDir:'dist',server:{cleartext:false}}
  assert.equal(nativeBackendOrigin(distribution,{}),'')
  assert.throws(() => nativeBackendOrigin({...distribution,
    server:{cleartext:false,url:'https://127.0.0.1:18443'}},ci))
  const env = {...ci,INHUIS_IOS_ENV:'test',INHUIS_IOS_API_ORIGIN:'https://ios-test.example.com',
    INHUIS_IOS_API_HOST:'ios-test.example.com'}
  assert.equal(nativeBackendOrigin(distribution,env),'https://ios-test.example.com')
  assert.throws(() => nativeBackendOrigin(distribution,{...env,INHUIS_IOS_ENV:'production'}))
  assert.throws(() => nativeBackendOrigin(distribution,{...env,
    INHUIS_IOS_API_ORIGIN:'https://127.0.0.1',INHUIS_IOS_API_HOST:'127.0.0.1'}))
  assert.throws(() => nativeBackendOrigin({...distribution,appId:'nl.inhuis.unknown'},env))
})

test('generated Capacitor scene registers exactly one native transport and refuses an unknown template', () => {
  const transport = readFileSync(new URL('../../packaging/ios-inhuis-probe/InhuisApiTransport.swift',import.meta.url),'utf8')
  const template = 'window?.rootViewController = CAPBridgeViewController()'
  const result = prepareSceneDelegate(template, transport)
  assert.match(result, /window\?\.rootViewController = InhuisBridgeViewController\(\)/)
  assert.match(result, /registerPluginInstance\(InhuisApiTransportPlugin\(\)\)/)
  assert.throws(() => prepareSceneDelegate(result, transport))
  assert.throws(() => prepareSceneDelegate('unexpected', transport))
})
