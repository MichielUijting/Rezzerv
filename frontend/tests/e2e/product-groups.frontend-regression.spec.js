import { chooseInhuisOption } from './helpers/inhuisSelect.js'

async function chooseColumnValue(scope, page, label, value) {
  await scope.getByRole('button', { name: label, exact: true }).click()
  await page.getByRole('option', { name: value, exact: true }).click()
}
import { test, expect } from '@playwright/test';
import {
  attachConsoleErrorCollector,
  expectNoConsoleErrors,
} from './helpers/rezzervAssertions.js';

async function routeProductGroups(page) {
  let assigned = false;
  const groupOptions = [
    { inventory_group_key: 'gpc:10000001', display_name: 'Mosterd extra lange productgroepnaam', default_base_unit: 'stuk', gpc_family_name: 'Voeding', gpc_class_name: 'Sauzen', gpc_brick_code: '10000001', source: 'gs1_gpc_nl' },
  ];
  await page.route('**/api/inventory/groups', async (route) => {
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, items: [{ inventory_group_key: 'gpc:10000001', display_name: 'Mosterd extra lange productgroepnaam', gpc_family_name: 'Voeding', gpc_class_name: 'Sauzen', gpc_brick_code: '10000001', base_unit: 'stuk', item_count: assigned ? 2 : 1, products: [{ inventory_id: 'test-mosterd', product_name: 'Mosterd fijne Dijon extra lange artikelnaam', stock_quantity: 1 }, ...(assigned ? [{ inventory_id: 'test-boor', product_name: 'Boormachine met zeer lange artikelnaam', stock_quantity: 1 }] : [])] }], group_options: groupOptions, unresolved_items: assigned ? [] : [{ inventory_id: 'test-boor', product_name: 'Boormachine met zeer lange artikelnaam', stock_quantity: 1, reason: 'no_inventory_group_match' }], total_groups: 1, total_unresolved_items: assigned ? 0 : 1, source: 'inventory_group_projection_v2_gpc_hierarchy', mutates_inventory: false }) });
  });
  await page.route('**/api/product-groups', async (route) => {
    if (route.request().method() === 'POST') {
      const payload = JSON.parse(route.request().postData() || '{}');
      groupOptions.push({ inventory_group_key: 'productgroep.soep', display_name: payload.display_name || 'Soep', default_base_unit: 'stuk', gpc_family_name: payload.gpc_family_name || '', gpc_class_name: payload.gpc_class_name || '', gpc_brick_code: '' });
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, inventory_group_key: 'productgroep.soep', display_name: payload.display_name || 'Soep', gpc_family_name: payload.gpc_family_name || '', gpc_class_name: payload.gpc_class_name || '', default_base_unit: 'stuk', mutates_inventory: false }) });
      return;
    }
    await route.fallback();
  });
  await page.route('**/api/product-groups/gpc%3A10000001', async (route) => {
    if (route.request().method() === 'PUT') {
      const payload = JSON.parse(route.request().postData() || '{}');
      groupOptions[0] = { inventory_group_key: 'gpc:10000001', display_name: payload.display_name || 'Mosterd bijgewerkt', default_base_unit: 'stuk', gpc_family_name: payload.gpc_family_name || 'Voeding', gpc_class_name: payload.gpc_class_name || 'Sauzen', gpc_brick_code: '10000001' };
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, inventory_group_key: 'gpc:10000001', display_name: payload.display_name || 'Mosterd bijgewerkt', default_base_unit: 'stuk', mutates_inventory: false }) });
      return;
    }
    if (route.request().method() === 'DELETE') {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, inventory_group_key: 'gpc:10000001', mutates_inventory: false }) });
      return;
    }
    await route.fallback();
  });
  await page.route('**/api/inventory/items/test-boor/group', async (route) => {
    assigned = true;
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, inventory_id: 'test-boor', inventory_group_key: 'gpc:10000001', mutates_inventory: false }) });
  });
}

