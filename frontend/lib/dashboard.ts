import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api";
import { fullBasisCounts, type FullBasis, type OfficialStatus } from "./public";

export interface DashConnection {
  service_kind: string;
  status: "CONNECTED" | "ERROR" | "NOT_CONFIGURED";
  last_sync_at: string | null;
  last_error: string | null;
}

/** (0012) one population's rate on the dashboard (건물 / 토지); never combined. */
export interface DashRate {
  population: "BUILDING" | "LAND";
  denominator: number | null;
  voter_units?: number | null;
  excluded_units?: number | null;
  counts_by_result: Record<string, number> | null;
  intent_agree: number | null;
  intent_rate: number | null;
  official_agree: number | null;
  official_rate: number | null;
  agree_unverified?: number | null;
  provisional: boolean | null;
  reasons: string[] | null;
  target: { num: number; den: number; op: "GTE" | "GT" } | null;
  target_reached: boolean | null;
  additional_needed: number | null;
  /** (0017) BUILDING only, only when the policy has an interim (1차) target (target is then the final, 2차
   *  one); its verdict / gap follow the final target's rule (null unless OFFICIAL) */
  interim_target?: { num: number; den: number; op: "GTE" | "GT" } | null;
  interim_target_reached?: boolean | null;
  interim_additional_needed?: number | null;
  joint_units?: number | null;
  joint_partial?: number | null;
  /** (0013) LAND only: "BUILDINGLESS" (default) or "ALL_LOTS" */
  land_basis?: "BUILDINGLESS" | "ALL_LOTS" | null;
  /** (S) in-scope assets of this population with no owner (null in older snapshots) */
  unassigned_assets?: number | null;
  /** (S) units + unassigned assets */
  denominator_all?: number | null;
  /** (S) lower bound agree / denominator_all; null when there is nothing at all */
  rate_all?: number | null;
  /** (0014) 재산관리청 units left out by the policy (absent/null while the option is off) */
  excluded_public_units?: number | null;
  /** (S-4) BUILDING only: what the 동의 대상 is made of (null for LAND and in older snapshots) */
  composition?: BuildingComposition | null;
}

/** (S-4) the 건물 population's assets and how they become `denominator_all` (exact counts from the snapshot). */
export interface BuildingComposition {
  units_total: number;
  standalone_total: number;
  assets_total: number;
  owned_assets: number;
  /** owned assets none of whose units is counted (소재불명 / 정책상 제외 재산관리청); null = unknown */
  not_counted_assets: number | null;
  owner_units: number;
  /** assets merged because one owner holds several (net); null = unknown, never shown as 0 */
  merged_by_multi_owner: number | null;
  unassigned_units: number;
  unassigned_buildings: number;
}

const minus = (n: number) => `−${n.toLocaleString("ko-KR")}`;

/**
 * (S-4) One plain-Korean line under '건물 동의 대상': "공동주택 호 148 + 단독·근생 건물 98 = 246곳 · 한 사람이 여러 곳
 * 소유 −1 → 245". A '−n' step only when n > 0; the '→ total' only when the steps really reach the shown total
 * (unknown merge = no arrow, never a made-up reconciliation). null when there is nothing to explain.
 */
export function compositionLine(c: BuildingComposition | null | undefined, total: number | null | undefined): string | null {
  if (!c || c.assets_total <= 0) return null;
  const f = (n: number) => n.toLocaleString("ko-KR");
  const parts = [
    c.units_total > 0 ? `공동주택 호 ${f(c.units_total)}` : null,
    c.standalone_total > 0 ? `단독·근생 건물 ${f(c.standalone_total)}` : null,
  ].filter((p): p is string => p !== null);
  const head = parts.length > 1 ? `${parts.join(" + ")} = ${f(c.assets_total)}곳` : `${parts[0]}곳`;
  const merged = c.merged_by_multi_owner;
  const notCounted = c.not_counted_assets;
  const steps = [
    merged !== null && merged > 0 ? `한 사람이 여러 곳 소유 ${minus(merged)}` : null,
    notCounted !== null && notCounted > 0 ? `소재불명 등 산정 제외 ${minus(notCounted)}` : null,
  ].filter((s): s is string => s !== null);
  const reaches = merged !== null && notCounted !== null && total !== null && total !== undefined && c.assets_total - notCounted - merged === total;
  const arrow = reaches && steps.length > 0 ? ` → ${f(total!)}` : "";
  return [head, ...steps].join(" · ") + arrow;
}

