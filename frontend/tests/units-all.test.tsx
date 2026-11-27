/** (F) 세대 및 전유부 관리 is useful by default: every 호 across buildings, counts, filters, masked owner
 * names, consent inline once an owner exists, a prominent 소유자 지정; cards on narrow screens. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { UnitsView } from "@/components/admin/UnitsView";
import { setCsrfToken } from "@/lib/api";
import { maskName } from "@/lib/assets";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";
import { putOk, unitOf } from "./consent-fixture";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

beforeEach(() => setCsrfToken(null));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const consentFlat = (over: Record<string, unknown> = {}) => ({
  voter_id: "V-1", jibun: "신영동 214-39", building_name: "가빌라", housing_type: "MULTI_UNIT", dong: "가", ho: "101",
  owner_display_name: "김소유", excluded: false, unit_reasons: [], active: true, intent: "UNKNOWN",
  document_submitted: false, document_verified: false, confirmed_on: null, agreed_on: null, method: null, note: null,
  owner_count: 1, updated_by: null, updated_at: null, version: 1, ...over,
});
// (0012) a single-owner unit whose member is the owner o1 (consent is per owner)
const consent = (over: Record<string, unknown> = {}) => unitOf(consentFlat(over), "o1");
const unit = (over: Record<string, unknown> = {}) => ({
  id: "u1", building_id: "b1", dong: "가", ho: "101", register_unit_id: null, source: "API",
  created_at: "2026-11-27T00:00:00Z", updated_at: "2026-11-27T00:00:00Z", owners: [], consent: null,
  building_name: "가빌라", building_register_id: "R-A", building_parcel_address: "서울특별시 종로구 신영동 214-39", ...over,
});
const ITEMS = [
  unit({ owners: [{ owner_id: "o1", display_name: "김소유" }], consent: consent() }),
  unit({ id: "u2", building_id: "b2", dong: null, ho: "201", building_name: null, building_register_id: "R-B", building_parcel_address: "서울특별시 종로구 신영동 214-40" }),
];

function setup(handler: (c: Call) => Response | undefined = () => undefined) {
  return stubFetch("ADMIN", (c) => {
    const r = handler(c);
    if (r) return r;
    if (c.path === "/api/admin/assets/units") return json({ items: ITEMS, total: 2, summary: { units: 140, owner_missing: 139, agree: 0 } });
    // (0012) the 호 owner also holds the 대지권: a BUILDING unit and a LAND unit
    if (c.path === "/api/admin/consents/owners/o1") {
      const b = consent();
      return json({ consent: (b.members as unknown[])[0], units: [b, { ...b, voter_id: "L-1", population: "LAND" }] });
    }
    return undefined;
  });
}

describe("(F) all 호 by default", () => {
  it("lists rows without picking a building: building label, masked names, counts, consent state", async () => {
    setup();
    renderWithClient(<UnitsView />);
    expect(await screen.findByTestId("units-summary")).toHaveTextContent("호 140 · 소유자 미지정 139 · 동의 0");
    const owned = await screen.findByRole("row", { name: /가빌라/ });
    expect(within(owned).getByText("김*유")).toBeInTheDocument(); // masked
    expect(within(owned).queryByText("김소유")).toBeNull();
    expect(within(owned).getByRole("combobox", { name: "김*유 동의" })).toBeEnabled();
    // (0012) the owner counts in both rates: chips + the one-entry line; the real name is never in the label
    await waitFor(() => expect(within(owned).getByTestId("population-chips")).toHaveTextContent("건물토지"));
    expect(owned).toHaveTextContent("한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.");
    expect(within(owned).queryByRole("combobox", { name: /김소유/ })).toBeNull();
    const nameless = screen.getByRole("row", { name: /이름 없음 · .*214-40/ });
    expect(within(nameless).getByRole("combobox", { name: "201 동의 상태" })).toBeEnabled(); // (G) provisional-owner path
    expect(within(nameless).getByRole("button", { name: "201 소유자 지정" })).toBeInTheDocument();
  });

  it("filters and sorting go to the server", async () => {
    const user = userEvent.setup();
    const api = setup();
    renderWithClient(<UnitsView />);
    await screen.findByTestId("units-summary");
    await user.selectOptions(screen.getByLabelText("소유자 상태"), "none");
    await user.selectOptions(screen.getByLabelText("동의 상태 필터"), "AGREE");
    await user.click(screen.getByRole("button", { name: /^건물/ }));
    await waitFor(() => {
      const last = api.calls.filter((c) => c.path === "/api/admin/assets/units").at(-1)!;
      const p = new URL(last.url, "http://x").searchParams;
      expect(p.get("owner")).toBe("none");
      expect(p.get("intent")).toBe("AGREE");
      expect(p.get("sort")).toBe("building");
    });
  });

  it("assigning an owner from the cross-building list posts a UNIT ownership", async () => {
    const user = userEvent.setup();
    const api = setup((c) => {
      if (c.path === "/api/admin/people/owners" && c.method === "POST") return json({ id: "o9", kind: "PRIVATE", display_name: "새소유" }, 201);
      if (c.path === "/api/admin/people/ownerships" && c.method === "POST") return json({ id: "w9" }, 201);
      return undefined;
    });
    renderWithClient(<UnitsView />);
    await user.click(await screen.findByRole("button", { name: "201 소유자 지정" }));
    const dialog = await screen.findByRole("dialog", { name: "소유자 지정 — 201" });
    await user.click(within(dialog).getByRole("radio", { name: "새 소유자 등록" }));
    await user.type(within(dialog).getByLabelText(/소유자 이름/), "새소유");
    await user.click(within(dialog).getByRole("radio", { name: /미검증/ }));
    await user.click(within(dialog).getByRole("button", { name: "지정" }));
    await waitFor(() => expect(api.of("POST", /\/ownerships$/)).toHaveLength(1));
    expect(api.of("POST", /\/ownerships$/)[0]!.body).toEqual({ owner_id: "o9", asset_type: "UNIT", asset_id: "u2", verified: false });
  });

  it("below 768px rows are cards with the same controls", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("max-width: 767px"), media: q, addEventListener: () => {}, removeEventListener: () => {} }));
    setup();
    renderWithClient(<UnitsView />);
    const cards = await screen.findAllByTestId("unit-card");
    expect(cards).toHaveLength(2);
    expect(screen.queryByRole("table")).toBeNull();
    expect(within(cards[1]!).getByRole("button", { name: "201 소유자 지정" })).toBeInTheDocument();
    expect(within(cards[0]!).getByRole("combobox", { name: "김*유 동의" })).toBeEnabled();
  });

  it("maskName", () => {
    expect(maskName("김소유")).toBe("김*유");
    expect(maskName("김철")).toBe("김*");
    expect(maskName("남궁민수")).toBe("남**수");
    expect(maskName("A")).toBe("A");
  });
});

describe("지번 search texts", () => {
  it("the cross-building search and the building picker say they accept 지번", async () => {
    setup();
    renderWithClient(<UnitsView />);
    await screen.findByTestId("units-summary");
    expect(screen.getByLabelText("호 검색")).toHaveAttribute("placeholder", "지번, 건물명, 동·호 검색");
    expect(screen.getByRole("combobox", { name: "건축물 선택" })).toHaveAttribute("placeholder", "건축물명, 대장 번호 또는 지번으로 검색");
  });
});
