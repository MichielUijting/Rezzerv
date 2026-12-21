import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  shouldOfferStoreConnectionOnboarding,
  filterOnboardingReceiptStores,
  hasStoreOnboardingToResume,
  nextStoreForOnboarding, nextStoreForAutomaticResume, missingAutomaticStoreTransport, awaitPersonalHistoryCompletion, findResumablePersonalHistory, confirmStoreOnboardingOnce, AutoImportPausedError, awaitHistoricalStockConfirmation, isFinishedStoreResult, describeAhPartial, describeMeasuredImportActivity, describeStockConfirmation,
} from '../src/features/onboarding/onboardingStoreConnections.js'
import { detectMobileRetailerEnvironment } from '../src/features/storeConnections/retailerMobileEnvironment.js'
import { validNativeAhLaunchUrl } from '../src/features/storeConnections/nativeAhLaunchPolicy.js'
import { validNativeAhLoginUrl } from '../src/features/storeConnections/nativeAhTransport.js'
import { validNativeAhLaunch } from '../../packaging/mobile-inhuis-app/app-contract.mjs'

// The two technical security boundaries must call one policy implementation.
assert.strictEqual(validNativeAhLoginUrl, validNativeAhLaunchUrl)
assert.strictEqual(validNativeAhLaunch, validNativeAhLaunchUrl)

function read(path) {
  return readFileSync(new URL(path, import.meta.url), 'utf8')
}

const base = { onboarding_status: 'completed', can_manage: true, product_configuration: { receipt_processing_enabled: true } }
assert.equal(shouldOfferStoreConnectionOnboarding(base), true)
assert.equal(shouldOfferStoreConnectionOnboarding({ onboarding_status: 'completed', can_manage: true }), true)
assert.equal(shouldOfferStoreConnectionOnboarding({ ...base, onboarding_status: 'in_progress' }), false)
assert.equal(shouldOfferStoreConnectionOnboarding({ ...base, can_manage: false }), false)
assert.equal(shouldOfferStoreConnectionOnboarding({ ...base, product_configuration: { receipt_processing_enabled: false } }), false)
assert.equal(shouldOfferStoreConnectionOnboarding(null), false)
assert.deepEqual(filterOnboardingReceiptStores([
  { providerCode: 'jumbo' }, { providerCode: 'ah' }, { providerCode: 'aldi' },
  { providerCode: 'lidl' }, { providerCode: 'picnic' }, { providerCode: 'plus' },
]).map(row => row.providerCode), ['jumbo', 'ah', 'lidl'])
assert.deepEqual(filterOnboardingReceiptStores(null), [])

// Only pending/failed deliberately selected stores trigger a re-login offer.
// Browser launch and merely viewing a store never count as a success.
assert.equal(hasStoreOnboardingToResume(null), false)
assert.equal(hasStoreOnboardingToResume({ available: false, selected: ['ah'], results: {} }), false)
assert.equal(hasStoreOnboardingToResume({ available: true, selected: [], results: {} }), false)
assert.equal(hasStoreOnboardingToResume({ available: true, selected: ['ah', 'lidl'], results: { ah: 'success', lidl: 'failed' } }), true)
assert.equal(hasStoreOnboardingToResume({ available: true, selected: ['ah'], results: { ah: 'success' } }), false)
assert.equal(hasStoreOnboardingToResume({ available: true, selected: ['jumbo'], results: {} }), true)


assert.equal(nextStoreForOnboarding(['ah', 'jumbo', 'lidl'], {}, ''), 'ah')
assert.equal(nextStoreForOnboarding(['ah', 'jumbo', 'lidl'], { ah: 'failed' }, 'ah'), 'jumbo')
assert.equal(nextStoreForOnboarding(['ah', 'jumbo', 'lidl'], { ah: 'failed' }, ''), 'jumbo',
  'An AH OAuth redirect remount must not restart failed AH before untouched stores')
assert.equal(nextStoreForOnboarding(['ah', 'jumbo', 'lidl'], { ah: 'failed', jumbo: 'failed' }, ''), 'lidl')
assert.equal(nextStoreForOnboarding(['ah', 'jumbo', 'lidl'], { ah: 'failed', jumbo: 'success' }, 'jumbo'), 'lidl')
assert.equal(nextStoreForOnboarding(['ah', 'jumbo', 'lidl'], { ah: 'success', jumbo: 'success' }, 'lidl'), 'lidl')
assert.equal(nextStoreForOnboarding(['ah', 'jumbo'], { ah: 'success', jumbo: 'success' }, 'ah'), '')
assert.equal(nextStoreForOnboarding(['lidl'], {}, ''), 'lidl')
assert.equal(nextStoreForOnboarding(['ah','jumbo'], { ah:'failed', jumbo:'failed' }), '',
  'failed stores cannot be retried automatically')
assert.equal(nextStoreForOnboarding(['ah','jumbo'], { ah:'failed', jumbo:'failed' }, '', true), 'ah',
  'explicit user action can retry failed stores')
assert.equal(hasStoreOnboardingToResume({ available:true, selected:['lidl'], results:{ lidl:'empty' } }), false)
assert.equal(nextStoreForOnboarding(['jumbo','lidl'], {jumbo:'empty'}, ''), 'lidl')

const router = read('../src/app/router/AppRouter.jsx')
const onboarding = read('../src/features/onboarding/OnboardingPage.jsx')
const connections = read('../src/features/storeConnections/StoreConnectionsPage.jsx')
const choice = read('../src/features/onboarding/StoreOnboardingSelection.jsx')
const style = read('../src/features/onboarding/storeOnboardingSelection.css')
const progressClient = read('../src/features/onboarding/onboardingStoreConnections.js')
const progressBackend = read('../../backend/app/services/store_onboarding_progress_service.py')
const routes = read('../../backend/app/api/household_onboarding_routes.py')
const defaults = read('../../backend/app/services/quick_start_onboarding_service.py')
const mobileHelp = read('../src/features/storeConnections/RetailerBookmarkletHelp.jsx')
const compactStyle = read('../src/features/storeConnections/receiptConnectionCompact.css')
const home = read('../src/features/home/HomePage.jsx')
const oauth = read('../../backend/app/api/receipt_ah_oauth_proxy_routes.py')

