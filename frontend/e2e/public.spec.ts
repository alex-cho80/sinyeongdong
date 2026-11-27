import { expect, test, type Page, type Response } from "@playwright/test";

const SUMMARY = "/api/public/summary";

type Count = number | { suppressed: true; lt: number };

/** (0012) one population's block: 건물 동의율 or 토지 동의율 (never a combined rate) */
interface Block {
  population: "BUILDING" | "LAND";
  voter_units: number | null;
  intent_rate: number | null;
  official_rate: number | null;
  status: "PROVISIONAL" | "OFFICIAL" | "UNAVAILABLE";
  target?: { num: number; den: number; op: "GTE" | "GT" } | null;
  counts: Record<string, Count>;
  unassigned_assets?: Count | null;
  rate_all?: number | null;
}

interface Summary {
  data_source: "MOCK" | "REAL" | "MIXED" | "NONE";
  parcels: number;
  buildings: number;
  households: number | null;
  dwellings: number | null;
  exclusive_units?: number | null;
  building: Block;
  land: Block;
  by_housing_type: { type: string; count: Count }[];
}

const TITLE = { BUILDING: "건물 동의율", LAND: "토지 동의율" } as const;

/** Opens the page and returns the summary response the page itself requested. */
async function openWithSummary(page: Page): Promise<Summary> {
  const isSummary = (r: Response) => r.url().includes(SUMMARY) && r.request().method() === "GET";
  const [res] = await Promise.all([page.waitForResponse(isSummary), page.goto("/")]);
  expect(res.status()).toBe(200);
  const data = (await res.json()) as Summary;
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  // (0012) two rate cards, each its own heading
  await expect(page.getByRole("heading", { name: TITLE.BUILDING, exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: TITLE.LAND, exact: true })).toBeVisible();
  return data;
}

/** (M) the details below the hero sit in a native <details>; open it if the viewport started it collapsed. */
async function openDetails(page: Page) {
  const details = page.getByTestId("details");
  if (!(await details.evaluate((d) => (d as HTMLDetailsElement).open))) {
    await page.getByText("자세한 현황 보기", { exact: true }).click();
  }
  await expect(details).toHaveJSProperty("open", true);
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
  await openDetails(page);
  expect(foreign).toEqual([]);
});

test("mobile 375px: no horizontal scroll, hero first, details collapsed and opened by a 44px summary", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await openWithSummary(page);
  const width = () => page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
  let w = await width();
  expect(w.scrollWidth).toBeLessThanOrEqual(w.innerWidth);
  const details = page.getByTestId("details");
  await expect(details).toHaveJSProperty("open", false);
  await expect(page.getByText("전체 필지")).toBeHidden();
  const summary = details.locator(":scope > summary");
  expect((await summary.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  // keyboard: the summary is focusable and toggles with Enter
  await summary.focus();
  await page.keyboard.press("Enter");
  await expect(details).toHaveJSProperty("open", true);
  await expect(page.getByText("전체 필지")).toBeVisible();
  w = await width();
  expect(w.scrollWidth).toBeLessThanOrEqual(w.innerWidth);
});

test("one hero: the two rates side by side from 768px, stacked (건물 first) at 375px", async ({ page }) => {
  for (const [w, side] of [[375, false], [768, true], [1280, true]] as const) {
    await page.setViewportSize({ width: w, height: 900 });
    await openWithSummary(page);
    const hero = page.getByTestId("hero");
    await expect(hero.getByRole("heading", { name: "동의율 현황", level: 2 })).toBeVisible();
    const b = (await hero.getByTestId("hero-BUILDING").boundingBox())!;
    const l = (await hero.getByTestId("hero-LAND").boundingBox())!;
    if (side) {
      expect(Math.abs(b.y - l.y), `${w}px: same row`).toBeLessThan(2);
      expect(l.x).toBeGreaterThan(b.x);
    } else {
      expect(l.y, `${w}px: stacked`).toBeGreaterThanOrEqual(b.y + b.height - 1);
    }
  }
});

test("desktop 1280px: the details start open", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await openWithSummary(page);
  await expect(page.getByTestId("details")).toHaveJSProperty("open", true);
});

