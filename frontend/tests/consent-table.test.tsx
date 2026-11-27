import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConsentsView } from "@/components/admin/ConsentsView";
import { IntentSelect } from "@/components/admin/IntentSelect";
import { setCsrfToken } from "@/lib/api";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

type Row = Record<string, unknown>;

function row(over: Row): Row {
  return {
    voter_id: "v-a",
    jibun: "서울 종로구 신영동 1-1",
    building_name: "너와나빌라",
    housing_type: "MULTI_UNIT",
    dong: "가",
    ho: "101",
    owner_display_name: "소유자 A",
    excluded: false,
    unit_reasons: [],
    active: true,
    intent: "UNKNOWN",
    document_submitted: false,
    document_verified: false,
    confirmed_on: null,
    agreed_on: null,
    method: null,
    note: null,
    joint_agree_count: null, joint_total_count: null,
    owner_count: 1,
    updated_by: null,
    updated_at: null,
    version: 3,
    ...over,
  };
}

const A = () => row({});
const B = () =>
  row({
    voter_id: "v-b",
    owner_display_name: "소유자 B",
    ho: "102",
    intent: "AGREE",
    document_submitted: true,
    document_verified: true,
    version: 5,
  });
const C = () => row({ voter_id: "v-c", owner_display_name: "소유자 C", ho: "103", intent: "DISAGREE", version: 1 });

const SNAP = {
  as_of: "2026-11-26",
  created_at: "2026-11-26T01:00:00Z",
  policy_version: 0,
  provisional: true,
  denominator: 3,
  intent_rate: 0.3333,
  official_rate: 0.3333,
  target_reached: null,
  counts_by_intent: { AGREE: 1, DISAGREE: 1, PENDING: 0, UNKNOWN: 1 },
  unverified_asset_count: 0,
};

const SERVER_SUMMARY = {
  as_of: "2026-11-26",
  policy_version: 0,
  provisional: true,
  reasons: [],
  denominator: 3,
  counts_by_intent: { AGREE: 5, DISAGREE: 1, PENDING: 0, UNKNOWN: 0 },
  intent_agree: 5,
  intent_rate: null,
  intent_rate_float: 0.5,
  official_agree: 0,
  official_rate: null,
  official_rate_float: null,
  target_reached: null,
  additional_needed: null,
};

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

interface Call {
  method: string;
  url: string;
  body: Record<string, unknown> | null;
}

interface Opts {
  role?: string;
  rows?: () => Row[];
  snapshot?: Record<string, unknown> | null;
  /** handler for PUT /api/admin/consents/:id; may return a promise to hold the response */
  put?: (id: string, body: Record<string, unknown>, n: number) => Response | Promise<Response>;
  explain?: Record<string, unknown>;
  superseded?: Row[];
  reactivated?: Row[];
  /** hold the dashboard (summary) response */
  dashboard?: Promise<Response>;
  /** custom handler for GET /api/admin/consents?... (receives the full url) */
  list?: (url: string) => Response | Promise<Response>;
}

function setup(opts: Opts = {}) {
  const calls: Call[] = [];
  let puts = 0;
  const rows = opts.rows ?? (() => [A(), B(), C()]);
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : null;
    calls.push({ method, url, body });
    const path = url.split("?")[0]!;
    if (path === "/api/auth/me") return json({ email: "t@example.org", role: opts.role ?? "ADMIN", csrf_token: "csrf" });
    if (path === "/api/admin/dashboard" && opts.dashboard) return opts.dashboard;
    if (path === "/api/admin/dashboard") return json({ latest_snapshot: opts.snapshot === undefined ? SNAP : opts.snapshot });
    if (path === "/api/admin/consents/superseded")
      return json({ items: opts.superseded ?? [], total: (opts.superseded ?? []).length, reactivated: opts.reactivated ?? [] });
    if (path === "/api/admin/consents" && method === "GET")
      return opts.list ? opts.list(url) : json({ items: rows(), total: rows().length });
    if (/^\/api\/admin\/consents\/[^/]+\/explain$/.test(path))
      return json(opts.explain ?? { voter_id: "x", active: true, reasons: ["INCLUDED"], unit_reasons: [] });
    if (/^\/api\/admin\/consents\/[^/]+$/.test(path) && method === "PUT") {
      puts += 1;
      const id = decodeURIComponent(path.split("/").pop()!);
      return (opts.put ?? (() => json({ detail: "no handler" }, 500)))(id, body!, puts);
    }
    if (path.startsWith("/api/admin/assets/")) return json({ items: [], total: 0 });
    return json({ detail: "unhandled" }, 404);
  });
  vi.stubGlobal("fetch", fn);
  const putCalls = () => calls.filter((c) => c.method === "PUT");
  const listCalls = () => calls.filter((c) => c.method === "GET" && c.url.startsWith("/api/admin/consents?"));
  return { calls, putCalls, listCalls };
}

