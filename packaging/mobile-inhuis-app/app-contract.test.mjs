import assert from 'node:assert/strict'
import { secureInhuisUrl, secureInvitationUrl, validShellMessage, jumboNativeEventAllowed, lidlNativeEventAllowed, validNativeAhLaunch, nativeAhReturn, nativeBridgeAdvertisementScript } from './app-contract.mjs'
assert.equal(secureInhuisUrl('https://inhuis.example.nl'), 'https://inhuis.example.nl')
for (const url of ['http://inhuis.example.nl', 'https://inhuis.example.nl?token=secret',
  'https://user:pw@inhuis.example.nl', 'https://inhuis.example.nl:8011',
  'https://www.jumbo.com', 'file:///index.html', 'https://inhuis.example.nl/path']) {
  assert.equal(secureInhuisUrl(url), null)
}
const id='view-1',channel='b2766412-f716-4b33-a154-7491b2650480'
const data={kind:'inhuis-native-jumbo-start',channel,nonce:'c1794e11-13a8-4ddd-a3a2-cc61cffaecea'}
assert.equal(validShellMessage({id},id,channel,'https://inhuis.example.nl',data),true)
assert.equal(validShellMessage({id:'other'},id,channel,'https://inhuis.example.nl',data),false)
assert.equal(validShellMessage({id},id,'other','https://inhuis.example.nl',data),false)
const run={id:'jumbo-view',jumboOrigin:true,nonce:data.nonce,requestId:'test-request'}
const payload={kind:'inhuis-native-jumbo-data',nonce:run.nonce,
  data:{type:'inhuis:jumbo-complete',request_id:run.requestId,version:14,source_origin:'https://www.jumbo.com'}}
assert.equal(jumboNativeEventAllowed({id:'jumbo-view'},run,payload),true)
assert.equal(jumboNativeEventAllowed({id:'untrusted'},run,payload),false)
assert.equal(jumboNativeEventAllowed({id:'jumbo-view'},{...run,jumboOrigin:false},payload),false)
console.log('Android shell protocol contracts: OK')

const lidlRun={id:'lidl-view',lidlOrigin:true,nonce:data.nonce,requestId:'lidl-request'}
const lidlData={kind:'inhuis-native-lidl-data',nonce:data.nonce,
  data:{type:'inhuis:lidl-receipt',request_id:'lidl-request'}}
assert.equal(lidlNativeEventAllowed({id:'lidl-view'},lidlRun,lidlData),true)
assert.equal(lidlNativeEventAllowed({id:'wrong'},lidlRun,lidlData),false)
assert.equal(lidlNativeEventAllowed({id:'lidl-view'},lidlRun,{...lidlData,nonce:'bad'}),false)
assert.equal(lidlNativeEventAllowed({id:'lidl-view'},lidlRun,
  {...lidlData,data:{...lidlData.data,request_id:'other'}}),false)
assert.equal(lidlNativeEventAllowed({id:'lidl-view'},lidlRun,
  {...lidlData,data:{...lidlData.data,type:'inhuis:lidl-ack'}}),false)
assert.equal(validShellMessage({id},id,channel,'https://inhuis.example.nl',
  {...data,kind:'inhuis-native-lidl-start'}),true)
const appSource=(await import('node:fs')).readFileSync(new URL('./app.mjs', import.meta.url),'utf8')
for(const name of ['handleInhuisLidlMessage','handleLidlMessage','installLidlScript','transmitLidlToInhuis',
  'lidlNativeEventAllowed','inhuis-native-lidl-ack','inhuis:lidl-finish','closeLidl']) assert.match(appSource,new RegExp(name))
assert.match(appSource, /safeJumboOwner\(d.binding\)/)

