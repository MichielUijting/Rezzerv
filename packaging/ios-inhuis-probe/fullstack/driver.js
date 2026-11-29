// CI-only DOM driver for the actual native WKWebView, not an auth mock.
// The temporary HTTPS server adds this module; production assets are unchanged.
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const id = name => document.querySelector('[data-testid="' + name + '"]')
const visible = element => Boolean(element?.getClientRects().length && !element.hidden)
let checkpointName = '01-login'

async function waitFor(predicate, label) {
  const deadline = Date.now() + 60000
  while (Date.now() < deadline) {
    const value = predicate()
    if (value) return value
    await sleep(150)
  }
  throw Error('Timed out at ' + label)
}
async function element(name) {
  return waitFor(() => visible(id(name)) && id(name), name)
}
async function click(name) {
  const node = await waitFor(() => visible(id(name)) && !id(name).disabled && id(name), name)
  node.click()
}
async function fill(name, value) {
  const node = await element(name)
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(node, value)
  node.dispatchEvent(new Event('input', { bubbles: true }))
  node.dispatchEvent(new Event('change', { bubbles: true }))
}
async function trace(stage) {
  await fetch('/__ios_probe/trace', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({stage}), signal:AbortSignal.timeout(15000),
  })
}
function assertSafeArea(name) {
  if (document.documentElement.dataset.nativeIos !== 'true') throw Error('Native safe-area mode missing')
  const probe = document.createElement('div')
  probe.style.cssText = 'position:fixed;visibility:hidden;padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom)'
  document.body.appendChild(probe)
  const top = parseFloat(getComputedStyle(probe).paddingTop)
  const bottom = parseFloat(getComputedStyle(probe).paddingBottom)
  probe.remove()
  if (!(top > 0 && bottom > 0)) throw Error('Expected nonzero iPhone safe area')
  const header = document.querySelector('.rz-mobile-app-header')
  if (header && visible(header)) {
    for (const node of header.querySelectorAll('.rz-mobile-module-header-leading, .rz-mobile-module-header-brand')) {
      if (node.getBoundingClientRect().top < top - 1) throw Error('Header overlaps native status area')
    }
    const nav = id('mobile-global-bottom-nav')
    if (!visible(nav)) throw Error('Global bottom navigation missing')
    for (const node of nav.querySelectorAll('.rz-mobile-action-bar-item')) {
      if (node.getBoundingClientRect().bottom > window.innerHeight - bottom + 1) throw Error('Action overlaps native home indicator')
    }
  }
  if (name === '02-registration') {
    const header = document.querySelector('[data-testid="register-page"] .rz-header')
    if (header && visible(header) && parseFloat(getComputedStyle(header).paddingTop) < top) throw Error('Registration header overlaps status area')
  }
  return {top,bottom}
}
async function checkpoint(name) {
  checkpointName = name
  if (window.Capacitor?.getPlatform?.() !== 'ios' || !window.Capacitor?.isNativePlatform?.()) {
    throw Error('Native iOS context missing')
  }
  if (window.innerWidth > 720 || window.innerWidth < 200) throw Error('Not mobile')
  await sleep(750)
  const safeArea = assertSafeArea(name)
  const response = await fetch('/__ios_probe/checkpoint', {
    method: 'POST', headers: {'Content-Type':'application/json'},
    body: JSON.stringify({step:name, native:'ios', width:window.innerWidth,safeArea}),
  })
  if (!response.ok) throw Error('Checkpoint refused')
}
async function json(path) {
  const response = await fetch(path, {credentials:'same-origin',cache:'no-store'})
  if (!response.ok) throw Error('Unexpected read status ' + response.status)
  return response.json()
}
async function authenticated(email) {
  const session = await json('/api/session')
  if (session.email !== email || session.context_type !== 'regular' ||
      session.role !== 'admin' || !session.active_household_id || session.active_household_id === '0') {
    throw Error('Actual server session not verified')
  }
}
function move(stage, path) {
  sessionStorage.setItem('ios-ci-stage',stage)
  location.assign(path)
}

async function afterOnboarding() {
  checkpointName = '03-onboarding'
  await waitFor(() => location.pathname === '/home','skip stores redirect')
  await element('mobile-home-page')
  move('logout','/instellingen/mijn-account')
}

