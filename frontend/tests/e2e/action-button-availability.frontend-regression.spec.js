import { expect, test } from '@playwright/test'

const permission = 'platform.functional_features.manage'
const shoppingKey = 'action.home.winkelen'
const inventoryKey = 'action.home.voorraad'
const gerechtenKey = 'feature.gerechten'

function metadata(key) {
  if (key === shoppingKey) return ['winkelen', 'Boodschappenlijst']
  if (key === inventoryKey) return ['voorraad', 'Voorraad']
  return ['recepten', 'Gerechten']
}

function actionItem(key, enabled, sortOrder) {
  const [homeTileKey, label] = metadata(key)
  return {
    key,
    category: key === gerechtenKey ? 'functional' : 'action_button',
    group: 'Startpagina',
    label,
    description: `${label} op de Startpagina platformbreed beheren.`,
    home_tile_key: homeTileKey,
    enabled,
    sort_order: sortOrder,
    default_enabled: key === gerechtenKey ? false : true,
    source: enabled === (key !== gerechtenKey) ? 'default' : 'override',
    updated_by: null,
    updated_at: null,
  }
}

function enabledFor(state, key) {
  if (key === shoppingKey) return state.shoppingEnabled
  if (key === inventoryKey) return state.inventoryEnabled
  return state.gerechtenEnabled
}

function orderedItems(state) {
  return state.order.map((key, index) => actionItem(key, enabledFor(state, key), index))
}

async function mockApi(page, actor, state) {
  const superuser = actor === 'superuser'
  const permissions = superuser
    ? { [permission]: true, 'platform.system_household.access': true }
    : { 'shopping_list.view': true }

  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const json = (payload, status = 200) => route.fulfill({ status, json: payload })

    if (path === '/api/session') return json({
      user: { id: actor, email: `${actor}@example.test` },
      user_id: actor,
      email: `${actor}@example.test`,
      permissions,
      supported_permissions: Object.keys(permissions),
      context_type: superuser ? 'system' : 'regular',
      active_household_id: superuser ? '0' : 'test-household',
      role: superuser ? 'owner' : 'member',
      display_role: superuser ? 'owner' : 'member',
      is_platform_superuser: superuser,
      is_frontteam: false,
    })
    if (path === '/api/superuser/overview') return json({ metrics: {}, trends: {}, attention_items: [] })
    if (path === '/api/superuser/bootstrap') return json({ access: 'granted' })
    if (path === '/api/superuser/audit/open') return json({ status: 'ok' })
    if (path === '/api/onboarding') return json({ onboarding_status: 'completed', primary_use_case: null })
    if (path === '/api/features') return json({ features: { [gerechtenKey]: state.gerechtenEnabled } })

    if (path === '/api/platform/mobile-action-bar') {
      if (request.method() === 'PUT') {
        if (!superuser) return json({}, 403)
        const payload = request.postDataJSON()
        state.actionBarLocked = Boolean(payload.locked)
      }
      return json({
        locked: state.actionBarLocked,
        default_locked: true,
        fixed_keys: ['winkelen', 'kassa', 'kassabonnen', 'voorraad'],
      })
    }

    if (path === '/api/action-buttons') {
      state.productReads++
      if (state.productGate?.promise) await state.productGate.promise
      return json({
        items: orderedItems(state).map(({ key, home_tile_key, enabled, sort_order }) => ({
          key,
          home_tile_key,
          enabled,
          sort_order,
        })),
      })
    }

    if (path === '/api/platform/action-buttons') {
      state.managementReads++
      if (!superuser) return json({}, 403)
      return json({ items: orderedItems(state) })
    }

    if (path === '/api/platform/action-buttons/order' && request.method() === 'PUT') {
      if (!superuser) return json({}, 403)
      const payload = request.postDataJSON()
      state.orderUpdates.push(payload.keys)
      state.order = [...payload.keys]
      return json({ items: orderedItems(state) })
    }

    if (path.startsWith('/api/platform/action-buttons/') && request.method() === 'PUT') {
      if (!superuser) return json({}, 403)
      const key = decodeURIComponent(path.slice('/api/platform/action-buttons/'.length))
      const payload = request.postDataJSON()
      state.updates.push({ key, payload })
      if (key === shoppingKey) state.shoppingEnabled = payload.enabled
      if (key === inventoryKey) state.inventoryEnabled = payload.enabled
      if (key === gerechtenKey) state.gerechtenEnabled = payload.enabled
      return json({ item: actionItem(key, payload.enabled, state.order.indexOf(key)) })
    }

    if (path === '/api/shopping-list') return json({ items: [{
      id: 'shopping-1', article_name: 'Melk', product_type_name: 'Zuivel', size: '', note: '', checked: false,
    }], item_count: 1 })

    return json({}, 404) // Never forward a test request to a real backend.
  })
}