async function renderView() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
  const user = userEvent.setup({ pointerEventsCheck: 0 });
  render(
    <QueryClientProvider client={qc}>
      <ConsentsView />
    </QueryClientProvider>,
  );
  // the screen sits behind the admin layout's session guard in the app: wait for the role like it does
  await screen.findByText(/현재 권한: /);
  return { user, qc };
}

const intentBox = (owner: string) => screen.findByRole("combobox", { name: `${owner} 동의 상태` });
const submittedBox = (owner: string) => screen.findByRole("checkbox", { name: `${owner} 동의서 제출` });
const verifiedBox = (owner: string) => screen.findByRole("checkbox", { name: `${owner} 검증` });

async function choose(user: ReturnType<typeof userEvent.setup>, owner: string, label: string) {
  await user.click(await intentBox(owner));
  await user.click(await screen.findByRole("option", { name: label }));
}

function deferred() {
  let resolve!: (r: Response) => void;
  const promise = new Promise<Response>((r) => (resolve = r));
  return { promise, resolve };
}

const okRow = (r: Row, patch: Row, version: number) => json({ row: { ...r, ...patch, version }, summary: SERVER_SUMMARY });

beforeEach(() => {
  setCsrfToken(null);
  toastMock.error.mockClear();
  toastMock.success.mockClear();
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("IntentSelect", () => {
  it("shows the Korean label with the value and never relies on colour alone", () => {
    render(<IntentSelect value="PENDING" onChange={() => {}} aria-label="소유자 X 동의 상태" />);
    const box = screen.getByRole("combobox", { name: "소유자 X 동의 상태" });
    expect(box).toHaveTextContent("보류");
  });
});

describe("consent table", () => {
  it("changing intent calls PUT with the row version and updates the row immediately (optimistic)", async () => {
    const d = deferred();
    const { putCalls } = setup({ put: () => d.promise });
    const { user } = await renderView();

    await choose(user, "소유자 A", "동의");

    // not resolved yet, but the control already shows the new value
    expect(await intentBox("소유자 A")).toHaveTextContent("동의");
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    expect(putCalls()[0]!.url).toBe("/api/admin/consents/v-a");
    expect(putCalls()[0]!.body).toEqual({ intent: "AGREE", version: 3 });

    d.resolve(okRow(A(), { intent: "AGREE" }, 4));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("저장됨"));
    expect(await intentBox("소유자 A")).toHaveTextContent("동의");
  });

  it("failed PUT restores the previous intent and shows an error toast", async () => {
    setup({ put: () => json({ detail: "boom" }, 500) });
    const { user } = await renderView();

    await choose(user, "소유자 A", "동의");

    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(String(toastMock.error.mock.calls[0]![0])).toContain("저장하지 못했습니다");
    expect(await intentBox("소유자 A")).toHaveTextContent("미확인");
  });

  it("a network failure restores the value and offers a retry", async () => {
    setup({ put: () => Promise.reject(new TypeError("Failed to fetch")) });
    const { user } = await renderView();
    await choose(user, "소유자 A", "보류");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(toastMock.error.mock.calls[0]![1]).toMatchObject({ action: { label: "다시 시도" } });
    expect(await intentBox("소유자 A")).toHaveTextContent("미확인");
  });

  it("409 stale_version shows the conflict message and refetches", async () => {
    let current = A();
    const { listCalls } = setup({
      rows: () => [current, B(), C()],
      put: () => {
        current = row({ intent: "DISAGREE", version: 4 }); // someone else changed it
        return json({ detail: "stale_version", current_version: 4 }, 409);
      },
    });
    const { user } = await renderView();
    await choose(user, "소유자 A", "동의");

    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith("다른 관리자가 먼저 수정했습니다. 최신 값으로 갱신했습니다"),
    );
    await waitFor(() => expect(listCalls().length).toBeGreaterThanOrEqual(2));
    await waitFor(async () => expect(await intentBox("소유자 A")).toHaveTextContent("비동의"));
  });

  it("409 VOTER_UNIT_INACTIVE explains and refetches", async () => {
    const { listCalls } = setup({ put: () => json({ detail: "VOTER_UNIT_INACTIVE" }, 409) });
    const { user } = await renderView();
    await choose(user, "소유자 A", "동의");

    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(String(toastMock.error.mock.calls[0]![0])).toContain("대체");
    await waitFor(() => expect(listCalls().length).toBeGreaterThanOrEqual(2));
    expect(await intentBox("소유자 A")).toHaveTextContent("미확인");
  });

  it("403 reverts the value with the permission message", async () => {
    setup({ put: () => json({ detail: "forbidden" }, 403) });
    const { user } = await renderView();
    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith("이 작업을 수행할 권한이 없습니다."));
    expect(await intentBox("소유자 A")).toHaveTextContent("미확인");
  });

  it("summary counts update optimistically and then use the server summary", async () => {
    const d = deferred();
    setup({ put: () => d.promise });
    const { user } = await renderView();

    await waitFor(() => expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("1"));
    expect(screen.getByTestId("summary-UNKNOWN")).toHaveTextContent("1");

    await choose(user, "소유자 A", "동의");
    expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("2");
    expect(screen.getByTestId("summary-UNKNOWN")).toHaveTextContent("0");

    d.resolve(okRow(A(), { intent: "AGREE" }, 4));
    await waitFor(() => expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("5"));
  });

  it("a summary that arrives while a change is in flight is not corrupted by the later rollback", async () => {
    const dash = deferred();
    const put = deferred();
    setup({ dashboard: dash.promise, put: () => put.promise });
    const { user } = await renderView();
    expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("—"); // not loaded: unknown, never 0

    await choose(user, "소유자 A", "동의"); // optimistic change while there is no summary yet
    expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("—");

    dash.resolve(json({ latest_snapshot: SNAP })); // server counts: AGREE 1, UNKNOWN 1 (no knowledge of the change)
    await waitFor(() => expect(screen.getByTestId("summary-AGREE")).not.toHaveTextContent("—"));

    put.resolve(json({ detail: "x" }, 500));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(screen.getByTestId("summary-AGREE")).toHaveTextContent(/^1$/);
    expect(screen.getByTestId("summary-UNKNOWN")).toHaveTextContent(/^1$/);
  });

  it("summary rolls back when the save fails", async () => {
    setup({ put: () => json({ detail: "x" }, 500) });
    const { user } = await renderView();
    await waitFor(() => expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("1"));
    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("1");
    expect(screen.getByTestId("summary-UNKNOWN")).toHaveTextContent("1");
  });

  it("a second change to the same control while its save is in flight is queued, not dropped", async () => {
    const first = deferred();
    const { putCalls } = setup({
      put: (_id, _body, n) => (n === 1 ? first.promise : okRow(A(), { intent: "DISAGREE" }, 5)),
    });
    const { user } = await renderView();

    await choose(user, "소유자 A", "동의");
    await choose(user, "소유자 A", "비동의"); // same control, first PUT still in flight
    expect(await intentBox("소유자 A")).toHaveTextContent("비동의"); // typed value stays visible
    expect(putCalls()).toHaveLength(1); // not sent in parallel

    first.resolve(okRow(A(), { intent: "AGREE" }, 4));
    await waitFor(() => expect(putCalls()).toHaveLength(2));
    expect(putCalls()[0]!.body).toEqual({ intent: "AGREE", version: 3 });
    expect(putCalls()[1]!.body).toEqual({ intent: "DISAGREE", version: 4 }); // version from PUT #1
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("저장됨"));
    expect(await intentBox("소유자 A")).toHaveTextContent("비동의");
  });

  it("rapid changes on different controls of one row are queued in order with the returned version", async () => {
    const first = deferred();
    const { putCalls } = setup({
      put: (_id, _body, n) => (n === 1 ? first.promise : okRow(A(), { document_submitted: true, intent: "AGREE" }, 5)),
    });
    const { user } = await renderView();

    await choose(user, "소유자 A", "동의");
    await user.click(await submittedBox("소유자 A"));
    expect(putCalls()).toHaveLength(1);
    expect(await submittedBox("소유자 A")).toBeChecked(); // optimistic

    first.resolve(okRow(A(), { intent: "AGREE" }, 4));
    await waitFor(() => expect(putCalls()).toHaveLength(2));
    expect(putCalls()[0]!.body).toEqual({ intent: "AGREE", version: 3 });
    expect(putCalls()[1]!.body).toEqual({ document_submitted: true, version: 4 });
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("저장됨"));
    expect(putCalls()).toHaveLength(2);
  });

  it("after a 409 with a filter switched in between, the next change carries the refetched version", async () => {
    let a = A();
    const { putCalls, listCalls } = setup({
      rows: () => [a, B(), C()],
      put: (_id, _body, n) => {
        if (n === 1) {
          a = row({ version: 4, note: "다른 관리자 메모" });
          return json({ detail: "stale_version", current_version: 4 }, 409);
        }
        return okRow(a, { intent: "AGREE" }, 5);
      },
    });
    const { user } = await renderView();
    await intentBox("소유자 A");
    // the unfiltered page stays cached while the user looks at a filtered one
    await user.selectOptions(screen.getByLabelText("동의 상태"), "UNKNOWN");
    await waitFor(() => expect(listCalls().some((c) => c.url.includes("intent=UNKNOWN"))).toBe(true));
    await intentBox("소유자 A");

    await choose(user, "소유자 A", "동의");
    await waitFor(() =>
      expect(toastMock.error).toHaveBeenCalledWith("다른 관리자가 먼저 수정했습니다. 최신 값으로 갱신했습니다"),
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "소유자 A 비고 편집" })).toHaveTextContent("다른 관리자 메모"));
    expect(putCalls()).toHaveLength(1); // nothing retried automatically

    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(putCalls()).toHaveLength(2));
    expect(putCalls()[1]!.body).toEqual({ intent: "AGREE", version: 4 });
  });

  it("a late refetch with an older version never rolls back a saved row", async () => {
    let served: Row[] = [A(), B(), C()];
    const { putCalls, listCalls } = setup({
      rows: () => served,
      put: () => okRow(A(), { intent: "AGREE" }, 4),
    });
    const { user, qc } = await renderView();
    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("저장됨"));

    const before = listCalls().length;
    await qc.invalidateQueries({ queryKey: ["consents", "list"] }); // server still serves version 3
    expect(listCalls().length).toBeGreaterThan(before);
    expect(await intentBox("소유자 A")).toHaveTextContent("동의");

    served = [A(), B(), C()];
    await user.click(await submittedBox("소유자 A"));
    await waitFor(() => expect(putCalls()).toHaveLength(2));
    expect(putCalls()[1]!.body).toEqual({ document_submitted: true, version: 4 });
  });

  it("the retry action re-sends with the version that was sent, so a concurrent change answers 409", async () => {
    let a = A();
    const { putCalls } = setup({
      rows: () => [a, B(), C()],
      put: (_id, _body, n) => (n === 1 ? json({ detail: "boom" }, 500) : json({ detail: "stale_version", current_version: 4 }, 409)),
    });
    const { user, qc } = await renderView();
    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());

    a = row({ version: 4, note: "다른 관리자 메모" }); // someone else saves meanwhile; the page refetches it
    await qc.invalidateQueries({ queryKey: ["consents", "list"] });
    await waitFor(() => expect(screen.getByRole("button", { name: "소유자 A 비고 편집" })).toHaveTextContent("다른 관리자 메모"));

    const action = toastMock.error.mock.calls[0]![1].action;
    action.onClick();
    await waitFor(() => expect(putCalls()).toHaveLength(2));
    expect(putCalls()[1]!.body).toEqual({ intent: "AGREE", version: 3 });
  });

  it("a failed queued change reverts only its own fields to the last confirmed row", async () => {
    const first = deferred();
    const second = deferred();
    const { putCalls } = setup({ put: (_id, _body, n) => (n === 1 ? first.promise : second.promise) });
    const { user } = await renderView();
    expect(await verifiedBox("소유자 B")).toBeChecked();
    await choose(user, "소유자 B", "비동의");
    await user.click(await screen.findByRole("button", { name: "소유자 B 비고 편집" }));
    await user.type(screen.getByRole("textbox", { name: "소유자 B 비고" }), "메모{Enter}");

    first.resolve(okRow(B(), { intent: "DISAGREE", document_verified: false }, 6));
    await waitFor(() => expect(putCalls()).toHaveLength(2));
    expect(putCalls()[1]!.body).toEqual({ note: "메모", version: 6 });
    second.resolve(json({ detail: "x" }, 500));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());

    expect(await intentBox("소유자 B")).toHaveTextContent("비동의"); // confirmed change stays
    expect(await verifiedBox("소유자 B")).not.toBeChecked();
    expect(screen.getByRole("button", { name: "소유자 B 비고 편집" })).not.toHaveTextContent("메모");
  });

  it("a failed request drops the queued ones behind it and restores the whole row", async () => {
    const first = deferred();
    const { putCalls } = setup({ put: () => first.promise });
    const { user } = await renderView();
    await choose(user, "소유자 A", "동의");
    await user.click(await submittedBox("소유자 A"));
    first.resolve(json({ detail: "x" }, 500));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(putCalls()).toHaveLength(1);
    expect(await intentBox("소유자 A")).toHaveTextContent("미확인");
    expect(await submittedBox("소유자 A")).not.toBeChecked();
  });
});

