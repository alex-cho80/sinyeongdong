/**
 * (H, M) Screenshot set for docs/design-system/screens — NOT part of the normal e2e run (it writes
 * files): `SCREENSHOTS=1 npx playwright test e2e/public-screens.spec.ts`. Light theme, 375/768/1280.
 * Full-page shots of the page as it first loads: the '자세한 현황 보기' details are collapsed below
 * 1024px and open at 1280.
 *  - empty:            the real page on an empty e2e database (seeder clear)
 *  - provisional:      the real page after the synthetic MOCK seed `e2e/seed_public_mock.py` (applied from
 *                      the host with `docker compose --profile e2e exec -T backend-e2e python - < …`; it
 *                      carries a synthetic approved 3/4 target); skipped unless the database is MOCK-seeded
 *  - official-target:  a synthetic OFFICIAL summary with the approved target 4분의 3 이상 (page.route; no
 *                      seeder can produce an OFFICIAL result: it needs an approved policy, a confirmed list
 *                      and verified assets)
 *  - no-target:        a synthetic provisional summary with numbers and no approved target (page.route)
 *  - suppressed:       the user's case (동의 45, 비동의/보류 5 미만, 미확인 0), band flag off (page.route)
 *  - suppressed-band:  the same with PUBLIC_RATE_BAND_ENABLED (intent_rate_band 45, what the backend
 *                      computes for that view) (page.route)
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
    await expect(page.getByRole("heading", { name: "달성 동의율", exact: true })).toBeVisible();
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
  exclusive_units: 148, exclusive_units_buildings: 19,
  data_source: "REAL", basis_note: "합성 예시 데이터입니다(스크린숏용).",
};
const NUMBERS = {
  voter_units: 268,
  counts: { agree: 172, agree_incomplete_joint: 6, disagree: 31, pending: 22, unknown: 37 },
  intent_rate: 172 / 268,
  trend: Array.from({ length: 14 }, (_, i) => ({ date: `2026-11-${String(14 + i).padStart(2, "0")}`, intent_rate: 0.42 + i * 0.016 })),
  by_housing_type: [{ type: "다세대주택", count: 58 }, { type: "단독주택", count: 31 }, { type: "다가구주택", count: 17 }, { type: "기타", count: { suppressed: true, lt: 5 } }],
};
const SUPPRESSED = {
  ...COMMON, as_of: "2026-11-28", updated_at: "2026-11-28T02:10:00Z", voter_units: null,
  counts: { agree: 45, agree_incomplete_joint: 0, disagree: { suppressed: true, lt: 5 }, pending: { suppressed: true, lt: 5 }, unknown: 0 },
  intent_rate: null, official_rate: null, official_status: "PROVISIONAL", target_ratio: null, target: null, additional_needed: null,
  trend: [], by_housing_type: [{ type: "단독주택", count: 83 }, { type: "다세대주택", count: 19 }, { type: "기타", count: { suppressed: true, lt: 5 } }],
  provisional_reasons: ["편입 필지 목록 미확인 (잠정)"],
};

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
  const d = (await (await page.request.get("/api/public/summary")).json()) as { data_source: string; voter_units: number | null };
  test.skip(d.data_source !== "MOCK" || d.voter_units === null, "needs seed_public_mock.py applied first");
  await shoot(page, "provisional");
});

test("official with the approved target (synthetic summary)", async ({ page }) => {
  await serve(page, {
    ...COMMON, ...NUMBERS, official_rate: 0.612, official_status: "OFFICIAL", target_ratio: 0.75,
    target: { num: 3, den: 4, op: "GTE" }, additional_needed: 37, provisional_reasons: [],
  });
  await shoot(page, "official-target");
});

test("no approved target (synthetic provisional summary)", async ({ page }) => {
  await serve(page, {
    ...COMMON, ...NUMBERS, official_rate: 0.31, official_status: "PROVISIONAL", target_ratio: null, target: null,
    additional_needed: null, provisional_reasons: ["편입 필지 목록 미확인 (잠정)"],
  });
  await shoot(page, "no-target");
});

test("suppressed (the user's real case: 동의 45, 비동의/보류 5 미만, 미확인 0)", async ({ page }) => {
  await serve(page, { ...SUPPRESSED, intent_rate_band: null });
  await shoot(page, "suppressed");
});

test("suppressed with the band flag on (intent_rate_band 45)", async ({ page }) => {
  await serve(page, { ...SUPPRESSED, intent_rate_band: 45 });
  await shoot(page, "suppressed-band");
});
