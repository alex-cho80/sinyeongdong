/** (G) Ruling: on 세대 및 전유부 관리 the 동의 select works without an owner — after a confirmation a
 * provisional owner ("… 소유자(미확인)") is created for that 호 and the consent is saved through the
 * existing PUT. 이름 확정 keeps the consent; replacing by a real owner warns that it must be re-entered. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OwnersView } from "@/components/admin/OwnersView";
import { UnitsTable } from "@/components/admin/UnitsTable";
import { setCsrfToken } from "@/lib/api";
import { setProvisionalConfirmSkipped } from "@/lib/assets";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";
import { putOk, unitOf } from "./consent-fixture";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn(), warning: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

beforeEach(() => {
  setCsrfToken(null);
  setProvisionalConfirmSkipped(false);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => vi.unstubAllGlobals());

const consentRowFlat = (over: Record<string, unknown> = {}) => ({
  voter_id: "V-9", jibun: "신영동 214-39", building_name: "가빌라", housing_type: "MULTI_UNIT", dong: "가", ho: "101",
  owner_display_name: "가빌라 가동 101호 소유자(미확인)", excluded: false, unit_reasons: [], active: true, intent: "UNKNOWN",
  document_submitted: false, document_verified: false, confirmed_on: null, agreed_on: null, method: null, note: null,
  joint_agree_count: null, joint_total_count: null, owner_count: 1, updated_by: null, updated_at: null, version: 1, ...over,
});
// (0012) a single-owner unit whose member is the owner o9 (consent is per owner)
const consentRow = (over: Record<string, unknown> = {}) => unitOf(consentRowFlat(over), "o9");
const unit = (over: Record<string, unknown> = {}) => ({
  id: "u1", building_id: "b1", dong: "가", ho: "101", register_unit_id: null, source: "API",
  created_at: "2026-11-27T00:00:00Z", updated_at: "2026-11-27T00:00:00Z", owners: [], consent: null, ...over,
});
const provisional = unit({
  owners: [{ owner_id: "o9", display_name: "가빌라 가동 101호 소유자(미확인)", is_provisional: true }],
  consent: consentRow({ intent: "AGREE", version: 2 }),
});

function renderTable(role: string, items: unknown[], handler: (c: Call) => Response | undefined = () => undefined) {
  const api = stubFetch(role, (c) => handler(c) ?? (c.path === "/api/admin/assets/buildings/b1/units" ? json({ items, total: items.length }) : undefined));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <UnitsTable buildingId="b1" />
    </QueryClientProvider>,
  );
  return { ...api, user: userEvent.setup({ pointerEventsCheck: 0 }) };
}

const created = (c: Call) =>
  c.method === "POST" && c.path === "/api/admin/assets/units/u1/provisional-owner"
    ? json({ owner_id: "o9", display_name: "가빌라 가동 101호 소유자(미확인)", consent: consentRow() }, 201)
    : c.method === "PUT" && c.path === "/api/admin/consents/owners/o9"
      ? json(putOk(consentRow({ intent: "AGREE", version: 2 })))
      : undefined;

async function choose(user: ReturnType<typeof userEvent.setup>, label: string, option: string) {
  await user.click(await screen.findByRole("combobox", { name: `${label} 동의 상태` }));
  await user.click(await screen.findByRole("option", { name: option, exact: true } as never));
}

describe("(G) 동의 without an owner", () => {
  it("asks first, then creates the provisional owner and saves the consent with the new row's version", async () => {
    const { user, of } = renderTable("DATA_ENTRY", [unit()], created);
    await choose(user, "가 101", "동의");
    const dlg = await screen.findByRole("alertdialog", { name: "임시 소유자를 만들고 동의를 기록할까요?" });
    expect(dlg).toHaveTextContent("이 호에는 아직 소유자가 없습니다");
    expect(dlg).toHaveTextContent("소유자(미확인)");
    expect(dlg).toHaveTextContent("동의율은 계속 잠정입니다");
    expect(of("POST", /provisional-owner/)).toHaveLength(0); // nothing before the confirmation
    await user.click(within(dlg).getByRole("button", { name: "확인" }));
    await waitFor(() => expect(of("PUT", /\/api\/admin\/consents\/owners\/o9$/)).toHaveLength(1));
    expect(of("POST", /provisional-owner/)).toHaveLength(1);
    expect(of("PUT", /\/api\/admin\/consents\/owners\/o9$/)[0]!.body).toEqual({ intent: "AGREE", version: 1 });
    expect(toastMock.success).toHaveBeenCalledWith(expect.stringContaining("임시 소유자"));
  });

  it("취소 creates nothing; 'don't ask again' skips the dialog for the rest of the session", async () => {
    const { user, of } = renderTable("ADMIN", [unit()], created);
    await choose(user, "가 101", "비동의");
    let dlg = await screen.findByRole("alertdialog");
    await user.click(within(dlg).getByRole("button", { name: "취소" }));
    expect(of("POST", /provisional-owner/)).toHaveLength(0);
    await choose(user, "가 101", "동의");
    dlg = await screen.findByRole("alertdialog");
    await user.click(within(dlg).getByRole("checkbox", { name: "이번 세션에서는 다시 묻지 않기" }));
    await user.click(within(dlg).getByRole("button", { name: "확인" }));
    await waitFor(() => expect(of("POST", /provisional-owner/)).toHaveLength(1));
    await choose(user, "가 101", "보류");
    await waitFor(() => expect(of("POST", /provisional-owner/)).toHaveLength(2));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("roles that cannot enter intent keep the select disabled", async () => {
    renderTable("CONSENT_REVIEWER", [unit()]);
    expect(await screen.findByRole("combobox", { name: "가 101 동의 상태" })).toBeDisabled();
  });
});

describe("(G) a provisional owner on the row", () => {
  it("shows the 임시 소유자 badge (name unmasked: a placeholder) and 이름 확정 keeps the consent", async () => {
    const { user, of } = renderTable("DATA_ENTRY", [provisional], (c) =>
      c.method === "PUT" && c.path === "/api/admin/people/owners/o9" ? json({ id: "o9", display_name: "김확정", is_provisional: false }) : undefined,
    );
    const row = await screen.findByRole("row", { name: /101/ });
    expect(within(row).getByText("임시 소유자")).toBeInTheDocument();
    expect(within(row).getByText("가빌라 가동 101호 소유자(미확인)")).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "가 101 이름 확정" }));
    const dlg = await screen.findByRole("dialog", { name: "이름 확정" });
    expect(dlg).toHaveTextContent("입력한 동의는 그대로 남습니다");
    await user.type(within(dlg).getByLabelText(/소유자 이름/), "김확정");
    await user.click(within(dlg).getByRole("button", { name: "이름 확정" }));
    await waitFor(() => expect(of("PUT", /\/owners\/o9$/)).toHaveLength(1));
    expect(of("PUT", /\/owners\/o9$/)[0]!.body).toEqual({ display_name: "김확정", is_provisional: false });
  });

  it("실제 소유자로 바꾸기 warns that the consent is re-created and calls the replace endpoint", async () => {
    const { user, of } = renderTable("ADMIN", [provisional], (c) => {
      if (c.path === "/api/admin/people/owners" && c.method === "GET") return json({ items: [{ id: "o1", kind: "PRIVATE", display_name: "김실명" }], total: 1 });
      if (c.path === "/api/admin/assets/units/u1/replace-provisional-owner")
        return json({ old_owner_id: "V-9", consent_reentry_required: true, consent: consentRow({ voter_id: "V-10" }) });
      return undefined;
    });
    await user.click(await screen.findByRole("button", { name: "가 101 실제 소유자로 바꾸기" }));
    const dlg = await screen.findByRole("dialog", { name: "실제 소유자로 바꾸기 — 가 101" });
    expect(within(dlg).getByTestId("replace-warning")).toHaveTextContent("다시 입력해야 합니다");
    await user.type(within(dlg).getByLabelText("소유자 검색"), "김");
    await user.click(await within(dlg).findByRole("radio", { name: "김실명" }));
    await user.click(within(dlg).getByRole("radio", { name: /검증됨/ }));
    await user.click(within(dlg).getByRole("button", { name: "지정" }));
    await waitFor(() => expect(of("POST", /replace-provisional-owner$/)).toHaveLength(1));
    expect(of("POST", /replace-provisional-owner$/)[0]!.body).toEqual({ owner_id: "o1", verified: true });
    expect(of("POST", /\/people\/ownerships$/)).toHaveLength(0); // replaced, not added as a co-owner
    await waitFor(() => expect(toastMock.warning).toHaveBeenCalledWith(expect.stringContaining("다시 입력")));
  });
});

describe("(G) bulk", () => {
  it("ADMIN selects ownerless 호 and confirms the count; other roles have no checkboxes", async () => {
    const { user, of } = renderTable("ADMIN", [unit(), unit({ id: "u2", ho: "102" }), provisional], (c) =>
      c.path === "/api/admin/assets/units/provisional-owners" ? json({ created: 2, skipped: 0 }) : undefined,
    );
    await user.click(await screen.findByRole("checkbox", { name: "가 101 선택" }));
    await user.click(screen.getByRole("checkbox", { name: "가 102 선택" }));
    await user.click(screen.getByRole("button", { name: "선택한 호에 임시 소유자 만들기 (2)" }));
    const dlg = await screen.findByRole("alertdialog", { name: "임시 소유자 2명 만들기" });
    await user.click(within(dlg).getByRole("button", { name: "2개 호에 만들기" }));
    await waitFor(() => expect(of("POST", /provisional-owners$/)).toHaveLength(1));
    expect(of("POST", /provisional-owners$/)[0]!.body).toEqual({ unit_ids: ["u1", "u2"] });
  });

  it("DATA_ENTRY sees no bulk selection", async () => {
    renderTable("DATA_ENTRY", [unit()]);
    await screen.findByRole("combobox", { name: "가 101 동의 상태" });
    expect(screen.queryByRole("checkbox", { name: /선택/ })).toBeNull();
  });
});

describe("(G) owners screen", () => {
  it("badge and the 임시 소유자만 filter", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) =>
      c.path === "/api/admin/people/owners"
        ? json({ items: [{ id: "o9", kind: "PRIVATE", agency_id: null, display_name: "가빌라 101호 소유자(미확인)", rrn_absent_in_register: false, address_mismatch: false, whereabouts_unknown: false, whereabouts_note: null, source: "MANUAL", is_provisional: true, contact: null }], total: 1 })
        : undefined,
    );
    renderWithClient(<OwnersView />);
    const row = await screen.findByRole("row", { name: /소유자\(미확인\)/ });
    expect(within(row).getByText("임시 소유자")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: /이름 확정/ })).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "임시 소유자만 보기" }));
    await waitFor(() => expect(api.calls.some((c) => c.path === "/api/admin/people/owners" && c.url.includes("provisional=true"))).toBe(true));
  });
});