describe("roles", () => {
  async function states(owner: string) {
    const intent = await intentBox(owner);
    const submitted = await submittedBox(owner);
    const verified = await verifiedBox(owner);
    return {
      intent: intent.hasAttribute("disabled") || intent.getAttribute("data-disabled") !== null,
      submitted: (submitted as HTMLInputElement).disabled,
      verified: (verified as HTMLInputElement).disabled,
    };
  }

  it("READ_ONLY has all controls disabled", async () => {
    setup({ role: "READ_ONLY" });
    await renderView();
    expect(await states("소유자 B")).toEqual({ intent: true, submitted: true, verified: true });
    expect(screen.queryByRole("button", { name: /비고 편집/ })).toBeNull();
    expect(screen.getByText(/현재 권한: 열람 전용/)).toBeInTheDocument();
  });

  it("CONSENT_REVIEWER can only toggle verification", async () => {
    setup({ role: "CONSENT_REVIEWER" });
    await renderView();
    expect(await states("소유자 B")).toEqual({ intent: true, submitted: true, verified: false });
    expect(screen.queryByRole("button", { name: /비고 편집/ })).toBeNull();
  });

  it("DATA_ENTRY cannot toggle verification", async () => {
    setup({ role: "DATA_ENTRY" });
    await renderView();
    expect(await states("소유자 B")).toEqual({ intent: false, submitted: false, verified: true });
    expect(screen.getByRole("button", { name: /소유자 B 비고 편집/ })).toBeInTheDocument();
  });

  it("ADMIN can edit everything", async () => {
    setup({ role: "ADMIN" });
    await renderView();
    expect(await states("소유자 B")).toEqual({ intent: false, submitted: false, verified: false });
  });

  it("verification checkbox is disabled when the document is not submitted, with the reason", async () => {
    setup({ role: "ADMIN" });
    await renderView();
    const box = await verifiedBox("소유자 A");
    expect(box).toBeDisabled();
    expect(box).toHaveAccessibleDescription(/제출된 동의서가 있어야/);
  });

  it("a reviewer toggling verification sends only document_verified", async () => {
    const { putCalls } = setup({
      role: "CONSENT_REVIEWER",
      rows: () => [row({ document_submitted: true }), B(), C()],
      put: () => okRow(A(), { document_submitted: true, document_verified: true }, 4),
    });
    const { user } = await renderView();
    await user.click(await verifiedBox("소유자 A"));
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    expect(putCalls()[0]!.body).toEqual({ document_verified: true, version: 3 });
  });
});

