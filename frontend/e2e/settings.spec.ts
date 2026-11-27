import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import * as OTPAuth from "otpauth";
import { ADMIN_ROLE, SUPER, csrf, sessions, useSeededDatabase } from "./helpers";

/**
 * Task 15C: 데이터 검증, 시스템 설정 (산정 정책 + 사용자 관리), 변경 이력.
 * Synthetic data from seed_consents.py (테스트빌라 + 소유자 A/B/C on units) plus ONE building-less parcel
 * (지목 대) the first test adds with no owner. (0013) The 토지 동의율 covers only parcels WITHOUT a building:
 * the 테스트빌라 lot is not a land-rate input (and not a gap); the building-less parcel without an owner is,
 * so the rates stay 잠정 until the test records its owner. Runs in order; no fixed sleeps.
 * (0012) two rates: the 건물 동의율 becomes OFFICIAL with the building target; the 토지 동의율 stays 잠정
 * (LAND_TARGET_NOT_SET) until the test types a land target through the guided dialog.
 * The target ratio below is an arbitrary TEST value typed by the test; the product never suggests one.
 */
test.describe.configure({ mode: "serial" });
useSeededDatabase(test);
const contextFor = sessions();

const TEST_RATIO = ["1", "2"] as const; // numerator / denominator typed by the test (I2: exact fractions)
const PARCEL_PNU = "9999900000000000001"; // the seeded 테스트빌라 lot (a building lot)
const LAND_PNU = "9999900000000000002"; // a building-less 대 parcel added by the first test

type Block = { status: string; target_ratio: number | null; additional_needed: number | null };
type Pub = { building: Block; land: Block };

/** Public summary (the e2e profile sets PUBLIC_CACHE_SECONDS=2 and a high PUBLIC_RATE_LIMIT, so a
 *  429 is not expected any more; it is still tolerated and simply polled again). */
async function publicSummary(ctx: BrowserContext): Promise<Pub | null> {
  const res = await ctx.request.get("/api/public/summary");
  if (res.status() === 429) return null;
  expect(res.status()).toBe(200);
  return (await res.json()) as Pub;
}

/** SCREENSHOTS=1: saves a screen for docs/design-system/screens (item N). */
async function shoot(page: Page, name: string) {
  if (!process.env.SCREENSHOTS) return;
  await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
  await page.waitForTimeout(300);
  await page.screenshot({ path: `test-results/screens/${name}.png`, fullPage: true });
}

/** Admin view of the latest snapshot (not rate limited, not cached). */
async function snapshot(ctx: BrowserContext) {
  type Rate = { provisional: boolean; target_reached: boolean | null; reasons: string[]; denominator: number; land_basis?: string } | null;
  const d = (await (await ctx.request.get("/api/admin/dashboard")).json()) as {
    latest_snapshot: { provisional: boolean; policy_version: number; building_rate: Rate; land_rate: Rate };
  };
  return d.latest_snapshot;
}

test("validation page shows the seeded gaps (real 0 vs —) and drills into the parcel list", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  // (0013) a building-less parcel with no owner: the only land gap (the 테스트빌라 lot is a building lot)
  const made = await ctx.request.post("/api/admin/assets/parcels", {
    headers: await csrf(ctx), data: { pnu: LAND_PNU, address: "e2e 시험동 2", jimok: "대" },
  });
  expect(made.status(), await made.text()).toBe(201);
  const page = await ctx.newPage();
  await page.goto("/admin/validation");
  await expect(page.getByRole("heading", { name: "데이터 검증" })).toBeVisible();
  await expect(page.getByText("소유권 미확인 항목이 있으면 동의율은 '잠정'으로만 표시됩니다.")).toBeVisible();
  await expect(page.getByTestId("count-parcels_without_ownership")).toHaveText("1");
  await expect(page.getByTestId("count-units_without_ownership")).toHaveText("0");
  await expect(page.getByTestId("count-buildings_without_ownership")).toHaveText("0");
  // no boundary / official list in the e2e DB: not applicable, never 0
  await expect(page.getByTestId("count-parcels_without_geometry")).toHaveText("—");
  await page.getByRole("button", { name: "소유자 없는 토지 목록 보기" }).click();
  const table = page.getByRole("table", { name: "소유자 없는 토지 목록" });
  await expect(table.getByText(LAND_PNU)).toBeVisible();
  await expect(table.getByText(PARCEL_PNU)).toHaveCount(0); // a building lot is not a 토지 동의율 input
  await expect(page.getByRole("link", { name: "토지 관리에서 고치기" })).toHaveAttribute("href", "/admin/parcels");
  await ctx.close();
});

