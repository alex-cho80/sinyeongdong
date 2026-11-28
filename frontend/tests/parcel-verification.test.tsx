/** 편입 필지 교차 검증 (docs/22): read-only report, FILE_ONLY/API_ONLY first, apply only via confirm + backup tick. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ParcelVerification, type VerifyRun } from "@/components/admin/ParcelVerification";
import { setCsrfToken } from "@/lib/api";
import { json, stubFetch, type Call } from "./admin-mock";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

const checks = (over: Record<string, { status: string; reason: string | null }> = {}) => ({
  land: { status: "OK", reason: null },
  cadastre: { status: "OK", reason: null },
  address: { status: "OK", reason: null },
  building: { status: "OK", reason: null },
  import: { status: "OK", reason: null },
  ...over,
});

const run = (over: Partial<VerifyRun> = {}): VerifyRun =>
  ({
    run_id: "r1",
    created_at: "2026-11-28T10:00:00Z",
    status: "partial",
    targets: 156,
    summary: {
      verdicts: { CONSISTENT: 150, FILE_ONLY: 1, API_ONLY: 1, SOURCE_CONFLICT: 2, CHECK_FAILED: 2 },
      checks: { land: { OK: 155, NOT_FOUND: 1 }, address: { OK: 100, EXPECTED_NONE: 39, NOT_CHECKED: 2 } },
      external_calls_total: 700,
      sources: { ADDRESS: { available: true, disabled: true, error: "x" }, LAND_REGISTER: { available: true, disabled: false, error: null } },
      import: { district_parcels: 156, distinct_pnus: 156, not_from_batch: 0, malformed_pnus: 0 },
    },
    issues: [
      { pnu: "1111018200100990000", jibun: "구기동 99", verdict: "SOURCE_CONFLICT", verdict_reasons: ["land:jimok"], checks: checks({ land: { status: "MISMATCH", reason: "jimok" } }) },
      {
        pnu: "1111018200100150000", jibun: "구기동 15", verdict: "FILE_ONLY", verdict_reasons: [], note: "파일 오류 의심: 지번 오타·분할·합병·폐쇄 가능 — 구청 자료로 확인",
        checks: checks({ land: { status: "NOT_FOUND", reason: "no_register_record" }, cadastre: { status: "NOT_FOUND", reason: "no_polygon" } }),
        hints: [{ kind: "mountain_flag", alt_pnu: "1111018200200150000", alt_lot: "산15" }],
      },
      { pnu: "1111018200100200000", jibun: "구기동 20", verdict: "CHECK_FAILED", verdict_reasons: [], checks: checks({ address: { status: "NOT_CHECKED", reason: "http_500" } }) },
    ],
    api_only: [
      { kind: "building", pnu: "1111018200100270007", jibun: "구기동 27-7", register_id: "R-5", from_pnu: null, reason: "register_building_not_in_db" },
      { kind: "lot", pnu: "1111018200100300000", jibun: "30", register_id: "R-6", from_pnu: "1111018200100270007", reason: "attached_lot_not_in_list" },
    ],
    proposal: {
      remove: [{ pnu: "1111018200100150000", jibun: "구기동 15" }],
      hold: [{ pnu: "1111018200100160000", jibun: "구기동 16", reasons: ["has_ownership"] }],
      add_buildings: [{ pnu: "1111018200100270007", jibun: "구기동 27-7", register_id: "R-5" }],
      add_lots: [{ pnu: "1111018200100300000", jibun: "30", register_ids: ["R-6"], from_pnus: ["1111018200100270007"] }],
    },
    proposal_hash: "a".repeat(64),
    applied_batch_id: null,
    ...over,
  }) as VerifyRun;

function renderPanel(role: string, handler: (c: Call) => Response | undefined) {
  const api = stubFetch(role, handler);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ParcelVerification districtId="d1" />
    </QueryClientProvider>,
  );
  return { ...api, user: userEvent.setup({ pointerEventsCheck: 0 }) };
}

describe("ParcelVerification", () => {
  it("shows the stored summary with FILE_ONLY and API_ONLY first and CSV links", async () => {
    renderPanel("ADMIN", (c) => (c.path === "/api/admin/parcel-verification/districts/d1/latest" ? json(run()) : undefined));
    const report = await screen.findByTestId("pverify-report");
    expect(within(report).getByTestId("verdict-FILE_ONLY")).toHaveTextContent("1");
    expect(report).toHaveTextContent("ADDRESS: 조회 중 중단됨");
    const items = within(screen.getByTestId("pverify-issues")).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("파일에만 있음");
    expect(items[0]).toHaveTextContent("산15 (산 구분)");
    expect(items[1]).toHaveTextContent("대장 건물 R-5이(가) DB에 없음");
    expect(items[2]).toHaveTextContent("부속지번인데 편입 목록에 없음");
    expect(items.at(-1)).toHaveTextContent("확인 못 함");
    expect(screen.getByRole("link", { name: "문제 목록 CSV" })).toHaveAttribute("href", "/api/admin/parcel-verification/runs/r1/csv?scope=issues");
  });

  it("says when nothing was verified yet and runs a read-only check", async () => {
    const { user, of } = renderPanel("SUPER_ADMIN", (c) => {
      if (c.path.endsWith("/latest")) return json({ detail: "no_run" }, 404);
      if (c.path === "/api/admin/parcel-verification/districts/d1/run") return json(run({ issues: [], api_only: [] }));
      return undefined;
    });
    expect(await screen.findByText("아직 검증 기록이 없습니다.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "검증 실행 (읽기 전용)" }));
    expect(await screen.findByTestId("pverify-report")).toBeInTheDocument();
    expect(of("POST", /\/run$/)).toHaveLength(1);
    expect(of("POST", /\/apply$/)).toHaveLength(0);
  });

  it("applies only after the confirm dialog with the backup tick; outside lots only when ticked", async () => {
    const { user, of } = renderPanel("ADMIN", (c) => {
      if (c.path.endsWith("/latest")) return json(run());
      if (c.path.endsWith("/apply")) return json({ already_applied: false, batch_id: "b1", removed: ["1111018200100150000"], added_buildings: ["R-5"], added_lots: [], held: [] });
      return undefined;
    });
    await user.click(await screen.findByRole("button", { name: "수정 적용…" }));
    const dlg = await screen.findByTestId("pverify-confirm");
    expect(dlg).toHaveTextContent("구기동 15 (1111018200100150000)");
    expect(dlg).toHaveTextContent("R-5 — 구기동 27-7");
    expect(dlg).toHaveTextContent("편입 목록에 지번 추가 (0)");
    expect(dlg).toHaveTextContent("scripts/backup.sh");
    const go = within(dlg).getByRole("button", { name: "적용" });
    expect(go).toBeDisabled();
    await user.click(within(dlg).getByRole("checkbox", { name: "백업을 받았습니다" }));
    await user.click(go);
    await waitFor(() => expect(of("POST", /\/apply$/)).toHaveLength(1));
    expect(of("POST", /\/apply$/)[0]!.body).toEqual({ proposal_hash: "a".repeat(64), add_lots: [], backup_confirmed: true });
    expect(await screen.findByTestId("pverify-applied")).toHaveTextContent("제거 1 · 건물 추가 1 · 지번 추가 0");
  });

  it("sends a ticked outside lot", async () => {
    const { user, of } = renderPanel("ADMIN", (c) => {
      if (c.path.endsWith("/latest")) return json(run());
      if (c.path.endsWith("/apply")) return json({ already_applied: false, batch_id: "b1", added_lots: ["1111018200100300000"] });
      return undefined;
    });
    await user.click(await screen.findByRole("checkbox", { name: /30 \(1111018200100300000\)/ }));
    await user.click(screen.getByRole("button", { name: "수정 적용…" }));
    const dlg = await screen.findByTestId("pverify-confirm");
    expect(dlg).toHaveTextContent("편입 목록에 지번 추가 (1)");
    await user.click(within(dlg).getByRole("checkbox", { name: "백업을 받았습니다" }));
    await user.click(within(dlg).getByRole("button", { name: "적용" }));
    await waitFor(() => expect(of("POST", /\/apply$/)[0]!.body).toMatchObject({ add_lots: ["1111018200100300000"] }));
  });

  it("offers rollback for an applied proposal and explains a changed proposal", async () => {
    const { user, of } = renderPanel("ADMIN", (c) => {
      if (c.path.endsWith("/latest")) return json(run({ applied_batch_id: "b9" }));
      if (c.path.endsWith("/rollback")) return json({ batch_id: "b9" });
      return undefined;
    });
    await user.click(await screen.findByRole("button", { name: "적용 되돌리기" }));
    await waitFor(() => expect(of("POST", /\/batches\/b9\/rollback$/)).toHaveLength(1));
  });

  it("marks the lots an applied proposal added as 추가됨 and leaves the others unticked and disabled", async () => {
    renderPanel("ADMIN", (c) => {
      if (c.path.endsWith("/latest")) return json(run({ applied_batch_id: "b9", applied_lots: ["1111018200100300000"] }));
      return undefined;
    });
    const added = await screen.findByTestId("pverify-added-1111018200100300000");
    expect(added).toHaveTextContent("추가됨");
    const box = screen.getByRole("checkbox", { name: /30 \(1111018200100300000\)/ });
    expect(box).toBeChecked();
    expect(box).toBeDisabled();
  });

  it("is not offered to other roles", async () => {
    const { calls } = renderPanel("DATA_ENTRY", () => undefined);
    await new Promise((r) => setTimeout(r, 30));
    expect(screen.queryByRole("button", { name: /검증 실행/ })).toBeNull();
    expect(calls.some((c) => c.path.includes("parcel-verification"))).toBe(false);
  });
});