describe("verification reset", () => {
  it("editing intent shows the verification-reset notice when the row was verified", async () => {
    const d = deferred();
    setup({ put: () => d.promise });
    const { user } = await renderView();
    expect(await verifiedBox("소유자 B")).toBeChecked();

    await choose(user, "소유자 B", "비동의");

    expect(await verifiedBox("소유자 B")).not.toBeChecked();
    const table = screen.getByRole("table");
    expect(within(table).getByText(/검증이 해제되었습니다/)).toBeInTheDocument();
    d.resolve(okRow(B(), { intent: "DISAGREE", document_verified: false }, 6));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("저장됨"));
    expect(within(table).getByText(/검증이 해제되었습니다/)).toBeInTheDocument();
  });

  it("the 검증 column header explains the rule", async () => {
    setup();
    await renderView();
    const header = await screen.findByRole("columnheader", { name: /검증/ });
    const help = within(header).getByRole("button", { name: /검증 규칙/ });
    await userEvent.setup().click(help);
    expect(screen.getByRole("tooltip")).toHaveTextContent(/동의 상태.*제출.*검증이 해제/);
  });
});

describe("summary strip", () => {
  it("null official_rate renders 산정 불가 not 0%, with the provisional badge and no goal message", async () => {
    setup({ snapshot: { ...SNAP, official_rate: null, intent_rate: 0.4, provisional: true, target_reached: true } });
    await renderView();
    const official = await screen.findByRole("region", { name: /공식\(잠정\) 동의율/ });
    expect(within(official).getByText("산정 불가")).toBeInTheDocument();
    expect(official).not.toHaveTextContent("0%");
    expect(within(official).getByText("잠정")).toBeInTheDocument();
    expect(screen.queryByText(/목표 달성/)).toBeNull();
    const intent = screen.getByRole("region", { name: /의사 확인 기준 동의율/ });
    expect(intent).toHaveTextContent("40.0%");
  });

  it("shows 산정 불가 when there is no snapshot at all", async () => {
    setup({ snapshot: null });
    await renderView();
    const official = await screen.findByRole("region", { name: /공식\(잠정\) 동의율/ });
    expect(within(official).getByText("산정 불가")).toBeInTheDocument();
  });
});

