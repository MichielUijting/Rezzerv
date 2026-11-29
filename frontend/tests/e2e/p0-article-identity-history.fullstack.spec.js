import { writeFileSync } from 'node:fs'
import { test, expect } from '@playwright/test'

const email = process.env.PLAYWRIGHT_L4_06_EMAIL
const password = process.env.PLAYWRIGHT_L4_06_PASSWORD
const householdName = process.env.PLAYWRIGHT_L4_06_HOUSEHOLD
const sharedArticleName = process.env.PLAYWRIGHT_L4_06_SHARED_NAME

function required(name, value) {
  if (!String(value || '').trim()) throw new Error(`${name} ontbreekt voor L4-06`)
  return String(value).trim()
}

async function registerLocationsOffHousehold(page, accountEmail, accountPassword, expectedHouseholdName) {
  // Standard consumer onboarding is one atomic registration request.
  await page.goto('/registreren')
  await expect(page.getByTestId('register-page')).toBeVisible()
  await expect(page.getByTestId('register-password-repeat')).toHaveCount(0)
  await page.getByTestId('register-email').fill(accountEmail)
  await page.getByTestId('register-password').fill(accountPassword)
  await page.getByTestId('register-household-name').fill(expectedHouseholdName)
  const registrationResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === '/api/auth/register'
    && response.request().method() === 'POST'
  ))
  await page.getByTestId('register-submit').click()
  const response = await registrationResponsePromise
  expect(response.status()).toBe(201)
  const result = await response.json()
  expect(result.onboarding?.onboarding_status).toBe('completed')
  expect(result.onboarding?.primary_use_case).toBe('wat_inhuis')
  expect(result.onboarding?.household_usage_mode).toBe('alone')
  expect(result.onboarding?.household_name).toBe(expectedHouseholdName)
  expect(result.onboarding?.product_configuration?.inventory_tracking_level).toBe('quantity')
  await expect(page).toHaveURL(/\/onboarding\/winkels$/)
  await expect(page.getByTestId('store-onboarding-selection')).toBeVisible()
  await expect(page.getByTestId('receipt-connections-overview-table')).toHaveCount(0)
  await page.getByTestId('onboarding-stores-later').click()
  await expect(page).toHaveURL(/\/home$/)
  await expect(page.getByTestId('first-use-dashboard-guide')).toHaveCount(0)
}

async function readSession(page) {
  const response = await page.request.get('/api/session')
  expect(response.ok()).toBeTruthy()
  return response.json()
}

async function loadCanonicalReceiptFixture(request, baseURL) {
  const response = await request.get(`${baseURL}/api/testing/fixtures/receipt/file?kind=manual`)
  expect(response.ok(), 'Canonieke Jumbo-kassabonfixture moet beschikbaar zijn.').toBeTruthy()
  return { name: `l4-06-jumbo-${Date.now()}.jpg`, mimeType: 'image/jpeg', buffer: await response.body() }
}

function receiptIdFromImport(payload) {
  return String(payload?.receipt_table_id || payload?.receiptTableId || payload?.existing_receipt?.receipt_table_id || '').trim()
}

