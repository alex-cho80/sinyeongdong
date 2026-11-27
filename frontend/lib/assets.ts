"use client";

/** Admin assets (parcels / buildings / units) and shared list plumbing. The backend stays the enforcement point. */
import { keepPreviousData, useQuery, type QueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError, apiFetch } from "./api";
import type { UnitRow } from "./consents";
import { errorMessage } from "./errors";
import { hasRole, type SessionUser } from "./session";

export const canWriteAssets = (user: SessionUser | null | undefined) => hasRole(user, "SUPER_ADMIN", "ADMIN", "DATA_ENTRY");
export const canSeeContact = (user: SessionUser | null | undefined) => hasRole(user, "SUPER_ADMIN", "ADMIN");

export interface Page<T> {
  items: T[];
  total: number;
}

export interface Parcel {
  id: string;
  pnu: string;
  address: string | null;
  jimok: string | null;
  area_m2: string | number | null;
  source: string;
  /** (D') 공유지연명정보 reference — counts/class only; a hint, never a calculation input */
  parcel_co_owner_count?: number | null;
  parcel_ownership_class?: string | null;
  parcel_owner_ref_at?: string | null;
  parcel_owner_ref_source?: string | null;
}

/** 소유구분 classes (backend app.models.assets.OWNERSHIP_CLASSES) */
export const OWNERSHIP_CLASS_LABEL: Record<string, string> = {
  INDIVIDUAL: "개인",
  CORPORATION: "법인",
  STATE: "국유지",
  LOCAL_GOV: "공유지(시·도·군유지)",
  FOREIGN: "외국인·외국기관",
  CLAN: "종중",
  RELIGIOUS: "종교단체",
  OTHER_GROUP: "기타단체",
  OTHER: "기타",
  MIXED: "여러 구분",
  UNKNOWN: "알 수 없음",
};

export const isPublicLandClass = (c: string | null | undefined) => c === "STATE" || c === "LOCAL_GOV";

/** "개인 · 공유인 3명" / "확인함 · 자료 없음" / null (never fetched) */
export function coOwnerRefText(p: Pick<Parcel, "parcel_co_owner_count" | "parcel_ownership_class" | "parcel_owner_ref_at">): string | null {
  if (!p.parcel_owner_ref_at) return null;
  if (p.parcel_co_owner_count == null) return "확인함 · 자료 없음";
  const cls = p.parcel_ownership_class ? (OWNERSHIP_CLASS_LABEL[p.parcel_ownership_class] ?? p.parcel_ownership_class) : "구분 없음";
  return `${cls} · 공유인 ${p.parcel_co_owner_count}명`;
}

/** Hint only (never blocks, never changes the owner): 국·공유지 class but a PRIVATE owner. */
export function ownerKindHint(cls: string | null | undefined, kind: string | null | undefined): string | null {
  return isPublicLandClass(cls) && kind === "PRIVATE" ? "국·공유지 — 소유자 종류를 공공(PUBLIC)으로 지정하세요 (공유지연명정보 참고)" : null;
}

export interface Building {
  id: string;
  register_id: string;
  mgmt_bld_no: string | null;
  name: string | null;
  main_use_name: string | null;
  etc_use_text: string | null;
  floors: number | null;
  total_floor_area_m2: string | number | null;
  household_count: number | null;
  dwelling_count: number | null;
  name_hint_villa: boolean;
  housing_type: string;
  parcel_ids: string[];
  source: string;
  /** REGISTER | API_ADDRESS | API_ADDRESS_LOT (lot-unique estimate) | MANUAL | IMPORT | null (no name) */
  name_source?: string | null;
  /** jibun address of a linked parcel, for the neutral label of a nameless building */
  parcel_address?: string | null;
}

export interface UnitOwner {
  /** (0014) PRIVATE | PUBLIC (older responses omit it) */
  kind?: "PRIVATE" | "PUBLIC";
  owner_id: string;
  display_name: string;
  /** (G) 임시 소유자 ("… 소유자(미확인)") */
  is_provisional?: boolean;
}

// ---- (G) provisional owners from 세대 동의 입력 ----------------------------------------------------
export interface ProvisionalCreated {
  owner_id: string;
  display_name: string;
  /** consent row of the new voter unit; null when the 호 is outside the calculation */
  consent: UnitRow | null;
}

export const createProvisionalOwner = (unitId: string) =>
  apiFetch<ProvisionalCreated>(`/api/admin/assets/units/${unitId}/provisional-owner`, { method: "POST" });

export const createProvisionalOwners = (unitIds: string[]) =>
  apiFetch<{ created: number; skipped: number }>("/api/admin/assets/units/provisional-owners", { method: "POST", body: { unit_ids: unitIds } });

export const replaceProvisionalOwner = (unitId: string, ownerId: string, verified: boolean) =>
  apiFetch<{ old_owner_id: string | null; consent_reentry_required: boolean; consent: UnitRow | null }>(
    `/api/admin/assets/units/${unitId}/replace-provisional-owner`,
    { method: "POST", body: { owner_id: ownerId, verified } },
  );

