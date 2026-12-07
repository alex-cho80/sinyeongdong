import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PublishPagesCard } from "@/components/admin/PublishPagesCard";
import { PublicDashboard } from "@/components/public/PublicDashboard";
import { SnapshotUnavailable, readSnapshot, staticSummaryUrl, type PopulationSummary, type PublicSummary } from "@/lib/public";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("@/components/public/EChart", () => ({ default: () => <div data-testid="echart" /> }));

afterEach(() => vi.unstubAllGlobals());

const POP = (population: "BUILDING" | "LAND"): PopulationSummary => ({
  population,
  voter_units: 40,
  counts: { agree: 10, disagree: 10, pending: 10, unknown: 10 },
  intent_rate: 0.25,
  official_rate: null,
  status: "PROVISIONAL",
  target_ratio: null,
  target: null,
  additional_needed: null,
  intent_rate_band: null,
  trend: [],
  provisional_reasons: [],
  suppressed: false,
  land_basis: population === "LAND" ? "BUILDINGLESS" : null,
  unassigned_assets: null,
  rate_all: null,
});

const SUMMARY: PublicSummary = {
  as_of: "2026-11-26",
  updated_at: "2026-11-26T03:04:00Z",
  parcels: 120,
  buildings: 80,
  households: null,
  households_unknown_buildings: 3,
  dwellings: null,
  dwellings_unknown_buildings: 3,
  building: POP("BUILDING"),
  land: POP("LAND"),
  unified: {
    status: "PROVISIONAL", voter_units: 100, counts: { agree: 25, disagree: 25, pending: 25, unknown: 25 },
    intent_rate: 0.25, denominator_all: 100, rate_all: 0.25, provisional_reasons: [],
  },
  by_housing_type: [],
  data_source: "REAL",
  basis_note: "산정 기준",
  min_cell: 5,
};

const ENVELOPE = {
  schema_version: 1,
  generated_at: "2026-11-28T01:02:00+00:00",
  policy: { approved: false, provisional: true },
  mock_data: false,
  summary: SUMMARY,
};

function renderPublic(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

// ---- the published file ------------------------------------------------------------------------
describe("readSnapshot", () => {
  it("returns the summary with the publish time", () => {
    const s = readSnapshot(ENVELOPE);
    expect(s.published_at).toBe(ENVELOPE.generated_at);
    expect(s.building.intent_rate).toBe(0.25);
  });

  it.each([
    ["mock flag", { ...ENVELOPE, mock_data: true }],
    ["MOCK source", { ...ENVELOPE, summary: { ...SUMMARY, data_source: "MOCK" } }],
    ["MIXED source", { ...ENVELOPE, summary: { ...SUMMARY, data_source: "MIXED" } }],
    ["unknown schema", { ...ENVELOPE, schema_version: 2 }],
    ["no summary", { ...ENVELOPE, summary: null }],
    ["not an object", "x"],
  ])("refuses a file with %s", (_, raw) => {
    expect(() => readSnapshot(raw)).toThrow(SnapshotUnavailable);
  });

  it("reads a same-origin path under the basePath, never /api", () => {
    expect(staticSummaryUrl("/sinyeongdong")).toBe("/sinyeongdong/public-data/summary.json");
    expect(staticSummaryUrl()).toBe("/public-data/summary.json");
  });
});

describe("PublicDashboard staticUrl (GitHub Pages)", () => {
  it("renders the published snapshot from summary.json only", async () => {
    const fn = vi.fn(async () => json(ENVELOPE));
    vi.stubGlobal("fetch", fn);
    renderPublic(<PublicDashboard staticUrl="/sinyeongdong/public-data/summary.json" />);
    expect(await screen.findByText("공개 시점")).toBeInTheDocument();
    expect(screen.getAllByText("25.0%").length).toBeGreaterThan(0);
    // resident page: one 토지등소유자 동의율, no 건물/토지 split
    expect(screen.getByRole("heading", { name: "토지등소유자 동의율" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /건물 동의율|토지 동의율/ })).toBeNull();
    const urls = fn.mock.calls.map((c) => String((c as unknown[])[0]));
    expect(urls.length).toBeGreaterThan(0);
    expect(urls.every((u) => u === "/sinyeongdong/public-data/summary.json")).toBe(true);
  });

  it("says nothing is published yet on 404 (never a 0% rate)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("not found", { status: 404 })));
    renderPublic(<PublicDashboard staticUrl="/sinyeongdong/public-data/summary.json" />);
    expect(await screen.findByText(/아직 공개된 현황이 없습니다/)).toBeInTheDocument();
    expect(screen.queryByText("0.0%")).toBeNull();
  });

  it("does not show a mock file", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ ...ENVELOPE, mock_data: true })));
    renderPublic(<PublicDashboard staticUrl="/sinyeongdong/public-data/summary.json" />);
    expect(await screen.findByText(/공개된 현황 파일을 읽을 수 없습니다/)).toBeInTheDocument();
  });

  it("the app page still uses the API", async () => {
    const fn = vi.fn(async () => json(SUMMARY));
    vi.stubGlobal("fetch", fn);
    renderPublic(<PublicDashboard />);
    await screen.findAllByText("25.0%");
    expect(String((fn.mock.calls[0] as unknown[])[0])).toBe("/api/public/summary");
    expect(screen.queryByText("공개 시점")).toBeNull();
  });
});

