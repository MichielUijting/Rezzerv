import { expect, test } from '@playwright/test'

async function mockStorePage(page) {
  await page.route('**/api/**', route => {
    const path = new URL(route.request().url()).pathname
    const responses = {
      '/api/session': {
        authenticated: true, user: { id: 'progress-admin', email: 'progress@example.test' },
        user_id: 'progress-admin', email: 'progress@example.test', context_type: 'regular',
        active_household_id: 'progress-household', active_household_name: 'Test huishouden',
        role: 'admin', display_role: 'admin', household_role: 'household.admin',
        permissions: { 'household_settings.manage': true },
        supported_permissions: ['household_settings.manage'], is_viewer: false,
        is_platform_superuser: false, is_frontteam: false,
      },
      '/api/session/households': { items: [], can_switch_households: false },
      '/api/household': { id: 'progress-household', name: 'Test huishouden' },
      '/api/store-providers': [{ code: 'ah', name: 'Albert Heijn' }, { code: 'jumbo', name: 'Jumbo' }],
      '/api/store-connections': [],
      '/api/receipts/retailers/ah/status': { connected: true },
      '/api/receipts/retailers/lidl/import-window': { from_date: '2026-10-01', to_date: '2026-10-31', can_manage: true },
      '/api/receipts/retailers/last-updated': {
        dates: { jumbo: '2026-10-19', lidl: '2026-10-21' },
        sync_dates: { jumbo: '2026-10-23', lidl: '2026-10-23' },
      },
      '/api/maintenance/status': { state: 'normal' },
    }
    return route.fulfill({ json: responses[path] ?? {} })
  })
}

async function receiptPanelGeometry(page, provider) {
  return page.evaluate(store => {
    const root = document.querySelector(store === 'jumbo'
      ? '[data-testid="jumbo-receipt-poc"]'
      : '[data-testid="lidl-digital-receipts"]')
    if (!root) throw new Error('Receipt panel not mounted')
    const base = root.getBoundingClientRect()
    const box = (selector) => {
      const element = root.querySelector(selector)
      if (!element) throw new Error('Missing matching panel element: ' + selector)
      const rect = element.getBoundingClientRect()
      return [rect.x - base.x, rect.y - base.y, rect.width, rect.height]
        .map(value => Math.round(value))
    }
    return {
      panel: [Math.round(base.width), Math.round(base.height)],
      heading: box('h3'),
      description: box('p:last-child'),
      from: box('input[data-testid$="-from-date"]'),
      to: box('input[data-testid$="-to-date"]'),
      actions: box('[data-testid="retailer-receipt-action-row"]'),
      open: box(store === 'jumbo' ? '[data-testid="jumbo-poc-open"]' : '[data-testid="lidl-web-open-history"]'),
      help: box(store === 'jumbo' ? '[data-testid="jumbo-help-open"]' : '[data-testid="lidl-help-open"]'),
    }
  }, provider)
}

const payload = {
  version: 14, ok: true, source_origin: 'https://www.jumbo.com', total_results: 2,
  details: [1, 2].map(n => ({
    transactionId: `TEST:receipt-${n}.json`, purchaseEndOn: '2026-10-19 13:24:35', storeName: 'Jumbo Test',
    parsed: { items: [{ name: 'KOFFIE', quantity: 1, unitPrice: 2, price: 2 }], deposits: [], total: 2 },
  })),
}
const previewUrl = '/instellingen/winkelkoppelingen#jumbo-poc-v14=' + encodeURIComponent(JSON.stringify(payload))

const manualPeriod = { from_date: '2026-10-19', to_date: '2026-10-31' }
const runId = '00000000-0000-4000-8000-000000000099'

async function openBoundJumboPreview(page) {
  // Mock only the retailer tab. Exercise the actual opener handshake and
  // backend-session verification rather than injecting an old URL fragment.
  await page.addInitScript(({ payload, manualPeriod }) => {
    window.open = () => {
      const relay = data => {
        const event = new Event('message')
        Object.defineProperties(event, {
          origin: { value: 'https://www.jumbo.com' },
          source: { value: tab },
          data: { value: data },
        })
        window.dispatchEvent(event)
      }
      const tab = {
        closed: false,
        location: { replace() {} },
        close() { this.closed = true },
        postMessage(message) {
          if (message.type !== 'inhuis:jumbo-script' || !message.script) return
          queueMicrotask(() => relay({ ...payload, date_range: manualPeriod,
            type: 'inhuis:jumbo-preview', request_id: message.request_id }))
        },
      }
      window.__jumboTestHandshake = () => relay({
        type: 'inhuis:jumbo-handshake', bookmarklet_version: 14,
        request_id: 'test-jumbo-request-0001',
      })
      return tab
    }
  }, { payload, manualPeriod })
  await page.route('**/api/receipts/retailers/jumbo/history/begin', route => {
    expect(route.request().headers()['x-inhuis-expected-user']).toBe('progress-admin')
    expect(route.request().headers()['x-inhuis-expected-household']).toBe('progress-household')
    expect(route.request().postDataJSON()).toEqual(manualPeriod)
    return route.fulfill({ json: { ...manualPeriod, run_id: runId } })
  })
  await page.route('**/api/receipts/retailers/jumbo/history/complete', route => {
    expect(route.request().postDataJSON().run_id).toBe(runId)
    return route.fulfill({ json: { scan_complete: true, staged_receipts: 2 } })
  })
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-jumbo').click()
  await page.getByTestId('jumbo-from-date').fill(manualPeriod.from_date)
  await page.getByTestId('jumbo-to-date').fill(manualPeriod.to_date)
  await page.getByTestId('jumbo-poc-open').click()
  await page.evaluate(() => window.__jumboTestHandshake())
  await expect(page.getByTestId('jumbo-poc-result')).toBeVisible()
}

test('Jumbo refuses unbound legacy receipt results without staging', async ({ page }) => {
  await mockStorePage(page)
  let writes = 0
  await page.route('**/api/receipts/retailers/import-queue', route => {
    writes++
    return route.fulfill({ status: 500, json: {} })
  })
  await page.goto(previewUrl)
  await expect(page.getByTestId('jumbo-confirm-import')).toHaveCount(0)
  await expect(page.getByTestId('jumbo-poc-progress')).toContainText('nieuwe Inhuis-favoriet')
  expect(writes).toBe(0)
})