test("non-super-admin: settings shows a notice; history has no audit tab", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const page = await ctx.newPage();
  await page.goto("/admin/settings");
  await expect(page.getByText("이 화면은 최고관리자만 사용할 수 있습니다.")).toBeVisible();
  await expect(page.getByRole("navigation").getByRole("link", { name: "시스템 설정" })).toHaveCount(0);
  await page.goto("/admin/reports/history");
  await expect(page.getByRole("tab", { name: "동의 변경" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "감사 로그" })).toHaveCount(0);
  expect((await ctx.request.get("/api/super/audit-logs")).status()).toBe(403);
  await ctx.close();
});

test("policy: typed draft, explicit approval, public summary stays 잠정 until assets are verified", async ({ browser }) => {
  test.setTimeout(120_000); // includes the district import + a possible wait for a fresh TOTP step
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  await page.goto("/admin/settings");
  await expect(page.getByText("기본(잠정) 정책 — 승인된 정책 없음")).toBeVisible();
  await expect(page.getByTestId("target-empty")).toContainText("목표 동의율이 아직 설정되지 않았습니다");
  await shoot(page, "settings-target-empty-1280");

  await page.getByRole("button", { name: "새 정책 버전 작성" }).click();
  const form = page.getByRole("form", { name: "새 정책 버전" });
  for (const l of ["목표 동의율 분자", "목표 동의율 분모", "공동소유 대표 동의 기준 분자", "공동소유 대표 동의 기준 분모"]) {
    await expect(form.getByLabel(l, { exact: true })).toHaveValue("");
  }
  await expect(form.getByRole("radio", { name: "이상" })).not.toBeChecked();
  await expect(form.getByRole("radio", { name: "초과" })).not.toBeChecked();
  await form.getByLabel("목표 동의율 분자", { exact: true }).fill(TEST_RATIO[0]);
  await form.getByLabel("목표 동의율 분모", { exact: true }).fill(TEST_RATIO[1]);
  await expect(form.getByText("= 50.00%")).toBeVisible();
  await form.getByRole("radio", { name: "초과" }).check(); // chosen explicitly by the test
  await form.getByLabel("공동소유 대표 동의 기준 분자", { exact: true }).fill("3");
  await form.getByLabel("공동소유 대표 동의 기준 분모", { exact: true }).fill("4");
  await form.getByLabel("법령명 1").fill("e2e 시험용 근거");
  await form.getByLabel("출처 URL 1").fill("https://example.org/e2e");
  await form.getByRole("button", { name: "초안으로 저장" }).click();
  await expect(page.getByRole("status").filter({ hasText: "초안으로 저장했습니다" }).first()).toBeVisible();

  const rows = page.getByRole("table", { name: "정책 버전 목록" });
  await expect(rows.getByText("초안(미승인)")).toBeVisible();
  await expect(rows.getByRole("link", { name: /e2e 시험용 근거/ })).toHaveAttribute("rel", /noopener/);
  await page.getByRole("button", { name: "버전 1 승인" }).click();
  const dlg = page.getByRole("alertdialog");
  await expect(dlg).toContainText("승인하면 이후 산정 결과의 공식(잠정) 동의율이 이 정책 기준으로 계산됩니다.");
  await dlg.getByRole("button", { name: "승인 확인" }).click();
  await expect(rows.getByText("현재 적용")).toBeVisible();
  await expect(page.getByText("현재 적용 중인 정책: 버전 1")).toBeVisible();

  // the building-less parcel has no land ownership -> still provisional, no target / no 목표 달성
  const snap = await snapshot(ctx);
  expect(snap.policy_version).toBe(1);
  expect(snap.provisional).toBe(true);
  expect(snap.building_rate!.target_reached).toBeNull();
  let prov: Pub | null = null;
  await expect
    .poll(async () => (prov = await publicSummary(ctx))?.building.status ?? "RATE_LIMITED", { timeout: 15_000, intervals: [500, 1_000] })
    .toBe("PROVISIONAL");
  expect(prov!.building.target_ratio).toBeNull();
  expect(prov!.building.additional_needed).toBeNull();
  // (0013) no building-less parcel has an owner yet: no 토지 unit at all -> 산정 불가 (never 0%)
  expect(prov!.land.status).toBe("UNAVAILABLE");

  // C1: nothing is OFFICIAL without the official 편입 필지 list -> register the district and list the
  // seeded parcel through the real import endpoints (district_parcels kind)
  const headers = await csrf(ctx);
  const dres = await ctx.request.post("/api/admin/districts", { headers, data: { name: "e2e 시험 구역" } });
  expect(dres.status()).toBe(201);
  const districtId = ((await dres.json()) as { id: string }).id;
  const up = await ctx.request.post("/api/admin/imports", {
    headers,
    multipart: {
      kind: "district_parcels",
      district_id: districtId,
      parcel_list_source: "e2e 시험 목록",
      file: { name: "편입필지.csv", mimeType: "text/csv", buffer: Buffer.from(`pnu\n${PARCEL_PNU}\n${LAND_PNU}\n`) },
    },
  });
  expect(up.status()).toBe(201);
  const bid = ((await up.json()) as { id: string }).id;
  expect((await ctx.request.post(`/api/admin/imports/${bid}/approve`, { headers, data: { skip_error_rows: false } })).status()).toBe(200);
  expect((await snapshot(ctx)).provisional).toBe(true); // the parcel still has no land ownership

  // record a verified land ownership for the building-less parcel -> no blocker left -> official
  const parcels = await (await ctx.request.get(`/api/admin/assets/parcels?q=${LAND_PNU}`)).json();
  const owners = await (await ctx.request.get(`/api/admin/people/owners?q=${encodeURIComponent("소유자 A")}`)).json();
  const res = await ctx.request.post("/api/admin/people/ownerships", {
    headers,
    data: { owner_id: owners.items[0].id, asset_type: "LAND", asset_id: parcels.items[0].id, verified: true },
  });
  expect(res.status()).toBe(201);
  // the list is still '구청 미확인': never official until the confirmation is recorded
  expect((await snapshot(ctx)).provisional).toBe(true);
  const conf = await ctx.request.put(`/api/admin/districts/${districtId}/parcel-list/confirm`, {
    headers,
    data: { note: "e2e: 구청 확인 공문" },
  });
  expect(conf.status()).toBe(200);
  const after = await snapshot(ctx);
  expect(after.building_rate!.provisional).toBe(false); // 건물 동의율: official
  // 토지 동의율: version 1 has no land target -> still 잠정, so the snapshot as a whole is too
  expect(after.land_rate!.provisional).toBe(true);
  expect(after.land_rate!.reasons).toContain("LAND_TARGET_NOT_SET");
  // (0013) the land rate is over the building-less parcel only: one unit (소유자 A)
  expect(after.land_rate!.denominator).toBe(1);
  expect(after.land_rate!.land_basis).toBe("BUILDINGLESS");
  expect(after.provisional).toBe(true);
  let official: Pub | null = null;
  await expect
    .poll(async () => (official = await publicSummary(ctx))?.building.status ?? "RATE_LIMITED", { timeout: 15_000, intervals: [500, 1_000] })
    .toBe("OFFICIAL");
  expect(official!.building.target_ratio).toBe(0.5);
  expect(official!.land.status).toBe("PROVISIONAL");
  expect(official!.land.target_ratio).toBeNull();

  await page.goto("/admin/validation");
  await expect(page.getByTestId("count-parcels_without_ownership")).toHaveText("0");
  await ctx.close();
});

