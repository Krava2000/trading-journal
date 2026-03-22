import { test, expect } from "@playwright/test";

const USER = { username: "e2e_user", password: "e2epass123", email: "e2e@test.com" };

test.describe("Auth", () => {
  test("login page redirects unauthenticated users", async ({ page }) => {
    await page.goto("/dashboard");
    await expect(page).toHaveURL(/login/);
  });

  test("register and login flow", async ({ page }) => {
    await page.goto("/register");
    await page.fill('input[placeholder*="email"], input[type="email"]', USER.email);
    await page.fill('input[placeholder*="username"], input[name="username"]', USER.username);
    await page.fill('input[type="password"]', USER.password);
    await page.click('button[type="submit"]');
    // After register should redirect to login or dashboard
    await expect(page).toHaveURL(/login|dashboard/);
  });

  test("login with valid credentials", async ({ page }) => {
    await page.goto("/login");
    await page.fill('input[name="username"], input[placeholder*="user"]', USER.username);
    await page.fill('input[type="password"]', USER.password);
    await page.click('button[type="submit"]');
    await expect(page).toHaveURL(/dashboard/);
    await expect(page.locator("text=Trading Journal")).toBeVisible();
  });

  test("login with wrong password shows error", async ({ page }) => {
    await page.goto("/login");
    await page.fill('input[name="username"], input[placeholder*="user"]', USER.username);
    await page.fill('input[type="password"]', "wrongpassword");
    await page.click('button[type="submit"]');
    await expect(page.locator("text=/неверн|ошибка|invalid/i")).toBeVisible();
  });

  test("logout clears session", async ({ page }) => {
    await page.goto("/login");
    await page.fill('input[name="username"], input[placeholder*="user"]', USER.username);
    await page.fill('input[type="password"]', USER.password);
    await page.click('button[type="submit"]');
    await expect(page).toHaveURL(/dashboard/);

    await page.click("text=Выйти");
    await expect(page).toHaveURL(/login/);
  });
});
