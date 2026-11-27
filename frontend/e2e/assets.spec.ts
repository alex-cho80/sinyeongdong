import { expect, test } from "@playwright/test";
import { ADMIN_ROLE, SUPER, csrf, sessions, useSeededDatabase } from "./helpers";

/**
 * 토지 / 건축물 / 소유자 / 소유 정보 / 가져오기 / 보고서 on the real stack.
 * SYNTHETIC data only (PNU 99999..., names "소유자 D" etc.). The database is seeded/cleared through the
 * e2e-seeder (테스트빌라 + 소유자 A/B/C + role users) and no fixed sleeps are used.
 */
const contextFor = sessions();
useSeededDatabase(test);

const DATA_ENTRY = "e2e-dataentry@example.org";
const PNU_NEW = "9999900000000020001"; // stays building-less: its owner is a 토지 동의율 target (0013)
const SEEDED_PNU = "9999900000000000001"; // the seeded 테스트빌라 lot, where the new building goes
const FORMULA_ADDRESS = "=1+1 시험 필지"; // a cell starting with "=": the export must neutralise it

test("create a parcel, a building and an owner through the UI, add a 1/1 verified ownership and see the consent summary refresh", async ({ browser }) => {
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();

  // baseline of the consent summary (seeded: 3 units, all 미확인)
  await page.goto("/admin/consents");
  const unknown = page.getByTestId("summary-LAND-UNKNOWN");
  await expect(unknown).toHaveText(/^\d+$/);
  const before = Number(await unknown.innerText());

  // parcel
  await page.getByRole("link", { name: "토지 관리" }).click();
  await expect(page.getByRole("heading", { name: "토지 관리", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "토지 추가" }).click();
  let dialog = page.getByRole("dialog", { name: "토지 추가" });
  await dialog.getByLabel("PNU (19자리)").fill("123");
  await dialog.getByRole("button", { name: "저장" }).click();
  await expect(dialog.getByText("PNU는 숫자 19자리여야 합니다.")).toBeVisible();
  await dialog.getByLabel("PNU (19자리)").fill(PNU_NEW);
  await dialog.getByLabel("주소 (지번)").fill(FORMULA_ADDRESS);
  await dialog.getByLabel("지목").fill("대");
  await dialog.getByLabel("면적(㎡)").fill("100.5");
  await dialog.getByRole("button", { name: "저장" }).click();
  await expect(page.getByRole("status").filter({ hasText: `${PNU_NEW} 필지를 등록했습니다.` })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: PNU_NEW })).toBeVisible();

  // the same PNU again: 409 in Korean
  await page.getByRole("button", { name: "토지 추가" }).click();
  dialog = page.getByRole("dialog", { name: "토지 추가" });
  await dialog.getByLabel("PNU (19자리)").fill(PNU_NEW);
  await dialog.getByRole("button", { name: "저장" }).click();
  await expect(dialog.getByRole("alert")).toContainText("이미 등록된 PNU입니다");
  await dialog.getByRole("button", { name: "취소" }).click();

  // a building on the SEEDED lot (not on PNU_NEW): (0013) the 토지 동의율 counts building-less parcels only,
  // so PNU_NEW must stay building-less for its owner to become a 토지 consent target below.
  // No housing type field, type stays 미분류.
  await page.getByRole("link", { name: "건축물 관리" }).click();
  await expect(page.getByRole("heading", { name: "건축물 관리", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "건축물 추가" }).click();
  dialog = page.getByRole("dialog", { name: "건축물 추가" });
  await expect(dialog.getByLabel(/housing|주택 유형/i)).toHaveCount(0);
  await dialog.getByLabel(/register_id/).fill("E2E-B15B-1");
  await dialog.getByLabel("건축물명").fill("신규 시험 건축물");
  await dialog.getByLabel("필지 추가").fill(SEEDED_PNU);
  await dialog.getByRole("option", { name: new RegExp(SEEDED_PNU) }).click();
  await expect(dialog.getByText(new RegExp(SEEDED_PNU))).toBeVisible();
  await dialog.getByRole("button", { name: "저장" }).click();
  const row = page.getByRole("row", { name: /신규 시험 건축물/ });
  await expect(row).toBeVisible();
  await expect(row.getByText("미분류")).toBeVisible();
  await expect(row.getByRole("link", { name: "유형 확정하기" })).toHaveAttribute("href", "/admin/buildings/housing");

  // owner (kind chosen explicitly)
  await page.getByRole("link", { name: "소유자 관리" }).click();
  await page.getByRole("button", { name: "소유자 추가" }).click();
  dialog = page.getByRole("dialog", { name: "소유자 추가" });
  await expect(dialog.getByLabel("종류")).toHaveValue("");
  await dialog.getByLabel("표시명").fill("소유자 D");
  await dialog.getByRole("button", { name: "저장" }).click();
  await expect(dialog.getByText("소유자 종류를 선택하세요.")).toBeVisible();
  await dialog.getByLabel("종류").selectOption("PRIVATE");
  await dialog.getByRole("button", { name: "저장" }).click();
  await expect(page.getByRole("rowheader", { name: "소유자 D" })).toBeVisible();

  // an owner alone is not a consent target: the denominator and the 미확인 count are unchanged
  await page.getByRole("link", { name: "동의 대상자 관리" }).click();
  await expect(page.getByTestId("summary-LAND-UNKNOWN")).toHaveText(String(before));
  await page.getByRole("tab", { name: /토지 동의 대상/ }).click(); // the 토지 units are on their own tab
  await expect(page.getByRole("row", { name: /소유자 D/ })).toHaveCount(0);
  await page.getByRole("link", { name: "소유자 관리" }).click();

  // ownership LAND 1/1 verified (on the building-less PNU_NEW -> one 토지 consent target)
  await page.getByRole("button", { name: "소유자 D 소유 정보" }).click();
  const drawer = page.getByRole("dialog", { name: /소유자 D · 소유 정보/ });
  await drawer.getByRole("button", { name: "소유 정보 추가" }).click();
  const own = page.getByRole("dialog", { name: "소유 정보 추가" });
  await own.getByLabel("자산 종류").selectOption("LAND");
  await own.getByLabel(/^토지/).fill(PNU_NEW);
  await own.getByRole("option", { name: new RegExp(PNU_NEW) }).click();
  await own.getByLabel("분자").fill("2");
  await own.getByLabel("분모").fill("1");
  await own.getByRole("button", { name: "저장" }).click();
  await expect(own.getByText("분자는 분모보다 클 수 없습니다.")).toBeVisible();
  await own.getByLabel("분자").fill("1");
  await own.getByRole("button", { name: "저장" }).click();
  await expect(own.getByText("검증 여부를 선택하세요.")).toBeVisible();
  await own.getByLabel("검증됨").check();
  await own.getByRole("button", { name: "저장" }).click();
  const listed = drawer.getByRole("table", { name: "소유 정보 목록" }).getByRole("row", { name: new RegExp(PNU_NEW) });
  await expect(listed).toBeVisible();
  await expect(listed.getByText("1/1")).toBeVisible();
  await expect(listed.getByTestId("verified-badge")).toHaveText(/검증됨/);

  // the same owner + asset again: 409
  await drawer.getByRole("button", { name: "소유 정보 추가" }).click();
  const dup = page.getByRole("dialog", { name: "소유 정보 추가" });
  await dup.getByLabel("자산 종류").selectOption("LAND");
  await dup.getByLabel(/^토지/).fill(PNU_NEW);
  await dup.getByRole("option", { name: new RegExp(PNU_NEW) }).click();
  await dup.getByLabel("검증됨").check();
  await dup.getByRole("button", { name: "저장" }).click();
  await expect(dup.getByRole("alert")).toContainText("이미 같은 소유자와 같은 자산의 소유 정보가 있습니다");
  await dup.getByRole("button", { name: "취소" }).click();
  await page.keyboard.press("Escape"); // close the drawer

  // the server recalculated: the consent screen (client-side navigation) shows the new voter unit and count
  await page.getByRole("link", { name: "동의 대상자 관리" }).click();
  await expect(page.getByTestId("summary-LAND-UNKNOWN")).toHaveText(String(before + 1));
  await page.getByRole("tab", { name: /토지 동의 대상/ }).click();
  const dRow = page.getByRole("row", { name: /소유자 D/ });
  await expect(dRow).toBeVisible();
  await expect(dRow).toContainText(FORMULA_ADDRESS);

  // deleting the ownership asks first, then removes it and the unit disappears again
  await page.getByRole("link", { name: "소유자 관리" }).click();
  await page.getByRole("button", { name: "소유자 D 소유 정보" }).click();
  const d2 = page.getByRole("dialog", { name: /소유자 D · 소유 정보/ });
  await d2.getByRole("button", { name: /소유 정보 삭제/ }).click();
  const confirm = page.getByRole("alertdialog");
  await expect(confirm.getByRole("button", { name: "취소" })).toBeFocused();
  await expect(confirm).toContainText("재산정");
  await confirm.getByRole("button", { name: "삭제 확인" }).click();
  await expect(d2.getByText("등록된 소유 정보가 없습니다.")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "동의 대상자 관리" }).click();
  // the last ownership is gone: the unit is deactivated, count back to the baseline, list refreshed
  await expect(page.getByTestId("summary-LAND-UNKNOWN")).toHaveText(String(before));
  await page.getByRole("tab", { name: /토지 동의 대상/ }).click();
  await expect(page.getByRole("table").getByText(FORMULA_ADDRESS)).toHaveCount(0); // (the parcel filter still lists it)
  await expect(page.getByRole("row", { name: /소유자 D/ })).toHaveCount(0);
  await ctx.close();
});

