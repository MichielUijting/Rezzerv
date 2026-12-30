// CI-only DOM driver for the actual native WKWebView, not an auth mock.
// The temporary HTTPS server adds this module; production assets are unchanged.
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const id = name => document.querySelector('[data-testid="' + name + '"]')
const visible = element => Boolean(element?.getClientRects().length && !element.hidden)
let checkpointName = '01-login'
let operation = 'initialization'
let geometry = null
let lastApi = {scope:'none',status:0}
let stockProbe = null
const apiScope = path => path.startsWith('/api/dev/inventory-preview') ? 'inventory' :
  path.startsWith('/api/receipts/') ? 'kassa' :
  path.startsWith('/api/session') ? 'session' : 'other'
function mark(label) { operation = label }

async function waitFor(predicate, label) {
  mark(label)
  const deadline = Date.now() + 60000
  while (Date.now() < deadline) {
    const value = await predicate()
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
  return fillNode(await element(name), value)
}
async function fillNode(node, value) {
  sessionStorage.setItem('ios-ci-keyboard-interaction','1')
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(node, value)
  node.dispatchEvent(new Event('input', { bubbles: true }))
  node.dispatchEvent(new Event('change', { bubbles: true }))
}
async function trace(stage) {
  const response = await fetch('/__ios_probe/trace', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({stage}), signal:AbortSignal.timeout(15000),
  })
  if (!response.ok) throw Error('Stage trace rejected')
}
// Measure both coordinate spaces. On WKWebView the visible viewport can
// remain reduced or displaced after an input has lost DOM focus.
function viewportGeometry() {
  const v = window.visualViewport
  if (!v) throw Error('Visual viewport unavailable')
  return {innerHeight:window.innerHeight, innerWidth:window.innerWidth,
    visualHeight:v.height, visualWidth:v.width, offsetTop:v.offsetTop,
    offsetLeft:v.offsetLeft, scale:v.scale}
}
function viewportRestored(current, baseline) {
  return ['innerHeight','innerWidth','visualHeight','visualWidth','offsetTop','offsetLeft']
    .every(key => Number.isFinite(current[key]) && Math.abs(current[key]-baseline[key])<=1)
    && Number.isFinite(current.scale) && Math.abs(current.scale-baseline.scale)<=0.01
}
function navigationBottomLimit(current, bottom) {
  return Math.min(current.innerHeight, current.offsetTop+current.visualHeight)-bottom+1
}
async function awaitRestoredViewport(name) {
  mark('viewport restoration')
  // The first checkpoint has no keyboard interaction. Subsequent pages use
  // that same simulator's baseline, not a guessed iPhone screen size.
  const baselineKey = 'ios-ci-viewport-baseline'
  let baseline = JSON.parse(sessionStorage.getItem(baselineKey) || 'null')
  const focused = document.activeElement
  if (focused?.matches('input, textarea, select, [contenteditable="true"]')) focused.blur()
  if (name === '01-login' && !baseline) {
    baseline = viewportGeometry()
    if (!viewportRestored(baseline, baseline) || Math.abs(baseline.scale-1)>0.01 ||
        Math.abs(baseline.visualHeight-baseline.innerHeight)>1 ||
        Math.abs(baseline.offsetTop)>1) throw Error('Initial full viewport not established')
    sessionStorage.setItem(baselineKey, JSON.stringify(baseline))
  }
  if (!baseline) throw Error('Initial viewport baseline missing')
  // Require a continuous stable interval, not a longer unconditional sleep.
  // Do not permit an undersized viewport or weaken the safe-area assertion.
  let stableSince = null
  const deadline = Date.now()+10000
  while (Date.now()<deadline) {
    const current = viewportGeometry()
    geometry = {...current, baselineHeight:baseline.visualHeight}
    if (viewportRestored(current, baseline)) {
      if (stableSince === null) stableSince = Date.now()
      if (Date.now()-stableSince >= 500) return current
    } else stableSince = null
    await sleep(100)
  }
  throw Error('Full viewport did not recover after input')
}
function assertSafeArea(name, current) {
  if (document.documentElement.dataset.nativeIos !== 'true') throw Error('Native safe-area mode missing')
  const probe = document.createElement('div')
  probe.style.cssText = 'position:fixed;visibility:hidden;padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom)'
  document.body.appendChild(probe)
  const top = parseFloat(getComputedStyle(probe).paddingTop)
  const bottom = parseFloat(getComputedStyle(probe).paddingBottom)
  probe.remove()
  if (!(top > 0 && bottom > 0)) throw Error('Expected nonzero iPhone safe area')
  mark('safe area header')
  geometry = {...current, topInset:top, bottomInset:bottom}
  const header = document.querySelector('.rz-mobile-app-header')
  if (header && visible(header)) {
    for (const node of header.querySelectorAll('.rz-mobile-module-header-leading, .rz-mobile-module-header-brand')) {
      if (node.getBoundingClientRect().top < top - 1) throw Error('Header overlaps native status area')
    }
    const nav = id('mobile-global-bottom-nav')
    if (!visible(nav)) throw Error('Global bottom navigation missing')
    mark('safe area bottom navigation')
    const items = Array.from(nav.querySelectorAll('.rz-mobile-action-bar-item'))
    if (!items.length || items.some(node => !visible(node))) throw Error('Navigation items missing')
    const actionBottom = Math.max(...items.map(node => node.getBoundingClientRect().bottom))
    const allowedBottom = navigationBottomLimit(current, bottom)
    geometry = {...geometry, actionBottom, allowedBottom, navBottom:nav.getBoundingClientRect().bottom}
    if (actionBottom > allowedBottom) throw Error('Action overlaps native home indicator')
  }
  if (name === '02-registration') {
    const header = document.querySelector('[data-testid="register-page"] .rz-header')
    if (header && visible(header) && parseFloat(getComputedStyle(header).paddingTop) < top) throw Error('Registration header overlaps status area')
  }
  return {top,bottom}
}
async function checkpoint(name) {
  checkpointName = name
  mark('checkpoint validation')
  if (window.Capacitor?.getPlatform?.() !== 'ios' || !window.Capacitor?.isNativePlatform?.()) {
    throw Error('Native iOS context missing')
  }
  if (window.innerWidth > 720 || window.innerWidth < 200) throw Error('Not mobile')
  const keyboardChangedViewport = sessionStorage.getItem('ios-ci-keyboard-interaction') === '1'
  const current = keyboardChangedViewport ? await awaitRestoredViewport(name) : viewportGeometry()
  const safeArea = assertSafeArea(name, current)
  if (keyboardChangedViewport) sessionStorage.removeItem('ios-ci-keyboard-interaction')
  mark('checkpoint submission')
  // Only retry a lost acknowledgement with identical native evidence.
  const body = JSON.stringify({step:name, native:'ios', width:window.innerWidth,safeArea})
  let checkpointStatus = 0
  lastApi = {scope:'other',status:0}
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      lastApi = {scope:'other',status:0}
      const response = await fetch('/__ios_probe/checkpoint', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body, signal:AbortSignal.timeout(20000),
      })
      checkpointStatus = response.status
      lastApi = {scope:'other',status:checkpointStatus}
      if (response.status === 503 && attempt < 3) {
        await sleep(400 * attempt)
        continue
      }
      if (!response.ok) throw Error('Checkpoint rejected with HTTP ' + checkpointStatus)
      return
    } catch (error) {
      if (attempt === 3 || !(error instanceof TypeError || ['AbortError','NetworkError','TimeoutError'].includes(error?.name))) throw error
      await sleep(400 * attempt)
    }
  }
}
async function json(path) {
  const response = await fetch(path, {credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)})
  lastApi = {scope:apiScope(path),status:response.status}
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

