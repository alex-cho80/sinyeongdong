import { expect, test, type BrowserContext, type Page } from "@playwright/test";
import { PNG } from "pngjs";
import { READ_ONLY, SUPER, csrf, seeder, sessions, waitForEmptyPublicSummary } from "./helpers";

/**
 * 정비구역 지도 on the real stack with SYNTHETIC data: the e2e-seeder creates a district and a 3x3
 * parcel grid (no geometry) with owners in different consent states; the spec then imports a boundary
 * and the polygons through the real GIS endpoints (EPSG:4326, near Seoul).
 *
 * Grid cell k = 3*j + i at lon X0 + i*S, lat Y0 + j*S. Seeded statuses:
 *   0 ALL_AGREE  1 ALL_DISAGREE  2 ALL_PENDING  3 ALL_UNKNOWN  4 ALL_AGREE (two units)
 *   5 ALL_UNKNOWN  6 ALL_UNKNOWN  7 MIXED  8 NONE  (column i=2 is only half inside the boundary)
 * plus ONE shared building (owner 지도소유자 S, UNKNOWN) standing on parcels 3 and 6.
 *
 * Map-render tests need WebGL (headless Chromium + SwiftShader, see playwright.config.ts); when the
 * container has none they are SKIPPED with a message (never silently passed).
 */
const contextFor = sessions();
const X0 = 126.97;
const Y0 = 37.57;
const S = 0.001;
const pnu = (k: number) => `99998000000000${String(k).padStart(5, "0")}`;
const addr = (k: number) => `서울 종로구 신영동 지도시험 ${k}`;
const cell = (i: number, j: number) => {
  const x = X0 + i * S;
  const y = Y0 + j * S;
  return [[[x, y], [x + S, y], [x + S, y + S], [x, y + S], [x, y]]];
};

test.describe.configure({ mode: "serial" });

test.beforeAll(async () => {
  await seeder("clear");
  await seeder("seed"); // role users (+ an unrelated parcel without geometry)
});
test.afterAll(async () => {
  await seeder("clear");
  await waitForEmptyPublicSummary(); // so the next spec (public) does not read a cached non-empty summary
});

async function webgl(page: Page): Promise<boolean> {
  return page.evaluate(() => {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  });
}

async function openMap(ctx: BrowserContext) {
  const page = await ctx.newPage();
  await page.goto("/admin/map");
  await expect(page.getByRole("heading", { name: "정비구역 지도", level: 1 })).toBeVisible();
  return page;
}

async function mapPage(ctx: BrowserContext): Promise<Page> {
  const page = await openMap(ctx);
  test.skip(!(await webgl(page)), "headless Chromium in this container has no WebGL: map render tests skipped");
  await expect(page.getByTestId("map-canvas")).toHaveAttribute("data-ready", "true");
  await page.waitForFunction(() => !!window.__gisTest?.ready);
  return page;
}

/**
 * Projected screen position of a parcel centre (client coordinates), from the E2E-only hook.
 *
 * The page may have scrolled (opening a Select focuses an option, and the browser scrolls it into
 * view when that happens before the popup is positioned — seen in ~1 of 3 runs), which can put the
 * point under the sticky app header: a screenshot then samples the header, not the map. So the
 * canvas is first brought fully into view (instantly), the camera must have stopped moving (a search
 * flies to the parcel), and the point must be visible on the canvas below the header before anyone
 * reads pixels there (a point outside the canvas would sample unrelated page content).
 */
async function at(page: Page, k: number) {
  const canvas = page.getByTestId("map-canvas");
  await canvas.evaluate((el) => el.scrollIntoView({ block: "center", behavior: "instant" }));
  // a search flies the camera (flyTo): wait until the projection is stable across two frames
  const proj = () => page.evaluate((v) => window.__gisTest?.project(v) ?? null, pnu(k));
  await expect
    .poll(async () => {
      const a = await proj();
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
      const b = await proj();
      return !!a && !!b && Math.abs(a.x - b.x) < 0.5 && Math.abs(a.y - b.y) < 0.5;
    }, { message: `parcel ${k} projection settles` })
    .toBe(true);
  const p = await proj();
  expect(p, `parcel ${k} projected`).not.toBeNull();
  const box = (await canvas.boundingBox())!;
  const header = (await page.locator("header").first().boundingBox())!;
  const vh = page.viewportSize()!.height;
  expect(p!.x > box.x && p!.x < box.x + box.width, `parcel ${k} inside the canvas horizontally`).toBe(true);
  expect(p!.y > Math.max(box.y, header.y + header.height) && p!.y < Math.min(box.y + box.height, vh), `parcel ${k} visible (not under the header)`).toBe(true);
  return p!;
}

