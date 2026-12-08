import { test, expect } from "@playwright/test";

const MANAGER_PIN = process.env.MANAGER_PIN || "e2e-only-manager-pin";
const ADVISOR_PIN = process.env.ADVISOR_PIN || "e2e-only-advisor-pin";

async function signInUi(page, role, pin) {
  await page.goto("/");
  await page.getByLabel("Sign-in Role").selectOption(role);
  await page.getByLabel("Session PIN").fill(pin);
  const login = page.waitForResponse((r) => r.url().endsWith("/api/auth/session"));
  await page.getByRole("button", { name: /^Sign in$/i }).click();
  expect((await login).ok()).toBeTruthy();
}

let cachedManagerToken = null;

async function resetBackend(page) {
  if (!cachedManagerToken) {
    const auth = await page.request.post("/api/auth/manager-session", { data: { pin: MANAGER_PIN } });
    expect(auth.ok()).toBeTruthy();
    cachedManagerToken = (await auth.json()).access_token;
  }
  const reset = await page.request.post("/api/reset", { headers: { Authorization: `Bearer ${cachedManagerToken}` } });
  expect(reset.ok()).toBeTruthy();
}

test("flagship: deadline recovery approval, fulfillment lifecycle, and reload persistence", async ({ page }) => {
  await resetBackend(page);
  await signInUi(page, "MANAGER", MANAGER_PIN);

  await expect(page.getByRole("heading", { name: /Protect every pickup promise./i })).toBeVisible();

  // 1. Run Deadline recovery demo -> holds at Manager Gate
  await page.getByRole("button", { name: /Deadline recovery demo/i }).click();
  await expect(page.getByRole("heading", { name: /Bay 04 can finish by 13:45/i })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/70 minutes/i).first()).toBeVisible();

  // Compare alternatives shows Store #2 misses 13:45 while Store #3 holds with $192.50 gross / +$86.75 net
  await page.getByRole("button", { name: /Compare alternatives/i }).click();
  await expect(page.getByRole("cell", { name: /Misses/i }).first()).toBeVisible();

  // 2. Manager approves $92 transfer
  const approve = page.getByRole("button", { name: /Approve dispatch.*92/i });
  await expect(approve).toBeVisible();
  const result = page.waitForResponse((r) => r.url().endsWith("/approve"));
  await approve.click();
  const response = await result;
  expect(response.ok()).toBeTruthy();
  const { resolution } = await response.json();
  expect(resolution.schedule_after.filter((s) => s.state === "BACKFILL_RUN")).toHaveLength(2);
  expect(resolution.schedule_after.find((s) => s.state === "PROPOSED_RESUME").slot).toMatch(/13:45$/);
  expect(resolution.gross_recovered_usd).toBe(192.5);
  expect(resolution.net_saved_usd).toBe(86.75);

  // 3. Complete fulfillment lifecycle (courier dispatch -> customer update -> delivery -> completion)
  await page.getByRole("button", { name: "Book demo courier" }).click();
  await page.getByRole("button", { name: "Queue demo customer update" }).click();
  await page.getByRole("button", { name: "Simulate delivery receipt" }).click();
  await page.getByText("Reservation details", { exact: true }).click();
  await expect(page.getByText(/Message: Delivered/)).toBeVisible();
  await page.getByRole("button", { name: "Mark part delivered" }).click();
  await page.getByRole("button", { name: "Complete repair" }).click();
  await expect(page.locator(".dispatch-stepper li.done").filter({ hasText: "Part received & repair completed" })).toBeVisible();

  // 4. Reload page and verify persisted receipts and session survive
  await page.reload();
  await page.getByText("Reservation details", { exact: true }).click();
  await expect(page.getByText(/Message: Delivered/)).toBeVisible();
  await expect(page.locator(".dispatch-stepper li.done").filter({ hasText: "Part received & repair completed" })).toBeVisible();
});

