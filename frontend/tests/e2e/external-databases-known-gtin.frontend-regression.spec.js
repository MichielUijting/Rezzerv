
async function chooseColumnValue(scope, page, label, value) {
  await scope.getByRole('button', { name: label, exact: true }).click()
  await page.getByRole('option', { name: value, exact: true }).click()
}
import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';
import {
  attachConsoleErrorCollector,
  expectNoConsoleErrors,
  expectRouteLoads,
} from './helpers/rezzervAssertions.js';

// Session presence pings update cookie liveness only. They are not ED2
// business writes; every other non-GET request stays under the same checks.
test.use({ storageState: 'playwright/.auth/superuser.json' })

test.describe('Externe databases 2: overzicht en OFF-kandidaten', () => {
  test.use({ storageState: { cookies: [], origins: [] } })
  test('Identificeren blijft read-only en Matchen controleert automatisch bij toegang', async ({ page }) => {
    const writes = []
    const startPath = '/api/catalog/ed2/bonnamen-matchen/progress/start'
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (route.request().method() !== 'GET' && path !== '/api/session/heartbeat') writes.push(path)
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'ed2-automatic-test', active_household_id: '0',
        context_type: 'system', role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/external-databases/articles-overview') {
        return route.fulfill({ json: { items: [{
          id: 'receipt-table-line:courgette', receipt_line_text: 'Courgette groen',
          retailer_code: 'lidl', receipt_article_number: '0082346',
          link_status: 'unlinked',
        }], total: 1, counts: { unlinked: 1, classification_pending: 0, linked: 0 } } })
      }
      if (path === '/api/catalog/ed2/bonnamen-matchen/progress')
        return route.fulfill({ json: { ok: false, state: 'not_started' } })
      if (path === startPath) return route.fulfill({ json: {
        ok: true, state: 'completed', id: 'ed2-automatic-test', phase: 'afgerond',
        pass_number: 1, check_number: 1, checks_completed: 1,
        checked: 1, total: 1, estimated_checks: 5, overall_percent: 100,
        matched: 0, error: '',
      } })
      if (path === '/api/catalog/ed2/curated-matching-batch/preview') {
        return route.fulfill({ json: { targets: [], items: [], blocked: [] } })
      }
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2')
    await page.getByTestId('classification-work-monitor')
      .getByRole('button', { name: 'Identificeren' }).click()
    const table = page.getByTestId('external-databases-2-table')
    await expect(table).toContainText('Courgette groen')
    await chooseColumnValue(page, page, 'Filter op Artikel', 'Courgette groen')
    await expect(table.locator('tbody tr')).toHaveCount(1)
    expect(writes).toEqual([]) // Identificeren remains read-only.
    await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Matchen' }).click()
    await expect(page.getByTestId('ed2-match-left-table')).toBeVisible()
    await expect(page.getByTestId('ed2-match-left-table')).not.toContainText('Courgette groen')
    expect(writes).toEqual([startPath])
  })

  test('verrijkingsexport vraagt uitsluitend geselecteerde productfeiten op', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 })
    const rows = [
      { id: 'receipt-table-line:shared', receipt_line_text: 'AH TEST', retailer_code: 'ah',
        receipt_article_number: '00042', link_status: 'unlinked', household_id: 'PRIVATE' },
      { id: 'receipt-table-line:other', receipt_line_text: 'AH OTHER', retailer_code: 'ah',
        receipt_article_number: '00043', link_status: 'unlinked' },
    ]
    const requests = []
    let fail = false
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0', context_type: 'system',
        role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.view': true,
          'platform.external_products.link_existing': true },
      } })
      if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: {
        items: rows, total: 2, counts: { unlinked: 2, classification_pending: 0, linked: 0 },
      } })
      if (path === '/api/catalog/ed2/barcode-import/export-context') {
        requests.push(route.request().postDataJSON())
        if (fail) return route.fulfill({ status: 503, json: { detail: 'unavailable' } })
        return route.fulfill({ json: { items: { [rows[0].id]: {
          purchase_month: '2026-03', unit_price: '2.4900', article_discount: '0.50',
          original_receipt_label: 'AH TEST', household_id: 'PRIVATE',
        } } } })
      }
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2')
    await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
    const table = page.getByTestId('external-databases-2-table')
    await expect(table.locator('tbody tr')).toHaveCount(2)
    await table.locator('tbody tr').filter({ hasText: 'AH TEST' }).getByRole('checkbox').check()
    const standard = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Exporteren', exact: true }).click()
    const legacy = await readFile(await (await standard).path(), 'utf8')
    expect(legacy).not.toContain('Aankoopdatum')
    expect(requests).toEqual([])
    const enriched = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Exporteren voor ChatGPT', exact: true }).click()
    const csv = await readFile(await (await enriched).path(), 'utf8')
    expect(csv).toContain('"2026-03";"2.4900";"0.50";"AH TEST"')
    expect(csv).not.toContain('PRIVATE')
    expect(csv).not.toContain('AH OTHER')
    expect(requests).toEqual([{ article_references: [rows[0].id] }])
    fail = true
    let unintendedDownload = false
    page.once('download', () => { unintendedDownload = true })
    await page.getByRole('button', { name: 'Exporteren voor ChatGPT', exact: true }).click()
    await expect(page.getByText('Export niet gelukt', { exact: true })).toBeVisible()
    expect(unintendedDownload).toBe(false)
  })

  test('tellers en kolom Art./Barcode filteren het complete overzicht; barcode zoekt exact in OFF', async ({ page }) => {
    const rows = [
      { id: 'receipt-table-line:ed2-empty', receipt_line_text: 'Melk zonder code', retailer_code: 'jumbo',
        receipt_article_number: '123', article_code: '', link_status: 'unlinked' },
      { id: 'receipt-table-line:ed2-pending', receipt_line_text: 'Melk zonder classificatie', retailer_code: 'jumbo',
        receipt_article_number: '456', article_code: '8718452504435', link_status: 'classification_pending' },
      { id: 'receipt-table-line:ed2-linked', receipt_line_text: 'Melk met code', retailer_code: 'jumbo',
        receipt_article_number: '789', article_code: '8720326035617', link_status: 'linked' },
    ]
    const requests = []
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0', context_type: 'system',
        role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: {
        items: rows, total: 3, counts: { unlinked: 1, classification_pending: 1, linked: 1 },
      } })
      if (path === '/api/external-databases/products/search-preview') return route.fulfill({ json: {
        results: [], provider: 'none',
      } })
      if (path === '/api/external-products/off/search') {
        requests.push(route.request().postDataJSON())
        return route.fulfill({ json: { provider: 'off_exact_gtin', results: [{
          gtin: '8718452504435', product_name: 'Halfvolle melk', brand: 'Jumbo',
          score: 0.9, selection_proof: 'signed-exact', identity_compatible: true,
        }] } })
      }
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2')
    await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
    const table = page.getByTestId('external-databases-2-table')
    await expect(table.locator('tbody tr')).toHaveCount(3)
    const unlinkedCounter = page.getByRole('button', { name: 'Niet gekoppeld: 1' })
    const pendingCounter = page.getByRole('button', { name: 'Classificatie ontbreekt: 1' })
    const linkedCounter = page.getByRole('button', { name: 'Gekoppeld: 1', exact: true })
    await expect(unlinkedCounter).toHaveCSS('background-color', 'rgb(255, 217, 168)')
    await expect(pendingCounter).toHaveCSS('background-color', 'rgb(255, 255, 255)')
    await expect(linkedCounter).toHaveCSS('background-color', 'rgb(217, 245, 224)')

    await linkedCounter.click()
    await expect(table).toContainText('Melk met code')
    await expect(table).not.toContainText('Melk zonder code')
    await linkedCounter.click()
    await chooseColumnValue(page, page, 'Filter op Art./Barcode', '8720326035617')
    await expect(table).toContainText('Melk met code')
    await expect(table).not.toContainText('Melk zonder code')
    await chooseColumnValue(page, page, 'Filter op Art./Barcode', 'Filter')
    await chooseColumnValue(page, page, 'Filter op GS1-class.', 'Gekoppeld')
    await expect(table.locator('tbody tr')).toHaveCount(1)
    await expect(table).toContainText('Melk met code')
    await expect(table).not.toContainText('Melk zonder code')
    await expect(table.locator('thead')).toContainText('GS1-class.')
    await chooseColumnValue(page, page, 'Filter op GS1-class.', 'Filter')

    await table.locator('tbody tr').filter({ hasText: 'Melk zonder code' }).dblclick()
    await page.getByRole('button', { name: 'Zelf zoeken in OFF' }).click()
    const selectedReceiptName = page.getByText('Melk zonder code', { exact: true })
    await expect(selectedReceiptName).toHaveCSS('font-weight', '700')
    const freeSearch = page.getByRole('textbox', { name: 'Omschrijving of barcode in OFF' })
    const searchButton = page.getByRole('button', { name: 'Zoeken', exact: true })
    await expect(page.getByRole('textbox')).toHaveCount(2)
    for (const width of [390, 1280]) {
      await page.setViewportSize({ width, height: 900 })
      // A responsive viewport switch may briefly unmount the current layout.
      // Wait for both controls and keep the original height/alignment contract.
      await expect(freeSearch).toBeVisible()
      await expect(searchButton).toBeVisible()
      await expect.poll(async () => {
        const fieldBox = await freeSearch.boundingBox()
        const buttonBox = await searchButton.boundingBox()
        return Boolean(fieldBox && buttonBox
          && Math.abs(fieldBox.height - buttonBox.height) <= 1
          && Math.abs((fieldBox.y + fieldBox.height) - (buttonBox.y + buttonBox.height)) <= 1)
      }).toBe(true)
    }
    await freeSearch.fill('8718452504435')
    await searchButton.click()
    await expect(page.getByTestId('external-off-free-search-results')).toContainText('Halfvolle melk')
    expect(requests).toEqual([{ receipt_item_id: rows[0].id, mode: 'manual', gtin: '8718452504435', limit: 20 }])
    await freeSearch.fill('1234567')
    await searchButton.click()
    const barcodeError = page.getByTestId('app-feedback-error')
    await expect(barcodeError).toContainText('Vul een geldige barcode van 8, 12, 13 of 14 cijfers in.')
    await barcodeError.getByRole('button', { name: 'OK', exact: true }).click()
    expect(requests).toHaveLength(1)
    await freeSearch.fill('Halfvolle melk 2')
    await searchButton.click()
    expect(requests[1]).toEqual({ receipt_item_id: rows[0].id, mode: 'manual', query: 'Halfvolle melk 2', limit: 20 })
  })
  for (const width of [390, 1280]) {
    test(`OFF-product zonder GPC blijft in Catalogus en ED2 zichtbaar op ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const item = { id: 'receipt-table-line:achterham-test', receipt_line_text: 'Achterham BL',
        retailer_code: 'lidl', receipt_article_number: '6604471', quantity_label: '1 stuk' }
      let saved = false
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const path = new URL(request.url()).pathname
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'test-superuser', active_household_id: '0', context_type: 'system',
          role: 'owner', is_platform_superuser: true,
          permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: {
          items: [saved ? { ...item, article_code: '8718452504435',
            link_status: 'classification_pending' } : { ...item, article_code: '', link_status: 'unlinked' }],
          total: 1, counts: saved ? { unlinked: 0, classification_pending: 1, linked: 0 }
            : { unlinked: 1, classification_pending: 0, linked: 0 },
        } })
        if (path === '/api/external-databases/products/search-preview') return route.fulfill({ json: {
          provider: 'openfoodfacts', results: [{ gtin: '8718452504435',
            product_name: 'Achterham', brand: 'Zwagerman', score: .9 }],
        } })
        if (path === '/api/external-products/off/search') return route.fulfill({ json: {
          provider: 'openfoodfacts', mutated: false, results: [{
            gtin: '8718452504435', product_name: 'Achterham', brand: 'Zwagerman',
            score: .98, selection_proof: 'signed-achterham',
          }],
        } })
        if (path === '/api/external-databases/off/link-selected') {
          expect(request.postDataJSON()).toEqual({
            receipt_item_id: item.id, gtin: '8718452504435', selection_proof: 'signed-achterham',
          })
          saved = true
          return route.fulfill({ json: {
            ok: true, linked: false, cataloged: true, classification_pending: true,
            global_product_id: 'pending-achterham',
          } })
        }
        if (path === '/api/catalog') return route.fulfill({ json: {
          items: [{ id: 'pending-achterham', name: 'Achterham', brand: 'Zwagerman',
            primary_gtin: '8718452504435', catalog_kind: 'exact', product_type: '',
            gpc_brick_code: '', gpc_brick_name: '', gpc_class_name: '', gpc_family_name: '',
          }], total: 1,
        } })
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2')
      await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
      const table = page.getByTestId('external-databases-2-table')
      const row = table.locator('tbody tr').filter({ hasText: 'Achterham BL' })
      if (width <= 720) await row.click()
      else await row.dblclick()
      await page.getByRole('button', { name: 'Zelf zoeken in OFF' }).click()
      await page.getByRole('textbox', { name: 'Omschrijving of barcode in OFF' }).fill('Achterham')
      await page.getByRole('button', { name: 'Zoeken', exact: true }).click()
      const candidate = page.getByTestId('external-off-free-search-results').locator('tbody tr').first()
      if (width <= 720) await candidate.click()
      else await candidate.dblclick()
      await page.getByRole('button', { name: 'OK', exact: true }).click()
      await expect(page).toHaveURL(/\/externe-databases-2$/)
      await expect(page.getByTestId('app-feedback-success')).toContainText('GS1-classificatie ontbreekt nog')
      if (width > 720) await page.getByTestId('app-feedback-success').getByRole('button', { name: 'OK', exact: true }).click()
      await expect(table).toContainText('Achterham BL')
      await expect(table).toContainText('8718452504435')
      await expect(page.getByRole('button', { name: 'Classificatie ontbreekt: 1' })).toBeVisible()
      await page.goto('/catalogus')
      await expect(page.getByText('Achterham', { exact: true })).toBeVisible()
      await expect(page.getByText('Classificatie ontbreekt')).toBeVisible()
    })
  }
  for (const width of [390, 1280]) {
    test(`OFF-paneel gebruikt bestaande automatische zoekflow op ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const searches = []
      const links = []
      let linkResultMode = 'success'
      const unexpectedWrites = []
      let errorAttempts = 0
      let slowMilk = false
      let releaseSlow = null
      let slowCompleted = false
      const rows = ['Melk', 'Appels', 'Kaas'].map((name, index) => ({
        id: `receipt-table-line:off-panel-${index}`, receipt_line_text: name,
        retailer_code: 'lidl', receipt_article_number: String(index), quantity_label: '1 stuk',
      }))
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const path = new URL(request.url()).pathname
        if (path === '/api/external-databases/off/link-selected') {
          const body = request.postDataJSON()
          links.push(body)
          expect(body).toEqual({ receipt_item_id: rows[0].id, gtin: '8712345678900', selection_proof: 'signed-fixture-proof' })
          if (linkResultMode === 'fail') return route.fulfill({ status: 422, json: { detail: 'Officiële GS1-classificatie ontbreekt.' } })
          return route.fulfill({ json: { ok: true, linked: true, global_product_id: 'catalog-existing' } })
        }
        if (path === '/api/external-products/off/search') {
          const body = request.postDataJSON()
          expect(body).toEqual({ receipt_item_id: rows[0].id, mode: 'manual', query: 'halfvolle melk bio', limit: 20 })
          return route.fulfill({ json: { provider: 'openfoodfacts', mutated: false, results: Array.from({ length: 16 }, (_, index) => ({
            gtin: `87123456789${String(index).padStart(2, '0')}`, product_name: `Vrij gezocht product ${index + 1}`,
            brand: 'OFF-merk', quantity: '1 l', score: 1 - index / 20, selection_proof: 'signed-fixture-proof',
          })) } })
        }
        if (path === '/api/external-databases/products/search-preview') {
          const body = request.postDataJSON()
          searches.push(body)
          if (slowMilk && body.receipt_item_id === rows[0].id) {
            await new Promise((resolve) => { releaseSlow = resolve })
            try {
              await route.fulfill({ json: { provider: 'openfoodfacts', results: [
                { gtin: '8720326035617', product_name: 'Verouderde respons voor Melk', score: .99 },
              ] } })
            } catch { /* The previous item's request is expected to be aborted. */ }
            slowCompleted = true
            return
          }
          if (body.receipt_item_id === rows[1].id) return route.fulfill({ json: { provider: 'openfoodfacts', results: [], retailer_evidence: { status: 'no_barcode', message: 'Lidl-product gevonden, maar geen barcode vermeld.' } } })
          if (body.receipt_item_id === rows[2].id && errorAttempts++ === 0) return route.fulfill({ status: 503, json: { detail: 'OFF is tijdelijk niet bereikbaar.' } })
          return route.fulfill({ json: { provider: 'openfoodfacts', retailer_evidence: {
            status: 'barcode_found', product_name: 'Halfvolle melk', brand: 'Testmerk',
            article_number: '1234567', gtins: ['8720326035617'], source_url: 'https://www.lidl.nl/p/test/p1234567',
            message: 'Lidl vermeldt één geldige barcode bij dit product.',
          }, results: [
            { gtin: '8720326035617', product_name: 'Voorkeur uit automatische zoekvarianten', source: 'Lidl + Open Food Facts', evidence_label: 'Lidl-barcode gevonden in OFF', brand: 'Testmerk', quantity: '1 l', score: .60, automatic_rank_score: .95 },
            { gtin: '8718452504435', product_name: 'Tweede suggestie', brand: 'Testmerk', quantity: '500 ml', score: .99, automatic_rank_score: .80 },
            ...Array.from({ length: 13 }, (_, index) => ({ gtin: String(80000000 + index), product_name: `Aanvullende suggestie ${String(index).padStart(2, '0')}`, source: 'Jumbo', evidence_label: 'Winkelproduct; suggestie op naam', score: .7 })),
          ] } })
        }
        if (request.method() !== 'GET' && path !== '/api/session/heartbeat') unexpectedWrites.push(path)
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'off-panel-test', email: 'off-panel@example.test', active_household_id: '0',
          context_type: 'system', role: 'owner', is_platform_superuser: true,
          permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
        if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: { items: rows, total: rows.length } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2')
      await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
      const table = page.getByTestId('external-databases-2-table')
      await expect(table.locator('tbody tr')).toHaveCount(3)
      expect(searches).toEqual([])
      const open = async (index) => {
        const row = table.locator('tbody tr').filter({ hasText: rows[index].receipt_line_text })
        if (width <= 720) await row.click()
        else await row.dblclick()
      }
      if (width > 720) {
        await table.locator('tbody tr').first().click()
        await expect(page.getByTestId('external-databases-2-off-panel')).toHaveCount(0)
        expect(searches).toEqual([])
      }
      await open(0)
      const panel = page.getByTestId('external-databases-2-off-panel')
      await expect(panel.getByRole('heading', { level: 3, name: /Productkandidaten voor/ })).toContainText('Melk — Lidl')
      const candidates = panel.getByTestId('external-databases-2-off-candidates')
      await expect(candidates.locator('tbody tr').first()).toContainText('Voorkeur uit automatische zoekvarianten')
      await expect(candidates.locator('tbody tr').first()).toContainText('95%')
      await expect(candidates).toContainText('Lidl + OFF')
      await expect(panel.getByTestId('retailer-product-evidence')).toHaveCount(0)
      await expect(panel).not.toContainText('Lidl vermeldt één geldige barcode')
      expect(searches[0]).toEqual({ receipt_item_id: rows[0].id, mode: 'automatic', limit: 20 })
      await expect(candidates.locator('tbody tr')).toHaveCount(7)
      const paging = panel.getByRole('navigation', { name: 'Paginering' })
      await paging.getByRole('button', { name: '+', exact: true }).click()
      await expect(candidates.locator('tbody tr')).toHaveCount(7)
      await expect(candidates).toContainText('Aanvullende suggestie 05')
      await paging.getByRole('button', { name: '3', exact: true }).click()
      await expect(candidates.locator('tbody tr')).toHaveCount(1)
      await expect(candidates).toContainText('Aanvullende suggestie 12')
      await panel.getByRole('textbox', { name: 'Filter op Artikel', exact: true }).fill('Voorkeur')
      await expect(candidates.locator('tbody tr')).toHaveCount(1)
      await expect(candidates).toContainText('Voorkeur uit automatische zoekvarianten')
      await expect(paging).toHaveCount(0)
      await panel.getByRole('textbox', { name: 'Filter op Artikel', exact: true }).fill('')
      await expect(candidates.locator('tbody tr')).toHaveCount(7)
      expect(searches).toHaveLength(1)
      // Het OFF-paneel volgt op de gewone tabel en de bulkacties in dezelfde
      // overzichtscontainer, niet meer als direct volgend sibling-element.
      const overview = page.locator('.rz-external-receipt-overview')
      await expect(overview.getByTestId('external-databases-2-table')).toHaveCount(1)
      await expect(overview.getByTestId('external-databases-2-off-panel')).toHaveCount(1)
      expect(await overview.evaluate((element) => {
        const table = element.querySelector('[data-testid="external-databases-2-table"]')
        const panel = element.querySelector('[data-testid="external-databases-2-off-panel"]')
        return Boolean(table && panel && (table.compareDocumentPosition(panel) & Node.DOCUMENT_POSITION_FOLLOWING))
      })).toBe(true)
      await panel.getByRole('button', { name: 'Zelf zoeken in OFF' }).click()
      await expect(page).toHaveURL(/\/externe-databases-2\/off-zoeken\//)
      if (width <= 720) {
        await expect(page.getByTestId('mobile-global-header').getByRole('heading', { name: 'Zelf zoeken in OFF' })).toBeVisible()
      } else {
        await expect(page.getByTestId('app-header')).toContainText('Zelf zoeken in OFF')
      }
      await expect(page.getByRole('textbox')).toHaveCount(2)
      const freeSearch = page.getByRole('textbox', { name: 'Omschrijving of barcode in OFF' })
      await freeSearch.fill('halfvolle melk bio')
      await page.getByRole('button', { name: 'Zoeken', exact: true }).click()
      const freeResults = page.getByTestId('external-off-free-search-results')
      await expect(freeResults.locator('tbody tr')).toHaveCount(7)
      await expect(freeResults).toContainText('Vrij gezocht product 1')
      const freePaging = page.getByRole('navigation', { name: 'Paginering' })
      await freePaging.getByRole('button', { name: '3', exact: true }).click()
      await expect(freeResults.locator('tbody tr')).toHaveCount(2)
      await expect(freeResults).toContainText('Vrij gezocht product 16')
      await expect(page.locator('.rz-external-off-manual-header')).toHaveCount(0)
      const selectRow = async () => {
        if (width <= 720) await freeResults.locator('tbody tr').first().click()
        else await freeResults.locator('tbody tr').first().dblclick()
      }
      await selectRow()
      await expect(page.getByRole('alertdialog')).toHaveText(/Weet u zeker dat u dit artikel wilt koppelen\?\s*Annuleren\s*OK/)
      await expect(page.getByRole('alertdialog')).not.toContainText('Cataloguskoppeling bevestigen')
      await expect(page.getByRole('alertdialog')).not.toContainText('OFF kon')
      await page.getByRole('button', { name: 'Annuleren', exact: true }).click()
      await expect(page.getByRole('alertdialog')).toHaveCount(0)
      expect(links).toHaveLength(0)
      await freePaging.getByRole('button', { name: '1', exact: true }).click()
      await selectRow()
      await page.getByRole('button', { name: 'OK', exact: true }).click()
      await expect(page).toHaveURL(/\/externe-databases-2$/)
      await expect(page.getByTestId('app-feedback-success')).toContainText('Artikel gekoppeld aan de Catalogus.')
      if (width > 720) await page.getByTestId('app-feedback-success').getByRole('button', { name: 'OK', exact: true }).click()
      expect(links).toHaveLength(1)
      await expect(panel).toHaveCount(0)

      // A link that the server rejects must ALSO return to the overview;
      // it must not look successful or leave the user stuck in OFF search.
      linkResultMode = 'fail'
      await open(0)
      await expect(panel.getByRole('heading', { level: 3, name: /Productkandidaten voor/ })).toContainText('Melk — Lidl')
      await panel.getByRole('button', { name: 'Zelf zoeken in OFF' }).click()
      await expect(page).toHaveURL(/\/externe-databases-2\/off-zoeken\//)
      await page.getByRole('textbox', { name: 'Omschrijving of barcode in OFF' }).fill('halfvolle melk bio')
      await page.getByRole('button', { name: 'Zoeken', exact: true }).click()
      await expect(freeResults.locator('tbody tr')).toHaveCount(7)
      await selectRow()
      await page.getByRole('button', { name: 'OK', exact: true }).click()
      await expect(page).toHaveURL(/\/externe-databases-2$/)
      await expect(page.getByTestId('app-feedback-error')).toContainText('Koppeling niet bevestigd: Officiële GS1-classificatie ontbreekt.')
      await expect(page.getByTestId('app-feedback-error-overlay')).toBeVisible()
      await page.getByTestId('app-feedback-error').getByRole('button', { name: 'OK', exact: true }).click()
      await expect(panel.getByRole('heading', { level: 3, name: /Productkandidaten voor/ })).toContainText('Melk — Lidl')
      expect(links).toHaveLength(2)
      await open(1)
      await expect(panel.getByRole('heading', { level: 3, name: /Productkandidaten voor/ })).toContainText('Appels — Lidl')
      await expect(panel).toContainText('Geen passende productkandidaten gevonden.')
      await expect(panel).not.toContainText('Tweede suggestie')
      await expect(panel).not.toContainText('Lidl-product gevonden, maar geen barcode vermeld.')
      await expect(panel).not.toContainText('1234567')
      await open(2)
      await expect(page.getByTestId('app-feedback-error')).toContainText('OFF is tijdelijk niet bereikbaar.')
      await page.getByTestId('app-feedback-error').getByRole('button', { name: 'OK', exact: true }).click()
      await panel.getByRole('button', { name: 'Opnieuw zoeken' }).click()
      await expect(panel.getByTestId('external-databases-2-off-candidates')).toContainText('Tweede suggestie')
      await expect(table.locator('tbody tr')).toHaveCount(3)
      // Check only legacy standalone actions: the confirmed identity workflow
      // legitimately offers a separate 'Koppelen aan Catalogus' button.
      await expect(page.getByRole('button', { name: /^(Koppel|Koppelen|Opslaan|Afsluiten)$/ })).toHaveCount(0)
      slowMilk = true
      await open(0)
      await expect(panel.getByRole('status')).toContainText('Kandidaten zoeken')
      await expect.poll(() => Boolean(releaseSlow)).toBe(true)
      await open(1)
      await expect(panel).toContainText('Geen passende productkandidaten gevonden.')
      releaseSlow()
      await expect.poll(() => slowCompleted).toBe(true)
      await expect(panel.getByRole('heading', { level: 3, name: /Productkandidaten voor/ })).toContainText('Appels — Lidl')
      await expect(panel).not.toContainText('Verouderde respons')
      expect(unexpectedWrites).toEqual([])
    })

    test(`standaardtabel zoekt over alle pagina's op ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const writes = []
      const rows = Array.from({ length: 23 }, (_, index) => ({
        id: `article-${index}`, receipt_line_text: `Artikel ${String(index).padStart(2, '0')}`,
        retailer_code: 'lidl', receipt_article_number: String(index), quantity_label: '1 l',
      }))
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const path = new URL(request.url()).pathname
        if (request.method() !== 'GET' && path !== '/api/session/heartbeat') writes.push(path)
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'external-overview-test', email: 'overview@example.test',
          active_household_id: '0', context_type: 'system', role: 'owner',
          is_platform_superuser: true, permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: { items: rows, total: rows.length } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2')
      await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
      const table = page.getByTestId('external-databases-2-table')
      await expect(table.locator('tbody tr')).toHaveCount(10)
      await expect(page.getByRole('navigation', { name: 'Paginering' })).toBeVisible()
      await page.getByRole('navigation', { name: 'Paginering' }).getByRole('button', { name: '+', exact: true }).click()
      await expect(table).toContainText('Artikel 10')
      await page.getByRole('textbox', { name: 'Filter op Artikel', exact: true }).fill('Artikel 22')
      await expect(table.locator('tbody tr')).toHaveCount(1)
      await expect(table).toContainText('Artikel 22')
      await expect(page.getByRole('navigation', { name: 'Paginering' })).toHaveCount(0)
      // Na zoeken is er één rijcheckbox én de paginaselectie in de kolomkop.
      // Zonder selectie is exporteren terecht uitgeschakeld.
      await expect(table.getByRole('checkbox')).toHaveCount(2)
      await expect(table.getByRole('checkbox', { name: 'Alles op huidige pagina' })).not.toBeChecked()
      await expect(table.getByRole('checkbox', { name: 'Selecteer Artikel 22' })).not.toBeChecked()
      // Inhuis policy: Exporteren is desktop-only at 720px and below.
      // The button remains in the DOM, but must be hidden on mobile.
      const exportButton = page.locator('button[data-mobile-export-action="true"]')
      await expect(exportButton).toHaveCount(1)
      if (width <= 720) await expect(exportButton).toBeHidden()
      else await expect(exportButton).toBeDisabled()
      await expect(page.getByRole('button', { name: 'Ontkoppelen', exact: true })).toBeDisabled()
      await expect(page.getByRole('button', { name: 'Afsluiten', exact: true })).toHaveCount(0)
      await expect(page.getByRole('button', { name: /Koppel|Zoek product|Zelf zoeken/ })).toHaveCount(0)
      expect(writes).toEqual([])
    })

    test(`Jumbo-kandidaten tonen compacte bron- en herkenningsteksten op ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const notice = 'Producten gevonden bij Jumbo. De koppeling met het bonartikel is alleen op naam; controleer de suggesties.'
      await page.route('**/api/**', async (route) => {
        const path = new URL(route.request().url()).pathname
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'jumbo-display-test', email: 'jumbo-display@example.test',
          active_household_id: '0', context_type: 'system', role: 'owner',
          is_platform_superuser: true, permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: { items: [
          { id: 'receipt-table-line:jumbo-display', receipt_line_text: 'JUMBO FUET PLAKJES',
            retailer_code: 'jumbo', receipt_article_number: '123', quantity_label: '1' },
        ], total: 1 } })
        if (path === '/api/external-databases/products/search-preview') return route.fulfill({ json: {
          provider: 'retailer_catalog', retailer_evidence: { source: 'Jumbo', status: 'name_suggestions', message: notice },
          results: [
            { gtin: '8710000000001', product_name: 'Jumbo Fuet plakjes', source: 'Jumbo', evidence_label: 'Winkelproduct; suggestie op naam', score: .9 },
            { gtin: '8710000000002', product_name: 'Fuet plakjes', source: 'Open Food Facts', evidence_label: 'Suggestie op artikelnaam', score: .8 },
            { gtin: '8710000000003', product_name: 'Jumbo Fuet 70 g', source: 'Jumbo + Open Food Facts', evidence_label: 'Artikelnummer en barcode bevestigd', score: 1 },
          ],
        } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2')
      await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
      const row = page.getByTestId('external-databases-2-table').locator('tbody tr').first()
      if (width <= 720) await row.click()
      else await row.dblclick()
      const panel = page.getByTestId('external-databases-2-off-panel')
      const candidates = panel.getByTestId('external-databases-2-off-candidates')
      await expect(candidates.locator('tbody tr')).toHaveCount(3)
      await expect(candidates.locator('thead tr').first()).not.toContainText('Voorkeur')
      await expect(candidates.locator('tbody tr').first().locator('td').first()).toHaveText('1')
      await expect(candidates).toContainText('Alleen op artikelnaam')
      await expect(candidates).toContainText('Winkelproduct; alleen op naam')
      await expect(candidates).not.toContainText('Suggestie')
      await expect(candidates).toContainText('Jumbo + OFF')
      await expect(candidates).not.toContainText('Open Food Facts')
      await expect(panel.locator('.rz-external-databases-card--off > p')).toContainText('Open Food Facts (OFF)')
      await expect(panel.getByTestId('retailer-product-evidence')).toHaveCount(0)
      const spacing = await panel.locator('.rz-external-databases-card--off').evaluate((element) => ({
        gap: getComputedStyle(element).rowGap,
        introMarginTop: getComputedStyle(element.querySelector(':scope > p')).marginTop,
        introMarginBottom: getComputedStyle(element.querySelector(':scope > p')).marginBottom,
      }))
      expect(spacing).toEqual({ gap: '14px', introMarginTop: '0px', introMarginBottom: '0px' })
      await chooseColumnValue(candidates, page, 'Filter op Bron', 'OFF')
      await expect(candidates.locator('tbody tr')).toHaveCount(1)
      await expect(candidates.locator('tbody tr')).toContainText('8710000000002')
      await chooseColumnValue(candidates, page, 'Filter op Bron', 'Jumbo + OFF')
      await expect(candidates.locator('tbody tr')).toHaveCount(1)
      await expect(candidates.locator('tbody tr')).toContainText('8710000000003')
      await chooseColumnValue(candidates, page, 'Filter op Bron', 'Filter')
      await expect(candidates.locator('tbody tr')).toHaveCount(3)
    })
  }
})

