/**
 * (L) 단독·건물 tab of 세대·건물 소유자/동의 (P) on the real stack: a 단독주택 without a 호 list -> choose 동의 -> confirm ->
 * a provisional owner (building + its free lot) -> 동의 saved; the 건물 동의 대상 grows by exactly one.
 * (0013) the lot carries the house, so its LAND ownership (kept, unverified) forms no 토지 unit by default:
 * the 토지 동의 대상 and the 토지 동의율 do not move. With SCREENSHOTS=1 it also saves empty / working shots at 375 and 1280.
 * Synthetic data only (e2e seeder + admin API).
 */
import { expect, test, type Page } from "@playwright/test";
import { ADMIN_ROLE, SUPER, csrf, seeder, sessions } from "./helpers";

const contextFor = sessions();
test.describe.configure({ mode: "serial" });
test.afterAll(() => seeder("clear"));

async function shoot(page: Page, state: string) {
  if (!process.env.SCREENSHOTS) return;
  for (const w of [375, 1280]) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.waitForTimeout(300);
    await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
    const { sw, iw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(sw, `${state} ${w}px has no horizontal scroll`).toBeLessThanOrEqual(iw);
    await page.screenshot({ path: `test-results/screens/admin-standalone-${state}-${w}.png`, fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

test("empty database: designed empty states on both tabs", async ({ browser }) => {
  await seeder("clear"); // removes the role users too: the e2e super admin logs in
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  // (P) the old route still works: it redirects to the 단독·건물 tab of the merged menu
  await page.goto("/admin/standalone");
  await expect(page).toHaveURL(/\/admin\/units\?tab=buildings$/);
  await expect(page.getByRole("heading", { name: "세대·건물 소유자/동의", level: 1 })).toBeVisible();
  await expect(page.getByRole("tab", { name: "단독·건물" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByText("호 목록이 없는 건축물(단독주택·근린생활시설 등)이 없습니다.")).toBeVisible();
  await shoot(page, "empty");
  await page.getByRole("tab", { name: "토지만" }).click();
  await expect(page).toHaveURL(/\?tab=land$/);
  await expect(page.getByText(/건축물이 없는 대지\(지목 '대'\)가 없습니다/)).toBeVisible();
  await page.goto("/admin/standalone?tab=land");
  await expect(page).toHaveURL(/\/admin\/units\?tab=land$/);
  await page.getByRole("tab", { name: "공동주택 호" }).click();
  await expect(page).toHaveURL(/\/admin\/units$/);
  await expect(page.getByTestId("owners-summary")).toContainText("호 0 · 소유자 미지정 0 · 동의 0");
  await ctx.close();
});

test("a 단독주택: choose 동의 -> confirm -> saved; 건물 +1 unit, the building lot stays out of the 토지 rate", async ({ browser }) => {
  await seeder("clear");
  await seeder("seed");
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const headers = await csrf(ctx);
  const p = await ctx.request.post("/api/admin/assets/parcels", {
    headers, data: { pnu: "1111018600102130003", address: "서울특별시 종로구 신영동 213-3", jimok: "대" },
  });
  expect(p.status(), await p.text()).toBe(201);
  const b = await ctx.request.post("/api/admin/assets/buildings", {
    headers, data: { register_id: "E2E-HOUSE-213-3", main_use_name: "단독주택", household_count: 0, dwelling_count: 1, parcel_ids: [((await p.json()) as { id: string }).id] },
  });
  expect(b.status(), await b.text()).toBe(201);
  const units = async (pop: "BUILDING" | "LAND") =>
    ((await (await ctx.request.get(`/api/admin/consents?page_size=1&population=${pop}`)).json()) as { total: number }).total;
  type Snap = { building_rate: { counts_by_result: Record<string, number> } | null; land_rate: { counts_by_result: Record<string, number> } | null };
  const summary = async () => ((await (await ctx.request.get("/api/admin/dashboard")).json()) as { latest_snapshot: Snap }).latest_snapshot;
  const before = { b: await units("BUILDING"), l: await units("LAND"), s: await summary() };

  const page = await ctx.newPage();
  await page.goto("/admin/units?tab=buildings");
  await page.getByLabel("건물 검색").fill("213-3");
  await page.getByRole("button", { name: "검색" }).click();
  const row = page.getByRole("row", { name: /신영동 213-3/ });
  await expect(row).toContainText("단독주택");
  await row.getByRole("combobox", { name: /동의 상태/ }).click();
  await page.getByRole("option", { name: "동의", exact: true }).click();
  const dialog = page.getByRole("alertdialog", { name: "임시 소유자를 만들고 동의를 기록할까요?" });
  await expect(dialog).toContainText("동의는 건물 동의율에 반영되며, 건물이 서 있는 필지는 정책에서 포함하도록 정한 경우에만 토지 동의율에 들어갑니다");
  await dialog.getByRole("button", { name: "확인" }).click();
  await expect(dialog).toBeHidden();
  await expect(row.getByText("임시 소유자", { exact: true })).toBeVisible();
  await expect
    .poll(async () => {
      const r = (await (await ctx.request.get("/api/admin/assets/standalone-buildings?q=213-3")).json()) as { items: { consent: { result: string } | null }[] };
      return r.items[0]?.consent?.result ?? null;
    }, { timeout: 15_000, intervals: [500, 1_000] })
    .toBe("AGREE");
  // the house is one 건물 unit; (0013) its lot carries the house -> no 토지 unit, the 토지 rate is unchanged
  expect(await units("BUILDING")).toBe(before.b + 1);
  expect(await units("LAND")).toBe(before.l);
  const after = await summary();
  expect(after.building_rate!.counts_by_result.AGREE).toBe(before.s.building_rate!.counts_by_result.AGREE + 1);
  expect(after.land_rate?.counts_by_result.AGREE ?? 0).toBe(before.s.land_rate?.counts_by_result.AGREE ?? 0);
  await page.getByLabel("건물 검색").fill("");
  await page.getByRole("button", { name: "검색" }).click();
  await shoot(page, "working");
  await ctx.close();
});
