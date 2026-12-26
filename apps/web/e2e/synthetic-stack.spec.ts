import { randomUUID } from "node:crypto";
import { expect, test, type APIRequestContext } from "@playwright/test";

async function shipment(request: APIRequestContext, awb: string, key: string) {
  const response = await request.get(`http://127.0.0.1:3101/v1/shipments/${awb}`, {
    headers: { Authorization: `Bearer ${key}` },
  });
  await expect(response).toBeOK();
  return response.json();
}

test("a judge can confirm a reattempt through the documented evaluator API", async ({ request }) => {
  const awb = `EVAL-${randomUUID()}`;
  const key = "synthetic-eval-tms";
  const started = await request.post("/api/eval/conversations", { data: { awb, tms_api_key: key } });
  await expect(started).toBeOK();
  const result = await started.json();
  expect(result).toEqual({ conversation_id: expect.any(String), messages: [{ text: expect.any(String) }] });

  const path = `/api/eval/conversations/${result.conversation_id}/messages`;
  const proposal = await request.post(path, { data: { text: "tomorrow morning" } });
  await expect(proposal).toBeOK();
  expect(await proposal.json()).toEqual({ messages: [{ text: expect.stringContaining("2026-12-22") }] });
  expect(await shipment(request, awb, key)).toEqual({ timeline: [], write_attempts: 0 });

  const confirmed = await request.post(path, { data: { text: "YES" } });
  await expect(confirmed).toBeOK();
  expect(await confirmed.json()).toEqual({ messages: [{ text: "Your confirmed change has been recorded." }] });
  const duplicate = await request.post(path, { data: { text: "YES" } });
  await expect(duplicate).toBeOK();
  expect(await duplicate.json()).toEqual({ messages: [] });

  const updated = await shipment(request, awb, key);
  expect(updated.write_attempts).toBeGreaterThan(1);
  expect(updated.timeline).toEqual([expect.objectContaining({
    type: "reattempt_scheduled", payload: expect.objectContaining({ date: "2026-12-22", slot: "morning" }),
  })]);
});

test("the evaluator page takes a sandbox shipment through customer confirmation", async ({ page }) => {
  await page.goto("/evaluate");
  await page.getByLabel("Shipment AWB").fill(`EVAL-${randomUUID()}`);
  await page.getByLabel("TMS sandbox key").fill("synthetic-eval-tms");
  await page.getByRole("button", { name: "Open shipment" }).click();
  await expect(page.getByRole("heading", { name: "Conversation", exact: true })).toBeVisible();
  const message = page.getByLabel("Customer message");
  await message.fill("tomorrow morning");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByText(/2026-12-22/)).toBeVisible();
  await message.fill("YES");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByText("Your confirmed change has been recorded.")).toBeVisible();
  await expect(page.getByLabel("TMS sandbox key")).toHaveCount(0);
});

test("an operator can open chat and verify a customer's reconciled reattempt", async ({ page, request }) => {
  const awb = `CHAT-${randomUUID()}`;
  await page.goto("/");
  await page.getByLabel("Access token").fill("synthetic-operator");
  await page.getByRole("button", { name: "Open operations" }).click();
  await page.getByRole("button", { name: "Shipment intake" }).click();
  await page.getByLabel("Sandbox AWB").fill(awb);
  await page.getByRole("button", { name: "Open sandbox" }).click();
  await page.getByRole("button", { name: "Generate link" }).click();
  const popup = page.waitForEvent("popup");
  await page.getByRole("link", { name: "Open chat" }).click();
  const chat = await popup;
  await expect(chat.getByRole("heading", { name: "Delivery support" })).toBeVisible();
  const composer = chat.getByRole("textbox", { name: "Customer message" });
  await composer.fill("tomorrow morning");
  await composer.press("Enter");
  await expect(chat.getByText("Confirm this change", { exact: true })).toBeVisible();
  expect((await shipment(request, awb, "synthetic-chat-tms")).write_attempts).toBe(0);
  await chat.getByRole("button", { name: "Yes", exact: true }).click();
  await expect(chat.getByRole("status")).toHaveText("Your shipment update has been recorded.");

  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await page.getByRole("button", { name: "Timeline", exact: true }).click();
  const timeline = page.getByRole("complementary", { name: "Shipment details" });
  await expect(timeline.getByText("TMS update finished", { exact: true })).toBeVisible();
  await expect(timeline.getByText("Verified by reconciliation", { exact: true })).toBeVisible();

  const updated = await shipment(request, awb, "synthetic-chat-tms");
  expect(updated.write_attempts).toBeGreaterThan(1);
  expect(updated.timeline).toHaveLength(1);
});
