import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConsentComposition } from "@/components/public/ConsentComposition";
import { KpiCards } from "@/components/public/KpiCards";
import { PublicDashboard } from "@/components/public/PublicDashboard";
import { RateBar } from "@/components/public/RateBar";
import { TrendChart } from "@/components/public/TrendChart";
import { publicSummaryOptions, type PopulationSummary, type PublicSummary } from "@/lib/public";

// ECharts needs a canvas; the chart shell is exercised in e2e. Tests cover the data/table layer.
vi.mock("@/components/public/EChart", () => ({ default: () => <div data-testid="echart" /> }));

const base: Old = {
  as_of: "2026-11-20",
  updated_at: "2026-11-26T03:04:00Z",
  parcels: 120,
  buildings: 80,
  households: 150,
  households_unknown_buildings: 0,
  dwellings: 140,
  dwellings_unknown_buildings: 0,
  voter_units: 90,
  counts: { agree: 40, agree_incomplete_joint: 0, disagree: 20, pending: 15, unknown: 15 },
  intent_rate: 0.444,
  official_rate: 0.3,
  official_status: "PROVISIONAL",
  target_ratio: null, // OFFICIAL only (backend rule)
  target: { num: 3, den: 4, op: "GTE" }, // (M) the approved policy target, any status
  additional_needed: null,
  trend: [
    { date: "2026-11-01", rate: 0.3, basis: "ALL" },
    { date: "2026-11-20", rate: 0.444, basis: "ALL" },
  ],
  by_housing_type: [
    { type: "단독주택", count: 30 },
    { type: "미분류", count: 12 },
    { type: "기타", count: { suppressed: true, lt: 5 } },
  ],
  data_source: "REAL",
  basis_note: "의사 확인 기준 동의율 = 테스트 정의 문장.",
};

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function mockFetch(body: unknown, status = 200) {
  const fn = vi.fn().mockImplementation(() => Promise.resolve(json(body, status)));
  vi.stubGlobal("fetch", fn);
  return fn;
}


// (0012) The fixtures below keep the pre-0012 flat shape (one population's fields at the top level);
// S() turns one into the current response: those fields become the 건물 (BUILDING) block, and the
// 토지 (LAND) block is a neutral "not determined" block unless `__land` overrides it.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Old = Record<string, any>;
const POP_KEYS = ["voter_units", "counts", "intent_rate", "official_rate", "target_ratio", "target", "additional_needed",
  "intent_rate_band", "trend", "provisional_reasons", "suppressed", "unassigned_assets", "rate_all"];
const LAND0: PopulationSummary = {
  population: "LAND", voter_units: null, counts: { agree: 0, disagree: 0, pending: 0, unknown: 0 }, intent_rate: null,
  official_rate: null, status: "UNAVAILABLE", target_ratio: null, target: null, additional_needed: null,
  intent_rate_band: null, trend: [], provisional_reasons: [], suppressed: false,
};
function S(o: Old): PublicSummary {
  const pop: Old = { population: "BUILDING", status: o.official_status ?? "UNAVAILABLE", provisional_reasons: [], trend: [],
    target: null, intent_rate_band: null, suppressed: false };
  const shared: Old = {};
  for (const [k, v] of Object.entries(o)) {
    if (k === "official_status" || k === "__land") continue;
    if (POP_KEYS.includes(k)) pop[k] = v;
    else shared[k] = v;
  }
  return { ...shared, building: pop, land: { ...LAND0, ...(o.__land ?? {}) } } as PublicSummary;
}
const mockSummary = (o: Old) => mockFetch(S(o));

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <PublicDashboard />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("RateBar", () => {
  it("RateBar shows 산정 불가 for null rate and no progress bar", () => {
    render(<RateBar label="의사 확인 기준 동의율" basis="정의" rate={null} />);
    expect(screen.getByText("산정 불가")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.queryByText(/0(\.0)?%/)).toBeNull();
  });

  it("draws a progress bar and a percentage when the rate is a number", () => {
    render(<RateBar label="의사 확인 기준 동의율" basis="정의" rate={0.416} />);
    expect(screen.getByText("41.6%")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "41.6");
  });

  it("shows 잠정 badge for PROVISIONAL and 산정 불가 for UNAVAILABLE", () => {
    const { unmount } = render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={0.3} status="PROVISIONAL" />);
    expect(screen.getByText("잠정")).toBeInTheDocument();
    expect(screen.getByText("30.0%")).toBeInTheDocument();
    unmount();
    render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={null} status="UNAVAILABLE" />);
    expect(screen.getByText("산정 불가")).toBeInTheDocument();
    expect(screen.queryByText("잠정")).toBeNull();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("shows 공식 badge for OFFICIAL", () => {
    render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={0.55} status="OFFICIAL" />);
    expect(screen.getByText("공식")).toBeInTheDocument();
  });

  it("I12: OFFICIAL with a withheld (null) rate shows 산정 불가 and NO 공식 badge", () => {
    render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={null} status="OFFICIAL" reason="일부 집계 비공개" />);
    expect(screen.getByText("산정 불가")).toBeInTheDocument();
    expect(screen.getByText("일부 집계 비공개")).toBeInTheDocument();
    expect(screen.queryByText("공식")).toBeNull();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("I12/(M): an OFFICIAL result with a withheld official rate shows the 의사 확인 기준 figure, never as 공식", async () => {
    mockSummary({ ...base, official_status: "OFFICIAL", official_rate: null, target_ratio: 0.75, additional_needed: 5 });
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(hero).toHaveTextContent("44.4%");
    // (user decision) no visible basis line under the figure; screen readers get it in the bar's name
    expect(within(hero).queryByTestId("achieved-basis")).toBeNull();
    expect(within(hero).getByRole("progressbar")).toHaveAccessibleName("건물 동의율 — 의사 확인 기준");
    expect(hero).toHaveTextContent("공식 동의율은 일부 집계 비공개로 표시하지 않습니다");
    expect(within(hero).queryByTestId("target-gap")).toBeNull(); // no gap without an official figure
  });
});