test("rejection, duplicate lock, uncertain reservation reconciliation, and navigation", async ({ page }) => {
  await resetBackend(page);
  await signInUi(page, "MANAGER", MANAGER_PIN);

  // 1. Rejection flow releases lock & preserves schedule
  await page.getByRole("button", { name: /Expensive transfer/i }).click();
  const rejectBtn = page.getByRole("button", { name: /Reject & hold/i });
  await expect(rejectBtn).toBeVisible({ timeout: 15_000 });
  await rejectBtn.click();
  await expect(page.getByText(/Manager rejected hold/i).first()).toBeVisible();

  // 2. Uncertain reservation -> RECONCILE state -> Diagnostics reconciliation releases hold
  await resetBackend(page);
  await page.reload();
  await page.getByRole("button", { name: /Uncertain reservation/i }).click();
  await expect(page.getByText(/Reservation unconfirmed/i).first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: /Manual reconciliation in Diagnostics/i }).click();
  await expect(page.getByRole("heading", { name: /Every decision, explained./i })).toBeVisible();

  const holdSelect = page.getByLabel("Reservation hold");
  const firstHoldOption = await holdSelect.locator("option").nth(1).getAttribute("value");
  expect(firstHoldOption).toBeTruthy();
  await holdSelect.selectOption(firstHoldOption);
  await page.getByLabel("Provider reference").fill("DMS-CHK-902");
  await page.getByLabel(/Verification evidence/i).fill("Verified with Sister Store 3 desk that no hold was recorded.");
  await page.getByRole("button", { name: /Confirm no reservation and release hold/i }).click();
  await expect(page.getByText(/Run a new recovery plan/i)).toBeVisible();

  // 3. Duplicate booking race scenario in Diagnostics
  await page.getByRole("button", { name: /Fire Simultaneous Requests/i }).click();
  await expect(page.getByText(/LOCK_ACQUIRED/i).first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/RACE_BLOCKED_REROUTED/i).first()).toBeVisible();

  // 4. Other views + Assistant drawer
  await page.getByRole("button", { name: /Shop Floor & Stock/i }).click();
  await expect(page.getByRole("heading", { name: /One view of your workshop./i })).toBeVisible();
  await page.getByRole("button", { name: /Capacity Model/i }).click();
  await expect(page.getByRole("heading", { name: /Understand the capacity opportunity./i })).toBeVisible();
  await page.getByRole("button", { name: /Assistant/i }).click();
  await expect(page.getByRole("dialog", { name: /Service Advisor Assistant/i })).toBeVisible();
  await page.getByRole("button", { name: /Close Service advisor assistant/i }).click();

  // 5. Delay-triggered replan on Recovery Workspace shows What changed diff (v1 -> v2)
  await resetBackend(page);
  await page.reload();
  await page.getByRole("button", { name: /Recovery Workspace/i }).click();
  await page.getByRole("button", { name: /Plan recovery/i }).first().click();
  await expect(page.getByRole("button", { name: /Report \+25m delay and replan/i })).toBeVisible({ timeout: 15_000 });
  const replanResp = page.waitForResponse((r) => r.url().includes("/replan"));
  await page.getByRole("button", { name: /Report \+25m delay and replan/i }).click();
  expect((await replanResp).ok()).toBeTruthy();
  await expect(page.getByText(/What changed\? \(v1 → v2\)/i)).toBeVisible();
  await expect(page.getByText(/Renewed approval required/i).first()).toBeVisible();
});

test("advisor role cannot approve >$75 transfers on the server", async ({ page }) => {
  await resetBackend(page);
  await signInUi(page, "ADVISOR", ADVISOR_PIN);

  await page.getByRole("button", { name: /Expensive transfer/i }).click();
  const approve = page.getByRole("button", { name: /Approve dispatch.*92/i });
  await expect(approve).toBeVisible({ timeout: 15_000 });
  const respPromise = page.waitForResponse((r) => r.url().endsWith("/approve"));
  await approve.click();
  const resp = await respPromise;
  expect(resp.status()).toBe(403);
  await expect(page.getByText(/Service Manager role required/i).first()).toBeVisible();
});

