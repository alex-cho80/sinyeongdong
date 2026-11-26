import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ImportWizard } from "@/components/admin/ImportWizard";
import { ImportsView } from "@/components/admin/ImportsView";
import { OwnersView } from "@/components/admin/OwnersView";
import { setCsrfToken } from "@/lib/api";
import { maskContact } from "@/lib/people";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));
vi.mock("next/navigation", () => ({ useSearchParams: () => new URLSearchParams(""), useRouter: () => ({ push: vi.fn() }) }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

describe("import contact-column note", () => {
  it("tells non-admins to delete the contact column (every row would be rejected)", async () => {
    const user = userEvent.setup();
    stubFetch("DATA_ENTRY", () => undefined);
    renderWithClient(<ImportsView />);
    await user.click(await screen.findByRole("tab", { name: "소유자" }));
    const note = await screen.findByText(/연락처\(contact\) 열은 관리자만/);
    expect(note).toHaveTextContent("삭제");
    expect(note).toHaveTextContent("모든 행이 오류");
    expect(note).not.toHaveTextContent("처리되지 않습니다");
  });

  it("warns every role that a contact column outside the owners kind rejects all rows", async () => {
    stubFetch("ADMIN", () => undefined);
    renderWithClient(<ImportsView />);
    const note = await screen.findByTestId("contact-note");
    expect(note).toHaveTextContent("소유자 가져오기 외에는");
    expect(note).toHaveTextContent("모든 행이 오류");
  });
});

describe("import approve / rollback refresh the summaries (every kind)", () => {
  const batch = (over: Record<string, unknown> = {}) => ({
    id: "b1", kind: "parcels", filename: "x.csv", status: "PREVIEW", created_at: null, approved_at: null,
    summary: { rows: 1, valid: 1, error_rows: 0, errors: [], errors_truncated: false, duplicates: 0, conflicts: 0, applied: { applied: 1 }, ...over },
  });

  for (const kind of ["parcels", "buildings", "district_parcels"]) {
    it(`${kind}: approve and rollback invalidate consents, dashboard and public summary`, async () => {
      const user = userEvent.setup();
      stubFetch("ADMIN", (c: Call) => {
        if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(), 201);
        if (/approve$/.test(c.path)) return json(batch({}));
        if (/rollback$/.test(c.path)) return json({ ...batch(), rollback: { removed: 1, conflict_count: 0, forced: false } });
        return undefined;
      });
      const { spy } = renderWithClient(<ImportWizard kind={kind} label="시험" />);
      const file = new File(["pnu\n1\n"], "x.csv", { type: "text/csv" });
      await user.upload(await screen.findByLabelText(/파일 선택/), file);
      await user.click(screen.getByRole("button", { name: "미리보기 만들기" }));
      expect(spy.invalidate).toHaveLength(0); // a preview changes nothing
      await user.click(await screen.findByRole("button", { name: "승인", exact: true } as never));
      const has = () => spy.invalidate.map((k) => k.join("/"));
      await waitFor(() => expect(has()).toContain("public/summary"));
      expect(has()).toContain("consents");
      expect(has()).toContain("admin/dashboard");
      spy.invalidate.length = 0;
      await user.click(await screen.findByRole("button", { name: "되돌리기" }));
      await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "되돌리기 확인" }));
      await waitFor(() => expect(has()).toContain("public/summary"));
      expect(has()).toContain("consents");
    });
  }
});

describe("maskContact", () => {
  it("keeps the 010-****-1234 style for plain domestic numbers", () => {
    expect(maskContact("010-1234-5678")).toBe("010-****-5678");
    expect(maskContact("02-123-4567")).toBe("02-****-4567");
  });
  it("masks everything but the last 4 digits for other numeric forms", () => {
    expect(maskContact("1588-1234")).toBe("****-1234");
    expect(maskContact("+82 10 1234 5678")).toBe("+** ** **** 5678");
  });
  it("masks all but the last 2 characters when the value has text", () => {
    const v = "010-1234-5678 내선 12";
    expect(maskContact(v)).toBe("*".repeat(v.length - 2) + "12");
    expect(maskContact(v)).not.toContain("5678");
  });
  it("fully masks empty and short values", () => {
    expect(maskContact("")).toBe("****");
    expect(maskContact("12")).toBe("****");
    expect(maskContact("123")).toBe("****");
  });
});

const owner = (over: Record<string, unknown> = {}) => ({
  id: "o1", kind: "PRIVATE", agency_id: null, display_name: "소유자 가", rrn_absent_in_register: false, address_mismatch: false,
  whereabouts_unknown: false, whereabouts_note: null, source: "MANUAL", contact: "010-1234-5678", ...over,
});