// The two state tests are explicit about the DB state they need and SKIP (visibly, with a reason)
// when the database is in the other state; run once empty and once after seed_public_mock.py.
test("shows 아직 자료 없음 and the 없음 banner on an empty database", async ({ page }) => {
  const data = await openWithSummary(page);
  test.skip(data.data_source !== "NONE", `needs an empty e2e database (data_source is ${data.data_source}); run before seed_public_mock.py`);
  await expect(page.getByRole("status", { name: "데이터 안내" })).toContainText("집계 대상 데이터가 아직 없습니다");
  for (const pop of ["BUILDING", "LAND"] as const) {
    const hero = page.getByTestId(`hero-${pop}`);
    await expect(hero.getByText("아직 자료 없음")).toBeVisible(); // (K) the empty state, never 0%
    await expect(page.getByTestId(`target-block-${pop}`)).toHaveCount(0); // no approved target on an empty DB
  }
  await expect(page.getByTestId("target-pending-BUILDING")).toHaveText("목표 동의율은 정책 승인 후 표시됩니다");
  await expect(page.getByTestId("target-pending-LAND")).toHaveText("토지 목표 동의율은 정책에서 정해지면 표시됩니다");
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByText(/(^|\s)0(\.0)?%/)).toHaveCount(0);
});

test("shows the 시험 데이터 banner, the 잠정 rate and the approved target without a verdict on a MOCK-seeded database", async ({ page }) => {
  const data = await openWithSummary(page);
  test.skip(data.data_source !== "MOCK", `needs MOCK data (data_source is ${data.data_source}); run seed_public_mock.py first`);
  await expect(page.getByRole("status", { name: "데이터 안내" })).toContainText("시험 데이터입니다 — 실제 현황이 아닙니다");
  expect(data.building.intent_rate).not.toBeNull();
  expect(data.building.target).toEqual({ num: 3, den: 4, op: "GTE" });
  expect(data.land.intent_rate).not.toBeNull();
  expect(data.land.target ?? null).toBeNull(); // the land target is never seeded
  await expect(page.getByRole("progressbar")).toHaveCount(2); // one bar per rate
  const hero = page.getByTestId("hero-BUILDING");
  // (user decision) no visible basis line under the figure; the bar's accessible name keeps it for screen readers
  await expect(hero.getByTestId("achieved-basis")).toHaveCount(0);
  await expect(hero.getByRole("progressbar")).toHaveAccessibleName("건물 동의율 — 의사 확인 기준 · 잠정");
  await expect(hero).not.toContainText("승인된 정책 기준");
  await expect(hero.getByTestId("target-percent-BUILDING")).toHaveText("75%"); // percent only (user decision)
  await expect(hero.getByTestId("target-block-BUILDING")).not.toContainText("분의");
  await expect(hero.getByTestId("target-marker")).toContainText("목표 75%");
  await expect(hero.getByTestId("target-gap")).toHaveCount(0); // never 달성/미달 for a provisional number
  await expect(hero.getByTestId("no-verdict")).toHaveCount(0); // (S) the 잠정 chip says it; no paragraph
  // (S) the MOCK seed has owner-unknown 호: the headline is the lower bound; the public page carries no explanatory lines (user decision)
  await expect(hero.getByTestId("lower-bound-caption-BUILDING")).toHaveCount(0);
  await expect(hero.getByTestId("assigned-rate-BUILDING")).toHaveCount(0);
  await expect(hero.getByTestId("status-chip-BUILDING")).toHaveText("잠정");
  // one target missing: the 토지 card shows its 잠정 figure, no target, no marker, and why
  const land = page.getByTestId("hero-LAND");
  await expect(land.getByTestId("hero-figure-LAND")).toBeVisible();
  await expect(land.getByTestId("target-block-LAND")).toHaveCount(0);
  await expect(land.getByTestId("target-marker")).toHaveCount(0);
  await expect(land.getByTestId("target-pending-LAND")).toBeVisible();
  await expect(page.getByTestId("provisional-reasons")).toHaveCount(0); // (S) the reasons are admin-only
  await expect(land.getByTestId("status-chip-LAND")).toHaveText("잠정");
  await expect(land.getByTestId("no-verdict")).toContainText("목표가 정해지지 않아");
  // (0013) the land card names its population: owners of parcels without a building
  await expect(land.getByTestId("hero-basis-LAND")).toHaveText("건물이 없는 토지의 소유자 동의율 · 소유자 수 기준");
});

