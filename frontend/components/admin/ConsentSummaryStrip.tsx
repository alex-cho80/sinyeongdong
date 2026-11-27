"use client";

import { INTENTS, INTENT_LABEL, type ConsentSummary } from "@/lib/consents";
import { formatPercent } from "@/lib/public";
import { cn } from "@/lib/utils";

const DOT: Record<string, string> = {
  AGREE: "bg-consent-agree",
  DISAGREE: "bg-consent-disagree",
  PENDING: "bg-consent-pending",
  UNKNOWN: "bg-consent-unknown",
};

function RateCard({
  label,
  basis,
  rate,
  badge,
}: {
  label: string;
  basis: string;
  rate: number | null;
  badge?: "잠정" | "공식";
}) {
  const id = `rate-${label.replace(/[^0-9A-Za-z가-힣]+/g, "-")}`;
  return (
    <section aria-labelledby={id} className="rounded-lg border border-border bg-surface p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={id} className="text-sm font-semibold">
          {label}
        </h2>
        {badge && (
          <span
            className={cn(
              "rounded-full px-2.5 py-0.5 text-xs font-semibold",
              badge === "잠정" ? "bg-consent-pending-soft text-consent-pending-text" : "bg-consent-agree-soft text-consent-agree-text",
            )}
          >
            {badge}
          </span>
        )}
      </div>
      <p className="mt-1 text-xs text-muted-foreground">{basis}</p>
      {/* null means "cannot be computed": never rendered as 0% */}
      {rate === null ? (
        <p className="mt-2 text-xl font-bold text-muted-foreground">산정 불가</p>
      ) : (
        <p className="mt-2 text-2xl font-bold tabular-nums text-primary">{formatPercent(rate)}</p>
      )}
    </section>
  );
}

export function ConsentSummaryStrip({
  summary,
  loading,
  syncing,
}: {
  summary: ConsentSummary | null | undefined;
  loading?: boolean;
  /** an optimistic change is still being saved: counts are provisional until the server answers */
  syncing?: boolean;
}) {
  const provisional = summary ? summary.provisional : true;
  return (
    <div className="space-y-3" aria-busy={loading || syncing || undefined}>
      <ul aria-label="동의 현황" className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {INTENTS.map((i) => (
          <li key={i} className="rounded-lg border border-border bg-surface p-3 shadow-sm">
            <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
              <span aria-hidden="true" className={cn("h-2.5 w-2.5 rounded-full", DOT[i])} />
              <span>{INTENT_LABEL[i]}</span>
            </div>
            <p className="mt-1 text-2xl font-bold tabular-nums" data-testid={`summary-${i}`}>
              {summary?.counts[i] ?? "—"}
            </p>
            {i === "AGREE" && (summary?.agreeIncompleteJoint ?? 0) > 0 && (
              <p data-testid="summary-agree-incomplete" className="mt-1 text-xs text-consent-pending-text">
                이 중 공유자 동의 확인 중 {summary!.agreeIncompleteJoint}건 (동의율 미반영)
              </p>
            )}
          </li>
        ))}
      </ul>
      <div className="grid gap-3 md:grid-cols-2">
        <RateCard label="의사 확인 기준 동의율" basis="동의 의사가 확인된 비율 (동의서 검증 여부와 무관)" rate={summary?.intentRate ?? null} />
        <RateCard
          label="공식(잠정) 동의율"
          basis="동의서 검증까지 끝난 동의만 반영한 비율"
          rate={summary?.officialRate ?? null}
          badge={provisional ? "잠정" : "공식"}
        />
      </div>
      <p className="text-xs text-muted-foreground">
        {syncing ? "저장 중인 변경이 있어 건수를 임시로 반영했습니다. 저장이 끝나면 서버 집계로 바뀝니다. " : ""}
        {provisional
          ? "잠정 집계입니다. 기준 확정 전이므로 목표 충족 여부는 판정하지 않습니다."
          : summary?.targetReached
            ? "목표 달성"
            : "목표에 아직 도달하지 않았습니다."}
        {summary?.asOf ? ` (기준일 ${summary.asOf})` : ""}
      </p>
    </div>
  );
}