const tailscale = 'https://inhuis-work.tailnet-example.ts.net'
const launch='https://inhuis-work.tailnet-example.ts.net:8443/ah-oauth/launch/' + 'a'.repeat(40)
assert.equal(validNativeAhLaunch(launch,tailscale),true)
for(const bad of [
 launch.replace(':8443',':8011'),launch.replace('https:', 'http:'),
 launch.replace('inhuis-work.tailnet-example','other.tailnet-example'),
 launch+'?token=secret','http://user@inhuis-work.tailnet-example.ts.net:8011/ah-oauth/launch/'+'a'.repeat(40)
]) assert.equal(validNativeAhLaunch(bad,tailscale),false,bad)
assert.deepEqual(nativeAhReturn(tailscale+'/onboarding/winkels?ah=connected',tailscale),
  {path:'/onboarding/winkels',result:'connected'})
assert.deepEqual(nativeAhReturn(tailscale+'/instellingen/winkelkoppelingen?ah=error',tailscale),
  {path:'/instellingen/winkelkoppelingen',result:'error'})
assert.equal(nativeAhReturn(tailscale+'/home?ah=connected',tailscale),null)
assert.equal(nativeAhReturn(tailscale+'/onboarding/winkels?ah=connected&token=secret',tailscale),null)
assert.equal(nativeAhReturn('https://other.ts.net/onboarding/winkels?ah=connected',tailscale),null)
assert.equal(validShellMessage({id},id,channel,tailscale,
  {...data,kind:'inhuis-native-ah-start'}),true)

// The production frontend minifies the runner: length is not an identity proof.
assert.doesNotMatch(appSource, /script\.length < 15000/)
assert.match(appSource, /script\.startsWith\('\/\* INHUIS_LIDL_NATIVE_V2 \*\/\('\)/)
assert.match(appSource, /if \(lidl \|\| jumbo \|\| ah \|\| opening\) return/)

