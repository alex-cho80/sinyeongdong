import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DistrictSyncReport } from "@/components/admin/DistrictSyncReport";
import { PublicDataView } from "@/components/admin/PublicDataView";
import { setCsrfToken } from "@/lib/api";
import { describeProviderError, validateDomain } from "@/lib/connections";

// follow-up: V-World error shapes (backend land_register._classify / common.response_diagnostic)
describe("describeProviderError (V-World)", () => {
  it("a domain mismatch says the registered domain differs", () => {
    expect(describeProviderError("AdapterError: domain_mismatch:INVALID_DOMAIN: x (localhost)")).toMatch(/^V-World에 등록한 도메인과 달라요/);
  });
  it("INCORRECT_KEY keeps the key guidance and also points at the domain", () => {
    const t = describeProviderError("FatalAdapterError: auth_failed:INCORRECT_KEY: 인증키 정보가 올바르지 않습니다.");
    expect(t).toContain("인증키가 거부되었습니다");
    expect(t).toContain("도메인");
  });
  it("an unrecognised response asks to pass on the diagnostic, not a security message", () => {
    const t = describeProviderError("AdapterError: unrecognized_response: http=200 keys=[ladfrlVOList] ladfrlVOList=[error,message] domain='localhost'");
    expect(t).toContain("응답을 해석하지 못했습니다");
    expect(t).not.toContain("보안 정책");
  });
  it("quota stays the quota message", () => {
    expect(describeProviderError("FatalAdapterError: quota_exceeded:OVER_REQUEST_LIMIT: x")).toContain("일일 호출 한도");
  });
});
import { json, stubFetch, type Call } from "./admin-mock";

// V-World development keys are registered with service URL `localhost`: the bare name is the only
// single-label exception (mirrors backend admin_connections._HOSTNAME).
describe("validateDomain", () => {
  it.each(["localhost", "LOCALHOST", " localhost ", "consent.example.org", ""])("accepts %j", (v) => {
    expect(validateDomain(v)).toBeNull();
  });
  it.each(["localhost:3000", "http://localhost", "https://localhost/", "localhost/x", "user@localhost", "local", "intranet", "localhost.", "xlocalhost", "localhostx"])(
    "rejects %j with the same message",
    (v) => {
      expect(validateDomain(v)).toBe("도메인은 호스트 이름만 입력하세요 (예: example.org). http://, 경로, 포트는 넣을 수 없습니다.");
    },
  );
});

const toastMock = vi.hoisted(() => ({ error: vi.fn(), success: vi.fn(), message: vi.fn() }));
vi.mock("sonner", () => ({ toast: toastMock, Toaster: () => null }));

const KEY = "TEST-KEY-1234567890";

const TEMPLATES = [
  {
    service_kind: "ADDRESS",
    display_name: "도로명주소 검색 API (행정안전부 주소기반산업지원서비스)",
    official_spec_url: "https://business.juso.go.kr/",
    application_url: "https://business.juso.go.kr/",
    suggested_endpoint: "https://business.juso.go.kr/addrlink/addrLinkApi.do",
    notes: "n",
    extra_params_keys: [],
  },
  {
    service_kind: "BUILDING_REGISTER",
    display_name: "건축HUB 건축물대장정보",
    official_spec_url: "https://www.data.go.kr/data/15134735/openapi.do",
    application_url: "https://www.data.go.kr/data/15134735/openapi.do",
    suggested_endpoint: "https://apis.data.go.kr/1613000/BldRgstHubService",
    notes: "n",
    extra_params_keys: [],
  },
  {
    service_kind: "LAND_REGISTER",
    display_name: "V-World 토지임야목록조회",
    official_spec_url: "https://www.vworld.kr/x",
    application_url: "https://www.data.go.kr/data/15123884/openapi.do",
    suggested_endpoint: "https://api.vworld.kr/ned/data/ladfrlList",
    notes: "n",
    extra_params_keys: ["domain"],
  },
];

type Rec = Record<string, unknown>;
const conn = (kind: string, over: Rec = {}): Rec => ({
  id: `c-${kind}`,
  service_kind: kind,
  provider: kind.toLowerCase(),
  service_name: `${kind} 서비스`,
  dataset_ref: null,
  endpoint: kind === "MOCK" ? "mock://local" : "https://apis.example.org/svc",
  key_masked: kind === "MOCK" ? null : "****abcd",
  has_key: kind !== "MOCK",
  extra_params: {},
  status: "OK",
  last_test_at: "2026-11-26T01:00:00Z",
  last_test_ok: true,
  last_test_message: "ok",
  enabled: true,
  created_at: "2026-11-26T00:00:00Z",
  updated_at: "2026-11-26T00:00:00Z",
  ...over,
});