/**
 * "this session: don't ask again" for the provisional-owner confirmation. In memory only (the
 * frontend never uses web storage — tests/security-xss): it lasts until the page is reloaded.
 */
let skipProvisionalConfirm = false;
export const provisionalConfirmSkipped = () => skipProvisionalConfirm;
export function setProvisionalConfirmSkipped(v: boolean) {
  skipProvisionalConfirm = v;
}

export interface Unit {
  id: string;
  building_id: string;
  dong: string | null;
  ho: string | null;
  register_unit_id: string | null;
  source: string;
  /** UNIT owners of this 호 (list endpoint only; never contact) */
  owners?: UnitOwner[];
  /** consent row of the voter unit containing this 호; null = no owner or not in the calculation */
  consent?: UnitRow | null;
}

// ---- list state -----------------------------------------------------------------
export const PAGE_SIZES = [50, 100, 200] as const;

export interface ListParams {
  q: string;
  /** backend sort token: "col" ascending or "-col" descending; "" = backend default */
  sort: string;
  page: number;
  pageSize: number;
}

export function useListParams() {
  const [params, setParams] = useState<ListParams>({ q: "", sort: "", page: 1, pageSize: 50 });
  return {
    params,
    setQ: (q: string) => setParams((p) => ({ ...p, q: q.trim(), page: 1 })),
    setPage: (page: number) => setParams((p) => ({ ...p, page })),
    setPageSize: (pageSize: number) => setParams((p) => ({ ...p, pageSize, page: 1 })),
    toggleSort: (col: string) =>
      setParams((p) => ({ ...p, page: 1, sort: p.sort === col ? `-${col}` : p.sort === `-${col}` ? "" : col })),
  };
}

export function listQuery(params: ListParams): string {
  const p = new URLSearchParams({ page: String(params.page), page_size: String(params.pageSize) });
  if (params.q) p.set("q", params.q);
  if (params.sort) p.set("sort", params.sort);
  return p.toString();
}

export const ASSET_KEYS = {
  parcels: ["admin", "parcels"] as const,
  buildings: ["admin", "buildings"] as const,
  units: ["admin", "units"] as const,
  owners: ["admin", "owners"] as const,
};

export function useAssetList<T>(kind: "parcels" | "buildings", params: ListParams) {
  return useQuery({
    queryKey: [...ASSET_KEYS[kind], "list", params] as const,
    queryFn: () => apiFetch<Page<T>>(`/api/admin/assets/${kind}?${listQuery(params)}`, { cache: "no-store" }),
    placeholderData: keepPreviousData,
  });
}

export function useUnitList(buildingId: string | null, params: ListParams) {
  return useQuery({
    queryKey: [...ASSET_KEYS.units, buildingId, "list", params] as const,
    queryFn: () => apiFetch<Page<Unit>>(`/api/admin/assets/buildings/${buildingId}/units?${listQuery(params)}`, { cache: "no-store" }),
    enabled: !!buildingId,
    placeholderData: keepPreviousData,
  });
}

// ---- (F) every 호 across buildings ------------------------------------------------
export interface UnitAcross extends Unit {
  building_name: string | null;
  building_register_id: string;
  building_parcel_address: string | null;
}

export type OwnerState = "all" | "none" | "assigned";
/** "" = any; "NONE" = no consent target yet (no owner / not in the calculation) */
export type IntentFilter = "" | "AGREE" | "DISAGREE" | "PENDING" | "UNKNOWN" | "NONE";

export interface UnitFilters {
  owner: OwnerState;
  intent: IntentFilter;
}

export interface UnitsAcrossPage {
  items: UnitAcross[];
  total: number;
  summary: { units: number; owner_missing: number; agree: number };
}

export function useAllUnits(params: ListParams, filters: UnitFilters, enabled = true) {
  return useQuery({
    queryKey: [...ASSET_KEYS.units, "all", params, filters] as const,
    queryFn: () => {
      const q = new URLSearchParams(listQuery(params));
      if (filters.owner !== "all") q.set("owner", filters.owner);
      if (filters.intent) q.set("intent", filters.intent);
      return apiFetch<UnitsAcrossPage>(`/api/admin/assets/units?${q}`, { cache: "no-store" });
    },
    enabled,
    placeholderData: keepPreviousData,
  });
}

/** "김소유" -> "김*유", "김철" -> "김*": names in the cross-building list are shown masked. */
export function maskName(name: string): string {
  const c = Array.from(name.trim());
  if (c.length <= 1) return c.join("");
  if (c.length === 2) return `${c[0]}*`;
  return `${c[0]}${"*".repeat(c.length - 2)}${c[c.length - 1]}`;
}

export function useBuilding(id: string | null) {
  return useQuery({
    queryKey: [...ASSET_KEYS.buildings, "one", id] as const,
    queryFn: () => apiFetch<Building>(`/api/admin/assets/buildings/${id}`, { cache: "no-store" }),
    enabled: !!id,
  });
}

