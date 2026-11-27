"use client";

/**
 * Compact 목표 동의율 summary for the admin 종합 대시보드 (item N). Self-contained (its own query,
 * GET /api/admin/policies, readable by every admin role) so DashboardView only imports it. The
 * link to the settings card is shown to SUPER_ADMIN only (the settings screen is theirs).
 */
import Link from "next/link";
import { Target } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";
import { usePolicies } from "@/lib/settings";
import { lawRefText, rowTarget, targetState } from "@/lib/targetRate";

const LINK = "inline-flex min-h-11 items-center rounded-md border border-input bg-surface px-4 text-sm font-semibold hover:bg-muted";

export function TargetRateSummary() {
  const { user } = useSession();
  const isSuper = hasRole(user, "SUPER_ADMIN");
  const q = usePolicies();

  if (q.isLoading) return <Skeleton className="h-20 w-full rounded-xl" />;
  if (q.error || !q.data) {
    return (
      <p data-testid="target-summary" className="rounded-xl border border-pub-border bg-pub-surface px-4 py-3 text-sm text-pub-muted">
        목표 동의율 정보를 불러오지 못했습니다.
      </p>
    );
  }
  const { approved, pending } = targetState(q.data);
  const refs = approved?.law_refs ?? [];

  return (
    <section aria-labelledby="dash-target" data-testid="target-summary" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-pub-border bg-pub-surface px-4 py-3 shadow-sm">
      <div className="flex min-w-0 items-start gap-3">
        <Target aria-hidden="true" className="mt-1 h-5 w-5 shrink-0 text-pub-accent" />
        <div className="min-w-0">
          <h2 id="dash-target" className="text-sm font-semibold text-pub-muted">
            목표 동의율
          </h2>
          {approved ? (
            <>
              <p className="text-xl font-bold tabular-nums text-pub-ink">{rowTarget(approved)}</p>
              <p className="text-xs text-pub-muted">
                정책 버전 {approved.version} · 승인 {formatDate(approved.approved_at)}
                {refs.length > 0 && ` · 근거 ${lawRefText(refs[0]!)}${refs.length > 1 ? ` 외 ${refs.length - 1}건` : ""}`}
              </p>
            </>
          ) : (
            <p className="font-semibold text-pub-ink">목표 동의율이 아직 설정되지 않았습니다</p>
          )}
          {pending && (
            <p className="mt-0.5 text-xs font-medium text-consent-pending-text">
              승인 대기 중인 초안: 정책 버전 {pending.version} ({rowTarget(pending)})
            </p>
          )}
        </div>
      </div>
      {isSuper ? (
        <Link href="/admin/settings#target-rate" className={LINK}>
          {approved ? "목표 동의율 보기·수정" : "설정하기"}
        </Link>
      ) : (
        <span className="text-xs text-pub-muted">목표 동의율은 최고관리자가 시스템 설정에서 정합니다.</span>
      )}
    </section>
  );
}
