import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DashboardView, HouseholdStats } from "@/components/admin/DashboardView";
import { compositionLine } from "@/lib/dashboard";
import { json, stubFetch } from "./admin-mock";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("@/components/public/EChart", () => ({ default: () => <div data-testid="echart" /> }));

const RATE = (population: string, over: Record<string, unknown> = {}) => ({
  population, denominator: 10, counts_by_result: { AGREE: 4, DISAGREE: 1, PENDING: 0, UNKNOWN: 5 }, intent_agree: 4,
  intent_rate: 0.4, official_agree: 0, official_rate: null, provisional: true, reasons: [], target: null,
  target_reached: null, additional_needed: null, joint_units: 0, joint_partial: 0, ...over,
});

/** (0012) two rates, never combined */
const SNAP = {
  as_of: "2026-11-20",
  created_at: "2026-11-26T03:04:00Z",
  policy_version: 0,
  provisional: true,
  building_rate: RATE("BUILDING"),
  land_rate: RATE("LAND", { denominator: 4, counts_by_result: { AGREE: 1, DISAGREE: 0, PENDING: 1, UNKNOWN: 2 }, intent_rate: 0.25 }),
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
  building: { population: "BUILDING", voter_units: 10, counts: { agree: 4, disagree: 1, pending: 0, unknown: 5 }, intent_rate: 0.4,
    official_rate: null, status: "UNAVAILABLE", target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [] },
  land: { population: "LAND", voter_units: 4, counts: { agree: 1, disagree: 0, pending: 1, unknown: 2 }, intent_rate: 0.25,
    official_rate: null, status: "PROVISIONAL", target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [] },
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

  it("R3/0012: an outdated snapshot (both rates null) is explained, never shown as a raw code or a number", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, building_rate: null, land_rate: null, blockers: ["SNAPSHOT_OUTDATED"] } });
    const list = await screen.findByTestId("snapshot-blockers");
    expect(list).toHaveTextContent("이전 버전(건물·토지 동의율 분리 전)에서 계산된 결과");
    expect(list).not.toHaveTextContent("SNAPSHOT_OUTDATED");
    const snap = screen.getByTestId("snapshot");
    expect(within(snap).getAllByText("산정 불가")).toHaveLength(2);
    expect(snap.textContent).not.toMatch(/\d+\.\d%/);
  });

  it("0012: partly agreed 공유 units are counted separately on each rate card", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, land_rate: RATE("LAND", { joint_partial: 3, joint_units: 5 }) } });
    const row = (await screen.findByTestId("snapshot-joint-partial-LAND")).closest("tr")!;
    expect(row).toHaveTextContent("공유 기준 미달");
    expect(row).toHaveTextContent("(위 칸에 포함)");
    expect(row).toHaveTextContent("3건");
    expect(row).toHaveTextContent("공유 단위 5");
    expect(within(row).getByRole("link")).toHaveAttribute("href", "/admin/validation");
    expect(screen.getByTestId("snapshot-joint-partial-BUILDING")).toHaveTextContent(/^0$/); // a real 0 stays 0
  });

  it("0012: two rate cards side by side; the marker shows each approved target, the verdict only for an OFFICIAL result", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP,
      building_rate: RATE("BUILDING", { provisional: true, target: { num: 3, den: 4, op: "GTE" } }),
      land_rate: RATE("LAND", { provisional: false, official_rate: 0.4, target: { num: 3, den: 10, op: "GTE" }, target_reached: true, additional_needed: 0 }) } });
    const b = await screen.findByTestId("dash-rate-BUILDING");
    const l = screen.getByTestId("dash-rate-LAND");
    expect(b).toHaveTextContent("건물 동의율");
    expect(l).toHaveTextContent("토지 동의율");
    expect(within(b).getByTestId("target-marker")).toHaveTextContent("목표 75%"); // the target is policy, shown in any status
    expect(within(b).getByTestId("rate-verdict-BUILDING")).toHaveTextContent("잠정 — 목표 75% 이상 (4분의 3), 잠정이라 도달 여부는 판정하지 않습니다");
    expect(b).not.toHaveTextContent(/도달$|목표까지/);
    expect(within(b).getByText("잠정")).toBeInTheDocument();
    expect(within(l).getByTestId("target-marker")).toHaveTextContent("목표 30%");
    expect(within(l).getByTestId("rate-verdict-LAND")).toHaveTextContent("공식 동의율 40.0% · 목표 30% 이상 (10분의 3) 도달");
    expect(within(l).getByText("공식")).toBeInTheDocument();
  });

  it("(S, full basis) owner-unknown assets: the bar, the composition and the whole table use the headline's population", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, building_rate: RATE("BUILDING", {
      denominator: 137, counts_by_result: { AGREE: 116, DISAGREE: 16, PENDING: 4, UNKNOWN: 1 }, intent_agree: 116,
      intent_rate: 116 / 137, unassigned_assets: 108, denominator_all: 245, rate_all: 116 / 245 }) } });
    const b = await screen.findByTestId("dash-rate-BUILDING");
    expect(within(b).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "47.3");
    // 동의 대상 = denominator_all, the split told once inside the table
    expect(within(b).getByTestId("rate-total-BUILDING")).toHaveTextContent(/^245$/);
    expect(within(b).getByTestId("rate-split-BUILDING")).toHaveTextContent("소유자 확인 137 · 미지정 108");
    expect(within(b).getByTestId("rate-row-BUILDING-AGREE")).toHaveTextContent(/동의11647\.3%$/); // = the headline
    expect(within(b).getByTestId("rate-row-BUILDING-DISAGREE")).toHaveTextContent(/166\.5%$/);
    expect(within(b).getByTestId("rate-row-BUILDING-PENDING")).toHaveTextContent(/41\.6%$/);
    expect(within(b).getByTestId("rate-row-BUILDING-UNKNOWN")).toHaveTextContent(/미확인\(소유자 미지정 108 포함\)10944\.5%$/);
    // no separate 소유자 미지정 row, no two sentences under the headline, no owner-known 84.7% / 137 as THE figures
    expect(within(b).queryByTestId("rate-unassigned-BUILDING")).toBeNull();
    expect(b).not.toHaveTextContent("최소 수치");
    expect(b).not.toHaveTextContent("84.7%");
    expect(b).not.toHaveTextContent("11.7%");
    expect(within(b).getByTestId("composition-bar")).toHaveAccessibleName(
      /동의 116 \(47\.3%\), 비동의 16 \(6\.5%\), 보류 4 \(1\.6%\), 미확인 109 \(44\.5%\)/,
    );
  });

  it("(S) OFFICIAL or nothing unassigned: the owner-known table as before (with the 0 소유자 미지정 row)", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, building_rate: RATE("BUILDING", { unassigned_assets: 0, denominator_all: 10, rate_all: 0.4 }) } });
    const b = await screen.findByTestId("dash-rate-BUILDING");
    expect(within(b).getByTestId("rate-total-BUILDING")).toHaveTextContent(/^10$/);
    expect(within(b).queryByTestId("rate-split-BUILDING")).toBeNull();
    expect(within(b).queryByTestId("rate-unknown-incl-BUILDING")).toBeNull();
    expect(within(b).getByTestId("rate-unassigned-BUILDING")).toHaveTextContent("전체 10");
  });

  it("(S) an older snapshot without the unassigned count shows the owner-known rate and no split", async () => {
    setup(DASH);
    const b = await screen.findByTestId("dash-rate-BUILDING");
    expect(within(b).queryByTestId("rate-split-BUILDING")).toBeNull();
    expect(within(b).queryByTestId("rate-unassigned-BUILDING")).toBeNull();
  });

  it("(0014) a policy excluding PUBLIC owners shows '산정 제외(국·공유지 소유자) n' per population; absent otherwise", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, building_rate: RATE("BUILDING", { excluded_public_units: 1 }), land_rate: RATE("LAND", { excluded_public_units: 2 }) } });
    const b = await screen.findByTestId("rate-public-excluded-BUILDING");
    expect(b).toHaveTextContent("산정 제외(국·공유지 소유자)");
    expect(b).toHaveTextContent("1");
    expect(screen.getByTestId("rate-public-excluded-LAND")).toHaveTextContent("2");
  });

  it("(0014) with the option off nothing about PUBLIC owners is shown", async () => {
    setup(DASH);
    await screen.findByTestId("dash-rate-BUILDING");
    expect(screen.queryByTestId("rate-public-excluded-BUILDING")).toBeNull();
  });

  it("(0013) the land card names its parcels: building-less by default, all lots when the snapshot says so", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, land_rate: RATE("LAND", { land_basis: "BUILDINGLESS" }) } });
    const l = await screen.findByTestId("dash-rate-LAND");
    expect(l).toHaveTextContent("건물이 없는 토지의 소유자 동의율 · 토지 소유자 수 기준");
    expect(screen.getByTestId("dash-rate-BUILDING")).not.toHaveTextContent("건물이 없는 토지");
  });

  it("(0013) a land snapshot computed over all lots says it includes the owners of lots under buildings", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, land_rate: RATE("LAND", { land_basis: "ALL_LOTS" }) } });
    expect(await screen.findByTestId("dash-rate-LAND")).toHaveTextContent("건물이 서 있는 필지의 토지 소유자 포함 · 토지 소유자 수 기준");
  });

  it("0012: no target -> no marker and the card says so", async () => {
    setup(DASH);
    const l = await screen.findByTestId("dash-rate-LAND");
    expect(within(l).queryByTestId("target-marker")).toBeNull();
    expect(within(l).getByTestId("rate-verdict-LAND")).toHaveTextContent("잠정 — 토지 목표가 정해지지 않았습니다.");
  });

  it("0012: a missing land target is said in words on the land card, with the screen that fixes it", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, land_rate: RATE("LAND", { reasons: ["LAND_TARGET_NOT_SET"] }) } });
    const list = await screen.findByTestId("rate-blockers-LAND");
    expect(list).toHaveTextContent("토지 목표 동의율이 없어");
    expect(within(list).getByRole("link", { name: /토지 목표 입력/ })).toHaveAttribute("href", "/admin/settings#target-rate");
    expect(screen.queryByTestId("rate-blockers-BUILDING")).toBeNull();
  });

  it("0012: blockers per rate, each linking to its fixing screen; not repeated in the snapshot list", async () => {
    const codes = ["UNVERIFIED_ASSETS", "OFFICIAL_LIST_UNCONFIRMED"];
    setup({ ...DASH, latest_snapshot: { ...SNAP, blockers: ["OFFICIAL_LIST_UNCONFIRMED"], reasons: [...codes, "PROVISIONAL_POLICY_UNAPPROVED"],
      building_rate: RATE("BUILDING", { reasons: [...codes, "PROVISIONAL_POLICY_UNAPPROVED"] }),
      land_rate: RATE("LAND", { reasons: [...codes, "ZERO_DENOMINATOR"], denominator: 0, intent_rate: null, counts_by_result: { AGREE: 0, DISAGREE: 0, PENDING: 0, UNKNOWN: 0 } }) } });
    const b = await screen.findByTestId("rate-blockers-BUILDING");
    expect(within(b).getByRole("link", { name: /소유권 미확인 목록/ })).toHaveAttribute("href", "/admin/validation");
    expect(within(b).getByRole("link", { name: /구청 확인 표시/ })).toHaveAttribute("href", "/admin/public-data");
    expect(within(b).getByRole("link", { name: /정책 승인/ })).toHaveAttribute("href", "/admin/settings");
    const l = screen.getByTestId("rate-blockers-LAND");
    expect(l).toHaveTextContent("동의 대상(소유자가 지정된 단위)이 없습니다");
    expect(within(screen.getByTestId("dash-rate-LAND")).getByText("미확정")).toBeInTheDocument();
    expect(within(screen.getByTestId("dash-rate-LAND")).getByText("산정 불가")).toBeInTheDocument();
    expect(screen.queryByTestId("snapshot-blockers")).toBeNull(); // nothing left that the cards do not say
    for (const el of [b, l]) expect(el).not.toHaveTextContent(/[A-Z_]{6,}/);
  });

  it("0012: per-population table of raw unit counts (four cells sum to the denominator) with shares", async () => {
    setup(DASH);
    const t = await screen.findByTestId("rate-table-BUILDING");
    expect(t).toHaveAccessibleName("건물 동의율 단위 집계");
    const row = (name: string) => within(t).getAllByRole("row").find((r) => r.querySelector("th")?.textContent === name)!;
    expect(row("동의 대상")).toHaveTextContent(/^동의 대상10$/);
    expect(row("동의")).toHaveTextContent(/^동의440\.0%$/);
    expect(row("비동의")).toHaveTextContent(/^비동의110\.0%$/);
    expect(row("보류")).toHaveTextContent(/^보류00\.0%$/); // a real 0 of a real total
    expect(row("미확인")).toHaveTextContent(/^미확인550\.0%$/);
  });

  it("no MOCK rows: no emphasis", async () => {
    setup(DASH);
    await screen.findByTestId("source-counts");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("null rates render 산정 불가, never 0%; provisional official rate is labelled 잠정", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, building_rate: RATE("BUILDING", { intent_rate: null }), land_rate: RATE("LAND", { intent_rate: null }) } });
    const snap = await screen.findByTestId("snapshot");
    expect(within(snap).getAllByText("산정 불가")).toHaveLength(2);
    expect(snap.textContent).not.toContain("0.0%");
    expect(snap.textContent).not.toMatch(/\b0%/);
  });

  it("shows rates, 산정 기준일 and 마지막 갱신 from the snapshot", async () => {
    setup(DASH);
    const snap = await screen.findByTestId("snapshot");
    expect(screen.getByTestId("dash-rate-BUILDING")).toHaveTextContent("40.0%");
    expect(screen.getByTestId("dash-rate-LAND")).toHaveTextContent("25.0%");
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
    expect(await within(pv).findByText("산정 불가")).toBeInTheDocument(); // building UNAVAILABLE
    expect(pv).toHaveTextContent("토지 동의율 (의사 확인 기준)25.0% (잠정)");
  });

  it("(S) public preview shows the public headline: the lower bound while some assets have no owner", async () => {
    setup(DASH, { ...PUBLIC, land: { ...PUBLIC.land, unassigned_assets: 6, rate_all: 0.1 } });
    const pv = await screen.findByTestId("public-preview");
    expect(await within(pv).findByText("10.0% (잠정)")).toBeInTheDocument();
    expect(pv).not.toHaveTextContent("25.0%");
  });

  it("quick links", async () => {
    setup(DASH);
    expect(await screen.findByRole("link", { name: "동의 입력" })).toHaveAttribute("href", "/admin/consents");
    expect(screen.getByRole("link", { name: "공공데이터 연계" })).toHaveAttribute("href", "/admin/public-data");
  });
});