describe("explain dialog", () => {
  it("explain dialog maps reason codes to Korean", async () => {
    setup({ explain: { voter_id: "v-b", active: true, reasons: ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"], unit_reasons: [] } });
    const { user } = await renderView();
    await user.click(await screen.findByRole("button", { name: "소유자 B 근거 보기" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/의사 확인 기준 동의율에는 포함/)).toBeInTheDocument();
    expect(within(dialog).getByText(/검증이 끝나지 않아 공식/)).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("DOCUMENT_NOT_VERIFIED");
  });

  it("pre-merge fix 3/6: missing and stale co-owner counts are explained", async () => {
    setup({ explain: { voter_id: "v-b", active: true, reasons: ["JOINT_COUNT_STALE"], unit_reasons: [] } });
    const { user } = await renderView();
    await user.click(await screen.findByRole("button", { name: "소유자 B 근거 보기" }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/현재 소유자 수와 달라/)).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("JOINT_COUNT_STALE");
  });
});

describe("inline editing", () => {
  it("inline note edit commits on blur and cancels on Escape", async () => {
    const { putCalls } = setup({ put: () => okRow(A(), { note: "전화 확인" }, 4) });
    const { user } = await renderView();

    await user.click(await screen.findByRole("button", { name: "소유자 A 비고 편집" }));
    let input = screen.getByRole("textbox", { name: "소유자 A 비고" });
    await user.type(input, "취소할 메모{Escape}");
    expect(screen.queryByRole("textbox", { name: "소유자 A 비고" })).toBeNull();
    expect(putCalls()).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "소유자 A 비고 편집" }));
    input = screen.getByRole("textbox", { name: "소유자 A 비고" });
    await user.type(input, "전화 확인");
    fireEvent.blur(input);
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    expect(putCalls()[0]!.body).toEqual({ note: "전화 확인", version: 3 });
    await waitFor(() => expect(screen.getByRole("button", { name: "소유자 A 비고 편집" })).toHaveTextContent("전화 확인"));
  });

  it("an over-long note is rejected locally and not sent", async () => {
    const { putCalls } = setup();
    const { user } = await renderView();
    await user.click(await screen.findByRole("button", { name: "소유자 A 비고 편집" }));
    const input = screen.getByRole("textbox", { name: "소유자 A 비고" });
    fireEvent.change(input, { target: { value: "가".repeat(2001) } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByText(/2000자 이하/)).toBeInTheDocument();
    expect(putCalls()).toHaveLength(0);
  });
});

describe("superseded", () => {
  it("superseded section lists rows with an explanation", async () => {
    setup({
      superseded: [
        row({ voter_id: "v-old", owner_display_name: "소유자 Z", active: false, intent: "AGREE", superseded_by: ["v-new-1234567890"] }),
      ],
    });
    const { user } = await renderView();
    await user.click(await screen.findByRole("tab", { name: /재검토 필요/ }));
    expect(await screen.findByText("소유자 Z")).toBeInTheDocument();
    expect(screen.getByText(/병합되거나 대체/)).toBeInTheDocument();
    // read-only: no editing controls in this section
    expect(screen.queryByRole("combobox", { name: /소유자 Z/ })).toBeNull();
  });
});

describe("reactivated (T7)", () => {
  it("units that came back with a prior consent are flagged for re-check and counted in the tab", async () => {
    setup({ reactivated: [row({ voter_id: "v-back", owner_display_name: "소유자 R", intent: "AGREE", document_verified: true })] });
    const { user } = await renderView();
    await user.click(await screen.findByRole("tab", { name: /재검토 필요 \(대체된 대상\) 1건/ }));
    const box = await screen.findByTestId("reactivated");
    expect(box).toHaveTextContent("다시 활성화된 대상");
    expect(box).toHaveTextContent("소유자 R");
    expect(box).toHaveTextContent("동의서 검증됨");
  });
});

describe("privacy", () => {
  it("never renders contact fields and does not touch localStorage", async () => {
    const spy = vi.spyOn(Storage.prototype, "setItem");
    setup();
    await renderView();
    await intentBox("소유자 A");
    expect(document.body.textContent).not.toMatch(/연락처|전화번호|010-/);
    expect(spy).not.toHaveBeenCalled();
  });
});

describe("I11: optimistic edits never cancel the first fetch of a newly selected filter", () => {
  it("switch filter, edit a row at once: the new filter's rows still load", async () => {
    const held = deferred();
    const { putCalls } = setup({
      list: (url) => (url.includes("intent=DISAGREE") ? held.promise : json({ items: [A(), B(), C()], total: 3 })),
      put: (_id, body) => okRow(A(), body, 4),
    });
    const { user } = await renderView();
    await intentBox("소유자 A");
    await user.selectOptions(screen.getByLabelText("동의 상태"), "DISAGREE");
    // the previous page is still shown as placeholder while the DISAGREE page loads; edit it now
    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    held.resolve(json({ items: [C()], total: 1 }));
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "소유자 A 동의 상태" })).toBeNull());
    expect(await intentBox("소유자 C")).toHaveTextContent("비동의");
  });

  it("a failed save never stamps old values over a newer refetched row", async () => {
    const d = deferred();
    let served: Row[] = [A(), B(), C()];
    setup({ rows: () => served, put: () => d.promise });
    const { user, qc } = await renderView();
    await choose(user, "소유자 A", "동의");
    // meanwhile another admin saved a newer version that a refetch brings in
    served = [row({ version: 9, intent: "PENDING", note: "다른 관리자" }), B(), C()];
    await qc.invalidateQueries({ queryKey: ["consents", "list"] });
    d.resolve(json({ detail: "boom" }, 500));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(await intentBox("소유자 A")).toHaveTextContent("보류");
  });
});

