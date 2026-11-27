/**
 * (C) Per-세대 consent entry on the real stack: a 호 without an owner shows '소유자 미지정' with the
 * consent select disabled; 소유자 지정 (new owner, typed name, 미검증) creates the UNIT ownership,
 * the select becomes usable and 동의 is saved through the owner consent PUT (0012: per owner; the
 * 호's 건물 unit result is derived from its owner).
 * Starts from the seeded consent data (useSeededDatabase: clear + seed, clear afterwards); the
 * owner-less 호 is added through the admin API. Synthetic names only.
 */
import { expect, test } from "@playwright/test";
import { ADMIN_ROLE, csrf, sessions, useSeededDatabase } from "./helpers";

const contextFor = sessions();
useSeededDatabase(test);

test("assign an owner to a 호, then record 동의 for it", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const headers = await csrf(ctx);
  const found = (await (await ctx.request.get("/api/admin/assets/buildings?q=E2E-CONSENT-1")).json()) as { items: { id: string }[] };
  const buildingId = found.items[0]!.id;
  const created = await ctx.request.post(`/api/admin/assets/buildings/${buildingId}/units`, { headers, data: { dong: "가", ho: "104" } });
  expect(created.status()).toBe(201);

  const page = await ctx.newPage();
  await page.goto("/admin/units");
  await page.getByRole("combobox", { name: "건축물 선택" }).fill("테스트빌라");
  await page.getByRole("option", { name: /테스트빌라/ }).click();

  const row = page.getByRole("row", { name: /104/ });
  await expect(row.getByText("소유자 미지정")).toBeVisible();
  // (G) ruling: the select is enabled without an owner (choosing asks to create a provisional owner)
  await expect(row.getByRole("combobox", { name: "가 104 동의 상태" })).toBeEnabled();

  await row.getByRole("button", { name: "가 104 소유자 지정" }).click();
  const dialog = page.getByRole("dialog", { name: "소유자 지정 — 가 104" });
  await dialog.getByRole("radio", { name: "새 소유자 등록" }).check();
  await dialog.getByLabel(/소유자 이름/).fill("세대시험 소유자");
  await dialog.getByRole("radio", { name: /미검증/ }).check();
  await dialog.getByRole("button", { name: "지정" }).click();
  await expect(dialog).toBeHidden();

  await expect(row.getByText("세대시험 소유자")).toBeVisible();
  const select = row.getByRole("combobox", { name: "세대시험 소유자 동의" }); // (0012) labelled by the owner
  await expect(select).toBeEnabled();
  await select.click();
  await page.getByRole("option", { name: "동의", exact: true }).click();

  await expect
    .poll(async () => {
      const units = (await (await ctx.request.get(`/api/admin/assets/buildings/${buildingId}/units?page_size=200`)).json()) as {
        items: { ho: string; consent: { result: string } | null }[];
      };
      return units.items.find((u) => u.ho === "104")?.consent?.result ?? null;
    }, { timeout: 15_000, intervals: [500, 1_000] })
    .toBe("AGREE");
  await ctx.close();
});

test("(F) without picking a building: see the 호, assign an owner, record 동의", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const headers = await csrf(ctx);
  const found = (await (await ctx.request.get("/api/admin/assets/buildings?q=E2E-CONSENT-1")).json()) as { items: { id: string }[] };
  const buildingId = found.items[0]!.id;
  const created = await ctx.request.post(`/api/admin/assets/buildings/${buildingId}/units`, { headers, data: { dong: "가", ho: "905" } });
  expect(created.status()).toBe(201);

  const page = await ctx.newPage();
  await page.goto("/admin/units");
  await expect(page.getByTestId("units-summary")).toContainText("소유자 미지정");
  await page.getByLabel("호 검색").fill("905");
  await page.getByRole("button", { name: "검색" }).click();

  const row = page.getByRole("row", { name: /905/ });
  await expect(row.getByText("소유자 미지정")).toBeVisible();
  // (G) ruling: the select is enabled without an owner (choosing asks to create a provisional owner)
  await expect(row.getByRole("combobox", { name: "가 905 동의 상태" })).toBeEnabled();
  await row.getByRole("button", { name: "가 905 소유자 지정" }).click();
  const dialog = page.getByRole("dialog", { name: "소유자 지정 — 가 905" });
  await dialog.getByRole("radio", { name: "새 소유자 등록" }).check();
  await dialog.getByLabel(/소유자 이름/).fill("전체목록소유자");
  await dialog.getByRole("radio", { name: /미검증/ }).check();
  await dialog.getByRole("button", { name: "지정" }).click();
  await expect(dialog).toBeHidden();

  await expect(row.getByText("전*****자")).toBeVisible(); // masked in the cross-building list
  const select = row.getByRole("combobox", { name: "전*****자 동의" }); // (0012) the masked owner name
  await expect(select).toBeEnabled();
  await select.click();
  await page.getByRole("option", { name: "동의", exact: true }).click();
  await expect
    .poll(async () => {
      const units = (await (await ctx.request.get("/api/admin/assets/units?q=905")).json()) as {
        items: { ho: string; consent: { result: string } | null }[];
      };
      return units.items.find((u) => u.ho === "905")?.consent?.result ?? null;
    }, { timeout: 15_000, intervals: [500, 1_000] })
    .toBe("AGREE");
  await ctx.close();
});

