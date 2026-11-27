import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OwnersView } from "@/components/admin/OwnersView";
import { setCsrfToken } from "@/lib/api";
import { maskContact } from "@/lib/people";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

const owner = (over: Record<string, unknown> = {}) => ({
  id: "o1", kind: "PRIVATE", agency_id: null, display_name: "소유자 가", rrn_absent_in_register: false, address_mismatch: false,
  whereabouts_unknown: false, whereabouts_note: null, source: "MANUAL", ...over,
});
const own = (over: Record<string, unknown> = {}) => ({ id: "w1", owner_id: "o1", asset_type: "LAND", asset_id: "p1", share_num: 1, share_den: 2, verified: true, source: "MANUAL", ...over });
const PARCEL = { id: "p1", pnu: "1168010100100010000", address: "서울 종로구 신영동 1-1", jimok: "대", area_m2: null, source: "MANUAL" };

const base = (items: unknown[], ownerships: unknown[] = []) => (c: Call) => {
  if (c.path === "/api/admin/people/owners" && c.method === "GET") return json({ items, total: items.length });
  if (/\/api\/admin\/people\/owners\/o1$/.test(c.path) && c.method === "GET") return json({ ...(items[0] as object), ownerships });
  if (c.path === "/api/admin/assets/parcels/p1") return json(PARCEL);
  if (c.path === "/api/admin/assets/parcels") return json({ items: [PARCEL], total: 1 });
  return undefined;
};

async function openAdd(user: ReturnType<typeof userEvent.setup>) {
  const add = await screen.findByRole("button", { name: "소유자 추가" });
  await waitFor(() => expect(add).toBeEnabled());
  await user.click(add);
  return screen.findByRole("dialog", { name: "소유자 추가" });
}

