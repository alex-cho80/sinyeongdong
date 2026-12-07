/**
 * (H, M) Screenshot set for docs/design-system/screens — NOT part of the normal e2e run (it writes
 * files): `SCREENSHOTS=1 npx playwright test e2e/public-screens.spec.ts`. Light theme, 375/768/1280.
 * (user decision 2026-12-07) the resident page shows ONE rate, 토지등소유자 동의율 (건물 + 건물 없는 토지,
 * 사람 단위); no 건물/토지 split and no thresholds. States: empty (real, empty DB), provisional (real MOCK
 * seed), and synthetic provisional / official / suppressed summaries (page.route). Synthetic data only.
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
    await expect(page.getByRole("heading", { name: "토지등소유자 동의율", exact: true })).toBeVisible();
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
  as_of: "2026-12-07", updated_at: "2026-12-07T05:40:00Z", parcels: 159, buildings: 119,
  households: 125, households_unknown_buildings: 0, households_zero_buildings: 83, dwellings: 124, dwellings_unknown_buildings: 0,
  exclusive_units: 148, exclusive_units_buildings: 19, min_cell: 1,
  data_source: "REAL", basis_note: "합성 예시 데이터입니다(스크린숏용).", by_housing_type: [],
};
// the two population blocks stay in the API (compatibility) but are not rendered
const POP = (population: string) => ({ population, voter_units: 10, counts: { agree: 5, disagree: 3, pending: 1, unknown: 1 }, intent_rate: 0.5,
  official_rate: null, status: "PROVISIONAL", target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [], suppressed: false });
const unified = (o: object) => ({
  status: "PROVISIONAL", voter_units: 136, counts: { agree: 118, disagree: 15, pending: 3, unknown: 0 }, intent_rate: 118 / 136,
  unassigned_assets: 108, denominator_all: 244, rate_all: 118 / 244, trend: [], provisional_reasons: [], suppressed: false, ...o,
});
const body = (u: object | null) => ({ ...COMMON, building: POP("BUILDING"), land: POP("LAND"), unified: u });

async function serve(page: Page, body: object) {
  await page.route("**/api/public/summary", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }),
  );
}

test("empty database", async ({ page }) => {
  await seeder("clear");
  await waitForEmptyPublicSummary();
  await shoot(page, "empty");
});

test("provisional with numbers (synthetic MOCK seed)", async ({ page }) => {
  const d = (await (await page.request.get("/api/public/summary")).json()) as { data_source: string; unified?: { voter_units: number | null } | null };
  test.skip(d.data_source !== "MOCK" || d.unified?.voter_units == null, "needs seed_public_mock.py applied first");
  await shoot(page, "provisional");
});

test("provisional: 동의 118 / 모수 244 (synthetic summary)", async ({ page }) => {
  await serve(page, body(unified({})));
  await shoot(page, "provisional-lower-bound");
});

test("official (synthetic summary)", async ({ page }) => {
  await serve(page, body(unified({ status: "OFFICIAL", unassigned_assets: 0, denominator_all: 136, rate_all: 118 / 136 })));
  await shoot(page, "official");
});

test("unavailable: 산정 불가, never 0% (synthetic summary)", async ({ page }) => {
  await serve(page, body(unified({ status: "UNAVAILABLE", voter_units: 0, counts: { agree: 0, disagree: 0, pending: 0, unknown: 0 }, intent_rate: null, rate_all: null, denominator_all: null })));
  await shoot(page, "unavailable");
});
