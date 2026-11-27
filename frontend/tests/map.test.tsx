import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MapView } from "@/components/admin/MapView";
import { setCsrfToken } from "@/lib/api";
import { consentColors } from "@/lib/theme";
import { memberOf, unitOf } from "./consent-fixture";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

// ---- minimal maplibre-gl mock (jsdom has no WebGL) --------------------------------------------
const gl = vi.hoisted(() => {
  type Handler = (e: Record<string, unknown>) => void;
  const state = {
    fail: false,
    instances: [] as FakeMap[],
    rendered: [] as unknown[],
  };
  class FakeMap {
    opts: Record<string, unknown>;
    handlers: Record<string, Handler[]> = {};
    sources: Record<string, { spec: Record<string, unknown>; data: unknown }> = {};
    layers: Record<string, unknown>[] = [];
    filters: Record<string, unknown> = {};
    layout: Record<string, unknown> = {};
    images: Record<string, unknown> = {};
    setDataCalls: { id: string; data: { features: { properties: Record<string, unknown> }[] } }[] = [];
    fitBoundsCalls: unknown[][] = [];
    flyToCalls: Record<string, unknown>[] = [];
    jumpToCalls: Record<string, unknown>[] = [];
    featureStates: { id: string; state: Record<string, unknown> }[] = [];
    controls: unknown[] = [];
    zoomed: string[] = [];
    removed = false;
    constructor(opts: Record<string, unknown>) {
      if (state.fail) throw new Error("Failed to initialize WebGL");
      this.opts = opts;
      state.instances.push(this);
      setTimeout(() => this.fire("load"), 0);
    }
    on(type: string, h: Handler) {
      (this.handlers[type] ??= []).push(h);
      return this;
    }
    once(type: string, h: Handler) {
      return this.on(type, h);
    }
    off() {
      return this;
    }
    fire(type: string, e: Record<string, unknown> = {}) {
      for (const h of this.handlers[type] ?? []) h(e);
    }
    addSource(id: string, spec: Record<string, unknown>) {
      this.sources[id] = { spec, data: spec.data };
    }
    getSource(id: string) {
      return {
        setData: (data: never) => {
          this.sources[id]!.data = data;
          this.setDataCalls.push({ id, data });
        },
      };
    }
    addLayer(spec: Record<string, unknown>) {
      this.layers.push(spec);
      if (spec.filter) this.filters[spec.id as string] = spec.filter;
    }
    getLayer(id: string) {
      return this.layers.find((l) => l.id === id);
    }
    setFilter(id: string, f: unknown) {
      this.filters[id] = f;
    }
    setLayoutProperty(id: string, k: string, v: unknown) {
      this.layout[`${id}:${k}`] = v;
    }
    addImage(id: string, img: unknown) {
      this.images[id] = img;
    }
    hasImage(id: string) {
      return id in this.images;
    }
    addControl(c: unknown) {
      this.controls.push(c);
    }
    fitBounds(...a: unknown[]) {
      this.fitBoundsCalls.push(a);
    }
    flyTo(o: Record<string, unknown>) {
      this.flyToCalls.push(o);
    }
    jumpTo(o: Record<string, unknown>) {
      this.jumpToCalls.push(o);
    }
    zoomIn() {
      this.zoomed.push("in");
    }
    zoomOut() {
      this.zoomed.push("out");
    }
    getZoom() {
      return 14;
    }
    project() {
      return { x: 10, y: 20 };
    }
    queryRenderedFeatures() {
      return state.rendered;
    }
    setFeatureState(t: { id: string }, s: Record<string, unknown>) {
      this.featureStates.push({ id: t.id, state: s });
    }
    canvasAttrs: Record<string, string> = {};
    getCanvas() {
      return { style: {} as Record<string, string>, setAttribute: (k: string, v: string) => (this.canvasAttrs[k] = v) };
    }
    panBy(o: [number, number]) {
      this.panned.push(o);
    }
    panned: [number, number][] = [];
    resize() {}
    remove() {
      this.removed = true;
    }
  }
  class NavigationControl {}
  return { state, FakeMap, NavigationControl };
});
vi.mock("maplibre-gl", () => ({
  default: { Map: gl.FakeMap, NavigationControl: gl.NavigationControl },
  Map: gl.FakeMap,
  NavigationControl: gl.NavigationControl,
}));

