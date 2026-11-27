"use client";

/** 변경 이력: consent / ownership history and the SUPER_ADMIN audit log. Read-only. */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api";
import type { Page } from "./assets";
import { INTENT_LABEL, type Intent } from "./consents";
import { formatDate } from "./public";

export interface ConsentState {
  intent: Intent | null;
  document_submitted: boolean | null;
  document_verified: boolean | null;
  confirmed_on: string | null;
  method: string | null;
  version: number | null;
}

export interface ConsentHistoryRow {
  id: string;
  /** legacy (before 0012) unit rows; null on per-owner rows */
  voter_id: string | null;
  /** (0012) per-owner consent rows */
  owner_id?: string | null;
  /** the 0012 migration copy: the legacy unit the value came from */
  migrated_from?: string | null;
  /** the owner's consent record was closed (provisional owner replaced) */
  removed?: boolean;
  changed_at: string;
  /** actor email; null = automatic (system) change */
  changed_by: string | null;
  before: ConsentState | null;
  after: ConsentState | null;
  superseded: boolean;
  superseded_by: string[];
  reactivated: boolean;
  verification_reset: boolean;
}

export interface OwnershipState {
  asset_type: "LAND" | "BUILDING" | "UNIT" | null;
  asset_id: string | null;
  asset_label: string | null;
  share: string | null;
  verified: boolean | null;
}

export interface OwnershipHistoryRow {
  id: string;
  ownership_id: string;
  changed_at: string;
  changed_by: string | null;
  action: "create" | "update" | "delete";
  owner_id: string | null;
  owner_display_name: string | null;
  before: OwnershipState | null;
  after: OwnershipState | null;
}

export interface AuditRow {
  id: string;
  at: string;
  actor: string | null;
  action: string;
  target: string | null;
  detail: unknown;
}

export type Filters = Record<string, string>;

function qs(filters: Filters, page: number, pageSize: number): string {
  const p = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  for (const [k, v] of Object.entries(filters)) if (v.trim()) p.set(k, v.trim());
  return p.toString();
}

function useHistory<T>(kind: string, url: string, filters: Filters, page: number, pageSize: number, enabled = true) {
  return useQuery({
    queryKey: ["admin", "history", kind, filters, page, pageSize] as const,
    queryFn: () => apiFetch<Page<T>>(`${url}?${qs(filters, page, pageSize)}`, { cache: "no-store" }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export const useConsentHistory = (f: Filters, page: number, size: number) =>
  useHistory<ConsentHistoryRow>("consents", "/api/admin/history/consents", f, page, size);
export const useOwnershipHistory = (f: Filters, page: number, size: number) =>
  useHistory<OwnershipHistoryRow>("ownerships", "/api/admin/history/ownerships", f, page, size);
export const useAuditLogs = (f: Filters, page: number, size: number, enabled: boolean) =>
  useHistory<AuditRow>("audit", "/api/super/audit-logs", f, page, size, enabled);

// ---- readable diffs ------------------------------------------------------------------
const yesNo = (v: boolean | null | undefined, yes: string, no: string) => (v == null ? "—" : v ? yes : no);
const intentText = (i: Intent | null | undefined) => (i ? (INTENT_LABEL[i] ?? i) : "—");
const text = (v: string | null | undefined) => (v ? v : "—");

/** One line per changed field, in Korean ("미확인 → 동의", "서류 검증: 해제됨 (자동)"). */
export function consentDiff(row: ConsentHistoryRow): string[] {
  const b = row.before;
  const a = row.after;
  const lines: string[] = [];
  if (row.superseded) {
    lines.push("동의 대상 단위가 대체되어 비활성화됨 (소유 정보 변경)");
    return lines;
  }
  if (row.reactivated) lines.push("동의 대상 단위가 다시 활성화됨");
  if (row.removed) lines.push("임시 소유자 교체로 동의 기록 종료 (실제 소유자는 따로 입력)");
  if (row.migrated_from) {
    lines.push(`이전 방식 기록에서 옮김 (소유자별 입력 전환): 의사 ${a ? intentText(a.intent) : "—"}`);
    return lines;
  }
  if (!a) return lines;
  if (!b) {
    lines.push(`의사: ${intentText(a.intent)}`);
    return lines;
  }
  if (b.intent !== a.intent) lines.push(`의사: ${intentText(b.intent)} → ${intentText(a.intent)}`);
  if (b.document_submitted !== a.document_submitted)
    lines.push(`서류 제출: ${yesNo(b.document_submitted, "제출", "미제출")} → ${yesNo(a.document_submitted, "제출", "미제출")}`);
  if (row.verification_reset) lines.push("서류 검증: 해제됨 (자동)");
  else if (b.document_verified !== a.document_verified)
    lines.push(`서류 검증: ${yesNo(b.document_verified, "검증됨", "미검증")} → ${yesNo(a.document_verified, "검증됨", "미검증")}`);
  if (b.confirmed_on !== a.confirmed_on) lines.push(`확인일: ${formatDate(b.confirmed_on)} → ${formatDate(a.confirmed_on)}`);
  if (b.method !== a.method) lines.push(`확인 방법: ${text(b.method)} → ${text(a.method)}`);
  if (lines.length === 0) lines.push("내용 변경 없음 (메모 등 비공개 항목만 변경)");
  return lines;
}

export const ASSET_TYPE_LABEL: Record<string, string> = { LAND: "토지", BUILDING: "건축물", UNIT: "전유부" };
export const ACTION_LABEL: Record<OwnershipHistoryRow["action"], string> = { create: "추가", update: "수정", delete: "삭제" };

const assetText = (s: OwnershipState) =>
  `${ASSET_TYPE_LABEL[s.asset_type ?? ""] ?? "자산"} ${s.asset_label ?? "(삭제된 자산)"}`;
const verifiedText = (v: boolean | null | undefined) => yesNo(v, "검증됨", "미검증");

export function ownershipDiff(row: OwnershipHistoryRow): string[] {
  const { before: b, after: a } = row;
  if (!b && a) return [`${assetText(a)} · 지분 ${text(a.share)} · ${verifiedText(a.verified)}`];
  if (b && !a) return [`${assetText(b)} · 지분 ${text(b.share)} · ${verifiedText(b.verified)}`];
  if (!b || !a) return [];
  const lines = [assetText(a)];
  if (b.asset_id !== a.asset_id) lines.push(`자산: ${assetText(b)} → ${assetText(a)}`);
  if (b.share !== a.share) lines.push(`지분: ${text(b.share)} → ${text(a.share)}`);
  if (b.verified !== a.verified) lines.push(`검증: ${verifiedText(b.verified)} → ${verifiedText(a.verified)}`);
  return lines;
}

/** Compact one-line rendering of an (already sanitised) audit detail. */
export function auditDetailText(detail: unknown): string {
  if (detail == null) return "—";
  if (typeof detail !== "object") return String(detail);
  const entries = Array.isArray(detail) ? detail.map((v, i) => [String(i), v] as const) : Object.entries(detail as Record<string, unknown>);
  if (entries.length === 0) return "—";
  return entries.map(([k, v]) => `${k}: ${typeof v === "object" && v !== null ? JSON.stringify(v) : String(v)}`).join(", ");
}
