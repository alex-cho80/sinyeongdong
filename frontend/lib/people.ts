"use client";

import { keepPreviousData, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { apiFetch } from "./api";
import { ASSET_KEYS, buildingLabel, listQuery, parcelLabel, type Building, type ListParams, type Page, type Parcel, type Unit } from "./assets";
import { DASHBOARD_KEY } from "./dashboard";

export type OwnerKind = "PRIVATE" | "PUBLIC";
export const OWNER_KIND_LABEL: Record<OwnerKind, string> = { PRIVATE: "개인·민간", PUBLIC: "공공(재산관리청)" };

export type AssetType = "LAND" | "BUILDING" | "UNIT";
export const ASSET_TYPE_LABEL: Record<AssetType, string> = { LAND: "토지", BUILDING: "건축물", UNIT: "전유부" };

export interface Ownership {
  id: string;
  owner_id: string;
  asset_type: AssetType;
  asset_id: string;
  share_num: number;
  share_den: number;
  verified: boolean;
  source: string;
}

export interface Owner {
  id: string;
  kind: OwnerKind;
  agency_id: string | null;
  display_name: string;
  rrn_absent_in_register: boolean;
  address_mismatch: boolean;
  whereabouts_unknown: boolean;
  whereabouts_note: string | null;
  source: string;
  /** (G) 임시 소유자 created from 세대 동의 입력 ("… 소유자(미확인)"); cleared by 이름 확정 */
  is_provisional?: boolean;
  /** present ONLY in responses to ADMIN / SUPER_ADMIN */
  contact?: string | null;
  /** ADMIN / SUPER_ADMIN only: a contact is stored but cannot be decrypted with the current key (contact is null) */
  contact_unreadable?: boolean;
  ownerships?: Ownership[] | null;
}

export const CONTACT_UNREADABLE = "연락처를 복호화할 수 없음 — 암호키 확인";

export const OWNER_PATH = "/api/admin/people";
/** 소재불명 basis (backend: required when whereabouts_unknown, max 500). */
export const WHEREABOUTS_NOTE_MAX = 500;

export function useOwnerList(params: ListParams, provisional: boolean | null = null) {
  return useQuery({
    queryKey: [...ASSET_KEYS.owners, "list", params, provisional] as const,
    queryFn: () =>
      apiFetch<Page<Owner>>(`${OWNER_PATH}/owners?${listQuery(params)}${provisional === null ? "" : `&provisional=${provisional}`}`, {
        cache: "no-store",
      }),
    placeholderData: keepPreviousData,
    gcTime: 30_000, // contact (admins only) must not linger in the cache
  });
}

export function useOwner(id: string | null) {
  return useQuery({
    queryKey: [...ASSET_KEYS.owners, "one", id] as const,
    queryFn: () => apiFetch<Owner>(`${OWNER_PATH}/owners/${id}`, { cache: "no-store" }),
    enabled: !!id,
    gcTime: 30_000,
  });
}

/**
 * Owner / ownership writes make the server rebuild the voter units and recalculate, so the consent
 * list, the dashboard and the (public) summary are stale afterwards.
 */
export function invalidateAfterPeopleChange(qc: QueryClient) {
  void qc.invalidateQueries({ queryKey: ["consents"] });
  void qc.invalidateQueries({ queryKey: DASHBOARD_KEY });
  void qc.invalidateQueries({ queryKey: ["public", "summary"] });
  void qc.invalidateQueries({ queryKey: ASSET_KEYS.owners });
}

/**
 * Contact masking (display only; the real value is not in the DOM until revealed).
 * - domestic number (digits, spaces, hyphens; 9-11 digits starting with 0): area/carrier code +
 *   "****" + last 4. The code is "02" for Seoul, otherwise 3 digits (010, 031, 051, 070 …):
 *   02-1234-5678 -> 02-****-5678, 031-123-4567 -> 031-****-4567, 01012345678 -> 010-****-5678
 * - other numeric forms (8+ digits, may contain + ( ) ): every digit but the last 4 is masked
 * - anything with text (extension notes etc.) or too short to judge: all but the last 2 characters
 *   (values of 4 characters or fewer are masked entirely)
 */
export function maskContact(value: string): string {
  const v = value.trim();
  const digits = v.replace(/\D/g, "");
  if (/^[\d\s-]+$/.test(v) && digits.length >= 9 && digits.length <= 11 && digits.startsWith("0")) {
    const head = digits.startsWith("02") ? "02" : digits.slice(0, 3);
    return `${head}-****-${digits.slice(-4)}`;
  }
  if (/^[\d\s+()-]+$/.test(v) && digits.length >= 8) {
    let seen = 0;
    const total = digits.length;
    return [...v].map((ch) => (/\d/.test(ch) ? (++seen > total - 4 ? ch : "*") : ch)).join("");
  }
  if (v.length <= 4) return "****";
  return "*".repeat(v.length - 2) + v.slice(-2);
}

export const shareText = (o: { share_num: number; share_den: number }) => `${o.share_num}/${o.share_den}`;

/** Human label of an ownership's asset, resolved through the asset endpoints. */
export function useAssetLabel(type: AssetType, id: string | null) {
  const qc = useQueryClient();
  return useQuery({
    queryKey: ["admin", "asset-label", type, id] as const,
    staleTime: 60_000,
    enabled: !!id,
    queryFn: async (): Promise<string> => {
      if (type === "LAND") return parcelLabel(await apiFetch<Parcel>(`/api/admin/assets/parcels/${id}`));
      if (type === "BUILDING") return buildingLabel(await apiFetch<Building>(`/api/admin/assets/buildings/${id}`));
      const unit = await apiFetch<Unit>(`/api/admin/assets/units/${id}`);
      const b = await qc.fetchQuery({
        queryKey: ["admin", "asset-label", "BUILDING-raw", unit.building_id],
        staleTime: 60_000,
        queryFn: () => apiFetch<Building>(`/api/admin/assets/buildings/${unit.building_id}`),
      });
      const place = [unit.dong ? `${unit.dong}동` : null, unit.ho ? `${unit.ho}호` : null].filter(Boolean).join(" ");
      return `${buildingLabel(b)} ${place || unit.register_unit_id || ""}`.trim();
    },
  });
}