// ---- fixtures ----------------------------------------------------------------------------------
const P1 = "1111010100100000001";
const P2 = "1111010100100000002";
const P3 = "1111010100100000003";
const square = (x: number, y: number) => ({
  type: "Polygon",
  coordinates: [
    [
      [x, y],
      [x + 0.0008, y],
      [x + 0.0008, y + 0.0008],
      [x, y + 0.0008],
      [x, y],
    ],
  ],
});
const feat = (pnu: string, address: string, status: string, partial: boolean, x: number) => ({
  type: "Feature",
  geometry: square(x, 37.57),
  properties: { pnu, address, status, partial },
});
const PARCELS = () => ({
  type: "FeatureCollection",
  features: [
    feat(P1, "서울 종로구 신영동 1-1", "ALL_AGREE", false, 126.97),
    feat(P2, "서울 종로구 신영동 2-1", "ALL_AGREE", true, 126.971),
    feat(P3, "서울 종로구 신영동 3-1", "MIXED", false, 126.972),
  ],
});
const BOUNDARY = {
  type: "Feature",
  geometry: {
    type: "MultiPolygon",
    coordinates: [
      [
        [
          [126.969, 37.569],
          [126.974, 37.569],
          [126.974, 37.572],
          [126.969, 37.572],
          [126.969, 37.569],
        ],
      ],
    ],
  },
  properties: { version: 1, version_label: "v1", source_doc: "고시" },
};
const STATUS_OK = { boundary: "AVAILABLE", boundary_version: "v1", parcels_with_geometry: 3, official_parcels: 3, spatial_matched: 3 };
const STATUS_NONE = { boundary: "UNAVAILABLE", boundary_version: null, parcels_with_geometry: 0, official_parcels: 0, spatial_matched: 0 };

type Unit = {
  voter_id: string;
  intent: string;
  document_submitted: boolean;
  document_verified: boolean;
  excluded: boolean;
  owners: string[];
  version: number;
};
const unit = (over: Partial<Unit>): Unit => ({
  voter_id: "abcdef0123456789",
  intent: "AGREE",
  document_submitted: false,
  document_verified: false,
  excluded: false,
  owners: ["소유자 A"],
  version: 3,
  ...over,
});
const detailOf = (units: Unit[], status: string, pnu = P2) => ({
  pnu,
  address: "서울 종로구 신영동 2-1",
  jimok: "대",
  area_m2: "123.40",
  has_geometry: true,
  status,
  partial: true,
  buildings: [
    {
      id: "b1",
      register_id: "R-1",
      name: "너와나빌라",
      housing_type: "MULTI_UNIT",
      housing_type_suggested: null,
      household_count: 4,
      dwelling_count: 3,
      units: [
        { dong: "가", ho: "101" },
        { dong: "가", ho: "102" },
      ],
    },
  ],
  // (0012) each flat test unit is a single-owner unit whose member's owner_id is the test voter_id
  voter_units: units.map((u) => ({ ...unitOf({ ...u, owner_display_name: u.owners[0] ?? null }, u.voter_id), owners: u.owners })),
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

interface Opts {
  role?: string;
  status?: () => Response;
  boundary?: () => Response;
  parcels?: () => Response;
  detail?: (pnu: string) => Response;
  put?: (id: string, body: Record<string, unknown>) => Response | Promise<Response>;
}

function setup(o: Opts = {}) {
  const calls: { method: string; url: string; body: Record<string, unknown> | null }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : null;
    calls.push({ method, url, body });
    const path = url.split("?")[0]!;
    if (path === "/api/auth/me") return json({ email: "t@example.org", role: o.role ?? "ADMIN", csrf_token: "csrf" });
    if (path === "/api/admin/gis/status") return (o.status ?? (() => json(STATUS_OK)))();
    if (path === "/api/admin/gis/boundary.geojson") return (o.boundary ?? (() => json(BOUNDARY)))();
    if (path === "/api/admin/gis/parcels.geojson") return (o.parcels ?? (() => json(PARCELS())))();
    const m = /^\/api\/admin\/gis\/parcels\/(\d{19})$/.exec(path);
    if (m) return (o.detail ?? (() => json({ detail: "none" }, 404)))(m[1]!);
    if (/^\/api\/admin\/consents\/owners\/[^/]+$/.test(path) && method === "PUT")
      return (o.put ?? (() => json({ detail: "no put" }, 500)))(decodeURIComponent(path.split("/").pop()!), body!);
    return json({ detail: "unhandled" }, 404);
  });
  vi.stubGlobal("fetch", fn);
  return { calls, fn, detailCalls: () => calls.filter((c) => /\/gis\/parcels\/\d{19}$/.test(c.url)), putCalls: () => calls.filter((c) => c.method === "PUT") };
}

async function renderMap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup({ pointerEventsCheck: 0 });
  const utils = render(
    <QueryClientProvider client={qc}>
      <MapView />
    </QueryClientProvider>,
  );
  return { user, qc, ...utils };
}

const map = () => gl.state.instances[0]!;
async function mapReady() {
  await waitFor(() => expect(gl.state.instances.length).toBe(1));
  await waitFor(() => expect(map().layers.length).toBeGreaterThan(0));
  return map();
}
const layer = (m: InstanceType<typeof gl.FakeMap>, id: string) => m.layers.find((l) => l.id === id) as Record<string, any>;

