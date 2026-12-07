import { expect, test, type Page, type Response } from "@playwright/test";

const SUMMARY = "/api/public/summary";

type Count = number | { suppressed: true; lt: number };

/** 토지등소유자 동의율 (건물 + 건물 없는 토지, 사람 단위). The resident page shows this one figure only. */
interface Unified {
  status: "PROVISIONAL" | "OFFICIAL" | "UNAVAILABLE";
  voter_units: number | null;
  intent_rate: number | null;
  counts: Record<string, Count>;
  unassigned_assets?: Count | null;
  denominator_all?: number | null;
  rate_all?: number | null;
}

interface Summary {
  data_source: "MOCK" | "REAL" | "MIXED" | "NONE";
  unified?: Unified | null;
}

const TITLE = "토지등소유자 동의율";

/** Opens the page and returns the summary response the page itself requested. */
async function openWithSummary(page: Page): Promise<Summary> {
  const isSummary = (r: Response) => r.url().includes(SUMMARY) && r.request().method() === "GET";
  const [res] = await Promise.all([page.waitForResponse(isSummary), page.goto("/")]);
  expect(res.status()).toBe(200);
  const data = (await res.json()) as Summary;
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  // (user decision 2026-12-07) ONE rate for residents: 토지등소유자 동의율; no 건물/토지 split anywhere
  await expect(page.getByRole("heading", { name: TITLE, exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: /건물 동의율|토지 동의율/ })).toHaveCount(0);
  await expect(page.getByTestId("hero")).toHaveCount(0);
  return data;
}

/** (user decision 2026-12-02) the '자세한 현황 보기' section (compositions, 대상 규모 cards, trend) is gone from the public page. */
async function expectNoDetailsSection(page: Page) {
  await expect(page.getByText("자세한 현황 보기")).toHaveCount(0);
  await expect(page.getByTestId("details")).toHaveCount(0);
  await expect(page.locator("details, summary")).toHaveCount(0);
  for (const text of ["전체 필지", "건축물대장 기준 세대수", "전유부(호) 수"]) await expect(page.getByText(text, { exact: true })).toHaveCount(0);
}

test("public page has no inputs or mutating requests", async ({ page }) => {
  const methods: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).origin === "http://localhost:3000") methods.push(r.method());
  });
  await openWithSummary(page);
  await expect(page.locator("form, input, textarea, select")).toHaveCount(0);
  // (the only exclusion is the Next dev-server logo button, which is not part of the app and absent in production)
  const found = await page
    .locator(":is(button, [role=button], [type=submit]):not([data-next-mark])")
    .evaluateAll((els) => els.map((e) => e.outerHTML.slice(0, 120)));
  expect(found).toEqual([]);
  await expect(page.locator('a[href*="admin"]')).toHaveCount(0);
  expect(methods.length).toBeGreaterThan(0);
  expect(methods.filter((m) => m !== "GET")).toEqual([]);
});

test("makes no third-party requests", async ({ page }) => {
  const foreign: string[] = [];
  page.on("request", (r) => {
    const u = new URL(r.url());
    if (!["localhost", ""].includes(u.hostname) && u.protocol.startsWith("http")) foreign.push(r.url());
  });
  await openWithSummary(page);
  expect(foreign).toEqual([]);
});

test("375 / 768 / 1280px: the 토지등소유자 동의율 card, no horizontal scroll, no details section", async ({ page }) => {
  for (const w of [375, 768, 1280]) {
    await page.setViewportSize({ width: w, height: 900 });
    await openWithSummary(page);
    const dim = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
    expect(dim.scrollWidth, `${w}px has no horizontal scroll`).toBeLessThanOrEqual(dim.innerWidth);
    await expect(page.getByTestId("unified")).toBeVisible();
    await expectNoDetailsSection(page);
  }
});

