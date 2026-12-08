/** (P) 세대·건물 소유자/동의: one menu, three URL-addressable tabs and a counts-only summary strip. */
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { OwnersConsentView, asTab } from "@/components/admin/OwnersConsentView";
import { setCsrfToken } from "@/lib/api";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";

const nav = vi.hoisted(() => ({ search: "", replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
  usePathname: () => "/admin/units",
}));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn(), warning: vi.fn() }, Toaster: () => null }));

beforeEach(() => {
  setCsrfToken(null);
  nav.replace.mockClear();
});
afterEach(() => vi.unstubAllGlobals());

function setup() {
  return stubFetch("ADMIN", (c) => {
    if (c.path === "/api/admin/assets/units") return json({ items: [], total: 0, summary: { units: 148, owner_missing: 95, agree: 12 } });
    if (c.path === "/api/admin/assets/standalone-buildings") return json({ items: [], total: 0, summary: { buildings: 98, owner_missing: 98, agree: 0 } });
    if (c.path === "/api/admin/assets/land-only-parcels") return json({ items: [], total: 0, summary: { parcels: 4, owner_missing: 4, agree: 1 } });
    if (c.path === "/api/admin/dashboard") return json({ latest_snapshot: { unified_rate: { denominator: 251, intent_agree: 96, intent_rate: 0.3825, provisional: true } } });
    return undefined;
  });
}

describe("(P) one menu, three tabs", () => {
  it("summary strip: counts per tab, 동의 per tab (건물 and 토지 units are never added together)", async () => {
    nav.search = "";
    setup();
    renderWithClient(<OwnersConsentView />);
    const strip = await screen.findByTestId("owners-summary");
    await waitFor(() => expect(strip).toHaveTextContent("호 148 · 소유자 미지정 95 · 동의 12"));
    expect(strip).toHaveTextContent("건물 98 · 미지정 98 · 동의 0");
    expect(strip).toHaveTextContent("토지 4 · 미지정 4 · 동의 1");
    expect(strip).not.toHaveTextContent("동의 13");
  });

  it("shows ONE 모수 (통합) above the per-tab 물건 counts", async () => {
    nav.search = "";
    setup();
    renderWithClient(<OwnersConsentView />);
    const head = await screen.findByTestId("owners-head");
    await waitFor(() => expect(head).toHaveTextContent("모수(토지등소유자) 251 · 동의 96"));
    expect(head).toHaveTextContent("잠정");
    expect(screen.getByTestId("owners-summary")).toHaveTextContent("물건 현황");
  });

  it("the tab comes from the URL and switching writes it back", async () => {
    nav.search = "tab=land";
    setup();
    renderWithClient(<OwnersConsentView />);
    expect(await screen.findByRole("tab", { name: "토지만" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByRole("tabpanel")).toHaveTextContent("조건에 맞는 항목이 없습니다.");
    await userEvent.setup().click(screen.getByRole("tab", { name: "단독·건물" }));
    expect(nav.replace).toHaveBeenCalledWith("/admin/units?tab=buildings", { scroll: false });
  });

  it("asTab defaults to 공동주택 호", () => {
    expect(asTab(null)).toBe("units");
    expect(asTab("nope")).toBe("units");
    expect(asTab("buildings")).toBe("buildings");
  });
});
