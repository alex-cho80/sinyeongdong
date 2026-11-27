import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ImportsView } from "@/components/admin/ImportsView";
import { ReportsView } from "@/components/admin/ReportsView";
import { setCsrfToken } from "@/lib/api";
import { IMPORT_SPECS, sampleCsv } from "@/lib/importSpec";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));
const search = vi.hoisted(() => ({ q: "" }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(search.q), useRouter: () => ({ push: vi.fn() }) }));

beforeEach(() => {
  setCsrfToken(null);
  search.q = "";
});
afterEach(() => vi.unstubAllGlobals());

// (0012) the same rate figures on both populations' rows; `over` changes the building rate
const RATE = (over: Record<string, unknown> = {}) => ({ denominator: 3, intent_rate: 0.3333, official_rate: 0.1, provisional: true, ...over });
const SNAP = (over: Record<string, unknown> = {}) => ({
  as_of: "2026-11-26", created_at: "x", policy_version: 0, provisional: true, building_rate: RATE(over), land_rate: RATE(over),
  unverified_asset_count: 0,
});
const dashboard = (snap: unknown) => ({ connections: [], counts_by_source: {}, counts_by_source_detail: {}, unclassified_buildings: 0, unmatched_parcels: 0, boundary: "UNAVAILABLE", latest_snapshot: snap });

describe("imports", () => {
  it("consents kind hidden for DATA_ENTRY", async () => {
    stubFetch("DATA_ENTRY", () => undefined);
    renderWithClient(<ImportsView />);
    expect(await screen.findByRole("tab", { name: "토지" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("tab", { name: "소유 정보" })).toBeInTheDocument());
    expect(screen.queryByRole("tab", { name: "동의 현황" })).toBeNull();
    // contact column is not offered either
    await userEvent.setup().click(screen.getByRole("tab", { name: "소유자" }));
    expect(screen.queryByRole("rowheader", { name: "contact" })).toBeNull();
    expect(screen.getByText(/연락처\(contact\) 열은 관리자만/)).toBeInTheDocument();
  });

  it("consents kind and contact column are offered to ADMIN", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", () => undefined);
    renderWithClient(<ImportsView />);
    await user.click(await screen.findByRole("tab", { name: "소유자" }));
    expect(screen.getByRole("rowheader", { name: "contact" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "동의 현황" })).toBeInTheDocument();
  });

  it("required-column panel from SPEC", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", () => undefined);
    renderWithClient(<ImportsView />);
    // the panel lists exactly the backend SPEC (required / optional)
    const SPEC: Record<string, { required: string[]; optional: string[] }> = {
      parcels: { required: ["pnu"], optional: ["address", "jimok", "area_m2"] },
      buildings: { required: ["register_id"], optional: ["mgmt_bld_no", "name", "main_use_name", "etc_use_text", "floors", "total_floor_area_m2", "household_count", "dwelling_count", "name_hint_villa"] },
      owners: { required: ["owner_key", "kind", "display_name"], optional: ["agency_id", "rrn_absent_in_register", "address_mismatch", "whereabouts_unknown", "whereabouts_note", "contact"] },
      ownerships: { required: ["owner_key", "asset_type", "verified"], optional: ["pnu", "register_id", "dong", "ho", "share_num", "share_den"] },
      consents: { required: ["voter_id"], optional: ["intent", "document_submitted", "confirmed_on", "method", "note"] },
    };
    for (const [kind, s] of Object.entries(SPEC)) {
      const cols = IMPORT_SPECS[kind as keyof typeof IMPORT_SPECS].columns;
      expect(cols.filter((c) => c.required).map((c) => c.name).sort()).toEqual([...s.required].sort());
      expect(cols.filter((c) => !c.required).map((c) => c.name).sort()).toEqual([...s.optional].sort());
    }
    await user.click(await screen.findByRole("tab", { name: "소유자" }));
    const table = screen.getByRole("table", { name: "소유자 컬럼 목록" });
    for (const name of ["owner_key", "kind", "display_name"]) {
      const row = within(table).getByRole("rowheader", { name }).closest("tr")!;
      expect(within(row).getByText("필수")).toBeInTheDocument();
    }
    expect(within(within(table).getByRole("rowheader", { name: "agency_id" }).closest("tr")!).getByText("선택")).toBeInTheDocument();
    expect(screen.getByText(/숫자 서식으로 두면 앞자리 0과 뒤쪽 자릿수가 사라집니다/)).toBeInTheDocument();
    expect(screen.getByText(/'텍스트' 서식/)).toBeInTheDocument();
  });

  it("sample CSV is header-only/fake", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", () => undefined);
    renderWithClient(<ImportsView />);
    const link = await screen.findByRole("link", { name: "샘플 CSV 받기" });
    const csv = decodeURIComponent(link.getAttribute("href")!.split(",").slice(1).join(","));
    expect(csv).toBe("pnu,address,jimok,area_m2\n"); // header only: no row at all
    expect(link).toHaveAttribute("download", "sample-parcels.csv");
    expect(sampleCsv("owners", false)).not.toContain("contact");
    expect(sampleCsv("owners", true).trim().split("\n")).toHaveLength(1);
    await user.click(screen.getByRole("tab", { name: "소유 정보" }));
    expect(decodeURIComponent(screen.getByRole("link", { name: "샘플 CSV 받기" }).getAttribute("href")!.split(",")[1]!)).toMatch(/^owner_key,asset_type,verified,/);
  });

  it("opens the kind asked for in the URL, but never a kind the role may not use", async () => {
    search.q = "kind=owners";
    stubFetch("ADMIN", () => undefined);
    const a = renderWithClient(<ImportsView />);
    expect(await screen.findByRole("table", { name: "소유자 컬럼 목록" })).toBeInTheDocument();
    a.unmount();
    search.q = "kind=consents";
    stubFetch("DATA_ENTRY", () => undefined);
    renderWithClient(<ImportsView />);
    expect(await screen.findByRole("table", { name: "토지 컬럼 목록" })).toBeInTheDocument();
  });
});

