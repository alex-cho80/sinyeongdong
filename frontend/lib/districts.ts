import { useQuery } from "@tanstack/react-query";
import { ApiError, apiFetch } from "./api";
import { detailCode } from "./connections";
import { errorMessage } from "./errors";

export interface District {
  id: string;
  name: string;
  designation_notice: string | null;
  change_notice: string | null;
  boundary_status: string;
  created_at: string;
  updated_at: string;
  /** 편입 필지 목록: where it came from (set by the list import) */
  parcel_list_source: string | null;
  /** UNCONFIRMED until a SUPER_ADMIN records the 구청's confirmation; a new list import resets it */
  parcel_list_status: "UNCONFIRMED" | "CONFIRMED";
  parcel_list_confirmed_by: string | null;
  parcel_list_confirmed_by_email: string | null;
  parcel_list_confirmed_at: string | null;
  parcel_list_confirm_note: string | null;
  parcel_count: number;
}

export const PARCEL_LIST_NOTE_MAX = 500;

const PARCEL_LIST_MESSAGES: Record<string, string> = {
  parcel_list_empty: "편입 필지 목록이 아직 없어 확인을 기록할 수 없습니다. 먼저 목록을 가져오세요.",
  parcel_list_already_confirmed: "이미 구청 확인이 기록되어 있습니다. 화면을 새로고침해 주세요.",
  parcel_list_not_confirmed: "구청 확인이 기록되어 있지 않습니다. 화면을 새로고침해 주세요.",
};

export function parcelListErrorMessage(e: unknown): string {
  const code = detailCode(e);
  if (code && PARCEL_LIST_MESSAGES[code]) return PARCEL_LIST_MESSAGES[code]!;
  return errorMessage(e);
}

export const confirmParcelList = (districtId: string, note: string) =>
  apiFetch<District>(`/api/admin/districts/${encodeURIComponent(districtId)}/parcel-list/confirm`, { method: "PUT", body: { note } });

export const unconfirmParcelList = (districtId: string, note: string | null) =>
  apiFetch<District>(`/api/admin/districts/${encodeURIComponent(districtId)}/parcel-list/unconfirm`, {
    method: "PUT",
    body: note ? { note } : {},
  });

export interface GisStatus {
  boundary: "AVAILABLE" | "UNAVAILABLE";
  boundary_version: string | null;
  parcels_with_geometry: number;
  official_parcels: number;
  spatial_matched: number;
}

export const DISTRICTS_KEY = ["admin", "districts"] as const;
export const gisStatusKey = (districtId: string | undefined) => ["admin", "gis-status", districtId ?? "none"] as const;

export const useDistricts = () => useQuery({ queryKey: DISTRICTS_KEY, queryFn: () => apiFetch<District[]>("/api/admin/districts") });

/** Boundary / official-parcel counts of a district. 404 (map feature off) -> null instead of an error. */
export const useGisStatus = (districtId: string | undefined) =>
  useQuery({
    queryKey: gisStatusKey(districtId),
    enabled: !!districtId,
    queryFn: async () => {
      try {
        return await apiFetch<GisStatus>(`/api/admin/gis/status?district_id=${encodeURIComponent(districtId!)}`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });

/** Allowed coordinate systems for a boundary file (backend ALLOWED_EPSG). */
export const CRS_OPTIONS: { value: number; label: string }[] = [
  { value: 4326, label: "EPSG:4326 (WGS84 경위도)" },
  { value: 5179, label: "EPSG:5179 (UTM-K, 전국 통합 · 동부 지역 권장)" },
  { value: 5186, label: "EPSG:5186 (중부원점 GRS80, 북쪽(Y)이 먼저)" },
  { value: 5174, label: "EPSG:5174 (중부원점 Bessel, 북쪽(Y)이 먼저)" },
  { value: 5181, label: "EPSG:5181 (중부원점 Daum, 북쪽(Y)이 먼저)" },
];

const GIS_MESSAGES: Record<string, string> = {
  coordinates_out_of_range: "좌표가 대한민국 범위를 벗어났습니다. 좌표계(CRS) 선택이 파일과 맞는지 확인하세요.",
  axis_order_suspected: "좌표의 축 순서(X/Y)가 뒤바뀐 것 같습니다. 5186·5174·5181은 북쪽(Y)이 먼저입니다. 동부 지역 파일은 5179 또는 4326을 선택해 보세요.",
  invalid_geometry: "도형이 올바르지 않습니다(자기 교차 등). GIS 프로그램에서 도형을 수정한 뒤 다시 올려 주세요.",
  empty_geometry: "도형이 비어 있습니다.",
  unsupported_geometry: "Polygon 또는 MultiPolygon 도형만 사용할 수 있습니다.",
  single_feature_required: "경계 파일에는 하나의 도형(Feature)만 있어야 합니다.",
  too_many_vertices: "꼭짓점이 너무 많습니다. 도형을 단순화한 뒤 다시 올려 주세요.",
  invalid_geojson: "GeoJSON 형식이 올바르지 않습니다.",
  invalid_json: "JSON 형식이 올바르지 않습니다.",
  crs_requires_declared_epsg: "파일에 좌표계가 표시되어 있습니다. 같은 좌표계를 선택해 주세요.",
  crs_mismatch: "파일에 표시된 좌표계와 선택한 좌표계가 다릅니다.",
  unsupported_crs: "지원하지 않는 좌표계입니다.",
  unsupported_epsg: "지원하지 않는 좌표계입니다. 목록에서 선택해 주세요.",
  version_exists: "이미 같은 버전 이름의 경계가 있습니다. 다른 버전 이름을 입력하세요.",
  invalid_version: "버전 이름을 입력하세요.",
  invalid_source_doc: "출처 문서를 입력하세요.",
  district_not_found: "정비구역 정보를 찾을 수 없습니다. 구역 정보를 먼저 저장하세요.",
  district_id_required: "정비구역이 여러 개입니다. 구역을 지정해 주세요.",
};

export function gisErrorMessage(e: unknown): string {
  if (e instanceof ApiError && e.status === 413) return "파일이 너무 큽니다. (최대 10 MB)";
  const code = detailCode(e);
  if (code && GIS_MESSAGES[code]) return GIS_MESSAGES[code]!;
  return errorMessage(e);
}