// (H) the four consent cells moved from KpiCards into the hero's ConsentComposition legend; the
// assertions keep their intent (suppressed cells, the separate incomplete cell, a real 0).
describe("KpiCards / ConsentComposition", () => {
  it('suppressed count renders "5 미만" with accessible description', () => {
    render(
      <ConsentComposition
        counts={{ agree: { suppressed: true, lt: 5 }, agree_incomplete_joint: 0, disagree: 20, pending: 15, unknown: { suppressed: true, lt: 5 } }}
      />,
    );
    const cells = screen.getAllByText("5 미만");
    expect(cells).toHaveLength(2);
    expect(cells[0]).toHaveAccessibleName(/개인 식별 방지/);
    expect(screen.getByText("비동의").closest("li")).toHaveTextContent("20");
    // a suppressed cell makes every share unknowable: no bar and no percentage at all
    expect(screen.queryByTestId("composition-bar")).toBeNull();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("pre-merge fix 3: incomplete co-owner consent is its own card, never part of 동의", () => {
    render(<ConsentComposition counts={{ ...base.counts, agree_incomplete_joint: 7 }} />);
    const li = screen.getByText("공유자 동의 확인 중").closest("li")!;
    expect(li).toHaveTextContent("7");
    expect(li).toHaveTextContent("동의율 미반영");
    expect(screen.getByText("동의").closest("li")).toHaveTextContent("40");
  });

  it("pre-merge fix 3: the incomplete cell is suppressed like any other and hidden when 0", () => {
    const { unmount } = render(<ConsentComposition counts={{ ...base.counts, agree_incomplete_joint: { suppressed: true, lt: 5 } }} />);
    expect(screen.getByText("공유자 동의 확인 중").closest("li")).toHaveTextContent("5 미만");
    unmount();
    render(<ConsentComposition counts={base.counts} />);
    expect(screen.queryByText("공유자 동의 확인 중")).toBeNull();
  });

  it("null voter_units/additional_needed render — not 0", () => {
    render(<KpiCards data={S({ ...base, voter_units: null, additional_needed: null })} />);
    const target = screen.getByText("건물 동의 대상").closest("li")!;
    const extra = screen.getByText("건물 추가 필요 동의").closest("li")!;
    for (const li of [target, extra]) {
      expect(within(li).getByText("—")).toHaveAccessibleName("표시하지 않음");
      expect(li).not.toHaveTextContent(/\b0\b/);
    }
  });

  it("shows the plain KPI numbers with separate 세대수 and 가구수 cards", () => {
    render(<KpiCards data={S(base)} />);
    expect(screen.getByText("전체 필지").parentElement).toHaveTextContent("120");
    expect(screen.getByText("전체 건축물").parentElement).toHaveTextContent("80");
    expect(screen.getByText("건축물대장 기준 세대수").parentElement).toHaveTextContent("150");
    expect(screen.getByText("건축물대장 기준 가구수").parentElement).toHaveTextContent("140");
    expect(screen.queryByText("전체 세대(가구)")).toBeNull();
  });

  it('unknown 세대수/가구수 render "—" with the number of unconfirmed buildings, never 0', () => {
    render(
      <KpiCards
        data={S({ ...base, households: null, households_unknown_buildings: 3, dwellings: null, dwellings_unknown_buildings: 0 })}
      />,
    );
    // the value line itself (the ⓘ note below mentions "0 또는 빈 값" in words)
    const value = (label: string) => screen.getByText(label).parentElement!.querySelector("p:nth-of-type(2)")!;
    const hh = screen.getByText("건축물대장 기준 세대수").parentElement!;
    expect(value("건축물대장 기준 세대수")).toHaveTextContent(/^—$/);
    expect(hh).toHaveTextContent("3건 미확인");
    const dw = screen.getByText("건축물대장 기준 가구수").parentElement!;
    expect(value("건축물대장 기준 가구수")).toHaveTextContent(/^—$/);
    expect(dw).not.toHaveTextContent("건 미확인"); // no buildings at all: just unknown
  });

  it("a real 0 가구수 is shown as 0", () => {
    render(<KpiCards data={S({ ...base, dwellings: 0 })} />);
    expect(screen.getByText("건축물대장 기준 가구수").parentElement!.querySelector("p:nth-of-type(2)")).toHaveTextContent(/^0$/);
  });
});

describe("charts", () => {
  it("trend empty state", () => {
    render(<TrendChart trend={[]} population="BUILDING" />);
    expect(screen.getByText(/추이를 표시할 수 없습니다/)).toBeInTheDocument();
    expect(screen.queryByTestId("echart")).toBeNull();
  });

  it("trend with data has a table alternative", async () => {
    render(<TrendChart trend={base.trend} population="BUILDING" />);
    const table = screen.getByRole("table", { name: /추이/ });
    expect(within(table).getByText("44.4%")).toBeInTheDocument();
    expect(within(table).getAllByText("의사 확인 기준 동의율")).toHaveLength(3); // the column header + each row's basis
    expect(await screen.findByTestId("echart")).toBeInTheDocument();
    expect(screen.queryByTestId("trend-legend-BUILDING")).toBeNull(); // one basis only: no legend
  });

  it("(S) a day computed before item S is marked as 이전 방식 (lighter marker + legend + table basis), never mixed in", async () => {
    render(
      <TrendChart
        population="LAND"
        trend={[
          { date: "2026-11-01", rate: 0.667, basis: "OWNER_KNOWN" },
          { date: "2026-11-28", rate: 2 / 11, basis: "ALL" },
        ]}
      />,
    );
    const table = screen.getByRole("table", { name: /추이/ });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("2026년 11월 1일66.7%이전 방식(소유자 확인된 곳 기준)");
    expect(rows[1]).toHaveTextContent("2026년 11월 28일18.2%의사 확인 기준 동의율");
    expect(screen.getByTestId("trend-legend-LAND")).toHaveTextContent("이전 방식(소유자 확인된 곳 기준)");
  });

  it("(S) a single full-basis point still renders the chart and a one-row table", async () => {
    render(<TrendChart population="BUILDING" trend={[{ date: "2026-11-28", rate: 116 / 245, basis: "ALL" }]} />);
    const table = screen.getByRole("table", { name: /추이/ });
    expect(within(table).getAllByRole("row")).toHaveLength(2);
    expect(within(table).getByText("47.3%")).toBeInTheDocument();
    expect(await screen.findByTestId("echart")).toBeInTheDocument();
  });

  it("(user decision) the public page has no 건축물 유형별 chart", async () => {
    mockSummary(base);
    renderPage();
    await screen.findByTestId("hero-BUILDING");
    expect(screen.queryByText("건축물 유형별")).toBeNull();
    expect(screen.queryByRole("table", { name: /건축물 유형별/ })).toBeNull();
  });
});

describe("PublicDashboard", () => {
  it("fetches only the public summary with a plain GET", async () => {
    const fetchMock = mockSummary(base);
    renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/public/summary");
    expect((fetchMock.mock.calls[0]![1] as RequestInit).method).toBe("GET");
  });

  it("banner for MOCK and NONE data_source", async () => {
    mockSummary({ ...base, data_source: "MOCK" });
    const first = renderPage();
    expect(await screen.findByText("시험 데이터입니다 — 실제 현황이 아닙니다")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "데이터 안내" })).toHaveTextContent("시험 데이터입니다");
    first.unmount();
    mockSummary({ ...base, data_source: "NONE" });
    renderPage();
    expect(await screen.findByText("집계 대상 데이터가 아직 없습니다")).toBeInTheDocument();
  });

  it("no banner for REAL", async () => {
    mockSummary(base);
    renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(screen.queryByText(/시험 데이터/)).toBeNull();
    expect(screen.queryByText(/집계 대상 데이터가 아직 없습니다/)).toBeNull();
  });

  it("(M) one hero: a provisional result shows the 의사 확인 기준 rate labelled 잠정, never the provisional official number", async () => {
    mockSummary(base);
    renderPage();
    const hero = (await screen.findByRole("heading", { name: "건물 동의율" })).closest("section")!;
    expect(hero).toBe(screen.getByTestId("hero-BUILDING"));
    expect(hero).toHaveTextContent("44.4%");
    // the basis is only in the bar's accessible name (no visible line); the 잠정 chip stays
    expect(within(hero).getByRole("progressbar")).toHaveAccessibleName("건물 동의율 — 의사 확인 기준 · 잠정");
    expect(hero).not.toHaveTextContent("의사 확인 기준 · 잠정");
    expect(within(hero).getByTestId("status-chip-BUILDING")).toHaveTextContent(/^잠정$/);
    // the provisional 공식(잠정) figure (30.0%) is not shown: no such card, not in the hero
    expect(hero).not.toHaveTextContent("30.0%");
    expect(screen.queryByText(/공식\(잠정\)/)).toBeNull();
    expect(screen.getAllByRole("progressbar")).toHaveLength(1);
  });

  it("explains null rates when counts are suppressed, never 0%", async () => {
    mockSummary({
      ...base,
      intent_rate: null,
      official_rate: null,
      voter_units: null,
      counts: { ...base.counts, agree: { suppressed: true, lt: 5 }, pending: { suppressed: true, lt: 5 } },
    });
    renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    // (K) withheld (small cells), not "no data": the hero says 일부 집계 비공개 with the reason
    expect(screen.getAllByText("일부 집계 비공개").length).toBe(1);
    expect(screen.getAllByText(/5 미만 구간이 있어 비율을 표시하지 않습니다/).length).toBe(1);
    expect(screen.getAllByText(/개인 식별 방지를 위해 표시하지 않습니다/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
  });

  it("(user decision) no '현황 읽는 법' card: neither the guide nor the basis_note disclosure is on the page", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: true, media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockSummary(base);
    renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(screen.queryByRole("heading", { name: "현황 읽는 법", hidden: true })).toBeNull();
    expect(screen.queryByText("산정 기준 보기")).toBeNull();
    expect(screen.queryByText(/테스트 정의 문장/)).toBeNull(); // basis_note stays in the API, not on the page
    expect(document.body).not.toHaveTextContent("읽는 법");
  });

  it('dates formatted with "—" fallback', async () => {
    mockSummary(base);
    const first = renderPage();
    await screen.findByText("산정 기준일");
    expect(screen.getByText("산정 기준일").parentElement).toHaveTextContent("2026년 11월 20일");
    expect(screen.getByText("2026년 11월 26일 12:04")).toBeInTheDocument(); // 03:04Z = 12:04 KST
    first.unmount();
    mockSummary({ ...base, as_of: null, updated_at: null });
    renderPage();
    await screen.findByText("산정 기준일");
    expect(screen.getByText("산정 기준일").parentElement).toHaveTextContent("—");
    expect(screen.getByText("마지막 갱신").parentElement).toHaveTextContent("—");
  });

  it("no mutate controls on the page (no form/input/button except retry)", async () => {
    mockSummary(base);
    const { container } = renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(container.querySelector("form, input, textarea, select")).toBeNull();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(container.querySelector('a[href*="admin"]')).toBeNull();
  });

  it("error state with retry", async () => {
    const fn = vi
      .fn()
      .mockImplementationOnce(() => Promise.resolve(json({ detail: "x" }, 500)))
      .mockImplementation(() => Promise.resolve(json(S(base))));
    vi.stubGlobal("fetch", fn);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("불러오지 못했습니다");
    const buttons = screen.getAllByRole("button");
    expect(buttons).toHaveLength(1);
    await userEvent.click(buttons[0]!);
    await waitFor(() => expect(screen.getByRole("heading", { name: "건물 동의율" })).toBeInTheDocument());
  });

  it("429 asks to try again later", async () => {
    mockFetch({ detail: "rate_limited" }, 429);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("잠시 후 다시 시도해 주세요");
  });
});

describe("review fixes", () => {
  it("UNAVAILABLE with a stray number shows 산정 불가, no progressbar and no percentage (RateBar)", () => {
    render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={0.42} status="UNAVAILABLE" reason="대상 확정 전" />);
    expect(screen.getByText("산정 불가")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("UNAVAILABLE with stray rates never presents them (page)", async () => {
    mockSummary({ ...base, official_status: "UNAVAILABLE", official_rate: 0.42, intent_rate: 0.5, voter_units: 3 });
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(hero).toHaveTextContent("산정 불가(검증 전)");
    expect(hero).not.toHaveTextContent("42.0%");
    expect(hero).not.toHaveTextContent("50.0%");
    expect(hero).not.toHaveTextContent("공식 동의율");
    expect(within(hero).queryByRole("progressbar")).toBeNull();
  });

  it("PROVISIONAL with a null rate (nothing hidden) shows 산정 불가(검증 전) and a reason", async () => {
    mockSummary({ ...base, intent_rate: null, official_rate: null });
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(within(hero).getByText("산정 불가(검증 전)")).toBeInTheDocument(); // (K) the unverified state
    expect(within(hero).queryByTestId("achieved-basis")).toBeNull();
    expect(hero).toHaveTextContent("현재 산정할 수 없습니다");
    expect(within(hero).queryByRole("progressbar")).toBeNull();
  });

  it("(M) OFFICIAL with a number: the 공식 rate is the 달성 figure; nothing extra under it (user decision)", async () => {
    mockSummary({ ...base, official_status: "OFFICIAL", official_rate: 0.7, target_ratio: 0.75, additional_needed: 5 });
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(hero).toHaveTextContent("70.0%");
    expect(within(hero).queryByTestId("achieved-basis")).toBeNull();
    expect(hero).not.toHaveTextContent("44.4%");
    expect(within(hero).getByTestId("status-chip-BUILDING")).toHaveTextContent(/^공식$/);
    expect(screen.getByRole("progressbar")).toHaveAccessibleName("건물 동의율 — 공식 동의율");
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "70");
  });

  it("banner for MIXED data_source", async () => {
    mockSummary({ ...base, data_source: "MIXED" });
    renderPage();
    expect(await screen.findByText("시험 데이터입니다 — 실제 현황이 아닙니다")).toBeInTheDocument();
  });

  it("banner live region is in the DOM before data arrives, empty for REAL, and filled in place", async () => {
    let resolve!: (r: Response) => void;
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => new Promise<Response>((r) => (resolve = r))));
    renderPage();
    const region = screen.getByRole("status", { name: "데이터 안내" });
    expect(region).toBeEmptyDOMElement();
    expect(region).toHaveAttribute("aria-live", "polite");
    resolve(json(S({ ...base, data_source: "MOCK" })));
    await screen.findByText("시험 데이터입니다 — 실제 현황이 아닙니다");
    expect(screen.getByRole("status", { name: "데이터 안내" })).toBe(region);
  });

  it("banner region stays empty for REAL", async () => {
    mockSummary(base);
    renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(screen.getByRole("status", { name: "데이터 안내" })).toBeEmptyDOMElement();
  });

  it("a legitimate 0 count renders 0, not — or '0 미만'", () => {
    render(<ConsentComposition counts={{ ...base.counts, pending: 0 }} />);
    const li = screen.getByText("보류").closest("li")!;
    expect(li).toHaveTextContent(/^보류0$/); // no share is shown for 0
    expect(li).not.toHaveTextContent("미만");
    render(<KpiCards data={S({ ...base, additional_needed: 0 })} />);
    expect(screen.getByText("건물 추가 필요 동의").closest("li")).toHaveTextContent(/^건물 추가 필요 동의0$/);
  });

  it("query options poll every 30 s and refetch on window focus", () => {
    expect(publicSummaryOptions.refetchInterval).toBe(30000);
    expect(publicSummaryOptions.refetchOnWindowFocus).toBe(true);
    expect(publicSummaryOptions.queryKey).toEqual(["public", "summary"]);
  });
});

