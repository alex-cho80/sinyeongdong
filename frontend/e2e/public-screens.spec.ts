/**
 * (H, M) Screenshot set for docs/design-system/screens — NOT part of the normal e2e run (it writes
 * files): `SCREENSHOTS=1 npx playwright test e2e/public-screens.spec.ts`. Light theme, 375/768/1280.
 * Full-page shots of the page as it first loads: the '자세한 현황 보기' details are collapsed below
 * 1024px and open at 1280.
 * (0012) the page shows TWO rate cards, 건물 동의율 and 토지 동의율 (never a combined rate):
 *  - empty:                   the real page on an empty e2e database (seeder clear)
 *  - provisional:             the real page after the synthetic MOCK seed `e2e/seed_public_mock.py`
 *                             (applied from the host with `docker compose --profile e2e exec -T backend-e2e
 *                             python - < …`; building target 3/4, NO land target); skipped unless MOCK-seeded
 *  - provisional-both:        synthetic: both rates 잠정 with numbers, both targets approved (page.route)
 *  - official-both:           synthetic: both rates OFFICIAL with their approved targets (page.route; no
 *                             seeder can produce an OFFICIAL result: it needs an approved policy, a confirmed
 *                             list and verified assets)
 *  - land-target-missing:     synthetic: 건물 OFFICIAL with its target, 토지 잠정 because no land target is
 *                             set (LAND_TARGET_NOT_SET; the land target is never seeded) (page.route)
 *  - no-target:               synthetic: both 잠정, no approved policy at all (page.route)
 *  - suppressed:              the user's case on the 건물 card (동의 45, 비동의/보류 5 미만, 미확인 0), band off
 *  - suppressed-band:         the same with PUBLIC_RATE_BAND_ENABLED (intent_rate_band 45)
 * Synthetic data only; no external request is made.
 */
import { expect, test, type Page } from "@playwright/test";
import { seeder, waitForEmptyPublicSummary } from "./helpers";

test.skip(!process.env.SCREENSHOTS, "screenshot set: run with SCREENSHOTS=1");
test.describe.configure({ mode: "serial" });

const WIDTHS = [375, 768, 1280];
const OUT = "test-results/screens";

async function shoot(page: Page, state: string) {
  for (const w of WIDTHS) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "건물 동의율", exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: "토지 동의율", exact: true })).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(400); // charts settle (ECharts animation is short)
    // the Next dev-tools badge exists only on the dev server, never in production: keep it out of the shots
    await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
    const { scrollWidth, innerWidth } = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
    expect(scrollWidth, `${state} ${w}px has no horizontal scroll`).toBeLessThanOrEqual(innerWidth);
    await page.screenshot({ path: `${OUT}/public-${state}-${w}.png`, fullPage: true });
  }
}

const COMMON = {
  as_of: "2026-11-27", updated_at: "2026-11-27T05:40:00Z", parcels: 151, buildings: 113,
  households: 125, households_unknown_buildings: 0, households_zero_buildings: 83, dwellings: 124, dwellings_unknown_buildings: 0,
  exclusive_units: 148, exclusive_units_buildings: 19, min_cell: 5,
  data_source: "REAL", basis_note: "합성 예시 데이터입니다(스크린숏용).",
  by_housing_type: [{ type: "다세대주택", count: 58 }, { type: "단독주택", count: 31 }, { type: "다가구주택", count: 17 }, { type: "기타", count: { suppressed: true, lt: 5 } }],
};
const trend = (start: number, step: number) =>
  Array.from({ length: 14 }, (_, i) => ({ date: `2026-11-${String(14 + i).padStart(2, "0")}`, rate: start + i * step, basis: "ALL" }));
const T_BUILDING = { num: 3, den: 4, op: "GTE" };
const T_LAND = { num: 3, den: 10, op: "GTE" }; // a synthetic screenshot value, never a product default