beforeEach(() => {
  setCsrfToken("csrf");
  gl.state.fail = false;
  gl.state.instances = [];
  gl.state.rendered = [];
  Object.values(toastMock).forEach((f) => f.mockReset());
});
afterEach(() => vi.unstubAllGlobals());

describe("notices (no map)", () => {
  it("shows the boundary-unavailable notice and creates NO map", async () => {
    setup({ status: () => json(STATUS_NONE) });
    await renderMap();
    expect(await screen.findByText(/정비구역 경계 미확보 — 공식 경계 파일을 등록하세요/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /경계 파일 업로드/ })).toHaveAttribute("href", "/admin/public-data");
    expect(screen.queryByText(/지도 기능이 비활성화/)).toBeNull();
    await new Promise((r) => setTimeout(r, 30));
    expect(gl.state.instances).toHaveLength(0);
  });

  it("FEATURE_MAP off notice", async () => {
    setup({ status: () => json({ detail: "Not Found" }, 404) });
    await renderMap();
    expect(await screen.findByText("지도 기능이 비활성화되어 있습니다")).toBeInTheDocument();
    expect(screen.getByText(/정비구역 경계 미확보/)).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 30));
    expect(gl.state.instances).toHaveLength(0);
  });
});

describe("(E) parcel outlines without an official boundary", () => {
  it("draws the parcels only, labelled as outlines (not the boundary), fitted to the parcels", async () => {
    const { calls } = setup({ status: () => json({ ...STATUS_NONE, parcels_with_geometry: 3, official_parcels: 3 }) });
    await renderMap();
    const m = await mapReady();
    expect(screen.getByTestId("outline-mode")).toHaveTextContent("필지 윤곽만 표시합니다 — 공식 정비구역 경계가 아닙니다");
    expect(m.layers.map((l) => l.id)).not.toContain("boundary-line");
    expect((m.fitBoundsCalls[0]![0] as number[][])[0]![0]).toBeCloseTo(126.97, 6);
    expect((m.fitBoundsCalls[0]![0] as number[][])[1]![0]).toBeCloseTo(126.9728, 6);
    expect(calls.some((c) => c.url.includes("boundary.geojson"))).toBe(false);
    expect(screen.queryByRole("checkbox", { name: "경계" })).toBeNull();
  });
});

describe("layers", () => {
  it("adds boundary + parcel layers and fits bounds to the boundary", async () => {
    setup();
    await renderMap();
    const m = await mapReady();
    const ids = m.layers.map((l) => l.id);
    expect(ids).toEqual(expect.arrayContaining(["boundary-line", "parcel-fill", "parcel-mixed", "parcel-line", "parcel-partial"]));
    expect(m.sources.parcels!.spec.type).toBe("geojson");
    expect(m.sources.boundary!.spec.type).toBe("geojson");
    expect(layer(m, "boundary-line").paint["line-width"]).toBeGreaterThanOrEqual(3);
    expect(m.fitBoundsCalls[0]![0]).toEqual([
      [126.969, 37.569],
      [126.974, 37.572],
    ]);
    // T16: no built-in (English) zoom control next to the Korean 확대/축소 buttons
    expect(m.controls.some((c) => c instanceof gl.NavigationControl)).toBe(false);
    expect(screen.getByRole("application", { name: "정비구역 필지 지도" })).toBeInTheDocument();
  });

  it("MIXED uses the stripe pattern layer (fill-pattern), not a status colour", async () => {
    setup();
    await renderMap();
    const m = await mapReady();
    const mixed = layer(m, "parcel-mixed");
    expect(mixed.paint["fill-pattern"]).toBe("mixed-stripe");
    expect(mixed.paint["fill-color"]).toBeUndefined();
    expect(m.images["mixed-stripe"]).toMatchObject({ width: expect.any(Number), height: expect.any(Number) });
    expect(JSON.stringify(mixed.filter)).toContain("MIXED");
    // the colour layer never paints MIXED: it is excluded and has no colour for it
    const fill = layer(m, "parcel-fill");
    expect(JSON.stringify(fill.paint["fill-color"])).not.toContain("MIXED");
    expect(JSON.stringify(fill.filter)).toContain('"!=",["get","status"],"MIXED"');
  });

  it("status colours come from theme tokens", async () => {
    setup();
    await renderMap();
    const m = await mapReady();
    const color = JSON.stringify(layer(m, "parcel-fill").paint["fill-color"]);
    for (const s of ["AGREE", "DISAGREE", "PENDING", "UNKNOWN"] as const) expect(color).toContain(consentColors[s].solid);
    expect(layer(m, "boundary-line").paint["line-color"]).toBe("#1E3A5F");
    expect(layer(m, "background") ?? m.opts.style).toBeTruthy();
  });

  it("status filter hides a status (filter expression updated)", async () => {
    setup();
    const { user } = await renderMap();
    const m = await mapReady();
    // the statuses currently shown: the literal list inside the first "in" of the colour layer's filter
    const shown = () => JSON.stringify((m.filters["parcel-fill"] as any)[1][1]);
    expect(shown()).toContain("ALL_DISAGREE");
    await user.click(screen.getByRole("checkbox", { name: /전체 비동의/ }));
    await waitFor(() => expect(shown()).not.toContain("ALL_DISAGREE"));
    expect(shown()).toContain("ALL_AGREE");
    // hiding MIXED updates the stripe layer, not the colour layer
    await user.click(screen.getByRole("checkbox", { name: /혼합 상태/ }));
    await waitFor(() => expect(JSON.stringify(m.filters["parcel-mixed"])).not.toContain('"MIXED"]'));
  });
});

