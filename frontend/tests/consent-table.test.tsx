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

/** (0012) a flat fixture row is ONE owner of a single-owner unit; owner_id = the row's voter_id. */
function member(r: Row): Row {
  return {
    owner_id: r.voter_id, display_name: r.owner_display_name, is_provisional: false, whereabouts_unknown: false, kind: "PRIVATE",
    intent: r.intent, document_submitted: r.document_submitted, document_verified: r.document_verified,
    confirmed_on: r.confirmed_on, agreed_on: r.agreed_on, method: r.method, note: r.note, version: r.version,
    updated_at: r.updated_at, updated_by: r.updated_by,
  };
}

function asUnit(r: Row): Row {
  if (r.members) return r;
  const agree = r.intent === "AGREE";
  return {
    voter_id: r.voter_id, population: "BUILDING", jibun: r.jibun, building_name: r.building_name, housing_type: r.housing_type,
    dong: r.dong, ho: r.ho, owner_display_name: r.owner_display_name, excluded: r.excluded, unit_reasons: r.unit_reasons,
    owner_count: 1, active: r.active, result: r.intent, agree_count: agree ? 1 : 0,
    verified_agree_count: agree && r.document_verified ? 1 : 0, official: agree && !!r.document_verified,
    threshold: "1/1", threshold_num: 1, threshold_den: 1, members: [member(r)], parcel_co_owner_counts: r.parcel_co_owner_counts,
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

const dashRate = (population: string, over: Row = {}): Row => ({
  population, denominator: 3, counts_by_result: { AGREE: 1, DISAGREE: 1, PENDING: 0, UNKNOWN: 1 }, intent_agree: 1,
  intent_rate: 0.3333, official_agree: 0, official_rate: null, provisional: true, reasons: [], target: null,
  target_reached: null, additional_needed: null, joint_units: 0, joint_partial: 0, ...over,
});

/** (0012) dashboard latest_snapshot: two rates, never combined */
const SNAP = {
  as_of: "2026-11-26",
  created_at: "2026-11-26T01:00:00Z",
  policy_version: 0,
  provisional: true,
  building_rate: dashRate("BUILDING"),
  land_rate: dashRate("LAND", { denominator: 2, counts_by_result: { AGREE: 0, DISAGREE: 0, PENDING: 0, UNKNOWN: 2 }, intent_agree: 0, intent_rate: 0 }),
  unverified_asset_count: 0,
};

const SERVER_SUMMARY = {
  as_of: "2026-11-26",
  policy_version: 0,
  provisional: true,
  reasons: [],
  blockers: [],
  building_rate: { ...dashRate("BUILDING"), counts_by_result: { AGREE: 5, DISAGREE: 1, PENDING: 0, UNKNOWN: 0 }, intent_agree: 5, intent_rate: { num: 1, den: 2 }, intent_rate_float: 0.5 },
  land_rate: dashRate("LAND"),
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
  /** body of GET /api/admin/consents/owners/:id (default: the owner's units among `rows`) */
  owner?: (id: string) => unknown;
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
      return json({ items: opts.superseded ?? [], total: (opts.superseded ?? []).length });
    if (path === "/api/admin/consents" && method === "GET")
      return opts.list ? opts.list(url) : json({ items: rows().map(asUnit), total: rows().length });
    if (/^\/api\/admin\/consents\/[^/]+\/explain$/.test(path))
      return json(opts.explain ?? { voter_id: "x", active: true, reasons: ["INCLUDED"], unit_reasons: [] });
    if (/^\/api\/admin\/consents\/owners\/[^/]+$/.test(path) && method === "GET") {
      // (0012) the owner's units of both populations (chips 건물 / 토지)
      const id = decodeURIComponent(path.split("/").pop()!);
      if (opts.owner) return json(opts.owner(id));
      const units = rows().map(asUnit).filter((u) => (u.members as Row[]).some((m) => m.owner_id === id));
      return units.length ? json({ consent: (units[0]!.members as Row[]).find((m) => m.owner_id === id), units }) : json({ detail: "owner not found" }, 404);
    }
    if (/^\/api\/admin\/consents\/owners\/[^/]+$/.test(path) && method === "PUT") {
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

const intentBox = (owner: string) => screen.findByRole("combobox", { name: `${owner} 동의` });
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

const okRow = (r: Row, patch: Row, version: number) => {
  const next = { ...r, ...patch, version };
  return json({ consent: member(next), units: [asUnit(next)], summary: SERVER_SUMMARY });
};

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
    expect(putCalls()[0]!.url).toBe("/api/admin/consents/owners/v-a");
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

  it("409 OWNER_NOT_IN_ANY_UNIT explains and refetches", async () => {
    const { listCalls } = setup({ put: () => json({ detail: "OWNER_NOT_IN_ANY_UNIT" }, 409) });
    const { user } = await renderView();
    await choose(user, "소유자 A", "동의");

    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(String(toastMock.error.mock.calls[0]![0])).toContain("더 이상 동의 대상에 속하지 않습니다");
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

  it("(0012) the summary changes only with the server's answer (a derived unit result is never guessed)", async () => {
    const d = deferred();
    setup({ put: () => d.promise });
    const { user } = await renderView();

    await waitFor(() => expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent("1"));
    expect(screen.getByTestId("summary-BUILDING-UNKNOWN")).toHaveTextContent("1");

    await choose(user, "소유자 A", "동의");
    expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent(/^1$/); // no optimistic arithmetic

    d.resolve(okRow(A(), { intent: "AGREE" }, 4));
    await waitFor(() => expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent("5"));
    // the 토지 rate is its own block
    expect(screen.getByTestId("summary-LAND-UNKNOWN")).toHaveTextContent("1");
  });

  it("a summary that arrives while a change is in flight is not corrupted by the later rollback", async () => {
    const dash = deferred();
    const put = deferred();
    setup({ dashboard: dash.promise, put: () => put.promise });
    const { user } = await renderView();
    // not loaded: no counts at all (unknown, never 0)
    expect(screen.queryByTestId("summary-BUILDING-AGREE")).toBeNull();
    expect(screen.getByRole("region", { name: "건물 동의율" })).not.toHaveTextContent(/\b0\b/);

    await choose(user, "소유자 A", "동의"); // a change while there is no summary yet
    expect(screen.queryByTestId("summary-BUILDING-AGREE")).toBeNull();

    dash.resolve(json({ latest_snapshot: SNAP })); // server counts: AGREE 1, UNKNOWN 1 (no knowledge of the change)
    await waitFor(() => expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent("1"));

    put.resolve(json({ detail: "x" }, 500));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent(/^1$/);
    expect(screen.getByTestId("summary-BUILDING-UNKNOWN")).toHaveTextContent(/^1$/);
  });

  it("summary rolls back when the save fails", async () => {
    setup({ put: () => json({ detail: "x" }, 500) });
    const { user } = await renderView();
    await waitFor(() => expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent("1"));
    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent("1");
    expect(screen.getByTestId("summary-BUILDING-UNKNOWN")).toHaveTextContent("1");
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
    await user.selectOptions(screen.getByLabelText("단위 결과"), "UNKNOWN");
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

describe("summary strip (0012: two rates side by side)", () => {
  it("null official_rate renders 산정 불가 not 0%, with the provisional badge and no goal message", async () => {
    setup({ snapshot: { ...SNAP, building_rate: dashRate("BUILDING", { official_rate: null, intent_rate: 0.4, provisional: true, target_reached: true }) } });
    await renderView();
    const b = await screen.findByRole("region", { name: "건물 동의율" });
    expect(within(b).getByTestId("official-rate-BUILDING")).toHaveTextContent("산정 불가");
    expect(within(b).getByTestId("official-rate-BUILDING")).not.toHaveTextContent("0%");
    expect(within(b).getByText("잠정")).toBeInTheDocument();
    expect(screen.queryByText(/목표 달성/)).toBeNull();
    expect(within(b).getByTestId("intent-rate-BUILDING")).toHaveTextContent("40.0%");
    expect(screen.getByRole("region", { name: "토지 동의율" })).toBeInTheDocument();
  });

  it("an OFFICIAL land rate with its own target; the building stays provisional", async () => {
    setup({ snapshot: { ...SNAP, land_rate: dashRate("LAND", { provisional: false, official_rate: 0.5, intent_rate: 0.5,
      target: { num: 3, den: 10, op: "GTE" }, target_reached: true, additional_needed: 0 }) } });
    await renderView();
    const l = await screen.findByRole("region", { name: "토지 동의율" });
    expect(within(l).getByText("공식")).toBeInTheDocument();
    expect(l).toHaveTextContent("목표 30% 이상");
    expect(l).toHaveTextContent("목표 달성");
    expect(within(screen.getByRole("region", { name: "건물 동의율" })).getByText("잠정")).toBeInTheDocument();
  });

  it("shows 산정 불가 when there is no snapshot at all", async () => {
    setup({ snapshot: null });
    await renderView();
    const b = await screen.findByRole("region", { name: "건물 동의율" });
    expect(b).toHaveTextContent("산정할 수 없습니다");
    expect(b).not.toHaveTextContent("0%");
  });
});

describe("explain dialog", () => {
  it("explain dialog maps reason codes to Korean", async () => {
    setup({ explain: { voter_id: "v-b", active: true, reasons: ["INTENT_ONLY", "DOCUMENT_NOT_VERIFIED"], unit_reasons: [] } });
    const { user } = await renderView();
    await user.click(await screen.findByRole("button", { name: /가 102 근거 보기/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/의사 확인 기준 동의율에는 포함/)).toBeInTheDocument();
    expect(within(dialog).getByText(/검증이 끝나지 않아 공식/)).toBeInTheDocument();
    expect(dialog).not.toHaveTextContent("DOCUMENT_NOT_VERIFIED");
  });

  it("(0012) a partly agreed 공유 unit is explained with its counts and threshold", async () => {
    setup({ explain: { voter_id: "v-b", active: true, reasons: ["JOINT_BELOW_THRESHOLD"], unit_reasons: [], result: "UNKNOWN",
      agree_count: 1, owner_count: 3, verified_agree_count: 0, threshold: "3/4" } });
    const { user } = await renderView();
    await user.click(await screen.findByRole("button", { name: /가 102 근거 보기/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/공유자 일부가 동의했지만/)).toBeInTheDocument();
    expect(dialog).toHaveTextContent("3명 중 1명 동의");
    expect(dialog).not.toHaveTextContent("JOINT_BELOW_THRESHOLD");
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
        row({ voter_id: "v-old", owner_display_name: "소유자 Z", active: false, intent: "AGREE", owner_count: 2,
          joint_agree_count: 1, joint_total_count: 2, migrated_to_owners: false, superseded_by: ["B-new-1234567890"] }),
      ],
    });
    const { user } = await renderView();
    await user.click(await screen.findByRole("tab", { name: /재입력 필요/ }));
    expect(await screen.findByText("소유자 Z")).toBeInTheDocument();
    expect(screen.getByText(/소유자별로 옮기지 못한/)).toBeInTheDocument();
    expect(screen.getByText("1/2")).toBeInTheDocument();
    // read-only: no editing controls in this section
    expect(screen.queryByRole("combobox", { name: /소유자 Z/ })).toBeNull();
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
      list: (url) => (url.includes("intent=DISAGREE") ? held.promise : json({ items: [A(), B(), C()].map(asUnit), total: 3 })),
      put: (_id, body) => okRow(A(), body, 4),
    });
    const { user } = await renderView();
    await intentBox("소유자 A");
    await user.selectOptions(screen.getByLabelText("단위 결과"), "DISAGREE");
    // the previous page is still shown as placeholder while the DISAGREE page loads; edit it now
    await choose(user, "소유자 A", "동의");
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    held.resolve(json({ items: [C()].map(asUnit), total: 1 }));
    await waitFor(() => expect(screen.queryByRole("combobox", { name: "소유자 A 동의" })).toBeNull());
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

describe("(0012) 공유 units: one row per co-owner, the derived result beside them", () => {
  const J = (over: Row = {}): Row => {
    const base = row({ voter_id: "v-j", owner_display_name: "공유자 갑, 공유자 을, 공유자 병", unit_reasons: ["CO_OWNERSHIP_MERGED"] });
    const members = [
      member(row({ voter_id: "o-1", owner_display_name: "공유자 갑", intent: "AGREE", version: 2 })),
      member(row({ voter_id: "o-2", owner_display_name: "공유자 을", version: 1 })),
      member(row({ voter_id: "o-3", owner_display_name: "공유자 병", version: 1 })),
    ];
    return { ...asUnit(base), owner_count: 3, result: "UNKNOWN", agree_count: 1, threshold: "3/4", threshold_num: 3, threshold_den: 4, members, ...over };
  };

  it("each co-owner has an own select; the unit shows n/m and the joint threshold; a change PUTs that owner", async () => {
    const { putCalls } = setup({
      rows: () => [J()],
      put: () => {
        const ms = J().members as Row[];
        const saved = { ...ms[1], intent: "AGREE", version: 2 };
        return json({ consent: saved, units: [J({ agree_count: 2, members: [ms[0], saved, ms[2]] })], summary: SERVER_SUMMARY });
      },
    });
    const { user } = await renderView();
    for (const n of ["공유자 갑", "공유자 을", "공유자 병"]) expect(await intentBox(n)).toBeInTheDocument();
    const result = await screen.findByTestId("unit-result-v-j");
    expect(result).toHaveTextContent("미확인");
    expect(result).toHaveTextContent("공유자 3명 중 1명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인");
    await choose(user, "공유자 을", "동의");
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    expect(putCalls()[0]!.url).toBe("/api/admin/consents/owners/o-2");
    expect(putCalls()[0]!.body).toEqual({ intent: "AGREE", version: 1 });
    // 2/3 is still below 3/4: the server says 미확인 and the line says why
    await waitFor(() => expect(screen.getByTestId("unit-result-v-j")).toHaveTextContent("공유자 3명 중 2명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인"));
  });

  it("a unit at its threshold reads 충족 with the server's result", async () => {
    setup({ rows: () => [J({ result: "AGREE", agree_count: 3, official: true })] });
    await renderView();
    expect(await screen.findByTestId("unit-result-v-j")).toHaveTextContent("공유자 3명 중 3명 동의 · 대표 기준 4분의 3 이상 충족 → 동의");
  });

  it("there is no joint count to type any more: only the per-owner selects", async () => {
    setup({ rows: () => [J()] });
    await renderView();
    await intentBox("공유자 갑");
    expect(screen.queryByRole("button", { name: /공유자 동의 \(동의 인원\/전체 인원\)/ })).toBeNull();
    expect(screen.queryByRole("spinbutton")).toBeNull();
    expect(screen.getAllByRole("combobox", { name: /동의$/ })).toHaveLength(3);
  });

  it("each owner shows the populations it counts in and, when both, that one entry counts in both", async () => {
    const land = { ...asUnit(row({ voter_id: "L-1" })), population: "LAND" };
    setup({
      owner: (id) => {
        const u = asUnit(id === "v-a" ? A() : id === "v-b" ? B() : C());
        return { consent: (u.members as Row[])[0], units: id === "v-a" ? [u, { ...land, members: u.members }] : [u] };
      },
    });
    await renderView();
    const rowA = (await intentBox("소유자 A")).closest("tr")!;
    await waitFor(() => expect(within(rowA).getByTestId("population-chips")).toHaveTextContent("건물토지"));
    expect(rowA).toHaveTextContent("한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.");
    const rowB = (await intentBox("소유자 B")).closest("tr")!;
    await waitFor(() => expect(within(rowB).getByTestId("population-chips")).toHaveTextContent("건물"));
    expect(within(rowB).getByTestId("population-chips")).not.toHaveTextContent("토지");
    expect(rowB).not.toHaveTextContent("함께 반영");
  });

  it("an owner whose units cannot be read claims no population", async () => {
    setup({ owner: () => ({ consent: null, units: [] }) });
    await renderView();
    const rowA = (await intentBox("소유자 A")).closest("tr")!;
    await waitFor(() => expect(rowA).toHaveTextContent("반영되는 동의율 없음"));
  });

  it("an AGREE unit without enough verified documents says it is not official yet", async () => {
    setup({ rows: () => [J({ result: "AGREE", agree_count: 3, official: false })] });
    await renderView();
    expect(await screen.findByTestId("unit-result-v-j")).toHaveTextContent("동의서 검증 전 (공식 미반영)");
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

  it("below 768px each unit is a card with the same per-owner controls and the derived result", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 767px"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    const { putCalls } = setup({ rows: () => [J()], put: (_id, body) => json({ consent: { ...(J().members as Row[])[2], ...body, version: 2 }, units: [J()], summary: SERVER_SUMMARY }) });
    const { user } = await renderView();
    const card = (await screen.findAllByTestId("consent-card"))[0]!;
    expect(screen.queryByRole("table")).toBeNull();
    expect(within(card).getByTestId("unit-result-v-j")).toHaveTextContent("공유자 3명 중 1명 동의");
    for (const n of ["공유자 갑", "공유자 을", "공유자 병"]) {
      expect(within(card).getByRole("combobox", { name: `${n} 동의` })).toBeEnabled();
      expect(within(card).getByRole("checkbox", { name: `${n} 동의서 제출` })).toBeEnabled();
    }
    await user.click(within(card).getByRole("checkbox", { name: "공유자 병 동의서 제출" }));
    await waitFor(() => expect(putCalls()).toHaveLength(1));
    expect(putCalls()[0]!.url).toBe("/api/admin/consents/owners/o-3");
    expect(putCalls()[0]!.body).toEqual({ document_submitted: true, version: 1 });
  });

  it("the 토지 tab's empty state points to the 토지만 tab", async () => {
    setup({ rows: () => [] });
    const { user } = await renderView();
    await user.click(screen.getByRole("tab", { name: /토지 동의 대상/ }));
    expect(await screen.findByTestId("consents-empty-hint")).toHaveTextContent("토지 동의 대상은 소유자에서 만들어집니다. 토지 소유자를 먼저 지정하세요.");
    expect(screen.getByTestId("consents-empty-cta")).toHaveAttribute("href", "/admin/units?tab=land");
  });

  it("the 토지 tab lists the land units (one person counted in both tabs)", async () => {
    const { listCalls } = setup();
    const { user } = await renderView();
    await intentBox("소유자 A");
    await user.click(screen.getByRole("tab", { name: /토지 동의 대상/ }));
    await waitFor(() => expect(listCalls().some((c) => c.url.includes("population=LAND"))).toBe(true));
    expect(listCalls()[0]!.url).toContain("population=BUILDING");
  });
});

describe("partial 공유 agreement in the summary", () => {
  it("shows how many 공유 units are below the threshold, without changing the 동의 count", async () => {
    setup({ snapshot: { ...SNAP, building_rate: dashRate("BUILDING", { joint_partial: 2 }) } });
    await renderView();
    await waitFor(() => expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent("1"));
    expect(screen.getByRole("region", { name: "건물 동의율" })).toHaveTextContent("공유 대상 중 기준 미달 2건(동의율 미반영)");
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