test("judge additions: evidence panel, beat popcorn, live disruptions, phone companion QR sync, and CSV import", async ({ page, context }) => {
  const browserErrors = [];
  page.on("pageerror", (err) => browserErrors.push(err.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") browserErrors.push(msg.text());
  });
  await resetBackend(page);
  await signInUi(page, "MANAGER", MANAGER_PIN);

  // 1. Solve Deadline recovery demo -> verify "Why this decision?" evidence panel
  await page.getByRole("button", { name: /Deadline recovery demo/i }).click();
  await page.getByText(/Decision evidence & constraint checks/i).click();
  await expect(page.getByText(/Misses Promise/i).first()).toBeVisible();

  // 2. Beat Popcorn Challenge
  await page.getByText("Workspace tools", { exact: true }).click();
  await page.getByRole("button", { name: /Beat Popcorn Challenge/i }).click();
  await page.getByRole("button", { name: /Compare vs Popcorn/i }).click();
  await expect(page.getByText(/Result \(POPCORN\)/i)).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: /Close Beat Popcorn challenge/i }).click();

  // 3. Live Disruption Controls (Tech Absent -> cascades; Store Stockout -> reroutes)
  await resetBackend(page);
  await page.reload();
  await page.getByRole("button", { name: /Routine shortage/i }).click();
  await expect(page.getByRole("button", { name: /Tech Absent/i })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: /Tech Absent/i }).click();
  await expect(page.getByText(/Primary technician absent/i).first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: /Store Stockout/i }).click();
  await expect(page.getByText(/Live stockout/i).first()).toBeVisible({ timeout: 15_000 });

  // 4. Customer Companion QR + Signed Live Phone Page Sync
  await page.getByRole("button", { name: /Customer Companion Preview/i }).click();
  await expect(page.getByAltText(/QR code for RO #4821 phone companion/i)).toBeVisible({ timeout: 10_000 });
  const phoneLink = page.getByRole("link", { name: /Open Phone View/i });
  await expect(phoneLink).toBeVisible({ timeout: 10_000 });
  const signedHref = await phoneLink.getAttribute("href");
  expect(signedHref).toContain("?token=");

  // Unsigned companion route is rejected with signed-link message
  const unsignedPhone = await context.newPage();
  await unsignedPhone.goto("/companion/RO%20%234821");
  await expect(unsignedPhone.getByText(/Signed customer companion link required/i)).toBeVisible({ timeout: 10_000 });
  await unsignedPhone.close();

  const phonePage = await context.newPage();
  await phonePage.goto(signedHref);
  await expect(phonePage.getByText(/Popcorn Service Companion/i)).toBeVisible({ timeout: 10_000 });
  await phonePage.getByRole("button", { name: /Confirm .* Pickup Window/i }).click();
  await expect(phonePage.getByText(/Confirmed \(CONFIRM_ETA\)/i)).toBeVisible({ timeout: 10_000 });
  await phonePage.close();
  await page.reload();
  await page.getByRole("button", { name: /Customer Companion Preview/i }).click();
  await expect(page.getByText(/Phone Confirmed: Pickup time confirmed/i)).toBeVisible({ timeout: 10_000 });

  // 5. Custom Dealership CSV Import & Live Solve + Beat Popcorn preserves custom_shortage
  await page.getByRole("button", { name: /Close Customer portal preview/i }).click();
  await page.getByText("Workspace tools", { exact: true }).click();
  await page.getByRole("button", { name: /Import Custom CSV/i }).click();
  await page.getByRole("button", { name: /Load Sample Custom EV Dealership CSV/i }).click();
  await page.getByRole("button", { name: /Validate & Solve CSV/i }).click();
  await expect(page.getByText(/Solved RO #9101/i)).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: /Close Import dealership CSV/i }).click();

  await page.getByText("Workspace tools", { exact: true }).click();
  await page.getByRole("button", { name: /Beat Popcorn Challenge/i }).click();
  const customChallengeReq = page.waitForRequest((req) => req.url().includes("/api/challenge/compare") && req.method() === "POST");
  await page.getByRole("button", { name: /Compare vs Popcorn/i }).click();
  const reqBody = JSON.parse((await customChallengeReq).postData() || "{}");
  expect(reqBody.scenario).toBe("custom_shortage");
  expect(reqBody.ro_id).toBe("RO #9101");
  expect(reqBody.sandbox_id).toBeTruthy();
  await expect(page.getByText(/Holds 13:30/i)).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: /Close Beat Popcorn challenge/i }).click();

  // 6. Complete customer journey on imported CSV (SMS ack + demo courier dispatch) with zero console errors
  await page.getByRole("button", { name: /Simulate Customer Reply/i }).click();
  await expect(page.getByText(/Simulated reply recorded/i).first()).toBeVisible({ timeout: 10_000 });
  await page.getByRole("button", { name: /Book demo courier/i }).click();
  await expect(page.getByText("Courier dispatched", { exact: true })).toBeVisible({ timeout: 10_000 });
  expect(browserErrors).toEqual([]);
});