test.describe('Productgroepen frontend-regressie', () => {
  test('Landingspagina opent beheergrid met selecteerbare GPC-hiërarchie en beheert niveaus', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page);
    await routeProductGroups(page);

    await page.goto('/home');
    await expect(page.getByText('Productgroepen', { exact: true })).toBeVisible();
    await page.getByText('Productgroepen', { exact: true }).click();

    await expect(page).toHaveURL(/\/productgroepen$/);
    await expect(page.getByTestId('product-groups-page')).toBeVisible();
    await expect(page.getByRole('button', { name: 'Terug' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Groepen controleren' })).toHaveCount(0);

    const table = page.getByTestId('product-groups-table');
    await expect(table.locator('thead tr').first()).toContainText('Artikel');
    await expect(table.locator('thead tr').first()).toContainText('Hoofdgroep');
    await expect(table.locator('thead tr').first()).toContainText('Groep');
    await expect(table.locator('thead tr').first()).toContainText('Productgroep');
    await expect(table.locator('thead tr').first()).toContainText('Bevestigen');
    await expect(page.getByLabel('Filter hoofdgroep')).toBeVisible();
    await expect(page.getByLabel('Filter groep')).toBeVisible();
    await expect(page.getByLabel('Filter productgroep')).toBeVisible();
    await expect(table.locator('thead')).not.toContainText('Eenheid');
    await expect(table.locator('thead')).not.toContainText('Status');
    await expect(table.locator('thead')).not.toContainText('Actie');
    await expect(table).toContainText('Mosterd fijne Dijon extra lange artikelnaam');
    await expect(table).toContainText('Boormachine met zeer lange artikelnaam');

    await expect(page.getByLabel('Hoofdgroep voor Mosterd fijne Dijon extra lange artikelnaam', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Groep voor Mosterd fijne Dijon extra lange artikelnaam', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Productgroep voor Mosterd fijne Dijon extra lange artikelnaam', { exact: true })).toBeVisible();

    await chooseColumnValue(page, page, 'Zoek artikel', 'Boormachine met zeer lange artikelnaam');
    await expect(table).toContainText('Boormachine met zeer lange artikelnaam');
    await expect(table).not.toContainText('Mosterd fijne Dijon extra lange artikelnaam');
    await chooseColumnValue(page, page, 'Zoek artikel', 'Zoek');

    await chooseInhuisOption(page.getByLabel('Hoofdgroep voor Boormachine met zeer lange artikelnaam', { exact: true }), 'Voeding');
    await chooseInhuisOption(page.getByLabel('Groep voor Boormachine met zeer lange artikelnaam', { exact: true }), 'Sauzen');
    await chooseInhuisOption(page.getByLabel('Productgroep voor Boormachine met zeer lange artikelnaam', { exact: true }), 'gpc:10000001');
    const boormachineRow = table.getByRole('row', { name: /Boormachine met zeer lange artikelnaam/ });
    await boormachineRow.getByRole('button', { name: 'Bevestigen', exact: true }).click();
    await expect(page.getByTestId('product-groups-feedback-success')).toContainText('Artikel is aan de productgroep toegevoegd.');
    await page.getByTestId('product-groups-feedback-success-ok-button').click();

    await expect(page.getByLabel('Bestaande productgroep', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Hoofdgroep beheren', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Groep beheren', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Productgroepnaam', { exact: true })).toBeVisible();
    await expect(page.getByLabel('Eenheid productgroep', { exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'Toevoegen' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Bijwerken' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Verwijderen' })).toBeVisible();

    await page.getByLabel('Hoofdgroep beheren', { exact: true }).fill('Voeding');
    await page.getByLabel('Groep beheren', { exact: true }).fill('Soepen');
    await page.getByLabel('Productgroepnaam', { exact: true }).fill('Soep');
    await page.getByRole('button', { name: 'Toevoegen' }).click();
    await expect(page.getByTestId('product-groups-feedback-success')).toContainText('Productgroep is toegevoegd.');
    await page.getByTestId('product-groups-feedback-success-ok-button').click();

    await expectNoConsoleErrors(consoleErrors);
  });
});
