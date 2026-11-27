/**
 * (H) Screenshot set for docs/design-system/screens — NOT part of the normal e2e run (it writes
 * files): `SCREENSHOTS=1 npx playwright test e2e/public-screens.spec.ts`. Light theme, 375/768/1280.
 *  - empty:        the real page on an empty e2e database (seeder clear)
 *  - provisional:  the real page after the synthetic MOCK seed `e2e/seed_public_mock.py` (applied from
 *                  the host with `docker compose --profile e2e exec -T backend-e2e python - < …`);
 *                  skipped unless the database is MOCK-seeded
 *  - official:     a synthetic OFFICIAL summary served by page.route (no seeder can produce an
 *                  OFFICIAL result: it needs an approved policy, a confirmed list and verified assets)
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
    await expect(page.getByRole("heading", { name: "의사 확인 기준 동의율", exact: true })).toBeVisible();
    await page.evaluate(() => document.fonts.ready);
    await page.waitForTimeout(400); // charts settle (ECharts animation is short)
    // the Next dev-tools badge exists only on the dev server, never in production: keep it out of the shots
    await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
    const { scrollWidth, innerWidth } = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
    expect(scrollWidth, `${state} ${w}px has no horizontal scroll`).toBeLessThanOrEqual(innerWidth);
    await page.screenshot({ path: `${OUT}/public-${state}-${w}.png`, fullPage: true });
  }
}

test("empty database", async ({ page }) => {
  await seeder("clear");
  await waitForEmptyPublicSummary();
  await shoot(page, "empty");
});

test("provisional (synthetic MOCK seed)", async ({ page }) => {
  const d = (await (await page.request.get("/api/public/summary")).json()) as { data_source: string; voter_units: number | null };
  test.skip(d.data_source !== "MOCK" || d.voter_units === null, "needs seed_public_mock.py applied first");
  await shoot(page, "provisional");
});

test("official-capable (synthetic summary)", async ({ page }) => {
  await page.route("**/api/public/summary", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        as_of: "2026-11-27", updated_at: "2026-11-27T05:40:00Z", parcels: 151, buildings: 113,
        households: 125, households_unknown_buildings: 0, households_zero_buildings: 83, dwellings: 124, dwellings_unknown_buildings: 0,
        exclusive_units: 148, exclusive_units_buildings: 19, voter_units: 268,
        counts: { agree: 172, agree_incomplete_joint: 6, disagree: 31, pending: 22, unknown: 37 },
        intent_rate: 172 / 268, official_rate: 0.612, official_status: "OFFICIAL", target_ratio: 0.5, additional_needed: 0,
        trend: Array.from({ length: 14 }, (_, i) => ({ date: `2026-11-${String(14 + i).padStart(2, "0")}`, intent_rate: 0.42 + i * 0.016 })),
        by_housing_type: [{ type: "다세대주택", count: 58 }, { type: "단독주택", count: 31 }, { type: "다가구주택", count: 17 }, { type: "기타", count: { suppressed: true, lt: 5 } }],
        data_source: "REAL", basis_note: "합성 예시 데이터입니다(스크린숏용).", provisional_reasons: [],
      }),
    }),
  );
  await shoot(page, "official");
});

test("suppressed (the user's real case: 동의 45, 비동의/보류 5 미만, 미확인 0)", async ({ page }) => {
  await page.route("**/api/public/summary", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        as_of: "2026-11-28", updated_at: "2026-11-28T02:10:00Z", parcels: 151, buildings: 113,
        households: 125, households_unknown_buildings: 0, households_zero_buildings: 83, dwellings: 124, dwellings_unknown_buildings: 0,
        exclusive_units: 148, exclusive_units_buildings: 19, voter_units: null,
        counts: { agree: 45, agree_incomplete_joint: 0, disagree: { suppressed: true, lt: 5 }, pending: { suppressed: true, lt: 5 }, unknown: 0 },
        intent_rate: null, official_rate: null, official_status: "PROVISIONAL", target_ratio: null, additional_needed: null,
        trend: [], by_housing_type: [{ type: "단독주택", count: 83 }, { type: "다세대주택", count: 19 }, { type: "기타", count: { suppressed: true, lt: 5 } }],
        data_source: "REAL", basis_note: "합성 예시 데이터입니다(스크린숏용).", provisional_reasons: ["편입 필지 목록 미확인 (잠정)"],
      }),
    }),
  );
  await shoot(page, "suppressed");
});