describe("legend, controls", () => {
  it("legend lists all 8 entries with text", async () => {
    setup();
    await renderMap();
    await mapReady();
    const legend = screen.getByRole("region", { name: "범례" });
    for (const t of ["전체 동의", "전체 비동의", "전체 보류", "전체 미확인", "혼합 상태", "산정 제외", "연결된 동의 대상 없음", "일부만 편입"])
      expect(within(legend).getByText(t)).toBeInTheDocument();
    expect(within(legend).getAllByRole("listitem")).toHaveLength(8);
    // counts are real numbers from the data: 2 ALL_AGREE, 1 MIXED
    expect(screen.getByTestId("legend-count-ALL_AGREE")).toHaveTextContent("2");
    expect(screen.getByTestId("legend-count-MIXED")).toHaveTextContent("1");
  });

  it("zoom buttons are labelled and drive the map", async () => {
    setup();
    const { user } = await renderMap();
    const m = await mapReady();
    await user.click(screen.getByRole("button", { name: "확대" }));
    await user.click(screen.getByRole("button", { name: "축소" }));
    expect(m.zoomed).toEqual(["in", "out"]);
    const n = m.fitBoundsCalls.length;
    await user.click(screen.getByRole("button", { name: "경계로 초기화" }));
    expect(m.fitBoundsCalls.length).toBe(n + 1);
  });

  it("T16: one tab stop — MapLibre's canvas is not focusable; arrows/+/- work on the labelled map", async () => {
    setup();
    await renderMap();
    const m = await mapReady();
    expect(m.canvasAttrs.tabindex).toBe("-1");
    const app = screen.getByRole("application", { name: "정비구역 필지 지도" });
    expect(app).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(app, { key: "ArrowRight" });
    fireEvent.keyDown(app, { key: "ArrowUp" });
    fireEvent.keyDown(app, { key: "+" });
    fireEvent.keyDown(app, { key: "-" });
    expect(m.panned).toEqual([[80, 0], [0, -80]]);
    expect(m.zoomed).toEqual(["in", "out"]);
  });
});

describe("search", () => {
  it("by PNU and by address selects and flies, opening the panel", async () => {
    const s = setup({ detail: (pnu) => json(detailOf([unit({})], "ALL_AGREE", pnu)) });
    const { user } = await renderMap();
    const m = await mapReady();
    const box = screen.getByRole("searchbox", { name: "지번 또는 PNU 검색" });
    await user.type(box, `${P2}{Enter}`);
    await waitFor(() => expect(m.flyToCalls.length + m.jumpToCalls.length).toBe(1));
    const c = (m.flyToCalls[0] ?? m.jumpToCalls[0])!.center as number[];
    expect(c[0]).toBeCloseTo(126.9714, 3);
    await waitFor(() => expect(s.detailCalls().map((x) => x.url)).toContain(`/api/admin/gis/parcels/${P2}`));
    expect(m.featureStates.some((f) => f.id === P2 && f.state.selected === true)).toBe(true);

    await user.clear(box);
    await user.type(box, "신영동 3-1{Enter}");
    await waitFor(() => expect(s.detailCalls().map((x) => x.url)).toContain(`/api/admin/gis/parcels/${P3}`));
  });

  it("no match shows a clear message", async () => {
    const s = setup();
    const { user } = await renderMap();
    await mapReady();
    await user.type(screen.getByRole("searchbox", { name: "지번 또는 PNU 검색" }), "없는동 99{Enter}");
    expect(await screen.findByText("일치하는 필지가 없습니다")).toBeInTheDocument();
    await user.clear(screen.getByRole("searchbox", { name: "지번 또는 PNU 검색" }));
    await user.type(screen.getByRole("searchbox", { name: "지번 또는 PNU 검색" }), `9999999999999999999{Enter}`);
    expect(await screen.findByText("일치하는 필지가 없습니다")).toBeInTheDocument();
    expect(s.detailCalls()).toHaveLength(0);
  });
});

