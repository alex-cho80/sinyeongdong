/** (A) neutral building label, (B) sync report counts, (C) per-세대 owner + consent entry. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DistrictSyncReport } from "@/components/admin/DistrictSyncReport";
import { UnitsTable } from "@/components/admin/UnitsTable";
import { setCsrfToken } from "@/lib/api";
import { buildingLabel, displayBuildingName } from "@/lib/assets";
import type { SyncReport } from "@/lib/connections";
import { json, stubFetch, type Call } from "./admin-mock";
import { putOk, unitOf } from "./consent-fixture";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

beforeEach(() => {
  setCsrfToken(null);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => vi.unstubAllGlobals());

describe("(A) building label never invents a name", () => {
  it("uses the name, else '이름 없음 · <동 지번>' from the linked parcel, else '이름 없음'", () => {
    expect(buildingLabel({ name: "신영빌라", register_id: "R-1" })).toBe("신영빌라 (R-1)");
    expect(displayBuildingName({ name: null, parcel_address: "서울특별시 종로구 신영동 214-39" })).toBe("이름 없음 · 신영동 214-39");
    expect(buildingLabel({ name: null, register_id: "R-2", parcel_address: "서울특별시 종로구 구기동 15" })).toBe("이름 없음 · 구기동 15 (R-2)");
    expect(buildingLabel({ name: "  ", register_id: "R-3" })).toBe("이름 없음 (R-3)");
  });
});

describe("(A)(B) sync report", () => {
  const base: SyncReport = {
    district_id: "d1", status: "ok", targets: 3, processed: 3, missing_connection: [], disabled_connections: [],
    connection_errors: {}, stopped_early: false, truncated: [], no_building: [], unmatched: [], errors: [],
    diff: {}, recalculated: true,
    units: { created: 12, updated: 1, unchanged: 3, unmatched: 2, lots_queried: 2 },
    unit_count_mismatch: [{ register_id: "11110-100", household_count: 8, units: 6 }],
    names: { filled: 4, filled_exact: 1, filled_lot: 3, ambiguous: 2, unmatched: 9, lots_searched: 20, lots_with_results: 12, lots_with_one_name: 5, lots_with_several_names: 2, generic_name: 1 },
  };
  it("shows 호 and building-name counts and reports (never applies) a 세대수 difference", () => {
    render(<DistrictSyncReport report={base} />);
    const r = screen.getByTestId("sync-report");
    expect(r).toHaveTextContent("세대(호) 신규 12");
    expect(r).toHaveTextContent("건물명 채움 4");
    expect(r).toHaveTextContent("건물명 미일치 9");
    expect(r).toHaveTextContent("정확 일치 1");
    expect(r).toHaveTextContent("필지 기준 추정 3");
    expect(r).toHaveTextContent("건물명 후보 여럿(비워 둠) 2");
    expect(r).toHaveTextContent("필지 결과 있음 12");
    expect(r).toHaveTextContent("필지 건물명 1개 5");
    expect(r).toHaveTextContent("유형 단어뿐(다세대 등) 1");
    expect(screen.getByTestId("unit-count-mismatch")).toHaveTextContent("대장 세대수 8 · 가져온 호 6");
    expect(screen.getByTestId("unit-count-mismatch")).toHaveTextContent("세대수는 바꾸지 않았습니다");
  });
  it("older reports without the new fields still render", () => {
    const { units: _u, names: _n, unit_count_mismatch: _m, ...old } = base;
    render(<DistrictSyncReport report={old as SyncReport} />);
    expect(screen.getByTestId("sync-report")).not.toHaveTextContent("세대(호)");
  });
});

// ---- (C) ------------------------------------------------------------------------------------
const consentRowFlat = (over: Record<string, unknown> = {}) => ({
  voter_id: "V-1", jibun: "신영동 214-39", building_name: null, housing_type: "MULTI_UNIT", dong: null, ho: "101호",
  owner_display_name: "김소유", excluded: false, unit_reasons: [], active: true, intent: "UNKNOWN",
  document_submitted: false, document_verified: false, confirmed_on: null, agreed_on: null, method: null, note: null,
  owner_count: 1, updated_by: null, updated_at: null, version: 1, ...over,
});
// (0012) a single-owner unit whose member is the owner o1 (consent is per owner)
const consentRow = (over: Record<string, unknown> = {}) => unitOf(consentRowFlat(over), "o1");
const unit = (over: Record<string, unknown> = {}) => ({
  id: "u1", building_id: "b1", dong: null, ho: "101호", register_unit_id: "R-U1", source: "API",
  created_at: "2026-11-27T00:00:00Z", updated_at: "2026-11-27T00:00:00Z", owners: [], consent: null, ...over,
});

function renderTable(role: string, items: unknown[], handler: (c: Call) => Response | undefined = () => undefined) {
  const api = stubFetch(role, (c) => {
    const r = handler(c);
    if (r) return r;
    if (c.path === "/api/admin/assets/buildings/b1/units") return json({ items, total: items.length });
    return undefined;
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <UnitsTable buildingId="b1" />
    </QueryClientProvider>,
  );
  return { ...api, user: userEvent.setup({ pointerEventsCheck: 0 }) };
}

describe("(C) 세대 list: owner state and consent", () => {
  it("an unowned 호 says 소유자 미지정; consent opens the provisional path; nothing is created by rendering", async () => {
    const { of } = renderTable("ADMIN", [unit()]);
    const row = await screen.findByRole("row", { name: /101호/ });
    expect(within(row).getByText("소유자 미지정")).toBeInTheDocument();
    // (G) ruling: the select works without an owner — choosing a value asks first, then creates a
    // provisional owner; merely rendering the row never creates anything
    expect(within(row).getByRole("combobox", { name: "101호 동의 상태" })).toBeEnabled();
    expect(within(row).getByText(/동의 상태를 고르면 임시 소유자를 만들고 기록합니다/)).toBeInTheDocument();
    expect(of("POST", /provisional-owner/)).toHaveLength(0);
    expect(within(row).getByRole("button", { name: "101호 소유자 지정" })).toBeInTheDocument();
    expect(of("POST", /owners|ownerships/)).toHaveLength(0);
  });

  it("소유자 지정 with a new owner: name required, verified chosen explicitly, then UNIT ownership", async () => {
    const { user, of } = renderTable("ADMIN", [unit()], (c) => {
      if (c.path === "/api/admin/people/owners" && c.method === "POST") return json({ id: "o9", kind: "PRIVATE", display_name: "새소유" }, 201);
      if (c.path === "/api/admin/people/ownerships" && c.method === "POST") return json({ id: "w9" }, 201);
      if (c.path === "/api/admin/people/owners") return json({ items: [], total: 0 });
      return undefined;
    });
    await user.click(await screen.findByRole("button", { name: "101호 소유자 지정" }));
    const dialog = await screen.findByRole("dialog", { name: "소유자 지정 — 101호" });
    expect(within(dialog).queryByLabelText(/주민|RRN/i)).toBeNull();
    await user.click(within(dialog).getByRole("radio", { name: "새 소유자 등록" }));
    await user.click(within(dialog).getByRole("button", { name: "지정" }));
    expect(await within(dialog).findByText("소유자 이름을 입력하세요.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText(/소유자 이름/), "새소유");
    await user.click(within(dialog).getByRole("button", { name: "지정" }));
    expect(await within(dialog).findByText("소유 정보 검증 여부를 선택하세요.")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: /미검증/ }));
    await user.click(within(dialog).getByRole("button", { name: "지정" }));
    await waitFor(() => expect(of("POST", /\/ownerships$/)).toHaveLength(1));
    expect(of("POST", /\/owners$/)[0]!.body).toEqual({ kind: "PRIVATE", display_name: "새소유" });
    expect(of("POST", /\/ownerships$/)[0]!.body).toEqual({ owner_id: "o9", asset_type: "UNIT", asset_id: "u1", verified: false });
  });

  it("소유자 지정 with an existing owner picked from the search", async () => {
    const { user, of } = renderTable("DATA_ENTRY", [unit()], (c) => {
      if (c.path === "/api/admin/people/owners" && c.method === "GET")
        return json({ items: [{ id: "o1", kind: "PRIVATE", display_name: "기존소유" }], total: 1 });
      if (c.path === "/api/admin/people/ownerships") return json({ id: "w1" }, 201);
      return undefined;
    });
    await user.click(await screen.findByRole("button", { name: "101호 소유자 지정" }));
    const dialog = await screen.findByRole("dialog", { name: "소유자 지정 — 101호" });
    await user.type(within(dialog).getByLabelText("소유자 검색"), "기존");
    await user.click(await within(dialog).findByRole("radio", { name: "기존소유" }));
    await user.click(within(dialog).getByRole("radio", { name: /검증됨/ }));
    await user.click(within(dialog).getByRole("button", { name: "지정" }));
    await waitFor(() => expect(of("POST", /\/ownerships$/)).toHaveLength(1));
    expect(of("POST", /\/owners$/)).toHaveLength(0);
    expect(of("POST", /\/ownerships$/)[0]!.body).toMatchObject({ owner_id: "o1", verified: true });
  });

  it("an owned 호 shows the owner and saves consent through the existing PUT with its version", async () => {
    const owned = unit({ owners: [{ owner_id: "o1", display_name: "김소유" }], consent: consentRow({ version: 4 }) });
    const { user, of } = renderTable("ADMIN", [owned], (c) =>
      c.method === "PUT" && c.path === "/api/admin/consents/owners/o1" ? json(putOk(consentRow({ intent: "AGREE", version: 5 }))) : undefined,
    );
    const row = await screen.findByRole("row", { name: /101호/ });
    expect(within(row).getByText("김소유")).toBeInTheDocument();
    await user.click(within(row).getByRole("combobox", { name: "김소유 동의" }));
    await user.click(await screen.findByRole("option", { name: "동의" }));
    await waitFor(() => expect(of("PUT", /\/api\/admin\/consents\/owners\/o1$/)).toHaveLength(1));
    expect(of("PUT", /\/api\/admin\/consents\/owners\/o1$/)[0]!.body).toEqual({ intent: "AGREE", version: 4 });
  });

  it("an owner outside the calculation is said so; read-only roles cannot assign or edit", async () => {
    const owned = unit({ owners: [{ owner_id: "o1", display_name: "김소유" }], consent: null });
    renderTable("READ_ONLY", [owned, unit({ id: "u2", ho: "102호" })]);
    const r1 = await screen.findByRole("row", { name: /101호/ });
    expect(within(r1).getByText(/산정 대상이 아닙니다/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /소유자 지정/ })).toBeNull();
    expect(within(screen.getByRole("row", { name: /102호/ })).getByRole("combobox", { name: "102호 동의 상태" })).toBeDisabled();
  });
});

// ---- (0012) 공유 호: one select per co-owner and the derived result -----------------------------
describe("(0012) a 공유 호 in the 세대 list", () => {
  const co = (id: string, name: string, intent = "UNKNOWN", version = 1) => ({
    ...(consentRow().members as Record<string, unknown>[])[0], owner_id: id, display_name: name, intent, version,
  });
  const joint = (over: Record<string, unknown> = {}) => ({
    ...consentRow(), voter_id: "B-j", owner_count: 3, result: "UNKNOWN", agree_count: 1, threshold: "3/4", threshold_num: 3, threshold_den: 4,
    members: [co("o1", "갑", "AGREE", 2), co("o2", "을"), co("o3", "병")], ...over,
  });
  const owners = [{ owner_id: "o1", display_name: "갑" }, { owner_id: "o2", display_name: "을" }, { owner_id: "o3", display_name: "병" }];

  it("lists each co-owner with an own select and the threshold line; a change PUTs that owner only", async () => {
    const { user, of } = renderTable("DATA_ENTRY", [unit({ owners, consent: joint() })], (c) =>
      c.method === "PUT" && c.path === "/api/admin/consents/owners/o2"
        ? json({ consent: co("o2", "을", "AGREE", 2), units: [joint({ agree_count: 2, members: [co("o1", "갑", "AGREE", 2), co("o2", "을", "AGREE", 2), co("o3", "병")] })], summary: null })
        : undefined,
    );
    const row = await screen.findByRole("row", { name: /101호/ });
    for (const n of ["갑", "을", "병"]) expect(within(row).getByRole("combobox", { name: `${n} 동의` })).toBeEnabled();
    expect(within(row).getByText("공유자 3명 — 공유자마다 동의를 따로 입력합니다")).toBeInTheDocument();
    expect(within(row).getByTestId("unit-result-B-j")).toHaveTextContent("공유자 3명 중 1명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인");
    // no co-owner count inputs any more
    expect(within(row).queryByRole("spinbutton")).toBeNull();
    await user.click(within(row).getByRole("combobox", { name: "을 동의" }));
    await user.click(await screen.findByRole("option", { name: "동의" }));
    await waitFor(() => expect(of("PUT", /\/consents\/owners\//)).toHaveLength(1));
    expect(of("PUT", /\/consents\/owners\//)[0]!.path).toBe("/api/admin/consents/owners/o2");
    expect(of("PUT", /\/consents\/owners\//)[0]!.body).toEqual({ intent: "AGREE", version: 1 });
  });

  it.each(["READ_ONLY", "CONSENT_REVIEWER"])("%s sees every co-owner's state but cannot change it", async (role) => {
    renderTable(role, [unit({ owners, consent: joint() })]);
    const row = await screen.findByRole("row", { name: /101호/ });
    for (const n of ["갑", "을", "병"]) expect(within(row).getByRole("combobox", { name: `${n} 동의` })).toBeDisabled();
    expect(within(row).getByRole("combobox", { name: "갑 동의" })).toHaveTextContent("동의");
  });

  it("a 409 stale_version on a co-owner reverts it and says another admin saved first", async () => {
    const { user } = renderTable("ADMIN", [unit({ owners, consent: joint() })], (c) =>
      c.method === "PUT" ? json({ detail: "stale_version", current_version: 3 }, 409) : undefined,
    );
    const row = await screen.findByRole("row", { name: /101호/ });
    await user.click(within(row).getByRole("combobox", { name: "병 동의" }));
    await user.click(await screen.findByRole("option", { name: "비동의" }));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith("다른 관리자가 먼저 수정했습니다. 최신 값으로 갱신했습니다"));
    await waitFor(() => expect(within(row).getByRole("combobox", { name: "병 동의" })).toHaveTextContent("미확인"));
  });
});