test("DATA_ENTRY cannot see the contact field; ADMIN sees it masked and reveals it per row", async ({ browser }) => {
  // an owner with a SYNTHETIC contact, created by an ADMIN through the API
  const adminCtx = await contextFor(browser, ADMIN_ROLE);
  const created = await adminCtx.request.post("/api/admin/people/owners", {
    headers: await csrf(adminCtx),
    data: { kind: "PRIVATE", display_name: "소유자 연락처 시험", contact: "010-0000-1234" },
  });
  expect(created.status()).toBe(201);

  const deCtx = await contextFor(browser, DATA_ENTRY);
  const dePage = await deCtx.newPage();
  const listRes = dePage.waitForResponse((r) => r.url().includes("/api/admin/people/owners") && r.request().method() === "GET");
  await dePage.goto("/admin/owners");
  const body = (await (await listRes).json()) as { items: Record<string, unknown>[] };
  expect(body.items.length).toBeGreaterThan(0);
  expect(body.items.every((o) => !("contact" in o))).toBe(true); // the API itself omits it
  await expect(dePage.getByRole("rowheader", { name: "소유자 연락처 시험" })).toBeVisible();
  await expect(dePage.getByRole("columnheader", { name: "연락처" })).toHaveCount(0);
  await dePage.getByRole("button", { name: "소유자 추가" }).click();
  await expect(dePage.getByRole("dialog", { name: "소유자 추가" }).getByLabel("연락처")).toHaveCount(0);
  await expect(dePage.getByText("010-0000-1234")).toHaveCount(0);
  await deCtx.close();

  const page = await adminCtx.newPage();
  await page.goto("/admin/owners");
  await expect(page.getByRole("columnheader", { name: "연락처" })).toBeVisible();
  const row = page.getByRole("row", { name: /소유자 연락처 시험/ });
  await expect(row.getByTestId("contact-value")).toHaveText("010-****-1234");
  await expect(page.getByText("010-0000-1234")).toHaveCount(0);
  await row.getByRole("button", { name: "소유자 연락처 시험 연락처 보기" }).click();
  await expect(row.getByTestId("contact-value")).toHaveText("010-0000-1234");
  // revealed only until navigation: reload masks it again and nothing was persisted
  await page.reload();
  await expect(page.getByRole("row", { name: /소유자 연락처 시험/ }).getByTestId("contact-value")).toHaveText("010-****-1234");
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage }) + JSON.stringify({ ...sessionStorage }));
  expect(stored).not.toContain("010-0000-1234");
  await adminCtx.close();
});

