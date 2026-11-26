import { expect, test, type Page, type Response } from "@playwright/test";
import { ADMIN_ROLE, READ_ONLY, SUPER, csrf, sessions, useSeededDatabase } from "./helpers";

/**
 * 공공데이터 연계 + 종합 대시보드 against the real stack. Only SYNTHETIC data: a MOCK connection (no key)
 * and a made-up API key string for the key-handling checks. No outbound provider call is made: the
 * fake-key connection is never tested or synced.
 */
const FAKE_KEY = "TEST-KEY-1234567890";
const contextFor = sessions();
useSeededDatabase(test);

const isConnectionsPost = (r: Response) => new URL(r.url()).pathname === "/api/admin/connections" && r.request().method() === "POST";

async function openPublicData(page: Page) {
  await page.goto("/admin/public-data");
  await expect(page.getByRole("heading", { name: "공공데이터 연계", level: 1 })).toBeVisible();
  await expect(page.getByRole("region", { name: /주소 API/ })).toBeVisible();
}

test("SUPER_ADMIN adds a MOCK connection, tests, syncs and sees the log and 가상 데이터 on the dashboard", async ({ browser }) => {
  test.setTimeout(120_000);
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();
  await openPublicData(page);

  const created = page.waitForResponse(isConnectionsPost);
  await page.getByRole("button", { name: "시험용(MOCK) 연결 추가" }).click();
  expect((await created).status()).toBe(201);
  const mock = page.getByRole("region", { name: /시험용\(MOCK\)/ });
  await expect(mock.getByText("가상 데이터", { exact: true })).toBeVisible();
  await expect(mock.getByText(/주민 화면에는 '시험 데이터'로 표시/)).toBeVisible();

  await mock.getByRole("button", { name: "연결 테스트" }).click();
  await expect(mock.getByTestId("test-result")).toContainText("연결에 성공했습니다");

  await mock.getByRole("button", { name: "데이터 동기화" }).click();
  await expect(mock.getByTestId("sync-result")).toContainText("동기화를 마쳤습니다");

  await mock.getByRole("button", { name: "로그" }).click();
  const logs = mock.getByRole("table", { name: "동기화 로그" });
  await expect(logs.getByRole("row").nth(1)).toContainText("성공");

  // the dashboard counts rows by source and warns about the virtual data
  const dash = (await (await ctx.request.get("/api/admin/dashboard")).json()) as { counts_by_source: Record<string, number> };
  expect(dash.counts_by_source.MOCK).toBeGreaterThan(0);
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "종합 대시보드", level: 1 })).toBeVisible();
  await expect(page.getByTestId("source-counts")).toContainText("가상 데이터");
  await expect(page.getByRole("alert").filter({ hasText: "가상 데이터" })).toBeVisible();
  await expect(page.getByTestId("conn-ADDRESS")).toContainText("미연결");

  // the resident page labels it as test data
  // (the public summary is cached server-side (2 s in the e2e profile), so poll with reloads)
  await page.goto("/");
  await expect(async () => {
    await page.reload();
    await expect(page.getByRole("status", { name: "데이터 안내" })).toContainText("시험 데이터입니다 — 실제 현황이 아닙니다", { timeout: 2_000 });
  }).toPass({ timeout: 45_000 });
  await ctx.close();
});

