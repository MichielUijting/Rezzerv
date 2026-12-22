// Build-time, read-only qualification of a deliberately provisioned review target.
// No credentials, writes, redirects, app runtime logic or new backend route.
import assert from 'node:assert/strict'
import { lookup } from 'node:dns/promises'
import { get } from 'node:https'
import { BlockList, isIP } from 'node:net'
import { distributionTestOrigin } from './distribution-profile.mjs'

const maxBytes = 32 * 1024
const timeoutMs = 10000
const maxAddresses = 8
const blocked4 = new BlockList()
for (const [ip, bits] of [
  ['0.0.0.0',8], ['10.0.0.0',8], ['100.64.0.0',10], ['127.0.0.0',8],
  ['169.254.0.0',16], ['172.16.0.0',12], ['192.0.0.0',24], ['192.0.2.0',24],
  ['192.88.99.0',24], ['192.168.0.0',16], ['198.18.0.0',15],
  ['198.51.100.0',24], ['203.0.113.0',24], ['224.0.0.0',3],
]) blocked4.addSubnet(ip, bits, 'ipv4')
const global6 = new BlockList()
global6.addSubnet('2000::', 3, 'ipv6')
const blocked6 = new BlockList()
for (const [ip, bits] of [
  ['2001::',23], ['2001:db8::',32], ['2002::',16], ['3fff::',20],
]) blocked6.addSubnet(ip, bits, 'ipv6')

export function publicAddress(address, family) {
  if (typeof address !== 'string' || address.includes('%') || isIP(address) !== family) return false
  if (family === 4) return !blocked4.check(address, 'ipv4')
  if (family === 6) return global6.check(address, 'ipv6') && !blocked6.check(address, 'ipv6')
  return false
}

// Pin the validated address while retaining the original DNS hostname for
// HTTPS Host, SNI and normal certificate hostname verification. Never follow
// redirects or allow the caller to choose a different API path.
export function readTargetJson(host, target, path, request = get) {
  assert.ok(publicAddress(target.address, target.family), 'Review target must resolve publicly')
  assert.ok(['/api/health', '/api/version'].includes(path))
  return new Promise((resolve, reject) => {
    const req = request({
      hostname: host, servername: host, port: 443, path, method: 'GET',
      agent: false, family: target.family, autoSelectFamily: false,
      lookup: (_name, options, done) => {
        if (options?.all) done(null, [target])
        else done(null, target.address, target.family)
      },
      rejectUnauthorized: true, minVersion: 'TLSv1.2',
      headers: { Accept: 'application/json', 'Cache-Control': 'no-cache' },
      signal: AbortSignal.timeout(timeoutMs),
    }, response => {
      if (response.statusCode !== 200 ||
          !/^application\/json(?:\s*;|$)/i.test(response.headers['content-type'] || '')) {
        response.destroy()
        reject(Error('Review target did not return HTTP 200 JSON'))
        return
      }
      let size = 0
      const chunks = []
      response.on('data', chunk => {
        size += chunk.length
        if (size > maxBytes) {
          response.destroy()
          reject(Error('Review target response exceeds limit'))
        } else chunks.push(chunk)
      })
      response.on('error', () => reject(Error('Review target response failed')))
      response.on('aborted', () => reject(Error('Review target response interrupted')))
      response.on('end', () => {
        try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))) }
        catch { reject(Error('Invalid review target JSON')) }
      })
    })
    req.on('error', () => reject(Error('Review target HTTPS request failed')))
  })
}

async function resolveWithDeadline(host, resolveHost) {
  let timer
  try {
    return await Promise.race([
      resolveHost(host, { all: true, verbatim: true }),
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(Error('Review target DNS deadline exceeded')), timeoutMs)
      }),
    ])
  } finally { clearTimeout(timer) }
}

// A matching database name is evidence of the server's reported configuration,
// NEVER evidence that its volume/data/credentials are truly isolated. That
// remains a separate operator-verified precondition for provisioning the host.
export async function qualifyReviewTarget(origin, env, version, {
  resolveHost = lookup, getJson = readTargetJson,
} = {}) {
  const validated = distributionTestOrigin(origin, env.INHUIS_IOS_API_HOST)
  assert.equal(env.INHUIS_IOS_ENV, 'test')
  const database = env.INHUIS_IOS_REVIEW_DATABASE
  assert.ok(typeof database === 'string' && /^inhuis_testflight_[a-z0-9]{12,40}$/.test(database),
    'Explicit dedicated TestFlight database name required')
  assert.match(version, /^Rezzerv-MVP-v0*\d+\.\d+\.\d+$/)
  const host = new URL(validated).hostname
  const addresses = await resolveWithDeadline(host, resolveHost)
  assert.ok(Array.isArray(addresses) && addresses.length > 0 && addresses.length <= maxAddresses,
    'Missing or excessive review target DNS addresses')
  // Refuse the entire target on mixed public/private answers.
  assert.ok(addresses.every(a => publicAddress(a.address, a.family)),
    'Review target resolves to a non-public address')
  await Promise.all(addresses.map(async address => {
    const [health, release] = await Promise.all([
      getJson(host, address, '/api/health'),
      getJson(host, address, '/api/version'),
    ])
    assert.ok(health?.status === 'ok' && health?.datastore === 'postgresql' && health?.database === database,
      'Review target health or dedicated database identity mismatch')
    assert.ok(release?.version === version && release?.source === 'VERSION.txt',
      'Review target backend version mismatch')
  }))
  return validated
}
