import { expect, test } from "@playwright/test";

test("operations can pause all live sends and inspect a conversation", async ({ page }) => {
  let enabled = true;
  const row = {
    id: "example", awb: "TEST-100", brand: "Pilot brand", channel: "live",
    reason: "CUSTOMER_NOT_REACHABLE", language: "en", state: "COLLECTING_DETAILS",
    created_at: 1800000000, owner: null, lease_until: null,
  };
  await page.route("**/api/ops/**", async route => {
    expect(route.request().headers()["authorization"]).toBe("Bearer operator-test-token");
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/messaging")) {
      if (route.request().method() === "PUT") {
        enabled = route.request().postDataJSON().enabled;
        return route.fulfill({ json: { enabled } });
      }
      return route.fulfill({ json: { enabled, configured: true } });
    }
    if (path.endsWith("/metrics")) return route.fulfill({ json: { contacted: 2, rto_confirmed: 1, rto_rate: 0.5, contacted_within_30m: 1 } });
    if (path.endsWith("/conversations")) return route.fulfill({ json: [row] });
    return route.fulfill({ json: {
      ...row, attempted_at: 1800000000, destination: "••••0123", proposal: null, writes: [],
      messages: [{ id: 1, role: "agent", at: 1800000000, text: "How can we help with your delivery?", status: "delivered" }],
      timeline: [{ id: 1, at: 1800000000, kind: "ndr_ingested", data: {} }],
    } });
  });
  await page.goto("/");
  await page.getByLabel("Access token").fill("operator-test-token");
  await page.getByRole("button", { name: "Open operations" }).click();
  await expect(page.getByRole("heading", { name: "Failed delivery queue" })).toBeVisible();
  await expect(page.getByText("50.0%")).toBeVisible();
  await page.getByRole("button", { name: "Pause all live sends" }).click();
  await expect(page.getByRole("status")).toHaveText("Live messaging paused.");
  await expect(page.getByRole("button", { name: "Enable live messaging" })).toBeEnabled();
  expect(enabled).toBe(false);
  await page.getByRole("button", { name: /TEST-100/ }).click();
  await expect(page.getByText("How can we help with your delivery?")).toBeVisible();
  if (process.env.DELLIVERY_DEMO_SCREENSHOT) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: process.env.DELLIVERY_DEMO_SCREENSHOT, fullPage: true });
  }
  await page.getByRole("button", { name: "Timeline", exact: true }).click();
  await expect(page.getByText("Ndr ingested")).toBeVisible();
  await page.getByRole("button", { name: "Pilot reporting" }).click();
  await expect(page.getByRole("heading", { name: "Pilot operating cost" })).toBeVisible();
});
