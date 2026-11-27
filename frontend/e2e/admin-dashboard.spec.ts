/**
 * (J) 종합 대시보드 on the real stack: the work queue, coverage and the rate cards render from the API,
 * nothing personal is shown, and there is no horizontal scroll at 375 / 1280.
 * With SCREENSHOTS=1 it also saves the set for docs/design-system/screens (empty + working state).
 * Synthetic data only (e2e seeder).
 */
import { expect, test, type Page } from "@playwright/test";
import { ADMIN_ROLE, SUPER, seeder, sessions } from "./helpers";

const contextFor = sessions();
test.describe.configure({ mode: "serial" });
test.afterAll(() => seeder("clear"));

async function open(page: Page, width: number) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "종합 대시보드", level: 1 })).toBeVisible();
  await expect(page.getByTestId("work-queue")).toBeVisible();
  const { sw, iw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  expect(sw, `${width}px has no horizontal scroll`).toBeLessThanOrEqual(iw);
}

async function shoot(page: Page, state: string) {
  if (!process.env.SCREENSHOTS) return;
  await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
  await page.waitForTimeout(300);
  await page.screenshot({ path: `test-results/screens/admin-dashboard-${state}-${page.viewportSize()!.width}.png`, fullPage: true });
}

test("empty database: designed empty states, work queue, no personal data", async ({ browser }) => {
  await seeder("clear"); // removes the role users too: the always-present e2e super admin logs in
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  for (const w of [375, 768, 1280]) {
    await open(page, w);
    await expect(page.getByTestId("work-queue")).toContainText("목록 등록 필요");
    await expect(page.getByTestId("snapshot-empty")).toBeVisible();
    await expect(page.getByTestId("coverage")).toBeVisible();
    await shoot(page, "empty");
  }
  await ctx.close();
});

test("working state: rates, reasons with fix links, composition and coverage", async ({ browser }) => {
  await seeder("clear");
  await seeder("seed");
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const page = await ctx.newPage();
  for (const w of [375, 768, 1280]) {
    await open(page, w);
    const snap = page.getByTestId("snapshot");
    await expect(snap).toBeVisible();
    // (0012) one card per rate: 건물 동의율 and 토지 동의율
    await expect(snap.getByTestId("dash-rate-BUILDING")).toBeVisible();
    await expect(snap.getByTestId("dash-rate-LAND")).toBeVisible();
    // no approved policy yet: each card lists its own reasons, each with the screen that fixes it
    for (const pop of ["BUILDING", "LAND"] as const) {
      const card = snap.getByTestId(`dash-rate-${pop}`);
      await expect(card.getByText(/^(잠정|미확정)$/)).toBeVisible(); // 미확정 when the seed has no unit of that population
      await expect(card.getByTestId(`rate-blockers-${pop}`).getByRole("link", { name: /정책 승인/ })).toHaveAttribute("href", "/admin/settings");
      await expect(card.getByTestId(`rate-table-${pop}`)).toBeVisible();
      await expect(card.getByTestId(`rate-blockers-${pop}`)).not.toContainText("토지 목표 동의율이 없어"); // a different reason
    }
    // (0013) the 토지 동의율 is over building-less parcels only; the seed has none with an owner
    // (its one parcel carries 테스트빌라) -> 산정 불가, never 0%
    const land = snap.getByTestId("dash-rate-LAND");
    await expect(land).toContainText("건물이 없는 토지의 소유자 동의율");
    await expect(land.getByText("산정 불가")).toBeVisible();
    await expect(land).not.toContainText(/(^|\s)0(\.0)?%/);
    await expect(page.getByTestId("target-summary")).toBeVisible();
    // no owner names / contact on the dashboard (the seeder's owners are "소유자 A", "소유자 B" …)
    await expect(page.locator("main")).not.toContainText(/소유자 [A-Z](?![A-Za-z])/);
    await expect(page.locator("main")).not.toContainText(/010-\d{3,4}-\d{4}/);
    await shoot(page, "working");
  }
  await ctx.close();
});