for (const width of [1280, 390]) {
  test(`Jumbo confirms durable receipt staging and actual processing at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await mockStorePage(page)
    let calls = 0
    let release
    let processed = false
    let progressReads = 0
    await page.route('**/api/receipts/retailers/personal-history/progress?provider=jumbo', route => {
      progressReads++
      return route.fulfill({ json: {
        run_id: runId, scan_complete: true, total: 2, processed: processed ? 2 : 1,
        queue_completed: processed, review_required: 0, auto_import_enabled: true,
        maintenance_paused: false,
      } })
    })
    await page.route('**/api/receipts/retailers/import-queue', async route => {
      calls += 1
      expect(route.request().postDataJSON()).toHaveLength(2)
      expect(route.request().headers()['x-inhuis-expected-user']).toBe('progress-admin')
      expect(route.request().headers()['x-inhuis-expected-household']).toBe('progress-household')
      expect(route.request().headers()['x-inhuis-retailer-run']).toBe(runId)
      await new Promise(resolve => { release = resolve })
      await route.fulfill({ json: {
        received: 2, import_completed: false,
        items: [1, 2].map(n => ({ queue_id: `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`, status: 'pending' })),
      } })
    })
    await openBoundJumboPreview(page)
    const preview = page.getByTestId('jumbo-poc-result')
    await expect(preview).toBeVisible()
    expect(calls).toBe(0)
    await expect(preview).not.toContainText('TEST:receipt')
    await expect(page.getByTestId('jumbo-bookmarklet-dialog')).toHaveCount(0)
    await page.getByTestId('jumbo-confirm-import').click()
    const status = page.getByTestId('jumbo-poc-progress')
    await expect(status).toHaveAttribute('role', 'status')
    await expect(status).toContainText('Bonnen controleren')
    const pendingProgress = status.getByRole('progressbar')
    await expect(pendingProgress).toHaveCount(1)
    await expect(pendingProgress).toBeVisible()
    await expect(pendingProgress.locator('xpath=self::progress[not(@value)]')).toHaveCount(1)
    await expect(status.locator('[data-testid$="-counter"]')).toHaveCount(0)
    await expect(page.getByTestId('jumbo-confirm-import')).toBeDisabled()
    await expect.poll(() => typeof release).toBe('function')
    release()
    await expect(status).toContainText('Bonnen verwerken')
    await expect(status).toContainText('1 van 2 bonnen verwerkt')
    await expect(status).not.toContainText('Afgerond')
    await expect(status).not.toContainText('onderhoud')
    await expect(page.getByTestId('historical-import-progress')).not.toBeVisible()
    await expect(preview).toHaveCount(0)
    expect(calls).toBe(1)
    processed = true
    await expect(status).toHaveCount(0)
    await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('2 van 2 bonnen verwerkt in Kassa. Je kunt verder.')
    await expect(page.getByTestId('jumbo-receipt-poc')).toHaveCount(0)
    await expect(page.getByTestId('historical-import-progress')).toBeVisible()
    expect(progressReads).toBeGreaterThanOrEqual(2)
    expect(calls).toBe(1)
  })
}

test('Jumbo rejects an unconfirmed atomic batch without claiming partial processing', async ({ page }) => {
  await mockStorePage(page)
  let calls = 0
  await page.route('**/api/receipts/retailers/import-queue', route => {
    calls += 1
    return route.fulfill({ status: 503, json: { detail: 'Testverbinding onderbroken' } })
  })
  await openBoundJumboPreview(page)
  await page.getByTestId('jumbo-confirm-import').click()
  const status = page.getByTestId('jumbo-poc-progress')
  await expect(status).toContainText('Mislukt')
  await expect(status).not.toContainText('veilig ontvangen')
  await expect(status.getByRole('progressbar')).toHaveCount(0)
  await expect(page.getByTestId('jumbo-poc-result')).toBeVisible()
  await expect(page.getByTestId('jumbo-confirm-import')).toBeEnabled()
  expect(calls).toBe(1)
})

test('AH shows waiting status without an invented progress total', async ({ page }) => {
  await mockStorePage(page)
  let release
  await page.route('**/api/receipts/retailers/ah/sync', async route => {
    await new Promise(resolve => { release = resolve })
    await route.fulfill({ json: { receipts_found: 3, receipts_processed: 2, receipts_skipped_known: 1, receipts_failed: 0 } })
  })
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-ah').click()
  await page.getByTestId('ah-sync-receipts').click()
  const status = page.getByTestId('ah-sync-progress')
  await expect(status).toContainText('Bonnen ophalen')
  const pendingProgress = status.getByRole('progressbar')
  await expect(pendingProgress).toHaveCount(1)
  await expect(pendingProgress).toBeVisible()
  await expect(pendingProgress.locator('xpath=self::progress[not(@value)]')).toHaveCount(1)
  await expect(status.locator('[data-testid$="-counter"]')).toHaveCount(0)
  await expect(page.getByTestId('ah-sync-progress-counter')).toHaveCount(0)
  await expect.poll(() => typeof release).toBe('function')
  release()
  await expect(status).toHaveCount(0)
  await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('AH-synchronisatie afgerond')
  await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('2 nieuw verwerkt · 1 al bekend · 0 mislukt')
})

const lidlTestPeriod = { from_date: '2026-10-21', to_date: '2026-10-31' }
const lidlTestRunId = '00000000-0000-4000-8000-000000000098'

for (const receiptId of ['123456789012', 'TEST:LIDL']) {
  test(`Lidl shows rejection immediately for ${receiptId}`, async ({ page }) => {
    await mockStorePage(page)
    let begins = 0
    let writes = 0
    let completions = 0
    await page.route('**/api/receipts/retailers/lidl/import-window', route =>
      route.fulfill({ json: { ...lidlTestPeriod,
        configured_from_date: lidlTestPeriod.from_date,
        configured_to_date: lidlTestPeriod.to_date, can_manage: true, personal_import: true,
      } }))
    await page.route('**/api/receipts/retailers/lidl/history/begin', route => {
      begins++
      const headers = route.request().headers()
      expect(headers['x-inhuis-expected-user']).toBe('progress-admin')
      expect(headers['x-inhuis-expected-household']).toBe('progress-household')
      expect(route.request().postDataJSON()).toEqual(lidlTestPeriod)
      return route.fulfill({ json: { ...lidlTestPeriod, run_id: lidlTestRunId } })
    })
    await page.route('**/api/receipts/retailers/import-queue', route => {
      writes++
      const headers = route.request().headers()
      expect(headers['x-inhuis-expected-user']).toBe('progress-admin')
      expect(headers['x-inhuis-expected-household']).toBe('progress-household')
      expect(headers['x-inhuis-retailer-run']).toBe(lidlTestRunId)
      expect(route.request().postDataJSON()).toEqual([
        expect.objectContaining({ provider: 'lidl', external_receipt_id: receiptId }),
      ])
      // A numeric identifier is not enough to prove a valid complete receipt.
      // Preserve the original test's unknown-ACK rejection scenario.
      return route.fulfill({ json: {} })
    })
    await page.route('**/api/receipts/retailers/lidl/history/complete', route => {
      completions++
      return route.fulfill({ status: 500, json: {} })
    })
    await page.addInitScript(() => {
      window.__lidlTestMessages = []
      window.__lidlTestLaunched = null
      window.open = () => {
        const tab = {
          closed: false,
          location: { replace(url) { window.__lidlTestLaunched = url } },
          close() { this.closed = true },
          postMessage(message) { window.__lidlTestMessages.push(message) },
        }
        // Keep the same source identity as the tab opened by Inhuis.
        window.__lidlTestRelay = data => {
          const event = new Event('message')
          Object.defineProperties(event, {
            origin: { value: 'https://www.lidl.nl' },
            source: { value: tab },
            data: { value: data },
          })
          window.dispatchEvent(event)
        }
        return tab
      }
    })
    await page.goto('/instellingen/winkelkoppelingen')
    await page.getByTestId('receipt-connection-action-lidl').click()
    await expect(page.getByTestId('lidl-digital-receipts')).toBeVisible()

    // An unsolicited handshake is not a personal import and must be ignored.
    await page.evaluate(() => window.dispatchEvent(new MessageEvent('message', {
      origin: 'https://www.lidl.nl', source: window,
      data: { type: 'inhuis:lidl-handshake', bookmarklet_version: 2 },
    })))
    await expect(page.getByTestId('lidl-web-progress')).toHaveCount(0)
    expect(begins).toBe(0)
    expect(writes).toBe(0)

    await expect(page.getByTestId('lidl-from-date')).toHaveValue(lidlTestPeriod.from_date)
    await expect(page.getByTestId('lidl-to-date')).toHaveValue(lidlTestPeriod.to_date)
    await page.getByTestId('lidl-web-open-history').click()
    await expect.poll(() => page.evaluate(() => window.__lidlTestLaunched)).toContain('www.lidl.nl')
    await page.evaluate(() => window.__lidlTestRelay({
      type: 'inhuis:lidl-handshake', bookmarklet_version: 2,
    }))
    await expect.poll(() => page.evaluate(() =>
      window.__lidlTestMessages.some(message => message.type === 'inhuis:lidl-script' && Boolean(message.script)),
    )).toBe(true)
    const status = page.getByTestId('lidl-web-progress')
    await expect(status).toContainText('Bonnen ophalen')
    expect(begins).toBe(1)

    await page.evaluate(id => window.__lidlTestRelay({
      type: 'inhuis:lidl-receipt', receipt: {
        id, products: [{ name: 'KOFFIE', quantity: 1, price: 2 }],
      },
    }), receiptId)
    await expect(status).toContainText('Mislukt')
    await expect(status).toContainText('0 veilig ontvangen · 1 mislukt')
    await expect(status.getByRole('progressbar')).toHaveCount(0)
    const ack = await page.evaluate(() =>
      window.__lidlTestMessages.find(message => message.type === 'inhuis:lidl-ack'))
    expect(ack).toMatchObject({ receipt_id: receiptId, ok: false })
    expect(writes).toBe(receiptId === 'TEST:LIDL' ? 0 : 1)
    expect(completions).toBe(0)
  })
}

// Check the approved responsive arrangement, independently of native anchor/button
// font metrics: stacked full-width actions on mobile; one shared row on desktop.
async function expectRetailerActions(page, open, help, width) {
  await page.mouse.move(0, 0)
  const boxes = await page.getByTestId('retailer-receipt-action-row').evaluate(row => {
    return [...row.children].map(element => {
      const rect = element.getBoundingClientRect()
      return { x: rect.x, y: rect.y, right: rect.right, bottom: rect.bottom, width: rect.width }
    })
  })
  const [first, second] = boxes
  if (width <= 720) {
    expect(second.y).toBeGreaterThanOrEqual(first.bottom)
    expect(Math.abs(first.x - second.x)).toBeLessThan(2)
    expect(Math.abs(first.width - second.width)).toBeLessThan(2)
  } else {
    expect(second.x).toBeGreaterThanOrEqual(first.right)
    expect(Math.min(first.bottom, second.bottom) - Math.max(first.y, second.y)).toBeGreaterThan(0)
  }
  await expect(open).toBeVisible()
  await expect(help).toBeVisible()
}

for (const width of [1280, 896, 390]) {
  test(`Digital receipt setup is visible first with honest capabilities at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await mockStorePage(page)
    await page.goto('/instellingen/winkelkoppelingen')
    const overview = page.getByTestId('receipt-connections-overview-table')
    await expect(overview).toBeVisible()
    await expect(page.getByTestId('receipt-connection-summary')).toHaveCount(0)
    await expect(overview.locator('thead th')).toHaveText(['Winkel', 'Status', 'Laatst bijgewerkt'])
    await expect(page.getByTestId('receipt-connection-updated-ah')).not.toBeEmpty()
    await expect(page.getByTestId('receipt-connection-updated-jumbo')).toHaveText('23-10-2026')
    await expect(page.getByTestId('receipt-connection-updated-lidl')).toHaveText('23-10-2026')
    await expect(page.getByTestId('receipt-connection-action-ah')).toHaveText('Bekijken')
    await expect(page.getByTestId('receipt-connection-action-jumbo')).toHaveText('Bonnen ophalen')
    await expect(page.getByTestId('receipt-connection-action-lidl')).toHaveText('Bonnen ophalen')
    await expect(page.getByTestId('receipt-connection-status-aldi')).toContainText('Geen koppeling mogelijk')
    await expect(page.getByTestId('receipt-connection-status-plus')).toContainText('Geen koppeling mogelijk')
    await expect(page.getByTestId('loyalty-connections-settings')).toHaveCount(0)
    await expect(page.getByTestId('jumbo-receipt-poc')).toHaveCount(0)
    await expect(page.getByTestId('ah-digital-receipts')).toHaveCount(0)
    for (const code of ['aldi', 'plus']) {
      await expect(page.getByTestId('receipt-connection-action-' + code)).toHaveCount(0)
      const unavailable = page.getByTestId('receipt-connection-unavailable-' + code)
      await expect(unavailable).toHaveText('Geen koppeling mogelijk')
      await expect(unavailable).toHaveAttribute('title', /geen digitale kassabonnen aan via haar website of klantenpas/)
      await expect(unavailable.locator('button')).toHaveCount(0)
      await expect(unavailable).toHaveCSS('color', /^rgb/)
    }
    await expect(page.getByTestId('aldi-digital-unavailable')).toHaveCount(0)
    const overviewCard = overview.locator('xpath=ancestor::*[contains(@class, "rz-card")][1]')
    const beforeClick = await overviewCard.boundingBox()
    await page.getByTestId('receipt-connection-action-jumbo').click()
    const jumbo = page.getByTestId('jumbo-receipt-poc')
    await expect(jumbo).toBeVisible()
    await expect(page.getByTestId('jumbo-from-date')).toHaveValue('2026-10-19')
    const detailsCard = jumbo.locator('xpath=ancestor::*[contains(@class, "rz-card")][1]')
    const afterClick = await overviewCard.boundingBox()
    const details = await detailsCard.boundingBox()
    expect(Math.abs(beforeClick.width - afterClick.width)).toBeLessThan(2)
    expect(Math.abs(beforeClick.width - details.width)).toBeLessThan(2)
    const jumboGeometry = await receiptPanelGeometry(page, 'jumbo')

    const openJumbo = page.getByTestId('jumbo-poc-open')
    const firstTime = page.getByTestId('jumbo-help-open')
    await expectRetailerActions(page, openJumbo, firstTime, width)
    await firstTime.click()
    const dialog = page.getByTestId('jumbo-bookmarklet-dialog')
    await expect(dialog).toBeVisible()
    await expect(dialog).toHaveAttribute('aria-modal', 'true')
    await expect(page.getByTestId('jumbo-poc-bookmarklet')).toHaveAttribute('draggable', 'true')
    await expect(page.getByTestId('jumbo-poc-bookmarklet')).toHaveAttribute('href', /^javascript:/)
    await page.keyboard.press('Escape')
    await expect(dialog).toBeVisible()
    await page.mouse.click(5, 5)
    await expect(dialog).toBeVisible()
    await page.getByTestId('jumbo-help-ok').click()
    await expect(dialog).toHaveCount(0)
    await page.getByTestId('receipt-connection-action-lidl').click()
    await expect(page.getByTestId('lidl-digital-receipts')).toBeVisible()
    await expect(page.getByTestId('lidl-from-date')).toHaveValue('2026-10-21')
    await expect(page.getByTestId('lidl-to-date')).not.toHaveValue('')
    const lidlCard = page.getByTestId('lidl-digital-receipts').locator('xpath=ancestor::*[contains(@class, "rz-card")][1]')
    const lidlDimensions = await lidlCard.boundingBox()
    expect(Math.abs(beforeClick.width - lidlDimensions.width)).toBeLessThan(2)
    const lidlGeometry = await receiptPanelGeometry(page, 'lidl')
    expect(lidlGeometry).toEqual(jumboGeometry)

    await expectRetailerActions(page, page.getByTestId('lidl-web-open-history'), page.getByTestId('lidl-help-open'), width)
    await page.getByTestId('lidl-help-open').click()
    const lidlDialog = page.getByTestId('lidl-bookmarklet-dialog')
    await expect(lidlDialog).toBeVisible()
    await expect(lidlDialog).toHaveAttribute('aria-modal', 'true')
    await expect(page.getByTestId('lidl-web-bookmarklet')).toHaveAttribute('draggable', 'true')
    await expect(page.getByTestId('lidl-web-bookmarklet')).toHaveAttribute('href', /^javascript:/)
    await page.keyboard.press('Escape')
    await expect(lidlDialog).toBeVisible()
    await page.mouse.click(5, 5)
    await expect(lidlDialog).toBeVisible()
    await page.getByTestId('lidl-help-ok').click()
    await expect(lidlDialog).toHaveCount(0)
    await page.getByTestId('receipt-connection-action-ah').click()
    await expect(page.getByTestId('ah-digital-receipts')).toBeVisible()
    await expect(page.getByTestId('jumbo-receipt-poc')).toHaveCount(0)
  })
}