describe("panel", () => {
  const twoUnits = () => [
    unit({ voter_id: "voter-aaaaaaaa-1", owners: ["소유자 A"], intent: "AGREE", version: 3 }),
    unit({ voter_id: "voter-bbbbbbbb-2", owners: ["소유자 B"], intent: "AGREE", version: 5, document_submitted: true, document_verified: true }),
  ];

  async function openPanel(opts: Opts = {}) {
    const s = setup({ detail: (pnu) => json(detailOf(twoUnits(), "ALL_AGREE", pnu)), ...opts });
    const r = await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P2 } }];
    act(() => m.fire("click", { point: { x: 1, y: 1 } }));
    await screen.findByRole("complementary", { name: "필지 상세" });
    return { s, m, ...r };
  }

  it("click opens ParcelPanel and loads detail", async () => {
    const { s } = await openPanel();
    await waitFor(() => expect(s.detailCalls().map((c) => c.url)).toEqual([`/api/admin/gis/parcels/${P2}`]));
    const panel = screen.getByRole("complementary", { name: "필지 상세" });
    expect(await within(panel).findByText("서울 종로구 신영동 2-1")).toBeInTheDocument();
    expect(within(panel).getByText(/123\.4/)).toBeInTheDocument();
    expect(within(panel).getByText("대")).toBeInTheDocument();
    expect(within(panel).getByText("너와나빌라")).toBeInTheDocument();
    expect(within(panel).getByText("다세대주택")).toBeInTheDocument();
    expect(within(panel).getByText(/동의 대상 수가 아닙니다/)).toBeInTheDocument();
    expect(within(panel).getByText("가동 101호")).toBeInTheDocument();
    expect(within(panel).getAllByText(/동의서 (제출|미제출)/)).toHaveLength(2);
    expect(within(panel).getByRole("link", { name: /동의 대상자 관리에서 열기/ })).toHaveAttribute("href", "/admin/consents");
  });

  it("panel shows owner names but no contact and no 주민등록번호", async () => {
    await openPanel();
    const panel = screen.getByRole("complementary", { name: "필지 상세" });
    await within(panel).findByText("소유자 A");
    expect(within(panel).getByText("소유자 B")).toBeInTheDocument();
    const text = panel.textContent ?? "";
    expect(text).not.toMatch(/주민등록번호|연락처|전화|\d{6}-\d{7}|@/);
    expect(text).toContain("voter-aa…"); // voter id is shortened
    expect(text).not.toContain("voter-aaaaaaaa-1");
  });

  it("intent change sends PUT with the unit's version and updates the map feature status (MIXED when units differ)", async () => {
    let units = twoUnits();
    let saved = false;
    const s = setup({
      // like the server: once B disagrees the parcel is MIXED
      parcels: () => {
        const fc = PARCELS();
        if (saved) fc.features[1]!.properties.status = "MIXED";
        return json(fc);
      },
      detail: (pnu) => json(detailOf(units, units.every((u) => u.intent === units[0]!.intent) ? `ALL_${units[0]!.intent}` : "MIXED", pnu)),
      put: (id, body) => {
        saved = true;
        units = units.map((u) => (u.voter_id === id ? { ...u, intent: String(body.intent), version: u.version + 1, document_verified: false } : u));
        const u = units.find((x) => x.voter_id === id)!;
        return json({ consent: memberOf({ ...u }, u.voter_id, u.owners[0] ?? null), units: [], summary: null });
      },
    });
    const { user } = await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P2 } }];
    act(() => m.fire("click", { point: { x: 1, y: 1 } }));
    const box = await screen.findByRole("combobox", { name: "소유자 B 동의 상태" });
    await user.click(box);
    await user.click(await screen.findByRole("option", { name: "비동의" }));

    await waitFor(() => expect(s.putCalls()).toHaveLength(1));
    expect(s.putCalls()[0]!.url).toBe("/api/admin/consents/owners/voter-bbbbbbbb-2");
    expect(s.putCalls()[0]!.body).toEqual({ intent: "DISAGREE", version: 5 });
    // the unit was verified: the panel says the verification was cleared
    expect((await screen.findAllByText(/다시 검증해야 공식 동의율에 반영됩니다/)).length).toBe(1);
    // detail refetched, parcel status on the map is MIXED (never one colour)
    await waitFor(() => {
      const last = m.setDataCalls.filter((c) => c.id === "parcels").at(-1);
      expect(last?.data.features.find((f) => f.properties.pnu === P2)?.properties.status).toBe("MIXED");
    });
    expect(await screen.findByRole("combobox", { name: "소유자 B 동의 상태" })).toHaveTextContent("비동의");
    // second change uses the NEW version (6)
    await waitFor(() => expect(screen.getByRole("combobox", { name: "소유자 B 동의 상태" })).not.toBeDisabled());
    await user.click(screen.getByRole("combobox", { name: "소유자 B 동의 상태" }));
    await user.click(await screen.findByRole("option", { name: "보류" }));
    await waitFor(() => expect(s.putCalls()).toHaveLength(2));
    expect(s.putCalls()[1]!.body).toEqual({ intent: "PENDING", version: 6 });
  });

  it("409 stale_version refetches the detail and tells the user", async () => {
    const s = setup({
      detail: (pnu) => json(detailOf(twoUnits(), "ALL_AGREE", pnu)),
      put: () => json({ detail: "stale_version", current_version: 9 }, 409),
    });
    const { user } = await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P2 } }];
    act(() => m.fire("click", { point: { x: 1, y: 1 } }));
    await user.click(await screen.findByRole("combobox", { name: "소유자 A 동의 상태" }));
    await user.click(await screen.findByRole("option", { name: "미확인" }));
    await waitFor(() => expect(s.putCalls()).toHaveLength(1));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith(expect.stringContaining("다른 관리자가 먼저 수정")));
    await waitFor(() => expect(s.detailCalls().length).toBeGreaterThanOrEqual(2));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "소유자 A 동의 상태" })).toHaveTextContent("동의"));
  });

  it.each(["READ_ONLY", "CONSENT_REVIEWER"])("%s cannot edit", async (role) => {
    await openPanel({ role, detail: (pnu) => json(detailOf(twoUnits(), "ALL_AGREE", pnu)) });
    const box = await screen.findByRole("combobox", { name: "소유자 A 동의 상태" });
    expect(box).toBeDisabled();
    expect(screen.getByText(/열람 전용|수정 권한이 없습니다/)).toBeInTheDocument();
  });

  it("Escape closes the panel and returns focus to the map", async () => {
    await openPanel();
    const panel = screen.getByRole("complementary", { name: "필지 상세" });
    await within(panel).findByText("소유자 A");
    fireEvent.keyDown(panel, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "필지 상세" })).toBeNull());
    await waitFor(() => expect(screen.getByRole("application", { name: "정비구역 필지 지도" })).toHaveFocus());
  });
});