/** Mirrors admin_dashboard._conn_status for connections whose only event is the last test. */
function dashFor(list: Rec[]): Rec[] {
  const kinds = ["ADDRESS", "BUILDING_REGISTER", "LAND_REGISTER"];
  for (const c of list) if (!kinds.includes(String(c.service_kind))) kinds.push(String(c.service_kind));
  return kinds.map((k) => {
    const c = list.find((x) => x.service_kind === k);
    const keyed = !!c && (c.has_key || k === "MOCK");
    const status = c && keyed && c.enabled && c.last_test_ok !== null ? (c.last_test_ok ? "CONNECTED" : "ERROR") : "NOT_CONFIGURED";
    return { service_kind: k, status, last_sync_at: null, last_error: status === "ERROR" ? "auth_failed:401" : null };
  });
}

interface Opts {
  role?: string;
  connections?: Rec[];
  districts?: Rec[];
  gis?: Rec;
  /** per-kind rows of GET /api/admin/dashboard; computed from `connections` like the backend when omitted */
  dashboard?: Rec[];
  extra?: (c: Call) => Response | Promise<Response> | undefined;
}

function setup(opts: Opts = {}) {
  const state = { connections: opts.connections ?? [] };
  const api = stubFetch(opts.role ?? "SUPER_ADMIN", (c) => {
    const r = opts.extra?.(c);
    if (r) return r;
    if (c.path === "/api/admin/connections/templates") return json(TEMPLATES);
    if (c.path === "/api/admin/connections" && c.method === "GET") return json(state.connections);
    if (c.path === "/api/admin/connections" && c.method === "POST") {
      const b = c.body!;
      const created = conn(String(b.service_kind), {
        id: "new-1",
        service_name: b.service_name,
        endpoint: b.endpoint ?? "mock://local",
        has_key: !!b.api_key,
        key_masked: b.api_key ? "****7890" : null,
        extra_params: b.extra_params ?? {},
        enabled: !!b.enabled,
        status: "UNTESTED",
        last_test_ok: null,
        last_test_at: null,
      });
      state.connections = [...state.connections, created];
      return json(created, 201);
    }
    if (c.path === "/api/admin/dashboard") return json({ connections: opts.dashboard ?? dashFor(state.connections) });
    if (c.path === "/api/admin/districts") return json(opts.districts ?? []);
    if (c.path === "/api/admin/gis/status")
      return json(opts.gis ?? { boundary: "UNAVAILABLE", boundary_version: null, parcels_with_geometry: 0, official_parcels: 0, spatial_matched: 0 });
    return undefined;
  });
  return { ...api, state };
}

function renderView() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
  const user = userEvent.setup({ pointerEventsCheck: 0 });
  render(
    <QueryClientProvider client={qc}>
      <PublicDataView />
    </QueryClientProvider>,
  );
  return { qc, user };
}

const tile = async (name: RegExp) => within(await screen.findByRole("region", { name }));

