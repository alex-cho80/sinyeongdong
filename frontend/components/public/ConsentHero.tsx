import { Inbox, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import {
  formatNumber,
  formatPercent,
  formatTargetPercent,
  targetAriaText,
  isSuppressed,
  POPULATION_BASIS,
  POPULATION_TITLE,
  type PolicyTarget,
  type PopulationSummary,
} from "@/lib/public";
import { cn } from "@/lib/utils";

/** (K) Three different things a missing rate can mean — said in words, never as 0%. */
export type RateState = "rate" | "empty" | "withheld" | "unverified";

export const HEADLINE: Record<Exclude<RateState, "rate">, string> = {
  empty: "아직 자료 없음",
  withheld: "일부 집계 비공개",
  unverified: "산정 불가(검증 전)",
};
export const withheldReason = (minCell = 5) => `${minCell} 미만 구간이 있어 비율을 표시하지 않습니다.`;
export const WITHHELD_REASON = withheldReason(5);
export const TARGET_PENDING = "목표 동의율은 정책 승인 후 표시됩니다";

const pctOf = (r: number) => Math.min(100, Math.max(0, Math.round(r * 1000) / 10));

export function EmptyHint() {
  return (
    <div data-testid="empty-state" className="flex items-start gap-3 rounded-xl border border-dashed border-pub-border bg-pub-bg p-4">
      <Inbox aria-hidden="true" className="mt-0.5 h-6 w-6 shrink-0 text-pub-accent" />
      <div>
        <p className="font-semibold text-pub-ink">아직 집계할 자료가 없습니다</p>
        <p className="mt-1 text-base leading-relaxed text-pub-muted">
          동의 대상(소유자)이 등록되면 동의율이 여기에 표시됩니다. 필지·건축물 규모는 ‘자세한 현황 보기’에서 먼저 확인할 수 있습니다.
        </p>
      </div>
    </div>
  );
}

/** One thick bar: the 달성 fill and (only with an approved target) the 목표 marker. */
function AchievedBar({ rate, target, label }: { rate: number; target: PolicyTarget | null; label: string }) {
  const pct = pctOf(rate);
  const tPct = target ? pctOf(target.num / target.den) : null;
  return (
    <div className={cn("relative", tPct !== null ? "mb-9 mt-6" : "mt-6")}>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-valuetext={`${formatPercent(rate)}${target ? `, ${targetAriaText(target)}` : ""}`}
        className="h-6 w-full overflow-hidden rounded-full bg-slate-200 ring-1 ring-inset ring-pub-border"
      >
        <div className="h-full rounded-full bg-pub-accent" style={{ width: `${pct}%` }} />
      </div>
      {target && tPct !== null && (
        <div data-testid="target-marker" className="absolute -bottom-1.5 -top-1.5" style={{ left: `${tPct}%` }}>
          <div aria-hidden="true" className="-ml-[1.5px] h-full w-[3px] rounded-full bg-pub-navy" />
          <p
            className={cn(
              "absolute top-full mt-1 whitespace-nowrap text-sm font-semibold text-pub-navy",
              // keep the label inside the card at either end (no horizontal scroll)
              tPct > 80 ? "right-0" : tPct < 20 ? "left-0" : "-translate-x-1/2",
            )}
          >
            목표 {formatTargetPercent(target)}
          </p>
        </div>
      )}
    </div>
  );
}

/**
 * (M, 0012) One rate card per population — 건물 동의율 / 토지 동의율, side by side, never combined: the
 * 달성 figure (the 의사 확인 기준 rate, labelled 잠정 while provisional; the 공식 rate only when the
 * result is OFFICIAL with a number) and this population's 목표 (only an approved target from the API).
 * A gap / 도달 line only for an OFFICIAL figure — a provisional number never gets a 달성/미달 verdict.
 */
export function ConsentHero({ data, intentState, minCell = 5 }: { data: PopulationSummary; intentState: RateState; minCell?: number }) {
  const status = data.status;
  const title = POPULATION_TITLE[data.population];
  const hid = `achieved-h-${data.population}`;
  const unavailable = status === "UNAVAILABLE";
  const officialRate = status === "OFFICIAL" ? data.official_rate : null;
  const intentRate = unavailable ? null : data.intent_rate;
  const figure = officialRate ?? intentRate;
  const state: RateState = figure !== null ? "rate" : intentState === "rate" ? "unverified" : intentState;
  const target = data.target ?? null;
  const basis = officialRate !== null ? "공식 동의율" : status === "PROVISIONAL" ? "의사 확인 기준 · 잠정" : "의사 확인 기준";
  // PROVISIONAL reasons, and the reason an outdated result is unavailable (재계산 전)
  const reasons = status !== "OFFICIAL" ? (data.provisional_reasons ?? []) : [];
  const agreeVisible = !isSuppressed(data.counts.agree) && data.counts.agree > 0 ? data.counts.agree : null;
  const band = state === "withheld" ? (data.intent_rate_band ?? null) : null;
  const reason =
    state === "withheld" ? withheldReason(minCell) : state === "unverified" ? (unavailable ? "대상 확정 전입니다." : "현재 산정할 수 없습니다.") : null;

  let verdict: ReactNode = null;
  if (figure !== null && target) {
    if (officialRate !== null) {
      const t = target.num / target.den;
      const reached =
        data.additional_needed === 0 ||
        (data.additional_needed === null && (target.op === "GT" ? officialRate > t : officialRate >= t));
      const gap = (t - officialRate) * 100;
      verdict = (
        <p data-testid="target-gap" className="text-lg font-bold text-pub-navy">
          {reached
            ? "목표 동의율에 도달했습니다 (공식)"
            : `목표까지 ${gap < 0.05 ? "0.1%p 미만" : `${gap.toFixed(1)}%p`}`}
          {!reached && data.additional_needed !== null && data.additional_needed > 0 && (
            <span className="ml-2 text-base font-semibold text-pub-muted">추가 동의 {formatNumber(data.additional_needed)}건 필요</span>
          )}
        </p>
      );
    } else {
      verdict = (
        <p data-testid="provisional-no-verdict" className="text-base leading-relaxed text-pub-muted">
          잠정 수치라 목표 도달 여부는 판단하지 않습니다. 공식 동의율이 확정되면 표시합니다.
        </p>
      );
    }
  }

  return (
    <section
      aria-labelledby={hid}
      data-testid={`hero-${data.population}`}
      className="rounded-2xl border border-pub-border border-t-4 border-t-pub-accent bg-pub-surface p-5 shadow-sm sm:p-6"
    >
      <div className={cn("grid gap-5", target && "sm:grid-cols-[minmax(0,1fr)_auto] sm:items-end sm:gap-6")}>
        <div className="min-w-0">
          <h2 id={hid} className="text-lg font-bold text-pub-ink sm:text-xl">
            {title}
          </h2>
          <p className="text-sm text-pub-muted">{POPULATION_BASIS[data.population]} · 달성 동의율</p>
          {figure !== null ? (
            <p data-testid={`hero-figure-${data.population}`} className="mt-3 text-5xl font-bold leading-none tracking-tight tabular-nums text-pub-navy sm:text-6xl">{formatPercent(figure)}</p>
          ) : (
            <p data-testid="hero-headline" className="mt-3 text-4xl font-bold text-pub-muted">
              {HEADLINE[state as Exclude<RateState, "rate">]}
            </p>
          )}
          <p data-testid="achieved-basis" className="mt-2 text-base font-semibold text-pub-muted">
            {basis}
            {officialRate !== null && intentRate !== null && (
              <span className="font-normal"> · 의사 확인 기준 {formatPercent(intentRate)}</span>
            )}
          </p>
          {status === "OFFICIAL" && officialRate === null && figure !== null && (
            <p className="mt-1 text-base text-pub-muted">공식 동의율은 일부 집계 비공개로 표시하지 않습니다.</p>
          )}
        </div>

        {target && (
          <div data-testid={`target-block-${data.population}`} className="border-t border-pub-border pt-4 sm:border-l sm:border-t-0 sm:pl-6 sm:pt-0 sm:text-right">
            <h3 className="text-base font-bold text-pub-ink">목표</h3>
            <p data-testid={`target-percent-${data.population}`} className="mt-2 text-4xl font-bold tabular-nums tracking-tight text-pub-ink">
              {formatTargetPercent(target)}
            </p>
            <p className="mt-2 text-base font-semibold text-pub-muted">승인된 정책 기준</p>
          </div>
        )}
      </div>

      {figure !== null && <AchievedBar rate={figure} target={target} label={title} />}

      {(verdict || reason || (state === "withheld" && (agreeVisible !== null || band !== null))) && (
        <div className="mt-4 space-y-2">
          {verdict}
          {reason && <p className="text-base leading-relaxed text-pub-muted">{reason}</p>}
          {state === "withheld" && agreeVisible !== null && (
            <p data-testid="visible-agree" className="text-2xl font-bold tabular-nums text-pub-navy">
              동의 확인 {formatNumber(agreeVisible)}건
            </p>
          )}
          {band !== null && (
            <div data-testid="rate-band" className="rounded-xl bg-pub-bg px-4 py-3">
              <p className="text-2xl font-bold tabular-nums text-pub-navy">
                {band}% 이상 <span className="text-base font-semibold text-pub-muted">의사 확인 기준</span>
              </p>
              <p className="mt-1 text-base leading-relaxed text-pub-muted">
                가려진 집계를 가장 크게 잡아 계산한 최솟값입니다. 정확한 비율이 아닙니다.
              </p>
            </div>
          )}
        </div>
      )}

      {state === "empty" && (
        <div className="mt-5">
          <EmptyHint />
        </div>
      )}

      {reasons.length > 0 && (
        <div data-testid="provisional-reasons" className="mt-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-base text-amber-900">
          <p className="flex items-center gap-1.5 font-semibold">
            <TriangleAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
            공식 동의율이 아닌 이유
          </p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        </div>
      )}

      {!target && (
        <p data-testid={`target-pending-${data.population}`} className="mt-5 flex items-center gap-1.5 border-t border-pub-border pt-4 text-base text-pub-muted">
          <Info aria-hidden="true" className="h-4 w-4 shrink-0" />
          {data.population === "LAND" ? "토지 목표 동의율은 정책에서 정해지면 표시됩니다" : TARGET_PENDING}
        </p>
      )}
    </section>
  );
}
