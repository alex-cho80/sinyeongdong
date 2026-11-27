/** (L) 단독·건물 소유자/동의: buildings without a 호 list and land-only parcels get the 세대 flow. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AssetConsentTable } from "@/components/admin/StandaloneView";
import { workItems } from "@/components/admin/DashboardView";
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
});
afterEach(() => vi.unstubAllGlobals());

const consentFlat = (over: Record<string, unknown> = {}) => ({
  voter_id: "V-7", jibun: "신영동 213-3", building_name: null, housing_type: "DETACHED", dong: null, ho: null,
  owner_display_name: "신영동 213-3 소유자(미확인)", excluded: false, unit_reasons: [], active: true, intent: "UNKNOWN",
  document_submitted: false, document_verified: false, confirmed_on: null, agreed_on: null, method: null, note: null,
  joint_agree_count: null, joint_total_count: null, owner_count: 1, updated_by: null, updated_at: null, version: 1, ...over,
});
// (0012) a single-owner unit whose member is the owner o9 (consent is per owner)
const consent = (over: Record<string, unknown> = {}) => unitOf(consentFlat(over), "o9");
const house = {
  id: "b1", register_id: "1002124254", name: null, parcel_address: "서울특별시 종로구 신영동 213-3", main_use_name: "단독주택",
  household_count: 0, dwelling_count: 1, housing_type: "DETACHED", owners: [], consent: null, lot_owners: [],
};
const shop = {
  ...house, id: "b2", register_id: "R-SHOP", name: "가상상회", parcel_address: "서울특별시 종로구 신영동 213-4", main_use_name: "제2종근린생활시설",
  lot_owners: [{ owner_id: "o5", display_name: "김기존" }],
};
const road = { id: "p9", pnu: "1111018600109000000", address: "서울특별시 종로구 신영동 900", jimok: "도로", area_m2: "120.00", parcel_ownership_class: "LOCAL_GOV", owners: [], consent: null };

function setup(role = "DATA_ENTRY", handler: (c: Call) => Response | undefined = () => undefined) {
  return stubFetch(role, (c) => {
    const r = handler(c);
    if (r) return r;
    if (c.path === "/api/admin/assets/standalone-buildings") return json({ items: [house, shop], total: 2, summary: { buildings: 87, owner_missing: 87, agree: 0 } });
    if (c.path === "/api/admin/assets/land-only-parcels") return json({ items: [road], total: 1, summary: { parcels: 1, owner_missing: 1, agree: 0 } });
    return undefined;
  });
}

describe("(L) buildings without a 호 list", () => {
  it("lists them with 주용도, register figures, counts; ownerless rows offer the provisional path", async () => {
    setup();
    renderWithClient(<AssetConsentTable kind="buildings" />);
    expect(await screen.findByTestId("standalone-summary")).toHaveTextContent("건물 87 · 소유자 미지정 87 · 동의 0");
    const row = screen.getByRole("row", { name: /이름 없음 · 신영동 213-3/ });
    expect(row).toHaveTextContent("단독주택");
    expect(row).toHaveTextContent("세대 0 · 가구 1 (대장 기준)");
    expect(within(row).getByRole("combobox", { name: /동의 상태/ })).toBeEnabled();
    expect(screen.getByRole("row", { name: /가상상회/ })).toHaveTextContent("필지 소유자 있음");
  });

  it("choose 동의 -> confirm (mentions the lots) -> building provisional owner -> consent PUT", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const api = setup("DATA_ENTRY", (c) =>
      c.method === "POST" && c.path === "/api/admin/assets/buildings/b1/provisional-owner"
        ? json({ owner_id: "o9", display_name: "신영동 213-3 소유자(미확인)", lots_added: 1, consent: consent() }, 201)
        : c.method === "PUT" && c.path === "/api/admin/consents/owners/o9"
          ? json(putOk(consent({ intent: "AGREE", version: 2 })))
          : undefined,
    );
    renderWithClient(<AssetConsentTable kind="buildings" />);
    const row = await screen.findByRole("row", { name: /이름 없음 · 신영동 213-3/ });
    await user.click(within(row).getByRole("combobox", { name: /동의 상태/ }));
    await user.click(await screen.findByRole("option", { name: "동의" }));
    const dlg = await screen.findByRole("alertdialog");
    expect(dlg).toHaveTextContent("동의는 건물 동의율에 반영되며, 건물이 서 있는 필지는 정책에서 포함하도록 정한 경우에만 토지 동의율에 들어갑니다");
    await user.click(within(dlg).getByRole("button", { name: "확인" }));
    await waitFor(() => expect(api.of("PUT", /\/consents\/owners\/o9$/)).toHaveLength(1));
    expect(api.of("PUT", /\/consents\/owners\/o9$/)[0]!.body).toEqual({ intent: "AGREE", version: 1 });
    expect(toastMock.success).toHaveBeenCalledWith(expect.stringContaining("필지 1개 포함"));
  });

  it("소유자 지정 offers the lot's owner (same owner as the lot) and posts a BUILDING ownership", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const api = setup("ADMIN", (c) => (c.method === "POST" && c.path === "/api/admin/people/ownerships" ? json({ id: "w1" }, 201) : undefined));
    renderWithClient(<AssetConsentTable kind="buildings" />);
    await user.click(await screen.findByRole("button", { name: "가상상회 소유자 지정" }));
    const dlg = await screen.findByRole("dialog");
    const group = within(dlg).getByRole("radiogroup", { name: "필지 소유자와 같은 소유자" });
    await user.click(within(group).getByRole("radio", { name: "김기존" }));
    await user.click(within(dlg).getByRole("radio", { name: /검증됨/ }));
    await user.click(within(dlg).getByRole("button", { name: "지정" }));
    await waitFor(() => expect(api.of("POST", /\/ownerships$/)).toHaveLength(1));
    expect(api.of("POST", /\/ownerships$/)[0]!.body).toEqual({ owner_id: "o5", asset_type: "BUILDING", asset_id: "b2", verified: true });
  });

  it("bulk is ADMIN only", async () => {
    setup("ADMIN");
    renderWithClient(<AssetConsentTable kind="buildings" />);
    expect(await screen.findByRole("button", { name: /선택한 건물에 임시 소유자 만들기/ })).toBeInTheDocument();
  });
});

describe("(L) land-only parcels", () => {
  it("roads hidden by default (toggle sends all_land); a road / 국공유 parcel hints PUBLIC in the dialog", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const api = setup("ADMIN");
    renderWithClient(<AssetConsentTable kind="parcels" />);
    const row = await screen.findByRole("row", { name: /신영동 900/ });
    expect(row).toHaveTextContent("소유구분(참고) 공유지(시·도·군유지)");
    await user.click(screen.getByRole("checkbox", { name: "도로·공공 필지도 보기" }));
    await waitFor(() => expect(api.calls.some((c) => c.path === "/api/admin/assets/land-only-parcels" && c.url.includes("all_land=true"))).toBe(true));
    await user.click(within(screen.getByRole("row", { name: /신영동 900/ })).getByRole("button", { name: /소유자 지정/ }));
    expect(await screen.findByTestId("owner-hint")).toHaveTextContent("공공(PUBLIC)으로 지정하세요");
  });
});

describe("(L) dashboard work queue", () => {
  it("counts 단독 buildings and land without an owner", () => {
    const d = {
      connections: [], counts_by_source: { MOCK: 0, IMPORT: 0, API: 0, MANUAL: 0 }, counts_by_source_detail: { parcels: {}, buildings: {} },
      unclassified_buildings: 0, unmatched_parcels: 0, boundary: "UNAVAILABLE", latest_snapshot: null,
      work: { parcel_list_status: "CONFIRMED", units_without_owner: 0, buildings_without_owner: 87, land_only_without_owner: 3, validation_warnings: 0, validation_blockers: 0 },
    } as never;
    const items = workItems(d);
    const b = items.find((i) => i.key === "standalone")!;
    expect([b.done, b.detail, b.href]).toEqual([false, "87건", "/admin/units?tab=buildings"]);
    expect(items.find((i) => i.key === "land")!.detail).toBe("3필지");
  });
});