async function uploadReceiptThroughKassa(page, file) {
  // The canonical JPG fixture depicts an old purchase. The history cutover
  // must hide it from the actionable Kassa list in a newly enabled household.
  // Import from Kassa itself to keep the real receipt detail available for
  // a deliberate, browser-only correction into this test's CURRENT purchase.
  await page.goto('/kassa')
  await expect(page.getByTestId('kassa-table')).toBeVisible({ timeout: 30_000 })
  const importResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === '/api/receipts/import' && response.request().method() === 'POST'
  ), { timeout: 180_000 })
  await page.getByTestId('kassa-manual-file-input').setInputFiles(file)
  const response = await importResponsePromise
  const payload = await response.json()
  expect([200, 201]).toContain(response.status())
  expect(payload?.duplicate).not.toBe(true)
  const receiptId = receiptIdFromImport(payload)
  expect(receiptId).not.toBe('')

  // This is a deliberately historical source photo. Verify that the backend
  // retains it as history without offering it as current Kassa work.
  const householdResponse = await page.request.get('/api/household')
  expect(householdResponse.ok()).toBeTruthy()
  const household = await householdResponse.json()
  const householdId = String(household?.active_household_id || household?.id || '')
  expect(householdId).not.toBe('')
  const params = new URLSearchParams({ householdId, page: '1', page_size: '10' })
  const activeBefore = await page.request.get(`/api/kassa/receipts-page?${params.toString()}`)
  expect(activeBefore.ok()).toBeTruthy()
  expect((await activeBefore.json()).items.some((row) => String(row.receipt_table_id) === receiptId)).toBe(false)

  const historical = await page.request.get(
    `/api/kassa/historical-receipts-page?householdId=${encodeURIComponent(householdId)}&page=1&page_size=100`
  )
  expect(historical.ok()).toBeTruthy()
  expect((await historical.json()).items.some((row) => String(row.receipt_table_id) === receiptId)).toBe(true)

  // Exercise real, authorized Kassa header editing, not a mocked API or
  // a test-only inventory bypass. A current date is necessary because these
  // browser tests cover active Uitpakken and physical article identity.
  await expect(page.getByTestId('receipt-detail-page')).toBeVisible({ timeout: 90_000 })
  await page.getByRole('tab', { name: 'Bonkop', exact: true }).click()
  const purchaseDate = page.getByLabel('Aankoopdatum', { exact: true })
  await expect(purchaseDate).toBeVisible()
  const currentDate = new Date().toISOString().slice(0, 10)
  const saved = page.waitForResponse((response) => (
    new URL(response.url()).pathname === `/api/receipts/${receiptId}`
    && response.request().method() === 'PATCH'
  ))
  await purchaseDate.fill(currentDate)
  await purchaseDate.blur()
  expect((await saved).ok()).toBeTruthy()

  // Reload to prove the row is now served by the actual Kassa projection,
  // rather than its transient optimistic upload fallback.
  await page.goto('/kassa')
  await expect(page.getByTestId(`kassa-row-${receiptId}`)).toBeVisible({ timeout: 60_000 })
  return receiptId
}

async function confirmPhotographedQuantityThroughKassa(page, receiptId) {
  // The photographed Jumbo receipt proves 2 x 4,99 for the chicken and
  // lists six more distinct product rows, while the footer counts 8 articles.
  // Those six rows do NOT contain a literal per-line '1'. Their OCR quantity
  // must remain unresolved until an authorized user confirms it in Kassa.
  const beforeResponse = await page.request.get(`/api/receipts/${encodeURIComponent(receiptId)}`)
  expect(beforeResponse.ok()).toBeTruthy()
  const before = await beforeResponse.json()
  const sourceLine = (before.lines || []).find((line) => (
    /BIO RODE BIET VACUM/i.test(String(line?.normalized_label || line?.display_label || line?.raw_label || ''))
    && !line?.is_deleted
  ))
  expect(sourceLine, 'De bronbon moet de afzonderlijke bietenregel bevatten.').toBeTruthy()
  const unresolved = sourceLine?.display_quantity ?? sourceLine?.corrected_quantity ?? sourceLine?.quantity
  expect(Number(unresolved || 0), 'OCR mag een niet-afgedrukt aantal niet als 1 verzinnen.').toBe(0)

  // Exercise exactly the existing Kassa row editor and authorized PATCH route.
  await page.getByRole('tab', { name: 'Bonregels', exact: true }).click()
  const row = page.getByTestId(`receipt-line-row-${sourceLine.id}`)
  await expect(row).toBeVisible()
  const quantityInput = row.locator('input[type="number"]').first()
  await expect(quantityInput).toHaveValue('')
  const correctionResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname ===
      `/api/receipts/${encodeURIComponent(receiptId)}/lines/${encodeURIComponent(sourceLine.id)}`
    && response.request().method() === 'PATCH'
  ))
  await quantityInput.fill('1')
  await quantityInput.blur()
  expect((await correctionResponsePromise).ok()).toBeTruthy()

  const afterResponse = await page.request.get(`/api/receipts/${encodeURIComponent(receiptId)}`)
  expect(afterResponse.ok()).toBeTruthy()
  const after = await afterResponse.json()
  const corrected = (after.lines || []).find((line) => String(line?.id) === String(sourceLine.id))
  expect(Number(corrected?.display_quantity ?? corrected?.corrected_quantity ?? corrected?.quantity ?? 0)).toBe(1)
}

