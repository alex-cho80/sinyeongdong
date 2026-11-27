/**
 * (0012) 소유자 관리 shows each owner's ONE consent and the rates it counts in (건물 / 토지); the
 * ownership list says which rate each asset feeds; the 토지만 tab shows the populations of a land owner.
 */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OwnerConsentCell, OwnerConsentPanel } from "@/components/admin/OwnerConsentPanel";
import { OwnershipPanel } from "@/components/admin/OwnershipPanel";
import { AssetConsentTable } from "@/components/admin/StandaloneView";
import { setCsrfToken } from "@/lib/api";
import { setProvisionalConfirmSkipped } from "@/lib/assets";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";
import { unitOf } from "./consent-fixture";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn(), warning: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

beforeEach(() => {
  setCsrfToken(null);
  setProvisionalConfirmSkipped(false);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => vi.unstubAllGlobals());

const flat = (over: Record<string, unknown> = {}) => ({
  voter_id: "B-1", jibun: "신영동 214-39", building_name: "가빌라", housing_type: "MULTI_UNIT", dong: "가", ho: "101",
  owner_display_name: "김소유", intent: "PENDING", version: 3, ...over,
});
const bUnit = (over: Record<string, unknown> = {}) => unitOf(flat(over), "o1");
const lUnit = (over: Record<string, unknown> = {}) => unitOf(flat({ voter_id: "L-1", dong: null, ho: null, building_name: null, ...over }), "o1", "LAND");
const owner = (units: Record<string, unknown>[]) => ({ consent: (bUnit().members as unknown[])[0], units });

function stub(role: string, body: unknown, extra: (c: Call) => Response | undefined = () => undefined, status = 200) {
  return stubFetch(role, (c) => {
    const r = extra(c);
    if (r) return r;
    if (c.path === "/api/admin/consents/owners/o1" && c.method === "GET") return json(body, status);
    return undefined;
  });
}

describe("OwnerConsentPanel (소유자 관리 > 소유 정보)", () => {
  it("shows the owner's consent, both chips, the one-entry line and each unit's derived result", async () => {
    stub("ADMIN", owner([bUnit(), lUnit()]));
    renderWithClient(<OwnerConsentPanel ownerId="o1" name="김소유" />);
    const panel = await screen.findByTestId("owner-consent-panel");
    expect(await within(panel).findByRole("combobox", { name: "김소유 동의" })).toHaveTextContent("보류");
    expect(within(panel).getByTestId("population-chips")).toHaveTextContent("건물토지");
    expect(panel).toHaveTextContent("한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.");
    expect(within(panel).getByTestId("unit-result-B-1")).toHaveTextContent("건물 단위 결과");
    expect(within(panel).getByTestId("unit-result-L-1")).toHaveTextContent("토지 단위 결과");
  });

  it("a change PUTs the owner once (version) and the answer's units are shown", async () => {
    const api = stub("DATA_ENTRY", owner([bUnit(), lUnit()]), (c) =>
      c.method === "PUT"
        ? json({ consent: { ...(bUnit().members as Record<string, unknown>[])[0], intent: "AGREE", version: 4 }, units: [bUnit({ intent: "AGREE", version: 4 }), lUnit({ intent: "AGREE", version: 4 })], summary: null })
        : undefined,
    );
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithClient(<OwnerConsentPanel ownerId="o1" name="김소유" />);
    await user.click(await screen.findByRole("combobox", { name: "김소유 동의" }));
    await user.click(await screen.findByRole("option", { name: "동의" }));
    await waitFor(() => expect(api.of("PUT", /\/consents\/owners\/o1$/)).toHaveLength(1));
    expect(api.of("PUT", /\/consents\/owners\/o1$/)[0]!.body).toEqual({ intent: "AGREE", version: 3 });
    await waitFor(() => expect(screen.getByTestId("unit-result-L-1")).toHaveTextContent("동의"));
    expect(screen.getByRole("combobox", { name: "김소유 동의" })).toHaveTextContent("동의");
  });

  it("a 409 OWNER_NOT_IN_ANY_UNIT reverts and explains", async () => {
    stub("ADMIN", owner([bUnit()]), (c) => (c.method === "PUT" ? json({ detail: "OWNER_NOT_IN_ANY_UNIT" }, 409) : undefined));
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    renderWithClient(<OwnerConsentPanel ownerId="o1" name="김소유" />);
    await user.click(await screen.findByRole("combobox", { name: "김소유 동의" }));
    await user.click(await screen.findByRole("option", { name: "비동의" }));
    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith(expect.stringContaining("더 이상 동의 대상에 속하지 않습니다")));
    await waitFor(() => expect(screen.getByRole("combobox", { name: "김소유 동의" })).toHaveTextContent("보류"));
  });

  it.each(["READ_ONLY", "CONSENT_REVIEWER"])("%s reads the consent but cannot change it", async (role) => {
    stub(role, owner([bUnit()]));
    renderWithClient(<OwnerConsentPanel ownerId="o1" name="김소유" />);
    expect(await screen.findByRole("combobox", { name: "김소유 동의" })).toBeDisabled();
    expect(screen.getByText("현재 권한으로는 동의 상태를 바꿀 수 없습니다.")).toBeInTheDocument();
    expect(screen.getByText("건물 동의율에만 반영됩니다 (건물이 없는 토지의 소유 없음).")).toBeInTheDocument();
  });

  it("an owner in no unit gets the empty state and no select", async () => {
    stub("ADMIN", owner([]));
    renderWithClient(<OwnerConsentPanel ownerId="o1" name="김소유" />);
    expect(await screen.findByText(/아직 어떤 동의 대상에도 속하지 않습니다/)).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("a load error is an alert", async () => {
    stub("ADMIN", { detail: "boom" }, undefined, 500);
    renderWithClient(<OwnerConsentPanel ownerId="o1" name="김소유" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("동의 정보를 불러오지 못했습니다.");
  });
});

describe("OwnerConsentCell (소유자 목록)", () => {
  it("shows the intent and the chips, read-only", async () => {
    stub("READ_ONLY", owner([bUnit(), lUnit()]));
    renderWithClient(<OwnerConsentCell ownerId="o1" />);
    const cell = await screen.findByTestId("owner-consent-o1");
    expect(cell).toHaveTextContent("보류");
    expect(within(cell).getByTestId("population-chips")).toHaveTextContent("건물토지");
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("an owner without units says 동의 대상 아님", async () => {
    stub("ADMIN", owner([]));
    renderWithClient(<OwnerConsentCell ownerId="o1" />);
    expect(await screen.findByText("동의 대상 아님")).toBeInTheDocument();
  });
});

describe("OwnershipPanel", () => {
  it("each ownership says which rate it feeds (건물·전유부 → 건물, 토지 → 토지)", async () => {
    stubFetch("ADMIN", () => json({ id: "x", pnu: "1", address: "신영동 1", name: "가빌라", register_id: "R", building_id: "b", dong: "가", ho: "101" }));
    renderWithClient(
      <OwnershipPanel ownerId="o1" onChanged={() => {}} ownerships={[
        { id: "w1", owner_id: "o1", asset_type: "UNIT", asset_id: "u1", share_num: 1, share_den: 1, verified: true, source: "MANUAL" },
        { id: "w2", owner_id: "o1", asset_type: "LAND", asset_id: "p1", share_num: 1, share_den: 1, verified: false, source: "MANUAL" },
      ]} />,
    );
    const rows = within(screen.getByRole("table", { name: "소유 정보 목록" })).getAllByRole("row").slice(1);
    expect(within(rows[0]!).getByTestId("population-chips")).toHaveTextContent("건물");
    expect(within(rows[1]!).getByTestId("population-chips")).toHaveTextContent("토지");
    expect(screen.getByText(/건물이 없는 토지의 소유는 토지 동의율의 근거입니다. 건물이 서 있는 필지의 토지 소유\(호 소유자의 대지권 등\)는 정책에서 포함하도록 정한 경우에만/)).toBeInTheDocument();
  });
});

describe("토지만 tab: a land owner who also owns a building elsewhere", () => {
  it("shows both chips and the one-entry line beside the owner's select", async () => {
    const land = unitOf(flat({ voter_id: "L-9", owner_display_name: "박토지", dong: null, ho: null, building_name: null }), "o7", "LAND");
    stubFetch("DATA_ENTRY", (c) => {
      if (c.path === "/api/admin/assets/land-only-parcels")
        return json({ items: [{ id: "p1", pnu: "1111018600100010001", address: "서울특별시 종로구 신영동 1-1", jimok: "대", area_m2: "100.00", parcel_ownership_class: null, owners: [{ owner_id: "o7", display_name: "박토지" }], consent: land }], total: 1, summary: { parcels: 1, owner_missing: 0, agree: 0 } });
      if (c.path === "/api/admin/consents/owners/o7")
        return json({ consent: (land.members as unknown[])[0], units: [land, { ...land, voter_id: "B-9", population: "BUILDING" }] });
      return undefined;
    });
    renderWithClient(<AssetConsentTable kind="parcels" />);
    const select = await screen.findByRole("combobox", { name: "박*지 동의" });
    expect(select).toBeEnabled();
    const row = select.closest("tr")!;
    await waitFor(() => expect(within(row).getByTestId("population-chips")).toHaveTextContent("건물토지"));
    expect(row).toHaveTextContent("한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.");
    expect(row).not.toHaveTextContent("박토지 동의");
  });
});
