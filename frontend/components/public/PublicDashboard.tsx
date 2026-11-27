"use client";

import { Lock, TriangleAlert } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import {
  PRIVACY_NOTE,
  formatDate,
  formatDateTime,
  formatPercent,
  isSuppressed,
  usePublicSummary,
  type PublicSummary,
} from "@/lib/public";
import { CountValue, KpiCards } from "./KpiCards";
import { RateBar } from "./RateBar";
import { TrendChart } from "./TrendChart";
import { TypeBreakdown } from "./TypeBreakdown";

/** NEXT_PUBLIC_* is inlined at build time; this is a public, non-secret label. */
const SITE_TITLE = process.env.NEXT_PUBLIC_SITE_TITLE || "신영동 너와나우리마을";

const INTENT_BASIS = "동의 의사가 확인된 대상 ÷ 전체 산정 대상 (미확인·보류·비동의 포함). 추진 현황 지표입니다.";
const OFFICIAL_BASIS = "승인된 정책과 검증된 동의서 기준으로 산정합니다.";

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

function Header() {
  return (
    <header className="px-4 pb-2 pt-6 text-center md:pt-10">
      <h1 className="text-2xl font-bold text-primary md:text-3xl">{SITE_TITLE}</h1>
      <p className="mt-1 text-lg font-semibold">정비구역 해제 동의현황</p>
      <p className="mt-1 text-xs text-muted-foreground">주민 조회 전용 대시보드</p>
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
      <Skeleton className="h-44 w-full" />
      <Skeleton className="h-44 w-full" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="h-24" />
        ))}
      </div>
    </div>
  );
}

function Content({ data }: { data: PublicSummary }) {
  const unavailable = data.official_status === "UNAVAILABLE";
  // only claim the privacy reason when the response actually contains suppressed counts
  const suppressed = Object.values(data.counts).some(isSuppressed);
  const missingReason = unavailable ? "대상 확정 전" : suppressed ? `${PRIVACY_NOTE}.` : "현재 산정할 수 없습니다.";
  const officialRate = unavailable ? null : data.official_rate;
  const officialReason =
    officialRate === null
      ? !unavailable && !suppressed
        ? "검증이 끝나지 않아 아직 산정하지 않았습니다."
        : missingReason
      : data.official_status === "PROVISIONAL"
        ? "검증이 끝나지 않은 잠정 값입니다. 확정 전에 달라질 수 있습니다."
        : "승인된 정책 기준의 공식 값입니다.";

  return (
    <div className="space-y-4">
      <div aria-live="polite" className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          <RateBar
            label="의사 확인 기준 동의율"
            basis={INTENT_BASIS}
            rate={data.intent_rate}
            reason={data.intent_rate === null ? missingReason : undefined}
            footer="공식 동의율은 별도 검증 후 표시"
          />
          <RateBar
            label="공식(잠정) 동의율"
            basis={OFFICIAL_BASIS}
            rate={officialRate}
            status={data.official_status}
            reason={officialReason}
            footer={
              <span>
                목표 동의 비율{" "}
                {data.target_ratio === null ? <CountValue value={null} /> : <strong>{formatPercent(data.target_ratio)}</strong>}
              </span>
            }
          />
        </div>
        {data.official_status === "PROVISIONAL" && (data.provisional_reasons?.length ?? 0) > 0 && (
          <div data-testid="provisional-reasons" className="rounded-md border border-border bg-consent-pending-soft px-4 py-2 text-sm text-consent-pending-text">
            <span className="font-semibold">공식 동의율이 아닌 이유: </span>
            {data.provisional_reasons!.join(", ")}
          </div>
        )}

        <h2 className="sr-only">동의 현황과 대상 규모</h2>
        <KpiCards data={data} />

        <dl className="flex flex-wrap justify-center gap-x-6 gap-y-1 text-sm text-muted-foreground">
          <div className="flex gap-2">
            <dt>산정 기준일</dt>
            <dd className="font-medium text-foreground">{formatDate(data.as_of)}</dd>
          </div>
          <div className="flex gap-2">
            <dt>마지막 갱신</dt>
            <dd className="font-medium text-foreground">{formatDateTime(data.updated_at)}</dd>
          </div>
        </dl>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <TrendChart trend={data.trend} />
        <TypeBreakdown buckets={data.by_housing_type} />
      </div>

      <details className="rounded-lg border border-border bg-surface p-4 text-sm shadow-sm">
        <summary className="cursor-pointer font-semibold">산정 기준 보기</summary>
        <p className="mt-2 whitespace-pre-line text-muted-foreground">{data.basis_note}</p>
      </details>
    </div>
  );
}

export function PublicDashboard() {
  const { data, error, isError, isPending, refetch, isFetching } = usePublicSummary();

  return (
    <>
      <DataBanner source={data?.data_source} />
      <div className="mx-auto w-full max-w-5xl px-4 pb-10">
        <Header />
        <main id="main" className="mt-4">
          {isPending && !isError && <Loading />}
          {isError && !data && (
            <div role="alert" className="rounded-lg border border-consent-disagree bg-consent-disagree-soft p-5 text-consent-disagree-text">
              <p className="font-semibold">{errorMessage(error)}</p>
              <button
                type="button"
                onClick={() => void refetch()}
                disabled={isFetching}
                className="mt-3 inline-flex min-h-11 items-center rounded-md bg-primary px-4 text-sm font-semibold text-primary-foreground disabled:opacity-60"
              >
                다시 시도
              </button>
            </div>
          )}
          {data && (
            <>
              {isError && (
                <p className="mb-3 text-center text-sm text-muted-foreground">
                  최신 정보를 불러오지 못해 이전 내용을 표시합니다. 잠시 후 다시 시도해 주세요.
                </p>
              )}
              <Content data={data} />
            </>
          )}
        </main>
        <footer className="mt-8 flex items-center justify-center gap-2 text-sm text-muted-foreground">
          <Lock aria-hidden="true" className="h-4 w-4" />
          <span>조회 전용 · 개인정보 비공개</span>
        </footer>
      </div>
    </>
  );
}
