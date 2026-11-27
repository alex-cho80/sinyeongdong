import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardView, HouseholdStats } from "@/components/admin/DashboardView";
import { json, stubFetch } from "./admin-mock";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("@/components/public/EChart", () => ({ default: () => <div data-testid="echart" /> }));

const SNAP = {
  as_of: "2026-11-20",
  created_at: "2026-11-26T03:04:00Z",
  policy_version: 0,
  provisional: true,
  denominator: 10,
  intent_rate: 0.4,
  official_rate: 0.3,
  target_reached: null,
  counts_by_intent: { AGREE: 4, DISAGREE: 1, PENDING: 0, UNKNOWN: 5 },
  unverified_asset_count: 2,
};

const DASH = {
  connections: [
    { service_kind: "ADDRESS", status: "CONNECTED", last_sync_at: "2026-11-26T01:00:00Z", last_error: null },
    { service_kind: "BUILDING_REGISTER", status: "ERROR", last_sync_at: null, last_error: "auth_failed:401" },
    { service_kind: "LAND_REGISTER", status: "NOT_CONFIGURED", last_sync_at: null, last_error: null },
  ],
  counts_by_source: { MOCK: 0, IMPORT: 3, API: 0, MANUAL: 4 },
  counts_by_source_detail: { parcels: {}, buildings: {} },
  unclassified_buildings: 6,
  unmatched_parcels: 2,
  boundary: "UNAVAILABLE",
  latest_snapshot: SNAP,
};

const PUBLIC = {
  as_of: "2026-11-20",
  updated_at: "2026-11-26T03:04:00Z",
  parcels: 5,
  buildings: 3,
  households: 9,
  households_unknown_buildings: 0,
  dwellings: 9,
  dwellings_unknown_buildings: 0,
  voter_units: 10,
  counts: { agree: 4, disagree: 1, pending: 0, unknown: 5 },
  intent_rate: 0.4,
  official_rate: null,
  official_status: "UNAVAILABLE",
  target_ratio: 0.5,
  additional_needed: null,
  trend: [],
  by_housing_type: [],
  data_source: "REAL",
  basis_note: "x",
};

