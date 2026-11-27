import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ImportWizard } from "@/components/admin/ImportWizard";
import { setCsrfToken } from "@/lib/api";
import { IMPORT_SPECS, sampleCsv } from "@/lib/importSpec";
import { confirmationText, sameNameText, type RosterCounts, type RosterRow } from "@/lib/roster";
import { json, stubFetch, type Call } from "./admin-mock";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

/** synthetic names only */
const counts = (over: Partial<RosterCounts> = {}): RosterCounts => ({
  statuses: { MATCHED_UNIT: 2, MATCHED_BUILDING: 0, MATCHED_LAND: 1, AMBIGUOUS: 1, NOT_FOUND: 1, OUTSIDE_SCOPE: 0, ERROR: 0 },
  ok_rows: 3,
  review_rows: 2,
  renamed_provisional: 1,
  new_owners: 1,
  existing_owners: 0,
  ownerships_new: 2,
  decisions_required: 0,
  consents_to_apply: 1,
  intent_notes: 0,
  same_name_owners: 0,
  sig: "s1",
  ...over,
});

const batch = (roster: RosterCounts = counts(), over: Record<string, unknown> = {}) => ({
  id: "b1",
  kind: "owner_roster",
  filename: "roster.csv",
  status: "PREVIEW",
  summary: { rows: 5, valid: 5, error_rows: 0, errors: [], errors_truncated: false, duplicates: 0, conflicts: 0, roster },
  created_by: "u",
  created_at: "2026-11-28T00:00:00Z",
  approved_at: null,
  ...over,
});

const row = (over: Partial<RosterRow>): RosterRow => ({
  row: 2,
  status: "MATCHED_UNIT",
  errors: [],
  name: "가상갑",
  kind_label: "개인",
  input: { jibun: null, building: "가빌라", dong: "가", ho: "302", asset_type: "UNIT" },
  asset: { key: "UNIT:u1", label: "가빌라 (신영동 214-23) 가동 2층302호" },
  candidates: [],
  candidate_count: 1,
  action: "RENAME",
  review: [],
  notes: [],
  group: "g1",
  decision: "new",
  existing: [],
  provisional_name: "가빌라 가동 2층302호 소유자(미확인)",
  intent: null,
  document_submitted: null,
  verified: true,
  ...over,
});

const ROWS: RosterRow[] = [
  row({}),
  row({
    row: 3,
    status: "AMBIGUOUS",
    asset: null,
    action: "SKIP",
    candidate_count: 2,
    candidates: [
      { key: "LAND:p1", label: "신영동 214-23", in_scope: true },
      { key: "LAND:p2", label: "구기동 214-23", in_scope: false },
    ],
    review: [{ code: "AMBIGUOUS", message: "후보가 여러 개입니다 — 자산을 고르세요" }],
    provisional_name: null,
  }),
  row({
    row: 4,
    name: "가*을",
    action: "SKIP",
    status: "MATCHED_LAND",
    decision: null,
    existing: [{ id: "o-1", name: "가*을" }],
    review: [{ code: "OWNER_DECISION", message: "같은 이름의 기존 소유자가 있습니다" }],
    provisional_name: null,
  }),
];

