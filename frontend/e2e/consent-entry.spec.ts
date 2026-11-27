import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { loginUi } from "./helpers";

/**
 * Admin consent entry against the real stack. The synthetic data (building 테스트빌라,
 * 소유자 A/B/C) and the role users are seeded in beforeAll through the e2e-seeder service
 * (e2e/seeder.py -> seed_consents.py) and cleared in afterAll, so the database is empty again for the
 * public empty-state spec whatever the file order.
 * Every test starts from a reset state (done through the API as the SUPER_ADMIN), no fixed sleeps.
 */
const PASSWORD = process.env.E2E_PASSWORD!;
const ADMIN = process.env.E2E_EMAIL!;
const DATA_ENTRY = "e2e-dataentry@example.org";
const REVIEWER = "e2e-reviewer@example.org";
const READ_ONLY = "e2e-readonly@example.org";

type State = Awaited<ReturnType<BrowserContext["storageState"]>>;
const states = new Map<string, State>();

/** Log in once per user and reuse the session cookie for every later context. */
async function contextFor(browser: Browser, email: string): Promise<BrowserContext> {
  const cached = states.get(email);
  if (cached) return browser.newContext({ storageState: cached });
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await loginUi(page, email); // replay-aware TOTP (I9)
  states.set(email, await ctx.storageState());
  await page.close();
  return ctx;
}

/** (0012) one OWNER's consent (a member of a unit); consent is entered per owner */
interface ApiRow {
  owner_id: string;
  owner_display_name: string;
  version: number;
}

async function csrf(ctx: BrowserContext): Promise<Record<string, string>> {
  const me = (await (await ctx.request.get("/api/auth/me")).json()) as { csrf_token: string };
  return { "X-CSRF-Token": me.csrf_token };
}

async function rows(ctx: BrowserContext): Promise<ApiRow[]> {
  const res = await ctx.request.get("/api/admin/consents?page_size=200&population=BUILDING");
  expect(res.status()).toBe(200);
  const body = (await res.json()) as { items: { members: { owner_id: string; display_name: string; version: number }[] }[] };
  return body.items
    .flatMap((u) => u.members)
    .map((m) => ({ owner_id: m.owner_id, owner_display_name: m.display_name, version: m.version }))
    .filter((r) => /^소유자 [ABC]$/.test(r.owner_display_name));
}

async function putRow(ctx: BrowserContext, owner: string, patch: Record<string, unknown>) {
  const row = (await rows(ctx)).find((r) => r.owner_display_name === owner)!;
  const res = await ctx.request.put(`/api/admin/consents/owners/${row.owner_id}`, {
    headers: await csrf(ctx),
    data: { ...patch, version: row.version },
  });
  expect(res.status()).toBe(200);
}

async function resetAll(ctx: BrowserContext) {
  for (const r of await rows(ctx)) {
    await putRow(ctx, r.owner_display_name, {
      intent: "UNKNOWN",
      document_submitted: false,
      confirmed_on: null,
      method: null,
      note: null,
    });
  }
}

const intentBox = (page: Page, owner: string) => page.getByRole("combobox", { name: `${owner} 동의` }); // (0012) labelled by the owner

async function openConsents(ctx: BrowserContext): Promise<Page> {
  const page = await ctx.newPage();
  await page.goto("/admin/consents");
  await expect(page.getByRole("heading", { name: "동의 대상자 관리" })).toBeVisible();
  await expect(page.getByText(/현재 권한:/)).toBeVisible();
  await expect(intentBox(page, "소유자 A")).toBeVisible();
  return page;
}

async function choose(page: Page, owner: string, label: string) {
  await intentBox(page, owner).click();
  await page.getByRole("option", { name: label, exact: true }).click();
}

const isConsentPut = (r: { url(): string; request(): { method(): string } }) =>
  /\/api\/admin\/consents\/owners\/[^/?]+$/.test(new URL(r.url()).pathname) && r.request().method() === "PUT";

const SEEDER = process.env.E2E_SEEDER_URL!;

async function seeder(action: "seed" | "seed-land" | "clear") {
  const res = await fetch(`${SEEDER}/${action}`, { method: "POST" });
  if (res.status !== 204) throw new Error(`e2e-seeder ${action} failed: ${res.status} ${await res.text()}`);
}

test.beforeAll(() => seeder("seed"));
test.afterAll(async () => {
  await seeder("clear");
  // /api/public/summary is cached by the backend (2 s in the e2e profile): wait until it reflects the empty database,
  // otherwise the public empty-state spec could see the seeded data (and skip) depending on timing
  const base = process.env.E2E_BASE_URL ?? "http://localhost:3000";
  await expect
    .poll(async () => ((await (await fetch(`${base}/api/public/summary`)).json()) as { parcels: number }).parcels, {
      timeout: 40_000,
    })
    .toBe(0);
});

test.beforeEach(async ({ browser }) => {
  const admin = await contextFor(browser, ADMIN);
  await resetAll(admin);
  await admin.close();
});