beforeEach(() => {
  setCsrfToken(null);
  Object.values(toastMock).forEach((m) => m.mockClear());
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("connection editor: key handling", () => {
  it("key input is type=password, autocomplete off, and is cleared after a successful save", async () => {
    const { of } = setup();
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));

    const input = t.getByLabelText("인증키");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "new-password");
    expect(input).toHaveAttribute("spellcheck", "false");

    await user.click(t.getByRole("button", { name: /제안 주소 사용/ }));
    await user.type(t.getByLabelText("서비스 이름"), "주소 검색");
    await user.click(input);
    await user.paste(KEY);
    await user.click(t.getByRole("button", { name: "저장" }));

    await waitFor(() => expect(of("POST", /\/api\/admin\/connections$/)).toHaveLength(1));
    const sent = of("POST", /\/api\/admin\/connections$/)[0]!.body!;
    expect(sent).toMatchObject({ service_kind: "ADDRESS", api_key: KEY, endpoint: "https://business.juso.go.kr/addrlink/addrLinkApi.do" });

    // saved -> the editor closes and only the masked key is shown
    await waitFor(() => expect(t.getByText("****7890")).toBeInTheDocument());
    expect(t.getByText("키 저장됨")).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(KEY);
    expect(screen.queryByLabelText("인증키")).toBeNull();

    // a replacement field opens EMPTY
    await user.click(t.getByRole("button", { name: "연결 설정" }));
    await user.click(t.getByRole("button", { name: "키 교체" }));
    expect(t.getByLabelText("인증키")).toHaveValue("");
  });

  it("a saved key is never rendered back: only the masked value", async () => {
    setup({ connections: [conn("ADDRESS")] });
    const { user } = renderView();
    const t = await tile(/주소 API/);
    expect(await t.findByText("****abcd")).toBeInTheDocument();
    expect(t.getByText("키 저장됨")).toBeInTheDocument();
    await user.click(t.getByRole("button", { name: "연결 설정" }));
    // no key input until the owner asks to replace the key
    expect(t.queryByLabelText("인증키")).toBeNull();
    await user.click(t.getByRole("button", { name: "키 교체" }));
    expect(t.getByLabelText("인증키")).toHaveValue("");
  });

  it("the key never reaches console, storage, query/mutation cache or toasts (success and failure)", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((m) => vi.spyOn(console, m).mockImplementation(() => {}));
    let fail = true;
    const { of } = setup({
      extra: (c) => {
        if (c.method === "POST" && c.path === "/api/admin/connections" && fail) return json({ detail: "invalid_endpoint" }, 422);
        return undefined;
      },
    });
    const { user, qc } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));
    await user.click(t.getByRole("button", { name: /제안 주소 사용/ }));
    await user.type(t.getByLabelText("서비스 이름"), "주소 검색");
    await user.click(t.getByLabelText("인증키"));
    await user.paste(KEY);
    await user.click(t.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(t.getByRole("alert")).toBeInTheDocument());
    expect(t.getByRole("alert").textContent).not.toContain(KEY);

    fail = false;
    await user.click(t.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(of("POST", /connections$/)).toHaveLength(2));
    await waitFor(() => expect(t.getByText("****7890")).toBeInTheDocument());

    const everything = JSON.stringify([
      spies.map((s) => s.mock.calls),
      Object.entries(localStorage),
      Object.entries(sessionStorage),
      qc.getQueryCache().getAll().map((q) => q.queryKey),
      qc.getMutationCache().getAll().map((m) => [m.options.mutationKey, m.state.variables]),
      Object.values(toastMock).map((m) => m.mock.calls),
      document.body.innerHTML,
    ]);
    expect(everything).not.toContain(KEY);
    expect(of("POST", /connections$/)[1]!.url).not.toContain(KEY); // never in a URL
  });

  it("show/hide only toggles what was typed in this session", async () => {
    setup();
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));
    await user.click(t.getByLabelText("인증키"));
    await user.paste(KEY);
    await user.click(t.getByRole("button", { name: "인증키 표시" }));
    expect(t.getByLabelText("인증키")).toHaveAttribute("type", "text");
    await user.click(t.getByRole("button", { name: "인증키 숨기기" }));
    expect(t.getByLabelText("인증키")).toHaveAttribute("type", "password");
  });
});

