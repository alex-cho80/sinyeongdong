import { expect, test, type Page, type Response } from "@playwright/test";

const SUMMARY = "/api/public/summary";

interface Summary {
  data_source: "MOCK" | "REAL" | "MIXED" | "NONE";
  parcels: number;
  buildings: number;
  households: number;
  voter_units: number | null;
  intent_rate: number | null;
  counts: Record<string, number | { suppressed: true; lt: number }>;
  by_housing_type: { type: string; count: number | { suppressed: true; lt: number } }[];
}

/** Opens the page and returns the summary response the page itself requested. */
async function openWithSummary(page: Page): Promise<Summary> {
  const isSummary = (r: Response) => r.url().includes(SUMMARY) && r.request().method() === "GET";
  const [res] = await Promise.all([page.waitForResponse(isSummary), page.goto("/")]);
  expect(res.status()).toBe(200);
  const data = (await res.json()) as Summary;
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByRole("heading", { name: "의사 확인 기준 동의율", exact: true })).toBeVisible();
  return data;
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

test("mobile 375px has no horizontal scroll", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await openWithSummary(page);
  const { scrollWidth, innerWidth } = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(scrollWidth).toBeLessThanOrEqual(innerWidth);
});

test("shows 산정 불가 and the 시험/없음 banner on an empty database", async ({ page }) => {
  const data = await openWithSummary(page);
  // never 0% for a missing rate
  const banner = page.getByRole("status", { name: "데이터 안내" });
  if (data.data_source === "NONE") {
    await expect(banner).toContainText("집계 대상 데이터가 아직 없습니다");
    await expect(page.getByText("산정 불가").first()).toBeVisible();
    await expect(page.getByRole("progressbar")).toHaveCount(0);
  } else {
    // database was seeded with mock data: the persistent test-data banner must show instead
    expect(["MOCK", "MIXED"]).toContain(data.data_source);
    await expect(banner).toContainText("시험 데이터입니다 — 실제 현황이 아닙니다");
  }
});

test("numbers shown come from the API response", async ({ page }) => {
  const data = await openWithSummary(page);
  const fmt = (n: number) => n.toLocaleString("ko-KR");
  await expect(page.getByText("전체 필지").locator("xpath=..")).toContainText(fmt(data.parcels));
  await expect(page.getByText("전체 건축물").locator("xpath=..")).toContainText(fmt(data.buildings));
  await expect(page.getByText("전체 세대(가구)").locator("xpath=..")).toContainText(fmt(data.households));
  const intentCard = page.locator("section", { has: page.getByRole("heading", { name: "의사 확인 기준 동의율", exact: true }) });
  if (data.intent_rate === null) {
    await expect(intentCard).toContainText("산정 불가");
  } else {
    await expect(intentCard).toContainText(`${(Math.round(data.intent_rate * 1000) / 10).toFixed(1)}%`);
  }
  const agree = data.counts.agree!;
  const agreeCard = page.getByRole("listitem").filter({ has: page.getByText("동의", { exact: true }) });
  await expect(agreeCard).toContainText(typeof agree === "number" ? fmt(agree) : `${agree.lt} 미만`);
  for (const b of data.by_housing_type) {
    const row = page.getByRole("row", { name: new RegExp(`^${b.type}`) });
    await expect(row).toContainText(typeof b.count === "number" ? fmt(b.count) : `${b.count.lt} 미만`);
  }
});
