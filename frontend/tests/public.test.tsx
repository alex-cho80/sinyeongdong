import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConsentComposition } from "@/components/public/ConsentComposition";
import { KpiCards } from "@/components/public/KpiCards";
import { PublicDashboard } from "@/components/public/PublicDashboard";
import { RateBar } from "@/components/public/RateBar";
import { TrendChart } from "@/components/public/TrendChart";
import { TypeBreakdown } from "@/components/public/TypeBreakdown";
import { publicSummaryOptions, type PublicSummary } from "@/lib/public";

// ECharts needs a canvas; the chart shell is exercised in e2e. Tests cover the data/table layer.
vi.mock("@/components/public/EChart", () => ({ default: () => <div data-testid="echart" /> }));

const base: PublicSummary = {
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
    { date: "2026-11-01", intent_rate: 0.3 },
    { date: "2026-11-20", intent_rate: 0.444 },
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
    mockFetch({ ...base, official_status: "OFFICIAL", official_rate: null, target_ratio: 0.75, additional_needed: 5 });
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(hero).toHaveTextContent("44.4%");
    expect(within(hero).getByTestId("achieved-basis")).toHaveTextContent(/^의사 확인 기준$/);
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
    render(<KpiCards data={{ ...base, voter_units: null, additional_needed: null }} />);
    const target = screen.getByText("전체 동의 대상").closest("li")!;
    const extra = screen.getByText("추가 필요 동의").closest("li")!;
    for (const li of [target, extra]) {
      expect(within(li).getByText("—")).toHaveAccessibleName("표시하지 않음");
      expect(li).not.toHaveTextContent(/\b0\b/);
    }
  });

  it("shows the plain KPI numbers with separate 세대수 and 가구수 cards", () => {
    render(<KpiCards data={base} />);
    expect(screen.getByText("전체 필지").parentElement).toHaveTextContent("120");
    expect(screen.getByText("전체 건축물").parentElement).toHaveTextContent("80");
    expect(screen.getByText("건축물대장 기준 세대수").parentElement).toHaveTextContent("150");
    expect(screen.getByText("건축물대장 기준 가구수").parentElement).toHaveTextContent("140");
    expect(screen.queryByText("전체 세대(가구)")).toBeNull();
  });

  it('unknown 세대수/가구수 render "—" with the number of unconfirmed buildings, never 0', () => {
    render(
      <KpiCards
        data={{ ...base, households: null, households_unknown_buildings: 3, dwellings: null, dwellings_unknown_buildings: 0 }}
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
    render(<KpiCards data={{ ...base, dwellings: 0 }} />);
    expect(screen.getByText("건축물대장 기준 가구수").parentElement!.querySelector("p:nth-of-type(2)")).toHaveTextContent(/^0$/);
  });
});

describe("charts", () => {
  it("trend empty state", () => {
    render(<TrendChart trend={[]} />);
    expect(screen.getByText(/추이를 표시할 수 없습니다/)).toBeInTheDocument();
    expect(screen.queryByTestId("echart")).toBeNull();
  });

  it("trend with data has a table alternative", async () => {
    render(<TrendChart trend={base.trend} />);
    const table = screen.getByRole("table", { name: /추이/ });
    expect(within(table).getByText("44.4%")).toBeInTheDocument();
    expect(await screen.findByTestId("echart")).toBeInTheDocument();
  });

  it("by_housing_type suppressed bucket label", () => {
    render(<TypeBreakdown buckets={base.by_housing_type} />);
    const table = screen.getByRole("table", { name: /건축물 유형별/ });
    expect(within(table).getByText("기타")).toBeInTheDocument();
    expect(within(table).getByText("5 미만")).toBeInTheDocument();
    expect(within(table).getByText("미분류")).toBeInTheDocument();
    expect(within(table).getByText("30")).toBeInTheDocument();
  });
});