async function pixels(page: Page, x: number, y: number, r = 0): Promise<number[][]> {
  const png = PNG.sync.read(await page.screenshot());
  const out: number[][] = [];
  for (let dy = -r; dy <= r; dy++)
    for (let dx = -r; dx <= r; dx++) {
      const i = (Math.round(y + dy) * png.width + Math.round(x + dx)) * 4;
      out.push([png.data[i]!, png.data[i + 1]!, png.data[i + 2]!]);
    }
  return out;
}

const near = (a: number[], b: number[], tol = 18) => a.every((v, i) => Math.abs(v - b[i]!) <= tol);
/** a status fill: colour at 0.6 opacity over the background (#F1F5F9) */
const blend = (hex: string) => [1, 3, 5].map((i, n) => Math.round(0.6 * parseInt(hex.slice(i, i + 2), 16) + 0.4 * [241, 245, 249][n]!));
const lum = (p: number[]) => 0.3 * p[0]! + 0.59 * p[1]! + 0.11 * p[2]!;

const legendCount = async (page: Page, key: string) => Number(await page.getByTestId(`legend-count-${key}`).innerText());
const searchBox = (page: Page) => page.getByRole("searchbox", { name: "지번 또는 PNU 검색" });

test("map page shows the unavailable notice on a DB without boundary", async ({ browser }) => {
  const ctx = await contextFor(browser, SUPER);
  const page = await openMap(ctx);
  await expect(page.getByText("정비구역 경계 미확보 — 공식 경계 파일을 등록하세요")).toBeVisible();
  await expect(page.getByRole("link", { name: /경계 파일 업로드/ })).toHaveAttribute("href", "/admin/public-data");
  await expect(page.getByTestId("map-canvas")).toHaveCount(0);
  await expect(page.getByRole("application", { name: "정비구역 필지 지도" })).toHaveCount(0);
  await ctx.close();
});