describe("co-owner consent counts (I2: exact, never a decimal)", () => {
  const J = (over: Row = {}) =>
    row({ voter_id: "v-j", owner_display_name: "공유자 갑 외 2", unit_reasons: ["CO_OWNERSHIP_MERGED"], owner_count: 3, version: 2, ...over });
  const CELL = "공유자 갑 외 2 공유자 동의 (동의 인원/전체 인원)";

  it("only multi-owner units get the editable '동의 인원/전체 인원' cell; a valid entry PUTs integer counts", async () => {
    const { putCalls } = setup({ rows: () => [A(), J()], put: (_id, body) => okRow(J(), body, 3) });
    const { user } = await renderView();
    expect(screen.queryByRole("button", { name: "소유자 A 공유자 동의 (동의 인원/전체 인원) 편집" })).toBeNull();
    await user.click(await screen.findByRole("button", { name: "공유자 갑 외 2 공유자 동의 (동의 인원/전체 인원) 편집" }));
    const input = await screen.findByRole("textbox", { name: "공유자 갑 외 2 공유자 동의 (동의 인원/전체 인원)" });
    await user.type(input, "4/3{Enter}");
    expect(toastMock.error).toHaveBeenCalled();
    expect(putCalls()).toHaveLength(0);
    await user.click(await screen.findByRole("button", { name: "공유자 갑 외 2 공유자 동의 (동의 인원/전체 인원) 편집" }));
    const again = await screen.findByRole("textbox", { name: "공유자 갑 외 2 공유자 동의 (동의 인원/전체 인원)" });
    await user.clear(again);
    await user.type(again, "2/3{Enter}");
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    expect(putCalls()[0]!.body).toEqual({ joint_agree_count: 2, joint_total_count: 3, version: 2 });
  });

  it("R6: the expected total (owner count) is shown and is the default denominator", async () => {
    const { putCalls } = setup({ rows: () => [J()], put: (_id, body) => okRow(J(), body, 3) });
    const { user } = await renderView();
    expect(await screen.findByTestId("joint-expected-v-j")).toHaveTextContent("전체 3명");
    // a bare number is the agreeing co-owners; the denominator defaults to the owner count
    await user.click(await screen.findByRole("button", { name: `${CELL} 편집` }));
    await user.type(await screen.findByRole("textbox", { name: CELL }), "3{Enter}");
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    expect(putCalls()[0]!.body).toEqual({ joint_agree_count: 3, joint_total_count: 3, version: 2 });
  });

  it("R6: a total that is not the unit's owner count is refused before any request", async () => {
    const { putCalls } = setup({ rows: () => [J()], put: (_id, body) => okRow(J(), body, 3) });
    const { user } = await renderView();
    await user.click(await screen.findByRole("button", { name: `${CELL} 편집` }));
    await user.type(await screen.findByRole("textbox", { name: CELL }), "1/1{Enter}");
    expect(toastMock.error).toHaveBeenCalledWith(expect.stringContaining("소유자 수(3명)"));
    expect(putCalls()).toHaveLength(0);
  });

  it("R6: the server's joint_total_count_mismatch 422 is explained with the expected total", async () => {
    setup({ rows: () => [J({ owner_count: 2 })], put: () => json({ detail: "joint_total_count_mismatch", expected_total: 3 }, 422) });
    const { user } = await renderView();
    await user.click(await screen.findByRole("button", { name: `${CELL} 편집` }));
    await user.type(await screen.findByRole("textbox", { name: CELL }), "2/2{Enter}");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith(expect.stringContaining("소유자 수(3명)와 같아야")));
  });

  it("R6: a stored total that no longer matches the owner count is flagged (not counted)", async () => {
    setup({ rows: () => [J({ intent: "AGREE", joint_agree_count: 2, joint_total_count: 2 })] });
    await renderView();
    expect(await screen.findByTestId("joint-stale-v-j")).toHaveTextContent("소유자 수(3명)와 달라 산정 미반영");
  });

  it("(D') a parcel 공유지연명 공유인 count that differs is a reference warning only", async () => {
    setup({ rows: () => [J({ parcel_co_owner_counts: [4] })] });
    await renderView();
    expect(await screen.findByTestId("co-owner-ref-v-j")).toHaveTextContent("공유지연명 공유인 4명 — 소유자 수와 다름(동의율 영향 없음)");
  });

  it("(D') a matching parcel count shows no warning", async () => {
    setup({ rows: () => [J({ parcel_co_owner_counts: [3] })] });
    await renderView();
    await waitFor(() => expect(screen.getAllByRole("row").length).toBeGreaterThan(1));
    expect(screen.queryByTestId("co-owner-ref-v-j")).toBeNull();
  });
});