/** 잠정 / 공식 / 미확정 of one dashboard rate (no unit at all = UNAVAILABLE, never 0%). */
export const dashRateStatus = (rate: DashRate): OfficialStatus =>
  !rate.denominator ? "UNAVAILABLE" : rate.provisional ? "PROVISIONAL" : "OFFICIAL";

/** (S, full basis) the admin card's population on the headline's basis — the same helper as the public page. */
export const dashFullBasis = (rate: DashRate): FullBasis => {
  const c = rate.counts_by_result ?? {};
  return fullBasisCounts({
    status: dashRateStatus(rate),
    counts: { agree: c.AGREE ?? 0, disagree: c.DISAGREE ?? 0, pending: c.PENDING ?? 0, unknown: c.UNKNOWN ?? 0 },
    unassigned: rate.unassigned_assets,
    rateAll: rate.rate_all,
  });
};

/** 통합 동의율 (토지등소유자 한 집단: 건물 + 건물 없는 순수 토지, 사람 단위); absent in older snapshots. */
export interface DashUnified {
  basis: "PERSON_UNIFIED";
  denominator: number | null;
  excluded_units?: number | null;
  counts_by_result: Record<string, number> | null;
  intent_agree: number | null;
  intent_rate: number | null;
  provisional: boolean | null;
  reasons: string[] | null;
  unassigned_assets?: number | null;
  unassigned_building?: number | null;
  unassigned_land?: number | null;
  denominator_all?: number | null;
  rate_all?: number | null;
  targets?: import("./public").UnifiedTarget[] | null;
}

export interface DashSnapshot {
  as_of: string | null;
  created_at: string;
  policy_version: number;
  /** either rate provisional */
  provisional: boolean | null;
  /** null = no current figure (an outdated snapshot from before 0012: recalculate) */
  building_rate: DashRate | null;
  land_rate: DashRate | null;
  unified_rate?: DashUnified | null;
  unverified_asset_count: number | null;
  /** data-level reasons that keep the result 잠정 (absent on old snapshots) */
  blockers?: string[] | null;
  /** every reason code of a provisional result (incl. UNVERIFIED_ASSETS, PROVISIONAL_POLICY_UNAPPROVED) */
  reasons?: string[] | null;
}

/** 면적 지표 (spec 7 items 2-3): null = unknown because `*_missing` rows lack the value. */
export interface AreaMetrics {
  official_list: boolean;
  parcels: number;
  land_area_m2: string | null;
  land_area_missing: number;
  listed_parcels: number;
  included_area_m2: string | null;
  included_area_missing: number;
  /** Phase-2 gap: always null */
  area_consent_rate: number | null;
}

export const BLOCKER_LABELS: Record<string, string> = {
  OFFICIAL_LIST_MISSING: "정비구역 편입 필지 목록이 없어 저장된 모든 자료로 잠정 집계 중입니다.",
  MOCK_DATA_PRESENT: "산정 대상에 시험(MOCK) 데이터가 섞여 있어 공식 동의율을 산정하지 않습니다.",
  AREA_RULE_NOT_IMPLEMENTED: "승인된 정책이 면적 요건을 요구하지만 면적 기준 판정은 아직 구현되지 않아 잠정입니다.",
  OFFICIAL_LIST_UNCONFIRMED:
    "구청 확인 전 편입 필지 목록 — 공식 수치 아님. 구청 확인이 기록될 때까지 동의율은 잠정으로만 표시됩니다.",
  SNAPSHOT_OUTDATED:
    "이전 버전(건물·토지 동의율 분리 전)에서 계산된 결과라 두 동의율을 표시하지 않습니다. 재계산(recalc)하면 최신 기준으로 바뀝니다.",
  LAND_TARGET_NOT_SET: "승인된 정책에 토지 목표 동의율이 없어 토지 동의율은 잠정입니다. 시스템 설정에서 토지 목표를 입력·승인하세요.",
};