function initialState(overrides = {}) {
  return {
    shoppingEnabled: true,
    inventoryEnabled: true,
    gerechtenEnabled: false,
    productReads: 0,
    managementReads: 0,
    updates: [],
    orderUpdates: [],
    order: [shoppingKey, inventoryKey, gerechtenKey],
    actionBarLocked: true,
    ...overrides,
  }
}

test('Superuser manages Startpagina actions with an inline confirmation on the selected action', async ({ page }) => {
  const state = initialState()
  await mockApi(page, 'superuser', state)

  await page.goto('/superuser')
  const actionTab = page.getByTestId('superuser-control-tab-action-buttons')
  await expect(actionTab).toBeVisible()
  await actionTab.click()

  await expect(page.getByTestId('superuser-action-buttons')).toContainText('Actieknoppen op de Startpagina')
  await expect.poll(() => state.managementReads).toBeGreaterThan(0)
  const item = page.getByTestId(`superuser-action-button-${shoppingKey}`)
  const otherItem = page.getByTestId(`superuser-action-button-${inventoryKey}`)
  await expect(item).toContainText('Beschikbaar')

  await item.getByRole('button', { name: 'Uitschakelen', exact: true }).click()
  expect(state.updates).toEqual([])

  const confirmation = item.getByTestId('superuser-action-button-confirmation')
  await expect(confirmation).toBeVisible()
  await expect(confirmation).toContainText('Boodschappenlijst')
  await expect(item.getByRole('button', { name: 'Uitschakelen', exact: true })).toBeDisabled()
  await expect(otherItem.getByRole('button', { name: 'Uitschakelen', exact: true })).toBeEnabled()

  await confirmation.getByRole('button', { name: 'Definitief bevestigen', exact: true }).click()

  await expect(item).toContainText('Niet beschikbaar')
  await expect(item.getByTestId('superuser-action-button-confirmation')).toHaveCount(0)
  expect(state.updates).toEqual([{ key: shoppingKey, payload: { enabled: false } }])
})

test('Superuser drags an action before another action and persists the shifted order', async ({ page }) => {
  const state = initialState()
  await mockApi(page, 'superuser', state)
  await page.goto('/superuser')
  await page.getByTestId('superuser-control-tab-action-buttons').click()
  await expect.poll(() => state.managementReads).toBeGreaterThan(0)

  const inventory = page.getByTestId(`superuser-action-order-item-${inventoryKey}`)
  const shopping = page.getByTestId(`superuser-action-order-item-${shoppingKey}`)
  await inventory.dragTo(shopping)

  await expect.poll(() => state.orderUpdates.length).toBe(1)
  expect(state.orderUpdates[0]).toEqual([inventoryKey, shoppingKey, gerechtenKey])
  await expect(inventory).toHaveAttribute('data-sort-order', '0')
  await expect(shopping).toHaveAttribute('data-sort-order', '1')
  await expect(page.getByTestId('app-feedback-success')).toContainText('Voorraad staat nu voor Boodschappenlijst')
  await expect(page.getByTestId('superuser-action-order-status')).toHaveCount(0)
})

test('Startpagina waits for the current server projection before rendering managed actions', async ({ page }) => {
  let releaseProjection
  const state = initialState({
    shoppingEnabled: false,
    productGate: { promise: new Promise((resolve) => { releaseProjection = resolve }) },
  })
  await mockApi(page, 'member', state)

  await page.goto('/home')
  await expect.poll(() => state.productReads).toBeGreaterThan(0)
  await expect(page.getByTestId('home-action-availability-loading')).toBeVisible()
  await expect(page.getByTestId('home-tile-winkelen')).toHaveCount(0)
  await expect(page.getByTestId('home-tile-voorraad')).toHaveCount(0)

  releaseProjection()

  await expect(page.getByTestId('home-action-availability-loading')).toHaveCount(0)
  await expect(page.getByTestId('home-tile-winkelen')).toHaveCount(0)
  await expect(page.getByTestId('home-tile-voorraad')).toBeVisible()
})