for (const width of [390, 500, 896, 1280]) {
  test(`Winkelpanelen hebben reguliere verticale tussenruimte bij ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await mockStorePage(page)
    await page.goto('/instellingen/winkelkoppelingen')
    const mobile = width <= 720
    for (const [provider, panelId] of [
      ['jumbo', 'jumbo-receipt-poc'],
      ['lidl', 'lidl-digital-receipts'],
      ['ah', 'ah-digital-receipts'],
      ['picnic', 'picnic-account-research'],
    ]) {
      await page.getByTestId('receipt-connection-action-' + provider).click()
      const panel = page.getByTestId(panelId)
      await expect(panel).toBeVisible()
      const layout = await panel.evaluate(element => {
        const computed = window.getComputedStyle(element)
        const firstText = element.querySelector('p')
        const dateRow = element.querySelector('input[type="date"]')?.closest(
          '[data-testid="lidl-import-window"], [data-testid="retailer-receipt-date-range"]',
        )
        const dateLabel = element.querySelector('.rz-input-field')
        return {
          gap: computed.rowGap,
          textMargin: firstText ? window.getComputedStyle(firstText).marginTop : null,
          dateGap: dateRow ? window.getComputedStyle(dateRow).rowGap : null,
          labelGap: dateLabel ? window.getComputedStyle(dateLabel).rowGap : null,
        }
      })
      expect(layout.gap).toBe('12px')
      if (provider === 'jumbo' || provider === 'lidl') {
        expect(layout.textMargin).toBe('6px')
        expect(layout.labelGap).toBe('6px')
        expect(layout.dateGap).toBe('12px')
      } else if (provider === 'ah') {
        expect(layout.textMargin).toBe('6px')
      }
    }
  })
}

test('Lidl automatically saves changed dates before opening browser and keeps one user action', async ({ page }) => {
  await mockStorePage(page)
  let releaseSave
  let requestedPeriod = null
  await page.route('**/api/receipts/retailers/lidl/import-window', async route => {
    if (route.request().method() === 'PUT') {
      requestedPeriod = route.request().postDataJSON()
      await new Promise(resolve => { releaseSave = resolve })
      return route.fulfill({ json: {
        from_date: '2026-10-21', to_date: '2026-10-31',
        configured_from_date: '2026-10-21', configured_to_date: null,
        can_manage: true,
      } })
    }
    return route.fulfill({ json: {
      from_date: '2026-10-01', to_date: '2026-10-31',
      configured_from_date: null, configured_to_date: null,
      can_manage: true,
    } })
  })
  await page.addInitScript(() => {
    window.__lidlPopupCalls = []
    window.__lidlLaunched = null
    window.__lidlClosed = false
    window.open = (...args) => {
      window.__lidlPopupCalls.push(args)
      return {
        closed: false,
        location: { replace: url => { window.__lidlLaunched = url } },
        close() { this.closed = true; window.__lidlClosed = true },
      }
    }
  })
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-lidl').click()
  await expect(page.getByTestId('lidl-from-date')).toHaveValue('2026-10-21')
  await expect(page.getByTestId('lidl-period-unsaved')).toHaveCount(0)
  await expect(page.getByTestId('lidl-save-period')).toHaveCount(0)
  await expect(page.getByTestId('lidl-reset-period')).toHaveCount(0)
  const open = page.getByTestId('lidl-web-open-history')
  await expect(open).toBeEnabled()
  await open.click()
  await expect(open).toBeDisabled()
  await expect.poll(() => requestedPeriod).toEqual({ from_date: '2026-10-21', to_date: null })
  const beforeSave = await page.evaluate(() => ({
    tabs: window.__lidlPopupCalls, launched: window.__lidlLaunched,
  }))
  expect(beforeSave.tabs).toEqual([['about:blank', '_blank']])
  expect(beforeSave.launched).toBe(null)
  expect(typeof releaseSave).toBe('function')
  releaseSave()
  await expect.poll(() => page.evaluate(() => window.__lidlLaunched)).toContain('www.lidl.nl')
  await expect(open).toBeEnabled()
  expect(await page.evaluate(() => window.__lidlClosed)).toBe(false)
})

test('Lidl does not open retailer or leave stale dates after failed automatic period save', async ({ page }) => {
  await mockStorePage(page)
  let updates = 0
  await page.route('**/api/receipts/retailers/lidl/import-window', route => {
    if (route.request().method() === 'PUT') {
      updates++
      return route.fulfill({ status: 503, json: { detail: 'Opslaan tijdelijk niet beschikbaar.' } })
    }
    return route.fulfill({ json: { from_date: '2026-10-01', to_date: '2026-10-31', can_manage: true } })
  })
  await page.addInitScript(() => {
    window.__lidlOpened = null
    window.__lidlPopupClosed = false
    window.open = () => ({
      closed: false,
      location: { replace: url => { window.__lidlOpened = url } },
      close() { this.closed = true; window.__lidlPopupClosed = true },
    })
  })
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-lidl').click()
  await page.getByTestId('lidl-web-open-history').click()
  await expect.poll(() => updates).toBe(1)
  await expect.poll(() => page.evaluate(() => window.__lidlPopupClosed)).toBe(true)
  expect(await page.evaluate(() => window.__lidlOpened)).toBe(null)
  await expect(page.getByTestId('lidl-from-date')).toHaveValue('2026-10-21')
  await expect(page.getByTestId('lidl-web-open-history')).toBeEnabled()
})

test('Lidl avoids unnecessary saves when date window already matches', async ({ page }) => {
  await mockStorePage(page)
  let updates = 0
  await page.route('**/api/receipts/retailers/lidl/import-window', route => {
    if (route.request().method() === 'PUT') {
      updates++
      return route.fulfill({ status: 500, json: {} })
    }
    return route.fulfill({ json: {
      from_date: '2026-10-21', to_date: '2026-10-31',
      configured_from_date: '2026-10-21', configured_to_date: null,
      can_manage: true,
    } })
  })
  await page.addInitScript(() => {
    window.__lidlOpened = null
    window.open = () => ({
      closed: false,
      location: { replace: url => { window.__lidlOpened = url } },
      close() { this.closed = true },
    })
  })
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-lidl').click()
  await page.getByTestId('lidl-web-open-history').click()
  await expect.poll(() => page.evaluate(() => window.__lidlOpened)).toContain('www.lidl.nl')
  expect(updates).toBe(0)
})

test('Lidl cannot bypass household period permissions or blocked browser popups', async ({ page }) => {
  await mockStorePage(page)
  let updates = 0
  await page.route('**/api/receipts/retailers/lidl/import-window', route => {
    if (route.request().method() === 'PUT') {
      updates++
      return route.fulfill({ status: 403, json: {} })
    }
    return route.fulfill({ json: {
      from_date: '2026-10-01', to_date: '2026-10-31', can_manage: false,
    } })
  })
  await page.addInitScript(() => {
    window.__lidlAttemptedPopup = 0
    window.open = () => { window.__lidlAttemptedPopup++; return null }
  })
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-lidl').click()
  await page.getByTestId('lidl-web-open-history').click()
  expect(updates).toBe(0)
  expect(await page.evaluate(() => window.__lidlAttemptedPopup)).toBe(0)
})

test('Lidl refuses to save a changed period when popup permission is blocked', async ({ page }) => {
  await mockStorePage(page)
  let saves = 0
  await page.route('**/api/receipts/retailers/lidl/import-window', route => {
    if (route.request().method() === 'PUT') {
      saves++
      return route.fulfill({ status: 500, json: {} })
    }
    return route.fulfill({ json: {
      from_date: '2026-10-01', to_date: '2026-10-31', can_manage: true,
    } })
  })
  await page.addInitScript(() => {
    window.__lidlPopupBlocked = true
    window.open = () => null
  })
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-lidl').click()
  await page.getByTestId('lidl-web-open-history').click()
  expect(saves).toBe(0)
  await expect(page.getByTestId('lidl-web-open-history')).toBeEnabled()
})

for (const width of [390, 500, 896]) {
  test(`Winkelkoppelingen is a compact mobile row table at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 })
    await mockStorePage(page)
    await page.goto('/instellingen/winkelkoppelingen')
    const table = page.getByTestId('receipt-connections-overview-table')
    const items = table.locator('tbody tr')
    await expect(items).toHaveCount(6)
    const mobileHeader = page.getByTestId('receipt-connection-mobile-heading')
    if (width <= 720) {
      await expect(mobileHeader).toBeVisible()
      await expect(mobileHeader.locator('span')).toHaveText(['Winkel', 'Status', 'Laatst bijgewerkt'])
      const metrics = await table.evaluate(element => {
        const rowElements = [...element.querySelectorAll('tbody tr')]
        return {
          rowDisplays: rowElements.map(row => getComputedStyle(row).display),
          maxHeight: Math.max(...rowElements.map(row => row.getBoundingClientRect().height)),
          firstLabel: getComputedStyle(element.querySelector('tbody td'), '::before').content,
          scrollWidth: element.scrollWidth,
          width: element.clientWidth,
        }
      })
      expect(metrics.rowDisplays.every(display => display === 'grid')).toBe(true)
      for (const code of ['ah', 'jumbo', 'lidl']) {
        const action = page.getByTestId('receipt-connection-action-' + code)
        await expect(action.locator('xpath=ancestor::td[1]')).toHaveCSS('grid-column-start', '2')
      }
      expect(metrics.maxHeight).toBeLessThan(80)
      expect(metrics.firstLabel).toBe('none')
      expect(metrics.scrollWidth).toBeLessThanOrEqual(metrics.width + 2)
    } else {
      await expect(mobileHeader).toHaveCount(0)
      await expect(table.locator('thead th')).toHaveText(['Winkel', 'Status', 'Laatst bijgewerkt'])
      await expect(items.first()).toHaveCSS('display', 'table-row')
    }
    await expect(page.getByTestId('receipt-connection-unavailable-aldi')).toHaveText('Geen koppeling mogelijk')
    await expect(page.getByTestId('receipt-connection-unavailable-plus')).toHaveText('Geen koppeling mogelijk')
    await page.getByTestId('receipt-connection-action-jumbo').click()
    await expect(page.getByTestId('jumbo-receipt-poc')).toBeVisible()
  })
}


