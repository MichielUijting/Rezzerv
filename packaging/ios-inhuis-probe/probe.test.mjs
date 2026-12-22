import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, mkdtempSync, cpSync, rmSync, mkdirSync, writeFileSync, realpathSync, symlinkSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { spawnSync } from 'node:child_process'
import { runInNewContext } from 'node:vm'
import { EventEmitter } from 'node:events'
import { PassThrough } from 'node:stream'
import { publicAddress, qualifyReviewTarget, readTargetJson } from './review-target.mjs'
import { qualifiedNativeBackendOrigin } from './prepare-native-api.mjs'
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

test('review target rejects private, special-purpose and mapped addresses', () => {
  for (const [address,family] of [
    ['0.0.0.0',4], ['10.0.0.1',4], ['100.64.0.1',4], ['127.0.0.1',4],
    ['169.254.169.254',4], ['172.31.0.1',4], ['192.0.2.1',4], ['192.168.1.1',4],
    ['198.18.0.1',4], ['198.51.100.1',4], ['203.0.113.1',4],
    ['224.0.0.1',4], ['255.255.255.255',4], ['::',6], ['::1',6],
    ['::ffff:8.8.8.8',6], ['fc00::1',6], ['fe80::1',6], ['2001:db8::1',6],
    ['2002:7f00:1::1',6], ['3fff::1',6], ['8.8.8.8',6],
  ]) assert.equal(publicAddress(address,family),false,address)
  assert.equal(publicAddress('8.8.8.8',4),true)
  assert.equal(publicAddress('2606:4700::1111',6),true)
})

const reviewEnv = {
  INHUIS_IOS_ENV:'test', INHUIS_IOS_API_HOST:'ios-review.example.com',
  INHUIS_IOS_API_ORIGIN:'https://ios-review.example.com',
  INHUIS_IOS_REVIEW_DATABASE:'inhuis_testflight_abc123def456',
}
const reviewVersion = 'Rezzerv-MVP-v01.12.567'
const reviewAddresses = [{address:'8.8.8.8',family:4},{address:'2606:4700::1111',family:6}]
const successfulReviewJson = path => path === '/api/health'
  ? {status:'ok',datastore:'postgresql',database:reviewEnv.INHUIS_IOS_REVIEW_DATABASE}
  : {version:reviewVersion,source:'VERSION.txt'}

test('review qualification uses both existing read-only endpoints on every vetted DNS address', async () => {
  const calls=[]
  const result=await qualifyReviewTarget(reviewEnv.INHUIS_IOS_API_ORIGIN,reviewEnv,reviewVersion,{
    resolveHost:async (host,options)=>{
      assert.equal(host,reviewEnv.INHUIS_IOS_API_HOST)
      assert.equal(options.all,true)
      return reviewAddresses
    },
    getJson:async (host,address,path)=>{
      assert.equal(host,reviewEnv.INHUIS_IOS_API_HOST)
      calls.push([address.address,path])
      return successfulReviewJson(path)
    },
  })
  assert.equal(result,reviewEnv.INHUIS_IOS_API_ORIGIN)
  assert.deepEqual(calls,reviewAddresses.flatMap(a=>['/api/health','/api/version'].map(p=>[a.address,p])))
})

test('incomplete configuration and non-public DNS fail closed before any HTTP request', async () => {
  const origin=reviewEnv.INHUIS_IOS_API_ORIGIN
  const never=()=>assert.fail('unexpected HTTP call')
  for (const env of [
    {...reviewEnv,INHUIS_IOS_ENV:'production'},
    {...reviewEnv,INHUIS_IOS_REVIEW_DATABASE:undefined},
    {...reviewEnv,INHUIS_IOS_REVIEW_DATABASE:'rezzerv'},
    {...reviewEnv,INHUIS_IOS_REVIEW_DATABASE:'inhuis_ios_ci'},
    {...reviewEnv,INHUIS_IOS_API_HOST:'wrong.example.com'},
  ]) await assert.rejects(qualifyReviewTarget(origin,env,reviewVersion,{resolveHost:never,getJson:never}))
  for (const addresses of [
    [], [{address:'127.0.0.1',family:4}],
    [...reviewAddresses,{address:'192.168.1.1',family:4}],
    Array(9).fill(reviewAddresses[0]),
  ]) await assert.rejects(qualifyReviewTarget(origin,reviewEnv,reviewVersion,{
    resolveHost:async()=>addresses,getJson:never,
  }))
})

test('review target health, database and exact backend version must all match', async () => {
  for (const [path,bad] of [
    ['/api/health',null], ['/api/health',{status:'ok'}],
    ['/api/health',{status:'ok',datastore:'sqlite',database:reviewEnv.INHUIS_IOS_REVIEW_DATABASE}],
    ['/api/health',{status:'ok',datastore:'postgresql',database:'rezzerv'}],
    ['/api/version',{version:'different',source:'VERSION.txt'}],
    ['/api/version',{version:reviewVersion}],
  ]) await assert.rejects(qualifyReviewTarget(reviewEnv.INHUIS_IOS_API_ORIGIN,reviewEnv,reviewVersion,{
    resolveHost:async()=>reviewAddresses,
    getJson:async (_host,_address,p)=>p===path?bad:successfulReviewJson(p),
  }))
  await assert.rejects(qualifyReviewTarget(reviewEnv.INHUIS_IOS_API_ORIGIN,reviewEnv,reviewVersion,{
    resolveHost:async()=>reviewAddresses,getJson:async()=>{throw Error('TLS failure')},
  }))
})