describe("(H) public redesign", () => {
  it("composition: a segmented bar with every share when all cells are numbers; separate 미확인 and 보류", () => {
    render(<ConsentComposition counts={base.counts} />);
    const bar = screen.getByTestId("composition-bar");
    expect(bar).toHaveAccessibleName(/동의 40 \(44\.4%\), 비동의 20 \(22\.2%\), 보류 15 \(16\.7%\), 미확인 15 \(16\.7%\)/);
    expect(screen.getByText("동의").closest("li")).toHaveTextContent("44.4%");
    expect(screen.getByText("보류").closest("li")).not.toBe(screen.getByText("미확인").closest("li"));
  });

  it("empty DB: a designed empty state, 산정 불가 and no 0%", async () => {
    mockSummary({
      ...base, voter_units: null, data_source: "NONE", intent_rate: null, official_rate: null, official_status: "UNAVAILABLE",
      target_ratio: null, counts: { agree: 0, agree_incomplete_joint: 0, disagree: 0, pending: 0, unknown: 0 }, trend: [], by_housing_type: [],
      households: null, households_unknown_buildings: 113, dwellings: null, dwellings_unknown_buildings: 113, parcels: 151, buildings: 113,
    });
    renderPage();
    // (0012) both rate cards are in the empty state (no data at all)
    const empties = await screen.findAllByTestId("empty-state");
    expect(empties).toHaveLength(2);
    expect(empties[0]).toHaveTextContent("아직 집계할 자료가 없습니다");
    expect(screen.getAllByText("아직 자료 없음").length).toBe(2); // (K) the empty state, not 산정 불가
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
    expect(screen.queryByTestId("composition-bar")).toBeNull();
    expect(screen.getByText("전체 필지").parentElement).toHaveTextContent("151");
    expect(screen.getByText("건축물대장 기준 세대수").parentElement).toHaveTextContent("113건 미확인");
  });

  it("(M) the 목표 marker appears only with an approved policy target and a 달성 figure", async () => {
    mockSummary(base); // PROVISIONAL with the approved target 3/4
    const first = renderPage();
    expect(await screen.findByTestId("target-marker")).toHaveTextContent("목표 75%");
    first.unmount();
    mockSummary({ ...base, target: null, target_ratio: 0.5 }); // a stray float is never used as the target
    const second = renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(screen.queryByTestId("target-marker")).toBeNull();
    second.unmount();
    mockSummary({ ...base, official_status: "UNAVAILABLE", official_rate: null, intent_rate: null });
    renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(screen.queryByTestId("target-marker")).toBeNull();
    expect(screen.getByTestId("target-percent-BUILDING")).toHaveTextContent(/^75%$/); // the policy itself stays (percent only)
  });

  it("UNAVAILABLE official card shows a 미확정 chip (never 잠정/공식)", () => {
    render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={null} status="UNAVAILABLE" />);
    expect(screen.getByText("미확정")).toBeInTheDocument();
  });

  it("(S) the public hero shows no '공식 동의율이 아닌 이유' box and no provisional no-verdict paragraph; the 잠정 chip stays", async () => {
    mockSummary({ ...base, provisional_reasons: ["편입 필지 목록 미확인 (잠정)", "소유권 미확인 4건"],
      __land: { voter_units: 20, counts: { agree: 8, disagree: 4, pending: 4, unknown: 4 }, intent_rate: 0.4, status: "PROVISIONAL",
        target: { num: 3, den: 10, op: "GTE" }, provisional_reasons: ["편입 필지 목록 미확인 (잠정)"] } });
    renderPage();
    for (const id of ["hero-BUILDING", "hero-LAND"]) {
      const h = await screen.findByTestId(id);
      expect(within(h).queryByTestId("provisional-reasons")).toBeNull();
      expect(h).not.toHaveTextContent("공식 동의율이 아닌 이유");
      expect(h).not.toHaveTextContent("편입 필지 목록 미확인");
      expect(h).not.toHaveTextContent("잠정 수치라 목표 도달 여부는 판단하지 않습니다");
    }
    expect(screen.getByTestId("status-chip-BUILDING")).toHaveTextContent("잠정");
    expect(screen.getByTestId("status-chip-LAND")).toHaveTextContent("잠정");
  });

  it("(S) unassigned assets: the headline is the lower bound with its caption, the owner-known rate is the second line", async () => {
    mockSummary({ ...base, unassigned_assets: 108, rate_all: 116 / 245,
      __land: { voter_units: 3, counts: { agree: 2, disagree: 0, pending: 0, unknown: 1 }, intent_rate: 2 / 3, status: "PROVISIONAL",
        unassigned_assets: 10, rate_all: 2 / 13, land_basis: "BUILDINGLESS" } });
    renderPage();
    const b = await screen.findByTestId("hero-BUILDING");
    expect(within(b).getByTestId("hero-figure-BUILDING")).toHaveTextContent("47.3%");
    // user decision: the public hero shows the lower-bound figure only, without the two explanatory lines
    expect(within(b).queryByTestId("lower-bound-caption-BUILDING")).toBeNull();
    expect(within(b).queryByTestId("assigned-rate-BUILDING")).toBeNull();
    const l = screen.getByTestId("hero-LAND");
    expect(within(l).getByTestId("hero-figure-LAND")).toHaveTextContent("15.4%"); // 2 of 13
    expect(within(l).queryByTestId("lower-bound-caption-LAND")).toBeNull();
    expect(within(l).queryByTestId("assigned-rate-LAND")).toBeNull();
    expect(l).not.toHaveTextContent("각각 미확인 1명으로 계산한 최소 수치");
    expect(l).not.toHaveTextContent("소유자가 확인된");
    expect(within(l).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "15.4");
  });

  it("(S) nothing unassigned: the owner-known rate is the headline, no caption", async () => {
    mockSummary({ ...base, unassigned_assets: 0, rate_all: 0.444 });
    renderPage();
    const b = await screen.findByTestId("hero-BUILDING");
    expect(within(b).getByTestId("hero-figure-BUILDING")).toHaveTextContent("44.4%");
    expect(within(b).queryByTestId("lower-bound-caption-BUILDING")).toBeNull();
  });

  it("(S) owner-unknown assets only (no owner-known unit): 산정 불가 with the count, never a 0% headline", async () => {
    mockSummary({ ...base, __land: { voter_units: 0, status: "UNAVAILABLE", intent_rate: null, unassigned_assets: 13, rate_all: 0, land_basis: "BUILDINGLESS" } });
    renderPage();
    const l = await screen.findByTestId("hero-LAND");
    expect(within(l).queryByTestId("hero-figure-LAND")).toBeNull();
    expect(within(l).getByTestId("unassigned-only-LAND")).toHaveTextContent("소유자 미지정 13곳 · 소유자가 확인된 곳이 아직 없습니다");
    expect(l).not.toHaveTextContent(/(^|\s)0(\.0)?%/);
  });

  it("(S) rate withheld by the small-cell rule: the unassigned count shows, but it never claims that no owner is known", async () => {
    mockSummary({
      ...base, voter_units: null, status: "PROVISIONAL", intent_rate: null, rate_all: null, unassigned_assets: 108,
      counts: { agree: 116, agree_incomplete_joint: 0, disagree: 16, pending: { suppressed: true, lt: 5 }, unknown: { suppressed: true, lt: 5 } },
    });
    renderPage();
    const b = await screen.findByTestId("hero-BUILDING");
    expect(within(b).getByTestId("hero-headline")).toHaveTextContent("일부 집계 비공개");
    const note = within(b).getByTestId("unassigned-only-BUILDING");
    expect(note).toHaveTextContent("소유자 미지정 108곳");
    expect(note).not.toHaveTextContent("소유자가 확인된 곳이 아직 없습니다");
  });

  it("header: 주거환경개선지구 해제 동의현황 and the link-only note (no reading guide any more)", async () => {
    mockSummary(base);
    renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(screen.getByText("주거환경개선지구 해제 동의현황")).toBeInTheDocument();
    expect(screen.queryByText(/정비구역 해제 동의현황/)).toBeNull();
    expect(screen.getByText(/링크로만 공개되는 현황/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "현황 읽는 법", hidden: true })).toBeNull();
    // the short 미확인 ≠ 비동의 note stays with each composition
    expect(screen.getAllByText("미확인은 비동의가 아니며, 보류와도 다릅니다.", { exact: true }).length).toBe(2);
  });

  it("(S, full basis) details and KPI cards use the headline's population: 미확인 includes the owner-unknown assets", async () => {
    mockSummary({ ...base, voter_units: 137, counts: { agree: 116, agree_incomplete_joint: 0, disagree: 16, pending: 4, unknown: 1 },
      intent_rate: 116 / 137, unassigned_assets: 108, rate_all: 116 / 245,
      __land: { voter_units: 3, counts: { agree: 2, disagree: 0, pending: 0, unknown: 1 }, intent_rate: 2 / 3, status: "PROVISIONAL",
        unassigned_assets: 8, rate_all: 2 / 11, land_basis: "BUILDINGLESS" } });
    renderPage();
    expect(within(await screen.findByTestId("hero-BUILDING")).getByTestId("hero-figure-BUILDING")).toHaveTextContent("47.3%");
    const comp = screen.getByRole("heading", { name: "건물 동의율 동의 현황", hidden: true }).closest("section")!;
    expect(comp).toHaveTextContent("동의 대상 245단위");
    expect(within(comp).getByTestId("composition-bar")).toHaveAccessibleName(
      "건물 동의율 동의 현황 구성: 동의 116 (47.3%), 비동의 16 (6.5%), 보류 4 (1.6%), 미확인 109 (44.5%)",
    );
    expect(within(comp).getByText("미확인").closest("li")).toHaveTextContent("10944.5%");
    // user decision: no explanatory line about the unassigned part on the public page
    expect(comp).not.toHaveTextContent("소유자 미지정");
    expect(comp).not.toHaveTextContent("137");
    const land = screen.getByRole("heading", { name: "토지 동의율 동의 현황", hidden: true }).closest("section")!;
    expect(land).toHaveTextContent("동의 대상 11명(단위)");
    expect(within(land).getByText("동의").closest("li")).toHaveTextContent("218.2%"); // = the headline 18.2%
    const kpis = screen.getByRole("list", { name: "대상 규모", hidden: true });
    expect(within(kpis).getByText("건물 동의 대상").closest("li")).toHaveTextContent(/^건물 동의 대상245$/);
    expect(within(kpis).getByText("토지 동의 대상").closest("li")).toHaveTextContent(/^토지 동의 대상11$/);
    expect(within(kpis).getByText("건물 추가 필요 동의").closest("li")).toHaveTextContent("—"); // not OFFICIAL
    expect(document.body).not.toHaveTextContent("84.7%");
  });

  it("(S, full basis) a hidden unassigned count ({lt}) keeps the owner-known figures and the existing note", async () => {
    mockSummary({ ...base, unassigned_assets: { suppressed: true, lt: 5 }, rate_all: null });
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(within(hero).getByTestId("hero-figure-BUILDING")).toHaveTextContent("44.4%");
    expect(within(hero).getByTestId("lower-bound-caption-BUILDING")).toHaveTextContent("소유자 미지정 5 미만 곳은 포함하지 않음");
    const comp = screen.getByRole("heading", { name: "건물 동의율 동의 현황", hidden: true }).closest("section")!;
    expect(comp).toHaveTextContent("동의 대상 90단위");
    expect(within(comp).getByText("미확인").closest("li")).toHaveTextContent("1516.7%");
    expect(within(screen.getByRole("list", { name: "대상 규모", hidden: true })).getByText("건물 동의 대상").closest("li")).toHaveTextContent(/90$/);
  });

  it("(S, full basis) OFFICIAL keeps the owner-known population even with a stray unassigned count", async () => {
    mockSummary({ ...base, official_status: "OFFICIAL", official_rate: 0.4, unassigned_assets: 50, rate_all: 0.2 });
    renderPage();
    await screen.findByTestId("hero-BUILDING");
    const comp = screen.getByRole("heading", { name: "건물 동의율 동의 현황", hidden: true }).closest("section")!;
    expect(comp).toHaveTextContent("동의 대상 90단위");
    expect(within(comp).getByText("미확인").closest("li")).toHaveTextContent(/^.*미확인1516\.7%$/);
  });
});