test.describe('Externe databases 2 bekende GTIN regressie', () => {
  for (const width of [390, 1280]) {
    test('unieke winkelbarcode zonder OFF gebruikt bestaande barcodebevestiging op ' + width + 'px', async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const gtin = '4006381333931'
      const item = { id: 'receipt-table-line:store-only', receipt_line_text: 'Halfvolle melk',
        retailer_code: 'ah', receipt_article_number: '123', link_status: 'unlinked' }
      const writes = [], offLookups = []
      let saved = false
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const path = new URL(request.url()).pathname
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'store-test', active_household_id: '0', context_type: 'system', role: 'owner',
          is_platform_superuser: true, permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: {
          items: [{ ...item, link_status: saved ? 'linked' : 'unlinked', article_code: saved ? gtin : '' }], total: 1,
          counts: { unlinked: saved ? 0 : 1, classification_pending: 0, linked: saved ? 1 : 0 },
        } })
        if (path === '/api/external-databases/products/search-preview') return route.fulfill({ json: {
          provider: 'retailer_catalog', mutated: false, results: [{ gtin, product_name: 'AH Halfvolle melk',
            brand: 'AH', source: 'Albert Heijn', score: 1, receipt_code_match: true,
            manual_barcode_suggestion: true }],
        } })
        if (path === '/api/external-products/off/search' || path === '/api/external-databases/off/link-selected') {
          offLookups.push(path)
          return route.fulfill({ json: { results: [] } })
        }
        if (path === '/api/catalog/ed2/manual-barcodes') {
          writes.push(request.postDataJSON())
          saved = true
          return route.fulfill({ json: { saved: true, catalog_linked: true, catalog_product_created: true } })
        }
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2')
      await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
      const article = page.getByTestId('external-databases-2-table').locator('tbody tr').first()
      if (width <= 720) await article.click()
      else await article.dblclick()
      const candidate = page.getByTestId('external-databases-2-off-candidates').locator('tbody tr').first()
      const select = async () => width <= 720 ? candidate.click() : candidate.dblclick()
      await select()
      await expect(page.getByRole('alertdialog')).toContainText(gtin)
      await expect(page.getByRole('alertdialog')).toContainText('AH Halfvolle melk')
      expect(writes).toEqual([])
      await page.getByRole('alertdialog').getByRole('button', { name: 'Annuleren' }).click()
      expect(writes).toEqual([])
      await select()
      await page.getByRole('alertdialog').getByRole('button', { name: 'OK' }).click()
      await expect(page.getByTestId('app-feedback-success')).toContainText('Barcode opgeslagen')
      expect(writes).toEqual([{ receipt_item_id: item.id, gtin }])
      expect(offLookups).toEqual([])
    })
  }

  for (const width of [390, 1280]) {
    test('directe ED2-kandidaat bevestigen op ' + width + 'px', async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const item = { id: 'receipt-table-line:direct', receipt_line_text: 'Aardappel iets kruimig',
        retailer_code: 'lidl', receipt_article_number: '0083242', link_status: 'unlinked' }
      const gtin = '8718452504435'
      let saved = false
      let noProof = false
      let incompatible = false
      const writes = []
      const lookups = []
      await page.route('**/api/**', async (route) => {
        const request = route.request()
        const path = new URL(request.url()).pathname
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'ed2-test', active_household_id: '0', context_type: 'system', role: 'owner',
          is_platform_superuser: true, permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: {
          items: [{ ...item, link_status: saved ? 'classification_pending' : 'unlinked',
            article_code: saved ? gtin : '' }],
          total: 1,
          counts: { unlinked: saved ? 0 : 1, classification_pending: saved ? 1 : 0, linked: 0 },
        } })
        if (path === '/api/external-databases/products/search-preview') return route.fulfill({ json: {
          provider: 'openfoodfacts', mutated: false,
          results: [{ gtin, product_name: 'Aardappelen iets kruimig', brand: 'Testmerk',
            source: 'Open Food Facts', evidence_label: 'Suggestie op artikelnaam', score: 0.85 }],
        } })
        if (path === '/api/external-products/off/search') {
          lookups.push(request.postDataJSON())
          return route.fulfill({ json: { provider: 'off_exact_gtin',
            results: noProof ? [] : [{ gtin, product_name: 'Aardappelen iets kruimig',
              brand: 'Testmerk', selection_proof: 'receipt-bound-proof',
              identity_compatible: !incompatible }] } })
        }
        if (path === '/api/external-databases/off/link-selected') {
          writes.push(request.postDataJSON())
          saved = true
          return route.fulfill({ json: { cataloged: true, classification_pending: true } })
        }
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2')
      await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
      const table = page.getByTestId('external-databases-2-table')
      const article = table.locator('tbody tr').first()
      if (width <= 720) await article.click()
      else await article.dblclick()
      const candidate = page.getByTestId('external-databases-2-off-candidates').locator('tbody tr').first()
      await expect(candidate).toContainText(gtin)
      expect(writes).toHaveLength(0)
      const select = async () => width <= 720 ? candidate.click() : candidate.dblclick()
      // Preview candidates without signed OFF evidence must not be linked.
      noProof = true
      await select()
      await expect(page.getByTestId('app-feedback-error')).toContainText('kon niet in OFF worden bevestigd')
      await page.getByTestId('app-feedback-error').getByRole('button', { name: 'OK', exact: true }).click()
      expect(writes).toHaveLength(0)
      noProof = false
      incompatible = true
      await select()
      await expect(page.getByTestId('app-feedback-error')).toContainText('past niet veilig')
      await page.getByTestId('app-feedback-error').getByRole('button', { name: 'OK', exact: true }).click()
      expect(writes).toHaveLength(0)
      incompatible = false
      await select()
      await expect(page.getByRole('alertdialog')).toContainText('Testmerk')
      await expect(page.getByRole('alertdialog')).toContainText(gtin)
      expect(writes).toHaveLength(0)
      await page.getByRole('button', { name: 'Annuleren' }).click()
      await expect(page.getByRole('alertdialog')).toHaveCount(0)
      expect(writes).toHaveLength(0)
      await select()
      await page.getByRole('button', { name: 'OK', exact: true }).click()
      await expect(page.getByTestId('app-feedback-success')).toContainText('GS1-classificatie ontbreekt nog')
      await expect(table).toContainText(gtin)
      await expect(page.getByRole('button', { name: 'Classificatie ontbreekt: 1' })).toBeVisible()
      expect(lookups).toHaveLength(4)
      expect(lookups[0]).toEqual({ receipt_item_id: item.id, mode: 'manual', gtin, limit: 20 })
      expect(writes).toEqual([{ receipt_item_id: item.id, gtin, selection_proof: 'receipt-bound-proof' }])
    })
  }

});


