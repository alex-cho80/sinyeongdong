import { expect, test } from "@playwright/test";
import { READ_ONLY, SUPER, sessions, useSeededDatabase } from "./helpers";

/** 건물 유형 확정 on the real stack, using the synthetic 테스트빌라 from the e2e seeder (type not yet confirmed). */
const contextFor = sessions();
useSeededDatabase(test);

test("READ_ONLY sees the unconfirmed list without a type select", async ({ browser }) => {
  const ctx = await contextFor(browser, READ_ONLY);
  const page = await ctx.newPage();
  await page.goto("/admin/buildings/housing");
  await expect(page.getByRole("heading", { name: "건물 유형 확정", level: 1 })).toBeVisible();
  const row = page.getByRole("row", { name: /테스트빌라/ });
  await expect(row).toBeVisible();
  await expect(row.getByRole("combobox")).toHaveCount(0);
  await expect(page.getByText(/확정은 관리자만 할 수 있습니다/)).toBeVisible();
  await ctx.close();
});

test("confirming a housing type removes the row and persists", async ({ browser }) => {
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  await page.goto("/admin/buildings/housing");
  await expect(page.getByRole("heading", { name: "건물 유형 확정", level: 1 })).toBeVisible();
  await expect(page.getByText(/확정해야 주민 화면 통계에 반영됩니다/)).toBeVisible();
  const row = page.getByRole("row", { name: /테스트빌라/ });
  await expect(row).toBeVisible();

  await row.getByLabel("테스트빌라 확정 메모").fill("합성 데이터 확인");
  const put = page.waitForResponse((r) => /\/api\/admin\/buildings\/[^/]+\/housing-type$/.test(new URL(r.url()).pathname) && r.request().method() === "PUT");
  await row.getByRole("combobox", { name: "테스트빌라 유형 확정" }).click();
  await page.getByRole("option", { name: "다세대주택", exact: true }).click();
  const res = await put;
  expect(res.status()).toBe(200);
  expect(JSON.parse(res.request().postData()!)).toEqual({ housing_type: "MULTI_UNIT", note: "합성 데이터 확인" });
  await expect(page.getByRole("row", { name: /테스트빌라/ })).toHaveCount(0);
  await expect(page.getByText(/확정이 필요한 건축물이 없습니다/)).toBeVisible();

  await page.reload();
  await expect(page.getByText(/확정이 필요한 건축물이 없습니다/)).toBeVisible();
  await ctx.close();
});
