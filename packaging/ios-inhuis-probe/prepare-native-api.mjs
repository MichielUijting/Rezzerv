// Adapt the generated Capacitor 8.6 SceneDelegate, without maintaining a second Xcode project.
import assert from 'node:assert/strict'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { validatedTestServer } from './server-target.mjs'
import { SIMULATOR_BUNDLE_ID, DISTRIBUTION_BUNDLE_ID, assertDistributionDeviceConfig, distributionTestOrigin } from './distribution-profile.mjs'

import { qualifyReviewTarget } from './review-target.mjs'

const root = dirname(fileURLToPath(import.meta.url))
const ci = env => env.GITHUB_ACTIONS === 'true' && env.RUNNER_OS === 'macOS'

export function nativeBackendOrigin(config, env) {
  assert.ok([SIMULATOR_BUNDLE_ID, DISTRIBUTION_BUNDLE_ID].includes(config.appId))
  const distribution = config.appId === DISTRIBUTION_BUNDLE_ID
  if (distribution) assertDistributionDeviceConfig(config)
  assert.equal(config.server?.cleartext, false)
  assert.equal(config.server?.allowNavigation, undefined)
  assert.notEqual(config.plugins?.CapacitorHttp?.enabled, true)
  assert.notEqual(config.plugins?.CapacitorCookies?.enabled, true)
  if (config.server?.url) {
    // Existing disposable fullstack simulator only. No new remote-runtime route.
    assert.ok(!distribution && ci(env) && !env.INHUIS_IOS_API_ORIGIN)
    assert.equal(config.server.url, 'https://127.0.0.1:18443')
    return validatedTestServer(config.server.url, '127.0.0.1', { allowCiLoopback: true })
  }
  if (!env.INHUIS_IOS_API_ORIGIN && !env.INHUIS_IOS_API_HOST) return ''
  // Explicit test-only target for the bundled build; syntax is not qualification.
  assert.equal(env.INHUIS_IOS_ENV, 'test')
  if (distribution) return distributionTestOrigin(env.INHUIS_IOS_API_ORIGIN, env.INHUIS_IOS_API_HOST)
  return validatedTestServer(env.INHUIS_IOS_API_ORIGIN, env.INHUIS_IOS_API_HOST)
}

// Validate before writing the generated native project or returning a plist origin.
export async function qualifiedNativeBackendOrigin(config, env, readVersion, qualify = qualifyReviewTarget) {
  const origin = nativeBackendOrigin(config, env)
  if (origin && config.appId === DISTRIBUTION_BUNDLE_ID) {
    await qualify(origin, env, readVersion())
  }
  return origin
}

export function prepareSceneDelegate(source, transport) {
  const marker = 'window?.rootViewController = CAPBridgeViewController()'
  assert.equal(source.split(marker).length, 2, 'Unexpected Capacitor SceneDelegate template')
  assert.ok(!source.includes('InhuisBridgeViewController'), 'Existing native transport integration')
  assert.ok(transport.includes('class InhuisBridgeViewController: CAPBridgeViewController'))
  return source.replace(marker, 'window?.rootViewController = InhuisBridgeViewController()') + '\n' + transport
}

// Node resolves the module's real path; argv may retain a symlink (macOS /var).
// Compare real paths so direct invocation cannot silently skip qualification.
if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) {
  assert.ok(ci(process.env), 'Disposable macOS CI checkout required')
  const config = JSON.parse(readFileSync(join(root, 'capacitor.config.json'), 'utf8'))
  const origin = await qualifiedNativeBackendOrigin(config, process.env,
    () => readFileSync(resolve(root, '../../VERSION.txt'), 'utf8').trim())
  const scene = join(root, 'ios/App/App/SceneDelegate.swift')
  const source = readFileSync(scene, 'utf8')
  const transport = readFileSync(join(root, 'InhuisApiTransport.swift'), 'utf8')
  writeFileSync(scene, prepareSceneDelegate(source, transport))
  // Machine-readable origin passed to PlistBuddy; no credentials or arbitrary URL.
  console.log(origin)
}