describe("connection editor: roles and validation", () => {
  it("ADMIN sees no key or endpoint inputs but sees test and sync", async () => {
    setup({ role: "ADMIN", connections: [conn("ADDRESS"), conn("MOCK", { service_name: "시험" })] });
    renderView();
    const t = await tile(/주소 API/);
    expect(await t.findByRole("button", { name: "연결 테스트" })).toBeInTheDocument();
    expect(t.queryByRole("button", { name: "연결 설정" })).toBeNull();
    expect(t.queryByLabelText("인증키")).toBeNull();
    expect(t.queryByLabelText(/엔드포인트/)).toBeNull();
    expect(t.getByText("https://apis.example.org/svc")).toBeInTheDocument(); // read-only text
    const mock = await tile(/시험용\(MOCK\)/);
    expect(await mock.findByRole("button", { name: "데이터 동기화" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "시험용(MOCK) 연결 추가" })).toBeNull();
  });

  it("READ_ONLY sees status only", async () => {
    setup({ role: "READ_ONLY", connections: [conn("ADDRESS")] });
    renderView();
    const t = await tile(/주소 API/);
    expect(await t.findByTestId("status-ADDRESS")).toHaveTextContent("연결됨");
    expect(t.queryByRole("button", { name: "연결 테스트" })).toBeNull();
    expect(t.queryByRole("button", { name: "연결 설정" })).toBeNull();
  });

  it("changing the endpoint without a new key shows the guidance and does not send", async () => {
    const { of } = setup({ connections: [conn("ADDRESS")] });
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));
    const ep = t.getByLabelText(/엔드포인트/);
    await user.clear(ep);
    await user.type(ep, "https://other.example.org/api");
    expect(t.getByText(/키 유출 방지를 위해 접속 주소를 바꾸면 인증키를 다시 입력해야 합니다/)).toBeInTheDocument();
    await user.click(t.getByRole("button", { name: "저장" }));
    expect(await t.findByRole("alert")).toHaveTextContent("인증키를 다시 입력해야 합니다");
    expect(of("PUT", /connections\/c-ADDRESS$/)).toHaveLength(0);

    await user.click(t.getByLabelText("인증키"));
    await user.paste(KEY);
    await user.click(t.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(of("PUT", /connections\/c-ADDRESS$/)).toHaveLength(1));
    expect(of("PUT", /connections\/c-ADDRESS$/)[0]!.body).toMatchObject({ endpoint: "https://other.example.org/api", api_key: KEY });
  });

  it("a PUT without endpoint change omits the key", async () => {
    const { of } = setup({ connections: [conn("ADDRESS")] });
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));
    const name = t.getByLabelText("서비스 이름");
    await user.clear(name);
    await user.type(name, "새 이름");
    await user.click(t.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(of("PUT", /connections\/c-ADDRESS$/)).toHaveLength(1));
    expect(of("PUT", /connections\/c-ADDRESS$/)[0]!.body).not.toHaveProperty("api_key");
  });

  it("endpoint must be https without query string (client validation, nothing sent)", async () => {
    const { of } = setup();
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));
    await user.type(t.getByLabelText("서비스 이름"), "x");
    await user.click(t.getByLabelText("인증키"));
    await user.paste(KEY);
    await user.type(t.getByLabelText(/엔드포인트/), "http://example.org/a");
    await user.click(t.getByRole("button", { name: "저장" }));
    expect(await t.findByRole("alert")).toHaveTextContent("https://");
    const ep = t.getByLabelText(/엔드포인트/);
    await user.clear(ep);
    await user.type(ep, "https://example.org/a?serviceKey=abc");
    await user.click(t.getByRole("button", { name: "저장" }));
    expect(await t.findByRole("alert")).toHaveTextContent("물음표");
    expect(of("POST", /connections$/)).toHaveLength(0);
  });

  it("the domain field exists only for LAND_REGISTER and is sent as extra_params", async () => {
    const { of } = setup();
    const { user } = renderView();
    const addr = await tile(/주소 API/);
    await user.click(await addr.findByRole("button", { name: "연결 설정" }));
    expect(addr.queryByLabelText(/도메인/)).toBeNull();

    const land = await tile(/토지대장/);
    await user.click(await land.findByRole("button", { name: "연결 설정" }));
    await user.type(land.getByLabelText("서비스 이름"), "토지");
    await user.click(land.getByRole("button", { name: /제안 주소 사용/ }));
    await user.click(land.getByLabelText("인증키"));
    await user.paste(KEY);
    await user.type(land.getByLabelText(/도메인/), "http://bad");
    await user.click(land.getByRole("button", { name: "저장" }));
    expect(await land.findByRole("alert")).toHaveTextContent("도메인");
    expect(of("POST", /connections$/)).toHaveLength(0);

    const dom = land.getByLabelText(/도메인/);
    await user.clear(dom);
    await user.type(dom, "example.org");
    await user.click(land.getByRole("button", { name: "저장" }));
    await waitFor(() => expect(of("POST", /connections$/)).toHaveLength(1));
    expect(of("POST", /connections$/)[0]!.body).toMatchObject({ service_kind: "LAND_REGISTER", extra_params: { domain: "example.org" } });
  });
});

describe("tile status uses the dashboard rule (latest of test or sync)", () => {
  it("test OK, then a failed sync -> the tile says 오류 with the scrubbed reason, like the dashboard", async () => {
    setup({
      connections: [conn("ADDRESS", { status: "OK", last_test_ok: true })],
      dashboard: [
        { service_kind: "ADDRESS", status: "ERROR", last_sync_at: "2026-11-26T02:00:00Z", last_error: "auth_failed:E0014 key expired" },
        { service_kind: "BUILDING_REGISTER", status: "NOT_CONFIGURED", last_sync_at: null, last_error: null },
        { service_kind: "LAND_REGISTER", status: "NOT_CONFIGURED", last_sync_at: null, last_error: null },
      ],
    });
    renderView();
    const t = await tile(/주소 API/);
    await waitFor(() => expect(t.getByTestId("status-ADDRESS")).toHaveTextContent("오류"));
    expect(t.getByText(/개발용 승인키가 만료되었습니다/)).toBeInTheDocument();
  });

  it("no key -> 미연결; disabled -> not 연결됨", async () => {
    setup({ connections: [conn("ADDRESS", { has_key: false, key_masked: null }), conn("BUILDING_REGISTER", { enabled: false })] });
    renderView();
    await waitFor(() => expect(screen.getByTestId("status-ADDRESS")).toHaveTextContent("미연결"));
    expect(screen.getByTestId("status-BUILDING_REGISTER")).not.toHaveTextContent("연결됨");
    expect(screen.getByTestId("status-BUILDING_REGISTER")).toHaveTextContent("미연결");
  });
});