describe("(I) honest household metrics", () => {
  it("register cards carry the ⓘ note (with the 0-valued building count) and never claim actual 세대수", () => {
    render(<KpiCards data={S({ ...base, households: 125, households_zero_buildings: 83, dwellings: 124 })} />);
    const hh = screen.getByText("건축물대장 기준 세대수").parentElement!;
    expect(hh).toHaveTextContent("125");
    expect(hh).toHaveTextContent("대장에 0 또는 빈 값인 단독주택이 있어 실제 세대수와 다를 수 있습니다");
    expect(hh).toHaveTextContent("0으로 적힌 건축물 83개");
    expect(screen.getByText("건축물대장 기준 가구수").parentElement).toHaveTextContent("실제 세대수와 다를 수 있습니다");
    expect(screen.queryByText(/^세대수$/)).toBeNull();
    expect(screen.queryByText(/실제 세대수 \d/)).toBeNull();
  });

  it("전유부(호) 수: total imported 호 with the buildings it covers; — when none imported", () => {
    const { unmount } = render(<KpiCards data={S({ ...base, exclusive_units: 148, exclusive_units_buildings: 19 })} />);
    const li = screen.getByText("전유부(호) 수").parentElement!;
    expect(li.querySelector("p:nth-of-type(2)")).toHaveTextContent(/^148$/);
    expect(li).toHaveTextContent("호 목록을 가져온 건축물 19개 기준 · 주거용이 아닌 호가 포함될 수 있음");
    unmount();
    render(<KpiCards data={S({ ...base, exclusive_units: null, exclusive_units_buildings: 0 })} />);
    const none = screen.getByText("전유부(호) 수").parentElement!;
    expect(none.querySelector("p:nth-of-type(2)")).toHaveTextContent(/^—$/);
    expect(none).toHaveTextContent("호 목록을 아직 가져오지 않았습니다");
  });
});

