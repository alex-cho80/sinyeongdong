"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch, setCsrfToken } from "./api";

export type Role = "SUPER_ADMIN" | "ADMIN" | "DATA_ENTRY" | "CONSENT_REVIEWER" | "READ_ONLY";
export interface SessionUser {
  email: string;
  role: Role;
}

export const ROLE_LABELS: Record<Role, string> = {
  SUPER_ADMIN: "최고관리자",
  ADMIN: "관리자",
  DATA_ENTRY: "자료 입력",
  CONSENT_REVIEWER: "동의 검토",
  READ_ONLY: "열람 전용",
};

export const SESSION_KEY = ["session"] as const;

interface MeResponse extends SessionUser {
  csrf_token: string;
}

/** Fully authenticated user (password + TOTP) or null. CSRF token is kept in memory by lib/api. */
async function fetchSession(): Promise<SessionUser | null> {
  try {
    const me = await apiFetch<MeResponse>("/api/auth/me", {}, { skipAuthRedirect: true });
    setCsrfToken(me.csrf_token);
    return { email: me.email, role: me.role };
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) {
      setCsrfToken(null);
      return null;
    }
    throw e;
  }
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
      const res = await apiFetch<{ csrf_token: string; role: Role }>(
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

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch("/api/auth/logout", { method: "POST" }, { skipAuthRedirect: true }),
    onSettled: () => {
      setCsrfToken(null);
      qc.clear();
    },
  });
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (v: { current_password: string; new_password: string }) =>
      // a wrong current password is answered with 401 (same as login); it must not look like an expired session
      apiFetch("/api/auth/change-password", { method: "POST", body: v }, { skipAuthRedirect: true }),
  });
}