describe("(I, S-4) register figures on the admin dashboard: one small 참고 card", () => {
  it("세대수/가구수 as reference items with the caveat; no big 전유부(호) card competing with 동의 대상", () => {
    render(
      <HouseholdStats
        h={{ households: 125, households_unknown_buildings: 0, households_zero_buildings: 83, dwellings: null, dwellings_unknown_buildings: 2, exclusive_units: 148, exclusive_units_buildings: 19 }}
      />,
    );
    const card = screen.getByTestId("stat-register-ref");
    expect(card).toHaveTextContent("참고(대장 기재값)");
    expect(screen.getByTestId("stat-households")).toHaveTextContent("건축물대장 기준 세대수125");
    expect(screen.getByTestId("stat-dwellings")).toHaveTextContent("— (2건 미확인)");
    const note = screen.getByTestId("stat-register-note");
    expect(note).toHaveTextContent("동의 대상 수가 아닙니다");
    expect(note).toHaveTextContent("0 또는 빈 값");
    expect(note).toHaveTextContent("세대수가 0으로 적힌 건축물 83개");
    expect(screen.queryByTestId("stat-units")).toBeNull();
    // small items, not a 2xl KPI number
    expect(card.querySelector(".text-2xl")).toBeNull();
  });
});

describe("(S-4) 건물 동의 대상 composition line", () => {
  const COMP = { units_total: 148, standalone_total: 98, assets_total: 246, owned_assets: 138, not_counted_assets: 0,
    owner_units: 137, merged_by_multi_owner: 1, unassigned_units: 46, unassigned_buildings: 62 };
  const FULL = { denominator: 137, counts_by_result: { AGREE: 116, DISAGREE: 16, PENDING: 4, UNKNOWN: 1 }, intent_agree: 116,
    intent_rate: 116 / 137, unassigned_assets: 108, denominator_all: 245, rate_all: 116 / 245 };

  it("compositionLine: the user's numbers, '−n' only when n > 0, arrow only when the steps reach the total", () => {
    expect(compositionLine(COMP, 245)).toBe("공동주택 호 148 + 단독·근생 건물 98 = 246곳 · 한 사람이 여러 곳 소유 −1 → 245");
    expect(compositionLine({ ...COMP, merged_by_multi_owner: 0, owner_units: 138 }, 246)).toBe("공동주택 호 148 + 단독·근생 건물 98 = 246곳");
    expect(compositionLine({ ...COMP, not_counted_assets: 2, merged_by_multi_owner: 1 }, 243)).toBe(
      "공동주택 호 148 + 단독·근생 건물 98 = 246곳 · 한 사람이 여러 곳 소유 −1 · 소재불명 등 산정 제외 −2 → 243",
    );
    // unknown merge: the parts only, never a made-up reconciliation
    expect(compositionLine({ ...COMP, merged_by_multi_owner: null }, 245)).toBe("공동주택 호 148 + 단독·근생 건물 98 = 246곳");
    // a total the steps do not reach (should not happen): no arrow
    expect(compositionLine(COMP, 200)).toBe("공동주택 호 148 + 단독·근생 건물 98 = 246곳 · 한 사람이 여러 곳 소유 −1");
    expect(compositionLine({ ...COMP, units_total: 0, assets_total: 98 }, 97)).toBe("단독·근생 건물 98곳 · 한 사람이 여러 곳 소유 −1 → 97");
    expect(compositionLine(null, 245)).toBeNull();
    expect(compositionLine({ ...COMP, units_total: 0, standalone_total: 0, assets_total: 0 }, 0)).toBeNull();
  });

  it("shows under 건물 동의 대상 on the full basis; absent for LAND and for older snapshots", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, building_rate: RATE("BUILDING", { ...FULL, composition: COMP }), land_rate: RATE("LAND", { composition: null }) } });
    const b = await screen.findByTestId("dash-rate-BUILDING");
    expect(within(b).getByTestId("rate-total-BUILDING")).toHaveTextContent(/^245$/);
    expect(within(b).getByTestId("rate-composition-BUILDING")).toHaveTextContent(
      "공동주택 호 148 + 단독·근생 건물 98 = 246곳 · 한 사람이 여러 곳 소유 −1 → 245",
    );
    expect(within(b).getByTestId("rate-split-BUILDING")).toHaveTextContent("소유자 확인 137 · 미지정 108");
    expect(screen.queryByTestId("rate-composition-LAND")).toBeNull();
  });

  it("an older snapshot without composition shows no line", async () => {
    setup({ ...DASH, latest_snapshot: { ...SNAP, building_rate: RATE("BUILDING", FULL) } });
    await screen.findByTestId("dash-rate-BUILDING");
    expect(screen.queryByTestId("rate-composition-BUILDING")).toBeNull();
  });
});