/** A write to parcels/buildings/units may change what other screens show. */
export function invalidateAssets(qc: QueryClient) {
  void qc.invalidateQueries({ queryKey: ["admin"] });
  void qc.invalidateQueries({ queryKey: ["consents"] });
}

// ---- search for pickers ----------------------------------------------------------
export interface AssetOption {
  id: string;
  label: string;
}

export const parcelLabel = (p: { pnu: string; address: string | null }) => (p.address ? `${p.pnu} · ${p.address}` : p.pnu);
/** "서울특별시 종로구 신영동 214-39" -> "신영동 214-39" (drops the 시·도 / 시·군·구 prefix). */
export function shortAddress(address: string): string {
  const parts = address.trim().split(/\s+/);
  while (parts.length > 2 && /(특별시|광역시|특별자치시|특별자치도|도|시|군|구)$/.test(parts[0]!)) parts.shift();
  return parts.join(" ");
}

/**
 * A building's display name. Most 다세대/단독 registers have no 건물명: then a NEUTRAL label from
 * its parcel's address ("이름 없음 · 신영동 214-39") — never a made-up name.
 */
export function displayBuildingName(b: { name: string | null; parcel_address?: string | null }): string {
  if (b.name && b.name.trim()) return b.name.trim();
  return b.parcel_address ? `이름 없음 · ${shortAddress(b.parcel_address)}` : "이름 없음";
}

export const buildingLabel = (b: { name: string | null; register_id: string; parcel_address?: string | null }) =>
  `${displayBuildingName(b)} (${b.register_id})`;

export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function useAssetSearch(kind: "parcels" | "buildings", q: string, enabled = true) {
  return useQuery({
    queryKey: ["admin", "asset-search", kind, q] as const,
    enabled,
    staleTime: 30_000,
    queryFn: async (): Promise<AssetOption[]> => {
      const p = new URLSearchParams({ page_size: "20" });
      if (q) p.set("q", q);
      const d = await apiFetch<Page<Parcel & Building>>(`/api/admin/assets/${kind}?${p}`);
      return d.items.map((i) => ({ id: i.id, label: kind === "parcels" ? parcelLabel(i) : buildingLabel(i) }));
    },
  });
}

// ---- validation (client-side mirrors; the backend is authoritative) ----------------
export const PNU_RE = /^\d{19}$/;
export const AREA_RE = /^\d{1,12}(\.\d{1,2})?$/;
export const INT_RE = /^\d{1,9}$/;

// ---- errors ----------------------------------------------------------------------
const DETAIL: Record<string, string> = {
  "pnu already exists": "이미 등록된 PNU입니다. 같은 필지를 중복해서 만들 수 없습니다.",
  "register_id already exists": "이미 등록된 건축물대장 번호(register_id)입니다.",
  "duplicate ownership": "이미 같은 소유자와 같은 자산의 소유 정보가 있습니다. 기존 항목을 수정하세요.",
  "asset not found": "자산을 찾을 수 없습니다. 삭제되었거나 잘못 선택했을 수 있습니다.",
  "owner not found": "소유자를 찾을 수 없습니다. 목록을 새로고침하세요.",
  "parcel not found": "필지를 찾을 수 없습니다. 목록을 새로고침하세요.",
  "building not found": "건축물을 찾을 수 없습니다. 목록을 새로고침하세요.",
  "unit not found": "전유부를 찾을 수 없습니다. 목록을 새로고침하세요.",
  "ownership not found": "소유 정보를 찾을 수 없습니다. 이미 삭제되었을 수 있습니다. 목록을 새로고침하세요.",
  "unknown parcel_ids": "선택한 필지 중 존재하지 않는 항목이 있습니다.",
  "agency_id is required when kind is PUBLIC": "공공 소유자는 재산관리청 이름을 입력해야 합니다.",
  "agency_id must not contain control characters": "재산관리청 이름에 쓸 수 없는 문자가 있습니다.",
  "invalid share": "지분이 올바르지 않습니다. 분모는 0보다 크고 분자는 분모를 넘을 수 없습니다.",
  "invalid sort": "정렬 기준이 올바르지 않습니다.",
};

export function adminErrorMessage(e: unknown): string {
  if (e instanceof ApiError && DETAIL[e.code]) return DETAIL[e.code]!;
  return errorMessage(e);
}

/** 422 body -> { field: message } (backend never echoes the submitted value). */
export function fieldErrors(e: unknown): Record<string, string> {
  if (!(e instanceof ApiError) || e.status !== 422) return {};
  const detail = (e.body as { detail?: unknown } | null)?.detail;
  if (!Array.isArray(detail)) return {};
  const out: Record<string, string> = {};
  for (const d of detail as { loc?: unknown[] }[]) {
    const f = d.loc?.[1];
    if (typeof f === "string") out[f] = "이 항목의 형식이 올바르지 않습니다.";
  }
  return out;
}
