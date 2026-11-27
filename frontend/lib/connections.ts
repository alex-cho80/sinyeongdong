/**
 * Types, Korean messages and read hooks for the public-data connections screen.
 *
 * SECURITY: API keys never pass through this module's hooks. The editor sends them with a plain
 * apiFetch call from local component state, so a key is never part of a query key, a mutation's
 * `variables` (kept by the mutation cache), a URL, storage, console output, a toast or an error text.
 */
import { useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch } from "./api";
import type { DashConnection } from "./dashboard";
import { errorMessage } from "./errors";

export type ServiceKind = "ADDRESS" | "BUILDING_REGISTER" | "LAND_REGISTER" | "MOCK";
export const REAL_KINDS = ["ADDRESS", "BUILDING_REGISTER", "LAND_REGISTER"] as const;
export type RealKind = (typeof REAL_KINDS)[number];

export const KIND_LABELS: Record<string, string> = {
  ADDRESS: "주소 API",
  BUILDING_REGISTER: "건축물대장 조회",
  LAND_REGISTER: "토지대장",
  MOCK: "시험용(MOCK)",
  CUSTOM: "사용자 정의",
  GITHUB_PAGES: "GitHub Pages 공개",
};

export const PROVIDER_FOR_KIND: Record<ServiceKind, string> = {
  ADDRESS: "juso",
  BUILDING_REGISTER: "bld_hub",
  LAND_REGISTER: "vworld",
  MOCK: "mock",
};