type Status = "PROVISIONAL" | "OFFICIAL";
function block(pop: "BUILDING" | "LAND", status: Status, target: typeof T_BUILDING | null, reasons: string[] = []) {
  const b = pop === "BUILDING"
    ? { voter_units: 268, counts: { agree: 172, disagree: 31, pending: 22, unknown: 43 }, official: 0.612, trend: trend(0.42, 0.016) }
    : { voter_units: 96, counts: { agree: 41, disagree: 12, pending: 9, unknown: 34 }, official: 0.396, trend: trend(0.3, 0.009) };
  const intent = b.counts.agree / b.voter_units;
  const official = status === "OFFICIAL";
  const ratio = target ? target.num / target.den : null;
  return {
    population: pop, voter_units: b.voter_units, counts: b.counts, intent_rate: intent,
    official_rate: official ? b.official : null, status,
    target_ratio: official ? ratio : null, target,
    additional_needed: official && ratio !== null ? Math.max(0, Math.ceil(ratio * b.voter_units) - Math.round(b.official * b.voter_units)) : null,
    intent_rate_band: null, trend: b.trend, provisional_reasons: reasons, suppressed: false,
  };
}

async function serve(page: Page, body: object) {
  await page.route("**/api/public/summary", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }),
  );
}

const LIST = "편입 필지 목록 미확인 (잠정)";
const LAND_MISSING = "토지 목표 동의율 미설정 (잠정)";

test("empty database", async ({ page }) => {
  await seeder("clear");
  await waitForEmptyPublicSummary();
  await shoot(page, "empty");
});

test("provisional with numbers (synthetic MOCK seed)", async ({ page }) => {
  const d = (await (await page.request.get("/api/public/summary")).json()) as { data_source: string; building: { voter_units: number | null } };
  test.skip(d.data_source !== "MOCK" || d.building?.voter_units == null, "needs seed_public_mock.py applied first");
  await shoot(page, "provisional");
});

test("both rates provisional, both targets approved (synthetic summary)", async ({ page }) => {
  await serve(page, { ...COMMON, building: block("BUILDING", "PROVISIONAL", T_BUILDING, [LIST]), land: block("LAND", "PROVISIONAL", T_LAND, [LIST]) });
  await shoot(page, "provisional-both");
});

test("(S, full basis) owner-unknown assets: every population figure on the headline's basis (synthetic)", async ({ page }) => {
  const b = block("BUILDING", "PROVISIONAL", T_BUILDING, [LIST]);
  const l = block("LAND", "PROVISIONAL", null, [LAND_MISSING]);
  // the trend: days computed before item S (owner-known, marked 이전 방식) and then the full-basis line
  const days = (old: number[], now: number[]) => [
    ...old.map((r, i) => ({ date: `2026-11-${String(14 + i).padStart(2, "0")}`, rate: r, basis: "OWNER_KNOWN" })),
    ...now.map((r, i) => ({ date: `2026-11-${String(14 + old.length + i).padStart(2, "0")}`, rate: r, basis: "ALL" })),
  ];
  await serve(page, {
    ...COMMON,
    // the user's real shape: 137 owner-known units (116 동의) + 108 호/건물 without an owner; 토지 3 + 8
    building: { ...b, voter_units: 137, counts: { agree: 116, disagree: 16, pending: 4, unknown: 1 }, intent_rate: 116 / 137,
      unassigned_assets: 108, rate_all: 116 / 245, trend: days([0.81, 0.83, 0.84, 0.847], [0.462, 0.468, 116 / 245]) },
    land: { ...l, voter_units: 3, counts: { agree: 2, disagree: 0, pending: 0, unknown: 1 }, intent_rate: 2 / 3,
      unassigned_assets: 8, rate_all: 2 / 11, land_basis: "BUILDINGLESS", trend: days([2 / 3, 2 / 3], [2 / 11]) },
  });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await expect(page.getByTestId("hero-figure-BUILDING")).toHaveText("47.3%");
  await expect(page.getByTestId("assigned-rate-BUILDING")).toHaveCount(0); // user decision: no explanatory lines on the public page
  await expect(page.getByTestId("hero-figure-LAND")).toHaveText("18.2%");
  // details + KPI cards: the same population (245 / 11), 미확인 includes the unassigned part, shares match the headline
  const comp = page.getByRole("heading", { name: "건물 동의율 동의 현황" }).locator("xpath=..");
  await expect(comp).toContainText("동의 대상 245단위");
  await expect(comp.getByTestId("composition-bar")).toHaveAttribute("aria-label", /동의 116 \(47\.3%\), 비동의 16 \(6\.5%\), 보류 4 \(1\.6%\), 미확인 109 \(44\.5%\)/);
  await expect(comp).not.toContainText("소유자 미지정");
  await expect(page.getByRole("list", { name: "대상 규모" }).getByRole("listitem").filter({ hasText: "건물 동의 대상" })).toContainText("245");
  await expect(page.getByRole("list", { name: "대상 규모" }).getByRole("listitem").filter({ hasText: "토지 동의 대상" })).toContainText("11");
  await expect(page.getByTestId("trend-legend-BUILDING")).toContainText("이전 방식(소유자 확인된 곳 기준)");
  // the owner-known 84.7% appears only as a marked 이전 방식 trend point, never as a current figure
  await expect(page.getByTestId("hero")).not.toContainText("84.7%");
  await expect(comp).not.toContainText("84.7%");
  await shoot(page, "unassigned-lower-bound");
});

