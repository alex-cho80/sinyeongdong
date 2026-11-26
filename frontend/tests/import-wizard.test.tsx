import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ImportWizard } from "@/components/admin/ImportWizard";
import { setCsrfToken } from "@/lib/api";
import { json, stubFetch, type Call } from "./admin-mock";

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

const batch = (over: Record<string, unknown> = {}) => ({
  id: "b1",
  kind: "district_parcels",
  filename: "p.csv",
  status: "PREVIEW",
  summary: {
    rows: 10,
    valid: 7,
    error_rows: 2,
    errors_truncated: false,
    duplicates: 1,
    conflicts: 0,
    ignored_columns: ["메모"],
    columns: ["pnu"],
    errors: [
      { row: 3, field: "pnu", message: "pnu must be 19 digits" },
      { row: 5, field: "pnu", message: "pnu is required" },
    ],
  },
  created_by: "u",
  created_at: "2026-11-26T00:00:00Z",
  approved_at: null,
  ...over,
});

const clean = () => batch({ summary: { ...batch().summary, error_rows: 0, valid: 9, errors: [] } });
const approved = (applied: Record<string, unknown> = { applied: 9, skipped_duplicates: 1, skipped_error_rows: 0 }) =>
  batch({ status: "APPROVED", summary: { ...batch().summary, applied } });

function setup(handler: (c: Call) => Response | Promise<Response> | undefined, role = "ADMIN") {
  const api = stubFetch(role, handler);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user = userEvent.setup({ pointerEventsCheck: 0, applyAccept: false });
  const onDone = vi.fn();
  render(
    <QueryClientProvider client={qc}>
      <ImportWizard kind="district_parcels" label="공식 편입 필지 목록" columns={["pnu", "included_area_m2"]} extraFields={{ district_id: "d1" }} onDone={onDone} />
    </QueryClientProvider>,
  );
  return { ...api, user, onDone };
}

const file = (name = "p.csv", size?: number) => {
  const f = new File(["pnu\n1111010100100010000\n"], name, { type: "text/csv" });
  if (size !== undefined) Object.defineProperty(f, "size", { value: size });
  return f;
};

async function upload(user: ReturnType<typeof userEvent.setup>, f = file()) {
  await user.upload(await screen.findByLabelText("파일 선택 (.xlsx 또는 .csv)"), f);
  await user.click(screen.getByRole("button", { name: "미리보기 만들기" }));
}