export interface Dashboard {
  connections: DashConnection[];
  counts_by_source: Record<"MOCK" | "IMPORT" | "API" | "MANUAL", number>;
  counts_by_source_detail: { parcels: Record<string, number>; buildings: Record<string, number> };
  unclassified_buildings: number;
  unmatched_parcels: number;
  /** (G) 임시 소유자 from 세대 동의 입력 (older backends omit it) */
  provisional_owners?: number;
  boundary: "AVAILABLE" | "UNAVAILABLE";
  latest_snapshot: DashSnapshot | null;
  area?: AreaMetrics;
  /** (I) register 세대수/가구수 (not actual households) + imported 전유 호 (older backends omit it) */
  households?: HouseholdMetrics;
  /** (J) data coverage, the work-queue inputs and recent activity (counts only; older backends omit) */
  coverage?: Coverage;
  work?: WorkInputs;
  recent_activity?: RecentActivity;
}

export interface Coverage {
  parcels: number;
  parcels_with_geom: number;
  buildings: number;
  buildings_named: number;
  units: number;
  unit_buildings: number;
  owners: number;
  owners_provisional: number;
}

export interface WorkInputs {
  parcel_list_status: "MISSING" | "UNCONFIRMED" | "CONFIRMED";
  units_without_owner: number;
  /** (L) 호 목록 없는 건물 / 토지만 있는 '대' 필지 without an owner (older backends omit) */
  buildings_without_owner?: number;
  land_only_without_owner?: number;
  /** (P) groups of owners whose normalised names are equal (중복 의심; older backends omit) */
  duplicate_owner_names?: number;
  validation_warnings: number;
  validation_blockers: number;
}

export interface RecentActivity {
  syncs: { service_kind: string; started_at: string; finished_at: string | null; ok: boolean | null; fetched: number }[];
  imports: { kind: string; status: string; created_at: string; rows: number | null; valid: number | null }[];
}

/** (J) why a result is still 잠정, in plain Korean, and the screen that fixes it. */
export const REASON_FIX: Record<string, { text: string; href: string | null; fix: string | null }> = {
  OFFICIAL_LIST_MISSING: { text: "편입 필지 목록이 없습니다", href: "/admin/public-data", fix: "목록 가져오기" },
  OFFICIAL_LIST_UNCONFIRMED: { text: "편입 필지 목록이 구청 확인 전입니다", href: "/admin/public-data", fix: "구청 확인 표시" },
  MOCK_DATA_PRESENT: { text: "시험(MOCK) 데이터가 섞여 있습니다", href: "/admin/validation", fix: "시험 데이터 확인" },
  UNVERIFIED_ASSETS: { text: "검증되지 않은 소유 정보가 있습니다", href: "/admin/validation", fix: "소유권 미확인 목록" },
  PROVISIONAL_POLICY_UNAPPROVED: {
    text: "산정 정책이 승인되지 않았습니다 (목표 비율은 시스템 설정 → 동의 정책에서 입력)",
    href: "/admin/settings",
    fix: "정책 승인",
  },
  AREA_RULE_NOT_IMPLEMENTED: { text: "면적 요건 판정이 아직 구현되지 않았습니다", href: "/admin/settings", fix: "정책 확인" },
  // (0012) per-rate reasons
  LAND_TARGET_NOT_SET: { text: "승인된 정책에 토지 목표 동의율이 없습니다", href: "/admin/settings#target-rate", fix: "토지 목표 입력" },
  ZERO_DENOMINATOR: { text: "동의 대상(소유자가 지정된 단위)이 없습니다", href: "/admin/owners", fix: "소유자 지정" },
  SNAPSHOT_OUTDATED: { text: "이전 버전에서 계산된 결과입니다 — 재계산하면 최신 기준으로 바뀝니다", href: null, fix: null },
};

export interface HouseholdMetrics {
  households: number | null;
  households_unknown_buildings: number;
  households_zero_buildings: number;
  dwellings: number | null;
  dwellings_unknown_buildings: number;
  exclusive_units: number | null;
  exclusive_units_buildings: number;
}

export const DASHBOARD_KEY = ["admin", "dashboard"] as const;

export const useDashboard = () =>
  useQuery({ queryKey: DASHBOARD_KEY, queryFn: () => apiFetch<Dashboard>("/api/admin/dashboard"), staleTime: 15_000 });

export const SOURCE_LABELS: Record<string, string> = {
  MOCK: "가상 데이터",
  IMPORT: "파일 가져오기",
  API: "공공데이터 API",
  MANUAL: "직접 입력",
};