test("numbers shown come from the API response", async ({ page }) => {
  const data = await openWithSummary(page);
  await openDetails(page);
  const fmt = (n: number) => n.toLocaleString("ko-KR");
  await expect(page.getByText("전체 필지").locator("xpath=..")).toContainText(fmt(data.parcels));
  await expect(page.getByText("전체 건축물").locator("xpath=..")).toContainText(fmt(data.buildings));
  // I1: unknown 세대수/가구수 render "—" (never a partial sum or 0)
  for (const [label, v] of [["건축물대장 기준 세대수", data.households], ["건축물대장 기준 가구수", data.dwellings]] as const) {
    await expect(page.getByText(label, { exact: true }).locator("xpath=..")).toContainText(v === null ? "—" : fmt(v));
  }
  // (I) imported 전유 호: — when none, else the total with the buildings it covers
  const units = page.getByText("전유부(호) 수", { exact: true }).locator("xpath=..");
  await expect(units).toContainText(data.exclusive_units == null ? "—" : fmt(data.exclusive_units));
  const pct = (r: number) => `${(Math.round(r * 1000) / 10).toFixed(1)}%`;
  for (const block of [data.building, data.land]) {
    const hero = page.getByTestId(`hero-${block.population}`);
    // (S) the lower bound is the headline while PROVISIONAL with owner-unknown assets
    const u = block.unassigned_assets ?? null;
    const lower = block.status === "PROVISIONAL" && typeof u === "number" && u > 0 && block.rate_all != null ? block.rate_all : null;
    const full = lower !== null && Object.values(block.counts).every((c) => typeof c === "number");
    const figure = block.status === "OFFICIAL" && block.official_rate !== null ? block.official_rate : (lower ?? block.intent_rate);
    if (figure === null || block.status === "UNAVAILABLE") {
      await expect(hero).toContainText(/아직 자료 없음|일부 집계 비공개|산정 불가/);
    } else {
      await expect(hero).toContainText(pct(figure));
    }
    const agree = block.counts.agree!;
    const region = page.getByRole("region", { name: `${TITLE[block.population]} 동의 현황` });
    const agreeCard = region.getByRole("listitem").filter({ has: page.getByText("동의", { exact: true }) });
    await expect(agreeCard).toContainText(typeof agree === "number" ? fmt(agree) : `${agree.lt} 미만`);
    // (S, full basis) the details' 동의 대상 is the headline's population: units + owner-unknown assets
    if (full && block.voter_units !== null) await expect(region).toContainText(`동의 대상 ${fmt(block.voter_units + (u as number))}`);
    else if (block.voter_units !== null) await expect(region).toContainText(`동의 대상 ${fmt(block.voter_units)}`);
  }
  // (user decision) the '현황 읽는 법' card is gone
  await expect(page.getByRole("heading", { name: "현황 읽는 법" })).toHaveCount(0);
  await expect(page.getByText("산정 기준 보기")).toHaveCount(0);
  for (const b of data.by_housing_type) {
    const row = page.getByRole("row", { name: new RegExp(`^${b.type}`) });
    await expect(row).toContainText(typeof b.count === "number" ? fmt(b.count) : `${b.count.lt} 미만`);
  }
});