export interface Connection {
  id: string;
  service_kind: string;
  provider: string | null;
  service_name: string;
  dataset_ref: string | null;
  endpoint: string | null;
  /** "****abcd" - the only form of a stored key the server ever returns */
  key_masked: string | null;
  has_key: boolean;
  extra_params: Record<string, string>;
  status: string; // UNTESTED | OK | FAILED
  last_test_at: string | null;
  last_test_ok: boolean | null;
  last_test_message: string | null;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface Template {
  service_kind: string;
  display_name: string;
  official_spec_url: string;
  application_url: string;
  suggested_endpoint: string | null;
  notes: string;
  extra_params_keys: string[];
}

export interface TestResult {
  ok: boolean;
  message: string;
  latency_ms: number;
}

export interface SyncLog {
  id: string;
  connection_id: string;
  started_at: string;
  finished_at: string | null;
  ok: boolean | null;
  fetched: number;
  error: string | null;
  diff: (Record<string, unknown> & { samples?: { kind: string; key: string; change: string; fields?: string[] }[] }) | null;
}

export const CONNECTIONS_KEY = ["admin", "connections"] as const;
export const TEMPLATES_KEY = ["admin", "connection-templates"] as const;
export const logsKey = (id: string) => ["admin", "connection-logs", id] as const;

export const useConnections = () =>
  useQuery({ queryKey: CONNECTIONS_KEY, queryFn: () => apiFetch<Connection[]>("/api/admin/connections") });

export const useTemplates = () =>
  useQuery({
    queryKey: TEMPLATES_KEY,
    queryFn: () => apiFetch<Template[]>("/api/admin/connections/templates"),
    staleTime: 10 * 60_000,
  });

export const useSyncLogs = (id: string, enabled: boolean) =>
  useQuery({
    queryKey: logsKey(id),
    queryFn: () => apiFetch<SyncLog[]>(`/api/admin/connections/${id}/logs`),
    enabled,
    staleTime: 0,
  });

// ---- status ----------------------------------------------------------------------------------
export type TileStatus = "CONNECTED" | "NONE" | "ERROR";

export interface DerivedStatus {
  status: TileStatus;
  /** why a not-connected tile is not connected (shown next to the badge) */
  hint: string | null;
}

/**
 * Tile status = the dashboard's per-kind status (GET /api/admin/dashboard: the LATEST of the last
 * connection test and the last finished sync), so a tile never says 연결됨 while /admin says 오류.
 * The connection only supplies the explanatory hint.
 */
export function deriveStatus(c: Connection | undefined, dash: DashConnection | undefined): DerivedStatus {
  if (!c) return { status: "NONE", hint: "아직 연결 정보가 없습니다" };
  if (c.service_kind !== "MOCK" && !c.has_key) return { status: "NONE", hint: "인증키가 없습니다" };
  if (!dash) return { status: "NONE", hint: "상태를 확인하는 중입니다" };
  if (dash.status === "CONNECTED") return { status: "CONNECTED", hint: null };
  if (dash.status === "ERROR") return { status: "ERROR", hint: null };
  return { status: "NONE", hint: c.enabled ? "연결 테스트가 필요합니다" : "사용 중지됨" };
}

/** The connection that represents a kind on its tile: a usable, tested one first, newest first on ties. */
export function pickConnection(list: Connection[] | undefined, kind: string): Connection | undefined {
  const score = (c: Connection) => (c.enabled && c.has_key ? 2 : 0) + (c.status === "OK" ? 1 : 0);
  return (list ?? []).filter((c) => c.service_kind === kind).sort((a, b) => score(b) - score(a))[0];
}

// ---- messages --------------------------------------------------------------------------------
/** Backend `detail` codes of the connection/sync endpoints -> Korean guidance. */
const CODE_MESSAGES: Record<string, string> = {
  api_key_required: "인증키를 다시 입력해야 합니다. 새 인증키를 입력한 뒤 저장하세요.",
  invalid_endpoint: "엔드포인트가 올바르지 않습니다. https:// 로 시작하고 물음표(?) 이후 값이 없는 주소를 입력하세요.",
  invalid_extra_params: "도메인 값이 올바르지 않습니다. 호스트 이름만 입력하세요 (예: example.org).",
  invalid_field: "입력값을 확인해 주세요.",
  unsafe_endpoint: "이 엔드포인트는 보안 정책상 사용할 수 없습니다. 공인 https 주소인지 확인하세요.",
  connection_not_found: "연결 정보를 찾을 수 없습니다. 화면을 새로고침해 주세요.",
  connection_disabled: "사용 중지된 연결입니다. '사용 재개' 후 다시 시도하세요.",
  sync_in_progress: "다른 동기화가 진행 중입니다. 끝난 뒤 다시 시도하세요.",
  use_district_sync: "이 서비스는 필지별 조회라 개별 동기화를 지원하지 않습니다. 아래 '구역 전체 동기화'를 사용하세요.",
  no_adapter_for_service_kind: "이 서비스 종류는 아직 지원하지 않아 테스트나 동기화를 할 수 없습니다.",
  stored_key_unreadable: "저장된 인증키를 읽을 수 없습니다. 인증키를 다시 입력해 저장해 주세요.",
  district_not_found: "정비구역 정보를 찾을 수 없습니다. 화면을 새로고침해 주세요.",
};

/** The `detail` code of a failed call: a string detail, or `{code}` / `{message}` objects. */
export function detailCode(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null;
  const detail = (e.body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const d = detail as { code?: unknown; message?: unknown };
    if (typeof d.code === "string") return d.code;
    if (typeof d.message === "string") return d.message;
  }
  return null;
}

export function connectionErrorMessage(e: unknown): string {
  const code = detailCode(e);
  if (code && CODE_MESSAGES[code]) return CODE_MESSAGES[code]!;
  return errorMessage(e);
}

/** Provider failure text (as scrubbed by the backend) -> guidance. First match wins. */
const PROVIDER_RULES: { re: RegExp; text: string }[] = [
  { re: /quota_exceeded|OVER_REQUEST_LIMIT|LIMITED_NUMBER_OF_SERVICE_REQUESTS/i, text: "일일 호출 한도를 초과했습니다. 내일 다시 시도하거나 한도 증설을 신청하세요." },
  { re: /E0014/i, text: "개발용 승인키가 만료되었습니다. 운영 승인키를 발급받아 입력하세요." },
  {
    re: /domain_mismatch|INVALID_DOMAIN/i,
    text: "V-World에 등록한 도메인과 달라요. 연결 설정의 도메인(domain)을 인증키 발급 때 입력한 서비스 URL과 똑같이 맞추세요(예: localhost).",
  },
  {
    // official V-World table: INCORRECT_KEY also covers "발급 시 입력한 도메인이 다를 경우"
    re: /INCORRECT_KEY/i,
    text: "인증키가 거부되었습니다. 키와 활용 신청 승인 상태를 확인하세요. V-World는 인증키 발급 때 등록한 도메인과 다를 때도 이 오류를 보내므로 연결 설정의 도메인도 확인하세요.",
  },
  {
    re: /unrecognized_(response|error)|malformed_response/i,
    text: "제공 기관의 응답을 해석하지 못했습니다. 아래 상세 내용(응답 상태와 항목 이름만 담긴 진단 정보)을 개발팀에 전달하세요.",
  },
  { re: /auth_failed|E0001|INCORRECT_KEY|\b401\b|SERVICE_KEY_IS_NOT_REGISTERED/i, text: "인증키가 거부되었습니다. 키와 활용 신청 승인 상태를 확인하세요." },
  { re: /forbidden|\b403\b/i, text: "접근이 거부되었습니다. 활용 신청 승인 여부와 (V-World는) 등록한 도메인을 확인하세요." },
  { re: /timeout|timed out/i, text: "제공 기관 서버가 응답하지 않았습니다. 잠시 후 다시 시도하세요." },
  { re: /unresolvable_host|ConnectError|ConnectionError/i, text: "엔드포인트에 연결할 수 없습니다. 주소를 확인하세요." },
  { re: /unsafe|non_public_address|https_required|localhost/i, text: "이 엔드포인트는 보안 정책상 사용할 수 없습니다. 공인 https 주소인지 확인하세요." },
  { re: /spec_unverified/i, text: "이 서비스의 응답 규격이 아직 검증되지 않았습니다. 개발팀에 문의하세요." },
];

/** Defence in depth: the backend already scrubs, but never show a query string or key=value. */
export function scrubText(text: string): string {
  return text
    .replace(/(https?:\/\/[^\s?#]+)\?\S*/g, "$1?[redacted]")
    .replace(/\b(service_?key|confm_?key|api_?key|apikey|key|token|secret|authorization)\b\s*[=:]\s*\S+/gi, "$1=[redacted]");
}

export function describeProviderError(text: string | null | undefined): string {
  const t = text ?? "";
  for (const r of PROVIDER_RULES) if (r.re.test(t)) return r.text;
  return "요청이 실패했습니다. 아래 상세 내용을 확인하고 설정을 점검하세요.";
}

export interface TestOutcome {
  ok: boolean;
  headline: string;
  latencyMs: number | null;
  /** scrubbed provider message, shown as secondary detail only */
  detail: string | null;
}

export function describeTestResult(r: TestResult): TestOutcome {
  if (r.ok) return { ok: true, headline: "연결에 성공했습니다.", latencyMs: r.latency_ms, detail: null };
  return {
    ok: false,
    headline: describeProviderError(r.message),
    latencyMs: r.latency_ms,
    detail: r.message ? scrubText(r.message).slice(0, 300) : null,
  };
}

// ---- validation (mirrors backend admin_connections) ------------------------------------------
// a dotted hostname with an alphabetic TLD, or exactly `localhost` (V-World development keys are
// registered with service URL `localhost`); mirrors backend admin_connections._HOSTNAME
const HOSTNAME = /^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$/;
const isHostname = (v: string) => /^localhost$/i.test(v) || HOSTNAME.test(v);

export function validateEndpoint(raw: string): string | null {
  const v = raw.trim();
  if (!v) return "엔드포인트를 입력하세요.";
  if (!/^https:\/\//i.test(v)) return "https:// 로 시작하는 주소만 사용할 수 있습니다.";
  if (/[?#]/.test(v)) return "주소에 물음표(?)나 # 이후 값을 넣을 수 없습니다. 인증키는 '인증키' 칸에 입력하세요.";
  try {
    const u = new URL(v);
    if (u.username || u.password) return "주소에 사용자 정보(아이디:비밀번호@)를 넣을 수 없습니다.";
    if (!u.hostname) return "주소의 호스트 이름이 없습니다.";
  } catch {
    return "올바른 주소 형식이 아닙니다.";
  }
  return null;
}

export function validateDomain(raw: string): string | null {
  const v = raw.trim();
  if (!v) return null;
  return isHostname(v) ? null : "도메인은 호스트 이름만 입력하세요 (예: example.org). http://, 경로, 포트는 넣을 수 없습니다.";
}

// ---- district sync report ----------------------------------------------------------------------
export interface SyncReport {
  district_id: string;
  status: string; // ok | partial | no_target_parcels | deadline_exceeded
  targets: number;
  processed: number;
  missing_connection: string[];
  disabled_connections: string[];
  connection_errors: Record<string, string>;
  stopped_early: boolean;
  truncated: { pnu: string; step: string }[];
  no_building: string[];
  unmatched: { pnu: string; step: string; reason: string }[];
  errors: { pnu: string | null; step: string; error: string }[];
  diff: Record<string, unknown>;
  recalculated: boolean;
  /** run steps (land, buildings, units, address, names) */
  steps?: string[];
  /** 호 (전유부) of 집합 buildings */
  units?: { created: number; updated: number; unchanged: number; unmatched: number; lots_queried: number };
  /** register 세대수 vs imported 호 count (세대수 is never changed) */
  unit_count_mismatch?: { register_id: string; household_count: number; units: number }[];
  /** blank building names filled from the 주소 API (exact management number only) */
  /** filled = filled_exact (API_ADDRESS) + filled_lot (API_ADDRESS_LOT, lot-unique estimate) */
  names?: {
    filled: number;
    filled_exact: number;
    filled_lot: number;
    ambiguous: number;
    unmatched: number;
    /** lot level: parcels searched, with results of that exact lot, with one / several distinct names */
    lots_searched?: number;
    lots_with_results?: number;
    lots_with_one_name?: number;
    lots_with_several_names?: number;
    /** left blank: the only name offered was a generic type word (다세대, 빌라 …) */
    generic_name?: number;
  };
}