async function articleDetail(fixture) {
  checkpointName = '13-artikeldetail'
  await authenticated(fixture.unpack.email)
  await element('mobile-article-detail-page')
  await waitFor(()=>document.querySelector('.rz-mobile-article-name')?.textContent.includes(fixture.unpack.article_name),'article detail name')
  await checkpoint('13-artikeldetail')
  // The canonical day-article fixture starts with quantity 3. Test all three
  // existing mobile stock controls against the real, household-scoped ledger.
  const articleId = fixture.unpack.article_id
  const initial = Number(fixture.unpack.existing_quantity)
  const stock = async () => {
    const data = await json('/api/dev/inventory-preview?household_article_id='+encodeURIComponent(articleId))
    const rows = (data.rows || []).filter(x => x.household_article_id === articleId)
    const quantity = rows.reduce((n, row) => n + Number(row.aantal || 0), 0)
    stockProbe = {expected:stockProbe?.expected ?? initial,observed:quantity}
    return quantity
  }
  if (await stock() !== initial) throw Error('Unexpected initial fixture stock')
  await click('mobile-article-stock-plus')
  stockProbe = {expected:initial+1,observed:initial}
  await waitFor(async () => await stock() === initial + 1, 'increment stock persisted')
  await waitFor(() => !id('mobile-article-stock-minus')?.disabled, 'decrement stock unlocked')
  await click('mobile-article-stock-minus')
  stockProbe = {expected:initial,observed:initial+1}
  await waitFor(async () => await stock() === initial, 'decrement stock persisted')
  await waitFor(() => visible(id('mobile-article-stock-value')) && !id('mobile-article-stock-value').disabled, 'stock quantity editor unlocked')
  const quantity = await element('mobile-article-stock-value')
  if (!(quantity instanceof HTMLInputElement) || quantity.inputMode !== 'decimal') {
    throw Error('Mobile numeric decimal input missing')
  }
  quantity.focus()
  await fillNode(quantity, '3.75')
  quantity.blur()
  stockProbe = {expected:3.75,observed:initial}
  await waitFor(async () => await stock() === 3.75, 'exact decimal stock persisted')
  await waitFor(() => visible(id('mobile-article-stock-value')) && !id('mobile-article-stock-value').disabled, 'stock reset editor unlocked')
  const resetInput = await element('mobile-article-stock-value')
  resetInput.focus()
  await fillNode(resetInput, String(initial))
  resetInput.blur()
  stockProbe = {expected:initial,observed:3.75}
  await waitFor(async () => await stock() === initial, 'restore canonical fixture stock')
  await click('mobile-article-tab-history')
  const history = await element('history-page')
  const expected = [
    'Voorraad verhoogd via mobiel artikeldetail.',
    'Voorraad verlaagd via mobiel artikeldetail.',
    'Exact aantal aangepast via mobiel artikeldetail.',
  ]
  await waitFor(() => expected.every(note => history.textContent.includes(note)), 'native inventory history UI')
  // This driver can verify DOM focus/blur, not the physical native keyboard.
  move('unpacking','/kassabonnen/batch/'+encodeURIComponent(fixture.unpack.batch_id))
}
async function finish() {
  mark('group completion confirmation')
  const response = await fetch('/__ios_probe/finish', {method:'POST',
    headers:{'Content-Type':'application/json'}, body:JSON.stringify({complete:true}),
    signal:AbortSignal.timeout(15000)})
  if (!response.ok) throw Error('Group completion refused')
  sessionStorage.setItem('ios-ci-stage','complete')
}
// Test the actual native URLSession, not a mock or the WebView cookie jar.
// Runs only in the existing isolated account group after browser logout.
async function assertNativeApiSession(fixture) {
  const plugin = window.Capacitor?.Plugins?.InhuisApiTransport
  if (typeof plugin?.request !== 'function') throw Error('Native API transport not registered')
  async function request(path, method = 'GET', data = null) {
    const body = data === null ? '' : btoa(JSON.stringify(data))
    const result = await plugin.request({
      requestId: crypto.randomUUID(), path, method, body,
      headers: data === null ? { accept: 'application/json' } :
        { accept: 'application/json', 'content-type': 'application/json' },
    })
    if (Object.keys(result.headers || {}).some(key => /^(set-cookie|cookie|authorization)$/i.test(key))) {
      throw Error('Native API leaked session metadata')
    }
    return result
  }
  if ((await request('/api/session')).status !== 401) throw Error('Native session not anonymous')
  let denied = false
  try { await request('https://outside.invalid/api/session') } catch { denied = true }
  if (!denied) throw Error('Native API accepted external destination')
  const login = await request('/api/auth/login', 'POST', {email: fixture.email, password: fixture.password})
  if (login.status !== 200) throw Error('Native login failed')
  const session = await request('/api/session')
  if (session.status !== 200) throw Error('Native session not established')
  const context = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(session.body), c => c.charCodeAt(0))))
  if (context.email !== fixture.email || !context.active_household_id) throw Error('Native session identity not correct')
  if ((await fetch('/api/session', {cache:'no-store'})).status !== 401) throw Error('Native cookie crossed into web session')
  const logout = await request('/api/auth/logout', 'POST')
  if (![200,204].includes(logout.status) || (await request('/api/session')).status !== 401) {
    throw Error('Native logout did not revoke session')
  }
}

