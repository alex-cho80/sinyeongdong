/**
 * (item U) 소유자 명부 가져오기 on the real stack: a provisional (임시) owner with a recorded 동의 is
 * matched by a synthetic roster row, renamed IN PLACE on approve (same owner id, consent kept),
 * and the rollback makes it provisional again with its old name. Synthetic names only.
 */
import { expect, test } from "@playwright/test";
import { ADMIN_ROLE, csrf, sessions, useSeededDatabase } from "./helpers";

const contextFor = sessions();
useSeededDatabase(test);

const ROSTER =
  ["소유자명,소유자 종류,건물,동,호,소유 정보 검증,주소 메모", "가상명부 확정,개인,테스트빌라,가,105호,예,예시", "가상명부 없음,개인,테스트빌라,가,999,아니오,예시"].join(
    "\n",
  ) + "\n";

interface OwnerOut {
  id: string;
  display_name: string;
  is_provisional: boolean;
}

test("roster row renames the provisional owner, keeps its consent, and rolls back", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const headers = await csrf(ctx);
  const found = (await (await ctx.request.get("/api/admin/assets/buildings?q=E2E-CONSENT-1")).json()) as { items: { id: string }[] };
  const buildingId = found.items[0]!.id;
  const unit = (await (await ctx.request.post(`/api/admin/assets/buildings/${buildingId}/units`, { headers, data: { dong: "가", ho: "105" } })).json()) as { id: string };
  const prov = await ctx.request.post(`/api/admin/assets/units/${unit.id}/provisional-owner`, { headers });
  expect(prov.status()).toBe(201);
  const { owner_id: ownerId, display_name: provName } = (await prov.json()) as { owner_id: string; display_name: string };
  expect(provName).toContain("소유자(미확인)");
  const c0 = ((await (await ctx.request.get(`/api/admin/consents/owners/${ownerId}`)).json()) as { consent: { version: number } }).consent;
  const put = await ctx.request.put(`/api/admin/consents/owners/${ownerId}`, { headers, data: { intent: "AGREE", version: c0.version } });
  expect(put.status()).toBe(200);
  const agreed = ((await (await ctx.request.get(`/api/admin/consents/owners/${ownerId}`)).json()) as { consent: { version: number; intent: string } }).consent;

  const page = await ctx.newPage();
  await page.goto("/admin/imports?kind=owner_roster");
  await expect(page.getByRole("tab", { name: "소유자 명부" })).toHaveAttribute("aria-selected", "true");
  await page.getByLabel("파일 선택 (.xlsx 또는 .csv)").setInputFiles({ name: "명부.csv", mimeType: "text/csv", buffer: Buffer.from(ROSTER) });
  await page.getByRole("button", { name: "미리보기 만들기" }).click();

  const counts = page.getByTestId("roster-status-counts");
  await expect(counts).toContainText("호 일치 1");
  await expect(counts).toContainText("찾지 못함 1");
  await expect(page.getByTestId("roster-plan")).toContainText("임시 소유자 이름 확정 1명");
  await expect(page.getByTestId("roster-row-2")).toContainText("이름 확정(임시 소유자)");
  await expect(page.getByTestId("roster-row-2")).toContainText("동의 기록 유지");
  await page.getByRole("tab", { name: /확인 필요/ }).click();
  await expect(page.getByTestId("roster-row-3")).toContainText("일치하는 자산이 없습니다");
  await expect(page.getByTestId("roster-row-2")).toBeHidden();
  await expect(page.getByRole("link", { name: "확인 필요·오류 행 CSV 받기" })).toHaveAttribute("href", /errors\.csv$/);

  await page.getByRole("button", { name: "승인…" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByTestId("roster-confirm-text")).toHaveText("임시 소유자 1명의 이름이 확정되고 동의 기록은 유지됩니다 · 새 소유자 0명 · 기존 소유자 사용 0명");
  await expect(dialog).toContainText("확인 필요·오류 1행은 건너뜁니다.");
  await expect(dialog.getByRole("button", { name: "취소" })).toBeFocused();
  await dialog.getByRole("button", { name: "승인 확인" }).click();
  await expect(page.getByTestId("roster-applied")).toContainText("임시 소유자 이름 확정 1명(동의 기록 유지)");

  // same owner id, renamed, no longer provisional; the recorded 동의 is untouched
  const after = (await (await ctx.request.get(`/api/admin/people/owners/${ownerId}`)).json()) as OwnerOut;
  expect(after).toMatchObject({ id: ownerId, display_name: "가상명부 확정", is_provisional: false });
  const kept = ((await (await ctx.request.get(`/api/admin/consents/owners/${ownerId}`)).json()) as { consent: { version: number; intent: string } }).consent;
  expect(kept).toMatchObject({ intent: "AGREE", version: agreed.version });

  // rollback: the owner is provisional again with its old name; the consent is still there
  await page.getByRole("button", { name: "되돌리기" }).click();
  const rb = page.getByRole("alertdialog");
  await expect(rb).toContainText("원래 임시 이름으로 돌아가고");
  await rb.getByRole("button", { name: "되돌리기 확인" }).click();
  await expect(page.getByTestId("import-result")).toContainText("되돌렸습니다");
  const back = (await (await ctx.request.get(`/api/admin/people/owners/${ownerId}`)).json()) as OwnerOut;
  expect(back).toMatchObject({ id: ownerId, display_name: provName, is_provisional: true });
  const still = ((await (await ctx.request.get(`/api/admin/consents/owners/${ownerId}`)).json()) as { consent: { intent: string } }).consent;
  expect(still.intent).toBe("AGREE");
  await ctx.close();
});