describe("PublicDashboard", () => {
  it("fetches only the public summary with a plain GET", async () => {
    const fetchMock = mockFetch(base);
    renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/public/summary");
    expect((fetchMock.mock.calls[0]![1] as RequestInit).method).toBe("GET");
  });

  it("banner for MOCK and NONE data_source", async () => {
    mockFetch({ ...base, data_source: "MOCK" });
    const first = renderPage();
    expect(await screen.findByText("시험 데이터입니다 — 실제 현황이 아닙니다")).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "데이터 안내" })).toHaveTextContent("시험 데이터입니다");
    first.unmount();
    mockFetch({ ...base, data_source: "NONE" });
    renderPage();
    expect(await screen.findByText("집계 대상 데이터가 아직 없습니다")).toBeInTheDocument();
  });

  it("no banner for REAL", async () => {
    mockFetch(base);
    renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(screen.queryByText(/시험 데이터/)).toBeNull();
    expect(screen.queryByText(/집계 대상 데이터가 아직 없습니다/)).toBeNull();
  });

  it("(M) one hero: a provisional result shows the 의사 확인 기준 rate labelled 잠정, never the provisional official number", async () => {
    mockFetch(base);
    renderPage();
    const hero = (await screen.findByRole("heading", { name: "달성 동의율" })).closest("section")!;
    expect(hero).toBe(screen.getByTestId("hero"));
    expect(hero).toHaveTextContent("44.4%");
    expect(within(hero).getByTestId("achieved-basis")).toHaveTextContent("의사 확인 기준 · 잠정");
    // the provisional 공식(잠정) figure (30.0%) is not shown: no such card, not in the hero
    expect(hero).not.toHaveTextContent("30.0%");
    expect(screen.queryByText(/공식\(잠정\)/)).toBeNull();
    expect(screen.getAllByRole("progressbar")).toHaveLength(1);
  });

  it("explains null rates when counts are suppressed, never 0%", async () => {
    mockFetch({
      ...base,
      intent_rate: null,
      official_rate: null,
      voter_units: null,
      counts: { ...base.counts, agree: { suppressed: true, lt: 5 }, pending: { suppressed: true, lt: 5 } },
    });
    renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    // (K) withheld (small cells), not "no data": the hero says 일부 집계 비공개 with the reason
    expect(screen.getAllByText("일부 집계 비공개").length).toBe(1);
    expect(screen.getAllByText(/5 미만 구간이 있어 비율을 표시하지 않습니다/).length).toBe(1);
    expect(screen.getAllByText(/개인 식별 방지를 위해 표시하지 않습니다/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
  });

  it("basis_note rendered", async () => {
    mockFetch(base);
    renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(screen.getByText(/테스트 정의 문장/)).toBeInTheDocument();
    expect(screen.getByText("산정 기준 보기")).toBeInTheDocument();
  });

  it('dates formatted with "—" fallback', async () => {
    mockFetch(base);
    const first = renderPage();
    await screen.findByText("산정 기준일");
    expect(screen.getByText("산정 기준일").parentElement).toHaveTextContent("2026년 11월 20일");
    expect(screen.getByText("2026년 11월 26일 12:04")).toBeInTheDocument(); // 03:04Z = 12:04 KST
    first.unmount();
    mockFetch({ ...base, as_of: null, updated_at: null });
    renderPage();
    await screen.findByText("산정 기준일");
    expect(screen.getByText("산정 기준일").parentElement).toHaveTextContent("—");
    expect(screen.getByText("마지막 갱신").parentElement).toHaveTextContent("—");
  });

  it("no mutate controls on the page (no form/input/button except retry)", async () => {
    mockFetch(base);
    const { container } = renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(container.querySelector("form, input, textarea, select")).toBeNull();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(container.querySelector('a[href*="admin"]')).toBeNull();
  });

  it("error state with retry", async () => {
    const fn = vi
      .fn()
      .mockImplementationOnce(() => Promise.resolve(json({ detail: "x" }, 500)))
      .mockImplementation(() => Promise.resolve(json(base)));
    vi.stubGlobal("fetch", fn);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("불러오지 못했습니다");
    const buttons = screen.getAllByRole("button");
    expect(buttons).toHaveLength(1);
    await userEvent.click(buttons[0]!);
    await waitFor(() => expect(screen.getByRole("heading", { name: "달성 동의율" })).toBeInTheDocument());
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
    mockFetch({ ...base, official_status: "UNAVAILABLE", official_rate: 0.42, intent_rate: 0.5, voter_units: 3 });
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(hero).toHaveTextContent("산정 불가(검증 전)");
    expect(hero).not.toHaveTextContent("42.0%");
    expect(hero).not.toHaveTextContent("50.0%");
    expect(hero).not.toHaveTextContent("공식 동의율");
    expect(within(hero).queryByRole("progressbar")).toBeNull();
  });

  it("PROVISIONAL with a null rate (nothing hidden) shows 산정 불가(검증 전) and a reason", async () => {
    mockFetch({ ...base, intent_rate: null, official_rate: null });
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(within(hero).getByText("산정 불가(검증 전)")).toBeInTheDocument(); // (K) the unverified state
    expect(within(hero).getByTestId("achieved-basis")).toHaveTextContent("의사 확인 기준 · 잠정");
    expect(hero).toHaveTextContent("현재 산정할 수 없습니다");
    expect(within(hero).queryByRole("progressbar")).toBeNull();
  });

  it("(M) OFFICIAL with a number: the 공식 rate is the 달성 figure, the 의사 확인 기준 rate beside it", async () => {
    mockFetch({ ...base, official_status: "OFFICIAL", official_rate: 0.7, target_ratio: 0.75, additional_needed: 5 });
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(hero).toHaveTextContent("70.0%");
    expect(within(hero).getByTestId("achieved-basis")).toHaveTextContent("공식 동의율 · 의사 확인 기준 44.4%");
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "70");
  });

  it("banner for MIXED data_source", async () => {
    mockFetch({ ...base, data_source: "MIXED" });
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
    resolve(json({ ...base, data_source: "MOCK" }));
    await screen.findByText("시험 데이터입니다 — 실제 현황이 아닙니다");
    expect(screen.getByRole("status", { name: "데이터 안내" })).toBe(region);
  });

  it("banner region stays empty for REAL", async () => {
    mockFetch(base);
    renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(screen.getByRole("status", { name: "데이터 안내" })).toBeEmptyDOMElement();
  });

  it("a legitimate 0 count renders 0, not — or '0 미만'", () => {
    render(<ConsentComposition counts={{ ...base.counts, pending: 0 }} />);
    const li = screen.getByText("보류").closest("li")!;
    expect(li).toHaveTextContent(/^보류0$/); // no share is shown for 0
    expect(li).not.toHaveTextContent("미만");
    render(<KpiCards data={{ ...base, additional_needed: 0 }} />);
    expect(screen.getByText("추가 필요 동의").closest("li")).toHaveTextContent(/^추가 필요 동의0$/);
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
    mockFetch({
      ...base, voter_units: null, data_source: "NONE", intent_rate: null, official_rate: null, official_status: "UNAVAILABLE",
      target_ratio: null, counts: { agree: 0, agree_incomplete_joint: 0, disagree: 0, pending: 0, unknown: 0 }, trend: [], by_housing_type: [],
      households: null, households_unknown_buildings: 113, dwellings: null, dwellings_unknown_buildings: 113, parcels: 151, buildings: 113,
    });
    renderPage();
    expect(await screen.findByTestId("empty-state")).toHaveTextContent("아직 집계할 자료가 없습니다");
    expect(screen.getAllByText("아직 자료 없음").length).toBe(1); // (K) the empty state, not 산정 불가
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
    expect(screen.queryByTestId("composition-bar")).toBeNull();
    expect(screen.getByText("전체 필지").parentElement).toHaveTextContent("151");
    expect(screen.getByText("건축물대장 기준 세대수").parentElement).toHaveTextContent("113건 미확인");
  });

  it("(M) the 목표 marker appears only with an approved policy target and a 달성 figure", async () => {
    mockFetch(base); // PROVISIONAL with the approved target 3/4
    const first = renderPage();
    expect(await screen.findByTestId("target-marker")).toHaveTextContent("목표 75%");
    first.unmount();
    mockFetch({ ...base, target: null, target_ratio: 0.5 }); // a stray float is never used as the target
    const second = renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(screen.queryByTestId("target-marker")).toBeNull();
    second.unmount();
    mockFetch({ ...base, official_status: "UNAVAILABLE", official_rate: null, intent_rate: null });
    renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(screen.queryByTestId("target-marker")).toBeNull();
    expect(screen.getByTestId("target-percent")).toHaveTextContent(/^75%$/); // the policy itself stays (percent only)
  });

  it("UNAVAILABLE official card shows a 미확정 chip (never 잠정/공식)", () => {
    render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={null} status="UNAVAILABLE" />);
    expect(screen.getByText("미확정")).toBeInTheDocument();
  });

  it("provisional reasons are listed inside the hero", async () => {
    mockFetch({ ...base, provisional_reasons: ["편입 필지 목록 미확인 (잠정)", "소유권 미확인 4건"] });
    renderPage();
    const b = await screen.findByTestId("hero");
    const box = within(b).getByTestId("provisional-reasons");
    expect(box).toHaveTextContent("공식 동의율이 아닌 이유");
    expect(within(box).getAllByRole("listitem")).toHaveLength(2);
  });

  it("header: 주거환경개선지구 해제 동의현황, link-only note, and a reading guide", async () => {
    mockFetch(base);
    renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(screen.getByText("주거환경개선지구 해제 동의현황")).toBeInTheDocument();
    expect(screen.queryByText(/정비구역 해제 동의현황/)).toBeNull();
    expect(screen.getByText(/링크로만 공개되는 현황/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "현황 읽는 법" })).toBeInTheDocument();
    expect(screen.getByText(/미확인은 아직 의사를 확인하지 못한 경우로 비동의가 아닙니다/)).toBeInTheDocument();
  });
});