describe("password-manager hints and stale key state", () => {
  it("key input carries the password-manager opt-out attributes", async () => {
    setup();
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));
    const input = t.getByLabelText("인증키", { exact: true });
    expect(input).toHaveAttribute("data-1p-ignore");
    expect(input).toHaveAttribute("data-lpignore", "true");
    expect(input).toHaveAttribute("data-bwignore");
    expect(input).toHaveAttribute("data-form-type", "other");
  });

  it("typed key and show state are wiped when the key field is hidden again", async () => {
    setup({ connections: [conn("ADDRESS")] });
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 설정" }));
    const ep = t.getByLabelText(/엔드포인트/);
    await user.type(ep, "x"); // endpoint changed -> key field appears
    await user.click(t.getByLabelText("인증키", { exact: true }));
    await user.paste(KEY);
    await user.click(t.getByRole("button", { name: "인증키 표시" }));
    await user.type(ep, "{Backspace}"); // back to the stored endpoint -> key field disappears
    expect(t.queryByLabelText("인증키", { exact: true })).toBeNull();
    expect(document.body.textContent).not.toContain(KEY);
    await user.type(ep, "x");
    const again = t.getByLabelText("인증키", { exact: true });
    expect(again).toHaveValue("");
    expect(again).toHaveAttribute("type", "password");
  });
});