test("목표 동의율 (N): edit through the guided dialog = a new version, approve, the target reaches the public summary", async ({ browser }) => {
  // continues from the previous test: version 1 (1/2 초과, typed by that test) is approved and the
  // result is OFFICIAL. 3/4 below is a TEST value typed through the % shortcut, never a product default.
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/admin/settings");
  const card = page.getByTestId("target-card");
  await expect(card.getByTestId("target-value")).toHaveText("50% 초과 (1/2)");
  await card.getByRole("button", { name: "목표 동의율 수정" }).click();
  const dlg = page.getByRole("dialog", { name: "목표 동의율 수정" });
  // prefilled only from the user's own approved version, explicitly labelled; the reason is empty
  await expect(dlg.getByLabel("시작 값")).toHaveValue("1");
  await expect(dlg.getByText("이전 버전 값", { exact: true })).toBeVisible();
  await expect(dlg.getByLabel("목표 동의율 분자", { exact: true })).toHaveValue("1");
  await expect(dlg.getByLabel("변경 사유 (필수, 500자 이하)")).toHaveValue("");
  await dlg.getByLabel("퍼센트로 입력 (정수만)").fill("33.3");
  await dlg.getByRole("button", { name: "분수로 바꾸기" }).click();
  await expect(dlg.getByText(/퍼센트는 1~100 사이의 정수/)).toBeVisible();
  await dlg.getByLabel("퍼센트로 입력 (정수만)").fill("75");
  await dlg.getByRole("button", { name: "분수로 바꾸기" }).click();
  await expect(dlg.getByLabel("목표 동의율 분모", { exact: true })).toHaveValue("4");
  await expect(dlg.getByText("= 75%").first()).toBeVisible(); // the joint threshold 3/4 typed earlier echoes too
  await dlg.getByRole("radio", { name: /^이상/ }).check();
  await expect(dlg.getByTestId("rule-example")).toContainText("80명 중 60명이면 달성");
  // (0012) the 토지 동의율 target (a TEST value typed by the test; never seeded or suggested)
  await expect(dlg.getByLabel("토지 목표 동의율 분자", { exact: true })).toHaveValue("");
  await dlg.getByLabel("토지 목표 동의율 분자", { exact: true }).fill("3");
  await dlg.getByLabel("토지 목표 동의율 분모", { exact: true }).fill("10");
  await dlg.getByRole("radio", { name: "토지 동의율 이상" }).check();
  await expect(dlg.getByRole("radio", { name: /토지 공유자는 1인으로/ })).toBeChecked(); // v1's own choice
  // (0013) the building-lot switch is off by default and stays off here
  await expect(dlg.getByRole("checkbox", { name: "건물이 서 있는 필지의 토지 소유자도 토지 동의율에 포함 (법적 해석 확인 후 선택)" })).not.toBeChecked();
  await expect(dlg.getByTestId("target-diff")).toContainText("2개 항목 변경");
  await dlg.getByLabel("변경 사유 (필수, 500자 이하)").fill("e2e: 목표 변경 시험");
  await dlg.evaluate((el) => el.scrollTo(0, 0));
  await shoot(page, "settings-target-dialog-top-1280");
  await dlg.evaluate((el) => el.scrollTo(0, el.scrollHeight));
  await shoot(page, "settings-target-dialog-diff-1280");
  await dlg.getByRole("button", { name: "저장 후 승인" }).click();
  const confirm = page.getByRole("alertdialog");
  await expect(confirm).toContainText("승인하면 사용자 대시보드의 목표 동의율이 바뀝니다. 계산 결과의 정책 버전이 바뀌며 과거 기록은 이전 버전으로 남습니다.");
  await confirm.getByRole("button", { name: "승인 확인" }).click();
  await expect(page.getByTestId("target-notice")).toContainText("목표 동의율이 50% 초과 (1/2) → 75% 이상 (3/4)(으)로 바뀌었습니다");
  await expect(card.getByTestId("target-value")).toHaveText("75% 이상 (3/4)");
  await expect(card).toContainText("승인됨 · 정책 버전 2");
  await expect(card).toContainText("e2e: 목표 변경 시험");
  await expect(card.getByTestId("land-target-value")).toContainText("30% 이상 (3/10)");
  // version 1 is still listed unchanged (immutable history)
  const rows = page.getByRole("table", { name: "정책 버전 목록" });
  await expect(rows.getByRole("row").filter({ hasText: "1/2 (50.00%)" })).toHaveCount(1);
  await shoot(page, "settings-target-approved-1280");

  const snap = await snapshot(ctx);
  expect(snap.policy_version).toBe(2);
  expect(snap.provisional).toBe(false); // both rates now have a target and no blocker
  let pub: Pub | null = null;
  await expect
    .poll(async () => (pub = await publicSummary(ctx))?.building.target_ratio ?? null, { timeout: 15_000, intervals: [500, 1_000] })
    .toBe(0.75);
  expect(pub!.building.status).toBe("OFFICIAL");
  expect(pub!.land.status).toBe("OFFICIAL");
  expect(pub!.land.target_ratio).toBe(0.3);

  // the admin 종합 대시보드 summary (and no horizontal scroll at 375)
  await page.goto("/admin");
  const summary = page.getByTestId("target-summary");
  await expect(summary).toContainText("75% 이상 (3/4)");
  await expect(summary).toContainText("정책 버전 2");
  await expect(summary.getByRole("link", { name: "목표 동의율 보기·수정" })).toHaveAttribute("href", "/admin/settings#target-rate");
  await page.setViewportSize({ width: 375, height: 800 });
  await expect(summary).toBeVisible();
  await expect(page.getByTestId("work-queue")).toBeVisible();
  // the summary itself never overflows a 375px screen
  await expect.poll(() => summary.evaluate((el) => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().right <= window.innerWidth)).toBe(true);
  await ctx.close();
});

