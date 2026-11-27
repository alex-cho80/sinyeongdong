/**
 * (0012) Per-owner consent on the real stack, through the 세대·건물 소유자/동의 tabs:
 * (a) assign a 호 owner, a 단독 owner and a land-only owner (the 단독 owner is picked again for the
 *     land-only parcel, so that person holds a building AND land); enter that person's consent ONCE and
 *     see it in both populations (chips, the 토지만 tab, 동의 대상자 관리 건물 / 토지 tabs, both rates);
 * (b) a 3-owner 공유 호: each co-owner has an own select and the derived line follows the joint threshold
 *     (2 of 3 is below 4분의 3 → 미확인; 3 of 3 → 동의).
 * With SCREENSHOTS=1 it saves 375 / 1280 shots for docs/design-system/screens. Synthetic data only.
 */
import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { ADMIN_ROLE, SUPER, csrf, seeder, sessions } from "./helpers";

const contextFor = sessions();
test.describe.configure({ mode: "serial" });
test.beforeAll(async () => {
  await seeder("clear");
  await seeder("seed");
});
test.afterAll(() => seeder("clear"));

async function shoot(page: Page, name: string) {
  if (!process.env.SCREENSHOTS) return;
  for (const w of [375, 1280]) {
    await page.setViewportSize({ width: w, height: 900 });
    await page.waitForTimeout(400);
    await page.evaluate(() => document.querySelectorAll("nextjs-portal").forEach((e) => e.remove()));
    const { sw, iw } = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(sw, `${name} ${w}px has no horizontal scroll`).toBeLessThanOrEqual(iw);
    await page.screenshot({ path: `test-results/screens/${name}-${w}.png`, fullPage: true });
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

type Json = Record<string, unknown>;
/** the UI's name masking (lib/assets.ts maskName): first + '*' + last character */
const mask = (n: string) => {
  const c = Array.from(n.trim());
  return c.length <= 1 ? n : c.length === 2 ? `${c[0]}*` : `${c[0]}${"*".repeat(c.length - 2)}${c[c.length - 1]}`;
};
const post = async (ctx: BrowserContext, url: string, data: Json) => {
  const r = await ctx.request.post(url, { headers: await csrf(ctx), data });
  expect(r.status(), await r.text()).toBe(201);
  return (await r.json()) as { id: string };
};

/** 소유자 지정 dialog: a new owner (typed name) or a registered one (search + pick). */
async function assign(page: Page, rowName: RegExp, owner: { create?: string; pick?: string }) {
  const row = page.getByRole("row", { name: rowName });
  await row.getByRole("button", { name: /소유자 지정$/ }).click();
  const dialog = page.getByRole("dialog", { name: /소유자 지정/ });
  if (owner.create) {
    await dialog.getByRole("radio", { name: "새 소유자 등록" }).check();
    await dialog.getByLabel(/소유자 이름/).fill(owner.create);
  } else {
    await dialog.getByLabel("소유자 검색").fill(owner.pick!);
    await dialog.getByRole("radio", { name: owner.pick! }).check();
  }
  await dialog.getByRole("radio", { name: /미검증/ }).check();
  await dialog.getByRole("button", { name: "지정" }).click();
  await expect(dialog).toBeHidden();
  return row;
}

async function search(page: Page, label: string, q: string) {
  await page.getByLabel(label).fill(q);
  await page.getByRole("button", { name: "검색" }).click();
}

/** The owner's units of both populations, from the API. */
async function ownerUnits(ctx: BrowserContext, name: string) {
  const list = (await (await ctx.request.get(`/api/admin/people/owners?q=${encodeURIComponent(name)}`)).json()) as { items: { id: string; display_name: string }[] };
  const id = list.items.find((o) => o.display_name === name)!.id;
  return (await (await ctx.request.get(`/api/admin/consents/owners/${id}`)).json()) as {
    consent: { intent: string };
    units: { population: string; result: string }[];
  };
}

test("(a) 호 / 단독 / 토지만 owners; one consent for the owner of a building AND land counts in both", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  // a 호 on the seeded 테스트빌라 (its lot gets the new owner's 대지권 — a building lot, not counted by
  // default), a 단독주택 and a bare 대지 (building-less: the 토지 동의율 population)
  const vb = (await (await ctx.request.get("/api/admin/assets/buildings?q=E2E-CONSENT-1")).json()) as { items: { id: string }[] };
  await post(ctx, `/api/admin/assets/buildings/${vb.items[0]!.id}/units`, { dong: "가", ho: "301" });
  const houseLot = await post(ctx, "/api/admin/assets/parcels", { pnu: "1111018600102130011", address: "서울특별시 종로구 신영동 213-11", jimok: "대" });
  await post(ctx, "/api/admin/assets/buildings", { register_id: "E2E-POP-HOUSE", main_use_name: "단독주택", household_count: 0, dwelling_count: 1, parcel_ids: [houseLot.id] });
  await post(ctx, "/api/admin/assets/parcels", { pnu: "1111018600102130012", address: "서울특별시 종로구 신영동 213-12", jimok: "대" });

  const page = await ctx.newPage();
  await page.goto("/admin/units");

  // 공동주택 호: a new owner. (0013) the 대지권 is still recorded, but the lot carries the building, so it
  // is no 토지 동의율 input by default -> only the 건물 chip
  await search(page, "호 검색", "301");
  const hoRow = await assign(page, /301/, { create: "호시험 소유자" });
  await expect(hoRow.getByRole("combobox", { name: `${mask("호시험 소유자")} 동의` })).toBeEnabled();
  await expect(hoRow.getByTestId("population-chips")).toHaveText(/건물$/);
  await expect(hoRow.getByTestId("population-chips")).not.toContainText("토지");
  await expect(hoRow).toContainText("건물 동의율에만 반영됩니다 (건물이 없는 토지의 소유 없음).");

  // 단독·건물: a new owner (building only for now)
  await page.getByRole("tab", { name: "단독·건물" }).click();
  await search(page, "건물 검색", "213-11");
  const houseRow = await assign(page, /신영동 213-11/, { create: "이중시험 소유자" });
  await expect(houseRow.getByTestId("population-chips")).toHaveText(/건물/);

  // 토지만: the SAME person (registered owner picked from the search)
  await page.getByRole("tab", { name: "토지만" }).click();
  await search(page, "필지 검색", "213-12");
  const landRow = await assign(page, /신영동 213-12/, { pick: "이중시험 소유자" });
  const landSelect = landRow.getByRole("combobox", { name: `${mask("이중시험 소유자")} 동의` });
  await expect(landSelect).toBeEnabled();
  await expect(landRow.getByTestId("population-chips")).toHaveText(/건물.*토지/);
  await expect(landRow).toContainText("한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.");

  // ONE entry
  const summary = async () =>
    ((await (await ctx.request.get("/api/admin/dashboard")).json()) as { latest_snapshot: { building_rate: { counts_by_result: Json }; land_rate: { counts_by_result: Json } } }).latest_snapshot;
  const before = await summary();
  const saved = page.waitForResponse((r) => /\/api\/admin\/consents\/owners\/[^/?]+$/.test(new URL(r.url()).pathname) && r.request().method() === "PUT");
  await landSelect.click();
  await page.getByRole("option", { name: "동의", exact: true }).click();
  expect((await saved).status()).toBe(200);
  await expect.poll(async () => (await ownerUnits(ctx, "이중시험 소유자")).units.map((u) => `${u.population}:${u.result}`).sort().join(","), { timeout: 15_000 })
    .toBe("BUILDING:AGREE,LAND:AGREE");
  const after = await summary();
  expect(Number(after.building_rate.counts_by_result.AGREE)).toBe(Number(before.building_rate.counts_by_result.AGREE) + 1);
  expect(Number(after.land_rate.counts_by_result.AGREE)).toBe(Number(before.land_rate.counts_by_result.AGREE) + 1);
  await shoot(page, "admin-owner-consent-land");

  // the 단독·건물 tab shows the same entry without having touched it there
  await page.getByRole("tab", { name: "단독·건물" }).click();
  await search(page, "건물 검색", "213-11");
  await expect(page.getByRole("row", { name: /신영동 213-11/ }).getByRole("combobox", { name: `${mask("이중시험 소유자")} 동의` })).toHaveText("동의");

  // 동의 대상자 관리: the person is in the 건물 tab AND the 토지 tab, 동의 in both, nothing re-entered
  await page.goto("/admin/consents");
  const box = page.getByRole("combobox", { name: "이중시험 소유자 동의" });
  await expect(page.getByTestId("consent-table-BUILDING")).toBeVisible();
  await expect(box).toHaveText("동의");
  await page.getByRole("tab", { name: /토지 동의 대상/ }).click();
  await expect(page.getByTestId("consent-table-LAND")).toBeVisible();
  await expect(box).toHaveText("동의");
  await expect(box.locator("xpath=ancestor::tr")).toContainText("한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.");
  await shoot(page, "admin-consents-land-tab");
  await ctx.close();
});

test("(b) a 3-owner 공유 호: own select per co-owner, the joint threshold decides", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const lot = await post(ctx, "/api/admin/assets/parcels", { pnu: "1111018600102130013", address: "서울특별시 종로구 신영동 213-13", jimok: "대" });
  const b = await post(ctx, "/api/admin/assets/buildings", { register_id: "E2E-JOINT", name: "공유시험빌라", household_count: 1, dwelling_count: 1, parcel_ids: [lot.id] });
  const unit = await post(ctx, `/api/admin/assets/buildings/${b.id}/units`, { dong: "나", ho: "201" });
  for (const n of ["공유갑", "공유을", "공유병"]) {
    const o = await post(ctx, "/api/admin/people/owners", { kind: "PRIVATE", display_name: n });
    await post(ctx, "/api/admin/people/ownerships", { owner_id: o.id, asset_type: "UNIT", asset_id: unit.id, verified: false });
  }

  const page = await ctx.newPage();
  await page.goto("/admin/units");
  await search(page, "호 검색", "공유시험빌라");
  const row = page.getByRole("row", { name: /공유시험빌라/ });
  await expect(row).toContainText("공유자 3명 — 공유자마다 동의를 따로 입력합니다");
  const line = row.getByTestId(/^unit-result-/);
  await expect(line).toContainText("공유자 3명 중 0명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인");

  const agree = async (masked: string, expected: string) => {
    const saved = page.waitForResponse((r) => /\/api\/admin\/consents\/owners\/[^/?]+$/.test(new URL(r.url()).pathname) && r.request().method() === "PUT");
    await row.getByRole("combobox", { name: `${masked} 동의` }).click();
    await page.getByRole("option", { name: "동의", exact: true }).click();
    expect((await saved).status()).toBe(200);
    await expect(line).toContainText(expected, { timeout: 15_000 });
  };
  await agree("공*갑", "공유자 3명 중 1명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인");
  await agree("공*을", "공유자 3명 중 2명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인"); // 2/3 < 3/4
  await shoot(page, "admin-owner-consent-joint");
  await agree("공*병", "공유자 3명 중 3명 동의 · 대표 기준 4분의 3 이상 충족 → 동의");

  // the server agrees: the 호's 건물 unit is 동의. (0013) their 대지 carries the building: no 토지 unit
  const res = (await (await ctx.request.get("/api/admin/assets/units?q=공유시험빌라")).json()) as { items: { consent: { result: string; owner_count: number } | null }[] };
  expect(res.items[0]!.consent).toMatchObject({ result: "AGREE", owner_count: 3 });
  const gap = await ownerUnits(ctx, "공유갑");
  expect(gap.units.map((u) => `${u.population}:${u.result}`).sort().join(",")).toBe("BUILDING:AGREE");
  await ctx.close();
});

