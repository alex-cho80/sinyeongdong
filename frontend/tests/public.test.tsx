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
  target_ratio: 0.5,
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

  it("I12: the public page explains a withheld OFFICIAL rate without the 공식 badge", async () => {
    mockFetch({ ...base, official_status: "OFFICIAL", official_rate: null, target_ratio: 0.5 });
    renderPage();
    const b = (await screen.findByText("공식(잠정) 동의율")).closest("section")!;
    // (K) an OFFICIAL result without a number is withheld by the small-cell rule: said so in words
    expect(within(b).getByText("일부 집계 비공개")).toBeInTheDocument();
    expect(within(b).queryByText("공식")).toBeNull();
    expect(within(b).queryByRole("progressbar")).toBeNull();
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
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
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
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
    expect(screen.queryByText(/시험 데이터/)).toBeNull();
    expect(screen.queryByText(/집계 대상 데이터가 아직 없습니다/)).toBeNull();
  });

  it("keeps the two rates in separate cards with their own definitions", async () => {
    mockFetch(base);
    renderPage();
    const a = (await screen.findByRole("heading", { name: "의사 확인 기준 동의율" })).closest("section")!;
    const b = screen.getByText("공식(잠정) 동의율").closest("section")!;
    expect(a).not.toBe(b);
    expect(a).toHaveTextContent("44.4%");
    expect(a).toHaveTextContent("공식 동의율은 별도 검증 후 표시");
    expect(b).toHaveTextContent("30.0%");
    expect(b).toHaveTextContent("잠정");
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
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
    // (K) withheld (small cells), not "no data": both cards say 일부 집계 비공개 with the reason
    expect(screen.getAllByText("일부 집계 비공개").length).toBe(2);
    expect(screen.getAllByText(/5 미만 구간이 있어 비율을 표시하지 않습니다/).length).toBe(2);
    expect(screen.getAllByText(/개인 식별 방지를 위해 표시하지 않습니다/).length).toBeGreaterThan(0);
    expect(screen.queryByRole("progressbar")).toBeNull();
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
  });

  it("basis_note rendered", async () => {
    mockFetch(base);
    renderPage();
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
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
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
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
    await waitFor(() => expect(screen.getByText("공식(잠정) 동의율")).toBeInTheDocument());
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

  it("UNAVAILABLE with a stray official_rate never presents it as official (page)", async () => {
    mockFetch({ ...base, official_status: "UNAVAILABLE", official_rate: 0.42, intent_rate: null });
    renderPage();
    const b = (await screen.findByText("공식(잠정) 동의율")).closest("section")!;
    expect(b).toHaveTextContent("산정 불가");
    expect(b).not.toHaveTextContent("42.0%");
    expect(b).not.toHaveTextContent("공식 값");
    expect(within(b).queryByRole("progressbar")).toBeNull();
    expect(within(b).queryByText("공식")).toBeNull();
  });

  it("PROVISIONAL with a null rate shows 산정 불가 and a reason", async () => {
    mockFetch({ ...base, official_rate: null });
    renderPage();
    const b = (await screen.findByText("공식(잠정) 동의율")).closest("section")!;
    expect(within(b).getByText("산정 불가(검증 전)")).toBeInTheDocument(); // (K) the unverified state
    expect(within(b).getByText("잠정")).toBeInTheDocument();
    expect(b).toHaveTextContent("아직 산정하지 않았습니다");
    expect(within(b).queryByRole("progressbar")).toBeNull();
  });

  it("OFFICIAL explanation only for OFFICIAL with a number", async () => {
    mockFetch({ ...base, official_status: "OFFICIAL", official_rate: 0.7 });
    renderPage();
    const b = (await screen.findByText("공식(잠정) 동의율")).closest("section")!;
    expect(b).toHaveTextContent("70.0%");
    expect(b).toHaveTextContent("공식 값");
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
    await screen.findByText("공식(잠정) 동의율");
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
    expect(screen.getAllByText("아직 자료 없음").length).toBe(2); // (K) the empty state, not 산정 불가
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
    expect(screen.queryByTestId("composition-bar")).toBeNull();
    expect(screen.getByText("전체 필지").parentElement).toHaveTextContent("151");
    expect(screen.getByText("건축물대장 기준 세대수").parentElement).toHaveTextContent("113건 미확인");
  });

  it("the 동의 기준 marker appears only with a policy target on a result that can become official", async () => {
    mockFetch(base); // PROVISIONAL with target 0.5
    const first = renderPage();
    expect(await screen.findByTestId("target-marker")).toHaveTextContent("동의 기준 50.0%");
    first.unmount();
    mockFetch({ ...base, target_ratio: null });
    const second = renderPage();
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
    expect(screen.queryByTestId("target-marker")).toBeNull();
    second.unmount();
    mockFetch({ ...base, official_status: "UNAVAILABLE", official_rate: null });
    renderPage();
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
    expect(screen.queryByTestId("target-marker")).toBeNull();
  });

  it("UNAVAILABLE official card shows a 미확정 chip (never 잠정/공식)", () => {
    render(<RateBar label="공식(잠정) 동의율" basis="정의" rate={null} status="UNAVAILABLE" />);
    expect(screen.getByText("미확정")).toBeInTheDocument();
  });

  it("provisional reasons are listed inside the official card", async () => {
    mockFetch({ ...base, provisional_reasons: ["편입 필지 목록 미확인 (잠정)", "소유권 미확인 4건"] });
    renderPage();
    const b = (await screen.findByText("공식(잠정) 동의율")).closest("section")!;
    const box = within(b).getByTestId("provisional-reasons");
    expect(box).toHaveTextContent("공식 동의율이 아닌 이유");
    expect(within(box).getAllByRole("listitem")).toHaveLength(2);
  });

  it("header: 주거환경개선지구 해제 동의현황, link-only note, and a reading guide", async () => {
    mockFetch(base);
    renderPage();
    await screen.findByRole("heading", { name: "의사 확인 기준 동의율" });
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
    const a = (await screen.findByRole("heading", { name: "의사 확인 기준 동의율" })).closest("section")!;
    expect(within(a).getByText("일부 집계 비공개")).toBeInTheDocument();
    expect(within(a).getByTestId("visible-agree")).toHaveTextContent("동의 확인 45건");
    expect(screen.getAllByText("5 미만").length).toBeGreaterThanOrEqual(2); // hidden cells stay "5 미만"
    expect(screen.queryByText(/(^|\s)0(\.0)?%/)).toBeNull();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("no target -> no 목표 동의 비율 row and no marker; a target -> both", async () => {
    mockFetch(USER);
    const first = renderPage();
    const b = (await screen.findByText("공식(잠정) 동의율")).closest("section")!;
    expect(b).not.toHaveTextContent(/목표 동의 비율/); // (the reading guide still explains the term)
    expect(screen.queryByTestId("target-row")).toBeNull();
    expect(screen.queryByTestId("target-marker")).toBeNull();
    first.unmount();
    mockFetch(base); // PROVISIONAL with target 0.5 and rates
    renderPage();
    expect(await screen.findByTestId("target-row")).toHaveTextContent("목표 동의 비율 50.0%");
    expect(screen.getByTestId("target-marker")).toBeInTheDocument();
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