test('review HTTPS transport pins DNS, preserves hostname validation and rejects redirects or invalid bodies', async () => {
  const host=reviewEnv.INHUIS_IOS_API_HOST
  const target=reviewAddresses[0]
  function fake(status,body,type='application/json') {
    return (options,callback)=>{
      assert.equal(options.hostname,host)
      assert.equal(options.servername,host)
      assert.equal(options.rejectUnauthorized,true)
      assert.equal(options.agent,false)
      assert.equal(options.minVersion,'TLSv1.2')
      assert.equal(options.method,'GET')
      assert.equal(options.path,'/api/health')
      options.lookup(host,{},(error,address,family)=>{
        assert.equal(error,null); assert.equal(address,target.address); assert.equal(family,target.family)
      })
      const response=new PassThrough()
      response.statusCode=status
      response.headers={'content-type':type}
      queueMicrotask(()=>{ callback(response); response.end(Buffer.from(body)) })
      return new EventEmitter()
    }
  }
  assert.deepEqual(await readTargetJson(host,target,'/api/health',fake(200,'{"status":"ok"}')),{status:'ok'})
  for (const fakeRequest of [
    fake(302,'{}'),fake(503,'{}'),fake(200,'{}','text/html'),fake(200,'not JSON'),
    fake(200,'x'.repeat(32769)),
  ]) await assert.rejects(readTargetJson(host,target,'/api/health',fakeRequest))
})

test('only configured physical builds invoke live qualification, before writing or emitting the origin', async () => {
  const probe=JSON.parse(readFileSync(new URL('./capacitor.config.json',import.meta.url),'utf8'))
  const distribution=distributionDeviceConfig(probe)
  const never=()=>assert.fail('unexpected qualification or version read')
  assert.equal(await qualifiedNativeBackendOrigin(distribution,{},never,never),'')
  assert.equal(await qualifiedNativeBackendOrigin(probe,reviewEnv,never,never),reviewEnv.INHUIS_IOS_API_ORIGIN)
  let calls=0
  assert.equal(await qualifiedNativeBackendOrigin(distribution,reviewEnv,()=>reviewVersion,
    async (origin,env,version)=>{
      assert.equal(origin,reviewEnv.INHUIS_IOS_API_ORIGIN)
      assert.equal(env,reviewEnv)
      assert.equal(version,reviewVersion)
      calls++
    }),reviewEnv.INHUIS_IOS_API_ORIGIN)
  assert.equal(calls,1)
  await assert.rejects(qualifiedNativeBackendOrigin(distribution,reviewEnv,()=>reviewVersion,
    async()=>{throw Error('unqualified target')}))
  const cli=readFileSync(new URL('./prepare-native-api.mjs',import.meta.url),'utf8')
  assert.ok(cli.indexOf('await qualifiedNativeBackendOrigin(config, process.env') <
    cli.indexOf('writeFileSync(scene, prepareSceneDelegate'))
})

test('actual native preparation CLI refuses an unqualified distribution target without changing its project', () => {
  const temp=realpathSync(mkdtempSync(join(tmpdir(),'inhuis-review-target-')))
  try {
    const dir=join(temp,'actual')
    const probe=join(dir,'packaging','ios-inhuis-probe')
    const scene=join(probe,'ios','App','App','SceneDelegate.swift')
    mkdirSync(join(probe,'ios','App','App'),{recursive:true})
    for (const file of ['prepare-native-api.mjs','distribution-profile.mjs','server-target.mjs','review-target.mjs']) {
      cpSync(new URL('./'+file,import.meta.url),join(probe,file))
    }
    const canonical=JSON.parse(readFileSync(new URL('./capacitor.config.json',import.meta.url),'utf8'))
    writeFileSync(join(probe,'capacitor.config.json'),JSON.stringify(distributionDeviceConfig(canonical)))
    writeFileSync(join(dir,'VERSION.txt'),reviewVersion+'\n')
    const source='window?.rootViewController = CAPBridgeViewController()'
    writeFileSync(scene,source)
    writeFileSync(join(probe,'InhuisApiTransport.swift'),'class InhuisBridgeViewController: CAPBridgeViewController {}')
    // macOS's temporary directory may use a symlink (/var -> /private/var).
    // Exercise both real and aliased paths on every CI platform, not just macOS.
    const alias=join(temp,'alias')
    symlinkSync(dir,alias,'junction')
    for (const entry of [join(probe,'prepare-native-api.mjs'),
      join(alias,'packaging','ios-inhuis-probe','prepare-native-api.mjs')]) {
      writeFileSync(scene,source)
      const run=env=>spawnSync(process.execPath,[entry],{
        env:{...process.env,GITHUB_ACTIONS:'true',RUNNER_OS:'macOS',...env},encoding:'utf8',
      })
      const blocked=run({...reviewEnv,INHUIS_IOS_REVIEW_DATABASE:''})
      assert.notEqual(blocked.status,0,entry)
      assert.equal(blocked.stdout,'')
      assert.match(blocked.stderr,/Explicit dedicated TestFlight database name required/)
      assert.equal(readFileSync(scene,'utf8'),source)
      const offline=run({INHUIS_IOS_ENV:'',INHUIS_IOS_API_ORIGIN:'',INHUIS_IOS_API_HOST:''})
      assert.equal(offline.status,0,offline.stderr)
      assert.equal(offline.stdout.trim(),'')
      assert.match(readFileSync(scene,'utf8'),/window\?\.rootViewController = InhuisBridgeViewController\(\)/)
    }
  } finally { rmSync(temp,{recursive:true,force:true}) }
})