assert.match(router, /shouldOfferStoreConnectionOnboarding\(completedOnboarding\)/)
assert.match(router, /path: '\/onboarding\/winkels', element: <Protected><OnboardingStoresRoute/)
assert.equal(hasStoreOnboardingToResume({ available: true, personal: true, pending: true, selected: [], results: {} }), true)
assert.equal(hasStoreOnboardingToResume({ available: true, personal: true, pending: false, selected: [], results: {} }), false)
assert.match(router, /progress\.personal !== true \|\| progress\.pending === true/)
assert.match(router, /<StoreConnectionsPage onboardingMode onFinish=/)
assert.match(router, /hasStoreOnboardingToResume\(progress\)/)
assert.match(onboarding, /onUseCaseSelected\?\.\(updated\)/)
assert.match(connections, /onboardingMode \? filterOnboardingReceiptStores\(overview\) : overview/)
assert.match(connections, /onboardingMode \? '\/onboarding\/winkels' : '\/instellingen\/winkelkoppelingen'/)
assert.match(choice, /data-testid="onboarding-stores-later"/)
assert.match(choice, /data-testid="onboarding-stores-start"/)
assert.match(choice, /onSelect\(code, event\.target\.checked\)/)
assert.match(choice, /selected\.includes\(code\)/)
for (const label of ['Albert Heijn', 'Jumbo', 'Lidl']) assert.match(choice, new RegExp(label))
assert.match(choice, /aria-live="polite"/)
assert.match(choice, /data-result=\{result \|\| 'neutral'\}/)
assert.match(style, /tr\[data-result="success"\]/)
assert.match(style, /tr\[data-result="failed"\]/)
assert.match(style, /var\(--color-ui-primary\)/)
assert.doesNotMatch(style, /#005f6a/i)
assert.match(read('../src/ui/tokens.css'), /--color-ui-primary:\s*#005F6A\s*;/i)
assert.match(style, /border-radius: 50%/)
assert.match(style, /vertical-align: middle/)
assert.match(connections, /<StoreOnboardingSelection/)
assert.doesNotMatch(connections, /<StoreConnectionWalkthrough/)
assert.match(connections, /startOnboardingStore/)
assert.match(connections, /if \(code === 'ah'\)/)
assert.match(connections, /void startAhLogin\(\)/)
assert.match(connections, /async function openLidlWithSavedPeriod/)
assert.match(connections, /stageJumboBatch\(/)
assert.match(connections, /markOnboardingStoreResult\('jumbo', run\.queued\.length \? 'success' : 'empty'/)
assert.match(connections, /markOnboardingStoreResult\('lidl', lidlCounts\.queued \? 'success' : 'empty'/)
assert.match(connections, /if \(confirmation\?\.connected === true && \(attemptId \? confirmation.attempt_status === 'connected' : ahResult === 'connected'\)\)/)
assert.match(progressClient, /credentials: 'include'/)
assert.match(progressClient, /'\/api\/onboarding\/stores\/selection'/)
assert.match(progressClient, /'\/api\/onboarding\/stores\/result'/)
assert.match(routes, /_regular_household_context\(conn, request\)/)
assert.match(routes, /_require_manage_onboarding\(conn, context\)/)
assert.match(routes, /@router\.get\("\/api\/onboarding\/stores"\)/)
assert.match(routes, /@router\.put\("\/api\/onboarding\/stores\/selection"\)/)
assert.match(routes, /@router\.post\("\/api\/onboarding\/stores\/result"\)/)
assert.match(progressBackend, /WHERE household_id = :household_id AND provider = 'ah'/)
assert.match(progressBackend, /FROM retailer_import_queue/)
assert.match(progressBackend, /AND id = :queue_id/)
assert.match(progressBackend, /FROM household_jumbo_import_runs/)
assert.match(progressBackend, /lidl_browser_import_run_v1/)
assert.match(progressBackend, /run\.get\("scan_complete"\) is not True/)
assert.match(routes, /run_id: str \| None = None/)
assert.match(connections, /lidl\/history\/complete/)
assert.match(connections, /jumbo\/history\/complete/)
assert.match(connections, /onboardingMode \|\| jumboPeriodValid/)
assert.doesNotMatch(connections, /openHref=.*JUMBO_ORDERS_URL/)
assert.match(connections, /jumboBrowserLaunchRef\.current = \{ window: tab, expectedContext, manualPeriod \}/)
assert.match(connections, /bookmarklet=\{universalBookmarklet\}/)
assert.doesNotMatch(connections, /onboardingMode=\{onboardingMode\}/)
assert.match(choice, /empty: 'Geen kassabonnen'/)
assert.match(progressBackend, /SETTING_KEY = "first_store_onboarding_v1"/)
assert.match(defaults, /seed_store_onboarding\(conn, household_id, user_id=user_id\)/)
assert.match(router, /onFinish=\{\(\) => navigate\('\/home'/)
assert.doesNotMatch(router, /wegwijs=1/)
assert.doesNotMatch(home, /FirstUseDashboardGuide|first-use-dashboard-guide|wegwijs/)
assert.doesNotMatch(compactStyle, /rz-first-use-action-hint/)
assert.match(compactStyle, /rz-onboarding-arrow-overlay/)
assert.match(mobileHelp, /Kopieer adres/)
assert.doesNotMatch(mobileHelp, /Stap [123] van 3/)
assert.match(mobileHelp, /document.title = universalBookmarklet/)
assert.doesNotMatch(connections, /copyRetailerBookmarklet\(universalBookmarklet\)/)
assert.match(connections, /jumboReturningRef\.current = true/)
assert.match(mobileHelp, /onOpenStore/)
assert.doesNotMatch(connections, /skipCurrentOnboardingStore/)
assert.match(connections, /async function finishGuidance\(\)/)
assert.match(connections, /const completed = storeOnboarding\.selected\.filter\(code =>/)
assert.match(connections, /await awaitHistoricalStockConfirmation\(\s*\(\) => saveStoreOnboardingSelection\(completed\)/)
assert.doesNotMatch(connections, /saveStoreOnboardingSelection\(skipStoreForOnboarding/)
assert.match(connections, /detectMobileRetailerEnvironment/)
assert.match(connections, /onOpenStore=\{\(\) =>/)
assert.equal(detectMobileRetailerEnvironment({ userAgent: 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0.0.0 Mobile Safari/537.36' }).browser, 'chrome')
assert.deepEqual(detectMobileRetailerEnvironment({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile/15E148 Safari/604.1' }), { device: 'iphone', browser: 'safari' })
assert.equal(detectMobileRetailerEnvironment({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 CriOS/120.0.0 Mobile Safari/604.1' }).browser, 'other')
assert.equal(detectMobileRetailerEnvironment({ userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/129.0.0.0' }).device, 'desktop')
assert.match(oauth, /parsed\.path in \{"\/instellingen\/winkelkoppelingen", "\/onboarding\/winkels"\}/)

// Android return and browser OAuth never substitute navigation for proof.
assert.match(connections, /const ahLoginNavigatingRef = useRef\(false\)/)
assert.match(connections, /ahLoginNavigatingRef\.current = true\s+if \(nativeAh\) \{\s+if \(!openNativeAhLogin\(data\.login_url\)\) \{\s+throw new Error\([^\n]+\)\s+\}\s+\} else window\.location\.assign\(data\.login_url\)/)
assert.match(connections, /nativeAh \? !validNativeAhLoginUrl\(login\.href, window\.location\.origin\)/)
assert.match(connections, /window\.addEventListener\('pageshow', resumeAhLogin\)/)
assert.match(connections, /window\.addEventListener\('focus', resumeAhLogin\)/)
assert.match(connections, /document\.addEventListener\('visibilitychange', resumeAhLogin\)/)
assert.match(connections, /ahLoginNavigatingRef\.current = false\s+setAhBusy\(false\)/)
assert.match(connections, /document\.visibilityState === 'hidden'/)
assert.match(connections, /const confirmation = await loadAhStatus\(attemptId\)/)
assert.match(connections, /ahReturnOutcomeRef\.current = fromUrl/)
assert.match(connections, /ahReturnOutcomeRef\.current = null/)
assert.match(connections, /De AH-login is niet voltooid of verlopen/)
assert.doesNotMatch(connections, /if \(ahResult === 'connected'\) \{\s*setActiveProvider\('ah'\)/)
assert.match(connections, /nextStoreForOnboarding\(confirmed\.selected, confirmed\.results, provider\)/)
assert.match(connections, /launchConfirmedOnboardingStore\(confirmed\)/)
// The retired only_household_id keyword is not the personal credential gate.
// OAuth completion binds the currently authorized member to the exact flow
// household; credential persistence also verifies an active membership.
const secureAhStore = read('../../backend/app/services/retailer_account_secure_store.py')
assert.match(oauth, /save_ah_session\(engine, flow\.household_id, session/)
assert.match(oauth, /save_ah_session\(engine, flow\.household_id, session, new_connection=True,\s*\*\*\(\{"user_id": flow\.user_id\} if flow\.user_id is not None else \{\}\)\)/)
assert.match(secureAhStore, /def _credential_scope\(conn, household_id: str, user_id: str \| None\):/)
assert.match(secureAhStore, /membership_active_condition\(conn\)/)
assert.match(secureAhStore, /WHERE u\.id = :user_id AND hm\.household_id = :household_id AND \{active\}/)
assert.match(secureAhStore, /return "personal_retailer_account_credentials", " AND user_id = :user_id", params/)
assert.match(connections, /onboarding=true/)
assert.match(router, /function SettingsStoreConnectionsRoute/)
assert.match(router, /!isFinishedStoreResult\(progress.results\?\.ah\)/)
assert.match(connections, /event\.source !== expectedLidlWindowRef\.current/)
console.log('ONBOARDING_STORE_CONNECTIONS_CONTRACT_GREEN')

import { buildUniversalRetailerBookmarklet, mobileBookmarkletSetupKeys, hasMobileBookmarkletSetup, rememberMobileBookmarkletSetup, copyRetailerBookmarklet } from '../src/features/storeConnections/universalRetailerBookmarklet.js'
import { JUMBO_BOOKMARKLET_VERSION } from '../src/features/storeConnections/jumboReceiptPocBridge.js'
import { buildLidlWebBookmarklet } from '../src/features/storeConnections/lidlWebReceiptBridge.js'
import vm from 'node:vm'

const lidl = buildLidlWebBookmarklet('https://inhuis.example')
const universal = buildUniversalRetailerBookmarklet('https://inhuis.example', lidl)
assert.doesNotThrow(() => new Function(decodeURIComponent(universal.slice(11))))
assert.ok(!/[\r\n\t]/.test(universal))
const payload = decodeURIComponent(universal.slice('javascript:'.length))
assert.match(payload, /inhuis:jumbo-handshake/)
assert.match(payload, /inhuis:jumbo-script/)
assert.match(payload, /inhuis:lidl-handshake/)
assert.doesNotMatch(payload, /2026-10-01|2026-11-25|from_date|to_date/)
assert.equal(universal, buildUniversalRetailerBookmarklet('https://inhuis.example', lidl),
  'No date, path or browser session is baked into the permanent favorite')
assert.throws(() => buildUniversalRetailerBookmarklet('javascript:alert(1)', lidl), /Ongeldige/)
assert.throws(() => buildUniversalRetailerBookmarklet('https://evil.example', 'about:blank'), /Ongeldige/)

// Exact origin dispatch; never run either importer on an unrelated website.
const routing = decodeURIComponent(buildUniversalRetailerBookmarklet(
  'https://inhuis.example', 'javascript:(()=>{globalThis.selected="lidl"})()').slice(11))
for (const origin of ['https://example.com', 'https://www.jumbo.com.example.com', 'https://inhuis.example']) {
  const ctx = { location: { origin }, selected: '', alert: () => {} }
  vm.runInNewContext(routing, ctx)
  assert.equal(ctx.selected, '', origin + ' must not execute a retailer script')
}
const lidlCtx = { location: { origin: 'https://www.lidl.nl' }, selected: '', alert: () => {} }
vm.runInNewContext(routing, lidlCtx)
assert.equal(lidlCtx.selected, 'lidl')

// Jumbo must request the current period from the exact opener. A forged
// response or a missing opener may not execute an import.
{
  const alerts = []
  const ctx = { location: { origin: 'https://www.jumbo.com' }, window: { opener: null }, alert: message => alerts.push(message) }
  vm.runInNewContext(routing, ctx)
  assert.match(alerts[0], /Open Jumbo eerst via/)
}
{
  let listener = null
  let executed = false
  let receiverRemoved = false
  const outbound = []
  const opener = { postMessage: (message, origin) => outbound.push({ message, origin }) }
  const ctx = {
    location: { origin: 'https://www.jumbo.com' },
    alert: () => { throw Error('Unexpected Jumbo error') },
    window: {
      opener,
      addEventListener: (_kind, fn) => { listener = fn },
      removeEventListener: () => { receiverRemoved = true },
      setTimeout: () => 1,
      clearTimeout: () => {},
    },
    selected: '',
  }
  ctx.window.window = ctx.window
  vm.runInNewContext(routing, ctx)
  assert.equal(outbound.length, 1)
  assert.equal(outbound[0].origin, 'https://inhuis.example')
  assert.equal(outbound[0].message.type, 'inhuis:jumbo-handshake')
  assert.equal(outbound[0].message.bookmarklet_version, JUMBO_BOOKMARKLET_VERSION)
  const response = {
    type: 'inhuis:jumbo-script',
    bookmarklet_version: JUMBO_BOOKMARKLET_VERSION,
    request_id: outbound[0].message.request_id,
    script: '(async()=>{globalThis.selected="jumbo"})()',
  }
  listener({ origin: 'https://evil.example', source: opener, data: response })
  listener({ origin: 'https://inhuis.example', source: {}, data: response })
  listener({ origin: 'https://inhuis.example', source: opener, data: { ...response, request_id: 'wrong' } })
  assert.equal(ctx.selected, '')
  listener({ origin: 'https://inhuis.example', source: opener, data: response })
  // new Function executes in the retailer's own context
  assert.equal(ctx.selected, 'jumbo')
  assert.equal(receiverRemoved, true)
  listener({ origin: 'https://inhuis.example', source: opener, data: response })
  assert.equal(ctx.selected, 'jumbo', 'Only one authorized execution per request')
}

// A single setup hint is shared, independent of dates and onboarding/settings.
const keys = mobileBookmarkletSetupKeys('/onboarding/winkels', '2026-10-01', '2026-11-25')
const changed = mobileBookmarkletSetupKeys('/instellingen/winkelkoppelingen', '2027-01-01', '2027-12-31')
assert.deepEqual(keys, changed)
assert.equal(keys.jumbo, keys.lidl)
const storage = new Map()
const mockStorage = { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value) }
assert.equal(hasMobileBookmarkletSetup(keys.jumbo, mockStorage), false)
rememberMobileBookmarkletSetup(keys, mockStorage)
assert.equal(hasMobileBookmarkletSetup(changed.jumbo, mockStorage), true)
assert.equal(hasMobileBookmarkletSetup(changed.lidl, mockStorage), true)
let copied = ''
assert.equal(await copyRetailerBookmarklet(universal, { clipboard: { writeText: value => { copied = value; return Promise.resolve() } } }, {}), true)
assert.equal(copied, universal)
assert.equal(await copyRetailerBookmarklet(universal, { clipboard: { writeText: () => Promise.reject(new Error('blocked')) } }, {}), false)
assert.equal(await copyRetailerBookmarklet(universal, {}, {}), false)
assert.equal(detectMobileRetailerEnvironment({ userAgent: 'Mozilla/5.0 (Linux; Android 14; wv) Version/4.0 Chrome/130.0.0.0 Mobile Safari/537.36' }).browser, 'other')

// Selection changes are purely local; only confirmation persists once and then
// starts an AH/Jumbo/Lidl flow. A failed PUT leaves the pending state intact.
const selectHandler = connections.slice(
  connections.indexOf('function chooseOnboardingStore('),
  connections.indexOf('function launchConfirmedOnboardingStore('))
assert.match(selectHandler, /setPendingStoreSelection/)
assert.doesNotMatch(selectHandler, /saveStoreOnboardingSelection|fetchJson|setStoreOnboardingBusy|window\.location|navigate\(|setActiveProvider/)
const startHandler = connections.slice(
  connections.indexOf('async function startOnboardingStore('),
  connections.indexOf('function openJumboFromInhuis('))
assert.match(startHandler, /await saveStoreOnboardingSelection\(selected\)/)
assert.ok(startHandler.indexOf('await saveStoreOnboardingSelection(selected)') <
  startHandler.indexOf('launchConfirmedOnboardingStore(confirmed)'))
assert.match(startHandler, /setPendingStoreSelection\(null\)/)
assert.match(connections, /currentJumboImportPeriod\(response\.dates\.jumbo\)/)
assert.match(connections, /event\.origin !== JUMBO_WEB_ORIGIN/)
assert.match(connections, /event\.source !== expectedJumboWindowRef\.current/)
assert.match(connections, /sourceWindow\.postMessage\(/)
assert.match(connections, /openJumboFromInhuis\(\)/)
assert.match(connections, /universalBookmarklet=\{universalBookmarklet\}/)
console.log('UNIVERSAL_MOBILE_BOOKMARKLET_CONTRACT_GREEN')

assert.match(compactStyle,/\.rz-retailer-help-dialog\{grid-template-columns:minmax\(0,1fr\);max-width:100%/)

assert.match(connections, /startNativeLidlTransport/)
assert.match(connections, /inhuis-lidl-native-message/)
assert.match(connections, /nativeAutomatic=\{nativeRetailer\}/)

assert.match(connections, /if \(isFinishedStoreResult\(result\) && confirmed\.results\?\.\[provider\] !== result\)/)
assert.match(connections, /if \(beforeAdvance\) beforeAdvance\(\)/)
assert.match(connections, /completedRun\.id, finishNative\)/)

// Native onboarding must actually launch each retailer after the bridge and
// persisted selection are ready, including a late bridge after AH navigation.
const nativeAuto = connections.slice(connections.indexOf('// The Android bridge is injected'), connections.indexOf('const hash = String(window.location.hash', connections.indexOf('// The Android bridge is injected')))
assert.match(nativeAuto, /!nativeRetailerShell\(\)/)
assert.match(nativeAuto, /!storeOnboarding\.selected\.includes\(activeProvider\)/)
assert.match(nativeAuto, /nativeAutoOpenedRef\.current === activeProvider/)
assert.match(nativeAuto, /nativeAutoOpenedRef\.current = activeProvider/)
assert.match(nativeAuto, /setSetupHelpStore\(''\)/)
assert.match(nativeAuto, /openJumboFromInhuis\(\)/)
assert.match(nativeAuto, /openLidlWithSavedPeriod\(\)/)
assert.match(nativeAuto, /!lidlWindow \|\| lidlWindowSaving/)
assert.match(connections, /window\.addEventListener\('inhuis-native-shell-ready', refresh\)/)

// One shared progress component per provider; native onboarding never renders
// the regular retailer controls, regardless of available transport.
assert.match(connections, /activeProvider === 'jumbo' && !onboardingMode && !personalImportWaiting/)
assert.match(connections, /activeProvider === 'lidl' && !onboardingMode && !personalImportWaiting/)
for (const provider of ['Albert Heijn', 'Jumbo', 'Lidl']) {
  assert.equal(connections.split('<ImportProgress store="' + provider + '"').length, 2)
}
const sharedProgress = read('../src/features/storeConnections/ImportProgress.jsx')
assert.match(sharedProgress, /accentColor: 'var\(--color-ui-primary\)'/)
assert.doesNotMatch(sharedProgress, /#005F6A/i)
assert.match(sharedProgress, /<progress aria-label=/)
assert.match(connections, /setAhProgress\(\{ processed: processed \+ skipped, total: found \}\)/)

// Personal imports may only complete after canonical queue processing.
const personalClient = read('../src/features/onboarding/onboardingStoreConnections.js')
assert.match(progressBackend, /read_personal_history_progress/)
assert.match(progressBackend, /progress\["queue_completed"\]/)
assert.match(read('../../backend/app/api/retailer_receipt_routes.py'), /personal-history\/progress/)
assert.match(connections, /await awaitPersonalHistoryCompletion\(provider, runId/)
assert.match(connections, /setPersonalImportWaiting\(true\)/)
assert.match(connections, /personalImportWaiting \|\| isLoading/)
assert.match(personalClient, /progress\.queue_completed === true/)

// A completed personal run resumes after reload; browser acknowledgement alone does not.
assert.match(connections, /resumedPersonalRunRef/)
assert.match(connections, /async function resumeConfirmedHistory\(\)/)
assert.match(connections, /await findResumablePersonalHistory\(storeOnboarding,/)
assert.match(connections, /const \{ provider, progress, key \} = saved/)
assert.match(connections, /await markOnboardingStoreResult\(provider, progress\.total > 0 \? 'success' : 'empty',\s*progress\.queue_id, progress\.run_id\)/)
const reportSteps = [
  { run_id: 'run-1', scan_complete: true, processed: 1, total: 2, review_required: 0, queue_completed: false },
  { run_id: 'run-1', scan_complete: true, processed: 2, total: 2, review_required: 0, queue_completed: true, queue_id: 'queue-1' },
]
const progressSeen = []
const finished = await awaitPersonalHistoryCompletion('jumbo', 'run-1', {
  attempts: 2, delay: async () => {},
  fetchProgress: async () => reportSteps.shift(),
  onProgress: item => progressSeen.push(item.processed),
})
assert.deepEqual(progressSeen, [1, 2])
assert.equal(finished.queue_id, 'queue-1')
await assert.rejects(
  () => awaitPersonalHistoryCompletion('lidl', 'run-2', {
    attempts: 1, fetchProgress: async () => ({
      run_id: 'run-2', scan_complete: true, processed: 0, total: 1,
      review_required: 1, queue_completed: false,
    }),
  }), /Controleer eerst de kassabonnen/)
await assert.rejects(
  () => awaitPersonalHistoryCompletion('lidl', 'run-2', {
    attempts: 1, fetchProgress: async () => ({
      run_id: 'another-run', scan_complete: true, processed: 1, total: 1, queue_completed: true,
    }),
  }), /niet meer actueel/)


// A later store's completed scan must not be hidden by an earlier unfinished store.
const resumeState = { personal: true, pending: true, selected: ['ah', 'jumbo', 'lidl'], results: { ah: 'success', lidl: 'failed' } }
const resumeCalls = []
const savedHistory = await findResumablePersonalHistory(resumeState, {
  fetchProgress: async provider => {
    resumeCalls.push(provider)
    return provider === 'jumbo'
      ? { scan_complete: false }
      : { scan_complete: true, run_id: 'saved-lidl', total: 3, queue_id: null }
  },
})
assert.deepEqual(resumeCalls, ['jumbo', 'lidl'])
assert.equal(savedHistory.provider, 'lidl')
assert.equal(savedHistory.progress.total, 3)
assert.equal(await findResumablePersonalHistory(resumeState, {
  skipped: new Set(['lidl:saved-lidl']),
  fetchProgress: async provider => provider === 'jumbo' ? { scan_complete: false } : { scan_complete: true, run_id: 'saved-lidl', total: 3 },
}), null)
await assert.rejects(() => findResumablePersonalHistory(resumeState, {
  fetchProgress: async () => { throw new Error('status niet beschikbaar') },
}), /status niet beschikbaar/)
assert.match(connections, /await findResumablePersonalHistory\(confirmed\)/)


// A native completion and the resume effect may observe the same durable run.
// They must share one completion, not POST competing results or navigate twice.
{
  const inFlight = new Map()
  let release
  let confirmations = 0
  const first = confirmStoreOnboardingOnce(inFlight, 'lidl', 'same-run', () => {
    confirmations++
    return new Promise(resolve => { release = resolve })
  })
  const resumed = confirmStoreOnboardingOnce(inFlight, 'lidl', 'same-run', () => {
    confirmations++
    throw Error('duplicate confirmation')
  })
  assert.equal(first, resumed)
  await Promise.resolve()
  assert.equal(confirmations, 1)
  release(true)
  assert.equal(await resumed, true)
  assert.equal(inFlight.size, 0)
  await assert.rejects(confirmStoreOnboardingOnce(inFlight, 'lidl', 'retry-run',
    () => { throw Error('real failure') }), /real failure/)
  assert.equal(inFlight.size, 0)
  assert.equal(await confirmStoreOnboardingOnce(inFlight, 'lidl', 'retry-run', () => true), true)
}
assert.match(connections, /storeOnboardingRef\.current = value/)
assert.match(connections, /const current = await currentStoreOnboarding\(\)/)
assert.match(connections, /confirmStoreOnboardingOnce\(onboardingConfirmationsRef\.current, provider, runId, confirm\)/)
assert.match(connections, /completedRun\.completing = true/)
assert.match(connections, /confirmed\.personal !== true \|\| confirmed\.pending === false/)
assert.doesNotMatch(connections, /Lidl-onboarding is niet bevestigd\./)
assert.match(choice, /\{!busy && <div className="rz-store-onboarding-actions">/)
console.log('PERSONAL_ONBOARDING_SINGLE_CONFIRMATION_GREEN')

assert.match(nativeAuto, /isLoading \|\| personalImportWaiting \|\|/)
assert.match(connections, /if \(lidlOnboardingRun\?\.completing\) return/)
assert.match(connections, /counterLabel=\{jumboProgress\?\.label \|\| \(personalImportWaiting \? 'verwerkt' : 'ontvangen'\)\}/)
assert.match(connections, /counterLabel=\{lidlTransferProgress\?\.label \|\| \(personalImportWaiting \? 'verwerkt' : 'ontvangen'\)\}/)


// A paused worker must not spend the full polling timeout, mark the store
// failed, or discard an already scanned history.
for (const provider of ['jumbo', 'lidl']) {
  let reads = 0
  let delays = 0
  const paused = { run_id: 'paused-run', scan_complete: true, total: 32, processed: 31,
    review_required: 0, queue_completed: false, auto_import_enabled: false }
  await assert.rejects(awaitPersonalHistoryCompletion(provider, 'paused-run', {
    fetchProgress: async () => { reads++; return paused },
    delay: async () => { delays++ },
  }), AutoImportPausedError)
  assert.equal(reads, 1)
  assert.equal(delays, 0)
  const finished = await awaitPersonalHistoryCompletion(provider, 'paused-run', {
    fetchProgress: async () => ({ ...paused, processed: 32, queue_completed: true, queue_id: 'q' }),
  })
  assert.equal(finished.queue_completed, true, 'Already completed work remains confirmable while paused')
  const resumed = await awaitPersonalHistoryCompletion(provider, 'paused-run', {
    attempts: 2, delay: async () => {},
    fetchProgress: async () => ({ ...paused, auto_import_enabled: true,
      processed: ++reads === 2 ? 31 : 32, queue_completed: reads === 3, queue_id: 'q' }),
  })
  assert.equal(resumed.queue_completed, true)
}
assert.match(routes, /"auto_import_enabled": is_platform_feature_enabled\(conn, FEATURE_FLAG_RETAILER_AUTO_IMPORT\)/)
assert.match(connections, /confirmed\.auto_import_enabled === false/)
assert.match(connections, /err instanceof AutoImportPausedError/)
assert.match(choice, /store-onboarding-import-paused/)
console.log('PERSONAL_ONBOARDING_PAUSED_IMPORT_GREEN')

// Only re-confirm the final persisted result, never the retailer or receipt write.
{
  let calls = 0, waits = 0
  const complete = await awaitHistoricalStockConfirmation(async () => {
    calls++
    if (calls <= 18) throw Object.assign(new Error('Voorraad wordt verwerkt'), {
      stockProcessing: calls === 1 ? 'maintenance_paused' : 'processing',
    })
    return {pending: false}
  }, {canContinue: () => true, delay: async () => { waits++ }})
  assert.deepEqual(complete, {pending: false})
  assert.equal(calls, 19, 'Normal processing must outlive the former 15 retries')
  assert.equal(waits, 18)
  let active = true
  calls = 0
  await assert.rejects(awaitHistoricalStockConfirmation(async () => {
    calls++
    throw Object.assign(new Error('Voorraad wordt verwerkt'), {stockProcessing: 'processing'})
  }, {canContinue: () => active, delay: async () => { active = false }}), /sessie is gewijzigd/)
  assert.equal(calls, 1)
  await assert.rejects(awaitHistoricalStockConfirmation(async () => {
    throw new Error('Importregistratie ongeldig')
  }, {canContinue: () => true, delay: async () => { throw new Error('No retry') }}), /Importregistratie ongeldig/)
  calls = 0
  await assert.rejects(awaitHistoricalStockConfirmation(async () => {
    calls++
    throw new Error('Historische voorraad nog niet volledig verwerkt: conflict')
  }, {canContinue: () => true, delay: async () => { throw Error('Must not retry a committed review') }}), /conflict/)
  assert.equal(calls, 1)
}
console.log('HISTORICAL_STOCK_COMPLETION_CONFIRMATION_GREEN')

// Regular imports share the exact run status and automatically resume after maintenance.
{
  let reads = 0
  const complete = await awaitPersonalHistoryCompletion('lidl', 'regular-run', {
    waitWhilePaused: true, delay: async () => {},
    fetchProgress: async () => {
      reads++
      return {run_id: 'regular-run', scan_complete: true, total: 32,
        processed: reads > 91 ? 32 : 31, queue_completed: reads > 91,
        review_required: 0, maintenance_paused: reads <= 90, auto_import_enabled: reads > 90}
    },
  })
  assert.equal(complete.queue_completed, true)
  assert.equal(reads, 92)
  assert.match(connections, /await confirmRegularHistory\('lidl', completedRun.id, completedRun.expectedContext\)/)
  assert.match(connections, /await confirmRegularHistory\('jumbo', reserved.run_id, run.expectedContext\)/)
  assert.doesNotMatch(connections, /automatisch zodra onderhoud (dit|dat) toestaat/)
}

assert.equal(isFinishedStoreResult('partial'), true)
assert.equal(isFinishedStoreResult('failed'), false)
assert.equal(hasStoreOnboardingToResume({available: true, selected: ['ah'], results: {ah: 'partial'}}), false)
assert.equal(nextStoreForOnboarding(['ah', 'jumbo'], {ah: 'partial'}, 'ah', true), 'jumbo')
assert.equal(nextStoreForOnboarding(['ah'], {ah: 'partial'}, 'ah', true), '')
assert.equal(describeAhPartial({status: 'partial', found: 431, failed: 8}), '423 kassabonnen ontvangen · 8 nog niet verwerkt.')
assert.equal(describeAhPartial({status: 'partial', found: 1, failed: 2}), 'Niet alle AH-kassabonnen konden worden verwerkt.')
assert.match(choice, /partial: 'Deels geslaagd'/)
assert.match(choice, /processing: 'Bezig met verwerken'/)
assert.match(style, /tr\[data-result="partial"\]/)
assert.match(connections, /if \(synced === 'partial'\) result = 'partial'/)
assert.match(connections, /if \(partialConfirmed\) return 'partial'/)
assert.match(connections, /if \(failed && \(!onboardingMode \|\| !partialConfirmed\)\) showFeedback/)
assert.match(connections, /title: 'Bonnen inlezen afgerond'/)
assert.match(connections, /finishConfirmedOnboarding\(confirmed\)/)
assert.match(connections, /key: 'ah-onboarding-partial', variant: 'warning'/)
assert.match(progressClient, /stockProgress\?\.physical_lines/)
assert.match(progressClient, /unit: 'artikelregels', label: 'gekoppeld'/)
{
  let attempts = 0, observed = null
  const proof = {physical_lines: 4093, linked_lines: 974, incomplete_baselines: 1}
  await awaitHistoricalStockConfirmation(async () => {
    if (++attempts === 1) throw Object.assign(new Error('Verwerken'), {stockProcessing: 'processing', stockProgress: proof})
    return {results: {ah: 'partial'}, pending: false}
  }, {canContinue: () => true, delay: async () => {}, onWaiting: (status, counts) => { observed = {status, counts} }})
  assert.deepEqual(observed, {status: 'processing', counts: proof})
  assert.equal(attempts, 2)
}
console.log('PERSONAL_AH_PARTIAL_AND_STOCK_PROGRESS_GREEN')

assert.deepEqual(describeMeasuredImportActivity({phase: 'listing', checked: 400, total: null, age_seconds: 1}, 'ah').progress,
  {processed: 400, unit: 'bonnen', label: 'gevonden'})
assert.deepEqual(describeMeasuredImportActivity({phase: 'receipts', checked: 423, total: 431, age_seconds: 1}, 'ah').progress,
  {processed: 423, total: 431, unit: 'bonnen', label: 'behandeld'})
const liveStock = describeMeasuredImportActivity({phase: 'receipt_lines', checked: 210, total: 4103, age_seconds: 2}, 'stock')
assert.deepEqual(liveStock.progress, {processed: 210, total: 4103, unit: 'bonregels', label: 'gecontroleerd'})
assert.match(liveStock.message, /pas definitief na de eindcontrole/)
assert.equal(describeMeasuredImportActivity({phase: 'receipt_lines', checked: 4, total: 3, age_seconds: 1}, 'stock').progress, null)
assert.match(describeMeasuredImportActivity({phase: 'replay', age_seconds: 80}, 'stock').message, /geen nieuwe voortgang gemeld/)
assert.equal(describeMeasuredImportActivity({phase: 'receipts', age_seconds: 1}, 'stock'), null)
assert.match(connections, /describeMeasuredImportActivity\(status\?\.sync_activity, 'ah'\)/)
assert.match(connections, /pollTimer = window.setTimeout\(pollAhActivity, 2000\)/)
assert.match(connections, /stopPolling\(\)\n      setAhBusy\(false\)/)
assert.match(connections, /showPercent testId="ah-sync-progress"/)
console.log('MEASURED_AH_ACTIVITY_GREEN')


// A lost transport response may follow a committed result. Repeat only the
// existing confirmation; no second scan, no new run and no invented success.
{
  const originalFetch = globalThis.fetch
  const requests = []
  const states = []
  try {
    globalThis.fetch = async (path, options) => {
      requests.push({path, method: options.method, body: options.body})
      if (requests.length === 1) throw new TypeError('network')
      if (requests.length === 2) return new Response('unavailable', {status: 503})
      if (requests.length === 3) return new Response('truncated', {status: 200})
      return Response.json({pending: false, results: {ah: 'partial'}})
    }
    const {saveStoreOnboardingResult} = await import('../src/features/onboarding/onboardingStoreConnections.js')
    const result = await awaitHistoricalStockConfirmation(
      () => saveStoreOnboardingResult('ah', 'partial'),
      {canContinue: () => true, delay: async () => {}, onWaiting: status => states.push(status)},
    )
    assert.equal(result.pending, false)
    assert.equal(requests.length, 4)
    assert.ok(requests.every(request => JSON.stringify(request) === JSON.stringify(requests[0])))
    assert.deepEqual(states, Array(3).fill('connection_interrupted'))
    globalThis.fetch = async () => new Response('denied', {status: 403})
    await assert.rejects(awaitHistoricalStockConfirmation(
      () => saveStoreOnboardingResult('ah', 'partial'),
      {canContinue: () => true, delay: async () => assert.fail('Authorization must not retry')},
    ))
  } finally { globalThis.fetch = originalFetch }
}
{
  let reads = 0
  let waits = 0
  const result = await awaitPersonalHistoryCompletion('lidl', 'existing-run', {
    fetchProgress: async () => {
      if (++reads === 1) throw Object.assign(new Error('offline'), {confirmationUnavailable: true})
      return {run_id: 'existing-run', scan_complete: true, queue_completed: true, review_required: 0}
    },
    delay: async ms => { assert.equal(ms, 5000); waits++ },
  })
  assert.equal(result.run_id, 'existing-run')
  assert.equal(waits, 1)
  assert.equal(reads, 2)
  await assert.rejects(awaitPersonalHistoryCompletion('lidl', 'existing-run', {
    fetchProgress: async () => ({run_id: 'different-run', scan_complete: true}),
    delay: async () => assert.fail('Changed run must not retry'),
  }), /niet meer actueel/)
}
assert.match(connections, /recoverAhOnboardingProof\(expectedContext\)/)
assert.match(connections, /idleChecks = 0/)
assert.match(connections, /processingProvider=\{personalImportWaiting \? activeProvider : ''\}/)
console.log('PERSONAL_ONBOARDING_DURABLE_CONFIRMATION_TRANSPORT_GREEN')


// Same real stock phases and units on AH, Jumbo and Lidl, including waiting
// and uncertain proof. A 100% measured step is not a completion decision.
{
  const fallback = describeStockConfirmation('processing', {
    physical_lines: 4103, linked_lines: 934, incomplete_baselines: 12,
  })
  assert.deepEqual(fallback.progress, {processed: 934, total: 4103, unit: 'artikelregels', label: 'gekoppeld'})
  assert.match(fallback.message, /12 beginvoorraadposities nog niet bevestigd/)
  const active = describeStockConfirmation('processing', {
    activity: {phase: 'stock_positions', checked: 20, total: 100, age_seconds: 2},
  })
  assert.deepEqual(active.progress, {processed: 20, total: 100, unit: 'artikelgroepen voor voorraad', label: 'behandeld'})
  assert.equal(describeStockConfirmation('processing', {physical_lines: 3, linked_lines: 4}).progress, null)
  assert.equal(describeStockConfirmation('maintenance_paused', {physical_lines: 4, linked_lines: 4}).progress, null)
  assert.equal(describeStockConfirmation('connection_interrupted').progress, null)
  assert.match(describeStockConfirmation('processing', {physical_lines: 4, linked_lines: 4}).message, /wacht op bevestiging/)
  for (const setter of ['setAhProgress', 'setJumboProgress', 'setLidlTransferProgress']) {
    assert.ok(connections.includes(setter + '(progress)'), setter)
  }
  assert.match(connections, /showPercent=\{onboardingMode\} testId="jumbo-poc-progress"/)
  assert.match(connections, /showPercent=\{onboardingMode\} testId=\{onboardingMode \? 'lidl-onboarding-progress'/)
}
console.log('PERSONAL_ONBOARDING_UNIFORM_STOCK_PROGRESS_GREEN')

// The same persisted decision is authoritative on every client. Native
// capabilities affect only the adapter, never whether a retailer may run.
{
  const state = {available: true, personal: true, pending: true,
    selected: ['ah', 'jumbo', 'lidl'], results: {ah: 'partial'}}
  for (const client of ['android-native', 'android-web', 'ios', 'desktop']) {
    for (const role of ['administrator', 'member']) {
      const current = {...state, client, role}
      assert.equal(nextStoreForAutomaticResume(current), 'jumbo')
      assert.equal(nextStoreForAutomaticResume({...current, results: {ah: 'partial', jumbo: 'success'}}), 'lidl')
      assert.equal(nextStoreForAutomaticResume({...current, results: {ah: 'partial', jumbo: 'failed', lidl: 'success'}}), '')
    }
  }
  assert.equal(nextStoreForAutomaticResume({...state, selected: ['lidl'], results: {}}), 'lidl')
  assert.equal(nextStoreForAutomaticResume({...state, selected: [], results: {}}), '')
  assert.equal(nextStoreForAutomaticResume({...state, results: {}}), '')
  assert.equal(nextStoreForAutomaticResume({...state, auto_import_enabled: false}), '')
  assert.equal(nextStoreForAutomaticResume({...state, pending: false}), '')
  assert.equal(nextStoreForAutomaticResume({...state, available: false}), '')
}
assert.doesNotMatch(connections, /needsNativeChoice|needsAndroidNativeOnboardingChoice|browserOnboardingChosen|onboarding-native-android-required|onboarding-explicit-browser-choice|inhuis_setup/)
const resumeDecision = connections.slice(connections.indexOf('const saved = await findResumablePersonalHistory(storeOnboarding,'), connections.indexOf('const { provider, progress, key } = saved', connections.indexOf('const saved = await findResumablePersonalHistory(storeOnboarding,')))
assert.match(resumeDecision, /nextStoreForAutomaticResume\(storeOnboarding\)/)
assert.match(resumeDecision, /launchConfirmedOnboardingStore\(storeOnboarding, next\)/)
assert.doesNotMatch(resumeDecision, /nativeJumbo|nativeRetailer|mobileRetailer|retailerEnvironment/)
assert.doesNotMatch(read('../src/features/storeConnections/retailerMobileEnvironment.js'), /needsAndroidNativeOnboardingChoice/)

// Practice state: AH partially received, no Jumbo or Lidl run. Do not start
// AH again or let a transient progress-read failure strand the next store.
{
  const state = {available: true, personal: true, pending: true,
    selected: ['ah', 'jumbo', 'lidl'], results: {ah: 'partial'}}
  const requests = [], delays = []
  let transient = true
  const noRun = {available: false, run_id: null, scan_complete: false,
    total: 0, processed: 0, review_required: 0, queue_completed: false}
  assert.equal(await findResumablePersonalHistory(state, {
    fetchProgress: async provider => {
      requests.push(provider)
      if (transient) {
        transient = false
        throw Object.assign(new Error('temporary'), {confirmationUnavailable: true})
      }
      return noRun
    },
    delay: async ms => delays.push(ms),
  }), null)
  assert.deepEqual(requests, ['jumbo', 'jumbo', 'lidl'])
  assert.deepEqual(delays, [1000])
  assert.equal(nextStoreForOnboarding(state.selected, state.results), 'jumbo')
  let reads = 0
  await assert.rejects(() => findResumablePersonalHistory(state, {
    fetchProgress: async () => { reads++; throw new Error('forbidden') },
    delay: async () => assert.fail('Authorization must not retry'),
  }), /forbidden/)
  assert.equal(reads, 1)
  let current = true
  await assert.rejects(() => findResumablePersonalHistory(state, {
    canContinue: () => current,
    fetchProgress: async () => { current = false; return noRun },
  }), /veilig gestopt/)
  reads = 0
  await assert.rejects(() => findResumablePersonalHistory(state, {
    fetchProgress: async () => { reads++; throw Object.assign(new Error('temporary'), {confirmationUnavailable: true}) },
    delay: async () => {},
  }), /temporary/)
  assert.equal(reads, 3)
}
assert.match(connections, /skipped: resumedPersonalRunRef\.current, canContinue/)
assert.match(connections, /automaticResumeFailedRef\.current = true/)
assert.match(connections, /Inhuis kon de opgeslagen winkelvoortgang niet controleren/)

// Automatic onboarding has no manual or browser-switch alternative.
assert.deepEqual(missingAutomaticStoreTransport(['ah','jumbo','lidl'], {ah:'partial'}, false), ['jumbo','lidl'])
assert.deepEqual(missingAutomaticStoreTransport(['ah','jumbo','lidl'], {ah:'success',jumbo:'success'}, false), ['lidl'])
assert.deepEqual(missingAutomaticStoreTransport(['ah'], {}, false), [])
assert.deepEqual(missingAutomaticStoreTransport(['ah','jumbo','lidl'], {}, true), [])
assert.deepEqual(missingAutomaticStoreTransport(['jumbo','lidl'], {jumbo:'success',lidl:'empty'}, false), [])
assert.match(connections, /missingAutomaticStoreTransport\(confirmed\.selected, confirmed\.results, Boolean\(nativeRetailerShell\(\)\)\)\.length/)
assert.match(choice, /onboarding-transport-unavailable/)
assert.doesNotMatch(mobileHelp, /Ga verder in|Open in Chrome|Kopieer Inhuis-adres|onboardingMode|retailerBrowserHandoff/)
assert.doesNotMatch(read('../src/features/storeConnections/retailerMobileEnvironment.js'), /retailerBrowserHandoff/)