describe("incomplete co-owner consent in the summary (pre-merge fix 3)", () => {
  it("shows how many AGREE units are not in the rates, without changing the AGREE count", async () => {
    setup({ snapshot: { ...SNAP, counts_by_intent: { AGREE: 4, DISAGREE: 1, PENDING: 0, UNKNOWN: 1 }, agree_incomplete_joint: 2 } });
    await renderView();
    await waitFor(() => expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("4"));
    expect(screen.getByTestId("summary-agree-incomplete")).toHaveTextContent("공유자 동의 확인 중 2건 (동의율 미반영)");
  });

  it("no note when every AGREE unit is counted", async () => {
    setup({ snapshot: { ...SNAP, agree_incomplete_joint: 0 } });
    await renderView();
    await waitFor(() => expect(screen.getByTestId("summary-AGREE")).toHaveTextContent("1"));
    expect(screen.queryByTestId("summary-agree-incomplete")).toBeNull();
  });
});

describe("(C) empty state points to the 세대 list", () => {
  it("with no consent targets at all, says owners come first and links to 세대·건물 소유자/동의", async () => {
    setup({ rows: () => [] });
    await renderView();
    const hint = await screen.findByTestId("consents-empty-hint");
    expect(hint).toHaveTextContent("소유자를 먼저 지정하세요");
    expect(within(hint).getByRole("link", { name: /세대·건물 소유자\/동의/ })).toHaveAttribute("href", "/admin/units");
    expect(within(hint).getByTestId("consents-empty-cta")).toHaveClass("bg-primary"); // (F) a prominent button-like link
  });
});
