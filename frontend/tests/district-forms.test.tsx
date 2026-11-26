import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BoundaryUpload } from "@/components/admin/BoundaryUpload";
import { DistrictForm } from "@/components/admin/DistrictForm";
import { setCsrfToken } from "@/lib/api";
import { json, stubFetch } from "./admin-mock";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));

beforeEach(() => setCsrfToken(null));
afterEach(() => vi.unstubAllGlobals());

const geo = () => new File([JSON.stringify({ type: "Feature", geometry: { type: "Polygon", coordinates: [] }, properties: {} })], "b.geojson");

async function fillBoundary(user: ReturnType<typeof userEvent.setup>) {
  await user.upload(screen.getByLabelText("경계 파일 (GeoJSON)"), geo());
  await user.type(screen.getByLabelText("출처 문서"), "테스트 문서");
  await user.type(screen.getByLabelText("버전 이름"), "v1");
}

describe("BoundaryUpload", () => {
  it("sends the declared CRS with the parsed GeoJSON and explains the axis-order rule", async () => {
    const api = stubFetch("ADMIN", (c) => (c.path === "/api/admin/gis/boundary" ? json({ id: "b" }, 201) : undefined));
    const onDone = vi.fn();
    const user = userEvent.setup({ pointerEventsCheck: 0, applyAccept: false });
    render(<BoundaryUpload districtId="d1" onDone={onDone} onCancel={() => {}} />);
    expect(screen.getByText(/5186·5174·5181은 북쪽\(Y\) 좌표가 먼저/)).toBeInTheDocument();
    expect(screen.getByText(/동부 지역 파일은 5179 또는 4326/)).toBeInTheDocument();
    await fillBoundary(user);
    await user.selectOptions(screen.getByLabelText("좌표계 (CRS)"), "5179");
    await user.click(screen.getByRole("button", { name: "경계 저장" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    const body = api.of("POST", /gis\/boundary$/)[0]!.body!;
    expect(body).toMatchObject({ district_id: "d1", declared_epsg: 5179, source_doc: "테스트 문서", version: "v1" });
    expect(body.geojson).toMatchObject({ type: "Feature" });
  });

  it.each([
    ["coordinates_out_of_range", "대한민국 범위를 벗어났습니다"],
    ["axis_order_suspected", "축 순서"],
    ["invalid_geometry", "도형이 올바르지 않습니다"],
  ])("maps the backend code %s to Korean", async (code, text) => {
    stubFetch("ADMIN", (c) => (c.path === "/api/admin/gis/boundary" ? json({ detail: { code } }, 422) : undefined));
    const user = userEvent.setup({ pointerEventsCheck: 0, applyAccept: false });
    render(<BoundaryUpload districtId="d1" onDone={() => {}} onCancel={() => {}} />);
    await fillBoundary(user);
    await user.click(screen.getByRole("button", { name: "경계 저장" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
  });
});

describe("DistrictForm", () => {
  it("never prefills notice texts and sends what the operator typed (null when empty)", async () => {
    const api = stubFetch("ADMIN", (c) => (c.path === "/api/admin/districts" && c.method === "POST" ? json({ id: "d" }, 201) : undefined));
    const onSaved = vi.fn();
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    render(<DistrictForm onSaved={onSaved} onCancel={() => {}} />);
    expect(screen.getByLabelText("지정 고시")).toHaveValue("");
    expect(screen.getByLabelText("변경 고시")).toHaveValue("");
    await user.type(screen.getByLabelText("구역 이름"), "시험 구역");
    await user.type(screen.getByLabelText("지정 고시"), "직접 입력한 고시");
    await user.click(screen.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(api.of("POST", /districts$/)[0]!.body).toEqual({ name: "시험 구역", designation_notice: "직접 입력한 고시", change_notice: null });
  });
});
