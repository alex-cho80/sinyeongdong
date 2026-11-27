"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { ApiError, apiFetch } from "@/lib/api";
import { OWNERSHIP_CLASS_LABEL, invalidateAssets } from "@/lib/assets";
import { errorMessage } from "@/lib/errors";
import { formatNumber } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";

export interface CoOwnerRefReport {
  district_id: string;
  dry_run: boolean;
  status: string; // ok | partial | stopped | deadline_exceeded | connection_not_ready
  targets: number;
  processed: number;
  found: number;
  no_data: number;
  updated: number;
  would_update: number;
  unchanged: number;
  by_class: Record<string, number>;
  unknown_codes: string[];
  errors: { pnu: string | null; error: string }[];
}

const STATUS_TEXT: Record<string, string> = {
  ok: "완료했습니다.",
  partial: "일부만 처리했습니다. 오류 건수를 확인하세요.",
  stopped: "연결 오류가 반복되어 중단했습니다. 토지대장(V-World) 연결과 공유지연명정보 사용 신청을 확인하세요.",
  deadline_exceeded: "제한 시간을 넘어 일부만 처리했습니다. 다시 실행하세요.",
  connection_not_ready: "토지대장(V-World) 연결을 먼저 저장하고 연결 테스트에 성공해야 합니다(같은 인증키·도메인을 사용합니다).",
};

/**
 * 공유지연명(참고): per 편입 필지, ONLY the number of 공유인 and the 소유구분 class from V-World
 * (공유지연명정보), using the LAND_REGISTER connection. Dry run first. Never creates owners and never
 * changes a rate — the values feed warnings/hints only. ADMIN/SUPER_ADMIN only.
 */
export function CoOwnerRefFetch({ districtId }: { districtId: string }) {
  const qc = useQueryClient();
  const { user } = useSession();
  const [busy, setBusy] = useState<"dry" | "apply" | null>(null);
  const [report, setReport] = useState<CoOwnerRefReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (!hasRole(user, "ADMIN", "SUPER_ADMIN")) return null;

  async function run(apply: boolean) {
    setBusy(apply ? "apply" : "dry");
    setError(null);
    try {
      const q = apply ? "?apply=true" : "";
      const r = await apiFetch<CoOwnerRefReport>(`/api/admin/connections/fetch-co-owner-ref/${encodeURIComponent(districtId)}${q}`, { method: "POST" });
      setReport(r);
      if (apply) invalidateAssets(qc); // land list, validation, consent hints
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 404
          ? "정비구역을 찾을 수 없습니다."
          : e instanceof ApiError && e.status === 409
            ? "구역 동기화가 진행 중입니다. 끝난 뒤 다시 시도하세요."
            : errorMessage(e),
      );
    } finally {
      setBusy(null);
    }
  }

  const classes = report ? Object.entries(report.by_class) : [];
  return (
    <section aria-labelledby="co-owner-ref-h" className="space-y-2 rounded-md border border-border bg-muted/40 p-4 text-sm">
      <h4 id="co-owner-ref-h" className="font-semibold">
        공유지연명(참고)
      </h4>
      <p className="text-muted-foreground">
        편입 필지마다 공유인 수와 소유구분(개인·법인·국유지 등)만 가져옵니다. 소유자를 만들지 않고 이름·주소·지분은 받지도 저장하지도 않습니다. 동의율 계산에는 쓰지
        않으며, 공유자 수가 다르거나 국·공유지인데 개인 소유자로 지정된 경우 경고만 보여 줍니다.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" disabled={busy !== null} onClick={() => run(false)}>
          {busy === "dry" ? "확인 중…" : "공유지연명 미리 확인 (저장 안 함)"}
        </Button>
        <Button type="button" size="sm" disabled={busy !== null || !report || report.dry_run === false} onClick={() => run(true)}>
          {busy === "apply" ? "저장 중…" : "참고값 저장"}
        </Button>
      </div>
      {error && (
        <p role="alert" className="font-medium text-danger">
          {error}
        </p>
      )}
      {report && (
        <div data-testid="co-owner-ref-report" aria-live="polite" className="space-y-1">
          <p className="font-medium">
            {report.dry_run ? "미리 확인 결과" : "저장 결과"}: {STATUS_TEXT[report.status] ?? report.status}
          </p>
          <p className="tabular-nums">
            대상 {formatNumber(report.targets)} · 자료 있음 {formatNumber(report.found)} · 자료 없음 {formatNumber(report.no_data)} ·{" "}
            {report.dry_run ? `저장 예정 ${formatNumber(report.would_update)}` : `저장 ${formatNumber(report.updated)}`} · 변경 없음 {formatNumber(report.unchanged)} · 오류{" "}
            {formatNumber(report.errors.length)}
          </p>
          {classes.length > 0 && (
            <p className="text-xs">
              소유구분: {classes.map(([k, n]) => `${OWNERSHIP_CLASS_LABEL[k] ?? k} ${formatNumber(n)}`).join(" · ")}
            </p>
          )}
          {report.unknown_codes.length > 0 && <p className="text-xs text-consent-pending-text">알 수 없는 소유구분 코드: {report.unknown_codes.join(", ")}</p>}
        </div>
      )}
    </section>
  );
}