describe("fallback and robustness", () => {
  it("table fallback when WebGL unavailable", async () => {
    gl.state.fail = true;
    const s = setup({ detail: (pnu) => json(detailOf([unit({})], "ALL_AGREE", pnu)) });
    const { user } = await renderMap();
    expect(await screen.findByText(/WebGL을 사용할 수 없어 지도를 표시하지 못했습니다/)).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "필지 목록" });
    expect(within(table).getByText("서울 종로구 신영동 3-1")).toBeInTheDocument();
    expect(within(table).getAllByText("혼합 상태").length).toBeGreaterThan(0);
    const rowButton = within(table).getByRole("button", { name: /서울 종로구 신영동 1-1/ });
    await user.click(rowButton);
    await waitFor(() => expect(s.detailCalls().map((c) => c.url)).toContain(`/api/admin/gis/parcels/${P1}`));
    // T16: closing the panel returns focus to the element that opened it (this list row)
    const panel = await screen.findByRole("complementary", { name: "필지 상세" });
    fireEvent.keyDown(panel, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("complementary", { name: "필지 상세" })).toBeNull());
    await waitFor(() => expect(rowButton).toHaveFocus());
  });

  it("list toggle shows the same table next to a working map, capped at 200 rows", async () => {
    const many = {
      type: "FeatureCollection",
      features: Array.from({ length: 450 }, (_, i) => feat(String(1111010100100000000 + i), `주소 ${i}`, "NONE", false, 126.97)),
    };
    setup({ parcels: () => json(many) });
    const { user } = await renderMap();
    await mapReady();
    expect(screen.queryByRole("table", { name: "필지 목록" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "목록으로 보기" }));
    const table = await screen.findByRole("table", { name: "필지 목록" });
    expect(within(table).getAllByRole("row")).toHaveLength(201); // header + 200
    expect(screen.getByText(/처음 200건만 표시/)).toBeInTheDocument();
  });

  it("truncation warning at the limit", async () => {
    const big = {
      type: "FeatureCollection",
      features: Array.from({ length: 20000 }, (_, i) => feat(String(1111010100100000000 + i), `주소 ${i}`, "NONE", false, 126.97)),
    };
    const s = setup({ parcels: () => json(big) });
    await renderMap();
    expect(await screen.findByText("필지가 많아 일부만 표시됩니다")).toBeInTheDocument();
    const call = s.calls.find((c) => c.url.startsWith("/api/admin/gis/parcels.geojson"))!;
    expect(call.url).toContain("limit=20000");
  });

  it("no truncation warning below the limit", async () => {
    setup();
    await renderMap();
    await mapReady();
    expect(screen.queryByText("필지가 많아 일부만 표시됩니다")).toBeNull();
  });

  it("no requests to external hosts", async () => {
    const s = setup({ detail: (pnu) => json(detailOf([unit({})], "ALL_AGREE", pnu)) });
    const xhr = vi.spyOn(XMLHttpRequest.prototype, "open");
    await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P2 } }];
    act(() => m.fire("click", { point: { x: 1, y: 1 } }));
    await screen.findByRole("complementary", { name: "필지 상세" });
    for (const c of s.calls) expect(c.url.startsWith("/"), c.url).toBe(true);
    expect(xhr).not.toHaveBeenCalled();
    // the style is defined in code: no tile/sprite/glyph URL, no URL-backed source, no request rewriting
    const style = m.opts.style as { glyphs?: string; sprite?: string; sources: Record<string, unknown>; layers: { type: string }[] };
    expect(style.glyphs).toBeUndefined();
    expect(style.sprite).toBeUndefined();
    expect(style.sources).toEqual({});
    expect(style.layers.map((l) => l.type)).toEqual(["background"]);
    for (const src of Object.values(m.sources)) {
      expect(src.spec.url).toBeUndefined();
      expect(src.spec.tiles).toBeUndefined();
      expect(typeof src.spec.data).toBe("object");
    }
    expect(JSON.stringify(m.opts.style)).not.toMatch(/https?:\/\//);
    xhr.mockRestore();
  });

  it("map.remove() on unmount", async () => {
    setup();
    const { unmount } = await renderMap();
    const m = await mapReady();
    unmount();
    expect(m.removed).toBe(true);
  });

  it("hover shows the address and the Korean status, never owner names", async () => {
    setup();
    await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P3, address: "서울 종로구 신영동 3-1", status: "MIXED" } }];
    act(() => m.fire("mousemove", { point: { x: 5, y: 6 } }));
    const tip = await screen.findByRole("tooltip");
    expect(tip).toHaveTextContent("서울 종로구 신영동 3-1");
    expect(tip).toHaveTextContent("혼합 상태");
  });
});