describe("tiles, links, test, logs, mock", () => {
  it("official links open in a new tab with rel noopener noreferrer", async () => {
    setup();
    renderView();
    const t = await tile(/주소 API/);
    const link = await t.findByRole("link", { name: /공식/ });
    expect(link).toHaveAttribute("href", "https://business.juso.go.kr/");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link.getAttribute("rel")).toContain("noopener");
    expect(link.getAttribute("rel")).toContain("noreferrer");
  });

  it("each tile shows its scope note and status badge (text, not colour only)", async () => {
    setup({ connections: [conn("BUILDING_REGISTER", { status: "FAILED", last_test_ok: false })] });
    renderView();
    expect(await screen.findByText("주소 검색만으로 구역 경계나 세대수를 확정할 수 없습니다.")).toBeInTheDocument();
    expect(screen.getByText(/'빌라'라는 이름만으로 다세대·연립을 결정하지 않습니다/)).toBeInTheDocument();
    expect(screen.getByText("토지 속성(지목·면적)만 조회하며 소유자 정보는 수집하지 않습니다.")).toBeInTheDocument();
    expect(await screen.findByTestId("status-ADDRESS")).toHaveTextContent("미연결");
    await waitFor(() => expect(screen.getByTestId("status-BUILDING_REGISTER")).toHaveTextContent("오류"));
    expect(screen.getByTestId("status-BOUNDARY")).toHaveTextContent("미확보");
  });

  it("connection test maps backend codes to Korean guidance", async () => {
    let answer: Response = json({ ok: false, message: "FatalAdapterError: auth_failed:401 INCORRECT_KEY", latency_ms: 12 });
    setup({ connections: [conn("ADDRESS")], extra: (c) => (c.path.endsWith("/test") ? answer.clone() : undefined) });
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 테스트" }));
    const out = await t.findByTestId("test-result");
    expect(out).toHaveAttribute("aria-live", "polite");
    expect(out).toHaveTextContent("인증키가 거부되었습니다. 키와 활용 신청 승인 상태를 확인하세요");

    answer = json({ ok: false, message: "FatalAdapterError: quota_exceeded:429", latency_ms: 3 });
    await user.click(t.getByRole("button", { name: "연결 테스트" }));
    await waitFor(() => expect(t.getByTestId("test-result")).toHaveTextContent("일일 호출 한도"));

    answer = json({ detail: "stored_key_unreadable" }, 422);
    await user.click(t.getByRole("button", { name: "연결 테스트" }));
    await waitFor(() => expect(t.getByTestId("test-result")).toHaveTextContent("저장된 인증키를 읽을 수 없습니다"));

    answer = json({ detail: "no_adapter_for_service_kind" }, 422);
    await user.click(t.getByRole("button", { name: "연결 테스트" }));
    await waitFor(() => expect(t.getByTestId("test-result")).toHaveTextContent("이 서비스 종류"));

    answer = json({ ok: true, message: "ok: address search answered (1 item)", latency_ms: 120 });
    await user.click(t.getByRole("button", { name: "연결 테스트" }));
    await waitFor(() => expect(t.getByTestId("test-result")).toHaveTextContent("연결에 성공했습니다"));
    expect(t.getByTestId("test-result")).toHaveTextContent("120ms");
  });

  it("scrubs URL query strings that slip into a test message", async () => {
    setup({
      connections: [conn("ADDRESS")],
      extra: (c) => (c.path.endsWith("/test") ? json({ ok: false, message: "HttpError: GET https://x.example.org/a?serviceKey=SECRETVALUE failed", latency_ms: 1 }) : undefined),
    });
    const { user } = renderView();
    const t = await tile(/주소 API/);
    await user.click(await t.findByRole("button", { name: "연결 테스트" }));
    await t.findByTestId("test-result");
    expect(document.body.textContent).not.toContain("SECRETVALUE");
  });

  it("sync log table shows ok/fetched/error/diff counts with expandable samples", async () => {
    setup({
      connections: [conn("MOCK", { service_name: "시험" })],
      extra: (c) =>
        c.path.endsWith("/logs")
          ? json([
              {
                id: "l1",
                connection_id: "c-MOCK",
                started_at: "2026-11-26T01:00:00Z",
                finished_at: "2026-11-26T01:00:05Z",
                ok: true,
                fetched: 7,
                error: null,
                diff: { created: 3, updated: 2, unchanged: 1, conflicts: 1, samples: [{ kind: "parcels", key: "1111", change: "created", fields: ["jimok"] }] },
              },
              { id: "l2", connection_id: "c-MOCK", started_at: "2026-11-25T01:00:00Z", finished_at: null, ok: false, fetched: 0, error: "Timeout", diff: null },
            ])
          : undefined,
    });
    const { user } = renderView();
    const t = await tile(/시험용\(MOCK\)/);
    await user.click(await t.findByRole("button", { name: "로그" }));
    const table = await t.findByRole("table", { name: "동기화 로그" });
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).toHaveTextContent("성공");
    expect(rows[1]).toHaveTextContent("7");
    expect(rows[2]).toHaveTextContent("실패");
    expect(rows[2]).toHaveTextContent("Timeout");
    await user.click(within(rows[1]!).getByRole("button", { name: "변경 샘플 보기" }));
    expect(await t.findByText(/parcels.*1111/)).toBeInTheDocument();
  });

  it("MOCK: SUPER_ADMIN adds a mock connection, which is labelled 가상 데이터", async () => {
    const { of } = setup({ connections: [] });
    const { user } = renderView();
    await user.click(await screen.findByRole("button", { name: "시험용(MOCK) 연결 추가" }));
    await waitFor(() => expect(of("POST", /connections$/)).toHaveLength(1));
    expect(of("POST", /connections$/)[0]!.body).toMatchObject({ service_kind: "MOCK" });
    expect(of("POST", /connections$/)[0]!.body).not.toHaveProperty("api_key");
    const t = await tile(/시험용\(MOCK\)/);
    expect(await t.findByText("가상 데이터")).toBeInTheDocument();
    expect(t.getByText(/주민 화면에는 '시험 데이터'로 표시/)).toBeInTheDocument();
  });

  it("connection sync shows the diff summary; enable toggle sends PATCH", async () => {
    const { of } = setup({
      connections: [conn("MOCK", { service_name: "시험" })],
      extra: (c) => {
        if (c.path.endsWith("/sync"))
          return json({ id: "l", connection_id: "c-MOCK", started_at: "x", finished_at: "y", ok: true, fetched: 9, error: null, diff: { created: 4, updated: 1, unchanged: 2, conflicts: 0, samples: [] } });
        if (c.path.endsWith("/enabled")) return json(conn("MOCK", { enabled: false }));
        return undefined;
      },
    });
    const { user } = renderView();
    const t = await tile(/시험용\(MOCK\)/);
    await user.click(await t.findByRole("button", { name: "데이터 동기화" }));
    const out = await t.findByTestId("sync-result");
    expect(out).toHaveTextContent("신규 4");
    expect(out).toHaveTextContent("수정 1");
    expect(out).toHaveTextContent("변경 없음 2");
    await user.click(t.getByRole("button", { name: "사용 중지" }));
    await waitFor(() => expect(of("PATCH", /enabled$/)).toHaveLength(1));
    expect(of("PATCH", /enabled$/)[0]!.body).toEqual({ enabled: false });
  });
});