function setup(handler: (c: Call) => Response | Promise<Response> | undefined, role = "ADMIN") {
  const api = stubFetch(role, (c) => {
    const h = handler(c);
    if (h) return h;
    if (c.path === "/api/admin/imports/b1/roster-rows") {
      const f = new URL(c.url, "http://x").searchParams.get("filter");
      const items = f === "review" ? ROWS.filter((r) => r.action === "SKIP") : f === "ok" ? ROWS.filter((r) => r.action !== "SKIP") : ROWS;
      return json({ items, total: items.length, page: 1, page_size: 50 });
    }
    return undefined;
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup({ pointerEventsCheck: 0, applyAccept: false });
  render(
    <QueryClientProvider client={qc}>
      <ImportWizard kind="owner_roster" label="소유자 명부" columns={[{ value: "display_name", label: "소유자명" }]} />
    </QueryClientProvider>,
  );
  return { ...api, user };
}

async function upload(user: ReturnType<typeof userEvent.setup>) {
  const f = new File(["소유자명,지번\n가상갑,신영동 215\n"], "roster.csv", { type: "text/csv" });
  await user.upload(await screen.findByLabelText("파일 선택 (.xlsx 또는 .csv)"), f);
  await user.click(screen.getByRole("button", { name: "미리보기 만들기" }));
}

beforeEach(() => {
  setCsrfToken(null);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => vi.unstubAllGlobals());

describe("owner roster import (item U)", () => {
  it("column guide: Korean headers mapped to backend names; the header-only sample has no data row", () => {
    const spec = IMPORT_SPECS.owner_roster;
    expect(spec.columns.find((c) => c.name === "소유자명")).toMatchObject({ key: "display_name", required: true });
    expect(spec.columns.filter((c) => c.required)).toHaveLength(1);
    const admin = sampleCsv("owner_roster", true);
    expect(admin.trim().split("\n")).toHaveLength(1);
    expect(admin).toContain("연락처");
    expect(sampleCsv("owner_roster", false)).not.toContain("연락처");
  });

  it("confirmation and same-name texts", () => {
    expect(confirmationText(counts({ renamed_provisional: 3, new_owners: 2, existing_owners: 1 }))).toBe(
      "임시 소유자 3명의 이름이 확정되고 동의 기록은 유지됩니다 · 새 소유자 2명 · 기존 소유자 사용 1명",
    );
    expect(sameNameText(counts({ same_name_owners: 2 }))).toBe("같은 이름의 소유자가 2명 있어 나중에 합치기가 필요할 수 있습니다");
    expect(sameNameText(counts())).toBeNull();
  });

  it("preview: status counts, rows with the planned action, filters, candidate pick and owner choice post decisions", async () => {
    const { user, of } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(), 201);
      if (c.path === "/api/admin/imports/b1/roster-decisions") return json(batch(counts({ review_rows: 1, ok_rows: 4, sig: "s2" })));
      return undefined;
    });
    await upload(user);
    const statuses = await screen.findByTestId("roster-status-counts");
    expect(within(statuses).getByText(/호 일치/)).toHaveTextContent("호 일치 2");
    expect(within(statuses).getByText(/후보 여러 개/)).toHaveTextContent("1");
    expect(screen.getByTestId("roster-plan")).toHaveTextContent("임시 소유자 이름 확정 1명");
    const r2 = await screen.findByTestId("roster-row-2");
    expect(r2).toHaveTextContent("이름 확정(임시 소유자)");
    expect(r2).toHaveTextContent("소유자(미확인) → 명부 이름 (동의 기록 유지)");

    await user.click(screen.getByRole("tab", { name: /확인 필요/ }));
    await waitFor(() => expect(screen.queryByTestId("roster-row-2")).not.toBeInTheDocument());
    expect(await screen.findByTestId("roster-row-3")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("3행 자산 선택"), "LAND:p1");
    await waitFor(() => expect(of("POST", /roster-decisions$/)).toHaveLength(1));
    expect(of("POST", /roster-decisions$/)[0]!.body).toEqual({ rows: { "3": { asset: "LAND:p1" } }, groups: {} });
    expect(screen.getByRole("option", { name: "구기동 214-23 (편입 필지 밖)" })).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("4행 소유자 선택"), "o-1");
    await waitFor(() => expect(of("POST", /roster-decisions$/)).toHaveLength(2));
    expect(of("POST", /roster-decisions$/)[1]!.body).toEqual({ rows: {}, groups: { g1: "o-1" } });
    expect(screen.getByTestId("roster-plan")).toHaveTextContent("적용 4행");
  });

  it("approve needs the explicit confirmation text and sends skip_error_rows; then rollback explains what is restored", async () => {
    const { user, of } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(counts({ same_name_owners: 2 })), 201);
      if (c.path === "/api/admin/imports/b1/approve")
        return json(
          batch(counts(), {
            status: "APPROVED",
            summary: { ...batch().summary, applied: { applied: 3, renamed_provisional: 1, new_owners: 1, existing_owners: 0, ownerships_created: 2, land_shares_added: 1, consents_applied: 1, skipped_review: 2 } },
          }),
        );
      if (c.path === "/api/admin/imports/b1/rollback") return json({ ...batch(counts(), { status: "ROLLED_BACK" }), rollback: { removed: 4, conflict_count: 0, forced: false } });
      return undefined;
    });
    await upload(user);
    expect(await screen.findByTestId("roster-same-name")).toHaveTextContent("같은 이름의 소유자가 2명 있어 나중에 합치기가 필요할 수 있습니다");
    await user.click(screen.getByRole("button", { name: "승인…" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByTestId("roster-confirm-text")).toHaveTextContent("임시 소유자 1명의 이름이 확정되고 동의 기록은 유지됩니다 · 새 소유자 1명 · 기존 소유자 사용 0명");
    expect(dialog).toHaveTextContent("확인 필요·오류 2행은 건너뜁니다.");
    expect(of("POST", /approve$/)).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "승인 확인" }));
    await waitFor(() => expect(of("POST", /approve$/)).toHaveLength(1));
    expect(of("POST", /approve$/)[0]!.body).toEqual({ skip_error_rows: true });
    expect(await screen.findByTestId("roster-applied")).toHaveTextContent("임시 소유자 이름 확정 1명(동의 기록 유지)");

    await user.click(screen.getByRole("button", { name: "되돌리기" }));
    const rb = await screen.findByRole("alertdialog");
    expect(rb).toHaveTextContent("원래 임시 이름으로 돌아가고");
    await user.click(within(rb).getByRole("button", { name: "되돌리기 확인" }));
    await waitFor(() => expect(of("POST", /rollback$/)).toHaveLength(1));
  });

  it("approve is blocked while an existing-name choice is open", async () => {
    const { user } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(counts({ decisions_required: 1 })), 201);
      return undefined;
    });
    await upload(user);
    expect(await screen.findByText(/같은 이름의 기존 소유자가 있는 이름이 1개 있습니다/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "승인…" })).toBeDisabled();
  });

  it("a stale preview (roster_changed) is re-planned and shown again with the message", async () => {
    const { user, of } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(), 201);
      if (c.path === "/api/admin/imports/b1/approve") return json({ detail: { message: "roster_changed" } }, 409);
      if (c.path === "/api/admin/imports/b1/roster-decisions") return json(batch(counts({ new_owners: 0, renamed_provisional: 0, sig: "s3" })));
      return undefined;
    });
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "승인…" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "승인 확인" }));
    expect(await screen.findByText(/미리보기를 다시 계산했습니다/)).toBeInTheDocument();
    await waitFor(() => expect(of("POST", /roster-decisions$/)).toHaveLength(1));
    await waitFor(() => expect(screen.getByTestId("roster-plan")).toHaveTextContent("임시 소유자 이름 확정 0명"));
  });

  it("rollback conflicts: no partial rollback is offered for a roster", async () => {
    const { user } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(), 201);
      if (c.path === "/api/admin/imports/b1/approve") return json(batch(counts(), { status: "APPROVED", summary: { ...batch().summary, applied: { applied: 3 } } }));
      if (c.path === "/api/admin/imports/b1/rollback")
        return json({ detail: { message: "rollback conflicts", conflicts: [{ table: "owners", id: "o1", reason: "edited_since_import" }], conflict_count: 1, partial_allowed: false } }, 409);
      return undefined;
    });
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "승인…" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "승인 확인" }));
    await user.click(await screen.findByRole("button", { name: "되돌리기" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "되돌리기 확인" }));
    expect(await screen.findByText(/명부 가져오기는 일부만 되돌릴 수 없습니다/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "충돌 항목은 남기고 되돌리기" })).not.toBeInTheDocument();
  });

  it("non-admin: rows come masked from the server and there is no approve button", async () => {
    const { user } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(), 201);
      return undefined;
    }, "DATA_ENTRY");
    await upload(user);
    expect(await screen.findByTestId("roster-row-4")).toHaveTextContent("가*을");
    expect(screen.queryByRole("button", { name: "승인…" })).not.toBeInTheDocument();
    expect(screen.getByText(/관리자만 승인할 수 있습니다/)).toBeInTheDocument();
  });
});
