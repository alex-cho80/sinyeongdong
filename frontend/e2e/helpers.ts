import { expect, type Browser, type BrowserContext, type Page } from "@playwright/test";
import * as OTPAuth from "otpauth";

export const PASSWORD = process.env.E2E_PASSWORD!;
export const SUPER = process.env.E2E_EMAIL!;
export const ADMIN_ROLE = "e2e-adminrole@example.org";
export const READ_ONLY = "e2e-readonly@example.org";
export const SEEDER = process.env.E2E_SEEDER_URL!;

type State = Awaited<ReturnType<BrowserContext["storageState"]>>;

const TOTP = () => new OTPAuth.TOTP({ secret: OTPAuth.Secret.fromBase32(process.env.E2E_TOTP_SECRET!), digits: 6, period: 30 });

export function totp(): string {
  return TOTP().generate();
}

/**
 * The backend refuses a TOTP code whose 30 s step is not newer than the last one accepted for that
 * user (replay protection, I9). All e2e users share one secret but each has its own last step, so
 * remember the step used per email (workers=1: module state spans spec files) and, when the same
 * user logs in again inside one step, wait for the next step instead of replaying the code.
 */
const lastStep = new Map<string, number>();
export async function totpFor(email: string): Promise<string> {
  let step = Math.floor(Date.now() / 30_000);
  const last = lastStep.get(email);
  if (last !== undefined && step <= last) {
    await new Promise((r) => setTimeout(r, (last + 1) * 30_000 - Date.now() + 250));
    step = last + 1;
  }
  lastStep.set(email, step);
  return TOTP().generate({ timestamp: step * 30_000 });
}

/** Password + TOTP on the login page; retries once on the next step if the code was refused. */
export async function loginUi(page: Page, email: string) {
  await page.goto("/admin/login");
  await page.getByLabel("이메일").fill(email);
  await page.getByLabel("비밀번호").fill(PASSWORD);
  await page.getByRole("button", { name: "로그인" }).click();
  for (let attempt = 0; attempt < 2; attempt++) {
    await page.getByLabel("인증 코드 (6자리)").fill(await totpFor(email));
    await page.getByRole("button", { name: "확인" }).click();
    try {
      await expect(page).toHaveURL(/\/admin$/, { timeout: attempt === 0 ? 8_000 : 15_000 });
      return;
    } catch (e) {
      if (attempt === 1) throw e; // e.g. a worker restart lost the remembered step: next step once
    }
  }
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
    await loginUi(page, email);
    states.set(email, await ctx.storageState());
    await page.close();
    return ctx;
  };
}

export async function csrf(ctx: BrowserContext): Promise<Record<string, string>> {
  const me = (await (await ctx.request.get("/api/auth/me")).json()) as { csrf_token: string };
  return { "X-CSRF-Token": me.csrf_token };
}

export async function seeder(action: "seed" | "seed-gis" | "clear") {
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

/**
 * The public summary is cached for 15 s and the admin dashboard (the page every login lands on) fetches
 * it, so data seeded by a spec can still be served to the next spec. Call after `seeder("clear")`: waits
 * (polling real values, no fixed sleep) until the summary reflects the emptied database.
 */
export async function waitForEmptyPublicSummary() {
  const base = process.env.E2E_BASE_URL ?? "http://localhost:3000";
  await expect
    .poll(async () => ((await (await fetch(`${base}/api/public/summary`)).json()) as { data_source: string }).data_source, { timeout: 30_000, intervals: [1_000, 5_000] }) // the endpoint is rate limited (30/min per IP): poll sparingly
    .toBe("NONE");
}
