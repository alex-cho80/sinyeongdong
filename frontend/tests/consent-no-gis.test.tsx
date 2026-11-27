import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setCsrfToken } from "@/lib/api";
import { useSetConsent, type ConsentRow } from "@/lib/consents";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));

const ROW = {
  voter_id: "v-1", jibun: null, building_name: null, housing_type: null, dong: null, ho: null, owner_display_name: "A",
  excluded: false, unit_reasons: [], active: true, intent: "UNKNOWN", document_submitted: false, document_verified: false,
  confirmed_on: null, agreed_on: null, method: null, note: null, joint_agree_count: null, joint_total_count: null, owner_count: 1, updated_by: null, updated_at: null, version: 1,
} as ConsentRow;

function Harness() {
  const e = useSetConsent(); // the consent screen's usage: no map options
  return <button onClick={() => e.submit(ROW, { intent: "AGREE" })}>save</button>;
}

afterEach(() => vi.unstubAllGlobals());

describe("consent screen usage", () => {
  it("does not invalidate or fetch any GIS query after a save", async () => {
    setCsrfToken("csrf");
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      urls.push(String(input));
      return new Response(JSON.stringify({ row: { ...ROW, intent: "AGREE", version: 2 }, summary: null }), { status: 200, headers: { "content-type": "application/json" } });
    }));
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    render(<QueryClientProvider client={qc}><Harness /></QueryClientProvider>);
    await userEvent.click(screen.getByText("save"));
    await waitFor(() => expect(urls.some((u) => u.startsWith("/api/admin/consents/v-1"))).toBe(true));
    await new Promise((r) => setTimeout(r, 400)); // longer than the map's refresh debounce
    expect(urls.filter((u) => u.includes("/gis/"))).toEqual([]);
    expect(spy.mock.calls.filter(([f]) => JSON.stringify((f as { queryKey?: unknown }).queryKey).includes("gis"))).toEqual([]);
  });
});