async function run() {
  if (location.origin !== 'https://127.0.0.1:18443') throw Error('Wrong origin')
  const stage = sessionStorage.getItem('ios-ci-stage') || 'initial'
  await trace(stage)
  const fixture = await json('/__ios_probe/fixture')
  if (stage === 'initial') {
    await element('login-page')
    const unauthenticated = await fetch('/api/session',{cache:'no-store'})
    if (unauthenticated.status !== 401) throw Error('Initial session is not anonymous')
    await checkpoint('01-login')
    move('register','/registreren')
  } else if (stage === 'register') {
    checkpointName = '02-registration'
    await element('register-page')
    await checkpoint('02-registration')
    await fill('register-email',fixture.email)
    await fill('register-password',fixture.password)
    await fill('register-household-name',fixture.household)
    await click('register-submit')
    await waitFor(() => location.pathname === '/onboarding/winkels','registration redirect')
    await element('store-onboarding-selection')
    await authenticated(fixture.email)
    const stores = await json('/api/onboarding/stores')
    if (stores.selected?.length !== 0 || Object.keys(stores.results || {}).length !== 0) {
      throw Error('Store selection is not empty')
    }
    await checkpoint('03-onboarding')
    // Persist the next stage BEFORE a real application navigation. A full
    // document replacement must not restart registration or repeat checkpoints.
    sessionStorage.setItem('ios-ci-stage','after-onboarding')
    await trace('after-onboarding')
    await click('onboarding-stores-later')
    await afterOnboarding()
  } else if (stage === 'after-onboarding') {
    await afterOnboarding()
  } else if (stage === 'logout') {
    checkpointName = '04-login-after-logout'
    await element('settings-my-account-page')
    // SettingsMyAccountPage deliberately calls window.location.replace('/login').
    // The old JS context is destroyed, so resume on the new document.
    sessionStorage.setItem('ios-ci-stage','login-after-logout')
    await trace('login-after-logout')
    await click('my-account-logout')
    await waitFor(() => location.pathname === '/login','logout redirect')
  } else if (stage === 'login-after-logout') {
    checkpointName = '04-login-after-logout'
    await element('login-page')
    if ((await fetch('/api/session',{cache:'no-store'})).status !== 401) {
      throw Error('Server session remained active after logout')
    }
    await checkpoint('04-login-after-logout')
    await fill('login-email',fixture.email)
    await fill('login-password',fixture.password)
    await click('login-submit')
    await waitFor(() => location.pathname === '/home','existing-user login redirect')
    await authenticated(fixture.email)
    sessionStorage.setItem('ios-ci-stage','dashboard')
    location.assign('/home')
  } else if (stage === 'dashboard') {
    checkpointName = '05-dashboard'
    await authenticated(fixture.email)
    await element('mobile-home-page')
    await waitFor(() => visible(document.querySelector('.rz-dashboard-shared-legend')),'loaded dashboard')
    await checkpoint('05-dashboard')
    move('inventory','/voorraad')
  } else if (stage === 'inventory') {
    checkpointName = '06-voorraad'
    await authenticated(fixture.email)
    await element('mobile-inventory-page')
    await waitFor(() => document.body.innerText.includes('Nog geen voorraad beschikbaar.'),'loaded empty inventory')
    await checkpoint('06-voorraad')
    move('almost-out','/bijna-op')
  } else if (stage === 'almost-out') {
    checkpointName = '07-bijna-op'
    await authenticated(fixture.email)
    await element('mobile-almost-out-page')
    await waitFor(() => document.body.innerText.includes('Er zijn op dit moment geen artikelen die aangevuld moeten worden.'),'loaded empty almost-out')
    await checkpoint('07-bijna-op')
    move('settings','/instellingen')
  } else if (stage === 'settings') {
    checkpointName = '08-instellingen'
    await authenticated(fixture.email)
    await element('settings-page')
    await element('settings-active-profile')
    await element('settings-tile-account')
    const stores = await json('/api/onboarding/stores')
    if (stores.selected?.length !== 0 || Object.keys(stores.results || {}).length !== 0) {
      throw Error('A real store connection was selected')
    }
    await checkpoint('08-instellingen')
    sessionStorage.setItem('ios-ci-stage','complete')
  } else if (stage !== 'complete') {
    throw Error('Unknown CI stage')
  }
}
run().catch(async error => {
  // No API payloads, credentials, cookies, or DOM contents in diagnostic output.
  console.error('iOS CI driver failed at ' + checkpointName + ': ' + error.name)
  try {
    await fetch('/__ios_probe/error',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({step:checkpointName}),signal:AbortSignal.timeout(15000)})
  } catch { /* host timeout still fails closed */ }
})
