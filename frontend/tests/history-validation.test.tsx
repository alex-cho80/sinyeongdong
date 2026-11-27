import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HistoryView } from "@/components/admin/HistoryView";
import { ValidationView } from "@/components/admin/ValidationView";
import { setCsrfToken } from "@/lib/api";
import { consentDiff, type ConsentHistoryRow } from "@/lib/history";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

const state = (over: Record<string, unknown> = {}) => ({
  intent: "UNKNOWN", document_submitted: false, document_verified: false, confirmed_on: null, method: null, version: 1, ...over,
});
const consentRow = (over: Partial<ConsentHistoryRow> = {}): ConsentHistoryRow =>
  ({
    id: "h1", voter_id: "V-0001", changed_at: "2026-11-26T03:04:00Z", changed_by: "admin@example.org",
    before: state(), after: state({ intent: "AGREE", version: 2 }), superseded: false, superseded_by: [], reactivated: false, verification_reset: false, ...over,
  }) as ConsentHistoryRow;

const page = (items: unknown[]) => json({ items, total: items.length });

describe("history diffs", () => {
  it("renders readable Korean diffs", () => {
    expect(consentDiff(consentRow())).toEqual(["의사: 미확인 → 동의"]);
    const reset = consentRow({
      before: state({ intent: "AGREE", document_submitted: true, document_verified: true }) as never,
      after: state({ intent: "DISAGREE", document_submitted: true, document_verified: false }) as never,
      verification_reset: true,
    });
    expect(consentDiff(reset)).toEqual(["의사: 동의 → 비동의", "서류 검증: 해제됨 (자동)"]);
    expect(consentDiff(consentRow({ superseded: true }))[0]).toContain("비활성화");
  });
});

describe("HistoryView", () => {
  function handler(extra?: (path: string) => Response | undefined) {
    return (c: { path: string; url: string }) => {
      const x = extra?.(c.path);
      if (x) return x;
      if (c.path === "/api/admin/history/consents") return page([consentRow(), consentRow({ id: "h2", changed_by: null, verification_reset: true, before: state({ intent: "AGREE", document_verified: true }) as never, after: state({ intent: "PENDING" }) as never })]);
      if (c.path === "/api/admin/history/ownerships")
        return page([{ id: "o1", ownership_id: "x", changed_at: "2026-11-26T00:00:00Z", changed_by: "data@example.org", action: "create", owner_id: "own1", owner_display_name: "홍길동", before: null, after: { asset_type: "LAND", asset_id: "p1", asset_label: "1168010100100010000 · 신영동 1", share: "1/2", verified: true } }]);
      if (c.path === "/api/super/audit-logs") return page([{ id: "a1", at: "2026-11-26T00:00:00Z", actor: "boss@example.org", action: "user.update", target: "u1", detail: { fields: ["role"] } }]);
      return undefined;
    };
  }

  it("shows the consent diff, actor email and Asia/Seoul time", async () => {
    stubFetch("ADMIN", handler());
    renderWithClient(<HistoryView />);
    const table = await screen.findByRole("table", { name: "동의 변경 이력" });
    expect(within(table).getByText("의사: 미확인 → 동의")).toBeInTheDocument();
    expect(within(table).getByText("서류 검증: 해제됨 (자동)")).toBeInTheDocument();
    expect(within(table).getByText("admin@example.org")).toBeInTheDocument();
    expect(within(table).getByText("자동 (시스템)")).toBeInTheDocument();
    expect(within(table).getAllByText("2026년 11월 26일 12:04")).toHaveLength(2); // 03:04Z in Asia/Seoul
  });

  it("ADMIN does not see the audit tab and never requests audit logs", async () => {
    const api = stubFetch("ADMIN", handler());
    renderWithClient(<HistoryView />);
    await screen.findByRole("table", { name: "동의 변경 이력" });
    expect(screen.getByRole("tab", { name: "동의 변경" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "소유권 변경" })).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "감사 로그" })).toBeNull();
    expect(api.of("GET", /audit-logs/)).toHaveLength(0);
  });

  it("SUPER_ADMIN can open the audit tab", async () => {
    const user = userEvent.setup();
    stubFetch("SUPER_ADMIN", handler());
    renderWithClient(<HistoryView />);
    await user.click(await screen.findByRole("tab", { name: "감사 로그" }));
    const table = await screen.findByRole("table", { name: "감사 로그" });
    expect(within(table).getByText("user.update")).toBeInTheDocument();
    expect(within(table).getByText(/fields: \["role"\]/)).toBeInTheDocument();
  });

  it("ownership tab shows action, asset and owner name", async () => {
    const user = userEvent.setup();
    stubFetch("READ_ONLY", handler());
    renderWithClient(<HistoryView />);
    await user.click(await screen.findByRole("tab", { name: "소유권 변경" }));
    const table = await screen.findByRole("table", { name: "소유권 변경 이력" });
    expect(within(table).getByText("추가")).toBeInTheDocument();
    expect(within(table).getByText("홍길동")).toBeInTheDocument();
    expect(within(table).getByText(/토지 1168010100100010000 · 신영동 1 · 지분 1\/2 · 검증됨/)).toBeInTheDocument();
  });

  it("filters are sent to the server and reset paging", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", handler());
    renderWithClient(<HistoryView />);
    await screen.findByRole("table", { name: "동의 변경 이력" });
    await user.selectOptions(screen.getByLabelText("의사"), "AGREE");
    await user.type(screen.getByLabelText("변경자 이메일"), "admin@example.org");
    await user.click(screen.getByRole("button", { name: "조회" }));
    await waitFor(() => expect(api.of("GET", /history\/consents$/).some((c) => c.url.includes("intent=AGREE") && c.url.includes("changed_by=admin%40example.org") && c.url.includes("page=1"))).toBe(true));
  });

  it("empty and error states", async () => {
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/history/consents" ? page([]) : undefined));
    const { unmount } = renderWithClient(<HistoryView />);
    expect(await screen.findByText("조건에 맞는 변경 이력이 없습니다.")).toBeInTheDocument();
    unmount();
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/history/consents" ? json({ detail: "boom" }, 500) : undefined));
    renderWithClient(<HistoryView />);
    expect(await screen.findByRole("alert")).toHaveTextContent("요청을 처리하지 못했습니다");
  });
});

