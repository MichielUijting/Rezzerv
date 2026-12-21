// Unsigned distribution archive preparation; no backend configuration or signing.
import assert from 'node:assert/strict'
import { cpSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { DISTRIBUTION_BUNDLE_ID, distributionDeviceConfig, assertDistributionDeviceConfig } from './distribution-profile.mjs'

const probe = dirname(fileURLToPath(import.meta.url))
const root = resolve(probe, '../..')
const source = join(root, 'frontend/dist')
const configPath = join(probe, 'capacitor.config.json')
const staged = join(probe, 'dist')

function canonicalVersion() {
  const version = readFileSync(join(root, 'VERSION.txt'), 'utf8').trim()
  assert.match(version, /^Rezzerv-MVP-v0*\d+\.\d+\.\d+$/)
  return version
}

function files(dir, prefix = '') {
  return readdirSync(join(dir, prefix), { withFileTypes: true }).flatMap(entry => {
    const path = join(prefix, entry.name)
    if (entry.isDirectory()) return files(dir, path)
    assert.ok(entry.isFile(), 'Unexpected non-file in frontend build: ' + path)
    return [path]
  })
}

function validateSource() {
  const paths = files(source)
  assert.equal(JSON.parse(readFileSync(join(source, 'version.json'), 'utf8')).version, canonicalVersion())
  const index = readFileSync(join(source, 'index.html'), 'utf8')
  const bundle = index.match(/<script\b[^>]*\bsrc="\/(assets\/[^"]+\.js)"[^>]*>/)
  assert.ok(bundle && paths.includes(bundle[1]), 'Missing compiled shared frontend entry')
  assert.ok(!paths.includes('probe.mjs') && !paths.includes('offline.html'), 'Probe fixture in device build')
  return paths
}

function verify(publicDir) {
  for (const path of validateSource()) {
    assert.ok(readFileSync(join(source, path)).equals(readFileSync(join(publicDir, path))),
      'Device bundle differs from shared frontend: ' + path)
  }
  for (const fixture of ['probe.mjs', 'offline.html']) {
    assert.ok(!files(publicDir).includes(fixture), 'Device contains probe fixture: ' + fixture)
  }
}

function prepare() {
  validateSource()
  const config = JSON.parse(readFileSync(configPath, 'utf8'))
  // Fail closed on changed probe config. Stage only the distribution identity
  // in the disposable Xcode checkout; never mutate the simulator source config.
  const distribution = distributionDeviceConfig(config)
  assertDistributionDeviceConfig(distribution)
  rmSync(staged, { recursive: true, force: true })
  cpSync(source, staged, { recursive: true })
  verify(staged)
  writeFileSync(configPath, JSON.stringify(distribution, null, 2) + '\n')
}

const [command, publicDir] = process.argv.slice(2)
switch (command) {
  case 'prepare':
    assert.equal(publicDir, undefined)
    prepare()
    break
  case 'verify':
    assert.ok(publicDir)
    verify(resolve(publicDir))
    break
  case 'verify-config':
    assert.ok(publicDir)
    assertDistributionDeviceConfig(JSON.parse(readFileSync(resolve(publicDir), 'utf8')))
    break
  case 'bundle-id':
    assert.equal(publicDir, undefined)
    console.log(DISTRIBUTION_BUNDLE_ID)
    break
  case 'version':
    assert.equal(publicDir, undefined)
    console.log(canonicalVersion().replace(/^Rezzerv-MVP-v0*/, ''))
    break
  default:
    throw Error('Expected prepare, verify <app-public-directory>, verify-config <config>, bundle-id, or version')
}
