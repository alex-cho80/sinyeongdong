import { expect, test } from "@playwright/test";
import { SUPER, csrf, sessions, useSeededDatabase } from "./helpers";

/**
 * 구역 정보 + 공식 편입 필지 목록 가져오기 (ImportWizard) + 구역 동기화 on the real stack.
 * Synthetic PNUs only. No provider connection exists here, so the district sync cannot call out:
 * the button stays disabled with the reasons, and the backend answers `missing_connection`.
 */
const contextFor = sessions();
useSeededDatabase(test);

const CSV = ["pnu", "9999900000000010001", "9999900000000010002", "not-a-pnu"].join("\n") + "\n";

test("create a district, import a synthetic 편입 필지 CSV through the wizard, sync report, rollback", async ({ browser }) => {
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  await page.goto("/admin/public-data");
  await expect(page.getByRole("heading", { name: "공공데이터 연계", level: 1 })).toBeVisible();

  const boundary = page.getByRole("region", { name: /정비구역 경계/ });
  await expect(boundary.getByTestId("status-BOUNDARY")).toHaveText(/미확보/);
  await expect(boundary.getByRole("button", { name: "경계 파일 업로드" })).toBeDisabled(); // no district yet

  // 05 is blocked and says why
  const sync = page.getByRole("button", { name: "편입 필지 기준 동기화 실행" });
  await expect(sync).toBeDisabled();
  await expect(page.getByText(/구역 정보를 먼저 입력하세요/)).toBeVisible();

  // district: the notice fields start empty (nothing is invented)
  await boundary.getByRole("button", { name: "구역 정보 입력" }).click();
  await expect(boundary.getByLabel("지정 고시")).toHaveValue("");
  await boundary.getByLabel("구역 이름").fill("시험 정비구역");
  await boundary.getByRole("button", { name: "저장", exact: true }).click();
  await expect(boundary.getByText("시험 정비구역")).toBeVisible();
  await expect(boundary.getByText("미입력").first()).toBeVisible();

  // wizard: preview with one error row; approve blocked until 오류 행 제외
  await boundary.getByRole("button", { name: "공식 편입 필지 목록 가져오기" }).click();
  await expect(boundary.getByText(/미리보기 데이터는 7일 후 삭제됩니다/)).toBeVisible();
  await boundary.getByLabel(/목록 출처/).fill("e2e 시험 목록 (자체 작성)");
  await boundary.getByLabel("파일 선택 (.xlsx 또는 .csv)").setInputFiles({ name: "편입필지.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) });
  await boundary.getByRole("button", { name: "미리보기 만들기" }).click();

  const summary = boundary.getByTestId("import-summary");
  await expect(summary).toContainText("전체 행 3");
  await expect(summary).toContainText("유효 2");
  await expect(summary).toContainText("오류 행 1");
  await expect(boundary.getByRole("table", { name: "오류 목록" }).getByRole("row")).toHaveCount(2);
  await expect(boundary.getByRole("link", { name: "오류 CSV 받기" })).toHaveAttribute("href", /\/api\/admin\/imports\/.+\/errors\.csv$/);
  const approve = boundary.getByRole("button", { name: "승인", exact: true });
  await expect(approve).toBeDisabled();
  await boundary.getByRole("checkbox", { name: "오류 행 제외하고 승인" }).check();
  await expect(approve).toBeEnabled();
  await approve.click();
  await expect(boundary.getByTestId("import-result")).toContainText("적용 2");
  await expect(boundary.getByText("2필지").first()).toBeVisible();
  await expect(boundary.getByTestId("parcel-list-chip")).toHaveText("구청 미확인");
  await expect(boundary.getByTestId("parcel-list-status")).toContainText("e2e 시험 목록 (자체 작성)");

  // the sync stays blocked on the missing provider connections (listed one by one)
  await expect(sync).toBeDisabled();
  for (const k of ["주소 API", "건축물대장 조회", "토지대장"]) await expect(page.getByText(new RegExp(`${k} 연결이 필요합니다`))).toBeVisible();

  // what the backend itself answers when called anyway
  const district = ((await (await ctx.request.get("/api/admin/districts")).json()) as { id: string }[])[0]!;
  const res = await ctx.request.post(`/api/admin/connections/sync-district/${district.id}`, { headers: await csrf(ctx) });
  expect(res.status()).toBe(200);
  const report = (await res.json()) as { status: string; targets: number; missing_connection: string[] };
  expect(report.targets).toBe(2);
  expect([...report.missing_connection].sort()).toEqual(["ADDRESS", "BUILDING_REGISTER", "LAND_REGISTER"]);

  // rollback removes the imported 편입 필지 again
  await boundary.getByRole("button", { name: "되돌리기" }).click();
  const confirm = page.getByRole("alertdialog");
  await expect(confirm).toContainText("가져온 2건을 삭제합니다");
  await expect(confirm.getByRole("button", { name: "취소" })).toBeFocused();
  await confirm.getByRole("button", { name: "취소" }).click(); // cancelling removes nothing
  const stillThere = (await (await ctx.request.get(`/api/admin/gis/status?district_id=${district.id}`)).json()) as { official_parcels: number };
  expect(stillThere.official_parcels).toBe(2);
  await boundary.getByRole("button", { name: "되돌리기" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "되돌리기 확인" }).click();
  await expect(boundary.getByTestId("import-result")).toContainText("되돌렸습니다");
  const status = (await (await ctx.request.get(`/api/admin/gis/status?district_id=${district.id}`)).json()) as { official_parcels: number };
  expect(status.official_parcels).toBe(0);
  await ctx.close();
});
