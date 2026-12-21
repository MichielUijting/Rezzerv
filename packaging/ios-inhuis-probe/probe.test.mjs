import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, mkdtempSync, cpSync, rmSync, mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawnSync } from 'node:child_process'
import { runInNewContext } from 'node:vm'
import { nextScreen, platformEvidence } from './probe.mjs'
import { validatedTestServer } from './server-target.mjs'
import { SIMULATOR_BUNDLE_ID, DISTRIBUTION_BUNDLE_ID, distributionDeviceConfig, assertDistributionDeviceConfig, distributionTestOrigin } from './distribution-profile.mjs'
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

// Exercise the exact pure geometry functions used by the native driver.
test('native viewport restoration rejects reduced, displaced and zoomed viewports', () => {
  const driver = readFileSync(new URL('./fullstack/driver.js', import.meta.url), 'utf8')
  const start = driver.indexOf('function viewportRestored(')
  const end = driver.indexOf('async function awaitRestoredViewport(', start)
  assert.ok(start >= 0 && end > start)
  const { viewportRestored, navigationBottomLimit } = runInNewContext(
    driver.slice(start, end) + '\n;({viewportRestored,navigationBottomLimit})')
  const full = {innerHeight:844,innerWidth:390,visualHeight:844,visualWidth:390,offsetTop:0,offsetLeft:0,scale:1}
  assert.equal(viewportRestored(full,full),true)
  for (const changed of [{visualHeight:510},{innerHeight:510},{offsetTop:40},{scale:1.2},{visualWidth:320}]) {
    assert.equal(viewportRestored({...full,...changed},full),false)
  }
  assert.equal(viewportRestored({...full,visualHeight:843.5},full),true)
  assert.equal(navigationBottomLimit(full,34),811)
  assert.equal(navigationBottomLimit({...full,visualHeight:510,offsetTop:20},34),497)
  assert.ok(812 > navigationBottomLimit(full,34))
})

test('unsigned device path stages and verifies the canonical built frontend, not the probe', () => {
  const root = mkdtempSync(join(tmpdir(), 'inhuis-ios-device-bundle-'))
  try {
    const probe = join(root, 'packaging', 'ios-inhuis-probe')
    const frontend = join(root, 'frontend', 'dist')
    mkdirSync(join(frontend, 'assets'), { recursive: true })
    mkdirSync(join(probe, 'dist'), { recursive: true })
    for (const file of ['device-web-bundle.mjs','distribution-profile.mjs','server-target.mjs']) {
      cpSync(new URL('./'+file, import.meta.url), join(probe, file))
    }
    cpSync(new URL('./capacitor.config.json', import.meta.url), join(probe, 'capacitor.config.json'))
    const configPath = join(probe, 'capacitor.config.json')
    const version = 'Rezzerv-MVP-v01.12.563'
    writeFileSync(join(root, 'VERSION.txt'), version + '\n')
    writeFileSync(join(frontend, 'version.json'), JSON.stringify({ version }))
    writeFileSync(join(frontend, 'index.html'), '<script type="module" src="/assets/app-test.js"></script>')
    writeFileSync(join(frontend, 'assets', 'app-test.js'), 'export {}')
    writeFileSync(join(probe, 'dist', 'offline.html'), 'stale fixture')
    const run = (...args) => spawnSync(process.execPath, [join(probe, 'device-web-bundle.mjs'), ...args], { encoding: 'utf8' })
    assert.equal(run('version').stdout.trim(), '1.12.563')
    assert.equal(run('bundle-id').stdout.trim(), DISTRIBUTION_BUNDLE_ID)
    const original = readFileSync(configPath, 'utf8')
    const invalid = JSON.parse(original)
    invalid.server.url = 'https://other.example.com'
    writeFileSync(configPath, JSON.stringify(invalid))
    assert.notEqual(run('prepare').status, 0)
    writeFileSync(configPath, original)
    writeFileSync(join(frontend, 'version.json'), JSON.stringify({ version: 'wrong' }))
    assert.notEqual(run('prepare').status, 0)
    writeFileSync(join(frontend, 'version.json'), JSON.stringify({ version }))
    const prepared = run('prepare')
    assert.equal(prepared.status, 0, prepared.stderr)
    const config = JSON.parse(readFileSync(configPath, 'utf8'))
    assert.equal(config.appId, DISTRIBUTION_BUNDLE_ID)
    assert.deepEqual(config.server, { cleartext: false })
    assert.equal(run('verify-config',configPath).status,0)
    writeFileSync(configPath, original)
    assert.notEqual(run('verify-config',configPath).status,0)
    writeFileSync(configPath,JSON.stringify(config))
    const dist = join(probe, 'dist')
    assert.equal(run('verify', dist).status, 0)
    writeFileSync(join(dist, 'offline.html'), 'fixture')
    assert.notEqual(run('verify', dist).status, 0)
    rmSync(join(dist, 'offline.html'))
    writeFileSync(join(dist, 'assets', 'app-test.js'), 'different')
    assert.notEqual(run('verify', dist).status, 0)
  } finally { rmSync(root, { recursive: true, force: true }) }
})