// Only mock the outer native shell transport. The actual Inhuis adapter must
// establish its own channel, nonce and authenticated user/household binding.
// Browser CI on a non-loopback HTTP host may not expose crypto.randomUUID;
// provide that test capability without changing the production adapter.
async function installAutomaticOnboardingBridge(page) {
  await page.addInitScript(() => {
    window.__onboardingNativeCommands = []
    window.__onboardingManualPopups = 0
    window.open = () => { window.__onboardingManualPopups++; return null }
    if (typeof window.crypto.randomUUID !== 'function') {
      let counter = 0
      Object.defineProperty(window.crypto, 'randomUUID', {
        configurable: true,
        value: () => '00000000-0000-4000-8000-' + String(++counter).padStart(12, '0'),
      })
    }
    window.__inhuisNativeShell = {
      version: 1, channel: '00000000-0000-4000-8000-000000000001',
    }
    window.mobileApp = {
      postMessage: message => { window.__onboardingNativeCommands.push(message.detail) },
    }
  })
}

async function nativeOnboardingStarts(page) {
  return page.evaluate(() => (window.__onboardingNativeCommands || [])
    .filter(command => /-start$/.test(command.kind)))
}

async function expectAutomaticOnboardingStart(page, provider) {
  await expect.poll(async () => (await nativeOnboardingStarts(page)).map(command => command.kind))
    .toEqual(['inhuis-native-' + provider + '-start'])
  const [command] = await nativeOnboardingStarts(page)
  expect(command.binding).toEqual({ userId: 'progress-admin', householdId: 'progress-household' })
  expect(command.channel).toBe('00000000-0000-4000-8000-000000000001')
  expect(command.nonce).toMatch(/^[0-9a-f-]{36}$/i)
  expect(await page.evaluate(() => window.__onboardingManualPopups)).toBe(0)
}


