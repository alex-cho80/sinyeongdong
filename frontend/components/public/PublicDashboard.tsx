"use client";

import { BookOpen, Inbox, Link2, Lock, TriangleAlert } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import {
  formatDate,
  formatDateTime,
  formatNumber,
  formatPercent,
  isSuppressed,
  usePublicSummary,
  type PublicSummary,
} from "@/lib/public";
import { ConsentComposition } from "./ConsentComposition";
import { KpiCards } from "./KpiCards";
import { RateBar } from "./RateBar";
import { TrendChart } from "./TrendChart";
import { TypeBreakdown } from "./TypeBreakdown";

/** NEXT_PUBLIC_* is inlined at build time; this is a public, non-secret label. */
const SITE_TITLE = process.env.NEXT_PUBLIC_SITE_TITLE || "신영동 너와나우리마을";

const INTENT_BASIS = "동의 의사가 확인된 대상 ÷ 전체 산정 대상 · 추진 현황 지표";
const OFFICIAL_BASIS = "승인된 정책과 검증된 동의서 기준";

/**
 * Always-present polite live region (empty for REAL data). The banner text is
 * inserted into an existing region so screen readers announce it; the text
 * does not change between 30 s polls, so it is not announced again.
 */
function DataBanner({ source }: { source: PublicSummary["data_source"] | undefined }) {
  const text =
    source === undefined || source === "REAL"
      ? null
      : source === "NONE"
        ? "집계 대상 데이터가 아직 없습니다"
        : "시험 데이터입니다 — 실제 현황이 아닙니다";
  return (
    <div role="status" aria-live="polite" aria-atomic="true" aria-label="데이터 안내">
      {text && (
        <div className="flex items-center justify-center gap-2 border-b border-consent-pending bg-consent-pending-soft px-4 py-3 text-center text-sm font-semibold text-consent-pending-text">
          <TriangleAlert aria-hidden="true" className="h-4 w-4 shrink-0" />
          <span>{text}</span>
        </div>
      )}
    </div>
  );
}

function Header({ data }: { data: PublicSummary | undefined }) {
  return (
    <header className="border-b border-pub-border bg-pub-surface">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-3 px-4 py-5 sm:px-6 md:flex-row md:items-end md:justify-between md:py-7">
        <div>
          <p className="text-sm font-semibold text-pub-accent">주거환경개선지구 해제 동의현황</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-pub-navy sm:text-3xl">{SITE_TITLE}</h1>
          <p className="mt-1.5 flex items-center gap-1.5 text-sm text-pub-muted">
            <Link2 aria-hidden="true" className="h-4 w-4 shrink-0" />
            링크로만 공개되는 현황 · 주민 조회 전용
          </p>
        </div>
        {data && (
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm md:text-right">
            <dt className="text-pub-muted">산정 기준일</dt>
            <dd className="font-semibold text-pub-ink">{formatDate(data.as_of)}</dd>
            <dt className="text-pub-muted">마지막 갱신</dt>
            <dd className="font-semibold text-pub-ink">{formatDateTime(data.updated_at)}</dd>
          </dl>
        )}
      </div>
    </header>
  );
}

function errorMessage(err: unknown): string {
  if (err instanceof ApiError && err.status === 429) return "요청이 많아 잠시 제한되었습니다. 잠시 후 다시 시도해 주세요.";
  if (typeof navigator !== "undefined" && navigator.onLine === false)
    return "인터넷 연결을 확인한 뒤 잠시 후 다시 시도해 주세요.";
  return "현황을 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.";
}

function Loading() {
  return (
    <div aria-busy="true" className="space-y-4">
      <p className="sr-only" role="status">
        현황을 불러오는 중입니다
      </p>
      <div className="grid gap-4 lg:grid-cols-5">
        <Skeleton className="h-72 w-full rounded-2xl lg:col-span-3" />
        <Skeleton className="h-72 w-full rounded-2xl lg:col-span-2" />
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="h-24 rounded-xl" />
        ))}
      </div>
    </div>
  );
}

/** No consent target exists yet (e.g. no owner register): a designed state, never a 0% rate. */
const isEmpty = (d: PublicSummary) => d.voter_units === 0 || (d.voter_units === null && d.data_source === "NONE");