test("showcase: additive data and section launchers work for manager and advisor", async ({ page }) => {
  await resetBackend(page);
  await signInUi(page, "MANAGER", MANAGER_PIN);
  await page.getByRole("button", { name: "Judge demo guide", exact: true }).click();
  const loaded = page.waitForResponse(r => r.url().endsWith("/api/demo/showcase"));
  await page.getByRole("button", { name: "Load showcase data", exact: true }).click();
  expect((await loaded).ok()).toBeTruthy();
  await expect(page.getByText("Showcase dataset loaded", { exact: true })).toBeVisible();
  const repeated = page.waitForResponse(r => r.url().endsWith("/api/demo/showcase"));
  await page.getByRole("button", { name: "Load showcase data", exact: true }).click();
  expect(Object.values((await (await repeated).json()).added)).toEqual([0, 0, 0, 0]);
  await page.getByRole("button", { name: "Close Judge demo guide", exact: true }).click();
  const advisorAuth = await page.request.post("/api/auth/session", { data: { role: "ADVISOR", pin: ADVISOR_PIN } });
  const advisorToken = (await advisorAuth.json()).access_token;
  const denied = await page.request.post("/api/demo/showcase", { headers: { Authorization: `Bearer ${advisorToken}` } });
  expect(denied.status()).toBe(403);

  for (const role of ["MANAGER", "ADVISOR"]) {
    if (role === "ADVISOR") {
      await page.getByText("Manager", { exact: true }).click();
      await page.getByRole("button", { name: "Sign out", exact: true }).click();
      await signInUi(page, role, ADVISOR_PIN);
    }
    await page.getByRole("button", { name: "Judge demo guide", exact: true }).click();
    await page.getByRole("button", { name: "Explore Shop floor and stock", exact: true }).click();
    const tiles = page.locator(".bay-tile");
    await expect(tiles).toHaveCount(20);
    for (let i = 0; i < 20; i++) {
      await tiles.nth(i).click();
      await expect(tiles.nth(i)).toHaveAttribute("aria-pressed", "true");
    }
    await expect(page.getByText(/Synthetic showcase work order/)).toBeVisible();
    await page.getByRole("button", { name: /Capacity model/i }).click();
    await page.getByRole("button", { name: "Small dealership", exact: true }).click();
    await expect(page.getByText(/12-MONTH CAPACITY SCENARIO \(8 BAYS\)/i)).toBeVisible();
    await page.getByRole("button", { name: "Large dealership", exact: true }).click();
    await expect(page.getByText(/12-MONTH CAPACITY SCENARIO \(40 BAYS\)/i)).toBeVisible();
    await page.getByRole("button", { name: /Diagnostics/i }).first().click();
    await expect(page.getByText(/Synthetic history:/).first()).toBeVisible();
    await expect(page.getByText("synthetic_showcase_history").first()).toBeVisible();
    await page.getByRole("button", { name: "Judge demo guide", exact: true }).click();
    await page.getByRole("button", { name: "Explore Tekion APC contracts", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "Tekion APC contracts", exact: true })).toBeVisible();
    await expect(page.getByText("Loading Tekion APC schema contracts...")).toHaveCount(0);
    await page.getByRole("button", { name: "Close Tekion APC contracts", exact: true }).click();
    await page.getByRole("button", { name: "Judge demo guide", exact: true }).click();
    await page.getByRole("button", { name: "Explore Custom shortage lab", exact: true }).click();
    await page.getByRole("button", { name: "Use demo Audi VIN", exact: true }).click();
    await expect(page.getByLabel("VIN (vPIC + NHTSA Recalls)")).toHaveValue("WA1VAAF77RD018421");
    await page.getByRole("button", { name: "Close Custom shortage lab", exact: true }).click();
  }
});