describe("district sync (05)", () => {
  const D = { id: "d1", name: "테스트 구역", designation_notice: null, change_notice: null, boundary_status: "UNAVAILABLE" };
  const ready = () => [conn("ADDRESS"), conn("BUILDING_REGISTER"), conn("LAND_REGISTER")];
  const gisWith = (n: number) => ({ boundary: "UNAVAILABLE", boundary_version: null, parcels_with_geometry: 0, official_parcels: n, spatial_matched: 0 });
  const syncBtn = () => screen.findByRole("button", { name: "편입 필지 기준 동기화 실행" });

  it("is disabled with a reason until a district, official parcels and connections exist", async () => {
    setup({ connections: [] });
    renderView();
    expect(await syncBtn()).toBeDisabled();
    expect(await screen.findByText(/구역 정보를 먼저 입력/)).toBeInTheDocument();
    expect(screen.getByText(/구역 필지는 공식 편입 필지 목록만 기준으로 합니다 — 주소·반경 검색으로 추가하지 않습니다/)).toBeInTheDocument();
  });

  it("disabled while no official parcels are imported", async () => {
    setup({ connections: ready(), districts: [D], gis: gisWith(0) });
    renderView();
    expect(await syncBtn()).toBeDisabled();
    expect(await screen.findByText(/공식 편입 필지 목록을 먼저 가져오세요/)).toBeInTheDocument();
  });

  it("disabled while a needed connection is missing, naming it", async () => {
    setup({ connections: [conn("ADDRESS"), conn("BUILDING_REGISTER")], districts: [D], gis: gisWith(5) });
    renderView();
    expect(await syncBtn()).toBeDisabled();
    expect(await screen.findByText(/토지대장 연결이 필요합니다/)).toBeInTheDocument();
  });

  it("warns (without blocking) when a required connection's last test failed", async () => {
    setup({ connections: [conn("ADDRESS"), conn("BUILDING_REGISTER", { status: "FAILED", last_test_ok: false }), conn("LAND_REGISTER")], districts: [D], gis: gisWith(5) });
    renderView();
    expect(await screen.findByText(/연결 테스트가 실패한 연결이 있습니다/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "편입 필지 기준 동기화 실행" })).toBeEnabled());
  });

  it("enabled when ready; runs POST sync-district and renders the report", async () => {
    const { of } = setup({
      connections: ready(),
      districts: [D],
      gis: gisWith(5),
      extra: (c) =>
        c.path === "/api/admin/connections/sync-district/d1"
          ? json({ district_id: "d1", status: "ok", targets: 5, processed: 5, missing_connection: [], disabled_connections: [], connection_errors: {}, stopped_early: false, truncated: [], no_building: [], unmatched: [], errors: [], diff: { created: 2, updated: 1, unchanged: 0, conflicts: 0 }, recalculated: true })
          : undefined,
    });
    const { user } = renderView();
    const btn = await syncBtn();
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    await waitFor(() => expect(of("POST", /sync-district\/d1$/)).toHaveLength(1));
    expect(await screen.findByTestId("sync-report")).toHaveTextContent("신규 2");
  });

  it("(A) 건물명 채우기 re-runs only the name step and shows its counts", async () => {
    const { of } = setup({
      connections: ready(),
      districts: [D],
      gis: gisWith(5),
      extra: (c) =>
        c.path === "/api/admin/connections/fill-building-names/d1"
          ? json({ district_id: "d1", status: "ok", targets: 5, processed: 5, missing_connection: [], disabled_connections: [], connection_errors: {}, stopped_early: false, truncated: [], no_building: [], unmatched: [], errors: [], diff: {}, recalculated: true, steps: ["names"], names: { filled: 3, filled_exact: 1, filled_lot: 2, ambiguous: 4, unmatched: 7 } })
          : undefined,
    });
    const { user } = renderView();
    const btn = await screen.findByRole("button", { name: "건물명 채우기 (주소 API)" });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    await waitFor(() => expect(of("POST", /fill-building-names\/d1$/)).toHaveLength(1));
    expect(of("POST", /sync-district/)).toHaveLength(0);
    expect(await screen.findByTestId("sync-report")).toHaveTextContent("건물명 채움 3");
    expect(screen.getByTestId("sync-report")).toHaveTextContent("필지 기준 추정 2");
  });

  it("I8: a long sync shows 진행 중 with the maximum time and survives leaving the page", async () => {
    let release!: (r: Response) => void;
    const held = new Promise<Response>((r) => (release = r));
    const { of } = setup({
      connections: ready(),
      districts: [D],
      gis: gisWith(5),
      extra: (c) => (c.path === "/api/admin/connections/sync-district/d1" ? held : undefined),
    });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 30_000 } } });
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const first = render(<QueryClientProvider client={qc}><PublicDataView /></QueryClientProvider>);
    const btn = await syncBtn();
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    const busy = await screen.findByRole("button", { name: /동기화 진행 중… 최대 30분 소요/ });
    expect(busy).toBeDisabled();
    first.unmount(); // navigate away; the app-level QueryClient keeps the running mutation

    render(<QueryClientProvider client={qc}><PublicDataView /></QueryClientProvider>);
    expect(await screen.findByRole("button", { name: /동기화 진행 중… 최대 30분 소요/ })).toBeDisabled();
    expect(screen.getByText(/다른 화면으로 이동해도 동기화는 계속되며/)).toBeInTheDocument();
    release(json({ district_id: "d1", status: "ok", targets: 5, processed: 5, missing_connection: [], disabled_connections: [], connection_errors: {}, stopped_early: false, truncated: [], no_building: [], unmatched: [], errors: [], diff: { created: 1, updated: 0, unchanged: 4, conflicts: 0 }, recalculated: true }));
    expect(await screen.findByTestId("sync-report")).toHaveTextContent("신규 1");
    expect(of("POST", /sync-district\/d1$/)).toHaveLength(1); // never re-sent
  });
});