describe("ValidationView", () => {
  const summary = [
    { check: "unverified_ownerships", label_ko: "소유권 미확인(검증 안 됨)", severity: "blocker", description_ko: "d1", available: true, count: 0 },
    { check: "units_without_ownership", label_ko: "소유자 없는 전유부", severity: "blocker", description_ko: "d2", available: true, count: 3 },
    { check: "parcels_without_geometry", label_ko: "도형 없는 필지", severity: "warning", description_ko: "d3", available: false, count: null },
    { check: "same_name_owners", label_ko: "이름이 같은 소유자", severity: "info", description_ko: "자동으로 합치지 않습니다", available: true, count: 1 },
  ];

  it("real zero is 0, not-applicable is —, banner explains 잠정", async () => {
    stubFetch("READ_ONLY", (c) => (c.path === "/api/admin/validation/summary" ? json({ items: summary }) : undefined));
    renderWithClient(<ValidationView />);
    expect(await screen.findByTestId("count-unverified_ownerships")).toHaveTextContent(/^0$/);
    expect(screen.getByTestId("count-units_without_ownership")).toHaveTextContent(/^3$/);
    expect(screen.getByTestId("count-parcels_without_geometry")).toHaveTextContent(/^—$/);
    expect(screen.getByText(/소유권 미확인 항목이 있으면 동의율은 '잠정'으로만 표시됩니다/)).toBeInTheDocument();
    expect(screen.getByText("잠정 사유 합계: 3건")).toBeInTheDocument();
  });

  it("a failed summary shows — everywhere, never 0", async () => {
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/validation/summary" ? json({ detail: "x" }, 500) : undefined));
    renderWithClient(<ValidationView />);
    expect(await screen.findByRole("alert")).toHaveTextContent("검증 결과를 불러오지 못했습니다");
    expect(screen.queryByText(/^0$/)).toBeNull();
  });

  it("drills into a paged list with links and no mutation controls", async () => {
    const user = userEvent.setup();
    const api = stubFetch("DATA_ENTRY", (c) => {
      if (c.path === "/api/admin/validation/summary") return json({ items: summary });
      if (c.path === "/api/admin/validation/units_without_ownership")
        return json({ check: "units_without_ownership", available: true, total: 1, items: [{ unit_id: "u1", building_id: "b1", dong: "가", ho: "102", building_label: "유닛빌라 (R-1)" }] });
      return undefined;
    });
    renderWithClient(<ValidationView />);
    await user.click(await screen.findByRole("button", { name: "소유자 없는 전유부 목록 보기" }));
    const table = await screen.findByRole("table", { name: "소유자 없는 전유부 목록" });
    expect(within(table).getByText("유닛빌라 (R-1)")).toBeInTheDocument();
    expect(within(table).getByText("102")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /세대·건물 소유자\/동의/ })).toHaveAttribute("href", "/admin/units");
    expect(api.calls.every((c) => c.method === "GET")).toBe(true);
    expect(screen.queryByRole("button", { name: /저장|삭제|수정|승인/ })).toBeNull();
  });

  it("pre-merge fix 3/6: incomplete co-owner consent list explains the reason and links to the consent screen", async () => {
    const user = userEvent.setup();
    const check = { check: "agree_incomplete_joint", label_ko: "공유자 동의 확인 중(동의율 미반영)", severity: "warning", description_ko: "d", available: true, count: 2 };
    stubFetch("READ_ONLY", (c) => {
      if (c.path === "/api/admin/validation/summary") return json({ items: [check] });
      if (c.path === "/api/admin/validation/agree_incomplete_joint")
        return json({
          check: "agree_incomplete_joint", available: true, total: 2,
          items: [
            { voter_id: "V-1", owner_display_name: "갑, 을", owner_count: 3, joint_agree_count: 2, joint_total_count: 2, reason: "JOINT_COUNT_STALE" },
            { voter_id: "V-2", owner_display_name: "병, 정", owner_count: 2, joint_agree_count: null, joint_total_count: null, reason: "JOINT_COUNTS_MISSING" },
          ],
        });
      return undefined;
    });
    renderWithClient(<ValidationView />);
    await user.click(await screen.findByRole("button", { name: "공유자 동의 확인 중(동의율 미반영) 목록 보기" }));
    const table = await screen.findByRole("table", { name: "공유자 동의 확인 중(동의율 미반영) 목록" });
    expect(within(table).getByText(/현재 소유자 수와 다름/)).toBeInTheDocument();
    expect(within(table).getByText(/공유자 동의 수 미입력/)).toBeInTheDocument();
    expect(table).not.toHaveTextContent("JOINT_");
    expect(screen.getByRole("link", { name: /동의 대상자 관리/ })).toHaveAttribute("href", "/admin/consents");
  });

  it("not-applicable checks cannot be drilled into", async () => {
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/validation/summary" ? json({ items: summary }) : undefined));
    renderWithClient(<ValidationView />);
    await screen.findByTestId("count-parcels_without_geometry");
    expect(screen.getByRole("button", { name: "도형 없는 필지 목록 보기" })).toBeDisabled();
    expect(screen.getByText("자동으로 합치지 않습니다")).toBeInTheDocument();
  });
});
