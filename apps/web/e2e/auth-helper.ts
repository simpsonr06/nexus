import { expect, type Page } from "@playwright/test";

export async function loginAsAdmin(page: Page): Promise<void> {
  const email = "e2e-admin@nexus.local";
  const password = "E2eAdminPassword123!";

  await page.goto("/login");
  await expect(
    page.locator("form").getByRole("button", { name: "Sign In" }),
  ).toBeVisible();

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.locator('form button[type="submit"]').click();

  // If user does not exist yet in PostgreSQL, register (first user becomes admin)
  const overviewHeading = page.getByRole("heading", { name: "Overview" });
  const alertBox = page.getByRole("alert");
  await Promise.race([
    overviewHeading.waitFor({ state: "visible", timeout: 8_000 }).catch(() => {}),
    alertBox.waitFor({ state: "visible", timeout: 8_000 }).catch(() => {}),
  ]);

  if (!(await overviewHeading.isVisible())) {
    await page.getByRole("button", { name: "Create Account" }).click();
    await page.getByLabel("Full Name").fill("E2E Admin");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.locator('form button[type="submit"]').click();
    await expect(overviewHeading).toBeVisible({ timeout: 10_000 });
  }
}