/**
 * (0012) states no seeder can produce (an approved policy, a confirmed list and verified assets are needed
 * for OFFICIAL): the real dashboard response with a synthetic latest_snapshot (page.route). Synthetic only.
 */
const rate = (population: "BUILDING" | "LAND", over: Record<string, unknown>) => ({
  population, denominator: population === "BUILDING" ? 268 : 96, voter_units: null, excluded_units: 0,
  counts_by_result: population === "BUILDING" ? { AGREE: 172, DISAGREE: 31, PENDING: 22, UNKNOWN: 43 } : { AGREE: 41, DISAGREE: 12, PENDING: 9, UNKNOWN: 34 },
  intent_agree: population === "BUILDING" ? 172 : 41, intent_rate: population === "BUILDING" ? 172 / 268 : 41 / 96,
  official_agree: null, official_rate: null, agree_unverified: null, provisional: true, reasons: [], target: null,
  target_reached: null, additional_needed: null, joint_units: 4, joint_partial: 1, ...over,
});
const T_B = { num: 3, den: 4, op: "GTE" };
const T_L = { num: 3, den: 10, op: "GTE" }; // synthetic screenshot value, never a product default

for (const [state, building, land] of [
  ["official-both",
    rate("BUILDING", { provisional: false, official_agree: 164, official_rate: 164 / 268, target: T_B, target_reached: false, additional_needed: 37 }),
    rate("LAND", { provisional: false, official_agree: 38, official_rate: 38 / 96, target: T_L, target_reached: true, additional_needed: 0 })],
  ["land-target-missing",
    rate("BUILDING", { provisional: false, official_agree: 164, official_rate: 164 / 268, target: T_B, target_reached: false, additional_needed: 37 }),
    rate("LAND", { reasons: ["LAND_TARGET_NOT_SET"] })],
] as const) {
  test(`synthetic ${state}: verdict only for OFFICIAL, targets per rate`, async ({ browser }) => {
    const ctx = await contextFor(browser, ADMIN_ROLE);
    const page = await ctx.newPage();
    await page.route("**/api/admin/dashboard", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      body.latest_snapshot = {
        as_of: "2026-11-27", created_at: "2026-11-27T05:40:00Z", policy_version: 3, provisional: land.provisional,
        building_rate: building, land_rate: land, unverified_asset_count: 0, blockers: [], reasons: land.reasons,
      };
      await route.fulfill({ response: res, json: body });
    });
    for (const w of [375, 768, 1280]) {
      await open(page, w);
      const b = page.getByTestId("dash-rate-BUILDING");
      await expect(b.getByText("공식", { exact: true })).toBeVisible();
      await expect(b.getByTestId("rate-verdict-BUILDING")).toContainText("목표까지 37단위 더 필요");
      await expect(b.getByTestId("target-marker")).toContainText("목표 75%");
      const l = page.getByTestId("dash-rate-LAND");
      if (state === "official-both") {
        await expect(l.getByTestId("rate-verdict-LAND")).toContainText("목표 30% 이상 (10분의 3) 도달");
      } else {
        await expect(l.getByText("잠정", { exact: true })).toBeVisible();
        await expect(l.getByTestId("target-marker")).toHaveCount(0);
        await expect(l.getByTestId("rate-blockers-LAND").getByRole("link", { name: /토지 목표 입력/ })).toHaveAttribute("href", "/admin/settings#target-rate");
      }
      await shoot(page, state);
    }
    await ctx.close();
  });
}