test("admin sets 동의 inline and the top summary updates without a navigation", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN);
  const page = await openConsents(ctx);

  let navigations = 0;
  page.on("framenavigated", (f) => {
    if (f === page.mainFrame()) navigations += 1;
  });
  await page.evaluate(() => ((window as unknown as { __marker: string }).__marker = "alive"));

  const agree = page.getByTestId("summary-BUILDING-AGREE");
  await expect(agree).toHaveText(/^\d+$/); // the first server summary has arrived
  const before = Number(await agree.innerText());
  const putDone = page.waitForResponse(isConsentPut);
  await choose(page, "소유자 A", "동의");

  // optimistic: the control changes at once; the counts come from the server's answer (0012: a derived
  // 공유 result is never guessed)
  await expect(intentBox(page, "소유자 A")).toHaveText("동의");
  expect((await putDone).status()).toBe(200);
  await expect(page.getByRole("status")).toHaveText(/저장됨/);
  await expect(agree).toHaveText(String(before + 1));

  expect(navigations).toBe(0);
  expect(await page.evaluate(() => (window as unknown as { __marker?: string }).__marker)).toBe("alive");

  // persisted
  await page.reload();
  await expect(intentBox(page, "소유자 A")).toHaveText("동의");
  await ctx.close();
});

test("a second admin session's stale edit shows the conflict message", async ({ browser }) => {
  const first = await contextFor(browser, ADMIN);
  const second = await contextFor(browser, DATA_ENTRY);
  const pageOne = await openConsents(first);
  const pageTwo = await openConsents(second);

  // session two changes 소유자 A first
  const saved = pageTwo.waitForResponse(isConsentPut);
  await choose(pageTwo, "소유자 A", "비동의");
  expect((await saved).status()).toBe(200);

  // session one still holds the old version: its edit is rejected, the row refreshed
  await choose(pageOne, "소유자 A", "동의");
  await expect(pageOne.getByText("다른 관리자가 먼저 수정했습니다. 최신 값으로 갱신했습니다")).toBeVisible();
  await expect(intentBox(pageOne, "소유자 A")).toHaveText("비동의");

  // and a retry on the refreshed row now works
  const retried = pageOne.waitForResponse(isConsentPut);
  await choose(pageOne, "소유자 A", "동의");
  expect((await retried).status()).toBe(200);
  await expect(intentBox(pageOne, "소유자 A")).toHaveText("동의");
  await first.close();
  await second.close();
});

test("reviewer sees only the verification checkbox", async ({ browser }) => {
  const admin = await contextFor(browser, ADMIN);
  // 소유자 B: agreed with a submitted document, ready to be verified
  await putRow(admin, "소유자 B", { intent: "AGREE", document_submitted: true });
  await admin.close();

  const ctx = await contextFor(browser, REVIEWER);
  const page = await openConsents(ctx);
  await expect(page.getByText(/수정 가능 항목: 검증만/)).toBeVisible();
  await expect(intentBox(page, "소유자 B")).toBeDisabled();
  await expect(page.getByRole("checkbox", { name: "소유자 B 동의서 제출" })).toBeDisabled();
  await expect(page.getByRole("button", { name: /비고 편집/ })).toHaveCount(0);
  // not submitted -> cannot be verified even by a reviewer
  await expect(page.getByRole("checkbox", { name: "소유자 A 검증" })).toBeDisabled();

  const verify = page.getByRole("checkbox", { name: "소유자 B 검증" });
  await expect(verify).toBeEnabled();
  const done = page.waitForResponse(isConsentPut);
  await verify.check();
  expect((await done).status()).toBe(200);
  await expect(verify).toBeChecked();
  await ctx.close();
});

test("data entry cannot toggle verification", async ({ browser }) => {
  const admin = await contextFor(browser, ADMIN);
  await putRow(admin, "소유자 B", { intent: "AGREE", document_submitted: true });
  await admin.close();

  const ctx = await contextFor(browser, DATA_ENTRY);
  const page = await openConsents(ctx);
  await expect(page.getByRole("checkbox", { name: "소유자 B 검증" })).toBeDisabled();
  await expect(intentBox(page, "소유자 B")).toBeEnabled();
  await ctx.close();
});

test("READ_ONLY cannot edit", async ({ browser }) => {
  const ctx = await contextFor(browser, READ_ONLY);
  const page = await openConsents(ctx);
  await expect(page.getByText(/수정 가능 항목: 없음/)).toBeVisible();
  await expect(intentBox(page, "소유자 A")).toBeDisabled();
  await expect(page.getByRole("checkbox", { name: "소유자 A 동의서 제출" })).toBeDisabled();
  await expect(page.getByRole("checkbox", { name: "소유자 A 검증" })).toBeDisabled();
  await expect(page.getByRole("button", { name: /비고 편집/ })).toHaveCount(0);

  // the backend enforces it too
  const row = (await rows(ctx)).find((r) => r.owner_display_name === "소유자 A")!;
  const res = await ctx.request.put(`/api/admin/consents/owners/${row.owner_id}`, {
    headers: await csrf(ctx),
    data: { intent: "AGREE", version: row.version },
  });
  expect(res.status()).toBe(403);
  await ctx.close();
});