describe("owners", () => {
  it("kind explicit; PUBLIC requires agency_id", async () => {
    const user = userEvent.setup();
    const api = stubFetch("DATA_ENTRY", (c) => (c.method === "POST" ? json(owner({ kind: "PUBLIC", agency_id: "A-1" }), 201) : base([])(c)));
    renderWithClient(<OwnersView />);
    const dialog = await openAdd(user);
    const kind = within(dialog).getByLabelText("종류") as HTMLSelectElement;
    expect(kind.value).toBe(""); // no silent default
    await user.type(within(dialog).getByLabelText(/표시명/), "시험 기관");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByText("소유자 종류를 선택하세요.")).toBeInTheDocument();
    expect(api.of("POST", /owners$/)).toHaveLength(0);

    await user.selectOptions(kind, "PUBLIC");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByText(/재산관리청 이름을 입력해야 합니다/)).toBeInTheDocument();
    expect(api.of("POST", /owners$/)).toHaveLength(0);

    await user.type(within(dialog).getByLabelText(/재산관리청/), "A-1");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("POST", /owners$/)).toHaveLength(1));
    expect(api.of("POST", /owners$/)[0]!.body).toMatchObject({ kind: "PUBLIC", agency_id: "A-1", display_name: "시험 기관" });
  });

  it("(0014) a PUBLIC owner gets '산정 제외(공공)' only while the approved policy excludes PUBLIC owners", async () => {
    const items = [owner({ id: "o1", kind: "PUBLIC", agency_id: "SEOUL", display_name: "서울특별시" }), owner({ id: "o2", display_name: "개인 갑" })];
    const policies = (excluded: boolean) => (c: Call) =>
      c.path === "/api/admin/policies"
        ? json({ active: { version: 1, approved: true, provisional: false, ...(excluded ? { exclude_public_owners: true } : {}) }, items: [] })
        : base(items)(c);
    stubFetch("ADMIN", policies(true));
    const first = renderWithClient(<OwnersView />);
    const row = (await screen.findByRole("rowheader", { name: /서울특별시/ })).closest("tr")!;
    expect(await within(row).findByTestId("public-excluded-badge")).toHaveTextContent("산정 제외(공공)");
    expect(within(screen.getByRole("rowheader", { name: /개인 갑/ }).closest("tr")!).queryByTestId("public-excluded-badge")).toBeNull();
    first.unmount();
    vi.unstubAllGlobals();
    stubFetch("ADMIN", policies(false));
    renderWithClient(<OwnersView />);
    await screen.findByRole("rowheader", { name: /서울특별시/ });
    expect(screen.queryByTestId("public-excluded-badge")).toBeNull();
  });

  it("(0014) 종류 → 공공 on '서울특별시': the 재산관리청 이름 is prefilled from the 표시명 (editable), labelled as a name, with suggestions", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) => {
      if (c.path === "/api/admin/people/agencies") return json({ items: ["서울특별시", "종로구"] });
      if (c.method === "PUT") return json(owner({ kind: "PUBLIC", agency_id: "서울특별시" }));
      return base([owner({ display_name: "서울특별시" })])(c);
    });
    renderWithClient(<OwnersView />);
    await screen.findByRole("rowheader", { name: /서울특별시/ });
    await user.click(screen.getByRole("button", { name: "서울특별시 수정" }));
    const dialog = await screen.findByRole("dialog", { name: "소유자 수정" });
    await user.selectOptions(within(dialog).getByLabelText("종류") as HTMLSelectElement, "PUBLIC");
    const field = within(dialog).getByLabelText(/재산관리청 이름 \(예: 서울특별시, 종로구, 국토교통부\)/);
    expect(field).toHaveValue("서울특별시");
    expect(field).toHaveAccessibleDescription(
      "같은 재산관리청은 같은 이름으로 입력하세요. 이 이름이 같으면 한 곳으로, 다르면 각각 다른 곳으로 산정됩니다. 정식 기관 코드가 아니라 구분용 이름입니다.",
    );
    expect(dialog).not.toHaveTextContent("기관 ID");
    const options = await waitFor(() => {
      const o = [...within(dialog).getByTestId("agency-suggestions").querySelectorAll("option")].map((x) => x.value);
      expect(o).toHaveLength(2);
      return o;
    });
    expect(options).toEqual(["서울특별시", "종로구"]);
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("PUT", /owners\/o1$/)).toHaveLength(1));
    expect(api.of("PUT", /owners\/o1$/)[0]!.body).toMatchObject({ kind: "PUBLIC", agency_id: "서울특별시" });
  });

  it("(0014) a person-like 표시명 is not prefilled; the typed 재산관리청 이름 is trimmed and spaces collapsed", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) => {
      if (c.path === "/api/admin/people/agencies") return json({ items: [] });
      if (c.method === "PUT") return json(owner({ kind: "PUBLIC", agency_id: "종로구 청" }));
      return base([owner({ display_name: "김민구" })])(c);
    });
    renderWithClient(<OwnersView />);
    await user.click(await screen.findByRole("button", { name: "김민구 수정" }));
    const dialog = await screen.findByRole("dialog", { name: "소유자 수정" });
    await user.selectOptions(within(dialog).getByLabelText("종류") as HTMLSelectElement, "PUBLIC");
    const field = within(dialog).getByLabelText(/재산관리청 이름/);
    expect(field).toHaveValue("");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByText("공공 소유자는 재산관리청 이름을 입력해야 합니다.")).toBeInTheDocument();
    await user.type(field, "  종로구    청 ");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("PUT", /owners\/o1$/)).toHaveLength(1));
    expect(api.of("PUT", /owners\/o1$/)[0]!.body).toMatchObject({ kind: "PUBLIC", agency_id: "종로구 청" });
  });

  it("contact column/field absent for non-admin", async () => {
    const user = userEvent.setup();
    stubFetch("DATA_ENTRY", base([owner()]));
    renderWithClient(<OwnersView />);
    expect(await screen.findByText("소유자 가")).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "연락처" })).toBeNull();
    const dialog = await openAdd(user);
    expect(within(dialog).queryByLabelText("연락처")).toBeNull();
  });

  it("contact masked by default and revealed only on toggle", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", base([owner({ contact: "010-1234-5678" }), owner({ id: "o2", display_name: "소유자 나", contact: null })]));
    renderWithClient(<OwnersView />);
    expect(await screen.findByRole("columnheader", { name: "연락처" })).toBeInTheDocument();
    const value = await screen.findByTestId("contact-value");
    expect(value).toHaveTextContent("010-****-5678");
    expect(document.body.textContent).not.toContain("010-1234-5678"); // not even hidden in the DOM
    const toggle = screen.getByRole("button", { name: "소유자 가 연락처 보기" });
    await user.click(toggle);
    expect(screen.getByTestId("contact-value")).toHaveTextContent("010-1234-5678");
    await user.click(screen.getByRole("button", { name: "소유자 가 연락처 숨기기" }));
    expect(screen.getByTestId("contact-value")).toHaveTextContent("010-****-5678");
  });

  it("contact input has autocomplete off and is only sent when typed", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) => (c.method === "PUT" ? json(owner()) : base([owner({ contact: "010-1234-5678" })])(c)));
    renderWithClient(<OwnersView />);
    await user.click(await screen.findByRole("button", { name: "소유자 가 수정" }));
    const dialog = await screen.findByRole("dialog", { name: "소유자 수정" });
    const input = within(dialog).getByLabelText("연락처");
    expect(input).toHaveAttribute("autocomplete", "off");
    expect(input).toHaveValue(""); // existing value is never prefilled
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("PUT", /owners\/o1$/)).toHaveLength(1));
    expect("contact" in api.of("PUT", /owners\/o1$/)[0]!.body!).toBe(false);
  });

  it("no 주민등록번호 field anywhere", async () => {
    const user = userEvent.setup();
    stubFetch("SUPER_ADMIN", base([owner()], [own()]));
    renderWithClient(<OwnersView />);
    const dialog = await openAdd(user);
    expect(within(dialog).queryByLabelText(/주민|등록번호\s*\(|RRN|resident/i)).toBeNull();
    expect(within(dialog).queryByPlaceholderText(/주민|RRN/i)).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "취소" }));
    await user.click(await screen.findByRole("button", { name: "소유자 가 소유 정보" }));
    const drawer = await screen.findByRole("dialog", { name: /소유 정보/ });
    expect(within(drawer).queryByLabelText(/주민|RRN/i)).toBeNull();
    expect(document.body.textContent).not.toContain("주민등록번호");
  });

  it("maskContact fully masks short or odd values", () => {
    expect(maskContact("010-1234-5678")).toBe("010-****-5678");
    expect(maskContact("12345")).toBe("***45"); // ruling: all but the last 2 characters when unsure
    expect(maskContact("")).toBe("****");
  });

  // pre-merge fix 2: the area code decides how many leading digits stay visible
  it.each([
    ["02-1234-5678", "02-****-5678"], // Seoul: 2-digit area code (was "021-****-5678")
    ["02-123-4567", "02-****-4567"],
    ["0212345678", "02-****-5678"],
    ["021234567", "02-****-4567"],
    ["010-1234-5678", "010-****-5678"],
    ["01012345678", "010-****-5678"],
    ["011-123-4567", "011-****-4567"],
    ["031-123-4567", "031-****-4567"],
    ["031-1234-5678", "031-****-5678"],
    ["0311234567", "031-****-4567"],
    ["051 123 4567", "051-****-4567"],
    ["070-1234-5678", "070-****-5678"],
  ])("maskContact(%s) -> %s", (input, masked) => {
    expect(maskContact(input)).toBe(masked);
  });

  it("maskContact never shows more digits than area code + last 4", () => {
    // a 9-11 digit number that does not start with 0 is not a domestic number: all but the last 4 masked
    expect(maskContact("123456789")).toBe("*****6789");
    expect(maskContact("1588-1234")).toBe("****-1234");
    for (const v of ["02-1234-5678", "010-1234-5678", "031-123-4567", "0212345678"]) {
      const shown = maskContact(v).replace(/\D/g, "");
      const area = v.startsWith("02") ? 2 : 3;
      expect(shown.length).toBeLessThanOrEqual(area + 4);
    }
  });

  it("pre-merge fix 1: an undecryptable contact says so and never shows a value", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) =>
      c.method === "PUT" ? json(owner()) : base([owner({ contact: null, contact_unreadable: true })])(c),
    );
    renderWithClient(<OwnersView />);
    expect(await screen.findByText("연락처를 복호화할 수 없음 — 암호키 확인")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /연락처 보기/ })).toBeNull();
    await user.click(screen.getByRole("button", { name: "소유자 가 수정" }));
    const dialog = await screen.findByRole("dialog", { name: "소유자 수정" });
    expect(within(dialog).getByText(/복호화할 수 없습니다/)).toBeInTheDocument();
    // clearing the unreadable value is possible
    await user.click(within(dialog).getByLabelText("등록된 연락처 지우기"));
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("PUT", /owners\/o1$/)).toHaveLength(1));
    expect(api.of("PUT", /owners\/o1$/)[0]!.body).toMatchObject({ contact: null });
  });

  it("I3: 소재불명 needs a written basis; the flag is disabled for DATA_ENTRY", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) => (c.method === "POST" ? json(owner({ whereabouts_unknown: true, whereabouts_note: "반송 2회" }), 201) : base([])(c)));
    const { unmount } = renderWithClient(<OwnersView />);
    let dialog = await openAdd(user);
    await user.selectOptions(within(dialog).getByLabelText("종류"), "PRIVATE");
    await user.type(within(dialog).getByLabelText(/표시명/), "소재불명인");
    await user.click(within(dialog).getByRole("checkbox", { name: "소재불명" }));
    expect(within(dialog).getByLabelText(/소재불명 근거 \(필수\)/)).toBeRequired();
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByText("소재불명으로 표시하려면 확인 근거를 입력하세요.")).toBeInTheDocument();
    expect(api.of("POST", /owners$/)).toHaveLength(0);
    await user.type(within(dialog).getByLabelText(/소재불명 근거/), "반송 2회");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("POST", /owners$/)).toHaveLength(1));
    expect(api.of("POST", /owners$/)[0]!.body).toMatchObject({ whereabouts_unknown: true, whereabouts_note: "반송 2회" });
    unmount();

    vi.unstubAllGlobals();
    stubFetch("DATA_ENTRY", base([]));
    renderWithClient(<OwnersView />);
    dialog = await openAdd(user);
    const flag = within(dialog).getByRole("checkbox", { name: "소재불명" });
    expect(flag).toBeDisabled();
    expect(within(dialog).getByText("소재불명 표시는 관리자·최고관리자만 바꿀 수 있습니다.")).toBeInTheDocument();
  });

  it("소재불명 flags and note are shown as text", async () => {
    stubFetch("ADMIN", base([owner({ whereabouts_unknown: true, address_mismatch: true, whereabouts_note: "등기부상 주소 이전" })]));
    renderWithClient(<OwnersView />);
    expect(await screen.findByText("소재불명")).toBeInTheDocument();
    expect(screen.getByText("주소 불일치")).toBeInTheDocument();
    expect(screen.getByText("등기부상 주소 이전")).toBeInTheDocument();
  });
});