test.describe('ED2 barcode identity mismatch uses central overlay', () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test('incompatible OFF barcode shows Melding instead of a text row under the barcode field', async ({ page }) => {
    const article = {
      id: 'receipt-table-line:ah-toetenv-test',
      receipt_line_text: 'AH TOETENV',
      retailer_code: 'ah',
      receipt_article_number: '48291',
      article_code: '',
      link_status: 'unlinked',
    }
    const barcode = '5099514002476'
    const attempts = []
    await page.route('**/api/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      if (url.pathname === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0',
        context_type: 'system', role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (url.pathname === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
      if (url.pathname === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (url.pathname === '/api/features') return route.fulfill({ json: { features: {} } })
      if (url.pathname === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (url.pathname === '/api/external-databases/articles-overview') return route.fulfill({ json: {
        items: [article], total: 1,
        counts: { unlinked: 1, linked: 0, classification_pending: 0 },
      } })
      if (url.pathname === '/api/external-databases/products/search-preview') return route.fulfill({
        json: { results: [], provider: 'none' },
      })
      if (url.pathname === '/api/catalog/ed2/manual-barcodes') {
        attempts.push(request.postDataJSON())
        return route.fulfill({ status: 409, json: {
          detail: 'De OFF-productgegevens passen niet veilig bij dit bonartikel. Er is niets opgeslagen.',
        } })
      }
      return route.fulfill({ json: {} })
    })

    await page.goto('/externe-databases-2')

    await page.getByTestId('classification-work-monitor').getByRole('button', { name: 'Identificeren' }).click()
    await page.getByTestId('external-databases-2-table')
      .locator('tbody tr', { hasText: 'AH TOETENV' }).dblclick()
    await page.getByRole('button', { name: 'Zelf zoeken in OFF' }).click()
    const input = page.getByTestId('ed2-manual-barcode-input')
    await expect(input).toBeVisible()
    await input.fill(barcode)
    await page.getByTestId('ed2-manual-barcode-save').click()
    await page.getByRole('alertdialog').getByRole('button', { name: 'OK' }).click()

    const message = page.getByTestId('ed2-manual-barcode-error')
    await expect(message).toBeVisible()
    await expect(message).toContainText('De gegevens van deze barcode komen niet voldoende overeen')
    await expect(message).toContainText('Er is niets opgeslagen')
    await expect(page.getByTestId('ed2-manual-barcode-entry').locator('p[role="alert"]')).toHaveCount(0)
    await expect(input).toHaveValue(barcode)
    expect(attempts).toEqual([{ receipt_item_id: article.id, gtin: barcode }])
  })
})


test.describe('Superuser barcode-import: zelfstandige tabel met bulkacties', () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test('inlezen, filteren, pagineren, selecties behouden en bulkgoedkeuren', async ({ page }) => {
    const sent = []
    let releaseSecond
    const secondApproval = new Promise((resolve) => { releaseSecond = resolve })
    const proposals = Array.from({ length: 12 }, (_, index) => ({
      line: index + 2,
      article: `Importartikel ${String(index).padStart(2, '0')}`,
      retailer: 'Albert Heijn',
      article_number: String(5000 + index),
      gtin: '8712345678906',
      receipt_item_id: `receipt-table-line:import-${index}`,
      product_name: `Product ${index}`,
      source: 'Winkelpagina',
      status: 'klaar',
      reason: '',
    }))
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', email: 'superuser@example.test',
        active_household_id: '0', context_type: 'system',
        role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({
        json: { total: 1176, skipped: 1164, ready: 12, blocked: 0, items: proposals },
      })
      if (path === '/api/catalog/ed2/barcode-import/approve') {
        sent.push(route.request().postDataJSON())
        if (sent.length === 2) await secondApproval
        return route.fulfill({ json: { saved: true, source: 'manual', gtin: '8712345678906' } })
      }
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2/importeren')
    await expect(page.getByRole('heading', { name: 'Barcodes importeren' })).toBeVisible()
    await expect(page.getByTestId('barcode-import-dialog')).toHaveCount(0)
    await page.getByLabel('CSV-bestand').setInputFiles({
      name: 'inhuis-artikel-classificeren-artikelen_aangevuld.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('Artikel;Winkelketen;Bonartikelnummer;Art./Barcode;Aanvulstatus\n'),
    })
    await expect(page.getByTestId('app-feedback-success-overlay')).toBeVisible()
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    const table = page.getByTestId('barcode-import-review-table')
    await expect(table.locator('tbody tr')).toHaveCount(10)
    await expect(page.getByRole('textbox', { name: 'Filter op Artikel' })).toBeVisible()
    await expect(page.getByRole('navigation', { name: 'Paginering' })).toBeVisible()
    await page.getByRole('navigation', { name: 'Paginering' }).getByRole('button', { name: '+', exact: true }).click()
    await expect(table).toContainText('Importartikel 10')
    await table.getByRole('checkbox', { name: 'Selecteer Importartikel 10 (regel 12)' }).check()
    await page.getByRole('navigation', { name: 'Paginering' }).getByRole('button', { name: '-', exact: true }).click()
    await table.getByRole('checkbox', { name: 'Selecteer Importartikel 00 (regel 2)' }).check()
    // Eén aangevinkte rij op de huidige pagina, één bewaarde selectie elders.
    // Totaal mag nooit gepresenteerd worden als aantal aangevinkte rijen op deze pagina.
    const selection = page.getByTestId('barcode-import-selection-count')
    await expect(selection).toContainText('Op deze pagina geselecteerd: 1')
    await expect(selection).toContainText('Elders geselecteerd: 1')
    await expect(selection).toContainText('Totaal: 2')
    await page.getByRole('button', { name: 'Goedkeuren', exact: true }).click()
    await expect(page.getByTestId('barcode-import-approve-confirmation-overlay')).toHaveCount(0)
    try {
      await expect.poll(() => sent.length).toBe(2)
      const progress = page.getByTestId('app-feedback-progress-overlay')
      await expect(progress).toContainText('1/2 verwerkt')
      await expect(progress).toContainText('50%')
      await expect(progress).toContainText('1 opgeslagen')
      await expect(progress).toContainText('1 resterend')
      await expect(progress).toContainText('verstreken')
    } finally {
      releaseSecond()
    }
    await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('2 barcodes opgeslagen')
    await expect(page.locator('p[role="status"]')).not.toContainText('Import verwerken...')
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    await expect(page.getByTestId('barcode-import-selection-count')).toContainText('Op deze pagina geselecteerd: 0')
    await expect(page.getByTestId('barcode-import-selection-count')).toContainText('Elders geselecteerd: 0')
    await expect(page.getByTestId('barcode-import-selection-count')).toContainText('Totaal: 0')
    await expect(table).toContainText('Goedgekeurd')
  })

  test('verrijkingsbatches herlezen live voorstellen zonder eerdere goedkeuringen te herhalen', async ({ page }) => {
    const csv = 'Exportformaat;Artikelreferentie\n'
    const writes = []
    const committed = new Set()
    const blocked = new Set()
    const reason = 'Bronartikel of bestaande identiteit is gewijzigd; exporteer opnieuw.'
    let previewReads = 0
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', email: 'superuser@example.test', active_household_id: '0',
        context_type: 'system', role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/catalog/ed2/barcode-import/preview') {
        expect(route.request().postDataJSON()).toEqual({ csv_text: csv })
        previewReads += 1
        if (previewReads === 2) return route.fulfill({ status: 503, json: { detail: 'Tijdelijk niet bereikbaar' } })
        const items = Array.from({ length: 205 }, (_, i) => {
          const line = i + 2
          const changed = committed.has(line) || blocked.has(line)
          return { line, article: `BONARTIKEL ${line}`, retailer: 'ah', article_number: String(10000 + line),
            gtin: '04006381333931', product_name: 'Bewezen product',
            status: changed ? 'geblokkeerd' : 'klaar', reason: changed ? reason : 'Broncontrole vereist.',
            external_proposal: { 'Gevonden productnaam': 'Bewezen product', Bewijsstatus: 'bewezen' } }
        })
        return route.fulfill({ json: { format: 'inhuis-artikelverrijking-v1', total: items.length,
          skipped: 0, items, ready: items.filter((item) => item.status === 'klaar').length,
          blocked: items.filter((item) => item.status === 'geblokkeerd').length, review_only: 0 } })
      }
      if (path === '/api/catalog/ed2/barcode-import/approve') {
        const payload = route.request().postDataJSON()
        expect(payload.csv_text).toBe(csv)
        expect(payload.lines).toHaveLength(100)
        expect(payload.lines.every((line) => !committed.has(line) && !blocked.has(line))).toBe(true)
        writes.push(payload.lines)
        if (writes.length === 2) {
          blocked.add(103)
          return route.fulfill({ status: 409, json: { detail: {
            code: 'enrichment_selection_changed',
            message: 'Geen enkel voorstel uit deze batch verwerkt.',
            rows: [{ line: 103, article: 'BONARTIKEL 103', reason }],
          } } })
        }
        payload.lines.forEach((line) => committed.add(line))
        if (writes.length === 1) blocked.add(102)
        return route.fulfill({ json: { saved: true, processed: 100, catalog_products_created: 0,
          items: payload.lines.map((line) => ({ line, global_product_id: `p-${line}` })) } })
      }
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2/importeren')
    await page.getByLabel('CSV-bestand').setInputFiles({ name: 'enrichment.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    const selectBatch = page.getByRole('button', { name: 'Selecteer 100 goedkeurbare voorstellen' })
    const approveButton = page.getByRole('button', { name: 'Goedkeuren', exact: true })
    const nextBatch = async () => {
      await selectBatch.click()
      await approveButton.click()
      await page.getByTestId('barcode-import-enrichment-confirmation').getByRole('button', { name: 'Goedkeuren en verwerken' }).click()
    }
    const summary = page.getByText('Ingelezen: 205', { exact: false })
    await nextBatch()
    await expect(page.getByText('Actuele controle niet beschikbaar', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'OK', exact: true }).click()
    await expect(summary).toContainText('Goedgekeurd: 100')
    await expect(summary).toContainText('Actuele controle vereist')
    await expect(approveButton).toBeDisabled()
    await expect(selectBatch).toHaveCount(0)
    await page.getByRole('button', { name: 'Opnieuw controleren' }).click()
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    await expect(summary).toContainText('Goedkeurbaar na broncontrole: 104')
    await expect(summary).toContainText('Geblokkeerd: 1')
    expect(writes).toHaveLength(1)
    await nextBatch()
    const error = page.getByTestId('app-feedback-error-overlay')
    await expect(error).toContainText('BONARTIKEL 103 (regel 103)')
    await error.getByRole('button', { name: 'OK' }).click()
    await expect(summary).toContainText('Goedgekeurd: 100')
    await expect(summary).toContainText('Geblokkeerd: 2')
    await expect(summary).toContainText('Goedkeurbaar na broncontrole: 103')
    await nextBatch()
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    await expect(summary).toContainText('Goedgekeurd: 200')
    await expect(summary).toContainText('Goedkeurbaar na broncontrole: 3')
    await expect(summary).toContainText('Geblokkeerd: 2')
    expect(writes.map((lines) => [lines[0], lines.at(-1)])).toEqual([[2, 101], [103, 202], [104, 203]])
    expect(committed.size).toBe(200)
    expect(previewReads).toBe(5)
  })

  test('extern verrijkingsbestand vereist broncontrole en verwerkt alleen goedkeurbare regels', async ({ page }) => {
    const writes = []
    let lookups = 0
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', email: 'superuser@example.test', active_household_id: '0',
        context_type: 'system', role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({ json: {
        format: 'inhuis-artikelverrijking-v1', total: 2, skipped: 0, ready: 1, blocked: 0, review_only: 1,
        items: [{ line: 2, article: 'TEST BONNAAM', retailer: 'lidl', article_number: '0001234',
          gtin: '04006381333931', product_name: 'Testproduct', status: 'review_only',
          reason: 'Extern voorstel; alleen beoordeling, geen opslag.', external_proposal: {
            'Gevonden productnaam': 'Testproduct', Bewijsstatus: 'bewezen',
            'Bron-URL': 'https://example.test/product', Onderbouwing: 'Voorbeeldbewijs',
          } }, { line: 3, article: 'EXACT BONNAAM', retailer: 'ah', article_number: '12345',
          gtin: '04006381333931', product_name: 'Bewezen product', status: 'klaar',
          reason: 'Controle door Superuser vereist.', external_proposal: {
            'Gevonden productnaam': 'Bewezen product', Bewijsstatus: 'bewezen',
            'Bron-URL': 'https://example.test/exact', Onderbouwing: '12345; 04006381333931',
          } }],
      } })
      if (path === '/api/catalog/ed2/barcode-import/approve') {
        writes.push(route.request().postDataJSON())
        return route.fulfill({ json: { saved: true, processed: 1, catalog_products_created: 1,
          items: [{ line: 3, global_product_id: 'p' }] } })
      }
      if (path === '/api/catalog/ed2/barcode-import/off-names') lookups += 1
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2/importeren')
    await page.getByLabel('CSV-bestand').setInputFiles({ name: 'inhuis-artikelverrijking-v1.csv',
      mimeType: 'text/csv', buffer: Buffer.from('Exportformaat;Artikelreferentie\n') })
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    const table = page.getByTestId('barcode-import-review-table')
    await expect(table).toContainText('Testproduct')
    await expect(table).not.toContainText('https://example.test/product')
    const evidenceRow = table.locator('tbody tr').filter({ hasText: 'TEST BONNAAM' })
    await evidenceRow.dblclick()
    const detail = page.getByTestId('barcode-import-detail')
    await expect(detail).toBeVisible()
    await expect(detail.getByRole('link', { name: /Bron openen/ })).toHaveAttribute('href', 'https://example.test/product')
    await detail.getByText('Volledige bronverantwoording', { exact: true }).click()
    await expect(detail).toContainText('Voorbeeldbewijs')
    await detail.getByRole('button', { name: 'OK', exact: true }).click()
    await table.getByRole('checkbox', { name: 'Selecteer TEST BONNAAM (regel 2)' }).check()
    await expect(page.getByRole('button', { name: 'Goedkeuren', exact: true })).toBeDisabled()
    expect(writes).toEqual([])
    await page.getByRole('button', { name: 'Selecteer alle goedkeurbare voorstellen' }).click()
    await page.getByRole('button', { name: 'Goedkeuren', exact: true }).click()
    const confirmation = page.getByTestId('barcode-import-enrichment-confirmation')
    await expect(confirmation).toBeVisible()
    expect(writes).toEqual([])
    await confirmation.getByRole('button', { name: 'Annuleren' }).click()
    await expect(confirmation).not.toBeVisible()
    expect(writes).toEqual([])
    await page.getByRole('button', { name: 'Goedkeuren', exact: true }).click()
    await confirmation.getByRole('button', { name: 'Goedkeuren en verwerken' }).click()
    await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('1 artikelidentiteiten bevestigd')
    expect(writes).toEqual([{ export_format: 'inhuis-artikelverrijking-v1', csv_text: 'Exportformaat;Artikelreferentie\n', lines: [3], confirm_evidence: true }])
    expect(lookups).toBe(0)
  })

  for (const mobile of [false, true]) {
    test(`bronconflict opent afzonderlijke details zonder selectie of opslag (${mobile ? 'mobiel' : 'desktop'})`, async ({ page }) => {
      await page.setViewportSize(mobile ? { width: 390, height: 844 } : { width: 1280, height: 900 })
      const writes = []
      const packageNote = 'Een artikelnummer en losse barcode uit de bron. Het bronbewijs is nog niet bevestigd.'
      const note = 'Broncontrole: 12345 - 04006381333931. Gevonden variant bevat extra calcium. De eerdere export noemt dezelfde code bij een ander Catalogusproduct. Controleer het oorspronkelijke merk en de verpakking. Geen barcode voorgesteld.'
      await page.route('**/api/**', async (route) => {
        const path = new URL(route.request().url()).pathname
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'test-superuser', active_household_id: '0',
          context_type: 'system', role: 'owner', is_platform_superuser: true,
          permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({ json: {
          format: 'inhuis-artikelverrijking-v1', total: 5, skipped: 0, ready: 0,
          manual_candidate: 0, blocked: 0, review_only: 4, already_linked: 1,
          items: [
            { line: 2, article: 'TEST CONFLICT', retailer: 'ah', article_number: '12345',
              receipt_item_id: 'receipt:example', conflict_barcode_hints: ['04006381333931'],
              gtin: '', status: 'review_only', reason: 'Tegenstrijdig extern bewijs; los het conflict eerst op. Geen opslag.',
              external_proposal: { Bewijsstatus: 'conflict', 'Gevonden productnaam': 'Testproduct calcium',
                Merk: 'Testmerk', Verpakking: '1 l', 'Bron-URL': 'https://example.test/product', Onderbouwing: note } },
            { line: 3, article: 'TEST ONBEKEND', retailer: 'ah', article_number: '12346',
              gtin: '', status: 'review_only', reason: 'Geen bewezen productidentiteit gevonden; geen opslag.',
              external_proposal: { Bewijsstatus: 'niet_gevonden', 'Bron-URL': 'javascript:alert(1)' } },
            { line: 4, article: 'TEST VERPAKKING', retailer: 'ah', article_number: '12347',
              receipt_item_id: 'receipt:pack', gtin: '', product_name: 'Testdrank 6-pack',
              purchase_quantity: '1', status: 'review_only', reason: 'Technische conflictreden voor de volledige bronverantwoording.',
              conflict_barcode_hints: ['04006381333931'],
              sale_package: { state: 'candidate', units_per_pack: 6 },
              component_package_review: { barcode: '04006381333931', component_claim: true,
                component_name: 'Testdrank', product_id: 'product', can_package: true, fingerprint: 'pack-review',
                package: { state: 'candidate', units_per_pack: 6, amount_per_unit: '300', unit: 'ml', total: '1800' } },
              external_proposal: { Bewijsstatus: 'conflict', Verpakking: '6-pack',
                'Bron-URL': 'https://example.test/pack', Onderbouwing: packageNote } },
            { line: 5, article: 'TEST GEEN VOORSTEL', retailer: 'ah', article_number: '',
              receipt_item_id: 'receipt:numberless', purchase_quantity: '1', gtin: '',
              status: 'review_only', reason: 'Tegenstrijdig extern bewijs; los het conflict eerst op. Geen opslag.',
              conflict_barcode_hints: [], sale_package: { state: 'unknown' },
              external_proposal: { Bewijsstatus: 'conflict', 'Gevonden productnaam': '',
                'Voorgestelde barcode': '', 'Voorgestelde Catalogusreferentie': '',
                Onderbouwing: 'Geen bonartikelnummer; meerdere mogelijke uitvoeringen.' } },
            { line: 6, article: 'TEST REEDS GEKOPPELD', retailer: 'ah', article_number: '12348',
              gtin: '04006381333931', status: 'al_gekoppeld',
              existing_catalog_gtin: '04006381333931', external_proposal: { Bewijsstatus: 'bewezen' } },
          ],
        } })
        if (path === '/api/catalog/ed2/barcode-import/approve') writes.push(route.request().postDataJSON())
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2/importeren')
      await page.getByLabel('CSV-bestand').setInputFiles({ name: 'enrichment.csv', mimeType: 'text/csv',
        buffer: Buffer.from('Exportformaat;Artikelreferentie\n') })
      const feedback = page.getByTestId('app-feedback-success-overlay')
      if (mobile) await expect(feedback).toHaveCount(0, { timeout: 10000 })
      else await feedback.getByRole('button', { name: 'OK' }).click()
      const table = page.getByTestId('barcode-import-review-table')
      const row = table.locator('tbody tr').filter({ hasText: 'TEST CONFLICT' })
      const articleCell = row.getByText('TEST CONFLICT', { exact: true })
      const checkbox = row.getByRole('checkbox')
      const detail = page.getByTestId('barcode-import-detail')
      await expect(row).toContainText('Bronconflict')
      await expect(row).not.toContainText('eerdere export')
      await expect(row).not.toContainText('Bron en bewijs')
      await checkbox.check()
      await expect(detail).toHaveCount(0)
      await expect(page.getByRole('button', { name: 'Goedkeuren', exact: true })).toBeDisabled()
      if (mobile) await articleCell.click()
      else {
        await articleCell.click()
        await expect(detail).toHaveCount(0)
        await articleCell.dblclick()
      }
      await expect(detail).toBeVisible()
      await expect(detail).toBeFocused()
      await expect(detail.locator('button').filter({ hasText: /^\s*[x×]\s*$/i })).toHaveCount(0)
      await expect(detail.locator('button[aria-label="Detail sluiten"]')).toHaveCount(0)
      await page.keyboard.press('Shift+Tab')
      await expect(detail.getByRole('button', { name: 'OK', exact: true })).toBeFocused()
      await expect(detail).toContainText('12345')
      await expect(detail).toContainText('04006381333931 (niet bevestigd)')
      const fallback = detail.getByTestId('barcode-import-conflict-workspace')
      for (const [label, action, linkName, suffix] of [
        ['Alsnog koppelen', 'identify', /Dit artikel identificeren/, '&receipt=receipt%3Aexample'],
        ['Matchen', 'match', /Dit artikel handmatig matchen/, '&receipt=receipt%3Aexample'],
        ['Ontkoppelen', 'unlink', /Zoek koppelingen bij 04006381333931/, '&barcode=04006381333931'],
      ]) {
        const button = detail.getByRole('button', { name: label, exact: true })
        await expect(button).toBeEnabled()
        await button.click()
        await expect(fallback.getByRole('link', { name: linkName })).toHaveAttribute('href',
          '/externe-databases-2?conflict_action=' + action + suffix)
        await expect(detail.getByRole('button', { name: 'Bevestigen', exact: true })).toHaveCount(0)
      }
      expect(writes).toEqual([])
      await expect(detail.getByRole('button', { name: 'Alleen dit voorstel selecteren' })).toHaveCount(0)
      await expect(detail.getByRole('link', { name: /Catalogus openen/ })).toHaveAttribute('href', '/catalogus')
      await expect(detail.getByRole('link', { name: /Bron openen/ })).toHaveAttribute('href', 'https://example.test/product')
      await detail.getByText('Volledige bronverantwoording', { exact: true }).click()
      await expect(detail.getByText(note, { exact: true })).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(detail).toHaveCount(0)
      await expect(checkbox).toBeChecked()
      await expect(row).toBeFocused()
      await page.keyboard.press('Enter')
      await expect(detail).toBeVisible()
      await detail.getByRole('button', { name: 'Niet koppelen' }).click()
      await page.getByTestId('barcode-import-delete-confirmation').getByRole('button', { name: 'Annuleren' }).click()
      await expect(row).toBeVisible()
      await expect(checkbox).toBeChecked()
      const unknown = table.locator('tbody tr').filter({ hasText: 'TEST ONBEKEND' })
      await unknown.focus()
      await page.keyboard.press('Enter')
      await expect(unknown).toContainText('Onvoldoende informatie')
      await expect(detail.getByTestId('barcode-import-short-reason')).toHaveText('Geen product vastgesteld. Barcode ontbreekt.')
      await expect(detail.getByRole('link', { name: /Bron openen/ })).toHaveCount(0)
      for (const [missingRow, receipt, reason] of [
        [unknown, '', 'Geen product vastgesteld. Barcode ontbreekt.'],
        [table.locator('tbody tr').filter({ hasText: 'TEST GEEN VOORSTEL' }), '&receipt=receipt%3Anumberless',
          'Geen product vastgesteld. Kassabonnummer en barcode ontbreken.'],
      ]) {
        await expect(missingRow).toContainText('Onvoldoende informatie')
        await detail.getByRole('button', { name: 'OK', exact: true }).click()
        await missingRow.focus()
        await page.keyboard.press('Enter')
        await expect(detail.getByTestId('barcode-import-short-reason')).toHaveText(reason)
        for (const unavailable of ['Alsnog koppelen', 'Ontkoppelen', 'Bevestigen', 'Alleen dit voorstel selecteren', 'Verwijderen uit importlijst']) {
          await expect(detail.getByRole('button', { name: unavailable, exact: true })).toHaveCount(0)
        }
        for (const [label, action, linkName] of [
          ['Identificeren', 'identify', /Dit artikel identificeren/],
          ['Matchen', 'match', /Dit artikel handmatig matchen/],
        ]) {
          await detail.getByRole('button', { name: label, exact: true }).click()
          await expect(fallback.getByRole('link', { name: linkName })).toHaveAttribute('href',
            '/externe-databases-2?conflict_action=' + action + receipt)
          await expect(detail.getByRole('button', { name: 'Bevestigen', exact: true })).toHaveCount(0)
        }
        await expect(detail.getByRole('button', { name: 'Niet koppelen', exact: true })).toBeEnabled()
      }
      await detail.getByRole('button', { name: 'Niet koppelen', exact: true }).click()
      const decline = page.getByTestId('barcode-import-delete-confirmation')
      await expect(decline).toContainText('bestaande koppelingen blijven behouden')
      await decline.getByRole('button', { name: 'Niet koppelen', exact: true }).click()
      await expect(table.locator('tbody tr').filter({ hasText: 'TEST GEEN VOORSTEL' })).toHaveCount(0)
      await expect(table.locator('tbody tr').filter({ hasText: 'TEST REEDS GEKOPPELD' })).toContainText('Al gekoppeld')
      await expect(unknown).toBeVisible()
      expect(writes).toEqual([])
      const pack = table.locator('tbody tr').filter({ hasText: 'TEST VERPAKKING' })
      await pack.focus()
      await page.keyboard.press('Enter')
      await expect(detail.getByTestId('barcode-import-short-reason')).toHaveText('Volgens de bron hoort de barcode bij één stuk, niet bij de verkoopverpakking.')
      await expect(detail.getByText('6 × 300 ml (totaal 1800 ml) (bronvoorstel)', { exact: true })).toBeVisible()
      await expect(detail.getByText('Barcode per stuk (bron)', { exact: true })).toBeVisible()
      await expect(detail.getByText('Gekocht aantal', { exact: true })).toBeVisible()
      await expect(detail.getByText(packageNote, { exact: true })).toBeHidden()
      await expect(detail.getByText('Verpakking volgens bron: 6-pack', { exact: true })).toBeHidden()
      await expect(detail.getByRole('button', { name: 'Koppelen met verpakkingsfactor' })).toBeEnabled()
      for (const label of ['Matchen', 'Ontkoppelen', 'Niet koppelen']) {
        await expect(detail.getByRole('button', { name: label, exact: true })).toBeEnabled()
      }
      await expect(detail.getByLabel('Aantal per verpakking')).toHaveCount(0)
      await detail.getByRole('button', { name: 'Koppelen met verpakkingsfactor' }).click()
      await expect(detail.getByLabel('Aantal per verpakking')).toHaveValue('6')
      await expect(detail.getByLabel('Inhoud per stuk')).toHaveValue('300')
      await expect(detail.getByRole('button', { name: 'Bevestigen', exact: true })).toBeEnabled()
      await detail.getByText('Volledige bronverantwoording', { exact: true }).click()
      await expect(detail.getByText(packageNote, { exact: true })).toBeVisible()
      await detail.getByRole('button', { name: 'OK', exact: true }).click()
      expect(writes).toEqual([])
      if (!mobile) {
        // A handoff leaves the original CSV in place, but invalidates its
        // preview. The actual workspaces are exercised in the case below.
        await page.context().route('**/externe-databases-2?conflict_action=identify&receipt=receipt%3Aexample',
          (route) => route.fulfill({ contentType: 'text/html', body: '<title>Werkgebied</title>' }))
        await row.dblclick()
        await detail.getByRole('button', { name: 'Alsnog koppelen', exact: true }).click()
        const popupEvent = page.waitForEvent('popup')
        await detail.getByRole('link', { name: /Dit artikel identificeren/ }).click()
        const popup = await popupEvent
        await popup.waitForURL(/conflict_action=identify/)
        await expect(page.getByRole('button', { name: 'Opnieuw controleren' })).toBeVisible()
        await expect(row).toBeVisible()
        await expect(page.getByRole('button', { name: 'Goedkeuren', exact: true })).toBeDisabled()
        await popup.close()
        expect(writes).toEqual([])
      }
    })
  }

  for (const action of ['link', 'match', 'unlink', 'decline']) {
    test(`bronconflict: bewuste actie ${action} via detail`, async ({ page }) => {
      const writes = []
      const targets = [2, 3].map((id) => ({ id: `receipt:${id}`, article: `TEST GEKOPPELD ${id}`,
        retailer: 'ah', article_number: `1234${id}`, product_id: 'p', product_name: 'TEST CATALOGUS',
        gtin: '04006381333931', pending: id === 2, can_match: id === 3 && action !== 'unlink' && action !== 'decline',
        can_unlink: action !== 'decline' }))
      const available = { can_link: action === 'link' || action === 'unlink',
        can_match: action === 'link' || action === 'match', can_unlink: action !== 'decline' }
      const csv = 'Exportformaat;Artikelreferentie\n'
      await page.route('**/api/**', async (route) => {
        const path = new URL(route.request().url()).pathname
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'test-superuser', active_household_id: '0', context_type: 'system', role: 'owner',
          is_platform_superuser: true, permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
        if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({ json: {
          format: 'inhuis-artikelverrijking-v1', total: 1, skipped: 0, ready: 0, blocked: 0, review_only: 1,
          items: [{ line: 2, article: 'TEST BRON', retailer: 'ah', article_number: '12345', gtin: '',
            receipt_item_id: 'receipt:source', status: 'review_only', reason: 'Bronconflict', external_proposal: { Bewijsstatus: 'conflict' },
            conflict_review: { barcode: '04006381333931', product_id: 'p', product_name: 'TEST CATALOGUS', fingerprint: 'review', ...available, targets } }],
        } })
        if (path === '/api/catalog/ed2/barcode-import/approve') {
          writes.push(route.request().postDataJSON())
          return route.fulfill({ json: { saved: true, processed: 1, catalog_products_created: 0,
            items: [{ line: 2, global_product_id: 'p', decision: action, unlinked_articles: 1 }] } })
        }
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2/importeren')
      await page.getByLabel('CSV-bestand').setInputFiles({ name: 'enrichment.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
      await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
      const row = page.getByTestId('barcode-import-review-table').locator('tbody tr').filter({ hasText: 'TEST BRON' })
      await row.dblclick()
      const detail = page.getByTestId('barcode-import-detail')
      await expect(detail.getByText(/TEST GEKOPPELD 2/)).toBeHidden()
      await expect(detail.getByText(/TEST GEKOPPELD 3/)).toBeHidden()
      await detail.getByText('Volledige bronverantwoording', { exact: true }).click()
      await expect(detail.getByText(/TEST GEKOPPELD 2/)).toBeVisible()
      await expect(detail.getByText(/TEST GEKOPPELD 3/)).toBeVisible()
      await detail.getByText('Volledige bronverantwoording', { exact: true }).click()
      for (const [key, name] of [['can_link', 'Alsnog koppelen'], ['can_match', 'Matchen'], ['can_unlink', 'Ontkoppelen']]) {
        const button = detail.getByRole('button', { name, exact: true })
        await expect(button).toBeEnabled()
        if (!available[key]) {
          await button.click()
          await expect(detail.getByTestId('barcode-import-conflict-workspace')).toBeVisible()
          await expect(detail.getByRole('button', { name: 'Bevestigen', exact: true })).toHaveCount(0)
        }
      }
      await expect(detail.getByRole('button', { name: 'Niet koppelen' })).toBeEnabled()
      const label = { link: 'Alsnog koppelen', match: 'Matchen', unlink: 'Ontkoppelen', decline: 'Niet koppelen' }[action]
      await detail.getByRole('button', { name: label, exact: true }).click()
      if (action === 'decline') {
        await page.getByTestId('barcode-import-delete-confirmation').getByRole('button', { name: 'Niet koppelen' }).click()
        await expect(row).toHaveCount(0)
        expect(writes).toEqual([])
        return
      }
      if (action === 'match') {
        await expect(detail.getByRole('radio', { name: /TEST GEKOPPELD 2/ })).toBeDisabled()
        await detail.getByRole('radio', { name: /TEST GEKOPPELD 3/ }).check()
      }
      if (action === 'unlink') await detail.getByRole('checkbox', { name: /TEST GEKOPPELD 2/ }).check()
      await detail.getByRole('button', { name: 'Bevestigen', exact: true }).click()
      const confirm = page.getByTestId('barcode-import-conflict-confirmation')
      expect(writes).toEqual([])
      await confirm.getByRole('button', { name: label, exact: true }).click()
      await expect(page.getByTestId('app-feedback-success-overlay')).toBeVisible()
      expect(writes).toEqual([{ export_format: 'inhuis-artikelverrijking-v1', csv_text: csv, lines: [2],
        confirm_evidence: true, conflict_action: action, conflict_fingerprint: 'review',
        conflict_target_ids: action === 'link' ? [] : [`receipt:${action === 'unlink' ? 2 : 3}`] }])
    })
  }

  test('bronconflict opent het exacte bonartikel, handmatig matchen en veilig zoeken naar ontkoppeling', async ({ page }) => {
    const source = { id: 'receipt-table-line:source', receipt_line_text: 'TEST MULTIPACK', retailer_code: 'ah',
      receipt_article_number: '12345', identity_status: 'not_identified', link_status: 'unlinked',
      article_code: '', manual_barcode: '' }
    const target = { id: 'receipt-table-line:target', receipt_line_text: 'TEST BEVESTIGDE VERPAKKING', retailer_code: 'ah',
      receipt_article_number: '12346', identity_status: 'catalog_linked', link_status: 'linked',
      article_code: '4006381333931', identity_catalog_product_id: 'product', catalog_product_id: 'product',
      off_link_id: 'off-link' }
    const pending = { ...target, id: 'receipt-table-line:pending', receipt_line_text: 'TEST WACHTEND',
      identity_status: 'review', link_status: 'classification_pending' }
    const writes = []
    const paths = []
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      paths.push(path)
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0',
        context_type: 'system', role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/maintenance/status') return route.fulfill({ json: { state: 'normal' } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/external-databases/articles-overview') return route.fulfill({ json: {
        items: [source, target, pending], total: 3, counts: { unlinked: 1, linked: 1, classification_pending: 1 },
      } })
      if (path === '/api/external-databases/products/search-preview') return route.fulfill({ json: { items: [], results: [] } })
      if (path === '/api/catalog/ed2/manual-receipt-match/confirm') {
        writes.push(route.request().postDataJSON())
        return route.fulfill({ json: { ok: true, linked: 1 } })
      }
      if (path === '/api/catalog/ed2/manual-receipt-match/finish') return route.fulfill({ json: { ok: true } })
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2?conflict_action=identify&receipt=receipt-table-line%3Asource')
    const table = page.getByTestId('external-databases-2-table')
    await expect(table).toContainText('TEST MULTIPACK')
    await expect(table).not.toContainText('TEST BEVESTIGDE VERPAKKING')
    await expect(table.getByRole('button', { name: 'Filter op Artikel', exact: true })).toContainText('TEST MULTIPACK')
    await expect(page.getByRole('textbox', { name: 'Barcode handmatig invoeren' })).toHaveValue('')
    expect(writes).toEqual([])
    await page.goto('/externe-databases-2?conflict_action=unlink&barcode=04006381333931')
    await expect(table).toContainText('TEST BEVESTIGDE VERPAKKING')
    await expect(table).not.toContainText('TEST MULTIPACK')
    await expect(page.getByRole('button', { name: 'Ontkoppelen', exact: true })).toBeDisabled()
    expect(writes).toEqual([])
    await page.goto('/externe-databases-2?conflict_action=identify')
    await expect(table).toContainText('TEST MULTIPACK')
    await expect(table.getByRole('button', { name: 'Filter op Artikel', exact: true })).toContainText('Filter')
    await page.goto('/externe-databases-2?conflict_action=match')
    await expect(page.getByTestId('ed2-match-left-table')).toContainText('TEST MULTIPACK')
    await expect(page.getByTestId('ed2-match-left-table').getByRole('checkbox', { name: /Selecteer links TEST MULTIPACK/ })).not.toBeChecked()
    expect(writes).toEqual([])
    await page.goto('/externe-databases-2?conflict_action=match&receipt=receipt-table-line%3Asource')
    const left = page.getByTestId('ed2-match-left-table')
    const right = page.getByTestId('ed2-match-right-table')
    await expect(left).toContainText('TEST MULTIPACK')
    await expect(left.getByRole('checkbox', { name: /Selecteer links TEST MULTIPACK/ })).toBeChecked()
    await expect(right).toContainText('TEST BEVESTIGDE VERPAKKING')
    await expect(right).not.toContainText('TEST WACHTEND')
    expect(paths.filter((path) => path.includes('/bonnamen-matchen/progress'))).toEqual([])
    expect(writes).toEqual([])
    await right.getByRole('checkbox', { name: /Selecteer rechts TEST BEVESTIGDE VERPAKKING/ }).check()
    await page.getByRole('button', { name: 'Bonartikel matchen', exact: true }).click()
    await page.getByTestId('ed2-manual-match-confirm').getByRole('button', { name: 'Match bevestigen' }).click()
    await expect.poll(() => writes.length).toBe(1)
    expect(writes[0]).toEqual({ source_receipt_item_id: source.id, target_receipt_item_id: target.id, defer_recognition: true })
  })

  test('nummerloze externe kandidaten vereisen een bewuste gezamenlijke handmatige bevestiging', async ({ page }) => {
    const writes = []
    let lookups = 0
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0',
        context_type: 'system', role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({ json: {
        format: 'inhuis-artikelverrijking-v1', total: 3, skipped: 0, ready: 2, blocked: 0, review_only: 1,
        items: [
          ...[2, 3].map((line) => ({
            line, article: `TEST JUMBO ${line}`, retailer: 'jumbo', article_number: '',
            gtin: '04006381333931', product_name: 'Testproduct', status: 'klaar',
            requires_numberless_confirmation: true, external_proposal: {
              'Gevonden productnaam': 'Testproduct', Bewijsstatus: 'kandidaat',
              'Bron-URL': 'https://example.test/product', Onderbouwing: 'Productvariant ter controle',
            },
          })),
          { line: 4, article: 'ONZEKER', retailer: 'jumbo', article_number: '',
            gtin: '', status: 'review_only', external_proposal: { Bewijsstatus: 'niet_gevonden' } },
        ],
      } })
      if (path === '/api/catalog/ed2/barcode-import/approve') {
        writes.push(route.request().postDataJSON())
        return route.fulfill({ json: { saved: true, processed: 2, catalog_products_created: 1,
          items: [{ line: 2, global_product_id: 'p' }, { line: 3, global_product_id: 'p' }] } })
      }
      if (path === '/api/catalog/ed2/barcode-import/off-names') lookups += 1
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2/importeren')
    await page.getByLabel('CSV-bestand').setInputFiles({ name: 'inhuis-artikelverrijking-v1.csv',
      mimeType: 'text/csv', buffer: Buffer.from('Exportformaat;Artikelreferentie\n') })
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    const table = page.getByTestId('barcode-import-review-table')
    await expect(table.getByText('Handmatig te bevestigen', { exact: true })).toHaveCount(2)
    await expect(table.getByText('Bewijsstatus (extern): kandidaat', { exact: true })).toHaveCount(0)
    await table.locator('tbody tr').filter({ hasText: 'TEST JUMBO 2' }).dblclick()
    await expect(page.getByTestId('barcode-import-detail')).toContainText('Kandidaat (nog niet bevestigd)')
    await page.getByTestId('barcode-import-detail').getByRole('button', { name: 'OK', exact: true }).click()
    await page.getByRole('button', { name: 'Selecteer alle goedkeurbare voorstellen' }).click()
    await expect(table.getByRole('checkbox', { name: 'Selecteer ONZEKER (regel 4)' })).not.toBeChecked()
    await page.getByRole('button', { name: 'Goedkeuren', exact: true }).click()
    const confirmation = page.getByTestId('barcode-import-enrichment-confirmation')
    await expect(confirmation).toContainText('2 artikel(en) zonder bonartikelnummer')
    await expect(confirmation).toContainText('oorspronkelijke aankoop')
    expect(writes).toEqual([])
    await confirmation.getByRole('button', { name: 'Annuleren' }).click()
    expect(writes).toEqual([])
    await page.getByRole('button', { name: 'Goedkeuren', exact: true }).click()
    await confirmation.getByRole('button', { name: 'Goedkeuren en verwerken' }).click()
    await expect(page.getByTestId('app-feedback-success-overlay')).toContainText('2 artikelidentiteiten bevestigd')
    expect(writes).toEqual([{ export_format: 'inhuis-artikelverrijking-v1', csv_text: 'Exportformaat;Artikelreferentie\n',
      lines: [2, 3], confirm_evidence: true, confirm_numberless_identity: true }])
    expect(lookups).toBe(0)
  })

  test('genummerde kandidaten alleen individueel bevestigen en bestaande koppelingen behouden', async ({ page }) => {
    const csv = 'Exportformaat;Artikelreferentie\n'
    const writes = []
    const committed = new Set()
    let lookups = 0
    const candidate = (line) => ({
      line, article: `TEST KANDIDAAT ${line}`, retailer: 'ah', article_number: String(12340 + line),
      gtin: '04006381333931', product_name: 'Testproduct', status: 'manual_candidate',
      reason: 'Kandidaat: individueel te bevestigen',
      external_proposal: { 'Gevonden productnaam': 'Testproduct', Bewijsstatus: 'kandidaat', Verpakking: '150 g',
        'Bron-URL': 'https://example.test/product', Onderbouwing: 'Exacte broncombinatie ter controle' },
    })
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0',
        context_type: 'system', role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/action-buttons') return route.fulfill({ json: { items: [] } })
      if (path === '/api/catalog/ed2/barcode-import/preview') {
        expect(route.request().postDataJSON()).toEqual({ csv_text: csv })
        const items = [candidate(2), candidate(3),
          { ...candidate(4), article: 'TEST BEWEZEN', status: 'klaar',
            external_proposal: { 'Gevonden productnaam': 'Testproduct', Bewijsstatus: 'bewezen' } },
          { ...candidate(5), article: 'TEST CONFLICT', status: 'review_only',
            reason: 'Tegenstrijdig extern bewijs; los het conflict eerst op. Geen opslag.',
            external_proposal: { Bewijsstatus: 'conflict' } },
          { ...candidate(6), article: 'TEST BESTAAND', status: 'geblokkeerd',
            reason: 'Bronartikel of bestaande identiteit is gewijzigd; exporteer opnieuw.' },
        ].map((row) => committed.has(row.line) ? { ...row, status: 'geblokkeerd' } : row)
        return route.fulfill({ json: { format: 'inhuis-artikelverrijking-v1', total: items.length,
          skipped: 0, items, ready: items.filter((row) => row.status === 'klaar').length,
          manual_candidate: items.filter((row) => row.status === 'manual_candidate').length,
          blocked: items.filter((row) => row.status === 'geblokkeerd').length, review_only: 1 } })
      }
      if (path === '/api/catalog/ed2/barcode-import/approve') {
        const payload = route.request().postDataJSON()
        writes.push(payload)
        expect(payload.lines).toHaveLength(1)
        expect(committed.has(payload.lines[0])).toBe(false)
        committed.add(payload.lines[0])
        return route.fulfill({ json: { saved: true, processed: 1, catalog_products_created: 0,
          items: [{ line: payload.lines[0], global_product_id: 'p' }] } })
      }
      if (path === '/api/catalog/ed2/barcode-import/off-names') lookups += 1
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2/importeren')
    await page.getByLabel('CSV-bestand').setInputFiles({ name: 'enrichment.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    const table = page.getByTestId('barcode-import-review-table')
    const approveButton = page.getByRole('button', { name: 'Goedkeuren', exact: true })
    const confirmation = page.getByTestId('barcode-import-enrichment-confirmation')
    const first = table.getByRole('checkbox', { name: 'Selecteer TEST KANDIDAAT 2 (regel 2)' })
    const second = table.getByRole('checkbox', { name: 'Selecteer TEST KANDIDAAT 3 (regel 3)' })
    const proven = table.getByRole('checkbox', { name: 'Selecteer TEST BEWEZEN (regel 4)' })
    const conflict = table.getByRole('checkbox', { name: 'Selecteer TEST CONFLICT (regel 5)' })
    const existing = table.getByRole('checkbox', { name: 'Selecteer TEST BESTAAND (regel 6)' })
    await expect(page.getByText('Kandidaten individueel te bevestigen: 2', { exact: false })).toBeVisible()
    await table.locator('tbody tr').filter({ hasText: 'TEST KANDIDAAT 2' }).dblclick()
    const candidateDetail = page.getByTestId('barcode-import-detail')
    await expect(candidateDetail).toContainText('nog niet bevestigd')
    await candidateDetail.getByRole('button', { name: 'Alleen dit voorstel selecteren' }).click()
    await expect(first).toBeChecked()
    await expect(approveButton).toBeEnabled()
    expect(writes).toEqual([])
    await page.getByRole('button', { name: 'Selecteer alle goedkeurbare voorstellen' }).click()
    await expect(proven).toBeChecked()
    await expect(first).not.toBeChecked()
    await expect(second).not.toBeChecked()
    await first.check()
    await expect(approveButton).toBeDisabled()
    await expect(page.getByTestId('barcode-import-selection-count')).toContainText('Selecteer één kandidaat afzonderlijk.')
    await proven.uncheck()
    await second.check()
    await expect(approveButton).toBeDisabled()
    await second.uncheck()
    await conflict.check()
    await expect(approveButton).toBeDisabled()
    await conflict.uncheck()
    await existing.check()
    await expect(approveButton).toBeDisabled()
    await existing.uncheck()
    await approveButton.click()
    await expect(confirmation).toContainText('12342')
    await expect(confirmation).toContainText('04006381333931')
    await expect(confirmation).toContainText('150 g')
    await expect(confirmation).toContainText('https://example.test/product')
    await confirmation.getByRole('button', { name: 'Annuleren' }).click()
    expect(writes).toEqual([])
    await approveButton.click()
    await confirmation.getByRole('button', { name: 'Kandidaat bevestigen en verwerken' }).click()
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    await expect(first).toBeDisabled()
    await expect(page.getByText('Kandidaten individueel te bevestigen: 1', { exact: false })).toBeVisible()
    await expect(page.getByText('Goedgekeurd: 1', { exact: false })).toBeVisible()
    expect(writes).toEqual([{ export_format: 'inhuis-artikelverrijking-v1', csv_text: csv, lines: [2],
      confirm_evidence: true, confirm_candidate_identity: true }])
    expect(lookups).toBe(0)
  })

  for (const mobile of [false, true]) {
    test(`concrete importstatus en veilige vervolgacties (${mobile ? 'mobiel' : 'desktop'})`, async ({ page }) => {
      await page.setViewportSize(mobile ? { width: 390, height: 844 } : { width: 1280, height: 900 })
      const writes = []
      const reason = 'De voorgestelde barcode wijkt af van de bestaande registratie.'
      const next = 'Vergelijk de voorgestelde en bestaande barcode.'
      const csv = 'Exportformaat;Artikelreferentie\n'
      const base = { retailer: 'ah', article_number: '12345', gtin: '04006381333931',
        existing_catalog_gtin: '8712345678906', receipt_item_id: 'receipt:example',
        external_proposal: { Bewijsstatus: 'bewezen', 'Gevonden productnaam': 'Testproduct' } }
      await page.route('**/api/**', async (route) => {
        const path = new URL(route.request().url()).pathname
        if (path === '/api/session') return route.fulfill({ json: {
          user_id: 'test-superuser', active_household_id: '0', context_type: 'system', role: 'owner',
          is_platform_superuser: true, permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
        } })
        if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
        if (path === '/api/features') return route.fulfill({ json: { features: {} } })
        if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({ json: {
          format: 'inhuis-artikelverrijking-v1', total: 2, skipped: 0, ready: 0, manual_candidate: 0,
          blocked: 1, review_only: 0, items: [
            { ...base, line: 2, article: 'TEST AFWIJKING', status: 'geblokkeerd', reason,
              issue: { code: 'barcode_diff', label: 'Bestaande barcode wijkt af', next_step: next, workspaces: ['identify', 'catalog'] } },
            { ...base, line: 3, article: 'TEST GEKOPPELD', existing_catalog_gtin: base.gtin,
              status: 'al_gekoppeld', reason: 'Inmiddels gekoppeld in Artikelbeheer; dit importvoorstel wordt niet opnieuw verwerkt.' },
          ],
        } })
        if (path === '/api/catalog/ed2/barcode-import/approve') writes.push(route.request().postDataJSON())
        return route.fulfill({ json: {} })
      })
      await page.goto('/externe-databases-2/importeren')
      await page.getByLabel('CSV-bestand').setInputFiles({ name: 'enrichment.csv', mimeType: 'text/csv', buffer: Buffer.from(csv) })
      const feedback = page.getByTestId('app-feedback-success-overlay')
      if (mobile) await expect(feedback).toHaveCount(0, { timeout: 10000 })
      else await feedback.getByRole('button', { name: 'OK' }).click()
      const table = page.getByTestId('barcode-import-review-table')
      const blocked = table.locator('tbody tr').filter({ hasText: 'TEST AFWIJKING' })
      const linked = table.locator('tbody tr').filter({ hasText: 'TEST GEKOPPELD' })
      const detail = page.getByTestId('barcode-import-detail')
      await expect(blocked).toContainText('Bestaande barcode wijkt af')
      await expect(blocked).not.toContainText(reason)
      await expect(linked).toContainText('Al gekoppeld')
      await expect(linked.getByRole('checkbox')).toBeDisabled()
      await blocked.getByRole('checkbox').check()
      await expect(page.getByRole('button', { name: 'Goedkeuren', exact: true })).toBeDisabled()
      const openRow = async (row, name) => {
        const cell = row.getByText(name, { exact: true })
        if (mobile) await cell.click()
        else await cell.dblclick()
      }
      await openRow(blocked, 'TEST AFWIJKING')
      await expect(detail.getByText(reason, { exact: true })).toBeVisible()
      await expect(detail.getByText(reason, { exact: true })).toHaveCount(1)
      await detail.getByText('Volledige bronverantwoording', { exact: true }).click()
      await expect(detail.getByText(reason, { exact: true })).toHaveCount(1)
      await expect(detail.getByText('Externe bewijsstatus: Bewezen volgens externe bron', { exact: true })).toBeVisible()
      await expect(detail.getByTestId('barcode-import-issue')).toContainText(next)
      await expect(detail.getByRole('link', { name: /Identificeren openen/ })).toHaveAttribute('href',
        '/externe-databases-2?conflict_action=identify&receipt=receipt%3Aexample')
      await expect(detail.getByRole('link', { name: /Catalogus openen/ })).toHaveAttribute('href', '/catalogus')
      await expect(detail.getByRole('button', { name: 'Alleen dit voorstel selecteren' })).toHaveCount(0)
      await detail.getByRole('button', { name: 'OK', exact: true }).click()
      await expect(blocked.getByRole('checkbox')).toBeChecked()
      await openRow(linked, 'TEST GEKOPPELD')
      await expect(detail).toContainText('dit importvoorstel wordt niet opnieuw verwerkt')
      await expect(detail.getByTestId('barcode-import-issue')).toHaveCount(0)
      await expect(detail.getByRole('button', { name: 'Alleen dit voorstel selecteren' })).toHaveCount(0)
      await detail.getByRole('button', { name: 'OK', exact: true }).click()
      expect(writes).toEqual([])
    })
  }

  test('geblokkeerde voorstellen kunnen alleen uit de importlijst verwijderd worden', async ({ page }) => {
    let saves = 0
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0', context_type: 'system',
        role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({ json: {
        total: 1, skipped: 0, ready: 0, blocked: 1,
        items: [{ line: 2, article: 'Geblokkeerd artikel', retailer: 'Lidl',
          article_number: '987', gtin: '1234567', product_name: '', source: '',
          receipt_item_id: '', status: 'geblokkeerd', reason: 'Ongeldige barcode' }],
      } })
      if (path === '/api/catalog/ed2/barcode-import/approve') {
        saves += 1
        return route.fulfill({ status: 500, json: { detail: 'Niet toegestaan' } })
      }
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2/importeren')
    await page.getByLabel('CSV-bestand').setInputFiles({
      name: 'inhuis-artikel-classificeren-artikelen_aangevuld.csv',
      mimeType: 'text/csv', buffer: Buffer.from('Artikel;Winkelketen\n'),
    })
    await expect(page.getByTestId('app-feedback-success-overlay')).toBeVisible()
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    const table = page.getByTestId('barcode-import-review-table')
    await expect(table).toContainText('Geblokkeerd artikel')
    await table.getByRole('checkbox', { name: 'Selecteer Geblokkeerd artikel (regel 2)' }).check()
    await expect(page.getByRole('button', { name: 'Goedkeuren', exact: true })).toBeDisabled()
    await page.getByRole('button', { name: 'Verwijderen', exact: true }).click()
    await page.getByTestId('barcode-import-delete-confirmation-overlay')
      .getByRole('button', { name: 'Verwijderen' }).click()
    await expect(table).not.toContainText('Geblokkeerd artikel')
    expect(saves).toBe(0)
  })

  test('selectieteller onderscheidt huidige pagina en verborgen selectie; wissen maakt alles leeg', async ({ page }) => {
    const proposals = Array.from({ length: 12 }, (_, index) => ({
      line: index + 2, article: `Product ${String(index).padStart(2, '0')}`,
      retailer: 'Albert Heijn', article_number: String(index + 1),
      gtin: '8712345678906', receipt_item_id: `receipt-${index}`,
      product_name: 'Testproduct', source: 'Winkelpagina', status: 'klaar', reason: '',
    }))
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname
      if (path === '/api/session') return route.fulfill({ json: {
        user_id: 'test-superuser', active_household_id: '0', context_type: 'system',
        role: 'owner', is_platform_superuser: true,
        permissions: { 'platform.system_household.access': true, 'platform.external_products.link_existing': true },
      } })
      if (path === '/api/onboarding') return route.fulfill({ json: { onboarding_status: 'completed' } })
      if (path === '/api/features') return route.fulfill({ json: { features: {} } })
      if (path === '/api/catalog/ed2/barcode-import/preview') return route.fulfill({
        json: { total: 12, skipped: 0, ready: 12, blocked: 0, items: proposals },
      })
      return route.fulfill({ json: {} })
    })
    await page.goto('/externe-databases-2/importeren')
    await page.getByLabel('CSV-bestand').setInputFiles({
      name: 'inhuis-artikel-classificeren-artikelen_aangevuld.csv',
      mimeType: 'text/csv', buffer: Buffer.from('Artikel;Winkelketen\\n'),
    })
    await page.getByTestId('app-feedback-success-overlay').getByRole('button', { name: 'OK' }).click()
    const table = page.getByTestId('barcode-import-review-table')
    await table.getByRole('checkbox', { name: 'Selecteer Product 00 (regel 2)' }).check()
    await page.getByRole('navigation', { name: 'Paginering' }).getByRole('button', { name: '+' }).click()
    await table.getByRole('checkbox', { name: 'Selecteer Product 10 (regel 12)' }).check()
    await table.getByRole('checkbox', { name: 'Selecteer Product 11 (regel 13)' }).check()
    const count = page.getByTestId('barcode-import-selection-count')
    await expect(count).toContainText('Op deze pagina geselecteerd: 2')
    await expect(count).toContainText('Elders geselecteerd: 1')
    await expect(count).toContainText('Totaal: 3')
    await expect(page.getByRole('button', { name: 'Selectie wissen' })).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'Terug naar Artikelbeheer' })).toHaveCount(0)
    await table.getByRole('checkbox', { name: 'Selecteer Product 10 (regel 12)' }).uncheck()
    await table.getByRole('checkbox', { name: 'Selecteer Product 11 (regel 13)' }).uncheck()
    await expect(count).toContainText('Op deze pagina geselecteerd: 0')
    await expect(count).toContainText('Elders geselecteerd: 1')
    await expect(count).toContainText('Totaal: 1')
    await page.getByRole('navigation', { name: 'Paginering' }).getByRole('button', { name: '-' }).click()
    await table.getByRole('checkbox', { name: 'Selecteer Product 00 (regel 2)' }).uncheck()
    await expect(count).toContainText('Totaal: 0')
  })
})