test("failed save (network route abort) rolls back the select", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN);
  const page = await openConsents(ctx);
  const agree = page.getByTestId("summary-BUILDING-AGREE");
  await expect(agree).toHaveText(/^\d+$/); // wait for the real condition: the first server summary
  const before = await agree.innerText();

  await page.route(/\/api\/admin\/consents\/owners\/[^/?]+$/, (route) =>
    route.request().method() === "PUT" ? route.abort("failed") : route.continue(),
  );
  await choose(page, "소유자 A", "동의");

  await expect(page.getByText("저장하지 못했습니다. 변경을 되돌렸습니다.")).toBeVisible();
  await expect(intentBox(page, "소유자 A")).toHaveText("미확인");
  await expect(agree).toHaveText(before);

  // the toast offers a retry; with the network back it saves
  await page.unroute(/\/api\/admin\/consents\/owners\/[^/?]+$/);
  const retried = page.waitForResponse(isConsentPut);
  await page.getByRole("button", { name: "다시 시도" }).click();
  expect((await retried).status()).toBe(200);
  await expect(intentBox(page, "소유자 A")).toHaveText("동의");
  await ctx.close();
});

test("a late summary shows no number (never 0) and a failed save does not corrupt it", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN);
  const page = await ctx.newPage();
  let release!: () => void;
  const gate = new Promise<void>((r) => (release = r));
  await page.route("**/api/admin/dashboard", async (route) => {
    await gate;
    await route.continue();
  });
  await page.goto("/admin/consents");
  await expect(intentBox(page, "소유자 A")).toBeVisible();
  const agree = page.getByTestId("summary-BUILDING-AGREE");
  await expect(agree).toHaveCount(0); // unknown: no count at all, never 0

  await page.route(/\/api\/admin\/consents\/owners\/[^/?]+$/, (route) =>
    route.request().method() === "PUT" ? route.abort("failed") : route.continue(),
  );
  await choose(page, "소유자 A", "동의");
  await expect(page.getByText("저장하지 못했습니다. 변경을 되돌렸습니다.")).toBeVisible();
  await expect(agree).toHaveCount(0);

  release(); // the summary arrives after the failed save: the seeded rows are all 미확인
  await expect(agree).toHaveText("0");
  await expect(page.getByTestId("summary-BUILDING-UNKNOWN")).toHaveText("3");
  await ctx.close();
});


test("(0012) one consent per owner counts in BOTH rates; the 공유 대지 needs 3/4 of its co-owners", async ({ browser }) => {
  await seeder("seed-land"); // A, B and C co-own a building-less 대 (0013: only such parcels form 토지 units)
  const ctx = await contextFor(browser, ADMIN);
  const page = await openConsents(ctx);
  const b = page.getByTestId("summary-BUILDING-AGREE");
  const l = page.getByTestId("summary-LAND-AGREE");
  await expect(b).toHaveText("0");
  await expect(l).toHaveText("0");
  for (const [owner, building, land] of [["소유자 A", "1", "0"], ["소유자 B", "2", "0"], ["소유자 C", "3", "1"]] as const) {
    const done = page.waitForResponse(isConsentPut);
    await choose(page, owner, "동의");
    expect((await done).status()).toBe(200);
    await expect(b).toHaveText(building); // each 호 is its own 건물 unit
    await expect(l).toHaveText(land); // the 대지 is ONE 토지 unit: 1/3, 2/3 < 3/4, 3/3 >= 3/4
  }
  // the 토지 tab shows the same three owners in one unit with the derived result
  await page.getByRole("tab", { name: /토지 동의 대상/ }).click();
  const land = page.getByTestId("consent-table-LAND");
  await expect(land.getByText("공유자 3명 중 3명 동의 · 대표 기준 4분의 3 이상 충족 → 동의")).toBeVisible();
  // one entry, both rates: the owner chips say 건물 and 토지
  await expect(land.getByTestId("population-chips").first()).toHaveText(/건물.*토지/);
  for (const o of ["소유자 A", "소유자 B", "소유자 C"]) await expect(intentBox(page, o)).toHaveText("동의");
  await shoot(page, "land");
  await page.getByRole("tab", { name: /건물 동의 대상/ }).click();
  await expect(page.getByTestId("consent-table-BUILDING")).toBeVisible();
  await shoot(page, "building");
  await ctx.close();
});

/** SCREENSHOTS=1: 동의 대상자 관리 tabs for docs/design-system/screens (375 / 1280, no horizontal scroll). */
async function shoot(page: Page, tab: string) {
  if (!process.env.SCREENSHOTS) return;
  for (const w of [375, 1280]) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.waitForTimeout(300);
    await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
    const { sw, iw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(sw, `${tab} ${w}px has no horizontal scroll`).toBeLessThanOrEqual(iw);
    await page.screenshot({ path: `test-results/screens/admin-consents-${tab}-${w}.png`, fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}