describe("owner contact", () => {
  it("reveal state is cleared when the list data is refetched", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/people/owners" ? json({ items: [owner()], total: 1 }) : undefined));
    const { client } = renderWithClient(<OwnersView />);
    await user.click(await screen.findByRole("button", { name: "소유자 가 연락처 보기" }));
    expect(screen.getByTestId("contact-value")).toHaveTextContent("010-1234-5678");
    await client.invalidateQueries({ queryKey: ["admin", "owners"] });
    await waitFor(() => expect(screen.getByTestId("contact-value")).toHaveTextContent("010-****-5678"));
  });

  it("contact input opts out of password managers", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/people/owners" ? json({ items: [], total: 0 }) : undefined));
    renderWithClient(<OwnersView />);
    const add = await screen.findByRole("button", { name: "소유자 추가" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    const input = within(await screen.findByRole("dialog")).getByLabelText("연락처");
    expect(input).toHaveAttribute("autocomplete", "off");
    expect(input).toHaveAttribute("data-1p-ignore");
    expect(input).toHaveAttribute("data-lpignore", "true");
    expect(input).toHaveAttribute("data-bwignore");
    expect(input).toHaveAttribute("data-form-type", "other");
  });
});

describe("ownership dialog pickers", () => {
  const PARCEL = { id: "p1", pnu: "1168010100100010000", address: "서울 종로구 신영동 1-1", jimok: "대", area_m2: null, source: "MANUAL" };
  const BLD = { id: "b1", register_id: "REG-1", name: "대단지빌라", mgmt_bld_no: null, main_use_name: null, etc_use_text: null, floors: 5, total_floor_area_m2: null, household_count: 250, dwelling_count: 250, name_hint_villa: false, housing_type: "MULTI_UNIT", parcel_ids: [], source: "MANUAL" };
  const UNITS = Array.from({ length: 250 }, (_, i) => ({ id: `u${i + 1}`, building_id: "b1", dong: "1", ho: String(i + 1), register_unit_id: null, source: "MANUAL" }));

  const handler = (c: Call) => {
    if (c.path === "/api/admin/people/owners") return json({ items: [owner({ contact: undefined })], total: 1 });
    if (c.path === "/api/admin/people/owners/o1") return json({ ...owner(), ownerships: [] });
    if (c.path === "/api/admin/assets/parcels") return json({ items: [PARCEL], total: 1 });
    if (c.path === "/api/admin/assets/buildings") return json({ items: [BLD], total: 1 });
    if (c.path === "/api/admin/assets/buildings/b1/units") {
      const p = new URL(c.url, "http://x").searchParams;
      const q = p.get("q") ?? "";
      const size = Number(p.get("page_size") ?? 50);
      const hit = UNITS.filter((u) => !q || (u.ho ?? "").includes(q) || (u.dong ?? "").includes(q));
      return json({ items: hit.slice(0, size), total: hit.length });
    }
    return undefined;
  };

  async function openOwnershipDialog(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "소유자 가 소유 정보" }));
    const drawer = await screen.findByRole("dialog", { name: /소유 정보/ });
    const add = within(drawer).getByRole("button", { name: "소유 정보 추가" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    return screen.findByRole("dialog", { name: "소유 정보 추가" });
  }

  it("every unit is reachable even beyond the 200th (search by 동/호)", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", handler);
    renderWithClient(<OwnersView />);
    const dlg = await openOwnershipDialog(user);
    await user.selectOptions(within(dlg).getByLabelText("자산 종류"), "UNIT");
    await user.click(await within(dlg).findByLabelText(/^건축물/));
    await user.click(await within(dlg).findByRole("option", { name: /대단지빌라/ }));
    // not all 250 fit the list: the dialog says so and offers a search
    expect(await within(dlg).findByText(/250건 중 .*건만 표시/)).toBeInTheDocument();
    await user.type(within(dlg).getByLabelText("동·호 검색"), "250");
    await waitFor(() => expect(within(dlg).getByRole("option", { name: "1동 250호" })).toBeInTheDocument());
    expect(api.calls.some((c) => c.url.includes("/units?") && new URL(c.url, "http://x").searchParams.get("q") === "250")).toBe(true);
  });

  it("Escape closes only the open listbox; with no listbox open it closes the dialog", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", handler);
    renderWithClient(<OwnersView />);
    const dlg = await openOwnershipDialog(user);
    await user.selectOptions(within(dlg).getByLabelText("자산 종류"), "LAND");
    const input = within(dlg).getByLabelText(/^토지/);
    await user.click(input);
    expect(await within(dlg).findByRole("listbox")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(within(dlg).queryByRole("listbox")).toBeNull();
    expect(screen.getByRole("dialog", { name: "소유 정보 추가" })).toBeInTheDocument(); // form not lost
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "소유 정보 추가" })).toBeNull());
  });
});