function setup(dash: Record<string, unknown>, pub: Record<string, unknown> = PUBLIC, role = "ADMIN") {
  stubFetch(role, (c) => {
    if (c.path === "/api/admin/dashboard") return json(dash);
    if (c.path === "/api/public/summary") return json(pub);
    return undefined;
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <DashboardView />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("DashboardView", () => {
  it("shows connection status cards with last sync and the scrubbed last error", async () => {
    setup(DASH);
    const addr = await screen.findByTestId("conn-ADDRESS");
    expect(addr).toHaveTextContent("연결됨");
    expect(addr).toHaveTextContent("2026년 11월 26일");
    const bld = screen.getByTestId("conn-BUILDING_REGISTER");
    expect(bld).toHaveTextContent("오류");
    expect(bld).toHaveTextContent("인증키가 거부되었습니다");
    expect(screen.getByTestId("conn-LAND_REGISTER")).toHaveTextContent("미연결");
  });

  it("shows 유형 미분류 with a link to the housing page, unmatched parcels and the boundary state", async () => {
    setup(DASH);
    const card = await screen.findByTestId("stat-unclassified");
    expect(card).toHaveTextContent("6");
    expect(within(card).getByRole("link", { name: /건물 유형 확정/ })).toHaveAttribute("href", "/admin/buildings/housing");
    expect(screen.getByTestId("stat-unmatched")).toHaveTextContent("2");
    expect(screen.getByTestId("stat-boundary")).toHaveTextContent("미확보");
  });

  it("counts by source: MOCK > 0 is emphasised as 가상 데이터", async () => {
    setup({ ...DASH, counts_by_source: { MOCK: 5, IMPORT: 0, API: 0, MANUAL: 0 } });
    const box = await screen.findByTestId("source-counts");
    expect(box).toHaveTextContent("가상 데이터");
    expect(screen.getByRole("alert")).toHaveTextContent("가상 데이터");
    expect(screen.getByRole("alert")).toHaveTextContent("시험 데이터");
  });

  it("I4: area metrics show — and the missing count when unknown; the area rate is never computed", async () => {
    setup({
      ...DASH,
      area: { official_list: true, parcels: 3, land_area_m2: null, land_area_missing: 2, listed_parcels: 3, included_area_m2: "150.75", included_area_missing: 0, area_consent_rate: null },
    });
    const box = await screen.findByTestId("area-metrics");
    expect(box).toHaveTextContent("전체 토지면적");
    expect(box).toHaveTextContent("—");
    expect(box).toHaveTextContent("2건 미확인");
    expect(box).toHaveTextContent("150.75 ㎡");
    expect(box).toHaveTextContent("2단계 구현 예정");
    expect(box).not.toHaveTextContent(/\b0(\.0+)?\s*㎡/);
  });

  it("C1/I4/I5: snapshot blockers are explained in Korean", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, blockers: ["OFFICIAL_LIST_MISSING", "MOCK_DATA_PRESENT", "AREA_RULE_NOT_IMPLEMENTED"] } });
    const list = await screen.findByTestId("snapshot-blockers");
    expect(list).toHaveTextContent("편입 필지 목록이 없어");
    expect(list).toHaveTextContent("시험(MOCK) 데이터");
    expect(list).toHaveTextContent("면적 기준 판정은 아직 구현되지 않아");
  });

  it("R3: an outdated (legacy) snapshot is explained, never shown as a raw code", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, official_rate: null, blockers: ["SNAPSHOT_OUTDATED"] } });
    const list = await screen.findByTestId("snapshot-blockers");
    expect(list).toHaveTextContent("이전 버전에서 계산된 결과");
    expect(list).not.toHaveTextContent("SNAPSHOT_OUTDATED");
  });

  it("pre-merge fix 3: AGREE units not in the rates are counted separately on the snapshot", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, agree_incomplete_joint: 3 } });
    const row = await screen.findByTestId("snapshot-incomplete-joint");
    expect(row).toHaveTextContent("공유자 동의 확인 중");
    expect(row).toHaveTextContent("3건");
    expect(within(row).getByRole("link")).toHaveAttribute("href", "/admin/validation");
  });

  it("no MOCK rows: no emphasis", async () => {
    setup(DASH);
    await screen.findByTestId("source-counts");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("null rates render 산정 불가, never 0%; provisional official rate is labelled 잠정", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, intent_rate: null, official_rate: null } });
    const snap = await screen.findByTestId("snapshot");
    expect(within(snap).getAllByText("산정 불가")).toHaveLength(2);
    expect(snap.textContent).not.toContain("0.0%");
    expect(snap.textContent).not.toMatch(/\b0%/);
  });

  it("shows rates, 산정 기준일 and 마지막 갱신 from the snapshot", async () => {
    setup(DASH);
    const snap = await screen.findByTestId("snapshot");
    expect(snap).toHaveTextContent("40.0%");
    expect(snap).toHaveTextContent("30.0%");
    expect(snap).toHaveTextContent("잠정");
    expect(snap).toHaveTextContent("2026년 11월 20일");
    expect(snap).toHaveTextContent("마지막 갱신");
  });

  it("no snapshot yet: says so, invents nothing", async () => {
    setup({ ...DASH, latest_snapshot: null });
    expect(await screen.findByText(/아직 산정된 결과가 없습니다/)).toBeInTheDocument();
  });

  it("public preview uses the public summary (official UNAVAILABLE -> 산정 불가)", async () => {
    setup(DASH);
    const pv = await screen.findByTestId("public-preview");
    expect(await within(pv).findByText("산정 불가")).toBeInTheDocument();
  });

  it("quick links", async () => {
    setup(DASH);
    expect(await screen.findByRole("link", { name: "동의 입력" })).toHaveAttribute("href", "/admin/consents");
    expect(screen.getByRole("link", { name: "공공데이터 연계" })).toHaveAttribute("href", "/admin/public-data");
  });
});

describe("(I) household metrics on the admin dashboard", () => {
  it("register figures with the note, and imported 호 with its coverage; never 'actual'", () => {
    render(
      <HouseholdStats
        h={{ households: 125, households_unknown_buildings: 0, households_zero_buildings: 83, dwellings: null, dwellings_unknown_buildings: 2, exclusive_units: 148, exclusive_units_buildings: 19 }}
      />,
    );
    expect(screen.getByTestId("stat-households")).toHaveTextContent("건축물대장 기준 세대수125");
    expect(screen.getByTestId("stat-households")).toHaveTextContent("0으로 적힌 건축물 83개");
    expect(screen.getByTestId("stat-dwellings")).toHaveTextContent("— (2건 미확인)");
    expect(screen.getByTestId("stat-units")).toHaveTextContent("148");
    expect(screen.getByTestId("stat-units")).toHaveTextContent("호 목록을 가져온 건축물 19개 기준");
  });
});