test("history shows the consent change made in this spec, with the actor email", async ({ browser }) => {
  const admin = await contextFor(browser, ADMIN_ROLE);
  // (0012) consent is entered per OWNER
  const list = (await (await admin.request.get("/api/admin/consents?page_size=200&population=BUILDING")).json()) as {
    items: { members: { owner_id: string; display_name: string; version: number }[] }[];
  };
  const b = list.items.flatMap((u) => u.members).find((m) => m.display_name === "소유자 B")!;
  const put = await admin.request.put(`/api/admin/consents/owners/${b.owner_id}`, { headers: await csrf(admin), data: { intent: "AGREE", version: b.version } });
  expect(put.status()).toBe(200);
  await admin.close();

  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  await page.goto("/admin/reports");
  await page.getByRole("link", { name: "변경 이력 보기" }).click();
  await expect(page).toHaveURL(/\/admin\/reports\/history$/);
  const table = page.getByRole("table", { name: "동의 변경 이력" });
  const row = table.getByRole("row").filter({ hasText: `소유자 ${b.owner_id.slice(0, 8)}` }).filter({ hasText: "의사: 미확인 → 동의" });
  await expect(row).toContainText(ADMIN_ROLE);
  await expect(row).not.toContainText("소유자 B"); // no owner names in consent history

  await page.getByRole("tab", { name: "소유권 변경" }).click();
  await expect(page.getByRole("table", { name: "소유권 변경 이력" }).getByText(SUPER).first()).toBeVisible();

  await page.getByRole("tab", { name: "감사 로그" }).click();
  await page.getByLabel("작업(앞부분 일치)").fill("policy.");
  await page.getByRole("button", { name: "조회" }).click();
  await expect(page.getByRole("table", { name: "감사 로그" }).getByText("policy.approve")).toBeVisible();
  await ctx.close();
});