async function approveReceiptThroughKassa(page, receiptId) {
  await page.goto('/kassa')
  const row = page.getByTestId(`kassa-row-${receiptId}`)
  await expect(row).toBeVisible({ timeout: 60_000 })
  await row.dblclick()
  await expect(page.getByTestId('receipt-detail-page')).toBeVisible({ timeout: 30_000 })
  await confirmPhotographedQuantityThroughKassa(page, receiptId)
  const approvalResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === `/api/receipts/${receiptId}/approve` && response.request().method() === 'POST'
  ))
  await page.getByRole('button', { name: 'Goedkeuren', exact: true }).click()
  expect((await approvalResponsePromise).ok()).toBeTruthy()
}

async function resolveApprovedBatch(page, householdId, receiptId) {
  let resolved = null
  await expect.poll(async () => {
    const response = await page.request.get(`/api/unpack-start-batches?householdId=${encodeURIComponent(householdId)}`)
    if (!response.ok()) return ''
    const payload = await response.json()
    const items = Array.isArray(payload?.items) ? payload.items : []
    resolved = items.find((item) => String(item?.receipt_table_id || '') === receiptId) || null
    return String(resolved?.batch_id || '')
  }, { timeout: 30_000 }).not.toBe('')
  return resolved
}

async function readBatch(page, batchId) {
  const response = await page.request.get(`/api/purchase-import-batches/${encodeURIComponent(batchId)}`)
  expect(response.ok()).toBeTruthy()
  return response.json()
}

function isProcessableLine(line) {
  const quantity = Number(line?.quantity_raw || 0)
  return Number.isInteger(quantity)
    && quantity > 0
    && String(line?.processing_status || '') !== 'processed'
}

async function selectOnlyLines(page, lines, selectedLineIds) {
  const selected = new Set(selectedLineIds.map(String))
  for (const line of lines) {
    const lineId = String(line?.id || '')
    if (!lineId) continue
    const checkbox = page.getByTestId(`receipt-line-select-${lineId}`)
    if ((await checkbox.count()) === 0 || !(await checkbox.isVisible())) continue
    const shouldBeChecked = selected.has(lineId)
    if (shouldBeChecked && !(await checkbox.isChecked())) await checkbox.check()
    if (!shouldBeChecked && (await checkbox.isChecked())) await checkbox.uncheck()
  }
}

async function openInventoryArticle(page, householdArticleId) {
  await page.goto('/voorraad')
  await expect(page.getByTestId('inventory-page')).toBeVisible({ timeout: 30_000 })
  const row = page.getByTestId(`inventory-row-${householdArticleId}`)
  await expect(row).toBeVisible({ timeout: 30_000 })
  const detailsResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === `/api/household-articles/${encodeURIComponent(householdArticleId)}`
    && response.request().method() === 'GET'
  ))
  await row.locator('[title="Dubbelklik op de rij voor details"]').dblclick()
  expect((await detailsResponsePromise).ok()).toBeTruthy()
  await expect(page.getByTestId('article-detail-page')).toBeVisible({ timeout: 30_000 })
  return page.url()
}

async function renameHouseholdArticle(page, householdArticleId, nextName) {
  await openInventoryArticle(page, householdArticleId)
  await page.getByTestId('article-overview-subtab-article').click()
  const input = page.getByTestId('article-details-input-custom_name')
  await expect(input).toBeVisible({ timeout: 20_000 })
  const patchResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === `/api/household-articles/${encodeURIComponent(householdArticleId)}`
    && response.request().method() === 'PATCH'
  ))
  await input.fill(nextName)
  await input.blur()
  expect((await patchResponsePromise).ok()).toBeTruthy()

  await page.reload()
  await expect(page.getByTestId('article-detail-page')).toBeVisible({ timeout: 30_000 })
  await page.getByTestId('article-overview-subtab-article').click()
  await expect(page.getByTestId('article-details-input-custom_name')).toHaveValue(nextName)
}