test("both rates official with their targets (synthetic summary)", async ({ page }) => {
  await serve(page, { ...COMMON, building: block("BUILDING", "OFFICIAL", T_BUILDING), land: block("LAND", "OFFICIAL", T_LAND) });
  await shoot(page, "official-both");
});

test("one target missing: 건물 official, 토지 잠정 without a land target (synthetic summary)", async ({ page }) => {
  await serve(page, { ...COMMON, building: block("BUILDING", "OFFICIAL", T_BUILDING), land: block("LAND", "PROVISIONAL", null, [LAND_MISSING]) });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/");
  await expect(page.getByTestId("target-percent-BUILDING")).toHaveText("75%");
  await expect(page.getByTestId("target-pending-LAND")).toBeVisible();
  await expect(page.getByTestId("hero-LAND").getByTestId("provisional-reasons")).toHaveCount(0); // (S) admin-only
  await shoot(page, "land-target-missing");
});

test("no approved target (synthetic provisional summary)", async ({ page }) => {
  await serve(page, { ...COMMON, building: block("BUILDING", "PROVISIONAL", null, [LIST]), land: block("LAND", "PROVISIONAL", null, [LIST]) });
  await shoot(page, "no-target");
});

const SUPPRESSED_BUILDING = {
  ...block("BUILDING", "PROVISIONAL", null, [LIST]), voter_units: null,
  counts: { agree: 45, disagree: { suppressed: true, lt: 5 }, pending: { suppressed: true, lt: 5 }, unknown: 0 },
  intent_rate: null, trend: [], suppressed: true,
};
const SUPPRESSED = {
  ...COMMON, as_of: "2026-11-28", updated_at: "2026-11-28T02:10:00Z",
  by_housing_type: [{ type: "단독주택", count: 83 }, { type: "다세대주택", count: 19 }, { type: "기타", count: { suppressed: true, lt: 5 } }],
  land: block("LAND", "PROVISIONAL", null, [LIST]),
};

test("suppressed (the user's real case on the 건물 card: 동의 45, 비동의/보류 5 미만, 미확인 0)", async ({ page }) => {
  await serve(page, { ...SUPPRESSED, building: { ...SUPPRESSED_BUILDING, intent_rate_band: null } });
  await shoot(page, "suppressed");
});

test("suppressed with the band flag on (intent_rate_band 45)", async ({ page }) => {
  await serve(page, { ...SUPPRESSED, building: { ...SUPPRESSED_BUILDING, intent_rate_band: 45 } });
  await shoot(page, "suppressed-band");
});