test('distribution identity is distinct from the simulator and never accepts runtime routing overrides', () => {
  const probe = JSON.parse(readFileSync(new URL('./capacitor.config.json',import.meta.url),'utf8'))
  assert.equal(probe.appId,SIMULATOR_BUNDLE_ID)
  assert.notEqual(DISTRIBUTION_BUNDLE_ID,SIMULATOR_BUNDLE_ID)
  const distribution = distributionDeviceConfig(probe)
  assert.equal(distribution.appId,DISTRIBUTION_BUNDLE_ID)
  assert.equal(probe.appId,SIMULATOR_BUNDLE_ID)
  assertDistributionDeviceConfig(distribution)
  for (const server of [
    {cleartext:true}, {cleartext:false,url:'https://test.example.com'},
    {cleartext:false,errorPath:'offline.html'}, {cleartext:false,allowNavigation:['*']},
    {cleartext:false,hostname:'other'}, {cleartext:false,iosScheme:'https'},
  ]) assert.throws(() => assertDistributionDeviceConfig({...distribution,server}))
  assert.throws(() => assertDistributionDeviceConfig({...distribution,
    plugins:{CapacitorHttp:{enabled:true}}}))
  assert.throws(() => distributionDeviceConfig(distribution))
})

test('distribution test origin requires explicit standard HTTPS DNS hostname', () => {
  assert.equal(distributionTestOrigin('https://ios-test.example.com/','ios-test.example.com'),
    'https://ios-test.example.com')
  for (const [url,host] of [
    ['http://ios-test.example.com','ios-test.example.com'],
    ['https://ios-test.example.com:8443','ios-test.example.com'],
    ['https://ios-test.example.com/path','ios-test.example.com'],
    ['https://ios-test.example.com/','different.example.com'],
    ['https://192.168.1.1','192.168.1.1'], ['https://10.0.0.1','10.0.0.1'],
    ['https://[::1]','[::1]'], ['https://0x7f000001','127.0.0.1'],
    ['https://test.local','test.local'], ['https://test.internal','test.internal'],
    ['https://test.invalid','test.invalid'], ['https://test.localhost','test.localhost'],
    ['https://singlelabel','singlelabel'], ['https://test.example.com.','test.example.com.'],
  ]) assert.throws(() => distributionTestOrigin(url,host))
})

test('existing device job produces an unsigned archive, not an uploaded or signed package', () => {
  const workflow = readFileSync(new URL('../../.github/workflows/ios-inhuis-feasibility.yml',import.meta.url),'utf8')
  const device = workflow.slice(workflow.indexOf('  device-compile:'),workflow.indexOf('  native-app:'))
  assert.match(device,/xcodebuild .* -archivePath "\$archive" CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO .* archive/)
  assert.match(device,/Products\/Applications\/App\.app/)
  assert.match(device,/ApplicationProperties:CFBundleIdentifier/)
  assert.match(device,/device-web-bundle\.mjs verify-config/)
  assert.match(device,/embedded\.mobileprovision/)
  assert.match(device,/INHUIS_IOS_ENV= INHUIS_IOS_API_ORIGIN= INHUIS_IOS_API_HOST=/)
  assert.match(device,/Inhuis-unsigned-iphone-archive\.zip\.sha256/)
  assert.doesNotMatch(device,/-exportArchive|notarytool|altool|upload-app|app-store-connect|security import/)
})
