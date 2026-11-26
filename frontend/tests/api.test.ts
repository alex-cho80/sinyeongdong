import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiFetch, getCsrfToken, navigation, setCsrfToken } from "@/lib/api";
import { errorMessage, FALLBACK_MESSAGE } from "@/lib/errors";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

describe("apiFetch", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    setCsrfToken("csrf-abc");
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    setCsrfToken(null);
  });

  it("apiFetch adds CSRF header on POST and not on GET", async () => {
    fetchMock.mockResolvedValue(jsonResponse(200, { ok: true }));
    await apiFetch("/api/admin/x");
    await apiFetch("/api/admin/x", { method: "POST", body: { a: 1 } });

    const [, getInit] = fetchMock.mock.calls[0]!;
    const [, postInit] = fetchMock.mock.calls[1]!;
    expect(new Headers(getInit.headers).has("X-CSRF-Token")).toBe(false);
    expect(new Headers(postInit.headers).get("X-CSRF-Token")).toBe("csrf-abc");
    expect(new Headers(postInit.headers).get("Content-Type")).toBe("application/json");
    expect(postInit.body).toBe(JSON.stringify({ a: 1 }));
    expect(getInit.credentials).toBe("same-origin");
  });

  it("apiFetch throws ApiError with status on 403", async () => {
    fetchMock.mockResolvedValue(jsonResponse(403, { detail: "forbidden" }));
    const err = (await apiFetch("/api/admin/x", { method: "POST" }).catch((e) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(403);
    expect(err.code).toBe("forbidden");
    expect(err.body).toEqual({ detail: "forbidden" });
  });

  it("derives a validation code from the 422 body shape", async () => {
    const body = { detail: [{ type: "missing", loc: ["body", "code"], msg: "Field required" }] };
    fetchMock.mockResolvedValue(jsonResponse(422, body));
    const err = (await apiFetch("/api/auth/mfa/verify", { method: "POST" }, { skipAuthRedirect: true }).catch((e) => e)) as ApiError;
    expect(err.status).toBe(422);
    expect(err.code).toBe("validation_error");
  });

  it("401 on a protected call clears the session and redirects to /admin/login", async () => {
    const redirect = vi.spyOn(navigation, "redirect").mockImplementation(() => {});
    fetchMock.mockResolvedValue(jsonResponse(401, { detail: "not authenticated" }));
    await expect(apiFetch("/api/admin/dashboard")).rejects.toMatchObject({ status: 401 });
    expect(getCsrfToken()).toBeNull();
    expect(redirect).toHaveBeenCalledWith("/admin/login");
  });

  it("401 on a login attempt does not redirect or clear anything", async () => {
    const redirect = vi.spyOn(navigation, "redirect").mockImplementation(() => {});
    fetchMock.mockResolvedValue(jsonResponse(401, { detail: "invalid credentials" }));
    await expect(
      apiFetch("/api/auth/login", { method: "POST", body: {} }, { skipAuthRedirect: true }),
    ).rejects.toMatchObject({ status: 401 });
    expect(redirect).not.toHaveBeenCalled();
    expect(getCsrfToken()).toBe("csrf-abc");
  });
});

describe("error code to Korean message", () => {
  it("error code → Korean message mapping has a fallback", () => {
    expect(errorMessage(new ApiError(401, "invalid credentials", {}))).toMatch(/[가-힣]/);
    expect(errorMessage(new ApiError(429, "too many attempts, try again later", {}))).toContain("시도");
    expect(errorMessage(new ApiError(403, "forbidden", {}))).toMatch(/권한/);
    // unknown code and non-ApiError values fall back, never leak the raw text
    expect(errorMessage(new ApiError(500, "boom: stack trace", {}))).toBe(FALLBACK_MESSAGE);
    expect(errorMessage(new Error("network down"))).toBe(FALLBACK_MESSAGE);
    expect(errorMessage(undefined)).toBe(FALLBACK_MESSAGE);
  });
});
