"use client";

/**
 * GIS map data: types, status metadata (labels + theme colours), pure helpers and the React Query
 * hooks. Everything is same-origin (/api/admin/gis/*): the map never contacts an external host.
 */
import { useQuery, type QueryClient } from "@tanstack/react-query";
import { apiFetch } from "./api";
import type { UnitRow } from "./consents";
import { consentColors, mapColors } from "./theme";

export const PARCEL_LIMIT = 20_000;
export const LIST_LIMIT = 200;
export const MIXED_PATTERN_ID = "mixed-stripe";

export type ParcelStatus =
  | "ALL_AGREE"
  | "ALL_DISAGREE"
  | "ALL_PENDING"
  | "ALL_UNKNOWN"
  | "MIXED"
  | "EXCLUDED"
  | "NONE";

/** Legend/filter keys: the closed status set plus "OTHER" (any value this UI does not know). */
export type LegendKey = ParcelStatus | "OTHER";
export const isKnownStatus = (s: string): s is ParcelStatus => (PARCEL_STATUSES as readonly string[]).includes(s);

export const PARCEL_STATUSES: readonly ParcelStatus[] = [
  "ALL_AGREE",
  "ALL_DISAGREE",
  "ALL_PENDING",
  "ALL_UNKNOWN",
  "MIXED",
  "EXCLUDED",
  "NONE",
];

export const STATUS_LABEL: Record<ParcelStatus, string> = {
  ALL_AGREE: "전체 동의",
  ALL_DISAGREE: "전체 비동의",
  ALL_PENDING: "전체 보류",
  ALL_UNKNOWN: "전체 미확인",
  MIXED: "혼합 상태",
  EXCLUDED: "산정 제외",
  NONE: "연결된 동의 대상 없음",
};
export const PARTIAL_LABEL = "일부만 편입";

/** Solid colour per status; MIXED is deliberately absent (striped pattern instead). */
export const STATUS_COLOR: Record<Exclude<ParcelStatus, "MIXED">, string> = {
  ALL_AGREE: consentColors.AGREE.solid,
  ALL_DISAGREE: consentColors.DISAGREE.solid,
  ALL_PENDING: consentColors.PENDING.solid,
  ALL_UNKNOWN: consentColors.UNKNOWN.solid,
  EXCLUDED: mapColors.excluded,
  NONE: mapColors.none,
};

export const statusLabel = (s: string): string => STATUS_LABEL[s as ParcelStatus] ?? "알 수 없음";

export interface ParcelProps {
  pnu: string;
  address: string | null;
  status: ParcelStatus;
  partial: boolean;
}
export interface ParcelFeature {
  type: "Feature";
  geometry: { type: string; coordinates: unknown };
  properties: ParcelProps;
}
export interface ParcelCollection {
  type: "FeatureCollection";
  features: ParcelFeature[];
}
export interface BoundaryFeature {
  type: "Feature";
  geometry: { type: string; coordinates: unknown };
  properties: { version: number; version_label: string; source_doc: string };
}
export interface GisStatus {
  boundary: "UNAVAILABLE" | "AVAILABLE";
  boundary_version: string | null;
  parcels_with_geometry: number;
  official_parcels: number;
  spatial_matched: number;
}

export interface ParcelBuilding {
  id: string;
  register_id: string | null;
  name: string | null;
  housing_type: string;
  housing_type_suggested: string | null;
  household_count: number | null;
  dwelling_count: number | null;
  units: { dong: string | null; ho: string | null }[];
}
/** (0012) a linked unit of either population, in the consent screen's row shape (members carry
 *  their own consent) + the owners' display names */
export type VoterUnit = UnitRow & { owners: string[] };
export interface ParcelDetail {
  pnu: string;
  address: string | null;
  jimok: string | null;
  area_m2: string | null;
  has_geometry: boolean;
  status: ParcelStatus;
  partial: boolean;
  buildings: ParcelBuilding[];
  voter_units: VoterUnit[];
}

// ---- queries (keys under ["gis", ...]) ------------------------------------------------------------
export const gisKeys = {
  status: ["gis", "status"] as const,
  boundary: ["gis", "boundary"] as const,
  parcels: ["gis", "parcels"] as const,
  parcel: (pnu: string) => ["gis", "parcel", pnu] as const,
};

export const GIS_REFRESH_DELAY_MS = 250;
let refreshTimer: ReturnType<typeof setTimeout> | null = null;

/**
 * Re-read every parcel's status (and the status counts) after consent edits. Used as the `onSettled`
 * of `useSetConsent` on the map screen, so it runs from the shared queue even when the panel that
 * started the save is gone. Trailing debounce: settles that land close together cause ONE refresh.
 * Module-level on purpose: the timer must outlive any component.
 */
export function scheduleGisRefresh(qc: QueryClient): void {
  if (refreshTimer) clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    refreshTimer = null;
    void qc.invalidateQueries({ queryKey: gisKeys.parcels });
    void qc.invalidateQueries({ queryKey: gisKeys.status });
    // every cached parcel detail too (["gis","parcel",pnu]): a panel that unmounted mid-save must
    // not show the old version/intent from cache when it is opened again
    void qc.invalidateQueries({ queryKey: ["gis", "parcel"] });
  }, GIS_REFRESH_DELAY_MS);
}

