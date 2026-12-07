import { Inbox, Info } from "lucide-react";
import type { ReactNode } from "react";
import {
  formatNumber,
  formatPercent,
  formatTargetPercent,
  interimTargetOf,
  lowerBoundRate,
  stagedTargetAriaText,
  targetAriaText,
  isSuppressed,
  populationBasis,
  POPULATION_TITLE,
  type OfficialStatus,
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
export const LAND_TARGET_PENDING = "토지 목표 동의율은 정책에서 정해지면 표시됩니다";
/** (0013) a 토지 동의율 with no unit at all (no building-less parcel has an owner yet): 산정 불가, never 0% */
export const LAND_NONE_HEADLINE = "산정 불가";
export const LAND_NONE_REASON = "건물이 없는 토지에 지정된 소유자가 아직 없어 토지 동의율을 계산할 수 없습니다.";

/** (0012) the verdict only for an OFFICIAL figure; otherwise this line says why there is none. (S) A provisional
 *  figure with a target gets no line at all: the 잠정 chip already says it (the public page keeps it short). */
export const NO_VERDICT = {
  officialWithheld: "공식 동의율이 비공개라 목표 도달 여부는 판단하지 않습니다.",
  noTarget: "목표가 정해지지 않아 도달 여부는 판단하지 않습니다.",
  noFigure: "동의율이 없어 목표 도달 여부는 판단하지 않습니다.",
} as const;

const pctOf = (r: number) => Math.min(100, Math.max(0, Math.round(r * 1000) / 10));

/** 잠정 / 공식 / 미확정 — 공식 qualifies a FIGURE: an OFFICIAL result without a numeric rate gets no chip. */
const CHIP: Record<OfficialStatus, { text: string; cls: string }> = {
  PROVISIONAL: { text: "잠정", cls: "border-amber-300 bg-amber-50 text-amber-900" },
  OFFICIAL: { text: "공식", cls: "border-emerald-300 bg-emerald-50 text-emerald-900" },
  UNAVAILABLE: { text: "미확정", cls: "border-pub-border bg-slate-100 text-pub-muted" },
};

export function EmptyHint() {
  return (
    <div data-testid="empty-state" className="flex items-start gap-3 rounded-xl border border-dashed border-pub-border bg-pub-bg p-4">
      <Inbox aria-hidden="true" className="mt-0.5 h-6 w-6 shrink-0 text-pub-accent" />
      <div>
        <p className="font-semibold text-pub-ink">아직 집계할 자료가 없습니다</p>
        <p className="mt-1 text-base leading-relaxed text-pub-muted">
          동의 대상(소유자)이 등록되면 동의율이 여기에 표시됩니다.
        </p>
      </div>
    </div>
  );
}

/** keep a marker label inside the card at either end (no horizontal scroll) */
const labelAlign = (p: number) => (p > 80 ? "right-0" : p < 20 ? "left-0" : "-translate-x-1/2");

/**
 * One thick bar: the 달성 fill and (only with an approved target) the 목표 marker. (0017) With an interim
 * (1차) target there are TWO markers: '1차 n%' labelled ABOVE the bar and '2차 n%' (the final target) below
 * it, so the two labels never overlap however close the targets are. Without one: the single '목표 n%'.
 */
function AchievedBar({ rate, target, interim, label }: { rate: number; target: PolicyTarget | null; interim: PolicyTarget | null; label: string }) {
  const pct = pctOf(rate);
  const tPct = target ? pctOf(target.num / target.den) : null;
  const iPct = target && interim ? pctOf(interim.num / interim.den) : null;
  const aria = target ? (interim ? stagedTargetAriaText(interim, target) : targetAriaText(target)) : null;
  return (
    <div className={cn("relative", tPct !== null ? "mb-8" : "", iPct !== null ? "mt-9" : "mt-5")}>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={pct}
        aria-valuetext={`${formatPercent(rate)}${aria ? `, ${aria}` : ""}`}
        className="h-6 w-full overflow-hidden rounded-full bg-slate-200 ring-1 ring-inset ring-pub-border"
      >
        <div className="h-full rounded-full bg-pub-accent" style={{ width: `${pct}%` }} />
      </div>
      {interim && iPct !== null && (
        <div data-testid="interim-target-marker" className="absolute -bottom-1.5 -top-1.5" style={{ left: `${iPct}%` }}>
          <div aria-hidden="true" className="-ml-[1px] h-full w-[2px] rounded-full bg-pub-navy/70" />
          <p aria-hidden="true" className={cn("absolute bottom-full mb-1 whitespace-nowrap text-sm font-semibold text-pub-navy", labelAlign(iPct))}>
            1차 {formatTargetPercent(interim)}
          </p>
        </div>
      )}
      {target && tPct !== null && (
        <div data-testid="target-marker" className="absolute -bottom-1.5 -top-1.5" style={{ left: `${tPct}%` }}>
          <div aria-hidden="true" className="-ml-[1.5px] h-full w-[3px] rounded-full bg-pub-navy" />
          <p aria-hidden="true" className={cn("absolute top-full mt-1 whitespace-nowrap text-sm font-semibold text-pub-navy", labelAlign(tPct))}>
            {interim ? "2차" : "목표"} {formatTargetPercent(target)}
          </p>
        </div>
      )}
    </div>
  );
}

/**
 * (M, 0012) One population's half of the hero — 건물 동의율 or 토지 동의율: the 잠정/공식/미확정 chip, the 달성
 * figure (the 의사 확인 기준 rate, labelled 잠정 while provisional; the 공식 rate only when the result is OFFICIAL
 * with a number), this population's 목표 as a percent (only an approved target from the API), the bar, and
 * the verdict line — 목표까지 n%p / 목표 도달 (공식) for an OFFICIAL figure only, otherwise the explicit
 * no-verdict line. A missing rate is one of the three (K) states, never 0%.
 */
export function RateColumn({ data, intentState, minCell = 5 }: { data: PopulationSummary; intentState: RateState; minCell?: number }) {
  const pop = data.population;
  const status = data.status;
  const title = POPULATION_TITLE[pop];
  const hid = `achieved-h-${pop}`;
  const unavailable = status === "UNAVAILABLE";
  const officialRate = status === "OFFICIAL" ? data.official_rate : null;
  const intentRate = unavailable ? null : data.intent_rate;
  // (S) the headline is the conservative LOWER BOUND over units + owner-unknown assets (each counted as one
  // more 미확인 owner) whenever some assets have no owner; the owner-known figure is the secondary line.
  // An OFFICIAL figure is the verified official rate (an unassigned asset already blocks OFFICIAL).
  const unassigned = data.unassigned_assets ?? null;
  // (no owner-known unit at all = UNAVAILABLE: 산정 불가 with the count, never a 0% headline — same as the admin card)
  const lowerBound = lowerBoundRate(data);
  const unassignedHidden = status !== "OFFICIAL" && unassigned !== null && isSuppressed(unassigned);
  const figure = officialRate ?? lowerBound ?? intentRate;
  const state: RateState = figure !== null ? "rate" : intentState === "rate" ? "unverified" : intentState;
  const target = data.target ?? null;
  // (0017) BUILDING only: the optional interim (1차) target; `target` is then the final (2차) one
  const interim = interimTargetOf(data);
  const chip = status === "OFFICIAL" && officialRate === null ? null : CHIP[status];
  const basis = officialRate !== null ? "공식 동의율" : status === "PROVISIONAL" ? "의사 확인 기준 · 잠정" : "의사 확인 기준";
  const agreeVisible = !isSuppressed(data.counts.agree) && data.counts.agree > 0 ? data.counts.agree : null;
  const band = state === "withheld" ? (data.intent_rate_band ?? null) : null;
  // (0013) results exist, but the land population is empty: a designed 산정 불가, not "아직 자료 없음"
  const landNone = pop === "LAND" && state === "empty" && data.voter_units === 0;
  const reason = landNone
    ? LAND_NONE_REASON
    : state === "withheld" ? withheldReason(minCell) : state === "unverified" ? (unavailable ? "대상 확정 전입니다." : "현재 산정할 수 없습니다.") : null;

  let verdict: ReactNode;
  if (officialRate !== null && target) {
    const t = target.num / target.den;
    const reached =
      data.additional_needed === 0 || (data.additional_needed === null && (target.op === "GT" ? officialRate > t : officialRate >= t));
    const gap = (t - officialRate) * 100;
    verdict = (
      <p data-testid="target-gap" className="text-lg font-bold text-pub-navy">
        {interim && "2차 "}
        {reached ? "목표 도달 (공식)" : `목표까지 ${gap < 0.05 ? "0.1%p 미만" : `${gap.toFixed(1)}%p`}`}
        {!reached && data.additional_needed !== null && data.additional_needed > 0 && (
          <span className="ml-2 text-base font-semibold text-pub-muted">추가 동의 {formatNumber(data.additional_needed)}건 필요</span>
        )}
      </p>
    );
  } else if (state !== "empty") {
    const why =
      figure === null
        ? NO_VERDICT.noFigure
        : !target
          ? NO_VERDICT.noTarget
          : status === "OFFICIAL"
            ? NO_VERDICT.officialWithheld
            : null; // (S) provisional with a target: nothing more to say on the public page
    verdict = why ? (
      <p data-testid="no-verdict" className="text-base leading-relaxed text-pub-muted">
        {why}
      </p>
    ) : null;
  }

  return (
    <section aria-labelledby={hid} data-testid={`hero-${pop}`} className="flex min-w-0 flex-col p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id={hid} className="text-lg font-bold text-pub-ink sm:text-xl">
          {title}
        </h3>
        {chip && (
          <span data-testid={`status-chip-${pop}`} className={cn("rounded-full border px-3 py-0.5 text-sm font-semibold", chip.cls)}>
            {chip.text}
          </span>
        )}
      </div>
      <p data-testid={`hero-basis-${pop}`} className="text-sm text-pub-muted">{populationBasis(pop, data.land_basis)}</p>

      <div className="mt-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <p className="text-sm font-semibold text-pub-muted">달성 동의율</p>
          {figure !== null ? (
            <p data-testid={`hero-figure-${pop}`} className="mt-1 text-5xl font-bold leading-none tracking-tight tabular-nums text-pub-navy sm:text-6xl">
              {formatPercent(figure)}
            </p>
          ) : (
            <p data-testid="hero-headline" className="mt-1 text-3xl font-bold text-pub-muted sm:text-4xl">
              {landNone ? LAND_NONE_HEADLINE : HEADLINE[state as Exclude<RateState, "rate">]}
            </p>
          )}
        </div>
        {target && (
          <div data-testid={`target-block-${pop}`} className="sm:text-right">
            <p className="text-sm font-semibold text-pub-muted">목표 동의율</p>
            {interim ? (
              // (0017) both targets: '1차 목표 51% · 2차 목표 75%' (wraps under the figure on narrow screens)
              <p data-testid={`target-staged-${pop}`} className="mt-1 text-xl font-bold tabular-nums tracking-tight text-pub-ink sm:text-2xl">
                <span data-testid={`target-interim-percent-${pop}`}>1차 목표 {formatTargetPercent(interim)}</span>
                <span className="text-pub-muted"> · </span>
                <span data-testid={`target-percent-${pop}`}>2차 목표 {formatTargetPercent(target)}</span>
              </p>
            ) : (
              <p data-testid={`target-percent-${pop}`} className="mt-1 text-3xl font-bold tabular-nums tracking-tight text-pub-ink">
                {formatTargetPercent(target)}
              </p>
            )}
          </div>
        )}
      </div>
      {figure === null && typeof unassigned === "number" && unassigned > 0 && (
        <p data-testid={`unassigned-only-${pop}`} className="mt-2 text-base text-pub-muted">
          소유자 미지정 {formatNumber(unassigned)}곳{state !== "withheld" && " · 소유자가 확인된 곳이 아직 없습니다"}
        </p>
      )}
      {unassignedHidden && figure !== null && (
        <p data-testid={`lower-bound-caption-${pop}`} className="mt-2 text-base text-pub-muted">
          소유자가 확인된 곳 기준 수치입니다 (소유자 미지정 {(unassigned as { lt: number }).lt} 미만 곳은 포함하지 않음)
        </p>
      )}
      {status === "OFFICIAL" && officialRate === null && figure !== null && (
        <p className="mt-2 text-base text-pub-muted">공식 동의율은 일부 집계 비공개로 표시하지 않습니다.</p>
      )}

      {/* (user decision) the basis is no longer a visible line under the figure: screen readers get it in the bar's name */}
      {figure !== null && <AchievedBar rate={figure} target={target} interim={interim} label={`${title} — ${basis}`} />}

      {(verdict || reason || (state === "withheld" && (agreeVisible !== null || band !== null))) && (
        <div className="mt-4 space-y-2">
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
              <p className="mt-1 text-base leading-relaxed text-pub-muted">가려진 집계를 가장 크게 잡아 계산한 최솟값입니다. 정확한 비율이 아닙니다.</p>
            </div>
          )}
          {verdict}
        </div>
      )}

      {state === "empty" && !landNone && (
        <div className="mt-4">
          <EmptyHint />
        </div>
      )}

      {/* (S) the reasons a result is not official are shown on the admin dashboard only */}
      {!target && (
        <div className="mt-auto pt-4">
          <p data-testid={`target-pending-${pop}`} className="flex items-center gap-1.5 border-t border-pub-border pt-4 text-base text-pub-muted">
            <Info aria-hidden="true" className="h-4 w-4 shrink-0" />
            {pop === "LAND" ? LAND_TARGET_PENDING : TARGET_PENDING}
          </p>
        </div>
      )}
    </section>
  );
}

/**
 * (0012) ONE hero holding the two rates side by side (stacked on mobile) — 건물 동의율 and 토지 동의율 are
 * computed separately and never combined. Each half is a `RateColumn`.
 */
export function ConsentHero({
  building,
  land,
  states,
  minCell = 5,
}: {
  building: PopulationSummary;
  land: PopulationSummary;
  states: Record<"BUILDING" | "LAND", RateState>;
  minCell?: number;
}) {
  return (
    <section
      aria-labelledby="hero-h"
      data-testid="hero"
      className="overflow-hidden rounded-2xl border border-pub-border border-t-4 border-t-pub-accent bg-pub-surface shadow-sm"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-pub-border px-5 py-3 sm:px-6">
        <h2 id="hero-h" className="text-base font-bold text-pub-ink sm:text-lg">
          동의율 현황
        </h2>
        <p className="text-sm text-pub-muted">건물과 토지는 따로 계산합니다 (합치지 않음)</p>
      </div>
      <div className="grid divide-y divide-pub-border md:grid-cols-2 md:divide-x md:divide-y-0">
        <RateColumn data={building} intentState={states.BUILDING} minCell={minCell} />
        <RateColumn data={land} intentState={states.LAND} minCell={minCell} />
      </div>
    </section>
  );
}
