import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BuildingsView } from "@/components/admin/BuildingsView";
import { ParcelsView } from "@/components/admin/ParcelsView";
import { UnitsView } from "@/components/admin/UnitsView";
import { setCsrfToken } from "@/lib/api";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

const parcel = (over: Record<string, unknown> = {}) => ({ id: "p1", pnu: "1168010100100010000", address: "서울 종로구 신영동 1-1", jimok: "대", area_m2: "120.50", source: "MANUAL", ...over });
const building = (over: Record<string, unknown> = {}) => ({
  id: "b1", register_id: "REG-1", mgmt_bld_no: null, name: "테스트빌라", main_use_name: "다세대주택", etc_use_text: null, floors: 4,
  total_floor_area_m2: "300.00", household_count: 8, dwelling_count: 8, name_hint_villa: false, housing_type: "UNCLASSIFIED", parcel_ids: [], source: "MANUAL", ...over,
});

describe("parcels", () => {
  const list = (items: unknown[]) => (c: { path: string; method: string }) =>
    c.path === "/api/admin/assets/parcels" && c.method === "GET" ? json({ items, total: items.length }) : undefined;

  it("PNU must be 19 digits and is sent as text", async () => {
    const user = userEvent.setup();
    const api = stubFetch("DATA_ENTRY", (c) => {
      if (c.method === "POST") return json(parcel({ pnu: "0123456789012345678" }), 201);
      return list([])(c);
    });
    renderWithClient(<ParcelsView />);
    const add = await screen.findByRole("button", { name: "토지 추가" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    const dialog = await screen.findByRole("dialog", { name: "토지 추가" });
    await user.type(within(dialog).getByLabelText(/PNU/), "123");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByText("PNU는 숫자 19자리여야 합니다.")).toBeInTheDocument();
    expect(api.of("POST", /parcels$/)).toHaveLength(0);

    await user.clear(within(dialog).getByLabelText(/PNU/));
    await user.type(within(dialog).getByLabelText(/PNU/), "0123456789012345678");
    await user.type(within(dialog).getByLabelText("면적(㎡)"), "12.5");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("POST", /parcels$/)).toHaveLength(1));
    const body = api.of("POST", /parcels$/)[0]!.body!;
    expect(body.pnu).toBe("0123456789012345678"); // leading zero kept: text, not a number
    expect(typeof body.pnu).toBe("string");
    expect(body.area_m2).toBe("12.5");
  });

  it("409 duplicate PNU message", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => (c.method === "POST" ? json({ detail: "pnu already exists" }, 409) : list([])(c)));
    renderWithClient(<ParcelsView />);
    const add = await screen.findByRole("button", { name: "토지 추가" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/PNU/), "1168010100100010000");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("이미 등록된 PNU입니다");
  });

  it("422 maps to the field, never echoing a raw backend string", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => (c.method === "POST" ? json({ detail: [{ type: "x", loc: ["body", "address"], msg: "too long" }] }, 422) : list([])(c)));
    renderWithClient(<ParcelsView />);
    const add = await screen.findByRole("button", { name: "토지 추가" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/PNU/), "1168010100100010000");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    expect(await within(dialog).findByText("입력값을 확인해 주세요.")).toBeInTheDocument();
    expect(within(dialog).queryByText(/too long/)).toBeNull();
  });

  it("write controls disabled for READ_ONLY", async () => {
    stubFetch("READ_ONLY", list([parcel()]));
    renderWithClient(<ParcelsView />);
    expect(await screen.findByText("1168010100100010000")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/열람만 할 수 있습니다/)).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "토지 추가" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: /수정/ })).toBeNull();
  });

  it("MOCK rows labelled 가상 데이터", async () => {
    stubFetch("ADMIN", list([parcel({ source: "MOCK" }), parcel({ id: "p2", pnu: "1168010100100010001", source: "IMPORT" })]));
    renderWithClient(<ParcelsView />);
    const badges = await screen.findAllByTestId("source-badge");
    expect(badges[0]).toHaveTextContent("가상 데이터");
    expect(badges[1]).not.toHaveTextContent("가상 데이터");
  });

  it("sends q, sort and page size to the backend", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", list([parcel()]));
    renderWithClient(<ParcelsView />);
    await screen.findByText("1168010100100010000");
    await user.type(screen.getByLabelText("토지 검색"), "신영");
    await user.click(screen.getByRole("button", { name: "검색" }));
    await user.click(screen.getByRole("button", { name: /^면적/ }));
    await user.selectOptions(screen.getByLabelText("표시 개수"), "100");
    await waitFor(() => {
      const last = api.calls.filter((c) => c.path === "/api/admin/assets/parcels").at(-1)!;
      const p = new URL(last.url, "http://x").searchParams;
      expect(p.get("q")).toBe("신영");
      expect(p.get("sort")).toBe("area_m2");
      expect(p.get("page_size")).toBe("100");
    });
  });
});

