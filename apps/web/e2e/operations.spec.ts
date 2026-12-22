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
  await expect(page.getByRole("heading", { name: "Inbox" })).toBeVisible();
  await page.getByRole("button", { name: "Pause all live sends" }).click();
  await expect(page.getByText("Live messaging paused.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Enable live messaging" })).toBeEnabled();
  expect(enabled).toBe(false);
  await page.getByRole("button", { name: /TEST-100/ }).click();
  await expect(page.getByText("How can we help with your delivery?")).toBeVisible();
  if (process.env.DELLIVERY_DEMO_SCREENSHOT) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: process.env.DELLIVERY_DEMO_SCREENSHOT, fullPage: true });
  }
  await page.getByRole("button", { name: "Timeline", exact: true }).click();
  await expect(page.getByText("Failed delivery received")).toBeVisible();
  await page.getByRole("button", { name: "Pilot reporting" }).click();
  await expect(page.getByRole("heading", { name: "Pilot operating cost" })).toBeVisible();
  await expect(page.getByText("50.0%")).toBeVisible();
});

test("operator drafts stay with their shipments when switching conversations", async ({ page }) => {
  const shipments = ["alpha", "beta"].map((id, index) => ({
    id, awb: "TEST-200" + index, brand: "Pilot brand", channel: "sandbox",
    reason: "CUSTOMER_NOT_REACHABLE", language: "en", state: "HANDED_TO_OPS",
    created_at: 1800000000, owner: "operator", lease_until: Math.floor(Date.now() / 1000) + 600,
    attempted_at: 1800000000, destination: null, proposal: null, writes: [], timeline: [],
    messages: [{ id: 1, at: 1800000000, role: "customer", text: "Can you help with my delivery?", status: "recorded" }],
  }));
  await page.route("**/api/ops/**", async route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/messaging")) return route.fulfill({ json: { enabled: false, configured: false, sandbox_enabled: true } });
    if (path.endsWith("/conversations")) return route.fulfill({ json: shipments });
    const shipment = shipments.find(row => path.includes("/" + row.id));
    if (!shipment) return route.fulfill({ status: 404 });
    if (path.endsWith("/message")) {
      const body = route.request().postDataJSON();
      expect(shipment.id).toBe("alpha");
      expect(body).toMatchObject({ text: "Draft for the first shipment", request_id: expect.any(String) });
      shipment.messages.push({ id: 2, at: 1800000000, role: "operator", status: "recorded", text: body.text });
    }
    return route.fulfill({ json: shipment });
  });
  await page.goto("/");
  await page.getByLabel("Access token").fill("operator-test-token");
  await page.getByRole("button", { name: "Open operations" }).click();
  const first = page.getByRole("button", { name: /TEST-2000/ });
  const second = page.getByRole("button", { name: /TEST-2001/ });
  const composer = page.getByRole("textbox", { name: "Operator reply" });
  await first.click();
  await composer.fill("Draft for the first shipment");
  await second.click();
  await composer.fill("Draft for the second shipment");
  await first.click();
  await expect(composer).toHaveValue("Draft for the first shipment");
  await composer.press("Enter");
  await expect(page.getByText("Draft for the first shipment", { exact: true })).toBeVisible();
  await second.click();
  await expect(composer).toHaveValue("Draft for the second shipment");
});