function EmptyHint() {
  return (
    <div data-testid="empty-state" className="flex items-start gap-3 rounded-xl border border-dashed border-pub-border bg-pub-bg p-4">
      <Inbox aria-hidden="true" className="mt-0.5 h-6 w-6 shrink-0 text-pub-accent" />
      <div>
        <p className="font-semibold text-pub-ink">아직 집계할 자료가 없습니다</p>
        <p className="mt-1 text-sm leading-relaxed text-pub-muted">
          동의 대상(소유자)이 등록되면 동의·비동의·보류·미확인 현황이 여기에 표시됩니다. 필지·건축물 규모는 아래에서 먼저 확인할 수 있습니다.
        </p>
      </div>
    </div>
  );
}

function ReadingGuide({ basisNote }: { basisNote: string }) {
  const points: [string, string][] = [
    ["의사 확인 기준", "동의 의사가 확인된 대상의 비율입니다. 추진 상황을 보여 주는 지표이며 법적 동의율이 아닙니다."],
    ["공식(잠정)", "승인된 기준과 검증된 동의서로만 계산합니다. 검증이 끝나기 전에는 ‘잠정’으로 표시되고 달라질 수 있습니다."],
    ["미확인과 보류", "미확인은 아직 의사를 확인하지 못한 경우로 비동의가 아닙니다. 보류는 의사를 정하지 않았다고 밝힌 경우입니다."],
    ["가려진 숫자와 ‘일부 집계 비공개’", "5 미만인 집계는 개인을 알아볼 수 없도록 ‘5 미만’으로만 표시하고, 그런 구간이 있으면 비율도 표시하지 않습니다(‘일부 집계 비공개’). 보이는 건수는 그대로 표시합니다."],
    ["목표 동의 비율", "동의 정책이 승인되어 목표가 정해졌을 때만 표시됩니다."],
  ];
  return (
    <section aria-labelledby="guide-h" className="rounded-2xl border border-pub-border bg-pub-surface p-5 sm:p-6">
      <h2 id="guide-h" className="flex items-center gap-2 text-base font-bold text-pub-ink sm:text-lg">
        <BookOpen aria-hidden="true" className="h-5 w-5 text-pub-accent" />
        현황 읽는 법
      </h2>
      <dl className="mt-3 grid gap-x-8 gap-y-3 md:grid-cols-2">
        {points.map(([t, d]) => (
          <div key={t}>
            <dt className="text-base font-semibold text-pub-ink">{t}</dt>
            <dd className="mt-0.5 max-w-prose text-base leading-relaxed text-pub-muted">{d}</dd>
          </div>
        ))}
      </dl>
      <details className="mt-4 rounded-xl bg-pub-bg p-4 text-sm">
        <summary className="min-h-11 cursor-pointer content-center font-semibold text-pub-ink">산정 기준 보기</summary>
        <p className="mt-2 whitespace-pre-line leading-relaxed text-pub-muted">{basisNote}</p>
      </details>
    </section>
  );
}

/** (K) Three different things a missing rate can mean — said in words, never as 0%. */
export type RateState = "rate" | "empty" | "withheld" | "unverified";

export function rateStates(data: PublicSummary): { intent: RateState; official: RateState } {
  const suppressed = Object.values(data.counts).some(isSuppressed);
  const empty = isEmpty(data);
  const officialRate = data.official_status === "UNAVAILABLE" ? null : data.official_rate;
  return {
    intent: data.intent_rate !== null ? "rate" : empty ? "empty" : suppressed ? "withheld" : "unverified",
    official:
      officialRate !== null
        ? "rate"
        : empty
          ? "empty"
          : suppressed || data.official_status === "OFFICIAL" // OFFICIAL without a number = withheld by the small-cell rule
            ? "withheld"
            : "unverified",
  };
}

const HEADLINE: Record<Exclude<RateState, "rate">, string> = {
  empty: "아직 자료 없음",
  withheld: "일부 집계 비공개",
  unverified: "산정 불가(검증 전)",
};
const WITHHELD_REASON = "5 미만 구간이 있어 비율을 표시하지 않습니다.";