describe("buildings", () => {
  const list = (items: unknown[]) => (c: { path: string; method: string }) =>
    c.path === "/api/admin/assets/buildings" && c.method === "GET" ? json({ items, total: items.length }) : undefined;

  it("form has no housing_type field", async () => {
    const user = userEvent.setup();
    const api = stubFetch("ADMIN", (c) => (c.method === "POST" ? json(building(), 201) : list([])(c)));
    renderWithClient(<BuildingsView />);
    const add = await screen.findByRole("button", { name: "건축물 추가" });
    await waitFor(() => expect(add).toBeEnabled());
    await user.click(add);
    const dialog = await screen.findByRole("dialog", { name: "건축물 추가" });
    expect(within(dialog).queryByLabelText(/housing|주택 유형|확정 유형/i)).toBeNull();
    expect(within(dialog).queryByRole("combobox", { name: /유형/ })).toBeNull();
    await user.type(within(dialog).getByLabelText(/register_id/), "REG-9");
    await user.type(within(dialog).getByLabelText("층수"), "3");
    await user.click(within(dialog).getByRole("button", { name: "저장" }));
    await waitFor(() => expect(api.of("POST", /buildings$/)).toHaveLength(1));
    const body = api.of("POST", /buildings$/)[0]!.body!;
    expect(Object.keys(body).some((k) => k.startsWith("housing_type"))).toBe(false);
    expect(body.register_id).toBe("REG-9");
    expect(body.floors).toBe(3);
  });

  it("미분류 + 유형 확정하기 link", async () => {
    stubFetch("ADMIN", list([building(), building({ id: "b2", register_id: "REG-2", name: "확정동", housing_type: "MULTI_UNIT" })]));
    renderWithClient(<BuildingsView />);
    expect(await screen.findByText("미분류")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: "유형 확정하기" });
    expect(links).toHaveLength(1); // only the unclassified row
    expect(links[0]).toHaveAttribute("href", "/admin/buildings/housing");
    expect(screen.getByText("다세대주택", { selector: "span" })).toBeInTheDocument();
    // the card to the housing page is still there
    expect(screen.getByRole("link", { name: /건물 유형 확정(?!하기)/ })).toHaveAttribute("href", "/admin/buildings/housing");
  });

  it("API 추정(필지 기준) badge with a tooltip; the edit dialog says saving makes it a manual name", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", list([
      building({ name: "추정빌라", name_source: "API_ADDRESS_LOT" }),
      building({ id: "b2", register_id: "REG-2", name: "정확빌라", name_source: "API_ADDRESS" }),
    ]));
    renderWithClient(<BuildingsView />);
    const badge = await screen.findByText("API 추정(필지 기준)");
    expect(badge).toHaveAttribute("title", expect.stringMatching(/필지에 건축물이 하나뿐/));
    expect(screen.getAllByText("API 추정(필지 기준)")).toHaveLength(1); // the exact match keeps its own badge
    expect(screen.getByText("주소 API 건물명")).toBeInTheDocument();
    const row = screen.getByText("추정빌라").closest("tr")!;
    await user.click(within(row).getByRole("button", { name: /수정/ }));
    const dialog = await screen.findByRole("dialog", { name: "건축물 수정" });
    expect(within(dialog).getByText(/저장하면 관리자 입력 이름으로 바뀝니다/)).toBeInTheDocument();
  });

  it("빌라 hint badge", async () => {
    stubFetch("ADMIN", list([building({ name: "너와나빌라", name_hint_villa: true })]));
    renderWithClient(<BuildingsView />);
    expect(await screen.findByText("빌라")).toBeInTheDocument();
    expect(screen.getByText(/법적 유형이 아닙니다/)).toBeInTheDocument();
  });
});

describe("units", () => {
  it("household count vs unit count note", async () => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => {
      if (c.path === "/api/admin/assets/buildings") return json({ items: [building()], total: 1 });
      if (c.path === "/api/admin/assets/buildings/b1") return json(building({ household_count: 8, dwelling_count: 6 }));
      if (c.path === "/api/admin/assets/buildings/b1/units")
        return json({ items: [{ id: "u1", building_id: "b1", dong: "가", ho: "0101", register_unit_id: null, source: "MANUAL" }], total: 1 });
      return undefined;
    });
    renderWithClient(<UnitsView />);
    await user.click(await screen.findByRole("combobox", { name: "건축물 선택" }));
    await user.click(await screen.findByRole("option", { name: /테스트빌라/ }));
    expect(await screen.findByText("건축물대장상의 세대·가구 수는 법적 동의 대상자 수가 아닙니다")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("household-count")).toHaveTextContent("8"));
    expect(screen.getByTestId("dwelling-count")).toHaveTextContent("6");
    expect(screen.getByTestId("unit-count")).toHaveTextContent("1"); // registered units, a separate number
    expect(await screen.findByText("0101")).toBeInTheDocument();
  });
});

describe("(I) per-building header: 단독주택 without a 세대수", () => {
  it("shows both register figures, the 주용도·층수·연면적 and the info lines", async () => {
    const user = userEvent.setup();
    const house = building({ id: "b9", register_id: "1002124254", name: null, household_count: 0, dwelling_count: 1, floors: 1, total_floor_area_m2: "47.13", main_use_name: "단독주택" });
    stubFetch("ADMIN", (c) => {
      if (c.path === "/api/admin/assets/buildings") return json({ items: [house], total: 1 });
      if (c.path === "/api/admin/assets/buildings/b9") return json(house);
      if (c.path === "/api/admin/assets/buildings/b9/units") return json({ items: [], total: 0 });
      return undefined;
    });
    renderWithClient(<UnitsView />);
    await user.click(await screen.findByRole("combobox", { name: "건축물 선택" }));
    await user.click(await screen.findByRole("option", { name: /1002124254/ }));
    expect(await screen.findByTestId("building-summary")).toHaveTextContent("주용도 단독주택 · 지상 1층 · 연면적 47.13㎡");
    await waitFor(() => expect(screen.getByTestId("household-count")).toHaveTextContent("0"));
    expect(screen.getByTestId("dwelling-count")).toHaveTextContent("1");
    expect(screen.getByText("건축물대장 기준 세대수")).toBeInTheDocument();
    expect(screen.getByText("건축물대장 기준 가구수")).toBeInTheDocument();
    const info = await screen.findByTestId("building-info");
    expect(info).toHaveTextContent("대장에 세대수가 기재되지 않은 단독주택입니다(가구수 1)");
    expect(info).toHaveTextContent("단독주택 등은 호 목록이 없습니다");
  });
});