test("a saved API key is never shown again: only the masked form, in the DOM and in every response", async ({ browser }) => {
  const ctx = await contextFor(browser, SUPER);
  const page = await ctx.newPage();

  const bodies: string[] = [];
  page.on("response", async (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/")) bodies.push(await r.text().catch(() => ""));
  });
  await openPublicData(page);

  const tile = page.getByRole("region", { name: /주소 API/ });
  await tile.getByRole("button", { name: "연결 설정" }).click();
  const key = tile.getByLabel("인증키", { exact: true });
  await expect(key).toHaveAttribute("type", "password");
  await expect(key).toHaveAttribute("autocomplete", "new-password");
  await tile.getByLabel("서비스 이름").fill("주소 검색 (시험)");
  await tile.getByRole("button", { name: /제안 주소 사용/ }).click();
  await key.fill(FAKE_KEY);

  const saved = page.waitForResponse(isConnectionsPost);
  await tile.getByRole("button", { name: "저장" }).click();
  const res = await saved;
  expect(res.status()).toBe(201);
  expect(JSON.stringify(await res.json())).not.toContain(FAKE_KEY);
  expect(JSON.parse(res.request().postData()!)).toMatchObject({ service_kind: "ADDRESS", api_key: FAKE_KEY }); // sent once, in the body

  await expect(tile.getByText("****7890")).toBeVisible();
  await expect(tile.getByText("키 저장됨")).toBeVisible();
  await expect(page.getByLabel("인증키", { exact: true })).toHaveCount(0);

  await page.reload();
  await expect(page.getByRole("region", { name: /주소 API/ }).getByText("****7890")).toBeVisible();

  // not in the page, storage, URL or any response seen by the browser (the request body is the only place)
  expect(await page.content()).not.toContain(FAKE_KEY);
  expect(page.url()).not.toContain(FAKE_KEY);
  const stored = await page.evaluate(() => JSON.stringify([Object.entries(localStorage), Object.entries(sessionStorage), document.cookie]));
  expect(stored).not.toContain(FAKE_KEY);
  expect(bodies.length).toBeGreaterThan(3);
  for (const b of bodies) expect(b).not.toContain(FAKE_KEY);

  // replacing the key opens an EMPTY field
  await page.getByRole("region", { name: /주소 API/ }).getByRole("button", { name: "연결 설정" }).click();
  await page.getByRole("region", { name: /주소 API/ }).getByRole("button", { name: "키 교체" }).click();
  await expect(page.getByLabel("인증키", { exact: true })).toHaveValue("");
  await ctx.close();
});

test("ADMIN sees test/sync controls but no key or endpoint inputs; the backend refuses key writes", async ({ browser }) => {
  const ctx = await contextFor(browser, ADMIN_ROLE);
  const page = await ctx.newPage();
  await openPublicData(page);

  const tile = page.getByRole("region", { name: /주소 API/ });
  await expect(tile.getByRole("button", { name: "연결 테스트" })).toBeVisible();
  await expect(tile.getByRole("button", { name: "연결 설정" })).toHaveCount(0);
  await expect(page.getByLabel("인증키", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel(/엔드포인트/)).toHaveCount(0);
  await expect(tile.getByText("https://business.juso.go.kr/addrlink/addrLinkApi.do")).toBeVisible(); // read-only text
  await expect(page.getByRole("button", { name: "시험용(MOCK) 연결 추가" })).toHaveCount(0);
  const mock = page.getByRole("region", { name: /시험용\(MOCK\)/ });
  await expect(mock.getByRole("button", { name: "데이터 동기화" })).toBeVisible();

  const list = (await (await ctx.request.get("/api/admin/connections")).json()) as { id: string }[];
  const put = await ctx.request.put(`/api/admin/connections/${list[0]!.id}`, { headers: await csrf(ctx), data: { api_key: "ANOTHER-FAKE-KEY-0000" } });
  expect(put.status()).toBe(403);
  await ctx.close();
});

test("READ_ONLY sees status only", async ({ browser }) => {
  const ctx = await contextFor(browser, READ_ONLY);
  const page = await ctx.newPage();
  await openPublicData(page);
  const tile = page.getByRole("region", { name: /주소 API/ });
  await expect(tile.getByTestId("status-ADDRESS")).toBeVisible();
  await expect(tile.getByRole("button", { name: "연결 테스트" })).toHaveCount(0);
  await expect(tile.getByRole("button", { name: "연결 설정" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "편입 필지 기준 동기화 실행" })).toHaveCount(0);
  await ctx.close();
});