test("(G) 동의 on a 호 without an owner: confirm -> provisional owner badge -> consent saved", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const headers = await csrf(ctx);
  const found = (await (await ctx.request.get("/api/admin/assets/buildings?q=E2E-CONSENT-1")).json()) as { items: { id: string }[] };
  const created = await ctx.request.post(`/api/admin/assets/buildings/${found.items[0]!.id}/units`, { headers, data: { dong: "가", ho: "907" } });
  expect(created.status()).toBe(201);

  const page = await ctx.newPage();
  await page.goto("/admin/units");
  await page.getByLabel("호 검색").fill("907");
  await page.getByRole("button", { name: "검색" }).click();
  const row = page.getByRole("row", { name: /907/ });
  await expect(row.getByText("소유자 미지정")).toBeVisible();
  const select = row.getByRole("combobox", { name: "가 907 동의 상태" });
  await expect(select).toBeEnabled();
  await select.click();
  await page.getByRole("option", { name: "동의", exact: true }).click();
  const dialog = page.getByRole("alertdialog", { name: "임시 소유자를 만들고 동의를 기록할까요?" });
  await expect(dialog).toContainText("동의율은 계속 잠정입니다");
  await dialog.getByRole("button", { name: "확인" }).click();
  await expect(dialog).toBeHidden();

  await expect(row.getByText("임시 소유자", { exact: true })).toBeVisible();
  await expect(row.getByText(/가동 907호 소유자\(미확인\)/)).toBeVisible();
  await expect
    .poll(async () => {
      const units = (await (await ctx.request.get("/api/admin/assets/units?q=907")).json()) as {
        items: { ho: string; owners: { is_provisional: boolean }[]; consent: { result: string } | null }[];
      };
      const u = units.items.find((x) => x.ho === "907");
      return u ? `${u.owners[0]?.is_provisional}:${u.consent?.result ?? null}` : null;
    }, { timeout: 15_000, intervals: [500, 1_000] })
    .toBe("true:AGREE");
  await ctx.close();
});

test("지번 search: '신영동 299-17' finds the 호 of the building on that lot, '299-1' does not", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const headers = await csrf(ctx);
  const p = await ctx.request.post("/api/admin/assets/parcels", {
    headers, data: { pnu: "1111018600102990017", address: "서울특별시 종로구 신영동 299-17" },
  });
  expect(p.status(), await p.text()).toBe(201);
  const b = await ctx.request.post("/api/admin/assets/buildings", {
    headers, data: { register_id: "E2E-LOT-299-17", parcel_ids: [((await p.json()) as { id: string }).id] },
  });
  expect(b.status(), await b.text()).toBe(201);
  const bid = ((await b.json()) as { id: string }).id;
  expect((await ctx.request.post(`/api/admin/assets/buildings/${bid}/units`, { headers, data: { ho: "501" } })).status()).toBe(201);

  const page = await ctx.newPage();
  await page.goto("/admin/units");
  await page.getByLabel("호 검색").fill("신영동 299-17");
  await page.getByRole("button", { name: "검색" }).click();
  await expect(page.getByRole("row", { name: /501/ })).toBeVisible();
  await page.getByLabel("호 검색").fill("299-1");
  await page.getByRole("button", { name: "검색" }).click();
  await expect(page.getByRole("row", { name: /501/ })).toHaveCount(0);
  await ctx.close();
});
