/** (L) 단독·건물 소유자/동의: buildings without a 호 list and parcels with no building (토지만 있는 필지). */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api";
import { ASSET_KEYS, listQuery, type IntentFilter, type ListParams, type OwnerState, type UnitOwner } from "./assets";
import type { UnitRow } from "./consents";

export interface StandaloneBuilding {
  id: string;
  register_id: string;
  name: string | null;
  parcel_address: string | null;
  main_use_name: string | null;
  household_count: number | null;
  dwelling_count: number | null;
  housing_type: string;
  owners: UnitOwner[];
  consent: UnitRow | null;
  /** (0012) the 토지 units of its lots (the same owners' consents, derived per land unit) */
  land_consents?: UnitRow[];
  /** owners of its lots, offered as "필지 소유자와 같은 소유자" while the building has none */
  lot_owners: { owner_id: string; display_name: string }[];
}

export interface LandOnlyParcel {
  id: string;
  pnu: string;
  address: string | null;
  jimok: string | null;
  area_m2: string | null;
  parcel_ownership_class: string | null;
  owners: UnitOwner[];
  consent: UnitRow | null;
}

export interface StandalonePage<T> {
  items: T[];
  total: number;
  summary: { buildings?: number; parcels?: number; owner_missing: number; agree: number };
}

export interface StandaloneFilters {
  owner: OwnerState;
  intent: IntentFilter;
  use?: string;
  allLand?: boolean;
}

function query(params: ListParams, f: StandaloneFilters) {
  const q = new URLSearchParams(listQuery(params));
  if (f.owner !== "all") q.set("owner", f.owner);
  if (f.intent) q.set("intent", f.intent);
  if (f.use) q.set("use", f.use);
  if (f.allLand) q.set("all_land", "true");
  return q;
}

export const useStandaloneBuildings = (params: ListParams, f: StandaloneFilters, enabled = true) =>
  useQuery({
    queryKey: [...ASSET_KEYS.buildings, "standalone", params, f] as const,
    queryFn: () => apiFetch<StandalonePage<StandaloneBuilding>>(`/api/admin/assets/standalone-buildings?${query(params, f)}`, { cache: "no-store" }),
    enabled,
    placeholderData: keepPreviousData,
  });

export const useLandOnlyParcels = (params: ListParams, f: StandaloneFilters, enabled = true) =>
  useQuery({
    queryKey: [...ASSET_KEYS.parcels, "land-only", params, f] as const,
    queryFn: () => apiFetch<StandalonePage<LandOnlyParcel>>(`/api/admin/assets/land-only-parcels?${query(params, f)}`, { cache: "no-store" }),
    enabled,
    placeholderData: keepPreviousData,
  });

export interface Created {
  owner_id: string;
  display_name: string;
  lots_added?: number;
  consent: UnitRow | null;
}

export const createProvisional = (kind: "buildings" | "parcels", id: string) =>
  apiFetch<Created>(`/api/admin/assets/${kind}/${id}/provisional-owner`, { method: "POST" });

export const createBuildingProvisionals = (ids: string[]) =>
  apiFetch<{ created: number; skipped: number }>("/api/admin/assets/buildings/provisional-owners", { method: "POST", body: { building_ids: ids } });

export const replaceProvisional = (kind: "buildings" | "parcels", id: string, ownerId: string, verified: boolean) =>
  apiFetch<{ old_owner_id: string | null; consent_reentry_required: boolean; consent: UnitRow | null }>(
    `/api/admin/assets/${kind}/${id}/replace-provisional-owner`,
    { method: "POST", body: { owner_id: ownerId, verified } },
  );