describe("reports", () => {
  const dash = (snap: unknown) => (c: { path: string }) => (c.path === "/api/admin/dashboard" ? json(dashboard(snap)) : undefined);

  it("name-bearing reports hidden for non-admin", async () => {
    stubFetch("DATA_ENTRY", dash(SNAP()));
    renderWithClient(<ReportsView />);
    expect(await screen.findByRole("region", { name: "토지 목록" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/관리자만 내려받을 수 있어 표시하지 않았습니다/)).toBeInTheDocument());
    expect(screen.queryByRole("region", { name: "동의 대상 산정 명부" })).toBeNull();
    expect(screen.queryByRole("region", { name: "동의 현황" })).toBeNull();
    expect(screen.queryByText(PRIVACY)).toBeNull();
  });

  const PRIVACY = "개인정보가 포함된 자료입니다. 다운로드 이력이 기록됩니다.";

  it("admin sees all six cards with the privacy notice on name reports", async () => {
    stubFetch("ADMIN", dash(SNAP()));
    renderWithClient(<ReportsView />);
    await waitFor(() => expect(screen.getByRole("region", { name: "동의 현황" })).toBeInTheDocument());
    expect(screen.getAllByRole("button", { name: /내려받기$/ })).toHaveLength(6);
    expect(screen.getAllByText(PRIVACY)).toHaveLength(2);
  });

  function stubDownload() {
    const created: string[] = [];
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => { created.push("blob:x"); return "blob:x"; }), revokeObjectURL: vi.fn() }));
    return created;
  }

  it("download hits /api/admin/exports/<report>?format=", async () => {
    const user = userEvent.setup();
    const created = stubDownload();
    const api = stubFetch("ADMIN", (c) =>
      c.path === "/api/admin/exports/parcels"
        ? new Response("pnu\n", { status: 200, headers: { "content-type": "text/csv", "content-disposition": 'attachment; filename="parcels-20261126-010203.csv"' } })
        : dash(SNAP())(c),
    );
    renderWithClient(<ReportsView />);
    const card = await screen.findByRole("region", { name: "토지 목록" });
    await user.selectOptions(within(card).getByLabelText("토지 목록 형식"), "csv");
    await user.click(within(card).getByRole("button", { name: "토지 목록 내려받기" }));
    await waitFor(() => expect(api.calls.some((c) => c.url === "/api/admin/exports/parcels?format=csv")).toBe(true));
    expect(await within(card).findByText(/parcels-20261126-010203\.csv 파일을 내려받았습니다/)).toBeInTheDocument();
    expect(created).toHaveLength(1);
    // default format is xlsx
    await user.selectOptions(within(card).getByLabelText("토지 목록 형식"), "xlsx");
    api.calls.length = 0;
    await user.click(within(card).getByRole("button", { name: "토지 목록 내려받기" }));
    await waitFor(() => expect(api.calls.some((c) => c.url === "/api/admin/exports/parcels?format=xlsx")).toBe(true));
  });

  it("403 shows Korean message", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/exports/consents" ? json({ detail: "forbidden" }, 403) : dash(SNAP())(c)));
    renderWithClient(<ReportsView />);
    const card = await screen.findByRole("region", { name: "동의 현황" });
    await user.click(within(card).getByRole("button", { name: "동의 현황 내려받기" }));
    expect(await within(card).findByRole("alert")).toHaveTextContent("이 보고서를 내려받을 권한이 없습니다");
  });

  it("5xx shows a Korean message without the raw backend text", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/exports/data_gaps" ? json({ detail: "Traceback boom" }, 500) : dash(SNAP())(c)));
    renderWithClient(<ReportsView />);
    const card = await screen.findByRole("region", { name: "미확인 목록" });
    await user.click(within(card).getByRole("button", { name: "미확인 목록 내려받기" }));
    const alert = await within(card).findByRole("alert");
    expect(alert).toHaveTextContent("서버에서 보고서를 만들지 못했습니다");
    expect(alert).not.toHaveTextContent("Traceback");
  });

  it("PDF marked 준비 중", async () => {
    stubFetch("ADMIN", dash(SNAP()));
    renderWithClient(<ReportsView />);
    const card = await screen.findByRole("region", { name: "토지 목록" });
    const pdf = within(card).getByRole("option", { name: "PDF (준비 중)" }) as HTMLOptionElement;
    expect(pdf.disabled).toBe(true);
    expect(screen.getByText(/PDF는 준비 중입니다/)).toBeInTheDocument();
  });

  it("calculation null rate → 산정 불가", async () => {
    stubFetch("ADMIN", dash(SNAP({ intent_rate: null, official_rate: null, denominator: null })));
    renderWithClient(<ReportsView />);
    expect(await screen.findByTestId("snap-intent-BUILDING")).toHaveTextContent("산정 불가");
    expect(screen.getByTestId("snap-official-LAND")).toHaveTextContent("산정 불가");
    expect(screen.getByTestId("snap-denominator-BUILDING")).toHaveTextContent("산정 불가");
    expect(screen.getByTestId("snapshot")).not.toHaveTextContent("0.0%");
  });

  it("a real rate renders as a percentage", async () => {
    stubFetch("ADMIN", dash(SNAP()));
    renderWithClient(<ReportsView />);
    expect(await screen.findByTestId("snap-intent-BUILDING")).toHaveTextContent("33.3%");
    expect(screen.getByTestId("snap-official-LAND")).toHaveTextContent("10.0%");
  });
});
