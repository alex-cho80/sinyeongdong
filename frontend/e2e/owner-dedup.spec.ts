/**
 * (P) Owner de-duplication on the real stack: 세대·건물 소유자/동의 → 단독·건물 tab → 소유자 지정 → a new
 * name that matches a registered owner (spaces/case ignored) asks '같은 사람인가요?'; '기존 소유자 사용'
 * assigns the registered owner and creates nobody. With SCREENSHOTS=1 it saves the tabs page and the
 * prompt at 375 and 1280. Synthetic data only (e2e seeder + admin API).
 */
import { expect, test, type Page } from "@playwright/test";
import { ADMIN_ROLE, csrf, seeder, sessions } from "./helpers";

const contextFor = sessions();
test.describe.configure({ mode: "serial" });
test.afterAll(() => seeder("clear"));

async function shoot(page: Page, name: string) {
  if (!process.env.SCREENSHOTS) return;
  for (const w of [375, 1280]) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.waitForTimeout(300);
    await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
    const { sw, iw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(sw, `${name} ${w}px has no horizontal scroll`).toBeLessThanOrEqual(iw);
    await page.screenshot({ path: `test-results/screens/${name}-${w}.png`, fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

test("a typed name matching a registered owner asks first; 기존 소유자 사용 reuses it", async ({ browser }) => {
  await seeder("clear");
  await seeder("seed");
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const headers = await csrf(ctx);
  const p = await ctx.request.post("/api/admin/assets/parcels", {
    headers, data: { pnu: "1111018600102130007", address: "서울특별시 종로구 신영동 213-7", jimok: "대" },
  });
  expect(p.status(), await p.text()).toBe(201);
  const b = await ctx.request.post("/api/admin/assets/buildings", {
    headers, data: { register_id: "E2E-DEDUP-213-7", main_use_name: "단독주택", household_count: 0, dwelling_count: 1, parcel_ids: [((await p.json()) as { id: string }).id] },
  });
  expect(b.status(), await b.text()).toBe(201);
  const o = await ctx.request.post("/api/admin/people/owners", { headers, data: { kind: "PRIVATE", display_name: "중복시험 소유자" } });
  expect(o.status(), await o.text()).toBe(201);
  const ownerId = ((await o.json()) as { id: string }).id;
  const owners = async () => ((await (await ctx.request.get("/api/admin/people/owners?page_size=1")).json()) as { total: number }).total;
  const before = await owners();

  const page = await ctx.newPage();
  await page.goto("/admin/units");
  await expect(page.getByRole("heading", { name: "세대·건물 소유자/동의", level: 1 })).toBeVisible();
  await expect(page.getByTestId("owners-summary")).toContainText("건물");
  await shoot(page, "admin-owners-tabs");
  await page.getByRole("tab", { name: "단독·건물" }).click();
  await expect(page).toHaveURL(/\?tab=buildings$/);
  await page.getByLabel("건물 검색").fill("213-7");
  await page.getByRole("button", { name: "검색" }).click();
  const row = page.getByRole("row", { name: /신영동 213-7/ });
  await row.getByRole("button", { name: /소유자 지정$/ }).click();
  const dialog = page.getByRole("dialog", { name: /소유자 지정/ });
  await expect(dialog.getByRole("radio").first()).toBeChecked(); // 이미 등록된 소유자 선택 first
  await dialog.getByRole("radio", { name: "새 소유자 등록" }).check();
  await dialog.getByLabel(/소유자 이름/).fill("중복시험  소유자 ");
  await dialog.getByRole("radio", { name: /미검증/ }).check();
  await dialog.getByRole("button", { name: "지정" }).click();
  const prompt = dialog.getByTestId("same-owner-prompt");
  await expect(prompt).toContainText("같은 사람인가요?");
  await shoot(page, "admin-owner-dedup-prompt");
  await prompt.getByRole("button", { name: "기존 소유자 사용" }).click();
  await dialog.getByRole("button", { name: "지정" }).click();
  await expect(dialog).toBeHidden();
  expect(await owners()).toBe(before); // nobody new
  const detail = (await (await ctx.request.get(`/api/admin/people/owners/${ownerId}`)).json()) as { ownerships: { asset_type: string }[] };
  expect(detail.ownerships.map((x) => x.asset_type)).toContain("BUILDING");
  await ctx.close();
});
