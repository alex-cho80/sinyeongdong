/** (E) 필지 모양 가져오기 (V-World 2D 데이터 API 연속지적도): dry run first, then apply; admins only. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ParcelShapeFetch } from "@/components/admin/ParcelShapeFetch";
import { setCsrfToken } from "@/lib/api";
import { json, stubFetch, type Call } from "./admin-mock";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

const report = (over: Record<string, unknown> = {}) => ({
  district_id: "d1", dry_run: true, status: "partial", targets: 5, processed: 5, updated: 0, would_update: 2,
  unchanged: 1, not_found: 1, kept_file: 0, invalid: [{ pnu: "1111018600100010000", code: "axis_order_suspected" }],
  area_warnings: [{ pnu: "1111018600100020000", register_m2: 100, polygon_m2: 392.5 }], errors: [], ...over,
});

function renderPanel(role: string, handler: (c: Call) => Response | undefined) {
  const api = stubFetch(role, handler);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(qc, "invalidateQueries");
  render(
    <QueryClientProvider client={qc}>
      <ParcelShapeFetch districtId="d1" />
    </QueryClientProvider>,
  );
  return { ...api, invalidate, user: userEvent.setup({ pointerEventsCheck: 0 }) };
}

describe("ParcelShapeFetch", () => {
  it("dry run shows counts and warnings; apply writes and refreshes the map", async () => {
    const { user, of, invalidate } = renderPanel("ADMIN", (c) => {
      if (c.path === "/api/admin/gis/fetch-parcel-shapes/d1")
        return c.url.includes("apply=true") ? json(report({ dry_run: false, updated: 2, would_update: 0 })) : json(report());
      return undefined;
    });
    expect(await screen.findByText(/공식 정비구역 경계가 아닙니다/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "미리 확인 (저장 안 함)" }));
    const out = await screen.findByTestId("shape-report");
    expect(out).toHaveTextContent("미리 확인 결과");
    expect(out).toHaveTextContent("저장 예정 2");
    expect(out).toHaveTextContent("결과 없음 1");
    expect(out).toHaveTextContent("축 순서가 뒤바뀐 것으로 보임");
    expect(out).toHaveTextContent("대장 면적 100㎡ · 도형 면적 392.5㎡");
    expect(of("POST", /fetch-parcel-shapes\/d1$/)[0]!.url).not.toContain("apply=true");
    await user.click(screen.getByRole("button", { name: "가져와서 저장" }));
    await waitFor(() => expect(of("POST", /fetch-parcel-shapes\/d1$/)).toHaveLength(2));
    expect(of("POST", /fetch-parcel-shapes\/d1$/)[1]!.url).toContain("apply=true");
    expect(await screen.findByTestId("shape-report")).toHaveTextContent("저장 2");
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ["gis", "parcels"] }));
  });

  it("explains a connection that is not tested yet and the map feature being off", async () => {
    const { user } = renderPanel("SUPER_ADMIN", (c) =>
      c.path.startsWith("/api/admin/gis/fetch-parcel-shapes") ? json(report({ status: "connection_not_ready", processed: 0 })) : undefined,
    );
    await user.click(await screen.findByRole("button", { name: "미리 확인 (저장 안 함)" }));
    expect(await screen.findByTestId("shape-report")).toHaveTextContent("토지대장(V-World) 연결을 먼저 저장하고 연결 테스트에 성공해야");
  });

  it("is not offered to other roles", async () => {
    renderPanel("DATA_ENTRY", () => undefined);
    await new Promise((r) => setTimeout(r, 30));
    expect(screen.queryByRole("button", { name: /미리 확인/ })).toBeNull();
  });
});
