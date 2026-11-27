"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ApiError, apiFetch } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { gisKeys } from "@/lib/gis";
import { formatNumber } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";

export interface ShapeReport {
  district_id: string;
  dry_run: boolean;
  status: string; // ok | partial | stopped | deadline_exceeded | connection_not_ready
  targets: number;
  processed: number;
  updated: number;
  would_update: number;
  unchanged: number;
  not_found: number;
  kept_file: number;
  invalid: { pnu: string; code: string }[];
  area_warnings: { pnu: string; register_m2: number; polygon_m2: number }[];
  errors: { pnu: string | null; error: string }[];
}

const INVALID_TEXT: Record<string, string> = {
  axis_order_suspected: "축 순서가 뒤바뀐 것으로 보임",
  coordinates_out_of_range: "대한민국 범위를 벗어남",
  invalid_geometry: "도형이 올바르지 않음",
  empty_geometry: "도형이 비어 있음",
  unsupported_geometry: "면(Polygon)이 아님",
};

const STATUS_TEXT: Record<string, string> = {
  ok: "완료했습니다.",
  partial: "일부만 처리했습니다. 아래 항목을 확인하세요.",
  stopped: "연결 오류가 반복되어 중단했습니다. 토지대장(V-World) 연결과 2D 데이터 API 사용 신청을 확인하세요.",
  deadline_exceeded: "제한 시간을 넘어 일부만 처리했습니다. 다시 실행하세요.",
  connection_not_ready: "토지대장(V-World) 연결을 먼저 저장하고 연결 테스트에 성공해야 합니다(같은 인증키·도메인을 사용합니다).",
};

/**
 * 필지 모양 가져오기: polygons of the 편입 필지 from the V-World 2D 데이터 API (연속지적도), using the
 * LAND_REGISTER connection's key + domain. Dry run first; nothing is saved until 가져와서 저장.
 * The polygons are parcel outlines, never the official district boundary. ADMIN/SUPER_ADMIN only.
 */
export function ParcelShapeFetch({ districtId }: { districtId: string }) {
  const qc = useQueryClient();
  const { user } = useSession();
  const [busy, setBusy] = useState<"dry" | "apply" | null>(null);
  const [report, setReport] = useState<ShapeReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!hasRole(user, "ADMIN", "SUPER_ADMIN")) return null;

  async function run(apply: boolean) {
    setBusy(apply ? "apply" : "dry");
    setError(null);
    try {
      const q = apply ? "?apply=true" : "";
      const r = await apiFetch<ShapeReport>(`/api/admin/gis/fetch-parcel-shapes/${encodeURIComponent(districtId)}${q}`, { method: "POST" });
      setReport(r);
      if (apply) {
        void qc.invalidateQueries({ queryKey: gisKeys.parcels });
        void qc.invalidateQueries({ queryKey: gisKeys.status });
      }
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 404
          ? "지도 기능이 꺼져 있거나 정비구역을 찾을 수 없습니다."
          : e instanceof ApiError && e.status === 409
            ? "구역 동기화가 진행 중입니다. 끝난 뒤 다시 시도하세요."
            : errorMessage(e),
      );
    } finally {
      setBusy(null);
    }
  }

  return (
    <section aria-labelledby="shape-fetch-h" className="space-y-2 rounded-md border border-border bg-surface p-4 text-sm">
      <h3 id="shape-fetch-h" className="font-semibold">
        필지 모양 가져오기 (V-World 연속지적도)
      </h3>
      <p className="text-muted-foreground">
        편입 필지마다 지적도의 필지 윤곽을 가져와 지도에 표시합니다. 필지 윤곽은 공식 정비구역 경계가 아닙니다. 파일로 올린 도형은 바꾸지 않으며,
        대장 면적과 10% 넘게 다르면 경고만 보여 줍니다(대장 면적은 바꾸지 않음). 토지대장(V-World) 연결의 인증키·도메인을 사용합니다.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" disabled={busy !== null} onClick={() => run(false)}>
          {busy === "dry" ? "확인 중…" : "미리 확인 (저장 안 함)"}
        </Button>
        <Button type="button" size="sm" disabled={busy !== null || !report || report.dry_run === false} onClick={() => run(true)}>
          {busy === "apply" ? "저장 중…" : "가져와서 저장"}
        </Button>
      </div>
      {error && (
        <p role="alert" className="font-medium text-danger">
          {error}
        </p>
      )}
      {report && (
        <div data-testid="shape-report" aria-live="polite" className="space-y-1">
          <p className="font-medium">
            {report.dry_run ? "미리 확인 결과" : "저장 결과"}: {STATUS_TEXT[report.status] ?? report.status}
          </p>
          <p className="tabular-nums">
            대상 {formatNumber(report.targets)} · {report.dry_run ? `저장 예정 ${formatNumber(report.would_update)}` : `저장 ${formatNumber(report.updated)}`} · 변경 없음{" "}
            {formatNumber(report.unchanged)} · 결과 없음 {formatNumber(report.not_found)} · 파일 도형 유지 {formatNumber(report.kept_file)} · 오류{" "}
            {formatNumber(report.errors.length)}
          </p>
          {report.invalid.length > 0 && (
            <ul className="list-disc pl-5">
              {report.invalid.slice(0, 20).map((x) => (
                <li key={x.pnu}>
                  {x.pnu}: {INVALID_TEXT[x.code] ?? x.code} (저장 안 함)
                </li>
              ))}
            </ul>
          )}
          {report.area_warnings.length > 0 && (
            <ul className="list-disc pl-5 text-consent-pending-text">
              {report.area_warnings.slice(0, 20).map((w) => (
                <li key={w.pnu}>
                  {w.pnu}: 대장 면적 {formatNumber(w.register_m2)}㎡ · 도형 면적 {formatNumber(w.polygon_m2)}㎡ (10% 넘게 다름)
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