describe("(J) admin dashboard redesign", () => {
  const W = { parcel_list_status: "UNCONFIRMED", units_without_owner: 140, validation_warnings: 3, validation_blockers: 1 };
  const COV = { parcels: 151, parcels_with_geom: 120, buildings: 113, buildings_named: 30, units: 148, unit_buildings: 19, owners: 12, owners_provisional: 2 };
  const ACT = {
    syncs: [{ service_kind: "BUILDING_REGISTER", started_at: "2026-11-27T05:00:00Z", finished_at: "2026-11-27T05:03:00Z", ok: false, fetched: 42 }],
    imports: [{ kind: "owners", status: "APPROVED", created_at: "2026-11-27T06:00:00Z", rows: 10, valid: 9 }],
  };
  const FULL = { ...DASH, work: W, coverage: COV, recent_activity: ACT, provisional_owners: 2 };

  it("reasons in plain Korean, each linking to the screen that fixes it (incl. provisional owners)", async () => {
    setup({ ...FULL, latest_snapshot: { ...SNAP, blockers: ["OFFICIAL_LIST_UNCONFIRMED"], reasons: ["UNVERIFIED_ASSETS", "PROVISIONAL_POLICY_UNAPPROVED", "OFFICIAL_LIST_UNCONFIRMED"] } });
    const list = await screen.findByTestId("snapshot-blockers");
    expect(list).toHaveTextContent("구청 확인 전");
    expect(list).toHaveTextContent("검증되지 않은 소유 정보가 있습니다");
    expect(list).toHaveTextContent("산정 정책이 승인되지 않았습니다");
    expect(list).toHaveTextContent("목표 비율은 시스템 설정 → 동의 정책에서 입력"); // (K) where the target comes from
    expect(list).toHaveTextContent("임시 소유자 2명");
    expect(within(list).getByRole("link", { name: /정책 승인/ })).toHaveAttribute("href", "/admin/settings");
    expect(within(list).getByRole("link", { name: /소유자 관리/ })).toHaveAttribute("href", "/admin/owners");
    expect(list).not.toHaveTextContent(/UNVERIFIED_ASSETS|PROVISIONAL_POLICY_UNAPPROVED/);
  });

  it("해야 할 일 is derived from real state, open items first, state in words", async () => {
    setup(FULL);
    const q = await screen.findByTestId("work-queue");
    expect(q).toHaveTextContent("6건 남음"); // connections, list, 호, 유형, 검증, 임시 소유자
    const items = within(q).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("공공데이터 연결 시험");
    expect(items[0]).toHaveTextContent("2개 연결 확인 필요");
    expect(q).toHaveTextContent("구청 확인 표시 필요");
    expect(q).toHaveTextContent(/소유자 미지정 호 할 일\s*140호/); // the state is in words (sr-only "할 일")
    expect(q).toHaveTextContent(/데이터 검증 경고 할 일\s*4건/);
    expect(q).toHaveTextContent(/임시 소유자 확정 할 일\s*2명/);
    expect(within(q).getAllByRole("link", { name: "처리하기 →" }).map((a) => a.getAttribute("href"))).toContain("/admin/units");
  });

  it("composition per rate uses the derived admin counts (four cells, no 공유자 확인 중 cell); no shares when undetermined", async () => {
    setup({ ...FULL, latest_snapshot: { ...SNAP, land_rate: RATE("LAND", { intent_rate: null }) } });
    const b = await screen.findByTestId("dash-rate-BUILDING");
    expect(within(b).getAllByRole("row").find((r) => r.querySelector("th")?.textContent === "동의")).toHaveTextContent(/^동의4/);
    expect(within(b).queryByText("공유자 동의 확인 중")).toBeNull();
    expect(within(b).getByTestId("composition-bar")).toHaveAccessibleName(/건물 동의율 동의 현황 구성: 동의 4 \(40\.0%\)/);
    const l = screen.getByTestId("dash-rate-LAND");
    expect(within(l).queryByTestId("composition-bar")).toBeNull();
    expect(within(l).getByTestId("rate-table-LAND")).not.toHaveTextContent("%"); // counts only, never a share of an undetermined rate
  });

  it("coverage KPIs and recent activity (counts only, no file names)", async () => {
    setup(FULL);
    const cov = await screen.findByTestId("coverage");
    expect(cov).toHaveTextContent("필지 도형120 / 151");
    expect(cov).toHaveTextContent("건물 이름30 / 113");
    expect(cov).toHaveTextContent("호 목록19건물");
    expect(cov).toHaveTextContent("임시 소유자 2명 포함");
    const act = screen.getByTestId("recent-activity");
    const table = within(act).getByRole("table");
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(table).toHaveTextContent("실패");
    expect(table).toHaveTextContent("9 / 10행 유효");
  });

  it("designed empty state for a database without results or activity", async () => {
    setup({ ...FULL, latest_snapshot: null, recent_activity: { syncs: [], imports: [] } });
    expect(await screen.findByTestId("snapshot-empty")).toHaveTextContent("아직 산정된 결과가 없습니다");
    expect(screen.getByTestId("recent-activity")).toHaveTextContent("아직 동기화나 가져오기 기록이 없습니다");
  });

  it("error state offers a retry", async () => {
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/dashboard" ? json({ detail: "x" }, 500) : undefined));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <DashboardView />
      </QueryClientProvider>,
    );
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByRole("button", { name: "다시 시도" })).toBeInTheDocument();
  });
});