describe("(I) honest household metrics", () => {
  it("register cards carry the ⓘ note (with the 0-valued building count) and never claim actual 세대수", () => {
    render(<KpiCards data={{ ...base, households: 125, households_zero_buildings: 83, dwellings: 124 }} />);
    const hh = screen.getByText("건축물대장 기준 세대수").parentElement!;
    expect(hh).toHaveTextContent("125");
    expect(hh).toHaveTextContent("대장에 0 또는 빈 값인 단독주택이 있어 실제 세대수와 다를 수 있습니다");
    expect(hh).toHaveTextContent("0으로 적힌 건축물 83개");
    expect(screen.getByText("건축물대장 기준 가구수").parentElement).toHaveTextContent("실제 세대수와 다를 수 있습니다");
    expect(screen.queryByText(/^세대수$/)).toBeNull();
    expect(screen.queryByText(/실제 세대수 \d/)).toBeNull();
  });

  it("전유부(호) 수: total imported 호 with the buildings it covers; — when none imported", () => {
    const { unmount } = render(<KpiCards data={{ ...base, exclusive_units: 148, exclusive_units_buildings: 19 }} />);
    const li = screen.getByText("전유부(호) 수").parentElement!;
    expect(li.querySelector("p:nth-of-type(2)")).toHaveTextContent(/^148$/);
    expect(li).toHaveTextContent("호 목록을 가져온 건축물 19개 기준 · 주거용이 아닌 호가 포함될 수 있음");
    unmount();
    render(<KpiCards data={{ ...base, exclusive_units: null, exclusive_units_buildings: 0 }} />);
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
    mockFetch(USER);
    renderPage();
    const a = (await screen.findByRole("heading", { name: "달성 동의율" })).closest("section")!;
    expect(within(a).getByText("일부 집계 비공개")).toBeInTheDocument();
    expect(within(a).getByTestId("achieved-basis")).toHaveTextContent("의사 확인 기준 · 잠정");
    expect(within(a).getByText(/5 미만 구간이 있어/)).toBeInTheDocument();
    expect(screen.queryByTestId("rate-band")).toBeNull(); // no band unless the API sends one
    expect(within(a).getByTestId("visible-agree")).toHaveTextContent("동의 확인 45건");
    expect(screen.getAllByText("5 미만").length).toBeGreaterThanOrEqual(2); // hidden cells stay "5 미만"
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("(M) no target -> a quiet line in the hero, no 목표 block and no marker; a target -> both", async () => {
    mockFetch({ ...USER, target: null });
    const first = renderPage();
    const hero = await screen.findByTestId("hero");
    expect(within(hero).getByTestId("target-pending")).toHaveTextContent("목표 동의율은 정책 승인 후 표시됩니다");
    expect(within(hero).queryByRole("heading", { name: "목표 동의율" })).toBeNull();
    expect(screen.queryByTestId("target-block")).toBeNull();
    expect(screen.queryByTestId("target-marker")).toBeNull();
    first.unmount();
    mockFetch(base); // PROVISIONAL with the approved target and rates
    renderPage();
    expect(await screen.findByTestId("target-percent")).toHaveTextContent(/^75%$/);
    expect(screen.getByTestId("target-block")).not.toHaveTextContent(/분의|이상|초과/); // user decision: percent only
    expect(screen.getByTestId("target-marker")).toBeInTheDocument();
    expect(screen.queryByTestId("target-pending")).toBeNull();
  });

  it("rateStates: rate / empty / withheld / unverified", async () => {
    const { rateStates } = await import("@/components/public/PublicDashboard");
    expect(rateStates(base)).toEqual({ intent: "rate", official: "rate" });
    expect(rateStates(USER)).toEqual({ intent: "withheld", official: "withheld" });
    expect(rateStates({ ...base, official_rate: null })).toEqual({ intent: "rate", official: "unverified" });
    expect(rateStates({ ...base, intent_rate: null, official_rate: null, voter_units: 0, counts: { agree: 0, agree_incomplete_joint: 0, disagree: 0, pending: 0, unknown: 0 } }))
      .toEqual({ intent: "empty", official: "empty" });
  });
});

describe("(M) one hero: 달성 동의율 and 목표 동의율", () => {
  const OFFICIAL: PublicSummary = {
    ...base, official_status: "OFFICIAL", intent_rate: 172 / 268, official_rate: 0.612, target_ratio: 0.75, additional_needed: 37, provisional_reasons: [],
  };
  const WITHHELD: PublicSummary = {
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
    mockFetch(OFFICIAL);
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(hero).toHaveTextContent("61.2%");
    expect(within(hero).getByTestId("target-gap")).toHaveTextContent("목표까지 13.8%p");
    expect(within(hero).getByTestId("target-gap")).toHaveTextContent("추가 동의 37건 필요");
    expect(within(hero).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "61.2%, 목표 75% 이상"); // the meaning (이상) for screen readers
  });

  it("OFFICIAL at the target says 도달 (공식); a provisional number never gets a verdict", async () => {
    mockFetch({ ...OFFICIAL, official_rate: 0.8, additional_needed: 0 });
    const first = renderPage();
    expect(await screen.findByTestId("target-gap")).toHaveTextContent("목표 동의율에 도달했습니다 (공식)");
    first.unmount();
    mockFetch({ ...base, intent_rate: 0.9 }); // PROVISIONAL above the target
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(within(hero).queryByTestId("target-gap")).toBeNull();
    expect(within(hero).getByTestId("provisional-no-verdict")).toHaveTextContent("목표 도달 여부는 판단하지 않습니다");
    expect(hero).not.toHaveTextContent(/목표까지|도달했습니다|미달/);
  });

  it("GT target: 초과 wording and equality is not reached", async () => {
    mockFetch({ ...OFFICIAL, official_rate: 0.5, additional_needed: null, target: { num: 1, den: 2, op: "GT" } });
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(within(hero).getByTestId("target-percent")).toHaveTextContent(/^50%$/);
    expect(within(hero).getByRole("progressbar")).toHaveAttribute("aria-valuetext", expect.stringContaining("목표 50% 초과")); // 초과 stays for screen readers
    expect(within(hero).getByTestId("target-gap")).toHaveTextContent("목표까지 0.1%p 미만");
  });

  it("withheld + band: '45% 이상' beside the visible count, never an exact rate and no bar", async () => {
    mockFetch({ ...WITHHELD, intent_rate_band: 45 });
    renderPage();
    const hero = await screen.findByTestId("hero");
    expect(within(hero).getByText("일부 집계 비공개")).toBeInTheDocument();
    expect(within(hero).getByTestId("visible-agree")).toHaveTextContent("동의 확인 45건");
    expect(within(hero).getByTestId("rate-band")).toHaveTextContent("45% 이상");
    expect(within(hero).getByTestId("rate-band")).toHaveTextContent("정확한 비율이 아닙니다");
    expect(hero).not.toHaveTextContent(/\d+\.\d%/);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.getAllByText("5 미만").length).toBeGreaterThanOrEqual(2); // hidden cells keep their labels
    expect(screen.getByText("‘n% 이상’")).toBeInTheDocument(); // explained in 현황 읽는 법
  });

  it("a band is shown only in the withheld state", async () => {
    mockFetch({ ...base, intent_rate_band: 45 }); // a stray band next to a real rate is ignored
    renderPage();
    await screen.findByTestId("hero");
    expect(screen.queryByTestId("rate-band")).toBeNull();
    expect(screen.queryByText("‘n% 이상’")).toBeNull();
  });

  it("everything else sits in a '자세한 현황 보기' disclosure below the hero, collapsed without a desktop match", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch(base);
    const { container } = renderPage();
    const hero = await screen.findByTestId("hero");
    const details = screen.getByTestId("details") as HTMLDetailsElement;
    expect(details.tagName).toBe("DETAILS");
    expect(details.open).toBe(false);
    expect(within(details).getByText("자세한 현황 보기").closest("summary")).not.toBeNull();
    // hero first, then the disclosure
    expect(hero.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    for (const inside of [
      within(details).getByRole("heading", { name: "동의 현황", hidden: true }),
      within(details).getByText("건축물대장 기준 세대수"),
      within(details).getByText("전유부(호) 수"),
      within(details).getByText("의사 확인 기준 동의율 추이"),
      within(details).getByRole("heading", { name: "현황 읽는 법", hidden: true }),
    ]) {
      expect(details.contains(inside)).toBe(true);
    }
    expect(hero).not.toHaveTextContent("전체 필지");
    expect(container.querySelector("button")).toBeNull();
  });

  it("the disclosure starts open on desktop and the reader's toggle survives a re-render", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("1024px"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    mockFetch(base);
    renderPage();
    await screen.findByTestId("hero");
    const details = screen.getByTestId("details") as HTMLDetailsElement;
    expect(details.open).toBe(true);
    await userEvent.click(within(details).getByText("자세한 현황 보기"));
    await waitFor(() => expect(details.open).toBe(false));
  });
});

describe("operator decision: PUBLIC_MIN_CELL=1 (no small-cell hiding)", () => {
  it("shows the exact rate and small counts, and no stray '5 미만' wording anywhere", async () => {
    mockFetch({
      ...base, min_cell: 1, intent_rate: 0.9, voter_units: 50,
      counts: { agree: 45, agree_incomplete_joint: 0, disagree: 2, pending: 3, unknown: 0 },
      by_housing_type: [{ type: "단독주택", count: 83 }, { type: "기타", count: 2 }],
    });
    const { container } = renderPage();
    await screen.findByRole("heading", { name: "달성 동의율" });
    expect(container.textContent).not.toMatch(/\d+\s*미만/);
    expect(screen.queryByText(/일부 집계 비공개/)).toBeNull();
    expect(screen.getByText("비동의").closest("li")).toHaveTextContent("2");
    expect(screen.getByText("보류").closest("li")).toHaveTextContent("3");
  });
});
