import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { UnifiedPanel, UNIFIED_TARGET_LABEL } from "@/components/public/UnifiedCard";
import type { UnifiedTarget } from "@/lib/public";

const TARGETS: UnifiedTarget[] = [
  { key: "LEGAL_30", num: 3, den: 10, op: "GTE", needed: 74, additional_needed: 0 },
  { key: "LEGAL_MAJORITY", num: 1, den: 2, op: "GT", needed: 123, additional_needed: 5 },
  { key: "COMMITTEE_INTERIM", num: 51, den: 100, op: "GTE", needed: 125, additional_needed: 7 },
  { key: "COMMITTEE_FINAL", num: 3, den: 4, op: "GTE", needed: 183, additional_needed: 65 },
];

const props = { status: "PROVISIONAL" as const, agree: 118, total: 244, rate: 118 / 244, targets: TARGETS };

describe("통합 동의율 panel (토지등소유자 한 집단)", () => {
  it("shows the lower-bound figure, 동의 and 모수, and the 잠정 chip", () => {
    render(<UnifiedPanel {...props} />);
    expect(screen.getByTestId("unified-figure")).toHaveTextContent("48.4%");
    const counts = screen.getByTestId("unified-counts");
    expect(within(counts).getByText("118")).toBeInTheDocument();
    expect(within(counts).getByText("244")).toBeInTheDocument();
    expect(screen.getByTestId("status-chip-UNIFIED")).toHaveTextContent("잠정");
    // one 모수 figure: no 소유자 확인 / 미지정 breakdown line (user decision)
    expect(screen.queryByTestId("unified-composition")).toBeNull();
    expect(document.body.textContent).not.toMatch(/미지정/);
  });

  it("lists the legal and committee thresholds as needed agreements, never as a verdict", () => {
    render(<UnifiedPanel {...props} />);
    const t = screen.getByTestId("unified-targets");
    expect(within(t).getAllByRole("row")).toHaveLength(1 + 4); // header + 4
    const maj = screen.getByTestId("unified-target-LEGAL_MAJORITY");
    expect(maj).toHaveTextContent(UNIFIED_TARGET_LABEL.LEGAL_MAJORITY);
    expect(maj).toHaveTextContent("50% 초과");
    expect(maj).toHaveTextContent("123명");
    expect(maj).toHaveTextContent("5명");
    expect(screen.getByTestId("unified-target-LEGAL_30")).toHaveTextContent("추가 필요 없음");
    expect(screen.getByTestId("unified-target-COMMITTEE_INTERIM")).toHaveTextContent("51% 이상");
    expect(screen.queryByText(/달성 완료|목표 도달/)).toBeNull();
  });

  it("is 산정 불가 (never 0%) when unavailable, and hides the table without targets", () => {
    render(<UnifiedPanel status="UNAVAILABLE" agree={null} total={null} rate={null} targets={[]} />);
    expect(screen.getByTestId("unified-headline")).toHaveTextContent("산정 불가");
    expect(screen.queryByTestId("unified-figure")).toBeNull();
    expect(screen.queryByTestId("unified-targets")).toBeNull();
    expect(screen.queryByText(/0(\.0)?%/)).toBeNull();
  });
});

describe("resident page (PublicDashboard default): one 토지등소유자 동의율, no 건물/토지 split", () => {
  it("shows the unified figure and gauge (1차/2차 목표), no 동의 / 모수 numbers, no thresholds and no population wording", async () => {
    const { QueryClient, QueryClientProvider } = await import("@tanstack/react-query");
    const { PublicDashboard } = await import("@/components/public/PublicDashboard");
    const { vi } = await import("vitest");
    const body = {
      as_of: "2026-12-07", updated_at: "2026-12-07T03:00:00Z", parcels: 159, buildings: 119, households: null,
      households_unknown_buildings: 0, dwellings: null, dwellings_unknown_buildings: 0,
      building: { population: "BUILDING", voter_units: 136, counts: { agree: 118, disagree: 15, pending: 3, unknown: 0 }, intent_rate: 0.5, official_rate: null, status: "PROVISIONAL", target_ratio: null, target: { num: 3, den: 4, op: "GTE" }, interim_target: { num: 51, den: 100, op: "GTE" }, additional_needed: null, trend: [], provisional_reasons: [] },
      land: { population: "LAND", voter_units: 42, counts: { agree: 35, disagree: 5, pending: 2, unknown: 0 }, intent_rate: 0.27, official_rate: null, status: "PROVISIONAL", target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [] },
      unified: { status: "PROVISIONAL", voter_units: 136, counts: { agree: 118, disagree: 15, pending: 3, unknown: 0 },
        intent_rate: 0.868, denominator_all: 244, rate_all: 118 / 244, unassigned_assets: 108, provisional_reasons: [] },
      by_housing_type: [], data_source: "REAL", basis_note: "x", min_cell: 1,
    };
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } }))));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><PublicDashboard /></QueryClientProvider>);
    expect(await screen.findByTestId("unified-figure")).toHaveTextContent("48.4%");
    expect(screen.getByRole("heading", { name: "토지등소유자 동의율" })).toBeInTheDocument();
    // residents see the figure and the gauge only: no 동의 / 모수 numbers
    expect(screen.queryByTestId("unified-counts")).toBeNull();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
    expect(screen.getByTestId("interim-target-marker")).toHaveTextContent("1차 목표: 51%");
    expect(screen.getByTestId("target-marker")).toHaveTextContent("2차 목표: 75%");
    expect(screen.queryByTestId("unified-targets")).toBeNull();
    expect(screen.queryByTestId("unified-composition")).toBeNull();
    expect(screen.queryByTestId("hero")).toBeNull();
    expect(document.body.textContent).not.toMatch(/건물 동의율|토지 동의율|필요 동의|추가 필요/);
    vi.unstubAllGlobals();
  });

  it("an older snapshot file without the unified block shows 산정 불가, never 0%", async () => {
    const { QueryClient, QueryClientProvider } = await import("@tanstack/react-query");
    const { PublicDashboard } = await import("@/components/public/PublicDashboard");
    const { vi } = await import("vitest");
    const pop = (p: string) => ({ population: p, voter_units: 1, counts: { agree: 1, disagree: 0, pending: 0, unknown: 0 }, intent_rate: 1, official_rate: null, status: "PROVISIONAL", target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [] });
    const body = { as_of: null, updated_at: null, parcels: 1, buildings: 1, households: null, households_unknown_buildings: 0, dwellings: null, dwellings_unknown_buildings: 0, building: pop("BUILDING"), land: pop("LAND"), by_housing_type: [], data_source: "REAL", basis_note: "x" };
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } }))));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><PublicDashboard /></QueryClientProvider>);
    expect(await screen.findByTestId("unified-headline")).toHaveTextContent("산정 불가");
    expect(screen.queryByText(/0(\.0)?%/)).toBeNull();
    vi.unstubAllGlobals();
  });
});