function Content({ data }: { data: PublicSummary }) {
  const unavailable = data.official_status === "UNAVAILABLE";
  const st = rateStates(data);
  const officialRate = unavailable ? null : data.official_rate;
  const intentReason =
    st.intent === "withheld" ? WITHHELD_REASON : st.intent === "unverified" ? (unavailable ? "대상 확정 전입니다." : "현재 산정할 수 없습니다.") : undefined;
  const officialReason =
    st.official === "rate"
      ? data.official_status === "PROVISIONAL"
        ? "검증이 끝나지 않은 잠정 값입니다. 확정 전에 달라질 수 있습니다."
        : "승인된 정책 기준의 공식 값입니다."
      : st.official === "empty"
        ? "동의 대상이 등록되면 표시됩니다."
        : st.official === "withheld"
          ? WITHHELD_REASON
          : unavailable
            ? "대상이 확정되지 않아 산정하지 않습니다."
            : "검증이 끝나지 않아 아직 산정하지 않았습니다.";
  // the 동의 기준 marker and the 목표 row only for a real policy target (never a placeholder)
  const target = data.target_ratio !== null && !unavailable ? data.target_ratio : null;
  const reasons = data.official_status === "PROVISIONAL" ? (data.provisional_reasons ?? []) : [];
  // visible counts stay prominent when the rate is withheld (a hidden cell is never revealed)
  const agreeVisible = !isSuppressed(data.counts.agree) && (data.counts.agree as number) > 0 ? (data.counts.agree as number) : null;

  return (
    <div className="space-y-5">
      <div aria-live="polite" className="space-y-5">
        <div className="grid gap-5 lg:grid-cols-2">
          <RateBar
            variant="hero"
            large
            label="의사 확인 기준 동의율"
            basis={INTENT_BASIS}
            rate={data.intent_rate}
            target={target}
            nullHeadline={st.intent === "rate" ? undefined : HEADLINE[st.intent]}
            reason={intentReason}
            highlight={
              st.intent === "withheld" && agreeVisible !== null ? (
                <p data-testid="visible-agree" className="text-2xl font-bold tabular-nums text-pub-navy">
                  동의 확인 {formatNumber(agreeVisible)}건
                </p>
              ) : undefined
            }
            footer="공식 동의율은 별도 검증 후 표시"
          >
            {st.intent === "empty" ? <EmptyHint /> : null}
          </RateBar>
          <RateBar
            large
            label="공식(잠정) 동의율"
            basis={OFFICIAL_BASIS}
            rate={officialRate}
            status={data.official_status}
            nullHeadline={st.official === "rate" ? undefined : HEADLINE[st.official]}
            reason={officialReason}
            footer={
              data.target_ratio !== null ? (
                <span data-testid="target-row">
                  목표 동의 비율 <strong className="text-pub-ink">{formatPercent(data.target_ratio)}</strong>
                </span>
              ) : undefined
            }
          >
            {reasons.length > 0 && (
              <div data-testid="provisional-reasons" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-base text-amber-900">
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
          </RateBar>
        </div>

        <section aria-labelledby="comp-h" className="rounded-2xl border border-pub-border bg-pub-surface p-5 shadow-sm sm:p-6">
          <h2 id="comp-h" className="text-lg font-bold text-pub-ink">
            동의 현황
          </h2>
          <p className="mt-1 text-base text-pub-muted">미확인은 비동의가 아니며, 보류와도 다릅니다.</p>
          <div className="mt-4">
            <ConsentComposition counts={data.counts} wide />
          </div>
        </section>

        <h2 className="sr-only">대상 규모</h2>
        <KpiCards data={data} />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <TrendChart trend={data.trend} />
        <TypeBreakdown buckets={data.by_housing_type} />
      </div>

      <ReadingGuide basisNote={data.basis_note} />
    </div>
  );
}

export function PublicDashboard() {
  const { data, error, isError, isPending, refetch, isFetching } = usePublicSummary();

  return (
    <div className="min-h-screen bg-pub-bg font-public text-pub-ink">
      <DataBanner source={data?.data_source} />
      <Header data={data} />
      <div className="mx-auto w-full max-w-6xl px-4 pb-10 sm:px-6">
        <main id="main" className="mt-5">
          {isPending && !isError && <Loading />}
          {isError && !data && (
            <div role="alert" className="rounded-2xl border border-consent-disagree bg-consent-disagree-soft p-5 text-consent-disagree-text">
              <p className="font-semibold">{errorMessage(error)}</p>
              <button
                type="button"
                onClick={() => void refetch()}
                disabled={isFetching}
                className="mt-3 inline-flex min-h-11 items-center rounded-md bg-pub-navy px-4 text-sm font-semibold text-white disabled:opacity-60"
              >
                다시 시도
              </button>
            </div>
          )}
          {data && (
            <>
              {isError && (
                <p className="mb-3 text-center text-sm text-pub-muted">
                  최신 정보를 불러오지 못해 이전 내용을 표시합니다. 잠시 후 다시 시도해 주세요.
                </p>
              )}
              <Content data={data} />
            </>
          )}
        </main>
        <footer className="mt-8 flex items-center justify-center gap-2 text-sm text-pub-muted">
          <Lock aria-hidden="true" className="h-4 w-4" />
          <span>조회 전용 · 개인정보 비공개</span>
        </footer>
      </div>
    </div>
  );
}
