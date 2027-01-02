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

const SETTINGS_HOUSEHOLD_ID = '1';

test.describe('Instellingen Artikelgroepen frontend-regressie', () => {
  test('Universele artikelnaam blijft zichtbaar en bulktoewijzing wordt opgeslagen', async ({ page }) => {
    const consoleErrors = attachConsoleErrorCollector(page);
    const universalArticleName = 'Mosterd fijne Dijon extra lange universele artikelnaam';
    let assignedGroupId = null;
    let assignmentPayload = null;

    await page.route('**/api/session', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          authenticated: true,
          user: { id: 'settings-article-groups-admin', email: 'settings-article-groups-admin@example.com' },
          user_id: 'settings-article-groups-admin',
          email: 'settings-article-groups-admin@example.com',
          active_household_id: SETTINGS_HOUSEHOLD_ID,
          active_household_name: 'Artikelgroepen huishouden',
          context_type: 'regular',
          role: 'admin',
          display_role: 'admin',
          household_role: 'household.admin',
          permissions: { 'household_settings.view': true, 'article_groups.view': true, 'articles.view': true, 'article_groups.manage': true },
          supported_permissions: ['household_settings.view', 'article_groups.view', 'articles.view', 'article_groups.manage'],
          is_viewer: false,
          is_platform_superuser: false,
          is_frontteam: false,
        }),
      });
    });
    await page.route('**/api/onboarding', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({}),
      });
    });

    const groups = [
      { id: 'group-sauzen', name: 'Sauzen' },
      { id: 'group-kruiden', name: 'Kruiden en smaakmakers' },
    ];

    await page.route('**/api/article-groups?household_id=*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true, items: groups }),
      });
    });

    await page.route('**/api/article-groups/household-articles?household_id=*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          ok: true,
          items: [
            {
              id: 'household-article-mosterd',
              article_name: universalArticleName,
              article_group_id: assignedGroupId,
            },
          ],
        }),
      });
    });

    await page.route('**/api/households/*/articles/inventory-handling/read-batch', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          ok: true,
          items: [
            {
              id: 'household-article-mosterd',
              default_inventory_handling: 'STOCK',
            },
          ],
        }),
      });
    });

    await page.route('**/api/household-articles/household-article-mosterd/article-group', async (route) => {
      assignmentPayload = JSON.parse(route.request().postData() || '{}');
      assignedGroupId = assignmentPayload.article_group_id || null;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          ok: true,
          household_article_id: 'household-article-mosterd',
          article_group_id: assignedGroupId,
        }),
      });
    });

    await page.goto('/instellingen/artikelgroepen');

    await expect(page).toHaveURL(/\/instellingen\/artikelgroepen$/);
    const pageRoot = page.getByTestId('settings-article-groups-page');
    await expect(pageRoot).toBeVisible();
    await expect(page.getByTestId('article-groups-read-only')).toHaveCount(0);
    await expect(page.getByText(universalArticleName, { exact: true })).toBeVisible();

    await chooseColumnValue(pageRoot, page, 'Filter op huishoudartikel', universalArticleName);
    // The chosen value now appears in both the filter trigger and the data row.
    await expect(pageRoot.getByRole('cell', { name: universalArticleName, exact: true })).toBeVisible();
    await chooseColumnValue(pageRoot, page, 'Filter op huishoudartikel', 'Filter');

    const articleRow = pageRoot.locator('tbody tr').filter({
      hasText: universalArticleName,
    });
    await articleRow.locator('input[type="checkbox"]').first().check();
    await page.getByRole('button', {
      name: 'Toewijzen aan Artikelgroep',
      exact: true,
    }).click();

    const assignDialog = page.getByRole('dialog').filter({
      hasText: 'Toewijzen aan Artikelgroep',
    });
    await expect(assignDialog).toBeVisible();
    await chooseInhuisOption(assignDialog.getByRole('combobox'), 'group-sauzen');
    await assignDialog.getByRole('button', {
      name: 'Opslaan',
      exact: true,
    }).click();

    await expect.poll(() => assignmentPayload).toEqual({
      household_id: SETTINGS_HOUSEHOLD_ID,
      article_group_id: 'group-sauzen',
    });
    await expect(page.getByText('Geselecteerde huishoudartikelen bijgewerkt.', {
      exact: true,
    })).toBeVisible();
    await expect(articleRow.getByRole('combobox')).toHaveAttribute('data-select-value', 'group-sauzen');

    await expectNoConsoleErrors(consoleErrors);
  });
});
