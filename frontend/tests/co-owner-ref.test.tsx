/** (D') 공유지연명(참고): counts/class only, dry run first, hints and warnings never change anything. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CoOwnerRefFetch } from "@/components/admin/CoOwnerRefFetch";
import { OwnershipPanel } from "@/components/admin/OwnershipPanel";
import { ParcelsView } from "@/components/admin/ParcelsView";
import { setCsrfToken } from "@/lib/api";
import { coOwnerRefText, ownerKindHint } from "@/lib/assets";
import { coOwnerMismatch } from "@/lib/consents";
import { columnsFor, linkFor } from "@/lib/validation";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

const report = (over: Record<string, unknown> = {}) => ({
  district_id: "d1", dry_run: true, status: "ok", targets: 5, processed: 5, found: 3, no_data: 2, updated: 0,
  would_update: 4, unchanged: 1, by_class: { INDIVIDUAL: 2, STATE: 1 }, unknown_codes: [], errors: [], ...over,
});

function renderPanel(role: string, handler: (c: Call) => Response | undefined) {
  const api = stubFetch(role, handler);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <CoOwnerRefFetch districtId="d1" />
    </QueryClientProvider>,
  );
  return { ...api, user: userEvent.setup({ pointerEventsCheck: 0 }) };
}

describe("CoOwnerRefFetch", () => {
  it("dry run shows counts and classes; apply writes", async () => {
    const { user, of } = renderPanel("ADMIN", (c) =>
      c.path === "/api/admin/connections/fetch-co-owner-ref/d1"
        ? json(c.url.includes("apply=true") ? report({ dry_run: false, updated: 4, would_update: 0 }) : report({ unknown_codes: ["42"] }))
        : undefined,
    );
    expect(await screen.findByText(/소유자를 만들지 않고 이름·주소·지분은 받지도 저장하지도 않습니다/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "공유지연명 미리 확인 (저장 안 함)" }));
    const out = await screen.findByTestId("co-owner-ref-report");
    expect(out).toHaveTextContent("자료 있음 3 · 자료 없음 2 · 저장 예정 4");
    expect(out).toHaveTextContent("개인 2 · 국유지 1");
    expect(out).toHaveTextContent("알 수 없는 소유구분 코드: 42");
    expect(of("POST", /fetch-co-owner-ref\/d1$/)[0]!.url).not.toContain("apply=true");
    await user.click(screen.getByRole("button", { name: "참고값 저장" }));
    await waitFor(() => expect(of("POST", /fetch-co-owner-ref\/d1$/)).toHaveLength(2));
    expect(of("POST", /fetch-co-owner-ref\/d1$/)[1]!.url).toContain("apply=true");
    expect(await screen.findByTestId("co-owner-ref-report")).toHaveTextContent("저장 4");
  });

  it("is hidden for non-admins and explains an untested connection", async () => {
    renderPanel("DATA_ENTRY", () => undefined);
    expect(screen.queryByText("공유지연명(참고)")).toBeNull();
    vi.unstubAllGlobals();
    const { user } = renderPanel("SUPER_ADMIN", (c) =>
      c.path.startsWith("/api/admin/connections/fetch-co-owner-ref") ? json(report({ status: "connection_not_ready", processed: 0 })) : undefined,
    );
    await user.click(await screen.findByRole("button", { name: "공유지연명 미리 확인 (저장 안 함)" }));
    expect(await screen.findByTestId("co-owner-ref-report")).toHaveTextContent("연결 테스트에 성공해야 합니다");
  });
});

describe("hint and warning logic", () => {
  it("owner kind hint only for 국·공유지 with a PRIVATE owner", () => {
    expect(ownerKindHint("STATE", "PRIVATE")).toMatch(/국·공유지 — 소유자 종류를 공공\(PUBLIC\)으로 지정하세요/);
    expect(ownerKindHint("LOCAL_GOV", "PRIVATE")).not.toBeNull();
    expect(ownerKindHint("STATE", "PUBLIC")).toBeNull();
    expect(ownerKindHint("INDIVIDUAL", "PRIVATE")).toBeNull();
    expect(ownerKindHint(null, "PRIVATE")).toBeNull();
  });

  it("co-owner mismatch: owner count or entered total differs; single owners and missing data never warn", () => {
    expect(coOwnerMismatch({ parcel_co_owner_counts: [3], owner_count: 2, joint_total_count: null })).toBe(true);
    expect(coOwnerMismatch({ parcel_co_owner_counts: [3], owner_count: 3, joint_total_count: 2 })).toBe(true);
    expect(coOwnerMismatch({ parcel_co_owner_counts: [3], owner_count: 3, joint_total_count: 3 })).toBe(false);
    expect(coOwnerMismatch({ parcel_co_owner_counts: [1], owner_count: 1, joint_total_count: null })).toBe(false);
    expect(coOwnerMismatch({ parcel_co_owner_counts: [], owner_count: 3, joint_total_count: 2 })).toBe(false);
    expect(coOwnerMismatch({ owner_count: 3, joint_total_count: null })).toBe(false);
  });

  it("reference text", () => {
    expect(coOwnerRefText({ parcel_owner_ref_at: null })).toBeNull();
    expect(coOwnerRefText({ parcel_owner_ref_at: "2026-11-28T00:00:00Z", parcel_co_owner_count: null })).toBe("확인함 · 자료 없음");
    expect(coOwnerRefText({ parcel_owner_ref_at: "x", parcel_co_owner_count: 3, parcel_ownership_class: "MIXED" })).toBe("여러 구분 · 공유인 3명");
  });

  it("validation lists have their own columns and fix links", () => {
    expect(columnsFor("co_owner_count_mismatch").map((c) => c.key)).toEqual(["pnu", "address", "owner_count", "joint_total_count", "co_owner_count"]);
    expect(columnsFor("public_land_private_owner").map((c) => c.key)).toContain("ownership_class");
    expect(linkFor("co_owner_count_mismatch").href).toBe("/admin/consents");
    expect(linkFor("public_land_private_owner").href).toBe("/admin/owners");
  });
});

describe("land list", () => {
  it("shows the 소유구분(참고) column and the note in the edit dialog", async () => {
    const user = userEvent.setup();
    const p = { id: "p1", pnu: "1168010100100010000", address: "신영동 1", jimok: "대", area_m2: "100.00", source: "API",
      parcel_co_owner_count: 2, parcel_ownership_class: "STATE", parcel_owner_ref_at: "2026-11-28T00:00:00Z", parcel_owner_ref_source: "API_VWORLD_CNRDLN" };
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/assets/parcels" && c.method === "GET" ? json({ items: [p], total: 1 }) : undefined));
    renderWithClient(<ParcelsView />);
    expect(await screen.findByText("국유지 · 공유인 2명")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: /소유구분\(참고\)/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "1168010100100010000 수정" }));
    const note = within(await screen.findByRole("dialog")).getByTestId("parcel-co-owner-ref");
    expect(note).toHaveTextContent("국·공유지이면 소유자 종류를 공공으로 지정하세요");
  });
});

describe("owner-assignment dialog hint", () => {
  const land = { id: "p1", pnu: "1168010100100010000", address: "신영동 1", jimok: "대", area_m2: "1.00", source: "API",
    parcel_co_owner_count: 1, parcel_ownership_class: "STATE", parcel_owner_ref_at: "2026-11-28T00:00:00Z", parcel_owner_ref_source: "API_VWORLD_CNRDLN" };
  const own = { id: "w1", owner_id: "o1", asset_type: "LAND" as const, asset_id: "p1", share_num: 1, share_den: 1, verified: true, source: "MANUAL" };

  it.each([
    ["PRIVATE", true],
    ["PUBLIC", false],
  ])("국유지 parcel, %s owner -> hint shown: %s", async (kind, shown) => {
    const user = userEvent.setup();
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/assets/parcels/p1" ? json(land) : undefined));
    renderWithClient(<OwnershipPanel ownerId="o1" ownerKind={kind} ownerships={[own]} onChanged={() => {}} />);
    await user.click(await screen.findByRole("button", { name: /신영동 1.*소유 정보 수정/ }));
    const dialog = await screen.findByRole("dialog", { name: "소유 정보 수정" });
    if (shown) expect(await within(dialog).findByTestId("public-land-hint")).toHaveTextContent("국·공유지 — 소유자 종류를 공공(PUBLIC)으로 지정하세요");
    else {
      await within(dialog).findByText(/신영동 1/);
      expect(within(dialog).queryByTestId("public-land-hint")).toBeNull();
    }
  });
});
