import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { validNativeAhLoginUrl } from '../src/features/storeConnections/nativeAhTransport.js'
const origin='https://inhuis-work.tailnet-example.ts.net'
const login='https://inhuis-work.tailnet-example.ts.net:8443/ah-oauth/launch/'+'a'.repeat(40)
assert.equal(validNativeAhLoginUrl(login,origin),true)
for(const bad of [login.replace('https:', 'http:'),login.replace(':8443', ':8011'),
  login.replace('inhuis-work.tailnet-example','untrusted.tailnet-example'),
  login+'?code=secret',login.replace('/ah-oauth/launch/', '/api/'),
  'http://localhost:8011/ah-oauth/launch/'+'a'.repeat(40)]) {
  assert.equal(validNativeAhLoginUrl(bad,origin),false,bad)
}
assert.equal(validNativeAhLoginUrl(login,'https://example.com'),false)
// Both sides must retain the exact pilot policy, including all rejection boundaries.
for (const [candidate, parent, expected] of [
  [login, origin, true],
  [login.replace('a'.repeat(40), 'a'.repeat(20)), origin, true],
  [login.replace('a'.repeat(40), 'a'.repeat(100)), origin, true],
  [login.replace('a'.repeat(40), 'a'.repeat(19)), origin, false],
  [login.replace('a'.repeat(40), 'a'.repeat(101)), origin, false],
  [login.replace('a'.repeat(40), 'a'.repeat(39) + '!'), origin, false],
  [login + '#fragment', origin, false],
  [login.replace('https://', 'https://user:pw@'), origin, false],
  [login, origin + ':8443', false],
  [login, origin.replace('https:', 'http:'), false],
  [login, 'invalid', false],
  [null, origin, false],
]) assert.equal(validNativeAhLoginUrl(candidate, parent), expected)

const frontend=readFileSync(new URL('../src/features/storeConnections/StoreConnectionsPage.jsx',import.meta.url),'utf8')
assert.doesNotMatch(frontend,/native_http=true/)
assert.match(frontend,/openNativeAhLogin\(data.login_url\)/)
const native=readFileSync(new URL('../../packaging/mobile-inhuis-app/app.mjs',import.meta.url),'utf8')
assert.match(native,/handleInhuisAhStart/)
assert.match(native,/nativeAhReturn/)
console.log('Native AH trusted HTTPS 8443 contracts: OK')
