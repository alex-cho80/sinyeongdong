"use client";

/** 데이터 검증: summary of data gaps and their drill-down lists (read-only). */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api";

export type Severity = "blocker" | "warning" | "info";

export interface CheckSummary {
  check: string;
  label_ko: string;
  severity: Severity;
  description_ko: string;
  /** false when the check does not apply yet (no boundary / no official list) */
  available: boolean;
  /** null = not applicable / unknown: shown as "—", never as 0 */
  count: number | null;
}

export interface CheckList {
  check: string;
  available: boolean;
  items: Record<string, unknown>[];
  total: number | null;
}

export const SEVERITY_ORDER: Severity[] = ["blocker", "warning", "info"];
export const SEVERITY_LABEL: Record<Severity, string> = {
  blocker: "잠정 사유 (소유권 미확인)",
  warning: "경고",
  info: "참고",
};

export const VALIDATION_KEY = ["admin", "validation"] as const;

export const useValidationSummary = () =>
  useQuery({
    queryKey: [...VALIDATION_KEY, "summary"] as const,
    queryFn: () => apiFetch<{ items: CheckSummary[] }>("/api/admin/validation/summary", { cache: "no-store" }),
  });

export const useValidationList = (check: string | null, page: number, pageSize: number) =>
  useQuery({
    queryKey: [...VALIDATION_KEY, "list", check, page, pageSize] as const,
    queryFn: () => apiFetch<CheckList>(`/api/admin/validation/${check}?page=${page}&page_size=${pageSize}`, { cache: "no-store" }),
    enabled: !!check,
    placeholderData: keepPreviousData,
  });

/** Count text: a real number (0 included) or "—" when unknown/failed. */
export const countText = (c: number | null | undefined): string => (typeof c === "number" ? c.toLocaleString("ko-KR") : "—");

export interface Column {
  key: string;
  label: string;
}

type Shape = "parcel" | "building" | "unit" | "owner" | "ownership" | "same_name" | "batch" | "joint" | "district" | "co_owner" | "public_land" | "legacy_joint";

/** Why an AGREE multi-owner unit is in neither rate (backend engine.rates.joint_status). */
export const JOINT_REASON_LABEL: Record<string, string> = {
  JOINT_COUNTS_MISSING: "공유자 동의 수 미입력",
  JOINT_COUNT_STALE: "입력된 전체 인원이 현재 소유자 수와 다름",
  JOINT_BELOW_THRESHOLD: "공유자 동의 비율이 기준 미달",
};

const SHAPE: Record<string, Shape> = {
  unverified_ownerships: "ownership",
  parcels_without_ownership: "parcel",
  buildings_without_ownership: "building",
  units_without_ownership: "unit",
  unclassified_buildings: "building",
  suggestion_differs_from_confirmed: "building",
  housing_type_warnings: "building",
  owners_whereabouts_unknown: "owner",
  owners_without_ownerships: "owner",
  same_name_owners: "same_name",
  duplicate_owner_names: "same_name", // (P) normalised names, masked by the backend
  parcels_without_geometry: "parcel",
  parcels_outside_official_list: "parcel",
  official_parcels_not_fetched: "parcel",
  import_batches_preview_pending: "batch",
  joint_partial: "joint",
  legacy_joint_consents: "legacy_joint",
  official_list_unconfirmed: "district",
  co_owner_count_mismatch: "co_owner",
  public_land_private_owner: "public_land",
  provisional_owners: "owner",
};

const COLUMNS: Record<Shape, Column[]> = {
  parcel: [
    { key: "pnu", label: "PNU" },
    { key: "address", label: "주소" },
    { key: "source", label: "출처" },
  ],
  building: [
    { key: "register_id", label: "대장 번호" },
    { key: "name", label: "건물명" },
    { key: "housing_type", label: "확정 유형" },
    { key: "suggested_type", label: "제안 유형" },
    { key: "warnings", label: "경고" },
  ],
  unit: [
    { key: "building_label", label: "건축물" },
    { key: "dong", label: "동" },
    { key: "ho", label: "호" },
  ],
  owner: [
    { key: "display_name", label: "소유자" },
    { key: "kind", label: "구분" },
  ],
  ownership: [
    { key: "owner_display_name", label: "소유자" },
    { key: "asset_type", label: "자산 구분" },
    { key: "asset_label", label: "자산" },
    { key: "share", label: "지분" },
  ],
  same_name: [
    { key: "display_name", label: "이름" },
    { key: "owner_count", label: "등록된 소유자 수" },
  ],
  district: [
    { key: "district_name", label: "정비구역" },
    { key: "parcel_list_source", label: "목록 출처" },
    { key: "parcel_count", label: "필지 수" },
  ],
  // (0012) 공유 units whose members' agreement is below the joint threshold (derived, per population)
  joint: [
    { key: "population", label: "구분" },
    { key: "owner_display_name", label: "공유자" },
    { key: "agree_count", label: "동의한 공유자" },
    { key: "owner_count", label: "공유자 수" },
    { key: "result", label: "단위 결과" },
  ],
  // (0012) legacy unit records (before per-owner consent) to re-enter per owner
  legacy_joint: [
    { key: "owner_display_name", label: "소유자" },
    { key: "intent", label: "이전 동의 상태" },
    { key: "joint_agree_count", label: "이전 동의 인원" },
    { key: "joint_total_count", label: "이전 전체 인원" },
    { key: "owner_count", label: "소유자 수" },
  ],
  co_owner: [
    { key: "pnu", label: "PNU" },
    { key: "address", label: "주소" },
    { key: "owner_count", label: "토지 동의 대상 소유자 수" },
    { key: "parcel_owner_count", label: "필지 소유자 수" },
    { key: "co_owner_count", label: "공유지연명 공유인 수(참고)" },
  ],
  public_land: [
    { key: "pnu", label: "PNU" },
    { key: "address", label: "주소" },
    { key: "ownership_class", label: "소유구분(참고)" },
  ],
  batch: [
    { key: "kind", label: "종류" },
    { key: "filename", label: "파일" },
    { key: "created_at", label: "올린 시각" },
  ],
};

const HOUSING_CHECKS = new Set(["unclassified_buildings", "suggestion_differs_from_confirmed", "housing_type_warnings"]);

export function columnsFor(check: string): Column[] {
  return COLUMNS[SHAPE[check] ?? "parcel"];
}

/** Screen that fixes a row of this check (list screens; there are no detail routes). */
export function linkFor(check: string): { href: string; label: string } {
  if (HOUSING_CHECKS.has(check)) return { href: "/admin/buildings/housing", label: "유형 확정 화면" };
  switch (SHAPE[check]) {
    case "building":
      return { href: "/admin/buildings", label: "건축물 관리" };
    case "unit":
      return { href: "/admin/units", label: "세대·건물 소유자/동의" };
    case "owner":
    case "ownership":
    case "same_name":
      return { href: "/admin/owners", label: "소유자 관리" };
    case "batch":
      return { href: "/admin/imports", label: "가져오기" };
    case "joint":
    case "legacy_joint":
    case "co_owner":
      return { href: "/admin/consents", label: "동의 대상자 관리" };
    case "public_land":
      return { href: "/admin/owners", label: "소유자 관리" };
    case "district":
      return { href: "/admin/public-data", label: "공공데이터 연계(정비구역)" };
    default:
      return { href: "/admin/parcels", label: "토지 관리" };
  }
}