async function proveOwnHistoryOnly(page, householdArticleId, ownEventId, otherEventId) {
  const detailUrl = await openInventoryArticle(page, householdArticleId)
  await page.getByTestId('article-history-tab').click()
  await expect(page.getByTestId('history-page')).toBeVisible({ timeout: 30_000 })
  const ownRow = page.getByTestId(`history-row-${ownEventId}`)
  await expect(ownRow).toBeVisible({ timeout: 30_000 })
  await expect(ownRow).toContainText('Aankoop')
  await expect(ownRow).toContainText('Winkelimport')
  await expect(page.getByTestId(`history-row-${otherEventId}`)).toHaveCount(0)
  return detailUrl
}

test('prepare locationless unpacking household', async ({ page }) => {
  await registerLocationsOffHousehold(page, required('email', email), required('password', password), required('household', householdName))
  const session = await readSession(page)
  expect(session.role).toBe('admin')
  expect(String(session.active_household_id || '')).not.toBe('')
  writeFileSync('p0-l4-06-setup.json', JSON.stringify({ householdId: session.active_household_id }))
})

async function loginConfiguredHousehold(page, accountEmail, accountPassword) {
  await page.goto('/login')
  await page.getByTestId('login-email').fill(accountEmail)
  await page.getByTestId('login-password').fill(accountPassword)
  const responsePromise = page.waitForResponse(response => new URL(response.url()).pathname === '/api/auth/login' && response.request().method() === 'POST')
  await page.getByTestId('login-submit').click()
  expect((await responsePromise).ok()).toBeTruthy()
  await expect(page).toHaveURL(/\/home$/)
  const response = await page.request.get('/api/onboarding/capabilities')
  expect(response.ok()).toBeTruthy()
  const capabilities = await response.json()
  expect(capabilities.product_configuration.unpacking_enabled).toBe(true)
  expect(capabilities.product_configuration.location_tracking_level).toBe('none')
  await expect(page.getByTestId('home-tile-locaties')).toHaveCount(0)
}