export function useGisStatus() {
  return useQuery({
    queryKey: gisKeys.status,
    queryFn: () => apiFetch<GisStatus>("/api/admin/gis/status", { cache: "no-store" }),
    staleTime: 10_000,
    refetchOnWindowFocus: false,
  });
}

export function useBoundary(enabled: boolean) {
  return useQuery({
    queryKey: gisKeys.boundary,
    queryFn: () => apiFetch<BoundaryFeature>("/api/admin/gis/boundary.geojson", { cache: "no-store" }),
    enabled,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
}

/** One request for everything up to the backend cap; parsed once by React Query. */
export function useParcels(enabled: boolean) {
  return useQuery({
    queryKey: gisKeys.parcels,
    queryFn: () => apiFetch<ParcelCollection>(`/api/admin/gis/parcels.geojson?limit=${PARCEL_LIMIT}`, { cache: "no-store" }),
    enabled,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
}

export function useParcelDetail(pnu: string | null) {
  return useQuery({
    queryKey: gisKeys.parcel(pnu ?? ""),
    queryFn: () => apiFetch<ParcelDetail>(`/api/admin/gis/parcels/${pnu}`, { cache: "no-store" }),
    enabled: !!pnu,
    staleTime: 5_000,
    refetchOnWindowFocus: false,
  });
}

// ---- pure helpers ---------------------------------------------------------------------------------
type Pos = number[];

function eachPosition(coords: unknown, fn: (p: Pos) => void) {
  if (!Array.isArray(coords)) return;
  if (typeof coords[0] === "number") fn(coords as Pos);
  else for (const c of coords) eachPosition(c, fn);
}

/** [[minx, miny], [maxx, maxy]] of any GeoJSON geometry, or null when it has no positions. */
export function boundsOf(geometry: { coordinates: unknown } | null | undefined): [[number, number], [number, number]] | null {
  let minx = Infinity;
  let miny = Infinity;
  let maxx = -Infinity;
  let maxy = -Infinity;
  eachPosition(geometry?.coordinates, ([x, y]) => {
    if (x! < minx) minx = x!;
    if (x! > maxx) maxx = x!;
    if (y! < miny) miny = y!;
    if (y! > maxy) maxy = y!;
  });
  return Number.isFinite(minx) ? [[minx, miny], [maxx, maxy]] : null;
}

export function centerOf(geometry: { coordinates: unknown } | null | undefined): [number, number] | null {
  const b = boundsOf(geometry);
  return b ? [(b[0][0] + b[1][0]) / 2, (b[0][1] + b[1][1]) / 2] : null;
}

export type StatusCounts = Record<ParcelStatus, number> & { partial: number; other: number };

export function countByStatus(features: readonly ParcelFeature[]): StatusCounts {
  const out = { partial: 0, other: 0 } as StatusCounts;
  for (const s of PARCEL_STATUSES) out[s] = 0;
  for (const f of features) {
    if (isKnownStatus(f.properties.status)) out[f.properties.status] += 1;
    else out.other += 1;
    if (f.properties.partial) out.partial += 1;
  }
  return out;
}

const norm = (s: string) => s.replace(/\s+/g, "").toLowerCase();

/** 19-digit PNU -> exact match; otherwise every parcel whose address contains the text (spaces ignored). */
export function searchParcels(features: readonly ParcelFeature[], query: string): ParcelFeature[] {
  const q = query.trim();
  if (!q) return [];
  if (/^\d{19}$/.test(q)) return features.filter((f) => f.properties.pnu === q);
  const n = norm(q);
  return features.filter((f) => !!f.properties.address && norm(f.properties.address).includes(n));
}

/** A new collection with some parcels' status replaced; every other feature object is reused. */
export function withStatus(fc: ParcelCollection, overrides: Readonly<Record<string, ParcelStatus>>): ParcelCollection {
  if (Object.keys(overrides).length === 0) return fc;
  return {
    ...fc,
    features: fc.features.map((f) => {
      const s = overrides[f.properties.pnu];
      return s && s !== f.properties.status ? { ...f, properties: { ...f.properties, status: s } } : f;
    }),
  };
}

/**
 * Diagonal-stripe RGBA image for MIXED parcels (fill-pattern). Built from a plain array, no canvas:
 * it works in any environment and is trivially testable.
 */
export function makeStripePattern(size = 16): { width: number; height: number; data: Uint8Array } {
  const hex = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const dark = hex(mapColors.stripeDark);
  const light = hex(mapColors.stripeLight);
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const c = (x + y) % size < size / 2 ? dark : light; // 45 degree bands, tiles seamlessly
      const i = (y * size + x) * 4;
      data[i] = c[0]!;
      data[i + 1] = c[1]!;
      data[i + 2] = c[2]!;
      data[i + 3] = 255;
    }
  }
  return { width: size, height: size, data };
}

/** CSS for legend/list swatches that matches the map pattern. */
export const MIXED_SWATCH_CSS = `repeating-linear-gradient(45deg, ${mapColors.stripeDark} 0 4px, ${mapColors.stripeLight} 4px 8px)`;