describe("review fixes", () => {
  const units = () => [
    unit({ voter_id: "voter-aaaaaaaa-1", owners: ["소유자 A"], intent: "AGREE", version: 3 }),
  ];

  it("a save refetches ALL parcels (a building on two parcels recolours the other one too)", async () => {
    let saved = false;
    const s = setup({
      // P1 shares the edited voter unit (building on P1 and P2): after the save it becomes MIXED
      parcels: () => {
        const fc = PARCELS();
        if (saved) fc.features[0]!.properties.status = "MIXED";
        return json(fc);
      },
      detail: (pnu) => json(detailOf(units(), "ALL_AGREE", pnu)),
      put: (id) => {
        saved = true;
        return json({ consent: memberOf({ ...units()[0]!, intent: "DISAGREE", version: 4 }, units()[0]!.voter_id, "소유자 A"), units: [], summary: null });
      },
    });
    const { user } = await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P2 } }];
    act(() => m.fire("click", { point: { x: 1, y: 1 } }));
    await user.click(await screen.findByRole("combobox", { name: "소유자 A 동의 상태" }));
    await user.click(await screen.findByRole("option", { name: "비동의" }));
    await waitFor(() => expect(s.putCalls()).toHaveLength(1));
    await waitFor(() => expect(s.calls.filter((c) => c.url.startsWith("/api/admin/gis/parcels.geojson"))).toHaveLength(2));
    await waitFor(() => {
      const last = m.setDataCalls.filter((c) => c.id === "parcels").at(-1);
      expect(last?.data.features.find((f) => f.properties.pnu === P1)?.properties.status).toBe("MIXED");
    });
    expect(s.calls.filter((c) => c.url === "/api/admin/gis/status").length).toBeGreaterThanOrEqual(2);
  });

  it("a failed save (409) also refetches parcels.geojson", async () => {
    const s = setup({
      detail: (pnu) => json(detailOf(units(), "ALL_AGREE", pnu)),
      put: () => json({ detail: "stale_version", current_version: 9 }, 409),
    });
    const { user } = await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P2 } }];
    act(() => m.fire("click", { point: { x: 1, y: 1 } }));
    await user.click(await screen.findByRole("combobox", { name: "소유자 A 동의 상태" }));
    await user.click(await screen.findByRole("option", { name: "미확인" }));
    await waitFor(() => expect(s.calls.filter((c) => c.url.startsWith("/api/admin/gis/parcels.geojson"))).toHaveLength(2));
  });

  it("an unknown status is neutral grey, listed as 알 수 없음, with a legend entry only when present", async () => {
    const weird = PARCELS();
    weird.features[2]!.properties.status = "ALL_WEIRD";
    setup({ parcels: () => json(weird) });
    const { user } = await renderMap();
    const m = await mapReady();
    const legend = screen.getByRole("region", { name: "범례" });
    expect(within(legend).getByText("알 수 없음")).toBeInTheDocument();
    expect(screen.getByTestId("legend-count-OTHER")).toHaveTextContent("1");
    expect(within(legend).getAllByRole("listitem")).toHaveLength(9);
    // not hidden by the filter: the "unknown" branch is part of the expression
    expect(JSON.stringify(m.filters["parcel-fill"])).toContain('"!"');
    // grey fallback, never a consent colour
    const fallback = (layer(m, "parcel-fill").paint["fill-color"] as unknown[]).at(-1);
    for (const c of Object.values(consentColors)) expect(fallback).not.toBe(c.solid);
    await user.click(screen.getByRole("button", { name: "목록으로 보기" }));
    const table = await screen.findByRole("table", { name: "필지 목록" });
    expect(within(table).getByText("알 수 없음")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /알 수 없음/ }));
    await waitFor(() => expect(JSON.stringify(m.filters["parcel-fill"])).not.toContain('"!"'));
    expect(within(table).queryByText("알 수 없음")).toBeNull();
  });

  it("no 알 수 없음 legend entry when every status is known", async () => {
    setup();
    await renderMap();
    await mapReady();
    expect(screen.queryByTestId("legend-count-OTHER")).toBeNull();
  });

  it("several districts (422 district_id_required) gets a clear Korean message", async () => {
    setup({ status: () => json({ detail: { code: "district_id_required" } }, 422) });
    await renderMap();
    expect(await screen.findByText("구역이 여러 개 등록되어 있어 지도를 표시할 수 없습니다. 하나의 구역만 사용하세요.")).toBeInTheDocument();
    expect(gl.state.instances).toHaveLength(0);
  });
});