describe("DistrictSyncReport", () => {
  const base = {
    district_id: "d1",
    status: "ok",
    targets: 10,
    processed: 10,
    missing_connection: [] as string[],
    disabled_connections: [] as string[],
    connection_errors: {} as Record<string, string>,
    stopped_early: false,
    truncated: [] as { pnu: string; step: string }[],
    no_building: [] as string[],
    unmatched: [] as { pnu: string; step: string; reason: string }[],
    errors: [] as { pnu: string | null; step: string; error: string }[],
    diff: { created: 3, updated: 2, unchanged: 4, conflicts: 1 } as Record<string, unknown>,
    recalculated: true,
  };

  it("renders every counter", () => {
    render(
      <DistrictSyncReport
        report={{
          ...base,
          status: "partial",
          no_building: ["1", "2"],
          unmatched: [
            { pnu: "a", step: "BUILDING_REGISTER", reason: "lookup_failed" },
            { pnu: "b", step: "BUILDING_REGISTER", reason: "no_exact_match" },
          ],
          truncated: [{ pnu: "t", step: "BUILDING_REGISTER" }],
        }}
      />,
    );
    const r = screen.getByTestId("sync-report");
    expect(r).toHaveTextContent("신규 3");
    expect(r).toHaveTextContent("수정 2");
    expect(r).toHaveTextContent("변경 없음 4");
    expect(r).toHaveTextContent("충돌 1");
    expect(r).toHaveTextContent("건물 없음(나대지) 2");
    expect(r).toHaveTextContent("조회 실패 1");
    expect(r).toHaveTextContent("잘림 1");
    expect(r).toHaveTextContent("대상 필지 10");
  });

  it("no_target_parcels", () => {
    render(<DistrictSyncReport report={{ ...base, status: "no_target_parcels", targets: 0, processed: 0, diff: {} }} />);
    expect(screen.getByTestId("sync-report")).toHaveTextContent("편입 필지가 없습니다");
  });

  it("missing_connection names the kinds in Korean", () => {
    render(<DistrictSyncReport report={{ ...base, missing_connection: ["ADDRESS", "LAND_REGISTER"] }} />);
    const r = screen.getByTestId("sync-report");
    expect(r).toHaveTextContent("누락된 연결");
    expect(r).toHaveTextContent("주소 API");
    expect(r).toHaveTextContent("토지대장");
  });

  it("stopped_early shows the reason from connection_errors", () => {
    render(<DistrictSyncReport report={{ ...base, stopped_early: true, connection_errors: { BUILDING_REGISTER: "auth_failed:401" } }} />);
    const r = screen.getByTestId("sync-report");
    expect(r).toHaveTextContent("조기 중단");
    expect(r).toHaveTextContent("인증키가 거부되었습니다");
  });

  it("truncated explains the page cap", () => {
    render(<DistrictSyncReport report={{ ...base, truncated: [{ pnu: "1", step: "BUILDING_REGISTER" }] }} />);
    expect(screen.getByTestId("sync-report")).toHaveTextContent(/잘림 1/);
  });
});
