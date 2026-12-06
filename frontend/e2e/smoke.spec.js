import { test, expect } from "@playwright/test";

test("smoke: run resolver, toggle Custom Shortage Lab, switch views, and open Copilot", async ({
  page,
}) => {
  const auth = await page.request.post("/api/auth/manager-session", { data: { pin: process.env.MANAGER_PIN || "e2e-only-manager-pin" } });
  expect(auth.ok()).toBeTruthy();
  const { access_token } = await auth.json();
  await page.request.post("/api/reset", { headers: { Authorization: `Bearer ${access_token}` } });
  await page.goto("/");

  await expect(
    page.getByRole("heading", { name: /Service Bay Recovery Console · RO #4821/i })
  ).toBeVisible();

  // 1. Run Resolver
  await page.getByRole("button", { name: /Run Resolver/i }).click();
  await expect(page.getByText(/AUTONOMOUS_RECOVERED/i).first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Demo catalog match/i).first()).toBeVisible();

  await page.getByRole("button", { name: "Book demo courier" }).click();
  await page.getByRole("button", { name: "Queue demo customer update" }).click();
  await page.getByRole("button", { name: "Simulate delivery receipt" }).click();
  await expect(page.getByText(/Message reference.*DELIVERED/)).toBeVisible();
  await page.reload();
  await expect(page.getByText(/Message reference.*DELIVERED/)).toBeVisible();

  // 2. Toggle Custom Shortage Lab
  await page.getByRole("button", { name: /Custom Shortage Lab/i }).click();
  await expect(page.getByRole("button", { name: /Solve Custom/i })).toBeVisible();
  await page.getByRole("button", { name: /Hide Custom Lab/i }).click();

  // 3. Switch views: LangGraph & Bays, Chaos & Guardrails, Capacity Model
  await page.getByRole("button", { name: /LangGraph & Bays/i }).click();
  await expect(
    page.getByRole("heading", { name: /Multi-Agent Orchestration & 20-Bay Floor/i })
  ).toBeVisible();

  await page.getByRole("button", { name: /Chaos & Guardrails/i }).click();
  await expect(
    page.getByRole("heading", { name: /Chaos Trigger, Concurrency Race & Audit Trail/i })
  ).toBeVisible();

  await page.getByRole("button", { name: /Capacity Model/i }).click();
  await expect(
    page.getByRole("heading", { name: /Dealership Economics & Network Scalability/i })
  ).toBeVisible();

  // 4. Open Copilot Drawer
  await page.getByRole("button", { name: /Copilot/i }).click();
  await expect(page.getByRole("dialog", { name: /Service Advisor Copilot/i })).toBeVisible();
  await page.getByRole("button", { name: /Close Copilot/i }).click();
});

test("deadline demo protects the promise and waits for manager approval", async ({ page }) => {
  const pin = process.env.MANAGER_PIN || "e2e-only-manager-pin";
  const auth = await page.request.post("/api/auth/manager-session", { data: { pin } });
  expect(auth.ok()).toBeTruthy();
  const { access_token } = await auth.json();
  const reset = await page.request.post("/api/reset", { headers: { Authorization: `Bearer ${access_token}` } });
  expect(reset.ok()).toBeTruthy();

  await page.goto("/");
  await page.getByLabel("Manager PIN").fill(pin);
  const login = page.waitForResponse(response => response.url().endsWith("/api/auth/manager-session"));
  await page.getByRole("button", { name: "Sign in" }).click();
  expect((await login).ok()).toBeTruthy();
  await page.getByRole("button", { name: /deadline recovery demo/i }).click();
  const approve = page.getByRole("button", { name: /approve dispatch.*92/i });
  await expect(approve).toBeVisible();
  const result = page.waitForResponse(response => response.url().endsWith("/approve"));
  await approve.click();
  const response = await result;
  expect(response.ok()).toBeTruthy();
  const { resolution } = await response.json();
  expect(resolution.schedule_after.filter(slot => slot.state === "BACKFILL_RUN")).toHaveLength(2);
  expect(resolution.schedule_after.find(slot => slot.state === "COMPLETED").slot).toMatch(/13:45$/);
  expect(resolution.gross_recovered_usd).toBe(110);
  await expect(page.getByRole("button", { name: "Book demo courier" })).toBeVisible();
});