test('Native regular Lidl returns to the top and publishes success only after confirmed processing', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await mockStorePage(page)
  await installAutomaticOnboardingBridge(page)
  const queueId = '00000000-0000-4000-8000-000000000123'
  let completed = false
  let confirmations = 0
  await page.route('**/api/receipts/retailers/lidl/history/begin', route =>
    route.fulfill({ json: { ...lidlTestPeriod, run_id: lidlTestRunId } }))
  await page.route('**/api/receipts/retailers/import-queue', route =>
    route.fulfill({ json: { received: 1, import_completed: false,
      items: [{ queue_id: queueId, status: 'pending' }] } }))
  await page.route('**/api/receipts/retailers/lidl/history/complete', route => {
    confirmations++
    expect(route.request().postDataJSON().queue_ids).toEqual([queueId])
    return route.fulfill({ json: { scan_complete: true, staged_receipts: 1 } })
  })
  await page.route('**/api/receipts/retailers/personal-history/progress?provider=lidl', route =>
    route.fulfill({ json: { run_id: lidlTestRunId, scan_complete: true, total: 1, processed: 1,
      queue_completed: completed, review_required: 0, auto_import_enabled: true } }))
  await page.goto('/instellingen/winkelkoppelingen')
  await page.getByTestId('receipt-connection-action-lidl').click()
  await page.getByTestId('lidl-web-open-history').click()
  await expectAutomaticOnboardingStart(page, 'lidl')
  const [command] = await nativeOnboardingStarts(page)
  const requestId = '00000000-0000-4000-8000-000000000124'
  const relay = data => page.evaluate(({ command, requestId, data }) => {
    window.dispatchEvent(new CustomEvent('inhuis-native-lidl-event', {
      detail: { channel: command.channel, nonce: command.nonce, kind: 'inhuis-native-lidl-relay',
        data: { ...data, request_id: requestId } },
    }))
  }, { command, requestId, data })
  // Guarantee a tall mobile page, just like an extensive historical overview,
  // and reproduce a browser restoring the previous scroll position.
  await page.addStyleTag({ content: '[data-testid="store-connections-page"] { min-height: 1800px; }' })
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight))
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0)
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
  await relay({ type: 'inhuis:lidl-handshake', bookmarklet_version: 2 })
  await expect.poll(() => page.evaluate(() => window.__onboardingNativeCommands.some(command =>
    command.data?.type === 'inhuis:lidl-script'))).toBe(true)
  await expect(page.getByTestId('historical-import-progress')).not.toBeVisible()
  await expect(page.getByTestId('lidl-digital-receipts').getByRole('status')).toHaveCount(0)
  await relay({ type: 'inhuis:lidl-receipt', receipt: { id: '123456789012',
    products: [{ name: 'KOFFIE', quantity: 1, price: 2 }] } })
  await expect.poll(() => page.evaluate(() => window.__onboardingNativeCommands.some(command =>
    command.data?.type === 'inhuis:lidl-ack' && command.data.ok === true))).toBe(true)
  await relay({ type: 'inhuis:lidl-complete', mode: 'history', count: 1, ...lidlTestPeriod })
  const status = page.getByTestId('lidl-web-progress')
  await expect(status).toContainText('1 van 1 bonnen verwerkt in Kassa')
  await expect(status).toContainText('Bonnen verwerken')
  await expect(status).toContainText('Inhuis controleert nog de afronding.')
  await expect(page.getByTestId('app-feedback-success-overlay')).toHaveCount(0)
  // Even a full counter is not a completion proof; the backend must confirm it.
  await page.evaluate(() => Object.defineProperty(document, 'visibilityState', {
    configurable: true, value: 'hidden',
  }))
  completed = true
  await expect(status).toHaveCount(0)
  await expect(page.getByTestId('app-feedback-success-overlay')).toHaveCount(0)
  await page.evaluate(() => {
    delete document.visibilityState
    document.dispatchEvent(new Event('visibilitychange'))
  })
  await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('Lidl-bonnen verwerkt')
  await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('Je kunt verder.')
  await expect(page.getByTestId('lidl-digital-receipts')).toHaveCount(0)
  await expect(page.getByTestId('historical-import-progress')).toBeVisible()
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0)
  expect(confirmations).toBe(1)
})