test('ordinary user sees enabled Startpagina actions in the server-managed order', async ({ page }) => {
  const state = initialState({ order: [inventoryKey, shoppingKey, gerechtenKey] })
  await mockApi(page, 'member', state)

  await page.goto('/home')
  await expect.poll(() => state.productReads).toBeGreaterThan(0)
  const navigation = page.getByTestId('legacy-home-navigation')
  const positions = await navigation
    .locator('[data-testid^="home-tile-"]')
    .evaluateAll((nodes) => nodes.map((node) => node.getAttribute('data-testid')))
  expect(positions.indexOf('home-tile-voorraad')).toBeLessThan(positions.indexOf('home-tile-winkelen'))
})

test('disabled Startpagina action hides only the home tile and leaves internal buttons intact', async ({ page }) => {
  const state = initialState({ shoppingEnabled: false })
  await mockApi(page, 'member', state)

  await page.goto('/home')
  await expect.poll(() => state.productReads).toBeGreaterThan(0)
  await expect(page.getByTestId('home-tile-winkelen')).toHaveCount(0)
  await expect(page.getByTestId('home-tile-voorraad')).toBeVisible()

  await page.goto('/winkelen')
  await expect(page.getByTestId('shopping-page')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Winkelen afgerond', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Toevoegen', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Verwijderen', exact: true })).toBeVisible()
})

test('ordinary member cannot enter Superuser Startpagina-action management', async ({ page }) => {
  const state = initialState()
  await mockApi(page, 'member', state)

  await page.goto('/superuser')
  await expect(page).toHaveURL(/\/home$/)
  await expect(page.getByTestId('superuser-control-tab-action-buttons')).toHaveCount(0)
  expect(state.managementReads).toBe(0)
})

test.describe('mobiel Dashboard met gevulde grafieken en lange productfamilies', () => {
  test.use({ isMobile: true, hasTouch: true, deviceScaleFactor: 2 })
  for (const width of [320, 390]) {
    test(`mobiel Dashboard houdt beide balken binnen het scherm bij ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 640 })
      await mockApi(page, 'member', initialState())
      const legend = [
        { key: 'zuivel', label: 'Melk/Boter/Room/Yoghurt/Kaas/Eieren/Vervangingsmiddelen' },
        { key: 'vis', label: 'Vis/Schaaldieren/Schelpdieren' },
        { key: 'fruit', label: 'Fruit - Onbewerkt/Onverwerkt (Vers)' },
        { key: 'vlees', label: 'Vlees/Gevogelte' },
        { key: 'bereid', label: 'Bereide/Bewerkte Levensmiddelen' },
        { key: 'overig', label: 'Overig' },
        { key: 'onbekend', label: 'Niet ingedeeld' },
      ]
      const points = [14, 15, 16, 17].map(day => ({
        label: day + '-12', current: day * 2, previous: day,
        current_segments: [{ ...legend[0], value: day * 2 }],
        previous_segments: [{ ...legend[2], value: day }],
      }))
      const group = { points, legend }
      await page.route('**/api/dashboard', route => route.fulfill({ json: {
        status: { notifications: 1, shopping: 12, put_away: 1 },
        spend: { group_views: { days: group } },
        spend_year_over_year: { group_views: { days: group } },
        stores: { views: { days: { current: { unique: 1, visits: 4 }, previous: { unique: 1, visits: 1 }, points } } },
        forecast: { views: { days: points.map(point => ({ label: point.label, value: point.current })) } },
      } }))
      await page.route('**/api/maintenance/status', route => route.fulfill({ json: { state: 'normal' } }))
      await page.route('**/api/receipts/retailers/pending-summary', route => route.fulfill({ json: { count_available: true, pending_downloads: 0 } }))
      await page.route('**/api/households/*/almost-out', route => route.fulfill({ json: { items: [] } }))
      await page.goto('/home')
      const dashboard = page.getByTestId('mobile-home-page')
      const header = page.getByTestId('mobile-global-header')
      const nav = page.getByTestId('mobile-global-bottom-nav')
      const more = nav.getByTestId('mobile-global-bottom-nav-meer')
      await expect(dashboard.getByTestId('dashboard-card-begroting')).toBeVisible()
      await expect(dashboard.getByText(legend[0].label, { exact: true })).toBeVisible()
      await expect(header).toBeVisible()
      await expect(more).toBeVisible()
      const geometry = () => page.evaluate(() => {
        const content = document.querySelector('[data-testid="mobile-home-page"]')
        const header = document.querySelector('[data-testid="mobile-global-header"]').getBoundingClientRect()
        const nav = document.querySelector('[data-testid="mobile-global-bottom-nav"]')
        const navRect = nav.getBoundingClientRect()
        const inner = content.getBoundingClientRect()
        const contained = [...content.querySelectorAll('.rz-dashboard-card, .rz-dashboard-shared-legend, .rz-dashboard-stack-legend > span'), ...nav.children]
        return {
          top: header.top, headerBottom: header.bottom, bottom: navRect.bottom, navTop: navRect.top,
          navHeight: navRect.height, navWidth: navRect.width, navLeft: navRect.left,
          contentTop: inner.top, contentBottom: inner.bottom,
          scrollTop: content.scrollTop, maxScroll: content.scrollHeight - content.clientHeight,
          viewportHeight: window.innerHeight, viewportWidth: window.innerWidth,
          documentWidth: document.documentElement.clientWidth, documentScrollWidth: document.scrollingElement.scrollWidth,
          documentScroll: document.scrollingElement.scrollTop, documentScrollX: document.scrollingElement.scrollLeft,
          contentWidth: content.clientWidth, contentScrollWidth: content.scrollWidth,
          outOfBounds: contained.filter(node => {
            const rect = node.getBoundingClientRect()
            return rect.left < -1 || rect.right > window.innerWidth + 1 || node.scrollWidth > node.clientWidth + 1
          }).map(node => node.className),
          moreShadow: getComputedStyle(nav.lastElementChild).boxShadow,
        }
      })
      const before = await geometry()
      expect(before.maxScroll).toBeGreaterThan(50)
      expect(before.viewportWidth).toBe(width)
      expect(before.documentWidth).toBe(width)
      expect(before.documentScrollWidth).toBeLessThanOrEqual(width + 1)
      expect(before.contentScrollWidth).toBeLessThanOrEqual(before.contentWidth + 1)
      expect(before.outOfBounds).toEqual([])
      expect(before.moreShadow).toBe('none')
      expect(Math.abs(before.navLeft)).toBeLessThanOrEqual(1)
      expect(Math.abs(before.navWidth - width)).toBeLessThanOrEqual(1)
      expect(before.navHeight).toBeLessThanOrEqual(85)
      expect(Math.abs(before.top)).toBeLessThanOrEqual(1)
      expect(Math.abs(before.bottom - before.viewportHeight)).toBeLessThanOrEqual(1)
      expect(Math.abs(before.contentTop - before.headerBottom)).toBeLessThanOrEqual(1)
      expect(Math.abs(before.contentBottom - before.navTop)).toBeLessThanOrEqual(1)
      await dashboard.evaluate(element => { element.scrollTop = element.scrollHeight })
      await expect.poll(async () => (await geometry()).scrollTop).toBeGreaterThan(50)
      const after = await geometry()
      expect(after.documentScroll).toBe(0)
      expect(after.documentScrollX).toBe(0)
      expect(after.outOfBounds).toEqual([])
      expect(Math.abs(after.top - before.top)).toBeLessThanOrEqual(1)
      expect(Math.abs(after.bottom - before.bottom)).toBeLessThanOrEqual(1)
      await expect(more).toBeInViewport({ ratio: 1 })
      await dashboard.evaluate(element => { element.scrollTop = 0 })
      await expect.poll(async () => (await geometry()).scrollTop).toBe(0)
      await more.click()
      const menu = page.getByTestId('mobile-more-dialog')
      await expect(menu).toBeVisible()
      await expect(menu.locator('button').filter({ hasText: /^\s*[x×]\s*$/i })).toHaveCount(0)
      await menu.getByRole('button', { name: 'OK', exact: true }).click()
      await expect(menu).toHaveCount(0)
    })
  }
})