test("users: create with a generated password, the user enrols MFA, MFA reset ends their session", async ({ browser }) => {
  const email = `e2e-tmp-${Date.now()}@example.org`;
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  await page.goto("/admin/settings");
  await page.getByRole("tab", { name: "사용자 관리" }).click();
  await page.getByRole("button", { name: "사용자 추가" }).click();
  const dlg = page.getByRole("dialog", { name: "사용자 추가" });
  await expect(dlg.getByLabel("역할")).toHaveValue("");
  await dlg.getByLabel("이메일").fill(email);
  await dlg.getByLabel("역할").selectOption("READ_ONLY");
  await dlg.getByRole("button", { name: "무작위 생성" }).click();
  const password = (await dlg.getByTestId("generated-password").textContent())!.trim();
  expect(password.length).toBeGreaterThanOrEqual(20);
  await dlg.getByRole("button", { name: "사용자 만들기" }).click();
  await expect(dlg.getByText("사용자를 만들었습니다. 비밀번호를 전달한 뒤 창을 닫으세요.")).toBeVisible();
  expect(page.url()).not.toContain(password);
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }))).not.toContain(password);
  await dlg.getByRole("button", { name: "닫기" }).click();
  await expect(page.getByText(password)).toHaveCount(0);
  const row = page.getByRole("table", { name: "사용자 목록" }).getByRole("row").filter({ hasText: email });
  await expect(row).toContainText("미등록");

  // the new user signs in and enrols MFA with the shown secret
  const userCtx = await browser.newContext();
  const up = await userCtx.newPage();
  await up.goto("/admin/login");
  await up.getByLabel("이메일").fill(email);
  await up.getByLabel("비밀번호").fill(password);
  await up.getByRole("button", { name: "로그인" }).click();
  await expect(up.getByRole("heading", { name: "2단계 인증 등록" })).toBeVisible();
  const secret = (await up.locator("p.font-mono").first().textContent())!.trim();
  const code = new OTPAuth.TOTP({ secret: OTPAuth.Secret.fromBase32(secret), digits: 6, period: 30 }).generate();
  await up.getByLabel("인증 코드 (6자리)").fill(code);
  await up.getByRole("button", { name: "확인" }).click();
  await expect(up).toHaveURL(/\/admin$/);
  // I9: the SUPER_ADMIN knows this password -> a forced change screen, nothing else reachable
  await expect(up.getByRole("heading", { name: "비밀번호를 먼저 변경하세요" })).toBeVisible();
  await expect(up.getByRole("navigation")).toHaveCount(0);
  expect((await userCtx.request.get("/api/admin/dashboard")).status()).toBe(403);
  await up.getByLabel("현재 비밀번호").fill(password);
  await up.getByLabel(/새 비밀번호 \(/).fill("e2e-own-new-password-1");
  await up.getByLabel("새 비밀번호 확인").fill("e2e-own-new-password-1");
  await up.getByRole("button", { name: "변경" }).click();
  await expect(up.getByRole("heading", { name: "비밀번호를 먼저 변경하세요" })).toHaveCount(0);
  await expect(up.getByRole("navigation").first().getByRole("link", { name: "시스템 설정" })).toHaveCount(0);
  await expect(up.getByRole("navigation").first().getByRole("link").first()).toBeVisible();

  await page.reload();
  await page.getByRole("tab", { name: "사용자 관리" }).click();
  await expect(row).toContainText("등록됨");
  await row.getByRole("button", { name: `${email} MFA 재설정` }).click();
  const confirm = page.getByRole("alertdialog");
  await expect(confirm).toContainText("모든 로그인 세션이 즉시 종료");
  await confirm.getByRole("button", { name: "MFA 재설정 확인" }).click();
  await expect(row).toContainText("미등록");

  // their session was revoked server-side
  expect((await userCtx.request.get("/api/auth/me")).status()).toBe(401);
  await userCtx.close();

  // self-protection: own row has no destructive controls
  const mine = page.getByRole("table", { name: "사용자 목록" }).getByRole("row").filter({ hasText: SUPER });
  await expect(mine).toContainText("본인 계정");
  await expect(mine.getByRole("button")).toHaveCount(0);
  await ctx.close();
});
