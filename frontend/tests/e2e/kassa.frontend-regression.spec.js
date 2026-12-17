import './receipt-lifecycle-release-b.frontend-regression.js'
import './kassa-duplicate.frontend-regression.js'
import { test, expect } from '@playwright/test';
import {
  attachConsoleErrorCollector,
  expectAnyVisible,
  expectNoConsoleErrors,
  expectRouteLoads,
} from './helpers/rezzervAssertions.js';

test.describe('Kassa frontend-regressie', () => {
  test('Kassa hoofdscherm laadt zonder frontendcorruptie', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page);

    await expectRouteLoads(page, '/kassa', [
      'Kassa',
      'Kassabon',
      'Bon',
      'Upload',
      'Inlezen',
    ]);

    await expectAnyVisible(page, [
      'Kassa',
      'Kassabon',
      'Upload',
      'Voorbewerkt',
      'Bonregels',
      'Status',
    ], 'Kassa kernlabels');

    await expect(page.getByRole('button', { name: 'Inleeskwaliteit' })).toHaveCount(0);
    await expect(page.getByTestId('kassa-parse-quality-diagnostics')).toHaveCount(0);
    await expectNoConsoleErrors(consoleErrors);
  });

  test('Kassa nieuw-route blijft naar dezelfde flow leiden', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page);

    await expectRouteLoads(page, '/kassa/nieuw', [
      'Bon toevoegen',
      'Sleep hier je kassabon',
      'Bestanden kiezen',
      'Camera openen',
    ]);

    await expect(page.locator('body')).toContainText(/Bon toevoegen|Sleep hier je kassabon|Bestanden kiezen|Camera openen/i);
    await expect(page.getByRole('button', { name: 'Inleeskwaliteit' })).toHaveCount(0);
    await expect(page.getByTestId('kassa-parse-quality-diagnostics')).toHaveCount(0);
    await expectNoConsoleErrors(consoleErrors);
  });
});

// Exercise the real rendered components with a deterministic API fixture.
// PostgreSQL selection is independently covered by the historical selftest.
for (const mobile of [false, true]) {
  test(`A6 ${mobile ? 'mobiel' : 'desktop'}: financiële raadpleeglijst blijft gescheiden`, async ({ page }) => {
    await page.setViewportSize(mobile ? { width: 390, height: 844 } : { width: 1280, height: 900 })
    const session = {
      user: { id: 'a6-admin', email: 'admin@example.test' },
      user_id: 'a6-admin', context_type: 'regular', active_household_id: 'a6-household',
      role: 'admin', display_role: 'admin', permissions: { 'article.create': true },
    }
    const normal = {
      id: 'a6-normal', receipt_table_id: 'a6-normal', store_name: 'Albert Heijn',
      purchase_at: '2026-12-17T16:00:00', total_amount: 11.27, currency: 'EUR',
      line_count: 3, inbox_status: 'Gecontroleerd', po_norm_status_label: 'Gecontroleerd',
    }
    const requests = []
    const writes = []
    let delayedActive = false
    let releaseOld
    let oldStarted
    const oldRequestStarted = new Promise((resolve) => { oldStarted = resolve })
    const oldResponse = new Promise((resolve) => { releaseOld = resolve })
    await page.route('**/api/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      const path = url.pathname
      if (request.method() !== 'GET' && path !== '/api/session/heartbeat') writes.push(path)
      let body = { items: [] }
      if (path === '/api/session') body = session
      if (path === '/api/household') body = { ...session, id: 'a6-household' }
      if (path === '/api/kassa/receipts-page') {
        const history = url.searchParams.get('financially_handled') === 'true'
        requests.push({ history, initialize: url.searchParams.get('initialize') })
        if (!mobile && delayedActive && !history) {
          delayedActive = false
          oldStarted()
          await oldResponse
        }
        body = {
          items: history ? [] : [normal], total: history ? 0 : 1,
          page: 1, page_size: 10, counts: { 'Controle nodig': 0, Gecontroleerd: history ? 0 : 1 },
        }
      }
      await route.fulfill({ json: body })
    })
    await page.goto(mobile ? '/kassa?view=bonnen' : '/kassa')
    const row = page.getByTestId(mobile ? 'mobile-kassa-receipt-a6-normal' : 'kassa-row-a6-normal')
    const toggle = page.getByTestId(mobile ? 'mobile-kassa-financial-history' : 'kassa-financial-history')
    const count = page.getByTestId(mobile ? 'mobile-kassa-financial-count' : 'kassa-financial-count')
    await expect(row).toBeVisible()
    await expect(toggle).toBeEnabled()
    if (!mobile) {
      delayedActive = true
      await page.evaluate(() => window.dispatchEvent(new Event('focus')))
      await oldRequestStarted
    }
    try {
      await toggle.click()
      await expect(count).toHaveText('Aantal financieel afgehandelde bonnen: 0')
      await expect(row).toHaveCount(0)
      await expect(page.getByText('Geen financieel afgehandelde bonnen gevonden.')).toBeVisible()
      for (const name of ['Goedkeuren', 'Verwijderen', 'Bestanden kiezen', 'Camera openen', 'Bonbestand uploaden', 'Nieuwe scan']) {
        await expect(page.getByRole('button', { name, exact: true })).toHaveCount(0)
      }
      if (!mobile) {
        // Keep the old active refresh blocked until a NEW history focus
        // response has arrived. Releasing it first made the old shared
        // guard race against this test and hid a real missed refresh.
        const historyRequestsBefore = requests.filter((request) => request.history).length
        expect(historyRequestsBefore).toBeGreaterThan(0)
        const refreshed = page.waitForResponse((response) =>
          new URL(response.url()).pathname === '/api/kassa/receipts-page' &&
          new URL(response.url()).searchParams.get('financially_handled') === 'true')
        await page.evaluate(() => window.dispatchEvent(new Event('focus')))
        const historyResponse = await refreshed
        expect(await historyResponse.finished()).toBeNull()
        expect(requests.filter((request) => request.history).length).toBeGreaterThan(historyRequestsBefore)
        // Observe the obsolete response as well, before switching back.
        const obsolete = page.waitForResponse((response) =>
          new URL(response.url()).pathname === '/api/kassa/receipts-page' &&
          new URL(response.url()).searchParams.get('financially_handled') === 'false')
        releaseOld()
        expect(await (await obsolete).finished()).toBeNull()
        await expect(count).toHaveText('Aantal financieel afgehandelde bonnen: 0')
        await expect(row).toHaveCount(0)
      }
      expect(requests.filter((request) => request.history).every((request) => request.initialize === 'false')).toBe(true)
      await toggle.click()
      await expect(row).toBeVisible()
      await expect(count).toHaveCount(0)
      expect(writes).toEqual([])
    } finally {
      releaseOld()
    }
  })
}
