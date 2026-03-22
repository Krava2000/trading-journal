import { test, expect, Page } from "@playwright/test";

async function loginAs(page: Page, username: string, password: string) {
  await page.goto("/login");
  await page.fill('input[name="username"], input[placeholder*="user"]', username);
  await page.fill('input[type="password"]', password);
  await page.click('button[type="submit"]');
  await page.waitForURL(/dashboard/);
}

test.describe("Trades", () => {
  test.beforeEach(async ({ page }) => {
    await loginAs(page, "Krava", "Krava322!");
  });

  test("trades page loads", async ({ page }) => {
    await page.goto("/dashboard/trades");
    await expect(page.locator("h2", { hasText: "Сделки" })).toBeVisible();
  });

  test("can open add trade modal", async ({ page }) => {
    await page.goto("/dashboard/trades");
    await page.click("text=Добавить");
    await expect(page.locator("text=Новая сделка")).toBeVisible();
  });

  test("can close modal with cancel", async ({ page }) => {
    await page.goto("/dashboard/trades");
    await page.click("text=Добавить");
    await expect(page.locator("text=Новая сделка")).toBeVisible();
    await page.click("text=Отмена");
    await expect(page.locator("text=Новая сделка")).not.toBeVisible();
  });

  test("sort by column header", async ({ page }) => {
    await page.goto("/dashboard/trades");
    await page.click("text=СИМВОЛ");
    // Arrow should appear indicating sort active
    await expect(page.locator("th", { hasText: "СИМВОЛ" })).toHaveClass(/text-white/);
  });
});

test.describe("Confluences", () => {
  test.beforeEach(async ({ page }) => {
    await loginAs(page, "Krava", "Krava322!");
  });

  test("confluences page loads", async ({ page }) => {
    await page.goto("/dashboard/confluences");
    await expect(page.locator("h2", { hasText: "Конфлюэнсы" })).toBeVisible();
  });

  test("can create a confluence", async ({ page }) => {
    await page.goto("/dashboard/confluences");
    await page.click("text=Добавить");
    await page.fill('input[placeholder*="Fibonacci"]', "Test Confluence E2E");
    await page.click("text=Сохранить");
    await expect(page.locator("text=Test Confluence E2E")).toBeVisible();
  });

  test("confluence shows in trade modal dropdown", async ({ page }) => {
    await page.goto("/dashboard/trades");
    await page.click("text=Добавить");
    await page.click("text=Выберите конфлюэнсы...");
    // Dropdown should show existing confluences
    const dropdown = page.locator('[placeholder*="конфлюэнс"]').or(
      page.locator("text=Test Confluence E2E")
    );
    await expect(dropdown.first()).toBeVisible();
  });
});