test('Android onboarding AH callback advances to Jumbo and ignores stale Lidl handshake', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await mockStorePage(page)
  await installAutomaticOnboardingBridge(page)
  // A connected account alone is not evidence of imported history. The
  // server has already committed the personal full-history proof here.
  let proof = false
  let scans = 0
  await page.route('**/api/receipts/retailers/ah/status', route =>
    route.fulfill({ json: { connected: true, full_history_confirmed: proof,
      initial_history_proof: proof ? { status: 'success' } : null } }))
  await page.route('**/api/receipts/retailers/ah/sync', route => {
    expect(route.request().postDataJSON().full_history).toBe(true)
    scans++
    proof = true
    return route.fulfill({ json: { receipts_found: 4, receipts_processed: 4,
      receipts_skipped_known: 0, receipts_failed: 0, errors: [] } })
  })
  // The real server canonicalizes selections to AH, Jumbo, Lidl.
  let progress = { available: true, personal: true, pending: true,
    auto_import_enabled: true, selected: ['ah', 'jumbo', 'lidl'], results: {} }
  await page.route('**/api/receipts/retailers/personal-history/progress?provider=*', route =>
    route.fulfill({ json: { available: true, scan_complete: false } }))
  let staleLidlWrites = 0
  await page.route('**/api/receipts/retailers/lidl/history/begin', route => {
    staleLidlWrites++
    return route.fulfill({ status: 409, json: {} })
  })
  await page.route('**/api/onboarding/stores', route => route.fulfill({ json: progress }))
  await page.route('**/api/onboarding/stores/result', route => {
    const payload = route.request().postDataJSON()
    if (payload.provider === 'ah' && payload.result === 'success') expect(proof).toBe(true)
    progress = { ...progress, results: { ...progress.results, [payload.provider]: payload.result } }
    return route.fulfill({ json: progress })
  })
  await page.goto('/onboarding/winkels?ah=connected')
  await expect(page.getByTestId('onboarding-store-row-ah')).toHaveAttribute('data-result', 'success')
  expect(scans).toBe(1)
  await expectAutomaticOnboardingStart(page, 'jumbo')
  await expect(page.getByTestId('jumbo-poc-progress')).toContainText('Jumbo wordt geopend')
  await page.evaluate(() => window.dispatchEvent(new MessageEvent('message', {
    origin: 'https://www.lidl.nl', data: { type: 'inhuis:lidl-handshake' }, source: window,
  })))
  // A stale ordinary browser message cannot select Lidl, initiate a new run,
  // or replace the active, authenticated Jumbo transport.
  await expect(page.getByTestId('lidl-onboarding-progress')).toHaveCount(0)
  await expect(page.getByTestId('jumbo-poc-progress')).toBeVisible()
  await expectAutomaticOnboardingStart(page, 'jumbo')
  expect(staleLidlWrites).toBe(0)
  expect(progress.results).toEqual({ ah: 'success' })
  await expect(page.getByTestId('jumbo-receipt-poc')).toHaveCount(0)
  await expect(page.getByTestId('lidl-digital-receipts')).toHaveCount(0)
  await expect(page.getByTestId('jumbo-bookmarklet-dialog')).toHaveCount(0)
  await expect(page.getByTestId('lidl-bookmarklet-dialog')).toHaveCount(0)
  await expect(page.getByTestId('app-feedback-success-overlay')).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(391)
})
test('AH onboarding never confirms success without server history proof', async ({ page }) => {
  await mockStorePage(page)
  let progress = { available: true, personal: true, pending: true,
    selected: ['ah'], results: {}, auto_import_enabled: true }
  const results = []
  await page.route('**/api/onboarding/stores', route => route.fulfill({ json: progress }))
  await page.route('**/api/receipts/retailers/ah/status', route =>
    route.fulfill({ json: { connected: true, full_history_confirmed: false,
      initial_history_proof: null } }))
  await page.route('**/api/receipts/retailers/ah/sync', route =>
    route.fulfill({ json: { receipts_found: 4, receipts_processed: 4,
      receipts_skipped_known: 0, receipts_failed: 0, errors: [] } }))
  await page.route('**/api/onboarding/stores/result', route => {
    const payload = route.request().postDataJSON()
    results.push(payload.result)
    progress = { ...progress, results: { ah: payload.result } }
    return route.fulfill({ json: progress })
  })
  await page.goto('/onboarding/winkels?ah=connected')
  await expect(page.getByTestId('onboarding-store-row-ah')).toHaveAttribute('data-result', 'failed')
  expect(results).toEqual(['failed'])
  await expect(page).toHaveURL(/\/onboarding\/winkels(?:\?.*)?$/)
})


