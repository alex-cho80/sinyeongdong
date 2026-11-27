"use client";

/**
 * (0012) The two consent rates side by side — 건물 동의율 and 토지 동의율 — each with its own counts
 * (derived unit results), rates, 잠정/공식 badge and target verdict. Never combined; null is "산정 불가"
 * (never 0%); unknown counts stay "—".
 */
import { INTENTS, INTENT_LABEL, RATE_LABEL, type ConsentSummary, type RateSummary } from "@/lib/consents";
import { formatPercent } from "@/lib/public";
import { cn } from "@/lib/utils";

const DOT: Record<string, string> = {
  AGREE: "bg-consent-agree",
  DISAGREE: "bg-consent-disagree",
  PENDING: "bg-consent-pending",
  UNKNOWN: "bg-consent-unknown",
};

const pct = (r: number | null) => (r === null ? null : formatPercent(r));

function targetText(t: RateSummary["target"]): string {
  if (!t) return "목표 미설정";
  const p = (t.num * 100) / t.den;
  return `목표 ${Number.isInteger(p) ? p : (Math.round(p * 10) / 10).toFixed(1)}% ${t.op === "GT" ? "초과" : "이상"}`;
}

function RateBlock({ label, rate }: { label: string; rate: RateSummary | null }) {
  const id = `rate-${label.replace(/[^0-9A-Za-z가-힣]+/g, "-")}`;
  const provisional = rate ? rate.provisional : true;
  return (
    <section aria-labelledby={id} data-testid={`rate-block-${rate?.population ?? label}`} className="space-y-3 rounded-lg border border-border bg-surface p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={id} className="text-base font-semibold">
          {label}
        </h2>
        <span className={cn("rounded-full px-2.5 py-0.5 text-xs font-semibold", provisional ? "bg-consent-pending-soft text-consent-pending-text" : "bg-consent-agree-soft text-consent-agree-text")}>
          {provisional ? "잠정" : "공식"}
        </span>
      </div>
      {!rate ? (
        <p className="text-sm text-muted-foreground">재계산 전이거나 이전 결과라 산정할 수 없습니다.</p>
      ) : (
        <>
          <ul aria-label={`${label} 현황`} className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {INTENTS.map((i) => (
              <li key={i} className="rounded-md border border-border p-2">
                <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
                  <span aria-hidden="true" className={cn("h-2 w-2 rounded-full", DOT[i])} />
                  <span>{INTENT_LABEL[i]}</span>
                </div>
                <p className="mt-0.5 text-xl font-bold tabular-nums" data-testid={`summary-${rate.population}-${i}`}>
                  {rate.counts[i] ?? "—"}
                </p>
              </li>
            ))}
          </ul>
          <dl className="grid grid-cols-2 gap-2 text-sm">
            <div>
              <dt className="text-xs text-muted-foreground">의사 확인 기준</dt>
              <dd className="text-2xl font-bold tabular-nums text-primary" data-testid={`intent-rate-${rate.population}`}>
                {pct(rate.intentRate) ?? <span className="text-lg text-muted-foreground">산정 불가</span>}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">공식{provisional ? "(잠정)" : ""} 동의율</dt>
              <dd className="text-2xl font-bold tabular-nums" data-testid={`official-rate-${rate.population}`}>
                {pct(rate.officialRate) ?? <span className="text-lg text-muted-foreground">산정 불가</span>}
              </dd>
            </div>
          </dl>
          <p className="text-xs text-muted-foreground">
            {targetText(rate.target)} ·{" "}
            {provisional
              ? "잠정 집계입니다. 목표 충족 여부는 판정하지 않습니다."
              : rate.targetReached
                ? "목표 달성"
                : rate.target
                  ? `목표까지 ${rate.additionalNeeded ?? "—"}명(단위) 더 필요`
                  : "목표가 없어 판정하지 않습니다."}
            {(rate.jointPartial ?? 0) > 0 && ` · 공유 대상 중 기준 미달 ${rate.jointPartial}건(동의율 미반영)`}
          </p>
        </>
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
  /** a change is still being saved: the figures change when the server answers */
  syncing?: boolean;
}) {
  return (
    <div className="space-y-2" aria-busy={loading || syncing || undefined}>
      <div className="grid gap-3 lg:grid-cols-2">
        <RateBlock label={RATE_LABEL.BUILDING} rate={summary?.building ?? null} />
        <RateBlock label={RATE_LABEL.LAND} rate={summary?.land ?? null} />
      </div>
      <p className="text-xs text-muted-foreground">
        {syncing ? "저장 중인 변경이 있습니다. 저장이 끝나면 서버 집계로 바뀝니다. " : ""}
        두 동의율은 따로 계산하며 합치지 않습니다.
        {summary?.asOf ? ` (기준일 ${summary.asOf})` : ""}
      </p>
    </div>
  );
}
