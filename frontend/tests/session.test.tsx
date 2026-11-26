import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { getCsrfToken, setCsrfToken } from "@/lib/api";
import { _resetSessionState, fetchSession, hasRole, useLogout, useSession } from "@/lib/session";

function wrapper() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return ({ children }: { children: ReactNode }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

describe("useSession", () => {
  beforeEach(() => setCsrfToken(null));
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("useSession exposes role and csrf from /api/auth/me and never writes storage", async () => {
    const setLocal = vi.spyOn(Storage.prototype, "setItem");
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ email: "a@example.org", role: "ADMIN", csrf_token: "tok-1" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useSession(), { wrapper: wrapper() });
    expect(result.current.isLoading).toBe(true);
    await waitFor(() => expect(result.current.isLoading).toBe(false));

    expect(result.current.user).toEqual({ email: "a@example.org", role: "ADMIN", mustChangePassword: false });
    expect(getCsrfToken()).toBe("tok-1");
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/auth/me");
    // localStorage and sessionStorage share Storage.prototype in jsdom
    expect(setLocal).not.toHaveBeenCalled();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("treats 401 from /api/auth/me as signed out, not as an error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "not authenticated" }), { status: 401 })),
    );
    const { result } = renderHook(() => useSession(), { wrapper: wrapper() });
    await waitFor(() => expect(result.current.isLoading).toBe(false));
    expect(result.current.user).toBeNull();
    expect(getCsrfToken()).toBeNull();
  });
});

const res = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("I9: csrf token lifecycle and logout failure", () => {
  beforeEach(() => {
    setCsrfToken(null);
    _resetSessionState();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("a /me 401 during the MFA step keeps the pending-session csrf token", async () => {
    setCsrfToken("pending-tok"); // from /api/auth/login
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(res(401, { detail: "not authenticated" })));
    expect(await fetchSession()).toBeNull();
    expect(getCsrfToken()).toBe("pending-tok");
  });

  it("a /me 401 after a full session clears the token", async () => {
    const f = vi.fn()
      .mockResolvedValueOnce(res(200, { email: "a@x.org", role: "ADMIN", csrf_token: "full-tok" }))
      .mockResolvedValueOnce(res(401, { detail: "not authenticated" }));
    vi.stubGlobal("fetch", f);
    expect(await fetchSession()).toMatchObject({ email: "a@x.org" });
    expect(getCsrfToken()).toBe("full-tok");
    expect(await fetchSession()).toBeNull();
    expect(getCsrfToken()).toBeNull();
  });

  it("a failed logout keeps the session state (the server session may survive)", async () => {
    setCsrfToken("full-tok");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(res(500, { detail: "boom" })));
    const { result } = renderHook(() => useLogout(), { wrapper: wrapper() });
    await expect(result.current.mutateAsync()).rejects.toBeTruthy();
    expect(getCsrfToken()).toBe("full-tok");
  });

  it("logout that finds the session already gone (401) counts as logged out", async () => {
    setCsrfToken("full-tok");
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(res(401, { detail: "not authenticated" })));
    const { result } = renderHook(() => useLogout(), { wrapper: wrapper() });
    await result.current.mutateAsync();
    expect(getCsrfToken()).toBeNull();
  });
});

describe("hasRole", () => {
  it("matches any listed role and is false for no user", () => {
    expect(hasRole({ email: "x", role: "ADMIN" }, "ADMIN", "SUPER_ADMIN")).toBe(true);
    expect(hasRole({ email: "x", role: "READ_ONLY" }, "ADMIN")).toBe(false);
    expect(hasRole(null, "ADMIN")).toBe(false);
  });
});