describe("ownerships", () => {
  async function openDrawer(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "소유자 가 소유 정보" }));
    return screen.findByRole("dialog", { name: /소유 정보/ });
  }
  async function openAddOwnership(user: ReturnType<typeof userEvent.setup>, drawer: HTMLElement) {
    const btn = within(drawer).getByRole("button", { name: "소유 정보 추가" });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    return screen.findByRole("dialog", { name: "소유 정보 추가" });
  }

  it("lists asset label, share fraction and verified badge", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", base([owner()], [own()]));
    renderWithClient(<OwnersView />);
    const drawer = await openDrawer(user);
    expect(await within(drawer).findByText(/1168010100100010000/)).toBeInTheDocument();
    expect(within(drawer).getByText("1/2")).toBeInTheDocument();
    expect(within(drawer).getByTestId("verified-badge")).toHaveTextContent("검증됨");
  });

  it("share validation num<=den", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", base([owner()], []));
    renderWithClient(<OwnersView />);
    const drawer = await openDrawer(user);
    const dlg = await openAddOwnership(user, drawer);
    await user.selectOptions(within(dlg).getByLabelText("자산 종류"), "LAND");
    await user.click(await within(dlg).findByLabelText(/^토지 \(PNU/));
    await user.click(await within(dlg).findByRole("option", { name: /1168010100100010000/ }));
    await user.click(within(dlg).getByLabelText("검증됨"));
    await user.clear(within(dlg).getByLabelText("분자"));
    await user.type(within(dlg).getByLabelText("분자"), "3");
    await user.clear(within(dlg).getByLabelText("분모"));
    await user.type(within(dlg).getByLabelText("분모"), "2");
    await user.click(within(dlg).getByRole("button", { name: "저장" }));
    expect(await within(dlg).findByText("분자는 분모보다 클 수 없습니다.")).toBeInTheDocument();
    await user.clear(within(dlg).getByLabelText("분모"));
    await user.type(within(dlg).getByLabelText("분모"), "0");
    await user.click(within(dlg).getByRole("button", { name: "저장" }));
    expect(await within(dlg).findByText("분모는 1 이상의 정수여야 합니다.")).toBeInTheDocument();
    expect(api.of("POST", /ownerships$/)).toHaveLength(0);
  });

  it("verified must be chosen explicitly", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", base([owner()], []));
    renderWithClient(<OwnersView />);
    const drawer = await openDrawer(user);
    const dlg = await openAddOwnership(user, drawer);
    await user.selectOptions(within(dlg).getByLabelText("자산 종류"), "LAND");
    await user.click(await within(dlg).findByLabelText(/^토지 \(PNU/));
    await user.click(await within(dlg).findByRole("option", { name: /1168010100100010000/ }));
    await user.click(within(dlg).getByRole("button", { name: "저장" }));
    expect(await within(dlg).findByText("검증 여부를 선택하세요.")).toBeInTheDocument();
    expect(api.of("POST", /ownerships$/)).toHaveLength(0);
  });

  it("duplicate 409 message and not-found message", async () => {
    const user = userEvent.setup();
    let detail = "duplicate ownership";
    let status = 409;
    stubFetch("ADMIN", (c) => (c.method === "POST" ? json({ detail }, status) : base([owner()], [])(c)));
    renderWithClient(<OwnersView />);
    const drawer = await openDrawer(user);
    const dlg = await openAddOwnership(user, drawer);
    await user.selectOptions(within(dlg).getByLabelText("자산 종류"), "LAND");
    await user.click(await within(dlg).findByLabelText(/^토지 \(PNU/));
    await user.click(await within(dlg).findByRole("option", { name: /1168010100100010000/ }));
    await user.click(within(dlg).getByLabelText("검증됨"));
    await user.click(within(dlg).getByRole("button", { name: "저장" }));
    expect(await within(dlg).findByRole("alert")).toHaveTextContent("이미 같은 소유자와 같은 자산의 소유 정보가 있습니다");
    detail = "asset not found";
    status = 404;
    await user.click(within(dlg).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(within(dlg).getByRole("alert")).toHaveTextContent("자산을 찾을 수 없습니다"));
  });

  it("mutation invalidates consent/dashboard/summary queries", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) => (c.method === "POST" ? json(own({ id: "w2" }), 201) : base([owner()], [])(c)));
    const { spy } = renderWithClient(<OwnersView />);
    const drawer = await openDrawer(user);
    const dlg = await openAddOwnership(user, drawer);
    await user.selectOptions(within(dlg).getByLabelText("자산 종류"), "LAND");
    await user.click(await within(dlg).findByLabelText(/^토지 \(PNU/));
    await user.click(await within(dlg).findByRole("option", { name: /1168010100100010000/ }));
    await user.click(within(dlg).getByLabelText("검증됨"));
    await user.click(within(dlg).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("POST", /ownerships$/)).toHaveLength(1));
    expect(api.of("POST", /ownerships$/)[0]!.body).toMatchObject({ owner_id: "o1", asset_type: "LAND", asset_id: "p1", share_num: 1, share_den: 1, verified: true });
    await waitFor(() => {
      const keys = spy.invalidate.map((k) => k.join("/"));
      expect(keys).toContain("consents");
      expect(keys).toContain("admin/dashboard");
      expect(keys).toContain("public/summary");
    });
  });

  it("delete asks for confirmation (and names the recalculation)", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) => (c.method === "DELETE" ? new Response(null, { status: 204 }) : base([owner()], [own()])(c)));
    const { spy } = renderWithClient(<OwnersView />);
    const drawer = await openDrawer(user);
    await user.click(await within(drawer).findByRole("button", { name: /소유 정보 삭제/ }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent("재산정");
    expect(within(confirm).getByRole("button", { name: "취소" })).toHaveFocus();
    expect(api.of("DELETE", /ownerships/)).toHaveLength(0);
    await user.click(within(confirm).getByRole("button", { name: "취소" }));
    expect(api.of("DELETE", /ownerships/)).toHaveLength(0);

    await user.click(within(drawer).getByRole("button", { name: /소유 정보 삭제/ }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "삭제 확인" }));
    await waitFor(() => expect(api.of("DELETE", /ownerships\/w1$/)).toHaveLength(1));
    await waitFor(() => expect(spy.invalidate.map((k) => k.join("/"))).toContain("consents"));
  });

  it("READ_ONLY cannot add, edit or delete", async () => {
    const user = userEvent.setup();
    stubFetch("READ_ONLY", base([owner()], [own()]));
    renderWithClient(<OwnersView />);
    expect(await screen.findByRole("button", { name: "소유자 추가" })).toBeDisabled();
    const drawer = await openDrawer(user);
    expect(await within(drawer).findByRole("button", { name: "소유 정보 추가" })).toBeDisabled();
    expect(within(drawer).queryByRole("button", { name: /삭제|수정/ })).toBeNull();
  });
});