assert.match(appSource, /await InAppBrowser.hide\(\{ id: run.id \}\)/)
assert.match(appSource, /armLidlWatchdog\(run,/)
assert.match(appSource, /code: shim \+ ';\\n' \+ script/)

assert.match(appSource, /function armLidlWatchdog\(run, message, delay = 60000\)/)
assert.match(appSource, /cmd.ok && cmd.known !== false && cmd.receipt_id === run.pendingReceiptId && !run.confirmedReceipts.has/)
assert.match(appSource, /run.receiptPhase && run.recoveries < 3/)
assert.match(appSource, /await InAppBrowser.show\(\{ id: run.id \}\)/)
const lidlOpen = appSource.slice(appSource.indexOf('url: lidlStore.url, javascriptBridgeOrigins:'), appSource.indexOf('run.id = browser.id', appSource.indexOf('url: lidlStore.url, javascriptBridgeOrigins:')))
assert.doesNotMatch(lidlOpen, /invisibilityMode:/)
assert.doesNotMatch(lidlOpen, /toolbarType: ToolBarType\.BLANK/)
const inhuisOpen = appSource.slice(appSource.indexOf('url: invitation?.url || origin'), appSource.indexOf('inhuis = { id: view.id'))
assert.match(inhuisOpen, /toolbarType: ToolBarType\.BLANK/)
assert.match(inhuisOpen, /enabledSafeTopMargin: true, useTopInset: true/)
assert.equal((appSource.match(/toolbarType: ToolBarType\.BLANK/g) || []).length, 1)

assert.match(appSource, /d.data.attempt_sequence === run.attemptSequence \+ 1/)
assert.match(appSource, /Inhuis bevestigt de ontvangen Lidl-bon niet.', 90000/)
assert.match(appSource, /Inhuis controleert eerder ontvangen Lidl-bon niet.', 90000/)

assert.match(appSource, /run.watchdogGeneration !== generation/)
assert.match(appSource, /stage === 'known-receipt-check'/)


// Android loads the same canonical Inhuis web frontend. Keep the previously
// proven native AH/Jumbo/Lidl flows, while ensuring the recovery progress is
// available in the APK's frontend contract after installing this candidate.
const historicalPanel = (await import('node:fs')).readFileSync(
  new URL('../../frontend/src/features/storeConnections/HistoricalImportProgress.jsx', import.meta.url), 'utf8')
assert.match(historicalPanel, /historical-stock-recalculate/)
assert.match(historicalPanel, /Bestaande bonnen opnieuw controleren/)
assert.match(historicalPanel, /historical-stock-outcome/)
assert.match(historicalPanel, /history-recalculate/)

const inviteOrigin = 'https://inhuis.example.nl'
const inviteUrl = inviteOrigin + '/uitnodiging/' + 'a'.repeat(43)
assert.deepEqual(secureInvitationUrl(inviteUrl, inviteOrigin), { origin: inviteOrigin, url: inviteUrl })
assert.deepEqual(secureInvitationUrl(inviteUrl), { origin: inviteOrigin, url: inviteUrl })
for (const invalid of [inviteUrl.replace('https:', 'http:'), inviteUrl + '?x=1', inviteUrl + '#x', inviteUrl.replace('inhuis.example.nl','other.example.nl'), inviteUrl.replace('https://','https://user@'), inviteUrl + '/extra']) assert.equal(secureInvitationUrl(invalid, inviteOrigin), null)
assert.match(appSource, /url: invitation\?\.url \|\| origin/)
assert.match(appSource, /localStorage\.setItem\('inhuis-secure-origin', origin\)/)

assert.match(appSource, /inhuisMessages = inhuisMessages\.then\(\(\) => handleInhuisMessage\(event\)\)/)
assert.match(appSource, /jumbo === run && run\.scriptInjected\) await InAppBrowser\.hide/)

// Exercise the actual advertisement script, including the late JS interface.
{
  const { runInNewContext } = await import('node:vm')
  const origin = 'https://inhuis.example.nl'
  const makeDocument = (actualOrigin = origin, subframe = false) => {
    const timers = [], events = []
    const win = { dispatchEvent: event => events.push(event.type) }
    win.top = subframe ? {} : win
    const location = { origin: actualOrigin }
    const context = { window: win, location, Event: class { constructor(type) { this.type = type } },
      setTimeout: fn => timers.push(fn) }
    return { win, location, timers, events, context }
  }
  const code = nativeBridgeAdvertisementScript(origin, channel)
  const late = makeDocument()
  runInNewContext(code, late.context)
  runInNewContext(code, late.context)
  assert.equal(late.timers.length, 1)
  assert.equal(late.win.__inhuisNativeShell, undefined)
  late.win.mobileApp = {postMessage() {}}
  late.timers.shift()()
  assert.equal(late.win.__inhuisNativeShell.channel, channel)
  assert.equal(late.win.__inhuisNativeShell.version, 1)
  assert.deepEqual(late.events, ['inhuis-native-shell-ready'])
  const wrong = makeDocument('https://other.example.nl')
  runInNewContext(code, wrong.context)
  assert.equal(wrong.timers.length, 0)
  assert.equal(wrong.win.__inhuisNativeShell, undefined)
  const frame = makeDocument(origin, true)
  runInNewContext(code, frame.context)
  assert.equal(frame.timers.length, 0)
  const moved = makeDocument()
  runInNewContext(code, moved.context)
  moved.location.origin = 'https://other.example.nl'
  moved.win.mobileApp = {postMessage() {}}
  moved.timers.shift()()
  assert.equal(moved.win.__inhuisNativeShell, undefined)
  const absent = makeDocument()
  runInNewContext(code, absent.context)
  let attempts = 0
  while (absent.timers.length && attempts++ < 50) absent.timers.shift()()
  assert.equal(attempts, 39)
  assert.equal(absent.timers.length, 0)
  assert.equal(absent.win.__inhuisNativeShell, undefined)
  assert.throws(() => nativeBridgeAdvertisementScript('http://inhuis.example.nl', channel))
  assert.throws(() => nativeBridgeAdvertisementScript(origin, 'invalid'))
}
assert.match(appSource, /nativeBridgeAdvertisementScript\(origin, channel\)/)
assert.match(appSource, /if \(!initialized \|\| opening \|\| inhuis\) return/)
