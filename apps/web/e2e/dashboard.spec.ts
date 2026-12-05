import { expect, test } from "@playwright/test";
import { loginAsAdmin } from "./auth-helper";

test("live NEXUS dashboard navigates all sections and inspects real trace", async ({
  page,
}) => {
  await loginAsAdmin(page);

  await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
  await page.getByLabel("Time window").selectOption("360");
  await expect(page.getByText("Total Traces")).toBeVisible({ timeout: 15_000 });
  await expect(
    page.getByRole("img", { name: "Request activity bar chart" }),
  ).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Recent Traces")).toBeVisible();

  // Navigate to Services and verify real discovered services
  await page.getByRole("link", { name: "Services" }).click();
  await expect(page.getByRole("heading", { name: "Services" })).toBeVisible();
  await page.getByLabel("Services time window").selectOption("360");
  await expect(page.getByText("api-gateway").first()).toBeVisible({
    timeout: 15_000,
  });

  // Navigate to Trace Explorer and open a real trace waterfall
  await page.getByRole("link", { name: "Trace Explorer" }).click();
  await expect(
    page.getByRole("heading", { name: "Trace Explorer" }),
  ).toBeVisible();
  await page.getByLabel("Trace time window").selectOption("360");
  const firstTraceRow = page.locator("tbody tr").first();
  await expect(firstTraceRow).toBeVisible();
  await firstTraceRow.click();
  await expect(page.getByText(/Span Inspector/)).toBeVisible();

  // Navigate to Service Map, Deployments, Incidents, Settings
  await page.getByRole("link", { name: "Service Map" }).click();
  await expect(
    page.getByRole("heading", { name: "Service Map" }),
  ).toBeVisible();
  await page.getByLabel("Service map time window").selectOption("360");
  await expect(page.getByText(/cross-service edges/)).toBeVisible({
    timeout: 15_000,
  });

  await page.getByRole("link", { name: "Deployments" }).click();
  await expect(
    page.getByRole("heading", { name: "Deployments" }),
  ).toBeVisible();

  await page.getByRole("link", { name: "Incidents" }).click();
  await expect(
    page.getByRole("heading", { name: "Incidents & Alerting" }),
  ).toBeVisible();

  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "API Connectivity" }),
  ).toBeVisible();
});
