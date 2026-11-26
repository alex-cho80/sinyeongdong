import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HousingView } from "@/components/admin/HousingView";
import { setCsrfToken } from "@/lib/api";
import { HOUSING_TYPE_LABELS, WARNING_LABELS } from "@/lib/housing";
import { json, stubFetch, type Call } from "./admin-mock";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

const row = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  name: `건물-${id}`,
  pnus: ["1111010100100010000"],
  main_use_name: "다세대주택",
  etc_use_text: null,
  floors: 4,
  total_floor_area_m2: 300.5,
  household_count: 8,
  housing_type: "UNCLASSIFIED",
  suggested_type: "MULTI_UNIT",
  basis: "main_use_name=다세대주택",
  warnings: [],
  name_hint_villa: false,
  confirmed_at: null,
  ...over,
});

function setup(rows: Record<string, unknown>[], role = "ADMIN", put?: (c: Call) => Response | Promise<Response>) {
  let items = rows;
  const api = stubFetch(role, (c) => {
    if (c.path === "/api/admin/housing/unconfirmed") return json({ items, total: items.length });
    if (/\/api\/admin\/buildings\/[^/]+\/housing-type$/.test(c.path) && c.method === "PUT") {
      if (put) return put(c);
      const id = c.path.split("/")[4]!;
      items = items.filter((r) => r.id !== id);
      return json(row(id, { housing_type: c.body!.housing_type, confirmed_at: "2026-11-26T00:00:00Z" }));
    }
    return undefined;
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
  const user = userEvent.setup({ pointerEventsCheck: 0 });
  render(
    <QueryClientProvider client={qc}>
      <HousingView />
    </QueryClientProvider>,
  );
  return { ...api, user, qc };
}

beforeEach(() => {
  setCsrfToken(null);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => vi.unstubAllGlobals());

async function choose(user: ReturnType<typeof userEvent.setup>, name: string, label: string) {
  await user.click(await screen.findByRole("combobox", { name }));
  await user.click(await screen.findByRole("option", { name: label }));
}

describe("HousingView", () => {
  it("has all 8 Korean type labels", () => {
    expect(Object.values(HOUSING_TYPE_LABELS).sort()).toEqual(
      ["단독주택", "다가구주택", "다세대주택", "연립주택", "아파트", "비주거", "기타", "미분류"].sort(),
    );
  });

  it("lists the unconfirmed buildings with use, floors, area, households, suggestion and basis", async () => {
    setup([row("a")]);
    const r = await screen.findByRole("row", { name: /건물-a/ });
    expect(r).toHaveTextContent("1111010100100010000");
    expect(r).toHaveTextContent("다세대주택");
    expect(r).toHaveTextContent("4");
    expect(r).toHaveTextContent("300.5");
    expect(r).toHaveTextContent("8");
    expect(r).toHaveTextContent("제안: 다세대주택");
    expect(r).toHaveTextContent("main_use_name=다세대주택");
    expect(screen.getByText(/확정해야 주민 화면 통계에 반영됩니다. 확정 전에는 '미분류'로 집계됩니다./)).toBeInTheDocument();
  });

  it("maps every warning code to Korean and shows the 빌라 hint", async () => {
    const codes = Object.keys(WARNING_LABELS);
    expect(codes).toEqual(
      expect.arrayContaining([
        "NAME_CONFLICT",
        "USE_TEXT_CONFLICT",
        "MULTI_HOUSEHOLD_EXCEEDS_LIMITS",
        "ROW_VS_MULTI_UNIT_AREA_MISMATCH",
        "APARTMENT_FLOORS_BELOW_5",
        "ROW_OR_MULTI_UNIT_FLOORS_ABOVE_4",
        "NO_USE_TEXT",
      ]),
    );
    setup([row("a", { warnings: codes, name_hint_villa: true })]);
    const r = await screen.findByRole("row", { name: /건물-a/ });
    for (const code of codes) {
      expect(r).toHaveTextContent(WARNING_LABELS[code]!);
      expect(r.textContent).not.toContain(code);
    }
    expect(r).toHaveTextContent("건물명에 '빌라'가 있으나 법적 유형이 아닙니다 — 대장 표기로 판단");
  });

  it("no 빌라 hint when the flag is false; unknown warning codes do not leak raw", async () => {
    setup([row("a", { warnings: ["SOMETHING_NEW"] })]);
    const r = await screen.findByRole("row", { name: /건물-a/ });
    expect(r.textContent).not.toContain("빌라");
    expect(r.textContent).not.toContain("SOMETHING_NEW");
  });

  it("confirm sends PUT with the type and note and removes the row (optimistic)", async () => {
    const { user, of } = setup([row("a"), row("b")]);
    await screen.findByRole("row", { name: /건물-a/ });
    await user.type(screen.getByLabelText("건물-a 확정 메모"), "대장 확인");
    await choose(user, "건물-a 유형 확정", "다세대주택");
    expect(screen.queryByRole("row", { name: /건물-a/ })).toBeNull();
    expect(screen.getByRole("row", { name: /건물-b/ })).toBeInTheDocument();
    await waitFor(() => expect(of("PUT", /housing-type$/)).toHaveLength(1));
    expect(of("PUT", /housing-type$/)[0]!.path).toBe("/api/admin/buildings/a/housing-type");
    expect(of("PUT", /housing-type$/)[0]!.body).toEqual({ housing_type: "MULTI_UNIT", note: "대장 확인" });
  });

  it("omits the note when empty", async () => {
    const { user, of } = setup([row("a")]);
    await choose(user, "건물-a 유형 확정", "아파트");
    await waitFor(() => expect(of("PUT", /housing-type$/)).toHaveLength(1));
    expect(of("PUT", /housing-type$/)[0]!.body).toEqual({ housing_type: "APARTMENT" });
  });

  it("rolls the row back with an error toast when the PUT fails", async () => {
    const { user } = setup([row("a")], "ADMIN", () => json({ detail: "x" }, 500));
    await choose(user, "건물-a 유형 확정", "아파트");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalled());
    expect(await screen.findByRole("row", { name: /건물-a/ })).toBeInTheDocument();
  });

  it("403 shows the permission message and restores the row", async () => {
    const { user } = setup([row("a")], "ADMIN", () => json({ detail: "forbidden" }, 403));
    await choose(user, "건물-a 유형 확정", "아파트");
    await waitFor(() => expect(toastMock.error).toHaveBeenCalledWith("이 작업을 수행할 권한이 없습니다."));
    expect(await screen.findByRole("row", { name: /건물-a/ })).toBeInTheDocument();
  });

  it("non-admin roles are read-only (no select)", async () => {
    setup([row("a")], "DATA_ENTRY");
    const r = await screen.findByRole("row", { name: /건물-a/ });
    expect(within(r).queryByRole("combobox")).toBeNull();
    expect(screen.getByText(/확정은 관리자만 할 수 있습니다/)).toBeInTheDocument();
  });

  it("empty list", async () => {
    setup([]);
    expect(await screen.findByText(/확정이 필요한 건축물이 없습니다/)).toBeInTheDocument();
  });
});
