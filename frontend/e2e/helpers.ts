import { expect, type Browser, type BrowserContext } from "@playwright/test";
import * as OTPAuth from "otpauth";

export const PASSWORD = process.env.E2E_PASSWORD!;
export const SUPER = process.env.E2E_EMAIL!;
export const ADMIN_ROLE = "e2e-adminrole@example.org";
export const READ_ONLY = "e2e-readonly@example.org";
export const SEEDER = process.env.E2E_SEEDER_URL!;

type State = Awaited<ReturnType<BrowserContext["storageState"]>>;

export function totp(): string {
  return new OTPAuth.TOTP({ secret: OTPAuth.Secret.fromBase32(process.env.E2E_TOTP_SECRET!), digits: 6, period: 30 }).generate();
}

/**
 * Per-spec-file session cache: the seeder's `clear` deletes the role users (and their sessions), so
 * a cache shared across files would hold dead cookies. Call once at the top of each spec file.
 */
export function sessions() {
  const states = new Map<string, State>();
  return async function contextFor(browser: Browser, email: string): Promise<BrowserContext> {
    const cached = states.get(email);
    if (cached) return browser.newContext({ storageState: cached });
    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await page.goto("/admin/login");
    await page.getByLabel("이메일").fill(email);
    await page.getByLabel("비밀번호").fill(PASSWORD);
    await page.getByRole("button", { name: "로그인" }).click();
    await page.getByLabel("인증 코드 (6자리)").fill(totp());
    await page.getByRole("button", { name: "확인" }).click();
    await expect(page).toHaveURL(/\/admin$/);
    states.set(email, await ctx.storageState());
    await page.close();
    return ctx;
  };
}

export async function csrf(ctx: BrowserContext): Promise<Record<string, string>> {
  const me = (await (await ctx.request.get("/api/auth/me")).json()) as { csrf_token: string };
  return { "X-CSRF-Token": me.csrf_token };
}

export async function seeder(action: "seed" | "clear") {
  const res = await fetch(`${SEEDER}/${action}`, { method: "POST" });
  if (res.status !== 204) throw new Error(`e2e-seeder ${action} failed: ${res.status} ${await res.text()}`);
}

/** Start from an empty database (plus the role users), and leave it empty afterwards. */
export function useSeededDatabase(test: { beforeAll: (fn: () => Promise<void>) => void; afterAll: (fn: () => Promise<void>) => void }) {
  test.beforeAll(async () => {
    await seeder("clear");
    await seeder("seed");
  });
  test.afterAll(() => seeder("clear"));
}