describe("(K) three headline states and the target row", () => {
  // the user's real case: 동의 45, 비동의 / 보류 hidden (5 미만), 미확인 0
  const USER = {
    ...base, intent_rate: null, official_rate: null, voter_units: null, official_status: "PROVISIONAL" as const, target_ratio: null,
    counts: { agree: 45, agree_incomplete_joint: 0, disagree: { suppressed: true as const, lt: 5 }, pending: { suppressed: true as const, lt: 5 }, unknown: 0 },
  };

  it("withheld: '일부 집계 비공개' with the reason, the visible 동의 count prominent, no hidden cell, no 0%", async () => {
    mockSummary(USER);
    renderPage();
    const a = (await screen.findByRole("heading", { name: "건물 동의율" })).closest("section")!;
    expect(within(a).getByText("일부 집계 비공개")).toBeInTheDocument();
    expect(within(a).getByTestId("status-chip-BUILDING")).toHaveTextContent("잠정");
    expect(within(a).getByText(/5 미만 구간이 있어/)).toBeInTheDocument();
    expect(screen.queryByTestId("rate-band")).toBeNull(); // no band unless the API sends one
    expect(within(a).getByTestId("visible-agree")).toHaveTextContent("동의 확인 45건");
    expect(screen.getAllByText("5 미만").length).toBeGreaterThanOrEqual(2); // hidden cells stay "5 미만"
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("(M) no target -> a quiet line in the hero, no 목표 block and no marker; a target -> both", async () => {
    mockSummary({ ...USER, target: null });
    const first = renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(within(hero).getByTestId("target-pending-BUILDING")).toHaveTextContent("목표 동의율은 정책 승인 후 표시됩니다");
    expect(within(hero).queryByRole("heading", { name: "목표 동의율" })).toBeNull();
    expect(screen.queryByTestId("target-block-BUILDING")).toBeNull();
    expect(screen.queryByTestId("target-marker")).toBeNull();
    first.unmount();
    mockSummary(base); // PROVISIONAL with the approved target and rates
    renderPage();
    expect(await screen.findByTestId("target-percent-BUILDING")).toHaveTextContent(/^75%$/);
    expect(screen.getByTestId("target-block-BUILDING")).not.toHaveTextContent(/분의|이상|초과/); // user decision: percent only
    expect(screen.getByTestId("target-block-BUILDING")).not.toHaveTextContent("승인된 정책 기준"); // user decision: no caption
    expect(screen.getByTestId("target-marker")).toBeInTheDocument();
    expect(screen.queryByTestId("target-pending-BUILDING")).toBeNull();
  });

  it("rateStates: rate / empty / withheld / unverified", async () => {
    const { rateStates } = await import("@/components/public/PublicDashboard");
    expect(rateStates(S(base).building, "REAL")).toEqual({ intent: "rate", official: "rate" });
    expect(rateStates(S(USER).building, "REAL")).toEqual({ intent: "withheld", official: "withheld" });
    expect(rateStates(S({ ...base, official_rate: null }).building, "REAL")).toEqual({ intent: "rate", official: "unverified" });
    expect(rateStates(S({ ...base, intent_rate: null, official_rate: null, voter_units: 0, counts: { agree: 0, agree_incomplete_joint: 0, disagree: 0, pending: 0, unknown: 0 } }).building, "REAL"))
      .toEqual({ intent: "empty", official: "empty" });
  });
});

describe("(M) one hero: 달성 동의율 and 목표 동의율", () => {
  const OFFICIAL: Old = {
    ...base, official_status: "OFFICIAL", intent_rate: 172 / 268, official_rate: 0.612, target_ratio: 0.75, additional_needed: 37, provisional_reasons: [],
  };
  const WITHHELD: Old = {
    ...base, intent_rate: null, official_rate: null, voter_units: null,
    counts: { agree: 45, agree_incomplete_joint: 0, disagree: { suppressed: true, lt: 5 }, pending: { suppressed: true, lt: 5 }, unknown: 0 },
  };

  it("target formatting: percent only on the public hero ('약' for non-exact), meaning kept for screen readers", async () => {
    const { formatFraction, formatTargetPercent, targetAriaText, targetOpWord } = await import("@/lib/public");
    expect(formatFraction({ num: 3, den: 4, op: "GTE" })).toBe("4분의 3");
    expect(targetOpWord({ num: 3, den: 4, op: "GTE" })).toBe("이상");
    expect(targetOpWord({ num: 1, den: 2, op: "GT" })).toBe("초과");
    expect(formatTargetPercent({ num: 3, den: 4, op: "GTE" })).toBe("75%");
    expect(formatTargetPercent({ num: 2, den: 3, op: "GTE" })).toBe("약 66.7%");
    expect(formatTargetPercent({ num: 1, den: 2, op: "GT" })).toBe("50%");
    expect(targetAriaText({ num: 3, den: 4, op: "GTE" })).toBe("목표 75% 이상");
    expect(targetAriaText({ num: 2, den: 3, op: "GT" })).toBe("목표 약 66.7% 초과");
  });

  it("OFFICIAL with a target: the gap line 목표까지 n%p and the additional count", async () => {
    mockSummary(OFFICIAL);
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(hero).toHaveTextContent("61.2%");
    expect(within(hero).getByTestId("target-gap")).toHaveTextContent("목표까지 13.8%p");
    expect(within(hero).getByTestId("target-gap")).toHaveTextContent("추가 동의 37건 필요");
    expect(within(hero).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "61.2%, 목표 75% 이상"); // the meaning (이상) for screen readers
  });

  it("OFFICIAL at the target says 도달 (공식); a provisional number never gets a verdict", async () => {
    mockSummary({ ...OFFICIAL, official_rate: 0.8, additional_needed: 0 });
    const first = renderPage();
    expect(await screen.findByTestId("target-gap")).toHaveTextContent(/^목표 도달 \(공식\)$/);
    first.unmount();
    mockSummary({ ...base, intent_rate: 0.9 }); // PROVISIONAL above the target
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(within(hero).queryByTestId("target-gap")).toBeNull();
    expect(within(hero).queryByTestId("no-verdict")).toBeNull(); // (S) the 잠정 chip says it; no paragraph
    expect(hero).not.toHaveTextContent(/목표까지|도달 \(공식\)|미달/);
  });

  it("GT target: 초과 wording and equality is not reached", async () => {
    mockSummary({ ...OFFICIAL, official_rate: 0.5, additional_needed: null, target: { num: 1, den: 2, op: "GT" } });
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(within(hero).getByTestId("target-percent-BUILDING")).toHaveTextContent(/^50%$/);
    expect(within(hero).getByRole("progressbar")).toHaveAttribute("aria-valuetext", expect.stringContaining("목표 50% 초과")); // 초과 stays for screen readers
    expect(within(hero).getByTestId("target-gap")).toHaveTextContent("목표까지 0.1%p 미만");
  });

  it("withheld + band: '45% 이상' beside the visible count, never an exact rate and no bar", async () => {
    mockSummary({ ...WITHHELD, intent_rate_band: 45 });
    renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    expect(within(hero).getByText("일부 집계 비공개")).toBeInTheDocument();
    expect(within(hero).getByTestId("visible-agree")).toHaveTextContent("동의 확인 45건");
    expect(within(hero).getByTestId("rate-band")).toHaveTextContent("45% 이상");
    expect(within(hero).getByTestId("rate-band")).toHaveTextContent("정확한 비율이 아닙니다");
    expect(hero).not.toHaveTextContent(/\d+\.\d%/);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getAllByText("5 미만").length).toBeGreaterThanOrEqual(2); // hidden cells keep their labels
  });

  it("a band is shown only in the withheld state", async () => {
    mockSummary({ ...base, intent_rate_band: 45 }); // a stray band next to a real rate is ignored
    renderPage();
    await screen.findByTestId("hero-BUILDING");
    expect(screen.queryByTestId("rate-band")).toBeNull();
  });

  it("everything else sits in a '자세한 현황 보기' disclosure below the hero, collapsed without a desktop match", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockSummary(base);
    const { container } = renderPage();
    const hero = await screen.findByTestId("hero-BUILDING");
    const details = screen.getByTestId("details") as HTMLDetailsElement;
    expect(details.tagName).toBe("DETAILS");
    expect(details.open).toBe(false);
    expect(within(details).getByText("자세한 현황 보기").closest("summary")).not.toBeNull();
    // hero first, then the disclosure
    expect(hero.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    for (const inside of [
      within(details).getByRole("heading", { name: "건물 동의율 동의 현황", hidden: true }),
      within(details).getByRole("heading", { name: "토지 동의율 동의 현황", hidden: true }),
      within(details).getByText("건축물대장 기준 세대수"),
      within(details).getByText("전유부(호) 수"),
      within(details).getByText("건물 동의율 — 의사 확인 기준 추이"),
      within(details).getByText("토지 동의율 — 의사 확인 기준 추이"),
    ]) {
      expect(details.contains(inside)).toBe(true);
    }
    expect(hero).not.toHaveTextContent("전체 필지");
    expect(container.querySelector("button")).toBeNull();
  });

  it("the disclosure starts open on desktop and the reader's toggle survives a re-render", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("1024px"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockSummary(base);
    renderPage();
    await screen.findByTestId("hero-BUILDING");
    const details = screen.getByTestId("details") as HTMLDetailsElement;
    expect(details.open).toBe(true);
    await userEvent.click(within(details).getByText("자세한 현황 보기"));
    await waitFor(() => expect(details.open).toBe(false));
  });
});

describe("operator decision: PUBLIC_MIN_CELL=1 (no small-cell hiding)", () => {
  it("shows the exact rate and small counts, and no stray '5 미만' wording anywhere", async () => {
    mockSummary({
      ...base, min_cell: 1, intent_rate: 0.9, voter_units: 50,
      counts: { agree: 45, agree_incomplete_joint: 0, disagree: 2, pending: 3, unknown: 0 },
      by_housing_type: [{ type: "단독주택", count: 83 }, { type: "기타", count: 2 }],
    });
    const { container } = renderPage();
    await screen.findByRole("heading", { name: "건물 동의율" });
    expect(container.textContent).not.toMatch(/\d+\s*미만/);
    expect(screen.queryByText(/일부 집계 비공개/)).toBeNull();
    const comp = screen.getByRole("heading", { name: "건물 동의율 동의 현황", hidden: true }).closest("section")!;
    expect(within(comp).getByText("비동의").closest("li")).toHaveTextContent("2");
    expect(within(comp).getByText("보류").closest("li")).toHaveTextContent("3");
  });
});


describe("(0012) two rate cards: 건물 동의율 and 토지 동의율", () => {
  it("both cards side by side, each with its own figure, status, target and reasons; never a combined rate", async () => {
    mockSummary({
      ...base,
      __land: {
        voter_units: 20, counts: { agree: 8, disagree: 4, pending: 4, unknown: 4 }, intent_rate: 0.4, official_rate: 0.4,
        status: "OFFICIAL", target: { num: 3, den: 10, op: "GTE" }, target_ratio: 0.3, additional_needed: 0, provisional_reasons: [],
      },
    });
    renderPage();
    const b = await screen.findByTestId("hero-BUILDING");
    const l = screen.getByTestId("hero-LAND");
    expect(within(b).getByRole("heading", { level: 3 })).toHaveTextContent("건물 동의율");
    expect(within(l).getByRole("heading", { level: 3 })).toHaveTextContent("토지 동의율");
    expect(within(b).getByTestId("status-chip-BUILDING")).toHaveTextContent(/^잠정$/);
    expect(within(l).getByTestId("status-chip-LAND")).toHaveTextContent(/^공식$/);
    expect(within(b).getByTestId("target-percent-BUILDING")).toHaveTextContent(/^75%$/);
    expect(within(l).getByTestId("target-percent-LAND")).toHaveTextContent(/^30%$/);
    // the marker per card: the building's 75% (provisional still shows its approved target), the land's 30%
    expect(within(l).getByTestId("target-marker")).toHaveTextContent("목표 30%");
    expect(within(l).getByTestId("target-gap")).toHaveTextContent("목표 도달 (공식)");
    expect(within(b).queryByTestId("target-gap")).toBeNull(); // provisional: no verdict
    // the basis (의사 확인 기준 · 잠정 / 공식) is kept for screen readers in the bar's name only
    expect(within(b).getByRole("progressbar")).toHaveAccessibleName("건물 동의율 — 의사 확인 기준 · 잠정");
    expect(within(l).getByRole("progressbar")).toHaveAccessibleName("토지 동의율 — 공식 동의율");
  });

  it("one target missing: the land card says so in words, no marker, and its reason is listed", async () => {
    mockSummary({
      ...base,
      __land: { voter_units: 20, counts: { agree: 8, disagree: 4, pending: 4, unknown: 4 }, intent_rate: 0.4, status: "PROVISIONAL",
        target: null, provisional_reasons: ["토지 목표 동의율 미설정 (잠정)"] },
    });
    renderPage();
    const l = await screen.findByTestId("hero-LAND");
    expect(within(l).getByTestId("target-pending-LAND")).toHaveTextContent("토지 목표 동의율은 정책에서 정해지면 표시됩니다");
    expect(within(l).queryByTestId("target-marker")).toBeNull();
    expect(within(l).queryByTestId("provisional-reasons")).toBeNull(); // (S) reasons are admin-only
    expect(within(screen.getByTestId("hero-BUILDING")).getByTestId("target-marker")).toBeInTheDocument();
  });

  it("(0014) the public page carries no explanatory line about the PUBLIC-owner exclusion (the reading guide was removed)", async () => {
    mockSummary({ ...base, public_agency_excluded: true });
    renderPage();
    await screen.findByTestId("hero-BUILDING");
    expect(document.body).not.toHaveTextContent("국·공유지 소유자는 정책에 따라");
    expect(document.body).not.toHaveTextContent("현황 읽는 법");
  });

  it("(0013) the land card says which parcels it covers: building-less by default, all lots when the policy says so", async () => {
    mockSummary({ ...base, __land: { land_basis: "BUILDINGLESS" } });
    const first = renderPage();
    expect(await screen.findByTestId("hero-basis-LAND")).toHaveTextContent("건물이 없는 토지의 소유자 동의율 · 소유자 수 기준");
    expect(screen.getByTestId("hero-basis-BUILDING")).toHaveTextContent("건물·호 소유자 기준");
    first.unmount();
    mockSummary({ ...base, __land: { land_basis: "ALL_LOTS" } });
    renderPage();
    expect(await screen.findByTestId("hero-basis-LAND")).toHaveTextContent("건물이 서 있는 필지의 토지 소유자 포함");
  });

  it("(0013) a land rate with no unit (no building-less parcel has an owner) is 산정 불가, never 0% or '아직 자료 없음'", async () => {
    mockSummary({ ...base, __land: { voter_units: 0, status: "UNAVAILABLE", intent_rate: null, land_basis: "BUILDINGLESS" } });
    renderPage();
    const l = await screen.findByTestId("hero-LAND");
    expect(within(l).getByTestId("hero-headline")).toHaveTextContent(/^산정 불가$/);
    expect(l).toHaveTextContent("건물이 없는 토지에 지정된 소유자가 아직 없어 토지 동의율을 계산할 수 없습니다");
    expect(l).not.toHaveTextContent("아직 자료 없음");
    expect(l).not.toHaveTextContent(/(^|\s)0(\.0)?%/);
    expect(within(screen.getByTestId("hero-BUILDING")).getByTestId("hero-figure-BUILDING")).toHaveTextContent("44.4%");
  });

  it("an outdated result (before recalculation) is unavailable in both cards with the reason, never 0%", async () => {
    const reasons = ["재계산 전 이전 결과 (잠정)"];
    mockSummary({ ...base, voter_units: null, intent_rate: null, official_rate: null, official_status: "UNAVAILABLE", target: null,
      provisional_reasons: reasons, __land: { provisional_reasons: reasons } });
    renderPage();
    for (const id of ["hero-BUILDING", "hero-LAND"]) {
      const h = await screen.findByTestId(id);
      expect(within(h).queryByTestId("provisional-reasons")).toBeNull(); // (S) reasons are admin-only
      expect(h).not.toHaveTextContent(/(^|\s)0(\.0)?%/);
    }
  });

  it("a suppressed land block hides only the land figure", async () => {
    mockSummary({
      ...base,
      __land: { voter_units: null, counts: { agree: { suppressed: true, lt: 5 }, disagree: 10, pending: { suppressed: true, lt: 5 }, unknown: 12 },
        intent_rate: null, status: "PROVISIONAL", suppressed: true },
    });
    renderPage();
    const l = await screen.findByTestId("hero-LAND");
    expect(within(l).getByTestId("hero-headline")).toHaveTextContent("일부 집계 비공개");
    expect(within(screen.getByTestId("hero-BUILDING")).getByTestId("hero-figure-BUILDING")).toHaveTextContent("44.4%");
  });
});

describe("(0012) one hero holding both rates", () => {
  const LAND_OK = {
    voter_units: 20, counts: { agree: 8, disagree: 4, pending: 4, unknown: 4 }, intent_rate: 0.4, official_rate: 0.4,
    status: "OFFICIAL", target: { num: 3, den: 10, op: "GTE" }, target_ratio: 0.3, additional_needed: 0, provisional_reasons: [],
  };

  it("one hero section contains the two rate columns (건물 first), each with its own chip; nothing is added together", async () => {
    mockSummary({ ...base, __land: LAND_OK });
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(within(hero).getByRole("heading", { level: 2, name: "동의율 현황" })).toBeInTheDocument();
    const b = within(hero).getByTestId("hero-BUILDING");
    const l = within(hero).getByTestId("hero-LAND");
    expect(b.compareDocumentPosition(l) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(b).getByTestId("status-chip-BUILDING")).toHaveTextContent(/^잠정$/);
    expect(within(l).getByTestId("status-chip-LAND")).toHaveTextContent(/^공식$/);
    expect(hero).toHaveTextContent("건물과 토지는 따로 계산합니다 (합치지 않음)");
    // 44.4% and 40.0% only — no combined figure such as (40+8)/(90+20)
    expect(new Set(hero.textContent!.match(/\d+\.\d%/g))).toEqual(new Set(["44.4%", "40.0%"])); // 40.0% = land 공식 and 의사 확인 기준
  });

  it("공식 chip only with a numeric official rate; UNAVAILABLE gets 미확정", async () => {
    mockSummary({ ...base, official_status: "OFFICIAL", official_rate: null, target_ratio: 0.75, __land: { status: "UNAVAILABLE" } });
    renderPage();
    const b = await screen.findByTestId("hero-BUILDING");
    expect(within(b).queryByTestId("status-chip-BUILDING")).toBeNull();
    expect(b).not.toHaveTextContent(/공식 동의율 ·|^공식$/);
    expect(within(b).getByTestId("no-verdict")).toHaveTextContent("공식 동의율이 비공개라");
    expect(within(screen.getByTestId("hero-LAND")).getByTestId("status-chip-LAND")).toHaveTextContent("미확정");
  });

  it("the explicit no-verdict line: no target / no figure; the empty state has its own panel instead", async () => {
    mockSummary({ ...base, target: null, __land: { voter_units: 20, counts: { agree: 0, disagree: 0, pending: 0, unknown: 20 }, status: "PROVISIONAL", intent_rate: null } });
    renderPage();
    const b = await screen.findByTestId("hero-BUILDING");
    expect(within(b).getByTestId("no-verdict")).toHaveTextContent("목표가 정해지지 않아 도달 여부는 판단하지 않습니다");
    const l = screen.getByTestId("hero-LAND");
    expect(within(l).getByTestId("no-verdict")).toHaveTextContent("동의율이 없어 목표 도달 여부는 판단하지 않습니다");
    expect(within(l).queryByTestId("target-gap")).toBeNull();
  });

  it("OFFICIAL gap per rate: each column computes its own 목표까지 n%p", async () => {
    mockSummary({ ...base, official_status: "OFFICIAL", official_rate: 0.7, target_ratio: 0.75, additional_needed: 5,
      __land: { ...LAND_OK, official_rate: 0.25, intent_rate: 0.25, additional_needed: 1 } });
    renderPage();
    expect(within(await screen.findByTestId("hero-BUILDING")).getByTestId("target-gap")).toHaveTextContent("목표까지 5.0%p");
    expect(within(screen.getByTestId("hero-LAND")).getByTestId("target-gap")).toHaveTextContent("목표까지 5.0%p추가 동의 1건 필요");
    expect(within(screen.getByTestId("hero-LAND")).getByTestId("target-percent-LAND")).toHaveTextContent(/^30%$/);
  });

  it("details: each population's composition says its basis and target count", async () => {
    mockSummary({ ...base, __land: LAND_OK });
    renderPage();
    await screen.findByTestId("hero");
    const land = screen.getByRole("heading", { name: "토지 동의율 동의 현황", hidden: true }).closest("section")!;
    expect(land).toHaveTextContent("건물이 없는 토지의 소유자 동의율 · 소유자 수 기준 · 동의 대상 20명(단위)");
    expect(within(land).getByRole("list", { name: "토지 동의율 동의 현황", hidden: true })).toBeInTheDocument();
  });
});