test("(0014) a PUBLIC owner (재산관리청) on a building-less 대: counted by default, excluded with the policy option, counted again when it is turned off", async ({ browser }) => {
  const ctx = await contextFor(browser, SUPER);
  const lot = await post(ctx, "/api/admin/assets/parcels", { pnu: "1111018600102130014", address: "서울특별시 종로구 신영동 213-14", jimok: "대" });
  const seoul = await post(ctx, "/api/admin/people/owners", { kind: "PUBLIC", agency_id: "E2E-SEOUL", display_name: "e2e 서울특별시" });
  await post(ctx, "/api/admin/people/ownerships", { owner_id: seoul.id, asset_type: "LAND", asset_id: lot.id, verified: true });
  const landOwners = async () => {
    const r = (await (await ctx.request.get("/api/admin/consents?population=LAND&page_size=200")).json()) as { items: { members: { owner_id: string }[] }[] };
    return r.items.flatMap((u) => u.members.map((m) => m.owner_id));
  };
  const policy = async (exclude: boolean) => {
    // synthetic TEST values; approving (SUPER_ADMIN) rebuilds and recalculates
    const r = await ctx.request.put("/api/admin/policies", {
      headers: await csrf(ctx),
      data: { target_ratio: "3/4", target_op: "GTE", joint_rep_threshold: "3/4", area_requirement_applies: false,
        law_refs: ["e2e 시험용"], approved: true, change_reason: "e2e", exclude_public_owners: exclude },
    });
    expect(r.status(), await r.text()).toBe(201);
  };

  // default (statute): the 재산관리청 is one 토지 unit
  expect(await landOwners()).toContain(seoul.id);
  await policy(true);
  expect(await landOwners()).not.toContain(seoul.id);
  const snap = (await (await ctx.request.get("/api/admin/dashboard")).json()) as { latest_snapshot: { land_rate: { excluded_public_units: number } } };
  expect(snap.latest_snapshot.land_rate.excluded_public_units).toBe(1);
  const page = await ctx.newPage();
  await page.goto("/admin/units?tab=land");
  await search(page, "필지 검색", "213-14");
  const row = page.getByRole("row", { name: /신영동 213-14/ });
  await expect(row.getByTestId("public-excluded-badge")).toHaveText("산정 제외(공공)");
  await page.goto("/admin");
  await expect(page.getByTestId("rate-public-excluded-LAND")).toContainText("1");
  await shoot(page, "admin-dashboard-public-excluded");
  // turning the option off restores the statute reading
  await policy(false);
  expect(await landOwners()).toContain(seoul.id);
  await page.goto("/admin/units?tab=land");
  await search(page, "필지 검색", "213-14");
  await expect(page.getByRole("row", { name: /신영동 213-14/ }).getByTestId("public-excluded-badge")).toHaveCount(0);
  await ctx.close();
});