for (const automaticBridge of [true, false]) {
  test('Onboarding does not launch Lidl before selection acknowledgement (' +
    (automaticBridge ? 'automatic transport' : 'browser without transport') + ')', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await mockStorePage(page)
    if (automaticBridge) await installAutomaticOnboardingBridge(page)
    else await page.addInitScript(() => {
      window.__onboardingManualPopups = 0
      window.open = () => { window.__onboardingManualPopups++; return null }
    })
    let progress = { available: true, personal: true, pending: true,
      auto_import_enabled: true, selected: [], results: {} }
    await page.route('**/api/onboarding/stores', route => route.fulfill({ json: progress }))
    await page.route('**/api/receipts/retailers/personal-history/progress?provider=*', route =>
      route.fulfill({ json: { available: true, scan_complete: false } }))
    const results = []
    await page.route('**/api/onboarding/stores/result', route => {
      results.push(route.request().postDataJSON())
      return route.fulfill({ status: 409, json: {} })
    })
    let release
    const gate = new Promise(resolve => { release = resolve })
    const writes = []
    await page.route('**/api/onboarding/stores/selection', async route => {
      writes.push(route.request().postDataJSON())
      await gate
      progress = { ...progress, selected: ['lidl'] }
      await route.fulfill({ json: progress })
    })
    await page.goto('/onboarding/winkels')
    await expect(page.getByTestId('store-onboarding-selection')).toBeVisible()
    await page.getByTestId('onboarding-store-row-lidl').locator('label').click()
    expect(writes).toEqual([])
    try {
      await page.getByTestId('onboarding-stores-start').click()
      await expect.poll(() => writes.length).toBe(1)
      expect(writes).toEqual([{ selected: ['lidl'] }])
      expect(await nativeOnboardingStarts(page)).toEqual([])
      await expect(page.getByTestId('lidl-onboarding-progress')).toHaveCount(0)
      await expect(page.getByTestId('lidl-digital-receipts')).toHaveCount(0)
      expect(await page.evaluate(() => window.__onboardingManualPopups)).toBe(0)
    } finally {
      release()
    }
    if (automaticBridge) {
      await expectAutomaticOnboardingStart(page, 'lidl')
      await expect(page.getByTestId('lidl-onboarding-progress')).toContainText('Lidl wordt geopend')
      await expect(page.getByTestId('onboarding-transport-unavailable')).toHaveCount(0)
    } else {
      await expect(page.getByTestId('onboarding-transport-unavailable')).toContainText('Lidl')
      await expect(page.getByTestId('onboarding-stores-start')).toBeEnabled()
      expect(await nativeOnboardingStarts(page)).toEqual([])
      await expect(page.getByTestId('lidl-onboarding-progress')).toHaveCount(0)
    }
    await expect(page.getByTestId('lidl-digital-receipts')).toHaveCount(0)
    await expect(page.getByTestId('lidl-bookmarklet-dialog')).toHaveCount(0)
    expect(await page.evaluate(() => window.__onboardingManualPopups)).toBe(0)
    expect(writes).toEqual([{ selected: ['lidl'] }])
    expect(results).toEqual([])
    expect(progress.pending).toBe(true)
    expect(progress.results).toEqual({})
  })
}