test("import a tiny synthetic owners CSV through the wizard (preview, approve) and see it in the list", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const page = await ctx.newPage();
  await page.goto("/admin/imports?kind=owners");
  await expect(page.getByRole("heading", { name: "필수 컬럼 안내 · 소유자" })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "owner_key" })).toBeVisible();
  await expect(page.getByText(/'텍스트' 서식/)).toBeVisible();
  const csv = ["owner_key,kind,display_name", "E2E-IMP-1,PRIVATE,가져온 소유자 1", "E2E-IMP-2,PUBLIC,가져온 기관 2"].join("\n") + "\n";
  await page.getByLabel("파일 선택 (.xlsx 또는 .csv)").setInputFiles({ name: "owners.csv", mimeType: "text/csv", buffer: Buffer.from(csv) });
  await page.getByRole("button", { name: "미리보기 만들기" }).click();
  const summary = page.getByTestId("import-summary");
  await expect(summary).toContainText("전체 행 2");
  await expect(summary).toContainText("오류 행 1"); // PUBLIC without agency_id
  const approve = page.getByRole("button", { name: "승인", exact: true });
  await expect(approve).toBeDisabled();
  await page.getByRole("checkbox", { name: "오류 행 제외하고 승인" }).check();
  await approve.click();
  await expect(page.getByTestId("import-result")).toContainText("적용 1");

  await page.getByRole("link", { name: "소유자 관리" }).click();
  await expect(page.getByRole("rowheader", { name: "가져온 소유자 1" })).toBeVisible();
  await expect(page.getByRole("rowheader", { name: "가져온 기관 2" })).toHaveCount(0);

  // the sample CSV is a header-only template
  await page.goto("/admin/imports?kind=parcels");
  const href = await page.getByRole("link", { name: "샘플 CSV 받기" }).getAttribute("href");
  expect(decodeURIComponent(href!.split(",")[1]!)).toBe("pnu,address,jimok,area_m2\n");
  await ctx.close();
});

