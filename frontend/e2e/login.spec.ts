import { expect, test, type Page } from "@playwright/test";
import * as OTPAuth from "otpauth";
import { totpFor } from "./helpers";

const email = process.env.E2E_EMAIL!;
const password = process.env.E2E_PASSWORD!;

function totp(offsetSteps = 0): string {
  const t = new OTPAuth.TOTP({ secret: OTPAuth.Secret.fromBase32(process.env.E2E_TOTP_SECRET!), digits: 6, period: 30 });
  return t.generate({ timestamp: Date.now() + offsetSteps * 30_000 });
}

async function passwordStep(page: Page) {
  await page.goto("/admin/login");
  await page.getByLabel("이메일").fill(email);
  await page.getByLabel("비밀번호").fill(password);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page.getByLabel("인증 코드 (6자리)")).toBeVisible();
}

test("unauthenticated /admin redirects to /admin/login", async ({ page }) => {
  await page.goto("/admin");
  await expect(page).toHaveURL(/\/admin\/login$/);
  await expect(page.getByRole("heading", { name: "신영동 동의현황 관리" })).toBeVisible();
});

test("wrong TOTP shows an error and stays on login", async ({ page }) => {
  await passwordStep(page);
  const current = totp();
  // a 6-digit code that is neither the current nor the adjacent window
  const wrong = String((Number(current) + 500_000) % 1_000_000).padStart(6, "0");
  await page.getByLabel("인증 코드 (6자리)").fill(wrong);
  await page.getByRole("button", { name: "확인" }).click();
  // (Next's route announcer is also role=alert, so filter by text)
  await expect(page.getByRole("alert").filter({ hasText: "올바르지 않습니다" })).toBeVisible();
  await expect(page).toHaveURL(/\/admin\/login$/);
});

test("password then TOTP reaches /admin", async ({ page }) => {
  await passwordStep(page);
  await page.getByLabel("인증 코드 (6자리)").fill(await totpFor(email)); // replay-aware (I9)
  await page.getByRole("button", { name: "확인" }).click();

  await expect(page).toHaveURL(/\/admin$/);
  await expect(page.getByRole("heading", { name: "종합 대시보드" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link")).toHaveCount(12); // (P) 세대·건물 소유자/동의 is one menu
  await expect(page.getByText(email).first()).toBeVisible();

  // session survives a reload (cookie + /api/auth/me), then logout returns to login
  await page.reload();
  await expect(page.getByRole("heading", { name: "종합 대시보드" })).toBeVisible();
  await page.getByRole("button", { name: /계정 메뉴/ }).click();
  await page.getByRole("menuitem", { name: "로그아웃" }).click();
  await expect(page).toHaveURL(/\/admin\/login$/);
  await page.goto("/admin");
  await expect(page).toHaveURL(/\/admin\/login$/);
});