test.describe("with an imported boundary", () => {
  test.beforeAll(async ({ browser }) => {
    await seeder("seed-gis");
    const ctx = await contextFor(browser, SUPER);
    const headers = await csrf(ctx);
    // boundary: x from X0 to X0+2.5S -> the third column is only half inside (partial)
    const b = await ctx.request.post("/api/admin/gis/boundary", {
      headers,
      data: {
        geojson: { type: "Polygon", coordinates: [[[X0, Y0], [X0 + 2.5 * S, Y0], [X0 + 2.5 * S, Y0 + 3 * S], [X0, Y0 + 3 * S], [X0, Y0]]] },
        source_doc: "E2E 합성 고시", version: "e2e-v1", declared_epsg: 4326,
      },
    });
    expect(b.status(), await b.text()).toBe(201);
    const features = Array.from({ length: 9 }, (_, k) => ({
      type: "Feature", properties: { pnu: pnu(k) }, geometry: { type: "Polygon", coordinates: cell(k % 3, Math.floor(k / 3)) },
    }));
    const p = await ctx.request.post("/api/admin/gis/parcels-geojson", { headers, data: { geojson: { type: "FeatureCollection", features }, declared_epsg: 4326 } });
    expect(p.status(), await p.text()).toBe(200);
    await ctx.close();
  });

  test("the map canvas renders and the legend is visible", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    const page = await mapPage(ctx);
    const legend = page.getByRole("region", { name: "범례" });
    await expect(legend).toBeVisible();
    for (const t of ["전체 동의", "전체 비동의", "전체 보류", "전체 미확인", "혼합 상태", "산정 제외", "연결된 동의 대상 없음", "일부만 편입"])
      await expect(legend.getByText(t, { exact: true })).toBeVisible();
    await expect(page.getByTestId("legend-count-ALL_AGREE")).toHaveText("2");
    await expect(page.getByTestId("legend-count-ALL_DISAGREE")).toHaveText("1");
    await expect(page.getByTestId("legend-count-ALL_PENDING")).toHaveText("1");
    await expect(page.getByTestId("legend-count-ALL_UNKNOWN")).toHaveText("3");
    await expect(page.getByTestId("legend-count-MIXED")).toHaveText("1");
    await expect(page.getByTestId("legend-count-NONE")).toHaveText("1");
    await expect(page.getByTestId("legend-count-partial")).toHaveText("3");
    await expect(page.getByText("필지가 많아 일부만 표시됩니다")).toHaveCount(0);

    // real pixels, not just DOM: an ALL_AGREE parcel is green-ish, an ALL_DISAGREE one red-ish
    // (the fill is a theme colour at 0.6 opacity), MIXED is a stripe pattern of dark and light bands
    const green = blend("#16A34A");
    const red = blend("#DC2626");
    await expect
      .poll(async () => {
        const q = await at(page, 0);
        return near((await pixels(page, q.x, q.y))[0]!, green);
      }, { timeout: 20_000 })
      .toBe(true);
    const r = await at(page, 1);
    expect(near((await pixels(page, r.x, r.y))[0]!, red)).toBe(true);
    const m = await at(page, 7);
    await expect
      .poll(async () => {
        const px = await pixels(page, m.x, m.y, 6);
        const dark = px.filter((p) => lum(p) < 130).length;
        const light = px.filter((p) => lum(p) > 235).length;
        const anyStatus = px.some((p) => [green, red, blend("#D97706"), blend("#6B7280")].some((c) => near(p, c, 10)));
        return dark > 5 && light > 5 && !anyStatus;
      })
      .toBe(true);
    await ctx.close();
  });

  test("click a parcel on the canvas opens the panel", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    const page = await mapPage(ctx);
    const p = await at(page, 0);
    await page.mouse.click(p.x, p.y);
    const panel = page.getByRole("complementary", { name: "필지 상세" });
    await expect(panel.getByText(addr(0), { exact: true })).toBeVisible();
    await expect(panel.getByText("지도소유자 0-0")).toBeVisible();
    await expect(panel.getByTestId("panel-status")).toContainText("전체 동의");
    await page.getByRole("button", { name: "필지 상세 닫기" }).click();
    await expect(panel).toHaveCount(0);
    await expect(page.getByRole("application", { name: "정비구역 필지 지도" })).toBeFocused();
    await ctx.close();
  });

  test("changing intent in the panel updates the parcel status (map data, legend, list)", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    const page = await mapPage(ctx);
    const agree0 = await legendCount(page, "ALL_AGREE");
    const unknown0 = await legendCount(page, "ALL_UNKNOWN");

    await searchBox(page).fill(addr(5));
    await searchBox(page).press("Enter");
    const panel = page.getByRole("complementary", { name: "필지 상세" });
    await expect(panel.getByTestId("panel-status")).toContainText("전체 미확인");
    expect(await page.evaluate((v) => window.__gisTest?.status(v), pnu(5))).toBe("ALL_UNKNOWN");

    const put = page.waitForResponse((r) => /\/api\/admin\/consents\/owners\/[^/]+$/.test(new URL(r.url()).pathname) && r.request().method() === "PUT");
    await panel.getByRole("combobox", { name: "지도소유자 5-0 동의 상태" }).click();
    await page.getByRole("option", { name: "동의", exact: true }).click();
    const res = await put;
    expect(res.status()).toBe(200);
    const sent = JSON.parse(res.request().postData()!) as { intent: string; version: number };
    expect(sent.intent).toBe("AGREE");
    expect(Number.isInteger(sent.version)).toBe(true);

    await expect(panel.getByTestId("panel-status")).toContainText("전체 동의");
    await expect.poll(() => page.evaluate((v) => window.__gisTest?.status(v), pnu(5))).toBe("ALL_AGREE");
    await expect(page.getByTestId("legend-count-ALL_AGREE")).toHaveText(String(agree0 + 1));
    await expect(page.getByTestId("legend-count-ALL_UNKNOWN")).toHaveText(String(unknown0 - 1));

    // the list view (also the table fallback) agrees
    await page.getByRole("button", { name: "목록으로 보기" }).click();
    await expect(page.getByRole("row", { name: new RegExp(addr(5)) }).getByTestId("row-status")).toHaveText("전체 동의");
    await ctx.close();
  });

  test("one unit differing makes the parcel MIXED (never a single colour)", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    const page = await mapPage(ctx);
    const mixed0 = await legendCount(page, "MIXED");
    await searchBox(page).fill(pnu(4));
    await searchBox(page).press("Enter");
    const panel = page.getByRole("complementary", { name: "필지 상세" });
    await expect(panel.getByTestId("panel-status")).toContainText("전체 동의");
    await panel.getByRole("combobox", { name: "지도소유자 4-1 동의 상태" }).click();
    await page.getByRole("option", { name: "비동의", exact: true }).click();
    await expect(panel.getByTestId("panel-status")).toContainText("혼합 상태");
    await expect.poll(() => page.evaluate((v) => window.__gisTest?.status(v), pnu(4))).toBe("MIXED");
    await expect(page.getByTestId("legend-count-MIXED")).toHaveText(String(mixed0 + 1));
    const p = await at(page, 4);
    await expect
      .poll(async () => {
        const px = await pixels(page, p.x, p.y, 6);
        return px.filter((q) => lum(q) < 130).length > 5 && px.filter((q) => lum(q) > 235).length > 5;
      })
      .toBe(true);
    await ctx.close();
  });

  test("editing a shared building's owner recolours BOTH parcels without pressing 지도 새로고침", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    const page = await mapPage(ctx);
    const before = {
      agree: await legendCount(page, "ALL_AGREE"),
      unknown: await legendCount(page, "ALL_UNKNOWN"),
      mixed: await legendCount(page, "MIXED"),
    };
    expect(await page.evaluate((v) => window.__gisTest?.status(v), pnu(3))).toBe("ALL_UNKNOWN");
    expect(await page.evaluate((v) => window.__gisTest?.status(v), pnu(6))).toBe("ALL_UNKNOWN");

    await searchBox(page).fill(pnu(6));
    await searchBox(page).press("Enter");
    const panel = page.getByRole("complementary", { name: "필지 상세" });
    await expect(panel.getByText(addr(6), { exact: true })).toBeVisible();
    const put = page.waitForResponse((r) => /\/api\/admin\/consents\/owners\/[^/]+$/.test(new URL(r.url()).pathname) && r.request().method() === "PUT");
    await panel.getByRole("combobox", { name: "지도소유자 S 동의 상태" }).click();
    await page.getByRole("option", { name: "동의", exact: true }).click();
    expect((await put).status()).toBe(200);

    // parcel 6 (only the shared owner) -> ALL_AGREE; parcel 3 (own land owner UNKNOWN + shared owner AGREE) -> MIXED
    await expect.poll(() => page.evaluate((v) => window.__gisTest?.status(v), pnu(6))).toBe("ALL_AGREE");
    await expect.poll(() => page.evaluate((v) => window.__gisTest?.status(v), pnu(3))).toBe("MIXED");
    await expect(page.getByTestId("legend-count-ALL_AGREE")).toHaveText(String(before.agree + 1));
    await expect(page.getByTestId("legend-count-MIXED")).toHaveText(String(before.mixed + 1));
    await expect(page.getByTestId("legend-count-ALL_UNKNOWN")).toHaveText(String(before.unknown - 2));
    const green = blend("#16A34A");
    await expect
      .poll(async () => {
        const q = await at(page, 6);
        return near((await pixels(page, q.x, q.y))[0]!, green);
      })
      .toBe(true);
    // the map is centred on parcel 6; parcel 3 (south of it) can lie outside the canvas: centre on it first
    await searchBox(page).fill(pnu(3));
    await searchBox(page).press("Enter");
    await expect(panel.getByText(addr(3), { exact: true })).toBeVisible();
    const q3 = await at(page, 3);
    await expect
      .poll(async () => {
        const px = await pixels(page, q3.x, q3.y, 6);
        return px.filter((q) => lum(q) < 130).length > 5 && px.filter((q) => lum(q) > 235).length > 5;
      })
      .toBe(true);
    await ctx.close();
  });

  test("selecting another parcel mid-save still recolours both parcels of the shared building", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    const page = await mapPage(ctx);
    // simulate a slow save so the panel is certainly gone before the PUT answers (latency, not an assertion wait)
    await page.route(/\/api\/admin\/consents\/owners\/[^/]+$/, async (route) => {
      if (route.request().method() === "PUT") await new Promise((r) => setTimeout(r, 1200));
      await route.continue();
    });
    const before = { unknown: await legendCount(page, "ALL_UNKNOWN"), mixed: await legendCount(page, "MIXED") };
    expect(await page.evaluate((v) => window.__gisTest?.status(v), pnu(6))).toBe("ALL_AGREE"); // from the previous test
    await searchBox(page).fill(pnu(6));
    await searchBox(page).press("Enter");
    const panel = page.getByRole("complementary", { name: "필지 상세" });
    await expect(panel.getByText(addr(6), { exact: true })).toBeVisible();
    const put = page.waitForResponse((r) => /\/api\/admin\/consents\/owners\/[^/]+$/.test(new URL(r.url()).pathname) && r.request().method() === "PUT");
    await panel.getByRole("combobox", { name: "지도소유자 S 동의 상태" }).click();
    await page.getByRole("option", { name: "미확인", exact: true }).click();
    // immediately open another parcel: the first panel (and its hook instance) unmounts mid-save
    await searchBox(page).fill(pnu(0));
    await searchBox(page).press("Enter");
    await expect(panel.getByText(addr(0), { exact: true })).toBeVisible();
    expect((await put).status()).toBe(200);
    await expect.poll(() => page.evaluate((v) => window.__gisTest?.status(v), pnu(6))).toBe("ALL_UNKNOWN");
    await expect.poll(() => page.evaluate((v) => window.__gisTest?.status(v), pnu(3))).toBe("ALL_UNKNOWN");
    await expect(page.getByTestId("legend-count-ALL_UNKNOWN")).toHaveText(String(before.unknown + 2));
    await expect(page.getByTestId("legend-count-MIXED")).toHaveText(String(before.mixed - 1));
    await ctx.close();
  });

  test("READ_ONLY sees the panel but cannot edit", async ({ browser }) => {
    const ctx = await contextFor(browser, READ_ONLY);
    const page = await mapPage(ctx);
    await searchBox(page).fill(addr(0));
    await searchBox(page).press("Enter");
    const panel = page.getByRole("complementary", { name: "필지 상세" });
    await expect(panel.getByText("지도소유자 0-0")).toBeVisible();
    await expect(panel.getByRole("combobox", { name: "지도소유자 0-0 동의 상태" })).toBeDisabled();
    await expect(panel.getByText(/열람 전용/)).toBeVisible();
    await ctx.close();
  });

  test("no match search shows a message; status filter and list view work", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    const page = await mapPage(ctx);
    await searchBox(page).fill("없는 주소 12345");
    await searchBox(page).press("Enter");
    await expect(page.getByText("일치하는 필지가 없습니다")).toBeVisible();
    await page.getByRole("button", { name: "목록으로 보기" }).click();
    const table = page.getByRole("table", { name: "필지 목록" });
    await expect(table.getByRole("row")).toHaveCount(10); // header + 9 parcels
    await page.getByRole("checkbox", { name: /연결된 동의 대상 없음/ }).uncheck();
    await expect(table.getByRole("row")).toHaveCount(9); // the one NONE parcel hidden
    await ctx.close();
  });

  test("zero external network requests while on the map page", async ({ browser }) => {
    const ctx = await contextFor(browser, SUPER);
    // every request is routed: anything that is not the app origin, blob: or data: is RECORDED and
    // ABORTED, so a leak both fails this test and could not have reached the network
    const leaked: string[] = [];
    const seen: string[] = [];
    const workers: string[] = [];
    await ctx.route("**/*", async (route) => {
      const url = route.request().url();
      seen.push(url);
      const u = new URL(url);
      if (["data:", "blob:", "about:"].includes(u.protocol) || u.host === new URL(process.env.E2E_BASE_URL ?? "http://localhost:3000").host) return route.continue();
      leaked.push(url);
      return route.abort();
    });
    ctx.on("serviceworker", (w) => workers.push(w.url()));
    ctx.on("page", (pg) => pg.on("worker", (w) => workers.push(w.url())));
    const page = await mapPage(ctx);

    const p = await at(page, 2);
    await page.mouse.move(p.x, p.y);
    await page.mouse.click(p.x, p.y);
    await expect(page.getByRole("complementary", { name: "필지 상세" }).getByText(addr(2), { exact: true })).toBeVisible();
    await page.getByRole("button", { name: "확대" }).click();
    await expect(page.getByTestId("map-canvas")).toHaveAttribute("data-ready", "true");
    expect(seen.length).toBeGreaterThan(0);
    expect(leaked, `external requests: ${leaked.join(", ")}`).toEqual([]);
    // any worker (MapLibre's is a blob: URL) must also be same-origin/blob:
    expect(workers.filter((w) => !w.startsWith("blob:") && new URL(w).host !== new URL(page.url()).host)).toEqual([]);
    await ctx.close();
  });
});