test("(S, full basis) synthetic owner-unknown assets: the bar, composition and table all on the headline's population", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const page = await ctx.newPage();
  // the user's real shape (synthetic copy): 137 owner-known 건물 units (116 동의) + 108 without an owner; 토지 3 + 8
  const building = rate("BUILDING", { denominator: 137, counts_by_result: { AGREE: 116, DISAGREE: 16, PENDING: 4, UNKNOWN: 1 },
    intent_agree: 116, intent_rate: 116 / 137, unassigned_assets: 108, denominator_all: 245, rate_all: 116 / 245, target: T_B,
    // (S-4) the dev data's verified composition: 호 148 + 단독·근생 98 = 246, one owner of 2 → 245
    composition: { units_total: 148, standalone_total: 98, assets_total: 246, owned_assets: 138, not_counted_assets: 0,
      owner_units: 137, merged_by_multi_owner: 1, unassigned_units: 46, unassigned_buildings: 62 } });
  const land = rate("LAND", { denominator: 3, counts_by_result: { AGREE: 2, DISAGREE: 0, PENDING: 0, UNKNOWN: 1 },
    intent_agree: 2, intent_rate: 2 / 3, unassigned_assets: 8, denominator_all: 11, rate_all: 2 / 11, land_basis: "BUILDINGLESS" });
  await page.route("**/api/admin/dashboard", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    body.latest_snapshot = {
      as_of: "2026-11-27", created_at: "2026-11-27T05:40:00Z", policy_version: 3, provisional: true,
      building_rate: building, land_rate: land, unverified_asset_count: 118, blockers: [], reasons: [],
    };
    await route.fulfill({ response: res, json: body });
  });
  for (const w of [375, 1280]) {
    await open(page, w);
    const b = page.getByTestId("dash-rate-BUILDING");
    await expect(b.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "47.3");
    await expect(b.getByTestId("rate-total-BUILDING")).toHaveText("245");
    await expect(b.getByTestId("rate-split-BUILDING")).toHaveText("소유자 확인 137 · 미지정 108");
    await expect(b.getByTestId("rate-composition-BUILDING")).toHaveText("공동주택 호 148 + 단독·근생 건물 98 = 246곳 · 한 사람이 여러 곳 소유 −1 → 245");
    await expect(page.getByTestId("rate-composition-LAND")).toHaveCount(0);
    // register 세대수/가구수 are one small 참고 card; no competing 전유부(호) KPI
    await expect(page.getByTestId("stat-register-ref")).toContainText("참고(대장 기재값)");
    await expect(page.getByTestId("stat-register-ref")).toContainText("동의 대상 수가 아닙니다");
    await expect(page.getByTestId("stat-units")).toHaveCount(0);
    await expect(b.getByTestId("rate-row-BUILDING-AGREE")).toContainText("47.3%");
    await expect(b.getByTestId("rate-row-BUILDING-DISAGREE")).toContainText("6.5%");
    await expect(b.getByTestId("rate-row-BUILDING-PENDING")).toContainText("1.6%");
    await expect(b.getByTestId("rate-row-BUILDING-UNKNOWN")).toContainText("109");
    await expect(b.getByTestId("rate-row-BUILDING-UNKNOWN")).toContainText("44.5%");
    await expect(b.getByTestId("rate-unknown-incl-BUILDING")).toHaveText("(소유자 미지정 108 포함)");
    await expect(b.getByTestId("composition-bar")).toHaveAttribute("aria-label", /미확인 109 \(44\.5%\)/);
    // the two sentences under the headline and the separate row are gone; no owner-known 84.7% / 11.7%
    await expect(b.getByTestId("rate-lower-BUILDING")).toHaveCount(0);
    await expect(b.getByTestId("rate-unassigned-BUILDING")).toHaveCount(0);
    await expect(b).not.toContainText("84.7%");
    await expect(b).not.toContainText("11.7%");
    const l = page.getByTestId("dash-rate-LAND");
    await expect(l.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "18.2"); // 2 of 11
    await expect(l.getByTestId("rate-total-LAND")).toHaveText("11");
    await expect(l.getByTestId("rate-split-LAND")).toHaveText("소유자 확인 3 · 미지정 8");
    await expect(l).not.toContainText("66.7%");
    await shoot(page, "unassigned-lower-bound");
  }
  await ctx.close();
});
