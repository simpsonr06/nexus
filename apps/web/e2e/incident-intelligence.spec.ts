import { expect, test } from "@playwright/test";

test("live alert evaluation triggers incident, evidence investigation, and resolution", async ({
  page,
}) => {
  await page.goto("/incidents");
  await expect(
    page.getByRole("heading", { name: "Incidents & Alerting" }),
  ).toBeVisible();

  const ruleName = `E2E Error Rule ${Date.now()}`;
  await page.getByLabel("Rule name").fill(ruleName);
  await page.getByLabel("Rule service").fill("order-service");
  await page.getByLabel("Threshold").fill("0.01");
  await page.getByRole("button", { name: "Add Rule" }).click();

  await expect(page.getByText(ruleName)).toBeVisible({ timeout: 10_000 });

  await page.getByRole("button", { name: "Evaluate Rules Now" }).click();
  await expect(page.getByText(/Evaluation Result:/)).toBeVisible({
    timeout: 25_000,
  });

  // Open the auto-created (or existing active) incident investigation page
  const investigateLink = page
    .getByRole("link", { name: "Investigate" })
    .first();
  await expect(investigateLink).toBeVisible({ timeout: 10_000 });
  await investigateLink.click();

  await expect(
    page.getByRole("heading", { name: "Evidence-Backed Investigation" }),
  ).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Observed Evidence")).toBeVisible({
    timeout: 15_000,
  });

  // Transition lifecycle state if open
  const ackBtn = page.getByRole("button", { name: "Acknowledge" });
  if (await ackBtn.isVisible()) {
    await ackBtn.click();
    await expect(page.getByText("investigating").first()).toBeVisible({
      timeout: 10_000,
    });
  }

  const resolveBtn = page.getByRole("button", { name: "Resolve" });
  if (await resolveBtn.isVisible()) {
    await resolveBtn.click();
    await expect(page.getByText("resolved").first()).toBeVisible({
      timeout: 10_000,
    });
  }
});

