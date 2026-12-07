"use client";

/**
 * 시스템 설정 (SUPER_ADMIN): consent policies and user management.
 *
 * Passwords: generated with crypto.getRandomValues, kept only in component
 * state, sent with a plain fetch (never through useMutation, whose cache keeps
 * the variables), never logged, never put in a URL, storage or toast.
 */
import { useQuery, type QueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "./api";
import { errorMessage } from "./errors";
import type { Role } from "./session";

// ---- policies ---------------------------------------------------------------------------
export interface LawRefObj {
  law: string;
  article: string | null;
  note: string | null;
  url: string | null;
}
export type LawRef = LawRefObj | string;

export interface Frac {
  num: number;
  den: number;
}

export interface PolicyRow {
  id: string;
  version: number;
  approved: boolean;
  approved_by_email: string | null;
  approved_at: string | null;
  /** exact "num/den" (null in a draft without a target) */
  target_ratio: string | null;
  target_op: "GTE" | "GT";
  /** (0017) optional INTERIM (1차) 건물 target, exact "num/den" (same 이상/초과 as target_op); null = none.
   *  target_ratio above is the FINAL (2차) target. */
  interim_target_ratio?: string | null;
  joint_rep_threshold: string;
  area_requirement_applies: boolean;
  /** (0012) 토지 동의율 target (owner count), exact "num/den"; null = no land target */
  land_target_ratio?: string | null;
  land_target_op?: "GTE" | "GT" | null;
  /** (0012) false = land co-owners are one 토지소유자 (statute); true = each counts */
  land_count_each_coowner?: boolean;
  /** (0013) false (default) = 토지 동의율 over parcels WITHOUT a building only; true = the owners
   *  of the lots under buildings are counted too */
  land_include_building_lots?: boolean;
  /** (0014) true = 국·공유지 소유자 (kind PUBLIC) excluded from both rates (user decision, needs 구청 확인) */
  exclude_public_owners?: boolean;
  law_refs: LawRef[] | null;
  created_at: string;
  /** from the policy.create audit row (absent in older responses) */
  created_by_email?: string | null;
  change_reason?: string | null;
  based_on_version?: number | null;
}

export interface ActivePolicy {
  version: number;
  approved: boolean;
  provisional: boolean;
  target_ratio: Frac | null;
  target_op: "GTE" | "GT";
  /** (0017) present only when the approved policy has an interim (1차) 건물 target */
  interim_target_ratio?: Frac | null;
  joint_rep_threshold: Frac | null;
  area_requirement_applies: boolean;
  land_target_ratio?: Frac | null;
  land_target_op?: "GTE" | "GT" | null;
  land_count_each_coowner?: boolean;
  /** (0014) present (true) only when the approved policy excludes PUBLIC owners */
  exclude_public_owners?: boolean;
}

export interface PoliciesResponse {
  active: ActivePolicy;
  items: PolicyRow[];
}

export const POLICIES_KEY = ["admin", "policies"] as const;
export const usePolicies = () =>
  useQuery({ queryKey: POLICIES_KEY, queryFn: () => apiFetch<PoliciesResponse>("/api/admin/policies", { cache: "no-store" }) });

export const OP_LABEL: Record<"GTE" | "GT", string> = { GTE: "이상", GT: "초과" };

/** Decimal in (0, 1], at most 6 decimals ("1", "0.5", "0.666667"). */
export const RATIO_RE = /^(\d(\.\d{1,6})?|\.\d{1,6})$/;
export function isRatio(v: string): boolean {
  const t = v.trim();
  return RATIO_RE.test(t) && Number(t) > 0 && Number(t) <= 1;
}

const INT_RE = /^\d{1,7}$/;

/**
 * Exact ratio typed as numerator / denominator (thirds cannot be written as decimals).
 * Returns the API string "num/den", `null` when both inputs are empty, or an error message.
 */
export function fractionInput(num: string, den: string): { value: string | null } | { error: string } {
  const n = num.trim();
  const d = den.trim();
  if (!n && !d) return { value: null };
  if (!INT_RE.test(n) || !INT_RE.test(d)) return { error: "분자와 분모를 0 이상의 정수로 모두 입력하세요." };
  const a = Number(n);
  const b = Number(d);
  if (b <= 0) return { error: "분모는 1 이상이어야 합니다." };
  if (a <= 0 || a > b) return { error: "0보다 크고 1 이하인 비율이 되도록 입력하세요 (분자 ≤ 분모)." };
  return { value: `${a}/${b}` };
}

/** Live echo for a fraction input: "= 66.67%" (display only; the stored value stays exact). */
export function fractionEcho(num: string, den: string): string | null {
  const r = fractionInput(num, den);
  if (!("value" in r) || r.value === null) return null;
  const [a, b] = r.value.split("/").map(Number) as [number, number];
  return `= ${((a / b) * 100).toFixed(2)}%`;
}

export function isHttpUrl(v: string): boolean {
  try {
    const u = new URL(v.trim());
    return (u.protocol === "http:" || u.protocol === "https:") && !!u.hostname;
  } catch {
    return false;
  }
}

export const fracText = (f: Frac | null | undefined) => (f ? `${f.num}/${f.den}` : "—");
/** "2/3" -> "2/3 (66.67%)" (exact fraction from the API; percentage for reading only). */
export function ratioText(v: string | null): string {
  if (v == null) return "미정";
  const m = /^(\d+)\/(\d+)$/.exec(v);
  const n = m ? Number(m[1]) / Number(m[2]) : Number(v);
  if (!Number.isFinite(n)) return v;
  return `${v} (${(n * 100).toFixed(2)}%)`;
}

export function invalidateAfterPolicy(qc: QueryClient) {
  void qc.invalidateQueries({ queryKey: POLICIES_KEY });
  void qc.invalidateQueries({ queryKey: ["consents"] });
  void qc.invalidateQueries({ queryKey: ["admin", "dashboard"] });
  void qc.invalidateQueries({ queryKey: ["public", "summary"] });
}

// ---- users ---------------------------------------------------------------------------------
export interface AdminUser {
  id: string;
  email: string;
  role: Role;
  active: boolean;
  mfa_enrolled: boolean;
  created_at: string;
}

export const USERS_KEY = ["super", "users"] as const;
export const useUsers = () =>
  useQuery({ queryKey: USERS_KEY, queryFn: () => apiFetch<{ items: AdminUser[]; total: number }>("/api/super/users", { cache: "no-store" }) });

export const PASSWORD_MIN = 12;
export const PASSWORD_MAX = 128;
export const GENERATED_LENGTH = 24;
// No look-alikes (0/O, 1/l/I) so the password can be read out or typed safely.
const ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*-_=+";

/** Uniform random password from crypto.getRandomValues (rejection sampling, no Math.random). */
export function generatePassword(length = GENERATED_LENGTH): string {
  const n = ALPHABET.length;
  const limit = 256 - (256 % n);
  let out = "";
  const buf = new Uint8Array(length * 2);
  while (out.length < length) {
    crypto.getRandomValues(buf);
    for (const b of buf) {
      if (b < limit) out += ALPHABET[b % n];
      if (out.length === length) break;
    }
  }
  return out;
}

export const createUser = (body: { email: string; role: Role; password: string }) =>
  apiFetch<{ id: string; email: string; role: Role }>("/api/super/users", { method: "POST", body });
export const resetPassword = (id: string, password: string) =>
  apiFetch<{ id: string; sessions_revoked: boolean }>(`/api/super/users/${id}/reset-password`, { method: "POST", body: { password } });
export const resetMfa = (id: string) => apiFetch(`/api/super/users/${id}/reset-mfa`, { method: "POST" });
export const updateUser = (id: string, body: { role?: Role; active?: boolean }) =>
  apiFetch<AdminUser>(`/api/super/users/${id}`, { method: "PATCH", body });

// ---- errors ------------------------------------------------------------------------------------
const DETAIL: Record<string, string> = {
  "cannot deactivate self": "자기 자신의 계정은 비활성화할 수 없습니다.",
  "cannot demote self": "자기 자신의 역할은 바꿀 수 없습니다. 다른 최고관리자에게 요청하세요.",
  "cannot reset self": "자기 자신의 MFA·비밀번호는 여기서 재설정할 수 없습니다. 비밀번호는 오른쪽 위 메뉴의 '비밀번호 변경'을 이용하세요.",
  "last super admin": "활성 최고관리자가 최소 1명은 있어야 합니다. 다른 최고관리자를 먼저 지정하세요.",
  "user not found": "사용자를 찾을 수 없습니다. 목록을 새로고침하세요.",
  "user already exists": "이미 등록된 이메일입니다.",
  "policy not found": "정책 버전을 찾을 수 없습니다. 목록을 새로고침하세요.",
  "policy already approved": "이미 승인된 정책입니다.",
  "newer policy already approved": "더 최신 버전이 이미 승인되어 있어 이 버전은 승인할 수 없습니다.",
  "an approved policy requires target_ratio": "목표 동의율이 없는 정책은 승인할 수 없습니다.",
  "policy changed": "다른 사용자가 그사이 새 정책 버전을 저장했습니다. 최신 내용을 불러와 확인한 뒤 다시 저장하세요.",
  AREA_RULE_NOT_IMPLEMENTED: "면적 요건 판정은 아직 구현되지 않아(2단계) 면적 요건을 적용한 정책은 승인할 수 없습니다.",
};

export function settingsErrorMessage(e: unknown): string {
  if (e instanceof ApiError && DETAIL[e.code]) return DETAIL[e.code]!;
  return errorMessage(e);
}

/** (0014) The approved policy leaves 국·공유지 소유자 (kind PUBLIC) out of both rates. */
export function usePublicOwnersExcluded(): boolean {
  const q = usePolicies();
  return q.data?.active?.exclude_public_owners === true;
}