test("DATA_ENTRY does not get the consents import kind", async ({ browser }) => {
  const ctx = await contextFor(browser, DATA_ENTRY);
  const page = await ctx.newPage();
  await page.goto("/admin/imports?kind=consents");
  await expect(page.getByRole("tab", { name: "토지" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "동의 현황" })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "필수 컬럼 안내 · 토지" })).toBeVisible();
  await ctx.close();
});

test("parcels CSV export is an attachment, nosniff, and a cell starting with '=' is escaped", async ({ browser }) => {
  const ctx = await contextFor(browser, SUPER);
  const made = await ctx.request.post("/api/admin/assets/parcels", {
    headers: await csrf(ctx),
    data: { pnu: "9999900000000030001", address: FORMULA_ADDRESS },
  });
  expect([201, 409]).toContain(made.status());

  const res = await ctx.request.get("/api/admin/exports/parcels?format=csv");
  expect(res.status()).toBe(200);
  expect(res.headers()["content-disposition"]).toMatch(/^attachment; filename="parcels-\d{8}-\d{6}\.csv"$/);
  expect(res.headers()["x-content-type-options"]).toBe("nosniff");
  expect(res.headers()["content-type"]).toContain("text/csv");
  const text = await res.text();
  expect(text).toContain("9999900000000030001");
  expect(text).toContain("'=1+1 시험 필지"); // escaped with a leading quote
  expect(text).not.toMatch(/(^|,)=1\+1/m);
  await ctx.close();
});

test("reports page: data_gaps downloads in the browser; name reports follow the role; PDF is 준비 중", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const page = await ctx.newPage();
  await page.goto("/admin/reports");
  await expect(page.getByRole("heading", { name: "통계 및 보고서", level: 1 })).toBeVisible();
  await expect(page.getByTestId("snapshot")).toBeVisible(); // seeded data has a calculation snapshot
  await expect(page.getByRole("region", { name: "동의 현황" })).toContainText("개인정보가 포함된 자료입니다. 다운로드 이력이 기록됩니다.");
  await expect(page.getByRole("option", { name: "PDF (준비 중)" }).first()).toBeDisabled();

  const card = page.getByRole("region", { name: "미확인 목록" });
  await card.getByLabel("미확인 목록 형식").selectOption("csv");
  const [download] = await Promise.all([page.waitForEvent("download"), card.getByRole("button", { name: "미확인 목록 내려받기" }).click()]);
  expect(download.suggestedFilename()).toMatch(/^data_gaps-\d{8}-\d{6}\.csv$/);
  await expect(card.getByText(/파일을 내려받았습니다/)).toBeVisible();

  const xlsxCard = page.getByRole("region", { name: "토지 목록" });
  const [xlsx] = await Promise.all([page.waitForEvent("download"), xlsxCard.getByRole("button", { name: "토지 목록 내려받기" }).click()]);
  expect(xlsx.suggestedFilename()).toMatch(/^parcels-\d{8}-\d{6}\.xlsx$/);
  await ctx.close();

  const deCtx = await contextFor(browser, DATA_ENTRY);
  const dePage = await deCtx.newPage();
  await dePage.goto("/admin/reports");
  await expect(dePage.getByRole("region", { name: "토지 목록" })).toBeVisible();
  await expect(dePage.getByRole("region", { name: "동의 현황" })).toHaveCount(0);
  await expect(dePage.getByRole("region", { name: "동의 대상 산정 명부" })).toHaveCount(0);
  // and the backend refuses the same download outright
  expect((await deCtx.request.get("/api/admin/exports/consents?format=csv")).status()).toBe(403);
  await deCtx.close();
});