test('Personal onboarding waits for the final Lidl queue and confirms once before Dashboard', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await mockStorePage(page)
  let state = { available: true, personal: true, pending: true,
    selected: ['ah', 'jumbo', 'lidl'], results: { ah: 'success', jumbo: 'success' } }
  let completed = false
  let resultWrites = 0
  let historyReads = 0
  await page.route('**/api/onboarding/stores', route => route.fulfill({ json: state }))
  await page.route('**/api/receipts/retailers/personal-history/progress?provider=lidl', route => {
    historyReads++
    return route.fulfill({ json: { available: true, scan_complete: true, run_id: lidlTestRunId,
      total: 32, processed: completed ? 32 : 31, review_required: 0,
      queue_completed: completed, queue_id: completed ? 'test-queue' : null } })
  })
  let releaseResult
  const resultGate = new Promise(resolve => { releaseResult = resolve })
  await page.route('**/api/onboarding/stores/result', async route => {
    resultWrites++
    expect(completed).toBe(true)
    expect(route.request().postDataJSON()).toEqual({
      provider: 'lidl', result: 'success', queue_id: 'test-queue', run_id: lidlTestRunId,
    })
    await resultGate
    state = { ...state, pending: false, results: { ...state.results, lidl: 'success' } }
    return route.fulfill({ json: state })
  })
  await page.goto('/onboarding/winkels')
  try {
    await expect.poll(() => historyReads).toBeGreaterThanOrEqual(2)
    await expect(page.getByTestId('lidl-onboarding-progress-counter')).toHaveText('31 van 32 bonnen verwerkt (97%)')
    await expect(page).toHaveURL(/\/onboarding\/winkels$/)
    await expect(page.getByTestId('onboarding-stores-later')).toHaveCount(0)
    await expect(page.getByTestId('onboarding-stores-start')).toHaveCount(0)
    expect(resultWrites).toBe(0)
    completed = true
    await expect.poll(() => resultWrites).toBe(1)
    await expect(page).toHaveURL(/\/onboarding\/winkels$/)
    await expect(page.getByTestId('onboarding-stores-later')).toHaveCount(0)
  } finally {
    releaseResult()
  }
  await expect(page).toHaveURL(/\/home$/)
  await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('Bonnen inlezen afgerond')
  await expect(page.getByText('Winkelonboarding', { exact: true })).toHaveCount(0)
  await expect(page.getByText('Lidl-import onvolledig', { exact: true })).toHaveCount(0)
  expect(resultWrites).toBe(1)
})


test('Paused personal onboarding preserves a scanned Lidl run and resumes without opening Lidl', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await mockStorePage(page)
  let enabled = false
  let writes = 0
  let newScans = 0
  let selectionWrites = 0
  let reads = 0
  let state = { available: true, personal: true, pending: true,
    selected: ['ah', 'jumbo', 'lidl'], results: { ah: 'success', jumbo: 'success' } }
  await page.route('**/api/onboarding/stores', route =>
    route.fulfill({ json: { ...state, auto_import_enabled: enabled } }))
  await page.route('**/api/onboarding/stores/selection', route => {
    selectionWrites++
    expect(route.request().postDataJSON()).toEqual({ selected: ['ah', 'jumbo', 'lidl'] })
    return route.fulfill({ json: { ...state, auto_import_enabled: enabled } })
  })
  await page.route('**/api/receipts/retailers/personal-history/progress?provider=lidl', route => {
    reads++
    return route.fulfill({ json: { available: true, scan_complete: true, run_id: lidlTestRunId,
      total: 32, processed: enabled ? 32 : 31, review_required: 0,
      queue_completed: enabled, queue_id: enabled ? 'test-queue' : null,
      auto_import_enabled: enabled } })
  })
  await page.route('**/api/receipts/retailers/lidl/history/begin', route => {
    newScans++
    return route.fulfill({ status: 500, json: {} })
  })
  await page.route('**/api/onboarding/stores/result', route => {
    writes++
    expect(enabled).toBe(true)
    expect(route.request().postDataJSON()).toEqual({
      provider: 'lidl', result: 'success', queue_id: 'test-queue', run_id: lidlTestRunId,
    })
    state = { ...state, pending: false, results: { ...state.results, lidl: 'success' } }
    return route.fulfill({ json: { ...state, auto_import_enabled: enabled } })
  })
  await page.goto('/onboarding/winkels')
  await expect.poll(() => reads).toBeGreaterThanOrEqual(2)
  await expect(page.getByTestId('store-onboarding-import-paused')).toBeVisible()
  await expect(page.getByTestId('onboarding-stores-start')).toHaveText('Opnieuw controleren')
  await expect(page.getByTestId('onboarding-select-lidl')).toBeChecked()
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  expect(writes).toBe(0)
  expect(newScans).toBe(0)
  expect(selectionWrites).toBe(0)
  enabled = true
  await page.getByTestId('onboarding-stores-start').click()
  await expect(page).toHaveURL(/\/home$/)
  expect(writes).toBe(1)
  expect(newScans).toBe(0)
  expect(selectionWrites).toBe(1)
  await expect(page.getByTestId('app-feedback-error-overlay')).toHaveCount(0)
})

test('Paused platform blocks a new selected retailer before login or scan', async ({ page }) => {
  await mockStorePage(page)
  let selection = { available: true, personal: true, pending: true, selected: [], results: {},
    auto_import_enabled: false }
  let launches = 0
  await page.route('**/api/onboarding/stores', route => route.fulfill({ json: selection }))
  await page.route('**/api/onboarding/stores/selection', route => {
    selection = { ...selection, selected: route.request().postDataJSON().selected }
    return route.fulfill({ json: selection })
  })
  await page.route('**/api/receipts/retailers/ah/connect?**', route => {
    launches++
    return route.fulfill({ status: 500, json: {} })
  })
  await page.route('**/api/receipts/retailers/ah/status', route =>
    route.fulfill({ json: { connected: false } }))
  await page.goto('/onboarding/winkels')
  await expect(page.getByTestId('store-onboarding-import-paused')).toBeVisible()
  await page.getByTestId('onboarding-store-row-ah').locator('label').click()
  await page.getByTestId('onboarding-stores-start').click()
  await expect.poll(() => selection.selected).toEqual(['ah'])
  await expect(page.getByTestId('onboarding-stores-start')).toHaveText('Opnieuw controleren')
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  expect(launches).toBe(0)
})
