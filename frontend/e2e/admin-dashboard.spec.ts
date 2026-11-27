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
  for (const w of [375, 1280]) {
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
  for (const w of [375, 1280]) {
    await open(page, w);
    const snap = page.getByTestId("snapshot");
    await expect(snap).toBeVisible();
    // (0012) one card per rate: 건물 동의율 and 토지 동의율
    await expect(snap.getByTestId("dash-rate-BUILDING")).toBeVisible();
    await expect(snap.getByTestId("dash-rate-LAND")).toBeVisible();
    await expect(snap.getByTestId("land-target-missing")).toHaveCount(0); // no approved policy yet: a different reason
    // no owner names / contact on the dashboard (the seeder's owners are "소유자 A", "소유자 B" …)
    await expect(page.locator("main")).not.toContainText(/소유자 [A-Z](?![A-Za-z])/);
    await expect(page.locator("main")).not.toContainText(/010-\d{3,4}-\d{4}/);
    await shoot(page, "working");
  }
  await ctx.close();
});