describe("invalidation survives the panel unmounting mid-save", () => {
  const oneUnit = () => [unit({ voter_id: "voter-aaaaaaaa-1", owners: ["소유자 A"], intent: "AGREE", version: 3 })];

  async function startSave(putResult: () => Promise<Response>) {
    let saved = false;
    const s = setup({
      // like the server: once the PUT is done P3 (sharing the unit) is MIXED
      parcels: () => {
        const fc = PARCELS();
        if (saved) fc.features[2]!.properties.status = "ALL_DISAGREE";
        return json(fc);
      },
      detail: (pnu) => json(detailOf(oneUnit(), "ALL_AGREE", pnu)),
      put: async () => {
        const r = await putResult();
        saved = true;
        return r;
      },
    });
    const { user } = await renderMap();
    const m = await mapReady();
    gl.state.rendered = [{ properties: { pnu: P2 } }];
    act(() => m.fire("click", { point: { x: 1, y: 1 } }));
    await user.click(await screen.findByRole("combobox", { name: "소유자 A 동의 상태" }));
    await user.click(await screen.findByRole("option", { name: "비동의" }));
    await waitFor(() => expect(s.putCalls()).toHaveLength(1)); // the PUT is now in flight
    // select ANOTHER parcel: the keyed panel (and the hook instance inside it) unmounts
    gl.state.rendered = [{ properties: { pnu: P1 } }];
    act(() => m.fire("click", { point: { x: 2, y: 2 } }));
    await waitFor(() => expect(s.detailCalls().map((c) => c.url)).toContain(`/api/admin/gis/parcels/${P1}`));
    return { s, m };
  }
  const geoCalls = (s: ReturnType<typeof setup>) => s.calls.filter((c) => c.url.startsWith("/api/admin/gis/parcels.geojson"));
  const statusCalls = (s: ReturnType<typeof setup>) => s.calls.filter((c) => c.url === "/api/admin/gis/status");

  it("success after unmount still refetches parcels + status and recolours via setData", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const { s, m } = await startSave(async () => {
      await gate;
      return json({ consent: memberOf({ ...oneUnit()[0]!, intent: "DISAGREE", version: 4 }, oneUnit()[0]!.voter_id, "소유자 A"), units: [], summary: null });
    });
    expect(geoCalls(s)).toHaveLength(1);
    release();
    await waitFor(() => expect(geoCalls(s)).toHaveLength(2));
    await waitFor(() => expect(statusCalls(s).length).toBeGreaterThanOrEqual(2));
    await waitFor(() => {
      const last = m.setDataCalls.filter((c) => c.id === "parcels").at(-1);
      expect(last?.data.features.find((f) => f.properties.pnu === P3)?.properties.status).toBe("ALL_DISAGREE");
    });
  });

  it("failure after unmount also refetches", async () => {
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    const { s } = await startSave(async () => {
      await gate;
      return json({ detail: "boom" }, 500);
    });
    expect(geoCalls(s)).toHaveLength(1);
    release();
    await waitFor(() => expect(geoCalls(s)).toHaveLength(2));
    await waitFor(() => expect(statusCalls(s).length).toBeGreaterThanOrEqual(2));
  });
});
