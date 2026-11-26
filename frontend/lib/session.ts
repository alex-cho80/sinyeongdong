"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, setCsrfToken } from "./api";

export type Role = "SUPER_ADMIN" | "ADMIN" | "DATA_ENTRY" | "CONSENT_REVIEWER" | "READ_ONLY";
export interface SessionUser {
  email: string;
  role: Role;
  /** password chosen by someone else (new account / reset): must be changed before anything else */
  mustChangePassword?: boolean;
}

export const ROLE_LABELS: Record<Role, string> = {
  SUPER_ADMIN: "최고관리자",
  ADMIN: "관리자",
  DATA_ENTRY: "자료 입력",
  CONSENT_REVIEWER: "동의 검토",
  READ_ONLY: "열람 전용",
};

export const SESSION_KEY = ["session"] as const;

interface MeResponse {
  email: string;
  role: Role;
  csrf_token: string;
  must_change_password?: boolean;
}

/** True once /me answered for a FULL session; a later 401 then means that session ended. */
let hadFullSession = false;

/** Fully authenticated user (password + TOTP) or null. CSRF token is kept in memory by lib/api. */
export async function fetchSession(): Promise<SessionUser | null> {
  try {
    const me = await apiFetch<MeResponse>("/api/auth/me", {}, { skipAuthRedirect: true });
    setCsrfToken(me.csrf_token);
    hadFullSession = true;
    return { email: me.email, role: me.role, mustChangePassword: !!me.must_change_password };
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      // During the MFA step /me answers 401 for the pending session: its CSRF token (from
      // /login) is still needed for /mfa/verify, so only clear a token a FULL session owned.
      if (hadFullSession) setCsrfToken(null);
      hadFullSession = false;
      return null;
    }
    throw e;
  }
}

/** test hook */
export function _resetSessionState() {
  hadFullSession = false;
}

export function useSession() {
  const q = useQuery({ queryKey: SESSION_KEY, queryFn: fetchSession, staleTime: 60_000, retry: false });
  return { user: q.data ?? null, isLoading: q.isLoading, error: q.error, refetch: q.refetch };
}

/** UI-only convenience. The backend is the real enforcement point for every route. */
export function hasRole(user: SessionUser | null | undefined, ...roles: Role[]): boolean {
  return !!user && roles.includes(user.role);
}

export interface LoginResult {
  mfa_required: boolean;
  enrollment_required: boolean;
  must_change_password?: boolean;
  csrf_token: string;
}
export interface EnrollResult {
  secret: string;
  otpauth_uri: string;
}

export function useLogin() {
  return useMutation({
    mutationFn: async (v: { email: string; password: string }) => {
      const res = await apiFetch<LoginResult>("/api/auth/login", { method: "POST", body: v }, { skipAuthRedirect: true });
      setCsrfToken(res.csrf_token); // pending-session token, needed for the MFA calls
      return res;
    },
  });
}

export function useEnroll() {
  return useMutation({
    mutationFn: () => apiFetch<EnrollResult>("/api/auth/mfa/enroll", { method: "POST" }, { skipAuthRedirect: true }),
  });
}

export function useVerifyMfa() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (code: string) => {
      const res = await apiFetch<{ csrf_token: string; role: Role; must_change_password?: boolean }>(
        "/api/auth/mfa/verify",
        { method: "POST", body: { code } },
        { skipAuthRedirect: true },
      );
      setCsrfToken(res.csrf_token);
      return res;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: SESSION_KEY }),
  });
}

/**
 * Logout. Local state is cleared only when the server confirmed the session is gone (or it was
 * already gone: 401). Any other failure keeps the user signed in here and lets the caller show
 * an error: the server session may still be alive, so pretending to be logged out would be wrong.
 */
export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      try {
        await apiFetch("/api/auth/logout", { method: "POST" }, { skipAuthRedirect: true });
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 401)) throw e;
      }
    },
    onSuccess: () => {
      setCsrfToken(null);
      hadFullSession = false;
      qc.clear();
    },
  });
}

export function useChangePassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { current_password: string; new_password: string }) =>
      // a wrong current password is answered with 401 (same as login); it must not look like an expired session
      apiFetch("/api/auth/change-password", { method: "POST", body: v }, { skipAuthRedirect: true }),
    // clears must_change_password on the server: re-read the session so the forced screen goes away
    onSuccess: () => qc.invalidateQueries({ queryKey: SESSION_KEY }),
  });
}
