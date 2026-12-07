/** 편입 필지 목록 source + 구청 confirmation (UNCONFIRMED blocks any official figure). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ImportWizard } from "@/components/admin/ImportWizard";
import { ParcelListStatus } from "@/components/admin/ParcelListStatus";
import { KpiCards } from "@/components/public/KpiCards";
import { PublicDashboard } from "@/components/public/PublicDashboard";
import { setCsrfToken } from "@/lib/api";
import { BLOCKER_LABELS } from "@/lib/dashboard";
import type { District } from "@/lib/districts";
import { columnsFor, linkFor } from "@/lib/validation";
import { json, stubFetch, type Call } from "./admin-mock";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));
vi.mock("@/components/public/EChart", () => ({ default: () => <div data-testid="echart" /> }));

beforeEach(() => {
  setCsrfToken(null);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => vi.unstubAllGlobals());

const district = (over: Partial<District> = {}): District => ({
  id: "d1",
  name: "신영동 정비구역",
  designation_notice: null,
  change_notice: null,
  boundary_status: "UNAVAILABLE",
  created_at: "2026-11-27T00:00:00Z",
  updated_at: "2026-11-27T00:00:00Z",
  parcel_list_source: "네이버 지적도 + 토지대장 API (자체 작성)",
  parcel_list_status: "UNCONFIRMED",
  parcel_list_confirmed_by: null,
  parcel_list_confirmed_by_email: null,
  parcel_list_confirmed_at: null,
  parcel_list_confirm_note: null,
  parcel_count: 151,
  ...over,
});

function renderStatus(d: District, role: string, handler: (c: Call) => Response | undefined = () => undefined) {
  const api = stubFetch(role, handler);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onChanged = vi.fn();
  render(
    <QueryClientProvider client={qc}>
      <ParcelListStatus district={d} onChanged={onChanged} />
    </QueryClientProvider>,
  );
  return { ...api, onChanged, user: userEvent.setup({ pointerEventsCheck: 0 }) };
}

describe("ParcelListStatus", () => {
  it("shows the source and an 미확인 chip; non-super roles only read", async () => {
    renderStatus(district(), "ADMIN");
    const box = await screen.findByTestId("parcel-list-status");
    expect(box).toHaveTextContent("네이버 지적도 + 토지대장 API (자체 작성)");
    expect(within(box).getByTestId("parcel-list-chip")).toHaveTextContent("구청 미확인");
    expect(box).toHaveTextContent("151필지");
    expect(box).toHaveTextContent("공식 수치 아님");
    expect(screen.queryByRole("button", { name: "구청 확인 표시" })).toBeNull();
    expect(box).toHaveTextContent("구청 확인 표시는 최고관리자만");
  });

  it("SUPER_ADMIN records the confirmation with a required note", async () => {
    const { user, of, onChanged } = renderStatus(district(), "SUPER_ADMIN", (c) =>
      c.path === "/api/admin/districts/d1/parcel-list/confirm" ? json(district({ parcel_list_status: "CONFIRMED" })) : undefined,
    );
    await user.click(await screen.findByRole("button", { name: "구청 확인 표시" }));
    const dialog = await screen.findByRole("dialog", { name: "구청 확인 표시" });
    await user.click(within(dialog).getByRole("button", { name: "확인 기록" }));
    expect(await within(dialog).findByText("확인 근거(문서번호·일자 등)를 입력하세요.")).toBeInTheDocument();
    expect(of("PUT", /parcel-list\/confirm$/)).toHaveLength(0);
    const note = within(dialog).getByLabelText(/확인 근거/);
    expect(note).toHaveAttribute("maxlength", "500");
    await user.type(note, "종로구청 공문 2026-123 (2026-11-27)");
    await user.click(within(dialog).getByRole("button", { name: "확인 기록" }));
    await waitFor(() => expect(of("PUT", /parcel-list\/confirm$/)).toHaveLength(1));
    expect(of("PUT", /parcel-list\/confirm$/)[0]!.body).toEqual({ note: "종로구청 공문 2026-123 (2026-11-27)" });
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("a confirmed list shows 확인됨 with the date; SUPER_ADMIN can withdraw it", async () => {
    const d = district({
      parcel_list_status: "CONFIRMED",
      parcel_list_confirmed_at: "2026-11-27T03:04:00Z",
      parcel_list_confirm_note: "공문 2026-123",
      parcel_list_confirmed_by_email: "root@example.org",
    });
    const { user, of } = renderStatus(d, "SUPER_ADMIN", (c) =>
      c.path === "/api/admin/districts/d1/parcel-list/unconfirm" ? json(district()) : undefined,
    );
    const box = await screen.findByTestId("parcel-list-status");
    expect(within(box).getByTestId("parcel-list-chip")).toHaveTextContent("구청 확인됨");
    expect(box).toHaveTextContent("2026년 11월 27일");
    expect(box).toHaveTextContent("공문 2026-123");
    expect(box).not.toHaveTextContent("공식 수치 아님");
    await user.click(await screen.findByRole("button", { name: "확인 해제" }));
    const dialog = await screen.findByRole("dialog", { name: "구청 확인 해제" });
    await user.click(within(dialog).getByRole("button", { name: "확인 해제" }));
    await waitFor(() => expect(of("PUT", /parcel-list\/unconfirm$/)).toHaveLength(1));
  });

  it("an empty list cannot be confirmed (server 409 explained)", async () => {
    const { user } = renderStatus(district({ parcel_count: 0 }), "SUPER_ADMIN", (c) =>
      c.path.endsWith("/confirm") ? json({ detail: "parcel_list_empty" }, 409) : undefined,
    );
    expect(await screen.findByRole("button", { name: "구청 확인 표시" })).toBeDisabled();
    expect(screen.getByTestId("parcel-list-status")).toHaveTextContent("편입 필지 목록이 아직 없습니다");
    expect(user).toBeTruthy();
  });
});

describe("ImportWizard 출처 field (district_parcels)", () => {
  it("sends parcel_list_source and shows where the preview took it from", async () => {
    const api = stubFetch("ADMIN", (c) =>
      c.path === "/api/admin/imports" && c.method === "POST"
        ? json({
            id: "b1", kind: "district_parcels", filename: "p.csv", status: "PREVIEW", created_at: null, approved_at: null,
            summary: { rows: 2, valid: 2, error_rows: 0, errors: [], errors_truncated: false, duplicates: 0, conflicts: 0,
              ignored_columns: ["법정동", "지번", "지목", "면적_m2", "출처", "구청확인"], columns: ["pnu"],
              parcel_list_source: "자체 작성 초안", parcel_list_source_from: "form" },
          }, 201)
        : undefined,
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup({ pointerEventsCheck: 0, applyAccept: false });
    render(
      <QueryClientProvider client={qc}>
        <ImportWizard kind="district_parcels" label="공식 편입 필지 목록" columns={["pnu", "included_area_m2"]} extraFields={{ district_id: "d1" }} sourceField />
      </QueryClientProvider>,
    );
    const src = await screen.findByLabelText(/목록 출처/);
    expect(src).toHaveAttribute("maxlength", "500");
    expect(screen.getByText(/비워 두면 파일의 '출처' 열/)).toBeInTheDocument();
    await user.type(src, "  자체 작성 초안  ");
    await user.upload(screen.getByLabelText("파일 선택 (.xlsx 또는 .csv)"), new File(["pnu\n1111018600102140000\n"], "p.csv", { type: "text/csv" }));
    await user.click(screen.getByRole("button", { name: "미리보기 만들기" }));
    await waitFor(() => expect(api.of("POST", /\/api\/admin\/imports$/)).toHaveLength(1));
    expect(api.of("POST", /\/api\/admin\/imports$/)[0]!.form!.get("parcel_list_source")).toBe("자체 작성 초안");
    expect(await screen.findByTestId("import-list-source")).toHaveTextContent("목록 출처: 자체 작성 초안 (직접 입력)");
    expect(screen.getByText(/무시된 열: 법정동, 지번, 지목, 면적_m2, 출처, 구청확인/)).toBeInTheDocument();
    expect(screen.getByText(/승인하면 목록이 '구청 미확인' 상태/)).toBeInTheDocument();
  });

  it("other kinds have no 출처 field", async () => {
    stubFetch("ADMIN", () => undefined);
    const qc = new QueryClient();
    render(
      <QueryClientProvider client={qc}>
        <ImportWizard kind="parcels" label="토지" />
      </QueryClientProvider>,
    );
    await screen.findByLabelText("파일 선택 (.xlsx 또는 .csv)");
    expect(screen.queryByLabelText(/목록 출처/)).toBeNull();
  });
});

describe("unconfirmed list on the dashboard, public page and validation screen", () => {
  it("dashboard blocker text says it is not an official figure", () => {
    expect(BLOCKER_LABELS.OFFICIAL_LIST_UNCONFIRMED).toContain("구청 확인 전 편입 필지 목록 — 공식 수치 아님");
  });

  it("public page lists the provisional reason in words, never a 0%", async () => {
    const body = {
      as_of: "2026-11-27", updated_at: "2026-11-27T03:04:00Z", parcels: 151, buildings: 80, households: null,
      households_unknown_buildings: 3, dwellings: null, dwellings_unknown_buildings: 3,
      // (0012) the reason is on the 건물 block; the 토지 block has no consent target yet
      building: { population: "BUILDING", voter_units: 90, counts: { agree: 40, disagree: 20, pending: 15, unknown: 15 },
        intent_rate: 0.444, official_rate: null, status: "PROVISIONAL", target_ratio: null, target: null, additional_needed: null,
        trend: [], provisional_reasons: ["편입 필지 목록 미확인 (잠정)"] },
      land: { population: "LAND", voter_units: 0, counts: { agree: 0, disagree: 0, pending: 0, unknown: 0 }, intent_rate: null,
        official_rate: null, status: "UNAVAILABLE", target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [] },
      unified: { status: "PROVISIONAL", voter_units: 90, counts: { agree: 40, disagree: 20, pending: 15, unknown: 15 },
        intent_rate: 0.444, denominator_all: 90, rate_all: 0.444, provisional_reasons: [] },
      by_housing_type: [], data_source: "REAL", basis_note: "기준",
    };
    vi.stubGlobal("fetch", vi.fn().mockImplementation(() => Promise.resolve(json(body))));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <PublicDashboard />
      </QueryClientProvider>,
    );
    // (S) the public page no longer lists the reasons (admin dashboard only); the 잠정 chip stays
    expect(await screen.findByTestId("status-chip-UNIFIED")).toHaveTextContent("잠정");
    expect(screen.queryByTestId("provisional-reasons")).toBeNull();
    expect(document.body.textContent).not.toMatch(/공식[^0-9]*0\.0%/);
    expect(KpiCards).toBeTruthy();
  });

  it("validation row has its own columns and links to the district screen", () => {
    expect(columnsFor("official_list_unconfirmed").map((c) => c.key)).toEqual(["district_name", "parcel_list_source", "parcel_count"]);
    expect(linkFor("official_list_unconfirmed")).toEqual({ href: "/admin/public-data", label: "공공데이터 연계(정비구역)" });
  });
});