test('L4-06 purchase identities survive same-name rename through detail and history', async ({ page, request }, testInfo) => {
  test.setTimeout(360_000)
  const accountEmail = required('PLAYWRIGHT_L4_06_EMAIL', email).toLowerCase()
  const accountPassword = required('PLAYWRIGHT_L4_06_PASSWORD', password)
  const commonName = required('PLAYWRIGHT_L4_06_SHARED_NAME', sharedArticleName)
  const baseURL = required('PLAYWRIGHT_BASE_URL', testInfo.project.use.baseURL)

  await loginConfiguredHousehold(page, accountEmail, accountPassword)
  const session = await readSession(page)
  expect(session.role).toBe('admin')
  const householdId = String(session.active_household_id || '')
  expect(householdId).not.toBe('')

  const fixture = await loadCanonicalReceiptFixture(request, baseURL)
  const receiptId = await uploadReceiptThroughKassa(page, fixture)
  await approveReceiptThroughKassa(page, receiptId)
  const approvedBatch = await resolveApprovedBatch(page, householdId, receiptId)
  const batchId = String(approvedBatch.batch_id || '')
  expect(batchId).not.toBe('')

  const batchBefore = await readBatch(page, batchId)
  const lines = Array.isArray(batchBefore?.lines) ? batchBefore.lines : []
  const candidates = lines.filter(isProcessableLine)
  expect(candidates.length, `L4-06 heeft twee verwerkbare bonregels nodig: ${JSON.stringify(batchBefore)}`).toBeGreaterThanOrEqual(2)
  // Both rows come from the original receipt, with their respective
  // independently evidenced/corrected counts; never substitute name matching
  // for the canonical household article identity asserted below.
  const chosen = [
    candidates.find((line) => /KIPBLOKJE/i.test(String(line.article_name_raw || ''))),
    candidates.find((line) => /BIO RODE BIET/i.test(String(line.article_name_raw || ''))),
  ]
  expect(chosen.every(Boolean), 'Beide afzonderlijke bronproducten moeten verwerkbaar zijn.').toBe(true)
  const lineAId = String(chosen[0].id)
  const lineBId = String(chosen[1].id)
  expect(lineAId).not.toBe(lineBId)

  await page.goto(`/kassabonnen?batch=${encodeURIComponent(batchId)}`)
  await expect(page.getByTestId('receipts-page')).toBeVisible()
  await expect(page.getByTestId('receipt-lines-table')).toBeVisible({ timeout: 30_000 })
  await selectOnlyLines(page, lines, [lineAId, lineBId])
  await expect(page.getByTestId(`receipt-line-select-${lineAId}`)).toBeChecked()
  await expect(page.getByTestId(`receipt-line-select-${lineBId}`)).toBeChecked()

  const processResponsePromise = page.waitForResponse((response) => (
    new URL(response.url()).pathname === `/api/purchase-import-batches/${batchId}/process`
    && response.request().method() === 'POST'
  ))
  await page.getByTestId('receipt-process-button').click()
  const processResponse = await processResponsePromise
  expect(processResponse.ok()).toBeTruthy()
  const processPayload = await processResponse.json()
  expect(Number(processPayload?.processed_count || 0)).toBeGreaterThanOrEqual(2)
  await expect(page.getByRole('dialog', { name: /^(Verwerking afgerond|Geselecteerde artikelen verwerkt)$/ })).toBeVisible({ timeout: 30_000 })
  await page.getByRole('dialog', { name: /^(Verwerking afgerond|Geselecteerde artikelen verwerkt)$/ }).getByRole('button', { name: 'OK' }).click()

  const batchAfter = await readBatch(page, batchId)
  const processedA = (batchAfter?.lines || []).find((line) => String(line?.id || '') === lineAId)
  const processedB = (batchAfter?.lines || []).find((line) => String(line?.id || '') === lineBId)
  expect(processedA, JSON.stringify(batchAfter)).toBeTruthy()
  expect(processedB, JSON.stringify(batchAfter)).toBeTruthy()
  expect(String(processedA.processing_status || '')).toBe('processed')
  expect(String(processedB.processing_status || '')).toBe('processed')

  const articleAId = String(processedA.matched_household_article_id || '')
  const articleBId = String(processedB.matched_household_article_id || '')
  const eventAId = String(processedA.processed_event_id || '')
  const eventBId = String(processedB.processed_event_id || '')
  expect(articleAId).not.toBe('')
  expect(articleBId).not.toBe('')
  expect(eventAId).not.toBe('')
  expect(eventBId).not.toBe('')
  expect(articleAId, 'Twee verschillende aankoopregels mogen niet op dezelfde canonical identity instorten.').not.toBe(articleBId)
  expect(eventAId).not.toBe(eventBId)

  await renameHouseholdArticle(page, articleAId, commonName)
  await renameHouseholdArticle(page, articleBId, commonName)

  const detailAUrl = await proveOwnHistoryOnly(page, articleAId, eventAId, eventBId)
  const detailBUrl = await proveOwnHistoryOnly(page, articleBId, eventBId, eventAId)
  expect(detailAUrl).not.toBe(detailBUrl)

  writeFileSync('p0-l4-06-browser-proof.json', JSON.stringify({
    householdId,
    receiptId,
    batchId,
    lineAId,
    lineBId,
    articleAId,
    articleBId,
    eventAId,
    eventBId,
    sharedArticleName: commonName,
    detailAUrl,
    detailBUrl,
  }, null, 2))

  console.log(`P0_L4_06_ARTICLE_A_ID=${articleAId}`)
  console.log(`P0_L4_06_ARTICLE_B_ID=${articleBId}`)
  console.log('P0_L4_06_SAME_NAME_DIFFERENT_IDENTITY_GREEN')
  console.log('P0_L4_06_RENAME_IDENTITY_GREEN')
  console.log('P0_L4_06_DETAIL_HISTORY_IDENTITY_GREEN')
})
