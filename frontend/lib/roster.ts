/**
 * (item U) 토지등소유자 명부 가져오기 (import kind "owner_roster"): types, labels and the confirmation
 * text. The backend (services/roster_import.py) is authoritative for matching and the plan; this
 * file only presents what it returns.
 */
import { apiFetch } from "./api";
import type { ImportBatch } from "./imports";

export type RosterStatus = "MATCHED_UNIT" | "MATCHED_BUILDING" | "MATCHED_LAND" | "AMBIGUOUS" | "NOT_FOUND" | "OUTSIDE_SCOPE" | "ERROR" | "DUPLICATE";
export type RosterAction = "RENAME" | "ASSIGN" | "ALREADY" | "SKIP";
export type RosterFilter = "all" | "review" | "ok";

export interface RosterCounts {
  statuses: Record<string, number>;
  ok_rows: number;
  review_rows: number;
  renamed_provisional: number;
  new_owners: number;
  existing_owners: number;
  ownerships_new: number;
  decisions_required: number;
  consents_to_apply: number;
  intent_notes: number;
  /** applied rows that still carry a note (also listed under 확인 필요) */
  note_rows?: number;
  same_name_owners: number;
  sig?: string;
}

export interface RosterRow {
  row: number;
  status: RosterStatus | null;
  errors: { field: string; message: string }[];
  /** masked (김*수) unless ADMIN / SUPER_ADMIN */
  name: string | null;
  kind_label: string | null;
  input: { jibun: string | null; building: string | null; dong: string | null; ho: string | null; asset_type: string | null };
  asset: { key: string; label: string } | null;
  candidates: { key: string; label: string; in_scope: boolean | null }[];
  candidate_count: number;
  action: RosterAction | null;
  review: { code: string; message: string }[];
  notes: { code: string; message: string }[];
  group: string | null;
  /** "new", an existing owner id, or null (a choice is required) */
  decision: string | null;
  existing: { id: string; name: string | null }[];
  provisional_name: string | null;
  intent: string | null;
  document_submitted: boolean | null;
  verified: boolean | null;
}

export interface RosterRowsPage {
  items: RosterRow[];
  total: number;
  page: number;
  page_size: number;
}

export interface RowDecision {
  asset?: string;
  action?: "apply" | "skip";
  stand_in?: boolean;
}

export interface RosterDecisions {
  rows?: Record<string, RowDecision | null>;
  groups?: Record<string, string | null>;
}

export const STATUS_LABEL: Record<RosterStatus, string> = {
  MATCHED_UNIT: "호 일치",
  MATCHED_BUILDING: "건물 일치",
  MATCHED_LAND: "토지 일치",
  AMBIGUOUS: "후보 여러 개",
  NOT_FOUND: "찾지 못함",
  OUTSIDE_SCOPE: "편입 필지 밖",
  ERROR: "입력 오류",
  DUPLICATE: "중복",
};

export const ACTION_LABEL: Record<RosterAction, string> = {
  RENAME: "이름 확정(임시 소유자)",
  ASSIGN: "소유 정보 추가",
  ALREADY: "이미 등록됨",
  SKIP: "건너뜀(확인 필요)",
};

export const INTENT_LABEL: Record<string, string> = { AGREE: "동의", DISAGREE: "비동의", PENDING: "보류", UNKNOWN: "미확인" };

export const rosterCounts = (b: ImportBatch | null | undefined): RosterCounts | null =>
  ((b?.summary as { roster?: RosterCounts } | null | undefined)?.roster ?? null);

/** The explicit text shown before approve (the approve button repeats nothing else). */
export function confirmationText(c: RosterCounts): string {
  return `임시 소유자 ${c.renamed_provisional}명의 이름이 확정되고 동의 기록은 유지됩니다 · 새 소유자 ${c.new_owners}명 · 기존 소유자 사용 ${c.existing_owners}명`;
}

/** Info line: owners that will share a name after approve (a later merge may be needed). */
export function sameNameText(c: RosterCounts): string | null {
  return c.same_name_owners > 1 ? `같은 이름의 소유자가 ${c.same_name_owners}명 있어 나중에 합치기가 필요할 수 있습니다` : null;
}

export const rosterRowsPath = (id: string) => `/api/admin/imports/${id}/roster-rows`;

export function fetchRosterRows(id: string, filter: RosterFilter, page: number, pageSize = 50) {
  return apiFetch<RosterRowsPage>(`${rosterRowsPath(id)}?filter=${filter}&page=${page}&page_size=${pageSize}`, { cache: "no-store" });
}

export function postRosterDecisions(id: string, body: RosterDecisions) {
  return apiFetch<ImportBatch>(`/api/admin/imports/${id}/roster-decisions`, { method: "POST", body: { rows: body.rows ?? {}, groups: body.groups ?? {} } });
}