beforeEach(() => {
  setCsrfToken(null);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => vi.unstubAllGlobals());

describe("ImportWizard", () => {
  it("states the 5 MB limit and the 7 day preview expiry up front", async () => {
    setup(() => undefined);
    expect(await screen.findByText(/최대 5 MB/)).toBeInTheDocument();
    expect(screen.getByText(/미리보기 데이터는 7일 후 삭제됩니다/)).toBeInTheDocument();
  });

  it("uploads multipart with kind and district_id; preview shows summary counts, errors table, approve blocked until 오류 행 제외", async () => {
    const { user, of } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(), 201);
      if (c.path === "/api/admin/imports/b1/approve") return json(approved({ applied: 7, skipped_duplicates: 1, skipped_error_rows: 2 }));
      return undefined;
    });
    await upload(user);

    const post = of("POST", /\/api\/admin\/imports$/)[0]!;
    expect(post.form!.get("kind")).toBe("district_parcels");
    expect(post.form!.get("district_id")).toBe("d1");
    expect((post.form!.get("file") as File).name).toBe("p.csv");
    expect(post.form!.has("column_map")).toBe(false);

    const summary = await screen.findByTestId("import-summary");
    expect(summary).toHaveTextContent("전체 행 10");
    expect(summary).toHaveTextContent("유효 7");
    expect(summary).toHaveTextContent("오류 행 2");
    expect(summary).toHaveTextContent("중복 1");
    expect(summary).toHaveTextContent("충돌 0");

    const table = screen.getByRole("table", { name: "오류 목록" });
    expect(within(table).getAllByRole("row")).toHaveLength(3);
    expect(table).toHaveTextContent("pnu must be 19 digits");

    const approve = screen.getByRole("button", { name: "승인" });
    expect(approve).toBeDisabled();
    expect(screen.getByRole("link", { name: "오류 CSV 받기" })).toHaveAttribute("href", "/api/admin/imports/b1/errors.csv");

    await user.click(screen.getByRole("checkbox", { name: "오류 행 제외하고 승인" }));
    expect(approve).toBeEnabled();
    await user.click(approve);
    await waitFor(() => expect(of("POST", /b1\/approve$/)).toHaveLength(1));
    expect(of("POST", /b1\/approve$/)[0]!.body).toEqual({ skip_error_rows: true });
    expect(await screen.findByTestId("import-result")).toHaveTextContent("적용 7");
    expect(screen.getByRole("button", { name: "되돌리기" })).toBeInTheDocument();
  });

  it("a clean preview can be approved directly (skip_error_rows false)", async () => {
    const { user, of, onDone } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(clean(), 201);
      if (c.path.endsWith("/approve")) return json(approved());
      return undefined;
    });
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "승인" }));
    await waitFor(() => expect(of("POST", /approve$/)).toHaveLength(1));
    expect(of("POST", /approve$/)[0]!.body).toEqual({ skip_error_rows: false });
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });

  it("discard sends POST discard and resets", async () => {
    const { user, of } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(batch(), 201);
      if (c.path.endsWith("/discard")) return json(batch({ status: "DISCARDED" }));
      return undefined;
    });
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "폐기" }));
    const dlg = await screen.findByRole("alertdialog");
    expect(of("POST", /discard$/)).toHaveLength(0);
    await user.click(within(dlg).getByRole("button", { name: "폐기 확인" }));
    await waitFor(() => expect(of("POST", /b1\/discard$/)).toHaveLength(1));
    expect(await screen.findByRole("button", { name: "미리보기 만들기" })).toBeInTheDocument();
  });

  it("rejects files over 5 MB and wrong extensions before uploading", async () => {
    const { user, of } = setup(() => undefined);
    await upload(user, file("big.csv", 5 * 1024 * 1024 + 1));
    expect(await screen.findByRole("alert")).toHaveTextContent("5 MB");
    await upload(user, new File(["x"], "a.txt", { type: "text/plain" }));
    expect(screen.getByRole("alert")).toHaveTextContent(".xlsx");
    expect(of("POST", /imports$/)).toHaveLength(0);
  });

  it.each([
    [413, { detail: "file too large (max 5 MB)" }, "5 MB"],
    [422, { detail: "not a valid .xlsx file" }, "올바른 .xlsx"],
    [422, { detail: "missing required column(s): pnu" }, "필수 열이 없습니다: pnu"],
    [429, { detail: "too_many_previews" }, "미리보기가 너무 많습니다"],
  ])("upload error %i is shown in Korean", async (status, body, text) => {
    const { user } = setup((c) => (c.path === "/api/admin/imports" ? json(body, status) : undefined));
    await upload(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });

  it("409 preview_expired and 409 error rows on approve", async () => {
    let answer = json({ detail: "preview_expired" }, 409);
    const { user } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(clean(), 201);
      if (c.path.endsWith("/approve")) return answer.clone();
      return undefined;
    });
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "승인" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("미리보기가 만료되었습니다");

    answer = json({ detail: { message: "batch has error rows; fix the file or approve with skip_error_rows=true", error_rows: 4 } }, 409);
    await user.click(screen.getByRole("button", { name: "승인" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("오류 행이 4개"));
  });

  it("rollback: 409 conflicts opens a confirm dialog; force_partial is sent only after confirming", async () => {
    let rolls = 0;
    const { user, of } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(clean(), 201);
      if (c.path.endsWith("/approve")) return json(approved());
      if (c.path.endsWith("/rollback")) {
        rolls += 1;
        if (rolls === 1)
          return json({ detail: { message: "rollback conflicts", conflict_count: 2, conflicts: [{ table: "parcels", id: "p-1", reason: "edited_since_import" }, { table: "parcels", id: "p-2", reason: "referenced" }] } }, 409);
        return json({ ...batch({ status: "ROLLED_BACK" }), rollback: { removed: 7, conflicts: [], conflict_count: 2, forced: true } });
      }
      return undefined;
    });
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "승인" }));
    await user.click(await screen.findByRole("button", { name: "되돌리기" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(of("POST", /rollback$/)).toHaveLength(0); // nothing sent before confirming
    await user.click(within(confirm).getByRole("button", { name: "되돌리기 확인" }));

    const dialog = await screen.findByRole("alertdialog", { name: /충돌 2건/ });
    expect(dialog).toHaveTextContent("2건");
    expect(dialog).toHaveTextContent("가져온 뒤 수정됨");
    expect(of("POST", /rollback$/)[0]!.body).toEqual({ force_partial: false });
    expect(of("POST", /rollback$/)).toHaveLength(1);

    await user.click(within(dialog).getByRole("button", { name: "충돌 항목은 남기고 되돌리기" }));
    await waitFor(() => expect(of("POST", /rollback$/)).toHaveLength(2));
    expect(of("POST", /rollback$/)[1]!.body).toEqual({ force_partial: true });
    expect(await screen.findByTestId("import-result")).toHaveTextContent("되돌렸습니다");
  });

  it("rollback confirm names what is removed, defaults focus to 취소, and cancel sends nothing", async () => {
    const { user, of } = setup((c) => {
      if (c.path === "/api/admin/imports" && c.method === "POST") return json(clean(), 201);
      if (c.path.endsWith("/approve")) return json(approved({ applied: 9, skipped_duplicates: 1, skipped_error_rows: 0, created_parcel_stubs: 4 }));
      return undefined;
    });
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "승인" }));
    await user.click(await screen.findByRole("button", { name: "되돌리기" }));
    const dlg = await screen.findByRole("alertdialog");
    expect(dlg).toHaveTextContent("가져온 9건을 삭제합니다");
    expect(dlg).toHaveTextContent("공식 편입 필지 목록");
    expect(dlg).toHaveTextContent("구역 동기화");
    expect(within(dlg).getByRole("button", { name: "취소" })).toHaveFocus();
    await user.click(within(dlg).getByRole("button", { name: "취소" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(of("POST", /rollback$/)).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "되돌리기" }));
    await screen.findByRole("alertdialog");
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(of("POST", /rollback$/)).toHaveLength(0);
  });

  it("discard confirm: cancel sends nothing", async () => {
    const { user, of } = setup((c) => (c.path === "/api/admin/imports" && c.method === "POST" ? json(batch(), 201) : undefined));
    await upload(user);
    await user.click(await screen.findByRole("button", { name: "폐기" }));
    const dlg = await screen.findByRole("alertdialog");
    await user.click(within(dlg).getByRole("button", { name: "취소" }));
    expect(of("POST", /discard$/)).toHaveLength(0);
  });

  it("minimal column mapping sends column_map JSON", async () => {
    const { user, of } = setup((c) => (c.path === "/api/admin/imports" && c.method === "POST" ? json(clean(), 201) : undefined));
    await user.click(await screen.findByRole("button", { name: "열 이름 매핑 추가" }));
    await user.type(screen.getByLabelText("파일의 열 이름 1"), "지번코드");
    await user.selectOptions(screen.getByLabelText("시스템 열 1"), "pnu");
    await upload(user);
    await waitFor(() => expect(of("POST", /imports$/)).toHaveLength(1));
    expect(JSON.parse(String(of("POST", /imports$/)[0]!.form!.get("column_map")))).toEqual({ 지번코드: "pnu" });
  });

  it("DATA_ENTRY can upload but not approve", async () => {
    const { user } = setup((c) => (c.path === "/api/admin/imports" && c.method === "POST" ? json(clean(), 201) : undefined), "DATA_ENTRY");
    await upload(user);
    expect(await screen.findByRole("button", { name: "폐기" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "승인" })).toBeNull();
    expect(screen.getByText(/관리자만 승인/)).toBeInTheDocument();
  });

  it("READ_ONLY cannot upload", async () => {
    setup(() => undefined, "READ_ONLY");
    await screen.findByText(/업로드 권한이 없습니다/);
    expect(screen.queryByRole("button", { name: "미리보기 만들기" })).toBeNull();
  });
});