async function run() {
  if (location.origin !== 'https://127.0.0.1:18443') throw Error('Wrong origin')
  // Every isolated group starts with a fresh app container at login.
  // Wait for the actual login UI, not just OS boot or a fixed sleep. Later
  // navigations reuse only the same group's server-side readiness result.
  if (!sessionStorage.getItem('ios-ci-stage')) await element('login-page')
  mark('simulator readiness')
  const fixture = await json('/__ios_probe/fixture')
  const group = fixture.group || 'full'
  const firstStages = {full:'initial',account:'initial',shopping:'shopping-login',
    inventory:'fixture-login',kassa:'kassa-login',almost:'almost-login',native:'native-login'}
  if (!Object.hasOwn(firstStages,group)) throw Error('Unknown isolated group')
  const stage = sessionStorage.getItem('ios-ci-stage') || firstStages[group]
  mark('stage transition')
  await trace(stage)
  // Store a strict full-screen baseline before any input and independently of
  // which test group first enters the app. Never infer it after typing.
  if (!sessionStorage.getItem('ios-ci-viewport-baseline')) {
    const baseline = viewportGeometry()
    if (Math.abs(baseline.scale-1)>0.01 ||
        Math.abs(baseline.visualHeight-baseline.innerHeight)>1 ||
        Math.abs(baseline.offsetTop)>1 || Math.abs(baseline.offsetLeft)>1) {
      throw Error('Initial full viewport not established')
    }
    sessionStorage.setItem('ios-ci-viewport-baseline', JSON.stringify(baseline))
  }
  if (group === 'shopping') fixture.email = fixture.unpack.email
  if (stage === 'initial') {
    await element('login-page')
    const unauthenticated = await fetch('/api/session',{cache:'no-store'})
    if (unauthenticated.status !== 401) throw Error('Initial session is not anonymous')
    await checkpoint('01-login')
    move('register','/registreren')
  } else if (stage === 'register') {
    checkpointName = '02-registration'
    await element('register-page')
    // A real document navigation can briefly report zero WebKit safe-area
    // values. Wait for the same nonzero insets already required by checkpoint.
    await waitFor(() => {
      const probe = document.createElement('div')
      probe.style.cssText = 'position:fixed;visibility:hidden;padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom)'
      document.body.appendChild(probe)
      const style = getComputedStyle(probe)
      const ready = parseFloat(style.paddingTop) > 0 && parseFloat(style.paddingBottom) > 0
      probe.remove()
      return ready
    }, 'register-page')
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
    await assertNativeApiSession(fixture)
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
    if (group === 'account') return finish()
    move('shopping','/winkelen')
  } else if (stage === 'shopping') {
    checkpointName = '09-winkelen'
    mark('shopping session')
    await authenticated(fixture.email)
    await element('mobile-shopping-page')
    await waitFor(() => document.body.innerText.includes('Nog geen artikelen bij Boodschappen.'), 'shopping initial list loaded')
    const name = 'Inhuis iOS proefboodschap'
    const input = await waitFor(() => document.querySelector('input[aria-label="Artikel toevoegen"]:not(:disabled)'), 'shopping input')
    input.focus()
    if (document.activeElement !== input) throw Error('Input focus failed')
    await fillNode(input,name)
    const candidate = await waitFor(() => Array.from(document.querySelectorAll('#mobile-shopping-candidate-list button, [data-testid="mobile-shopping-candidate-list"] button, [data-testid="mobile-shopping-candidate-list"] [role="option"]')).find(x=>visible(x)&&x.textContent.includes('Toevoegen: '+name)), 'manual shopping candidate')
    candidate.click()
    const row = await waitFor(() => Array.from(document.querySelectorAll('[data-testid^="mobile-shopping-item-"]')).find(x=>visible(x)&&x.textContent.includes(name)), 'persisted shopping row')
    const itemId = row.dataset.testid.slice('mobile-shopping-item-'.length)
    await click('mobile-shopping-quantity-'+itemId+'-increase')
    // Read-only QuantityStepper does not derive a test ID from testIdPrefix.
    await waitFor(() => id('mobile-shopping-item-'+itemId)?.querySelector('[aria-label="Aantal 2"]')?.textContent.trim()==='2','shopping quantity UI')
    await waitFor(async () => (await json('/api/shopping-list')).items.some(x => String(x.id) === itemId && Number(x.quantity) === 2 && !x.checked), 'shopping quantity persisted')
    await waitFor(() => !id('mobile-shopping-quantity-'+itemId+'-increase')?.disabled, 'shopping quantity mutation finished')
    await click('mobile-shopping-item-'+itemId)
    await waitFor(() => id('mobile-shopping-cart')?.textContent.includes(name),'checked shopping item')
    await waitFor(async () => (await json('/api/shopping-list')).items.some(x => String(x.id) === itemId && x.article_name === name && Number(x.quantity) === 2 && x.checked), 'shopping cart persisted')
    await waitFor(() => !id('mobile-shopping-quantity-'+itemId+'-increase')?.disabled, 'shopping cart mutation finished')
    // Exercise both directions of the actual mobile cart interaction, and
    // verify the backend after each change rather than trusting optimistic UI.
    await click('mobile-shopping-item-'+itemId)
    await waitFor(() => id('mobile-shopping-to-buy')?.textContent.includes(name), 'return shopping item')
    await waitFor(async () => (await json('/api/shopping-list')).items.some(x => String(x.id) === itemId && !x.checked), 'shopping returned item persisted')
    await waitFor(() => !id('mobile-shopping-quantity-'+itemId+'-increase')?.disabled, 'shopping return mutation finished')
    await click('mobile-shopping-item-'+itemId)
    await waitFor(() => id('mobile-shopping-cart')?.textContent.includes(name), 'move item back into cart')
    const temporary = 'Inhuis iOS verwijderproef'
    const nextInput = await waitFor(() => document.querySelector('input[aria-label="Artikel toevoegen"]:not(:disabled)'), 'shopping input unlocked')
    await fillNode(nextInput, temporary)
    const second = await waitFor(() => Array.from(document.querySelectorAll('[data-testid="mobile-shopping-candidate-list"] button, [data-testid="mobile-shopping-candidate-list"] [role="option"]')).find(x => visible(x) && x.textContent.includes('Toevoegen: '+temporary)), 'second shopping candidate')
    second.click()
    const temporaryRow = await waitFor(() => Array.from(document.querySelectorAll('[data-testid^="mobile-shopping-item-"]')).find(x => visible(x) && x.textContent.includes(temporary)), 'temporary shopping row')
    const temporaryId = temporaryRow.dataset.testid.slice('mobile-shopping-item-'.length)
    await click('mobile-shopping-delete-'+temporaryId)
    const deletion = await element('shopping-delete-confirmation')
    const deleteConfirm = Array.from(deletion.querySelectorAll('button')).find(x => x.textContent.trim() === 'Verwijderen')
    if (!deleteConfirm) throw Error('Shopping delete confirmation missing')
    deleteConfirm.click()
    await waitFor(() => !id('mobile-shopping-delete-'+temporaryId), 'shopping deletion')
    await waitFor(async () => !(await json('/api/shopping-list')).items.some(x => String(x.id) === temporaryId), 'shopping deletion persisted')
    await click('mobile-shopping-complete')
    const completion = await element('shopping-complete-confirmation')
    const finish = Array.from(completion.querySelectorAll('button')).find(x => x.textContent.trim() === 'Afronden')
    if (!finish) throw Error('Shopping completion confirmation missing')
    finish.click()
    await waitFor(() => document.body.innerText.includes('Nog geen artikelen bij Boodschappen.'), 'shopping list cleared')
    await waitFor(async () => (await json('/api/shopping-list')).items.length === 0, 'shopping completion persisted')
    document.activeElement?.blur?.()
    await checkpoint('09-winkelen')
    move('settings-save','/instellingen/bijna-op-voorspelling')
  } else if (stage === 'settings-save') {
    checkpointName = '10-instellingen-opslaan'
    await authenticated(fixture.email)
    await element('settings-almost-out-page')
    await waitFor(() => visible(id('almost-out-settings-save')) && !id('almost-out-settings-save').disabled,'settings loaded')
    const before = await json('/api/household/almost-out-settings')
    const target = Number(before.shopping_days)===12 ? 13 : 12
    await fill('almost-out-shopping-days',String(target))
    await click('almost-out-settings-save')
    await waitFor(async () => Number((await json('/api/household/almost-out-settings')).shopping_days) === target && !id('almost-out-settings-save')?.disabled,'settings saved to backend')
    sessionStorage.setItem('ios-ci-shopping-days', String(target))
    await checkpoint('10-instellingen-opslaan')
    move('more','/home')
  } else if (stage === 'more') {
    checkpointName = '11-meer'
    await element('mobile-home-page')
    // The failed Intel run captured the open Meer overlay while Dashboard
    // was still loading. Use the existing dashboard-ready contract before
    // requesting the checkpoint; do not race the outstanding dashboard reads.
    await waitFor(() => visible(document.querySelector('.rz-dashboard-shared-legend')),'loaded dashboard')
    await click('mobile-global-bottom-nav-meer')
    await element('mobile-more-dialog')
    try {
      await checkpoint('11-meer')
    } catch (error) {
      // The Intel run persisted all three ordered checkpoints and screenshots
      // but the browser received HTTP 503 at the last submission. The server
      // uses 503 specifically for unavailable native screenshot capture.
      // Recover only that transient status or transport failure; never a
      // protocol rejection, failed assertion, or an arbitrary API failure.
      const transientScreenshot = lastApi.scope === 'other' && lastApi.status === 503 &&
        error?.message === 'Checkpoint rejected with HTTP 503'
      const transientTransport = ['AbortError','NetworkError','TimeoutError','TypeError'].includes(error?.name)
      if (operation !== 'checkpoint submission' || !(transientScreenshot || transientTransport)) throw error
      // Exactly one re-entry on the same live overlay; checkpoint validates
      // safe area and the server accepts only identical acknowledged evidence.
      // Even if a screenshot already exists, require real HTTP success.
      await element('mobile-more-dialog')
      await checkpoint('11-meer')
    }
    const close = await waitFor(()=>document.querySelector('button[aria-label="Sluit Meer"]'),'close more')
    close.click()
    await waitFor(()=>!visible(id('mobile-more-dialog')),'more closed')
    const header = await element('mobile-global-header')
    if (getComputedStyle(header).position !== 'sticky') throw Error('Global header is not sticky')
    // Navigate through the actual bottom action and More overlay, not location.assign.
    await click('mobile-global-bottom-nav-meer')
    const reopened = await element('mobile-more-dialog')
    const destination = id('mobile-more-dialog-instellingen') ||
      Array.from(reopened.querySelectorAll('[data-testid^="mobile-more-dialog-"]')).find(x => visible(x) && !['mobile-more-dialog-kassa','mobile-more-dialog-kassabonnen'].includes(x.dataset.testid))
    if (!destination) throw Error('Meer has no accessible module')
    const startPath = location.pathname
    destination.click()
    await waitFor(() => location.pathname !== startPath, 'Meer navigates into a real module')
    await waitFor(() => visible(id('mobile-global-header')) && visible(id('mobile-global-back')), 'module header and back button')
    if (visible(id('mobile-more-dialog'))) throw Error('Meer overlay remained open')
    const openedHeader = await element('mobile-global-header')
    if (getComputedStyle(openedHeader).position !== 'sticky') throw Error('Module header lost sticky behavior')
    const back = await element('mobile-global-back')
    if (!visible(back) || back.getBoundingClientRect().bottom > window.innerHeight) throw Error('Back control obscured')
    back.click()
    await waitFor(() => location.pathname === '/home', 'Back to dashboard after Meer navigation')
    await element('mobile-home-page')
    move('settings-reopen','/instellingen/bijna-op-voorspelling')
  } else if (stage === 'settings-reopen') {
    checkpointName = '10-instellingen-opslaan'
    await authenticated(fixture.email)
    await element('settings-almost-out-page')
    const saved = sessionStorage.getItem('ios-ci-shopping-days')
    if (!saved) throw Error('Missing persisted settings expectation')
    await waitFor(() => id('almost-out-shopping-days')?.value === saved, 'settings after reopening')
    const confirmed = await json('/api/household/almost-out-settings')
    if (String(confirmed.shopping_days) !== saved) throw Error('Reopened settings differ from server')
    if (group === 'shopping') return finish()
    move('fixture-logout','/instellingen/mijn-account')
  } else if (stage === 'fixture-logout') {
    checkpointName = '12-gevulde-voorraad'
    await element('settings-my-account-page')
    sessionStorage.setItem('ios-ci-stage','fixture-login')
    await click('my-account-logout')
  } else if (stage === 'shopping-login') {
    checkpointName = '09-winkelen'
    await element('login-page')
    if ((await fetch('/api/session',{cache:'no-store'})).status !== 401)
      throw Error('Shopping fixture login not anonymous')
    await fill('login-email',fixture.unpack.email)
    await fill('login-password',fixture.unpack.password)
    await click('login-submit')
    await waitFor(() => location.pathname === '/home','Shopping fixture login')
    await authenticated(fixture.unpack.email)
    move('shopping','/winkelen')
  } else if (stage === 'fixture-login') {
    checkpointName = '12-gevulde-voorraad'
    await element('login-page')
    if ((await fetch('/api/session',{cache:'no-store'})).status !== 401) throw Error('Fixture login not anonymous')
    await fill('login-email',fixture.unpack.email)
    await fill('login-password',fixture.unpack.password)
    await click('login-submit')
    await waitFor(()=>location.pathname==='/home','fixture login')
    await authenticated(fixture.unpack.email)
    move('filled-inventory','/voorraad')
  } else if (stage === 'filled-inventory') {
    checkpointName = '12-gevulde-voorraad'
    await authenticated(fixture.unpack.email)
    await element('mobile-inventory-page')
    const article = fixture.unpack.article_id
    const paging = () => document.querySelector('[aria-label="Paginering Voorraad"]')
    await waitFor(paging,'inventory paginator')
    const pageIndicator = () => paging()?.querySelector('[aria-current="page"]')?.getAttribute('aria-label')
    await waitFor(() => pageIndicator() === 'Pagina 1 van 2' && document.querySelector('[aria-label="Voorraadartikelen"]')?.getAttribute('aria-busy') === 'false', 'server-side inventory page count')
    const nextPage = Array.from(paging().querySelectorAll('button')).find(x=>x.textContent.trim()==='+')
    if (!nextPage || nextPage.disabled) throw Error('Inventory next page unavailable')
    nextPage.click()
    await waitFor(() => pageIndicator() === 'Pagina 2 van 2' && document.querySelector('[aria-label="Voorraadartikelen"]')?.getAttribute('aria-busy') === 'false', 'server-side page two')
    const last = await element('mobile-inventory-open-detail-'+fixture.paging.last_article_id)
    if (!last.textContent.includes(fixture.paging.last_name)) throw Error('Second inventory page identity mismatch')
    const previousPage = Array.from(paging().querySelectorAll('button')).find(x=>x.textContent.trim()==='-')
    if (!previousPage || previousPage.disabled) throw Error('Inventory previous page unavailable')
    previousPage.click()
    await waitFor(() => pageIndicator() === 'Pagina 1 van 2' && document.querySelector('[aria-label="Voorraadartikelen"]')?.getAttribute('aria-busy') === 'false', 'inventory first page restored')
    const search = await waitFor(()=>document.querySelector('[data-testid="mobile-inventory-page"] input[type="search"]'),'inventory search')
    await fillNode(search,fixture.paging.last_name)
    await waitFor(() => document.querySelector('[aria-label="Voorraadartikelen"]')?.getAttribute('aria-busy') === 'false' && visible(id('mobile-inventory-open-detail-'+fixture.paging.last_article_id)) && document.querySelectorAll('[data-testid^="mobile-inventory-open-detail-"]').length === 1, 'filtered server page loaded')
    const searched = await element('mobile-inventory-open-detail-'+fixture.paging.last_article_id)
    if (!searched.textContent.includes(fixture.paging.last_name)) throw Error('Inventory search did not filter server-side')
    await fillNode(search,fixture.unpack.article_name)
    await waitFor(() => document.querySelector('[aria-label="Voorraadartikelen"]')?.getAttribute('aria-busy') === 'false' && visible(id('mobile-inventory-open-detail-'+article)), 'filtered fixture article loaded')
    const row = await element('mobile-inventory-open-detail-'+article)
    if (!row.textContent.includes(fixture.unpack.article_name)) throw Error('Fixture stock missing')
    await checkpoint('12-gevulde-voorraad')
    sessionStorage.setItem('ios-ci-stage','article-detail')
    await row.click()
    await articleDetail(fixture)
  } else if (stage === 'article-detail') {
    await articleDetail(fixture)
  } else if (stage === 'unpacking') {
    checkpointName = '14-uitpakken'
    await authenticated(fixture.unpack.email)
    await element('mobile-unpack-detail-page')
    const line = fixture.unpack.line_id
    await element('receipt-line-'+line)
    // Match the canonical P0 browser proof: wait for the real Direct destination.
    await waitFor(() => visible(id('receipt-line-location-select-'+line)) &&
      id('receipt-line-location-select-'+line).textContent.includes('Direct'), 'receipt-line-'+line)
    await checkpoint('14-uitpakken')
    const selection = await element('receipt-line-select-'+line)
    if (!selection.checked) selection.click()
    await waitFor(() => id('receipt-line-select-'+line)?.checked, 'receipt-line-select-'+line)
    await click('receipt-process-button')
    // A denied test-proxy write is an error, never a successful processing acknowledgement.
    const dialog = await waitFor(() => {
      const dialogs = Array.from(document.querySelectorAll('[role="dialog"]')).filter(visible)
      if (dialogs.some(node => /Fout|Verwerking deels mislukt|Niet alle geselecteerde regels zijn compleet/.test(node.textContent))) {
        throw Error('Unpack reported an error or incomplete selection instead of processing')
      }
      return dialogs.find(node => /Verwerking afgerond|Geselecteerde artikelen verwerkt/.test(node.textContent))
    },'unpack confirmation')
    const ok = Array.from(dialog.querySelectorAll('button')).find(x=>x.textContent.trim()==='OK')
    if (!ok) throw Error('Unpack confirmation missing')
    ok.click()
    await waitFor(() => !visible(id('receipt-line-'+line)), 'unpack confirmation')
    await checkpoint('15-uitpakken-verwerkt')
    if (group === 'inventory') return finish()
    move('kassa-logout','/instellingen/mijn-account')
  } else if (stage === 'kassa-logout') {
    checkpointName = '16-kassa-bonnen'
    await element('settings-my-account-page')
    sessionStorage.setItem('ios-ci-stage','kassa-login')
    await click('my-account-logout')
  } else if (stage === 'kassa-login') {
    checkpointName = '16-kassa-bonnen'
    await element('login-page')
    if ((await fetch('/api/session',{cache:'no-store'})).status !== 401)
      throw Error('Kassa fixture session not anonymous')
    await fill('login-email',fixture.kassa.email)
    await fill('login-password',fixture.kassa.password)
    await click('login-submit')
    await waitFor(() => location.pathname === '/home','Kassa login')
    await authenticated(fixture.kassa.email)
    move('kassa-review','/kassa?view=bonnen')
  } else if (stage === 'kassa-review') {
    checkpointName = '16-kassa-bonnen'
    await authenticated(fixture.kassa.email)
    await element('mobile-kassa-list')
    const {uncertain_receipt_id: uncertain, uncertain_line_id: lineId,
      uncertain_product: original, financial_receipt_id: financial} = fixture.kassa
    const firstCard = await element('mobile-kassa-receipt-'+uncertain)
    await element('mobile-kassa-receipt-'+financial)
    await checkpoint('16-kassa-bonnen')
    mark('Kassa first receipt open')
    const firstOpen = await waitFor(() => { const b = firstCard.querySelector('button.rz-mobile-unpack-main'); return visible(b) && !b.disabled && b }, 'Kassa first receipt open')
    firstOpen.click()
    await element('mobile-kassa-detail')
    // Text is not an identity: two receipt lines may contain the same product name.
    const target = () => id('mobile-kassa-line-'+lineId)
    for (let i = 0; i < 20 && !visible(target()); i++) {
      const next = Array.from(document.querySelectorAll('[aria-label="Paginering Bonregels"] button'))
        .find(x => x.textContent.trim() === '+' && !x.disabled)
      if (!next) break
      next.click()
      await waitFor(() => document.querySelector('[aria-label="Paginering Bonregels"]'), 'Kassa next page loaded')
      await sleep(250)
    }
    const exactRow = await element('mobile-kassa-line-'+lineId)
    const input = exactRow.querySelector('input[type="text"]')
    if (!(input instanceof HTMLInputElement) || input.value.trim().toLowerCase() !== original.trim().toLowerCase())
      throw Error('Canonical Kassa review line identity or label mismatch')
    const corrected = original+' - iOS gecontroleerd'
    input.focus()
    await fillNode(input, corrected)
    input.blur()
    const receipt = async (id) => json('/api/receipts/'+encodeURIComponent(id))
    const receiptLines = r => Array.isArray(r?.lines) ? r.lines : Array.isArray(r?.receipt_lines) ? r.receipt_lines : []
    await waitFor(async () => {
      const saved = receiptLines(await receipt(uncertain)).find(x => String(x.id || x.receipt_line_id) === String(lineId))
      return saved?.is_validated === true
        && String(saved?.corrected_raw_label || saved?.display_label || saved?.raw_label || '') === corrected
    }, 'Kassa line PATCH')
    await checkpoint('17-kassa-regel')
    const button = (name) => Array.from(document.querySelectorAll('main button'))
      .find(x => visible(x) && !x.disabled && x.textContent.trim() === name)
    ;(await waitFor(() => button('Bon goedkeuren'), 'Bon goedkeuren')).click()
    await waitFor(async () => Boolean((await receipt(uncertain)).approved_at), 'Kassa first approval')
    await element('mobile-kassa-list')
    const secondCard = await element('mobile-kassa-receipt-'+financial)
    mark('Kassa second receipt open')
    const secondOpen = await waitFor(() => { const b = secondCard.querySelector('button.rz-mobile-unpack-main'); return visible(b) && !b.disabled && b }, 'Kassa second receipt open')
    secondOpen.click()
    await element('mobile-kassa-detail')
    ;(await waitFor(() => button('Artikel toevoegen'), 'Artikel toevoegen')).click()
    const save = await waitFor(() => button('Artikel opslaan'), 'Kassa add form')
    const inputs = Array.from(save.parentElement.querySelectorAll('input'))
    if (inputs.length !== 5) throw Error('Kassa add form shape changed')
    for (const [i,value] of ['Inhuis iOS synthetische kassaregel','1','stuks','0','0'].entries())
      await fillNode(inputs[i], value)
    save.click()
    await waitFor(async () => receiptLines(await receipt(financial)).some(x =>
      String(x.raw_label || x.article_name || '') === 'Inhuis iOS synthetische kassaregel'), 'Kassa added line')
    ;(await waitFor(() => button('Bon goedkeuren'), 'Bon goedkeuren')).click()
    await waitFor(async () => Boolean((await receipt(financial)).approved_at), 'Kassa financial approval')
    await checkpoint('18-kassa-goedgekeurd')
    if (group === 'kassa') return finish()
    move('almost-logout','/instellingen/mijn-account')
  } else if (stage === 'almost-logout') {
    checkpointName = '19-bijna-op-gevuld'
    await element('settings-my-account-page')
    sessionStorage.setItem('ios-ci-stage','almost-login')
    await click('my-account-logout')
  } else if (stage === 'native-login') {
    checkpointName = '00-native-ready'
    // The isolated app can finish login just as the runner retries a cold
    // launch. Keep only a run/attempt-scoped, non-secret UI-submit receipt
    // across that process restart; never inject or accept an arbitrary session.
    // The harness uninstalls the app and recreates the DB for every group.
    mark('Native fixture login')
    const loginReceipt = 'ios-ci-native-login:' + fixture.email
    const receipt = localStorage.getItem(loginReceipt)
    const sessionStatus = async () => {
      const response = await fetch('/api/session',{credentials:'same-origin',
        cache:'no-store',signal:AbortSignal.timeout(20000)})
      lastApi = {scope:'session',status:response.status}
      if (response.status !== 401 && response.status !== 200)
        throw Error('Unexpected native fixture session status')
      return response.status
    }
    const status = await sessionStatus()
    if (receipt === 'submitted') {
      // A fresh 401 after an interrupted submit is not permission to log in
      // again. Only the original UI login's real server session can resume.
      if (status === 401)
        await waitFor(async () => (await sessionStatus()) === 200,'Native fixture login')
    } else {
      if (receipt !== null || status !== 401)
        throw Error('Native fixture login not anonymous or submit interrupted')
      await element('login-page')
      await fill('login-email',fixture.almost_out.email)
      await fill('login-password',fixture.almost_out.password)
      // Fail closed on interruption before the actual click completes.
      localStorage.setItem(loginReceipt,'submitting')
      await click('login-submit')
      localStorage.setItem(loginReceipt,'submitted')
      await waitFor(() => location.pathname === '/home','Native fixture login')
    }
    // Both paths must prove the correct email, context, role and household
    // through the original real server session, before opening Bijna op.
    await authenticated(fixture.almost_out.email)
    move('native-ready','/bijna-op')
  } else if (stage === 'native-ready') {
    checkpointName = '00-native-ready'
    await authenticated(fixture.almost_out.email)
    await element('mobile-almost-out-page')
    await checkpoint('00-native-ready')
    await finish()
  } else if (stage === 'almost-login') {
    checkpointName = '19-bijna-op-gevuld'
    await element('login-page')
    await fill('login-email',fixture.almost_out.email)
    await fill('login-password',fixture.almost_out.password)
    await click('login-submit')
    await waitFor(() => location.pathname === '/home','Almost-out fixture login')
    await authenticated(fixture.almost_out.email)
    move('almost-inventory','/voorraad')
  } else if (stage === 'almost-inventory') {
    checkpointName = '19-bijna-op-gevuld'
    await element('mobile-inventory-page')
    const row = await element('mobile-inventory-open-detail-'+fixture.almost_out.article_id)
    row.click() // Actual UI navigation, not a direct URL change.
    await element('mobile-article-detail-page')
    await waitFor(() => document.body.innerText.includes(fixture.almost_out.article_name),'Almost-out detail loaded')
    await click('mobile-article-tab-household')
    await element('article-household-settings-section')
    await fill('article-details-input-min_stock',String(fixture.almost_out.min_stock))
    await fill('article-details-input-ideal_stock',String(fixture.almost_out.ideal_stock))
    await click('article-household-settings-save')
    await waitFor(async () => {
      const r = await json('/api/household-articles/'+encodeURIComponent(fixture.almost_out.article_id))
      return Number(r.settings?.min_stock) === 2 && Number(r.settings?.ideal_stock) === 4
    }, 'Almost-out thresholds persisted')
    move('almost-before','/bijna-op')
  } else if (stage === 'almost-before') {
    checkpointName = '19-bijna-op-gevuld'
    await element('mobile-almost-out-page')
    const link = await element('mobile-almost-out-open-detail-'+fixture.almost_out.article_id)
    if (!link.textContent.includes(fixture.almost_out.article_name)) throw Error('Almost-out article absent before correction')
    await checkpoint('19-bijna-op-gevuld')
    const articleId = fixture.almost_out.article_id
    const select = await waitFor(() => Array.from(document.querySelectorAll('input[type="checkbox"]')).find(x => visible(x) && x.getAttribute('aria-label') === 'Selecteer '+fixture.almost_out.article_name), 'Almost-out transfer selection')
    if (!select.checked) select.click()
    const transfer = await waitFor(() => Array.from(document.querySelectorAll('button')).find(x => visible(x) && !x.disabled && x.textContent.trim() === 'Naar Boodschappenlijst'), 'Almost-out transfer action')
    transfer.click()
    await waitFor(async () => (await json('/api/shopping-list')).items.some(x => x.source_type === 'household_article' && x.source_id === articleId && !x.checked), 'Almost-out transfer persisted')
    await waitFor(() => !visible(id('mobile-almost-out-open-detail-'+articleId)), 'Almost-out transfer removed row')
    // Restore visibility through the actual UI so the existing correction proof
    // remains independent of the hidden flag.
    const restore = await waitFor(() => Array.from(document.querySelectorAll('button')).find(x => visible(x) && !x.disabled && x.textContent.trim() === 'Verwijderingen ongedaan maken'), 'Almost-out restore action')
    restore.click()
    const restoredLink = await element('mobile-almost-out-open-detail-'+articleId)
    restoredLink.click() // Open the actual Almost-out detail overlay.
    const overlay = await element('almost-out-detail-overlay')
    const detailAction = await waitFor(() => Array.from(overlay.querySelectorAll('a')).find(node =>
      visible(node) && node.textContent.trim() === 'Volledige artikeldetails'), 'Almost-out full article detail action')
    detailAction.click()
    await element('mobile-article-detail-page')
    checkpointName = '20-bijna-op-herberekend'
    const target = await element('mobile-article-stock-value')
    if (!(target instanceof HTMLInputElement)) throw Error('Exact stock input missing')
    target.focus()
    await fillNode(target,String(fixture.almost_out.target_quantity))
    target.blur()
    await waitFor(async () => {
      const data = await json('/api/dev/inventory-preview?household_article_id='+encodeURIComponent(fixture.almost_out.article_id))
      return (data.rows || []).some(x => x.id === fixture.almost_out.inventory_id && Number(x.aantal) === 4)
    }, 'Almost-out correction saved')
    move('almost-confirm','/bijna-op')
  } else if (stage === 'almost-confirm') {
    checkpointName = '20-bijna-op-herberekend'
    await element('mobile-almost-out-page')
    await waitFor(() => !visible(id('mobile-almost-out-open-detail-'+fixture.almost_out.article_id)) && document.body.innerText.includes('Er zijn op dit moment geen artikelen die aangevuld moeten worden.'), 'Loaded almost-out projection no longer includes article')
    await checkpoint('20-bijna-op-herberekend')
    move('network-offline','/bijna-op')
  } else if (stage === 'network-offline') {
    checkpointName = '21-netwerk-herstel'
    await authenticated(fixture.almost_out.email)
    await element('mobile-almost-out-page')
    const network = async (offline) => fetch('/__ios_probe/network', {
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({offline}),
    })
    const disconnected = await network(true)
    if (!disconnected.ok) throw Error('Failed to enable isolated simulated network outage')
    const down = await fetch('/api/session',{cache:'no-store'})
    if (down.status !== 503) throw Error('Network outage did not block the real API')
    const inventoryNav = id('mobile-global-bottom-nav-voorraad')
    if (visible(inventoryNav)) inventoryNav.click()
    else {
      await click('mobile-global-bottom-nav-meer')
      await click('mobile-more-dialog-voorraad')
    }
    await element('mobile-inventory-page')
    await waitFor(() => document.body.textContent.includes('Testserver tijdelijk niet bereikbaar'),
      'Understandable inventory failure on network outage')
    const recovered = await network(false)
    if (!recovered.ok) throw Error('Failed to restore isolated test network')
    await authenticated(fixture.almost_out.email)
    move('network-recovered','/voorraad')
  } else if (stage === 'network-recovered') {
    checkpointName = '21-netwerk-herstel'
    await authenticated(fixture.almost_out.email)
    await element('mobile-inventory-page')
    await element('mobile-inventory-open-detail-'+fixture.almost_out.article_id)
    await checkpoint('21-netwerk-herstel')
    await finish()
  } else if (stage !== 'complete') {
    throw Error('Unknown CI stage')
  }
}
run().catch(async error => {
  // No API payloads, credentials, cookies, or DOM contents in diagnostic output.
  console.error('iOS CI driver failed at ' + checkpointName + ': ' + error.name)
  try {
    await fetch('/__ios_probe/error',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({step:checkpointName, operation, geometry, lastApi, stockProbe, kind:error instanceof TypeError ? 'TypeError' : error instanceof Error ? 'Error' : 'Unknown', line: Number(String(error?.stack || '').match(/driver\.js:(\d+):\d+/)?.[1] || 0)}),signal:AbortSignal.timeout(15000)})
  } catch { /* host timeout still fails closed */ }
})