// The two state tests are explicit about the DB state they need and SKIP (visibly, with a reason)
// when the database is in the other state; run once empty and once after seed_public_mock.py.
test("shows 산정 불가 and the 없음 banner on an empty database, never 0%", async ({ page }) => {
  const data = await openWithSummary(page);
  test.skip(data.data_source !== "NONE", `needs an empty e2e database (data_source is ${data.data_source}); run before seed_public_mock.py`);
  await expect(page.getByRole("status", { name: "데이터 안내" })).toContainText("집계 대상 데이터가 아직 없습니다");
  await expect(page.getByTestId("unified-headline")).toHaveText("산정 불가");
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByText(/(^|\s)0(\.0)?%/)).toHaveCount(0);
});

test("shows the 시험 데이터 banner and the 잠정 figure, with no thresholds, on a MOCK-seeded database", async ({ page }) => {
  const data = await openWithSummary(page);
  test.skip(data.data_source !== "MOCK", `needs MOCK data (data_source is ${data.data_source}); run seed_public_mock.py first`);
  await expect(page.getByRole("status", { name: "데이터 안내" })).toContainText("시험 데이터입니다 — 실제 현황이 아닙니다");
  expect(data.unified).toBeTruthy();
  await expect(page.getByTestId("status-chip-UNIFIED")).toHaveText("잠정");
  await expect(page.getByTestId("unified-figure")).toBeVisible();
  await expect(page.getByTestId("unified-targets")).toHaveCount(0); // user decision: no 필요 동의 수 / 추가 필요 on the public page
  await expect(page.getByTestId("unified-composition")).toHaveCount(0);
  await expect(page.locator("body")).not.toContainText(/필요 동의|추가 필요|1차 목표|2차 목표/);
});

test("numbers shown come from the API response", async ({ page }) => {
  const data = await openWithSummary(page);
  const u = data.unified ?? null;
  const pct = (r: number) => `${(Math.round(r * 1000) / 10).toFixed(1)}%`;
  const figure = u && u.status !== "UNAVAILABLE" ? (u.rate_all ?? u.intent_rate) : null;
  if (figure === null) await expect(page.getByTestId("unified-headline")).toHaveText("산정 불가");
  else await expect(page.getByTestId("unified-figure")).toHaveText(pct(figure));
  await expectNoDetailsSection(page);
  await expect(page.getByRole("heading", { name: "현황 읽는 법" })).toHaveCount(0);
  await expect(page.getByText("건축물 유형별")).toHaveCount(0);
});

// A synthetic summary (page.route; no seeder can produce the shape): 동의 118 / 모수 244 = 48.4% on the page.
test("a synthetic summary: the figure, 동의 and 모수, and nothing about 건물/토지 or thresholds", async ({ page }) => {
  const pop = (p: string) => ({ population: p, voter_units: 10, counts: { agree: 5, disagree: 3, pending: 1, unknown: 1 }, intent_rate: 0.5,
    official_rate: null, status: "PROVISIONAL", target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [], suppressed: false });
  const body = {
    as_of: "2026-12-07", updated_at: "2026-12-07T01:00:00Z", parcels: 159, buildings: 119, households: null, households_unknown_buildings: 0,
    dwellings: null, dwellings_unknown_buildings: 0, min_cell: 1, data_source: "REAL", basis_note: "합성 예시 데이터입니다.", by_housing_type: [],
    building: pop("BUILDING"), land: pop("LAND"),
    unified: { status: "PROVISIONAL", voter_units: 136, counts: { agree: 118, disagree: 15, pending: 3, unknown: 0 }, intent_rate: 118 / 136,
      unassigned_assets: 108, denominator_all: 244, rate_all: 118 / 244, trend: [], provisional_reasons: [], suppressed: false },
  };
  await page.route(`**${SUMMARY}`, (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }));
  for (const w of [375, 768, 1280]) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.goto("/");
    await expect(page.getByTestId("unified-figure")).toHaveText("48.4%");
    await expect(page.getByTestId("unified-counts")).toContainText("118");
    await expect(page.getByTestId("unified-counts")).toContainText("244");
    await expect(page.getByTestId("status-chip-UNIFIED")).toHaveText("잠정");
    await expect(page.locator("body")).not.toContainText(/건물 동의율|토지 동의율|필요 동의|추가 필요/);
    const dim = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(dim.sw, `${w}px has no horizontal scroll`).toBeLessThanOrEqual(dim.iw);
  }
});
