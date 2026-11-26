import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "./api";

export interface DashConnection {
  service_kind: string;
  status: "CONNECTED" | "ERROR" | "NOT_CONFIGURED";
  last_sync_at: string | null;
  last_error: string | null;
}

export interface DashSnapshot {
  as_of: string | null;
  created_at: string;
  policy_version: number;
  provisional: boolean | null;
  denominator: number | null;
  intent_rate: number | null;
  official_rate: number | null;
  target_reached: boolean | null;
  counts_by_intent: Record<string, number> | null;
  unverified_asset_count: number | null;
}

export interface Dashboard {
  connections: DashConnection[];
  counts_by_source: Record<"MOCK" | "IMPORT" | "API" | "MANUAL", number>;
  counts_by_source_detail: { parcels: Record<string, number>; buildings: Record<string, number> };
  unclassified_buildings: number;
  unmatched_parcels: number;
  boundary: "AVAILABLE" | "UNAVAILABLE";
  latest_snapshot: DashSnapshot | null;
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
