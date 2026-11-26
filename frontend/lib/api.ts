/**
 * Browser-side API client. Same-origin only: Next rewrites /api/* to the backend,
 * so the httpOnly `sid` cookie and the CSRF header never cross an origin.
 *
 * The CSRF token lives in module memory only (never localStorage/sessionStorage);
 * a page reload re-reads it from GET /api/auth/me.
 */

let csrfToken: string | null = null;

export const getCsrfToken = () => csrfToken;
export const setCsrfToken = (token: string | null) => {
  csrfToken = token;
};

/** Seam for tests; the only place that performs a full-page navigation. */
export const navigation = {
  redirect(path: string) {
    window.location.assign(path);
  },
};

export const LOGIN_PATH = "/admin/login";

const unauthorizedListeners = new Set<() => void>();
/** Register a callback run when a protected call returns 401 (e.g. clear the query cache). */
export function onUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

export class ApiError extends Error {
  readonly status: number;
  /** Backend `detail` string, "validation_error" for 422, otherwise "http_<status>". */
  readonly code: string;
  readonly body: unknown;
  constructor(status: number, code: string, body: unknown) {
    super(code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.body = body;
  }
}

export type ApiInit = Omit<RequestInit, "body"> & { body?: unknown };
export interface ApiOptions {
  /**
   * Set for calls where 401 is an expected answer (login, MFA, /me): the
   * caller handles it instead of the global "session expired" redirect.
   */
  skipAuthRedirect?: boolean;
}

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

function codeFrom(status: number, body: unknown): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return "validation_error"; // 422: [{type, loc, msg}]
  return `http_${status}`;
}

export function handleUnauthorized() {
  csrfToken = null;
  unauthorizedListeners.forEach((l) => l());
  if (typeof window !== "undefined" && window.location.pathname !== LOGIN_PATH) {
    navigation.redirect(LOGIN_PATH);
  }
}

export async function apiFetch<T = unknown>(path: string, init: ApiInit = {}, options: ApiOptions = {}): Promise<T> {
  const { body, headers: initHeaders, method: rawMethod, ...rest } = init;
  const method = (rawMethod ?? "GET").toUpperCase();
  const headers = new Headers(initHeaders);
  headers.set("Accept", "application/json");

  let payload: BodyInit | undefined;
  if (body !== undefined && body !== null) {
    if (typeof body === "string" || body instanceof FormData || body instanceof Blob || body instanceof URLSearchParams) {
      payload = body as BodyInit; // caller owns the content type (multipart boundary etc.)
    } else {
      payload = JSON.stringify(body);
      headers.set("Content-Type", "application/json");
    }
  }
  if (!SAFE_METHODS.has(method) && csrfToken) headers.set("X-CSRF-Token", csrfToken);

  const res = await fetch(path, { ...rest, method, headers, body: payload, credentials: "same-origin" });

  const isJson = res.headers.get("content-type")?.includes("application/json") ?? false;
  const parsed: unknown = res.status === 204 ? undefined : isJson ? await res.json().catch(() => null) : await res.text();

  if (!res.ok) {
    if (res.status === 401 && !options.skipAuthRedirect) handleUnauthorized();
    throw new ApiError(res.status, codeFrom(res.status, parsed), parsed);
  }
  return parsed as T;
}
