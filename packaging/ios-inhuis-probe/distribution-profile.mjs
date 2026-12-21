// One proposed distribution identity; the Apple team must confirm registration
// before signing. Do not register an ID or contact Apple from this module.
import assert from 'node:assert/strict'
import { validatedTestServer } from './server-target.mjs'

export const SIMULATOR_BUNDLE_ID = 'nl.inhuis.iosprobe'
export const DISTRIBUTION_BUNDLE_ID = 'nl.inhuis.app'

export function distributionDeviceConfig(probeConfig) {
  // Start only with the checked-in offline probe's canonical configuration.
  assert.deepEqual(probeConfig, {
    appId: SIMULATOR_BUNDLE_ID, appName: 'Inhuis', webDir: 'dist',
    server: { cleartext: false, errorPath: 'offline.html' },
  })
  return {
    ...probeConfig, appId: DISTRIBUTION_BUNDLE_ID, server: { cleartext: false },
  }
}

export function assertDistributionDeviceConfig(config) {
  assert.equal(config.appId, DISTRIBUTION_BUNDLE_ID)
  assert.equal(config.appName, 'Inhuis')
  assert.equal(config.webDir, 'dist')
  // Preserve the local Capacitor origin and normal ATS policy. No remote app
  // URL, fallback navigation, custom local hostname/scheme or cleartext route.
  assert.deepEqual(config.server, { cleartext: false })
  assert.notEqual(config.plugins?.CapacitorHttp?.enabled, true)
  assert.notEqual(config.plugins?.CapacitorCookies?.enabled, true)
}

// Syntax/policy only. DNS, certificate ownership, isolation of the backend
// and actual on-device connectivity are separate operational proof requirements.
export function distributionTestOrigin(input, expectedHost) {
  const origin = validatedTestServer(input, expectedHost)
  const url = new URL(origin)
  assert.equal(url.port, '', 'Distribution test origin must use standard HTTPS')
  const host = url.hostname
  const dns = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$/
  assert.ok(host.length <= 253 && dns.test(host) && /\.[a-z][a-z0-9-]*$/.test(host),
    'Distribution test origin must be a DNS hostname, not an IP address')
  assert.ok(!/\.(?:localhost|local|internal|test|invalid|onion)$/.test(host),
    'Reserved/private DNS suffix is not a distributable test target')
  return origin
}