// ---- the admin button --------------------------------------------------------------------------
const STATUS = {
  target: { repo: "alex-cho80/sinyeongdong", branch: "gh-pages", path: "public-data/summary.json" },
  token_configured: true,
  token_source: "STORED",
  min_cell: 5,
  last_published: null,
  breaker: { open: false, retry_after_s: 0, failures: 0 },
};
const CONTENT = JSON.stringify(ENVELOPE, null, 2) + "\n";
const PREVIEW = {
  generated_at: ENVELOPE.generated_at,
  sha256: "a".repeat(64),
  content: CONTENT,
  publishable: true,
  refusals: [],
  target: STATUS.target,
  min_cell: 5,
};

describe("PublishPagesCard", () => {
  it("previews the exact JSON, then publishes only after an explicit confirm", async () => {
    const api = stubFetch("ADMIN", (c) => {
      if (c.path === "/api/admin/publish/status") return json(STATUS);
      if (c.path === "/api/admin/publish/preview") return json(PREVIEW);
      if (c.path === "/api/admin/publish")
        return json({ ok: true, unchanged: false, sha256: PREVIEW.sha256, generated_at: PREVIEW.generated_at, commit: "abcdef1234567890",
          status: { ...STATUS, last_published: { at: "2026-11-28T01:03:00Z", sha256: PREVIEW.sha256, commit: "abcdef123456", generated_at: PREVIEW.generated_at, unchanged: false } } });
      return undefined;
    });
    renderWithClient(<PublishPagesCard />);
    expect(await screen.findByText("아직 없음")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "공개 화면 갱신" }));
    const pre = await screen.findByTestId("pages-preview-json");
    expect(pre.textContent).toBe(CONTENT);
    expect(api.of("POST", /^\/api\/admin\/publish$/)).toHaveLength(0); // nothing published by the dry run
    await userEvent.click(screen.getByRole("button", { name: "확인하고 공개" }));
    await waitFor(() => expect(screen.getByText(/공개했습니다 \(커밋 abcdef1\)/)).toBeInTheDocument());
    const posts = api.of("POST", /^\/api\/admin\/publish$/);
    expect(posts).toHaveLength(1);
    expect(posts[0]!.body).toEqual({ generated_at: PREVIEW.generated_at, sha256: PREVIEW.sha256 });
    expect(screen.getByTestId("pages-last-published").textContent).not.toBe("아직 없음");
  });

  it("cannot confirm a refused preview (mock data)", async () => {
    const api = stubFetch("SUPER_ADMIN", (c) => {
      if (c.path === "/api/admin/publish/status") return json(STATUS);
      if (c.path === "/api/admin/publish/preview") return json({ ...PREVIEW, publishable: false, refusals: ["mock_data_present"] });
      return undefined;
    });
    renderWithClient(<PublishPagesCard />);
    await userEvent.click(await screen.findByRole("button", { name: "공개 화면 갱신" }));
    expect(await screen.findByText(/시험\(MOCK\) 데이터가 포함되어 있어 공개할 수 없습니다/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "확인하고 공개" })).toBeDisabled();
    expect(api.of("POST", /^\/api\/admin\/publish$/)).toHaveLength(0);
  });

  it("shows a publish failure as a fixed Korean message", async () => {
    stubFetch("ADMIN", (c) => {
      if (c.path === "/api/admin/publish/status") return json(STATUS);
      if (c.path === "/api/admin/publish/preview") return json(PREVIEW);
      if (c.path === "/api/admin/publish") return json({ detail: "github_unauthorized" }, 502);
      return undefined;
    });
    renderWithClient(<PublishPagesCard />);
    await userEvent.click(await screen.findByRole("button", { name: "공개 화면 갱신" }));
    await userEvent.click(await screen.findByRole("button", { name: "확인하고 공개" }));
    expect(await screen.findByText(/GitHub이 토큰을 거부했습니다/)).toBeInTheDocument();
  });

  it("is not rendered for roles that cannot publish", async () => {
    const api = stubFetch("DATA_ENTRY", () => undefined);
    const { container } = renderWithClient(<PublishPagesCard />);
    await waitFor(() => expect(api.calls.some((c) => c.path === "/api/auth/me")).toBe(true));
    expect(container).toBeEmptyDOMElement();
    expect(api.calls.some((c) => c.path.startsWith("/api/admin/publish"))).toBe(false);
  });

  it("token entry: SUPER_ADMIN only, write-only, cleared after saving", async () => {
    const SECRET = "test-only-NOT-A-REAL-TOKEN-0123456789";
    const api = stubFetch("SUPER_ADMIN", (c) => {
      if (c.path === "/api/admin/publish/status") return json({ ...STATUS, token_configured: false, token_source: null });
      if (c.path === "/api/admin/publish/token") return json(STATUS);
      return undefined;
    });
    renderWithClient(<PublishPagesCard />);
    const input = await screen.findByLabelText(/새 토큰/);
    expect(input).toHaveAttribute("type", "password");
    await userEvent.type(input, SECRET);
    await userEvent.click(screen.getByRole("button", { name: "토큰 저장" }));
    expect(await screen.findByText(/다시 볼 수 없습니다/)).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(api.of("POST", /\/token$/)[0]!.body).toEqual({ token: SECRET });
    expect(document.body.textContent).not.toContain(SECRET);
  });

  it("ADMIN sees no token entry", async () => {
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/publish/status" ? json(STATUS) : undefined));
    renderWithClient(<PublishPagesCard />);
    await screen.findByRole("button", { name: "공개 화면 갱신" });
    expect(screen.queryByLabelText(/새 토큰/)).toBeNull();
  });
});
